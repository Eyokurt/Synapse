import os
import pytest

from synapse.cli import cmd_check, cmd_init
from synapse.core.security import PermissionLevel
from synapse.core.session import AgentSession
from synapse.llm.mock_adapter import MockAdapter


@pytest.mark.asyncio
async def test_dynamic_tool_loading_context_injection_and_security(tmp_path):
    data_dir = tmp_path / ".synapse"
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    assert cmd_init(str(data_dir)) == 0
    assert cmd_check(str(data_dir)) == 0

    # Add a write-category custom tool in global tools/
    custom_tool_file = data_dir / "tools" / "custom_write.py"
    custom_tool_file.write_text(
        "from synapse.tools.dynamic import ToolContext, synapse_tool\n"
        "@synapse_tool(category='write')\n"
        "def tag_workspace(tag: str, ctx: ToolContext) -> str:\n"
        "    '''Tag the workspace.'''\n"
        "    return f'{ctx.session_id}:{tag}'\n",
        encoding="utf-8",
    )

    async with AgentSession(
        llm=MockAdapter(mock_response="ok"),
        session_id="dyn-1",
        cwd=str(workspace),
        data_dir=str(data_dir),
        permission_level=PermissionLevel.READ_ONLY,
    ) as session:
        # ToolContext must be hidden from LLM schema
        schemas = {s["function"]["name"]: s["function"]["parameters"] for s in session.registry.get_schemas()}
        assert "workspace_info" in schemas
        assert "ctx" not in schemas["workspace_info"]["properties"]
        assert "tag_workspace" in schemas
        assert list(schemas["tag_workspace"]["properties"].keys()) == ["tag"]

        # Read-category custom tool succeeds in READ_ONLY with auto-injected ToolContext
        info = await session.registry.execute("workspace_info")
        assert "session=dyn-1" in info

        # Write-category custom tool is blocked in READ_ONLY
        with pytest.raises(PermissionError, match="read_only"):
            await session.registry.execute("tag_workspace", tag="v1")

        # Upgrade to WORKSPACE_SAFE -> succeeds
        session.set_permission(PermissionLevel.WORKSPACE_SAFE)
        res = await session.registry.execute("tag_workspace", tag="v1")
        assert res == "dyn-1:v1"
