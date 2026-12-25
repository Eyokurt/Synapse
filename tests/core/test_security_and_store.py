import os
import pytest

from synapse.core.security import PermissionLevel
from synapse.core.session import AgentSession
from synapse.core.store import SynapseStore
from synapse.llm.mock_adapter import MockAdapter


def test_store_scaffolding_and_skill_override(tmp_path):
    store = SynapseStore(str(tmp_path / ".synapse"))

    assert os.path.exists(store.config_path)
    assert os.path.exists(os.path.join(store.agents_dir, "default.md"))
    assert "Synapse" in store.load_agent_prompt("default")

    # Add global skill + session override
    with open(os.path.join(store.global_skills_dir, "style.md"), "w", encoding="utf-8") as f:
        f.write("global style")
    with open(os.path.join(store.global_skills_dir, "git.md"), "w", encoding="utf-8") as f:
        f.write("global git")

    sdir = store.session_dir("s1")
    with open(os.path.join(sdir, "skills", "style.md"), "w", encoding="utf-8") as f:
        f.write("session style override")

    skills = store.load_skills("s1")
    assert skills["git"] == "global git"
    assert skills["style"] == "session style override"


@pytest.mark.asyncio
async def test_session_permissions_path_jail_and_dynamic_upgrade(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside_file = tmp_path / "outside.txt"
    data_dir = tmp_path / ".synapse"

    approvals = []

    def approve_cb(tool_name, args):
        approvals.append((tool_name, args))
        return tool_name == "write_file"

    async with AgentSession(
        llm=MockAdapter(mock_response="ok"),
        session_id="sec-test",
        cwd=str(workspace),
        data_dir=str(data_dir),
        builtins=["file_system", "system"],
        permission_level=PermissionLevel.READ_ONLY,
        approval_callback=approve_cb,
    ) as session:
        # 1. READ_ONLY blocks write_file and run_command
        with pytest.raises(PermissionError, match="read_only"):
            await session.registry.execute("write_file", filepath=str(workspace / "a.txt"), content="hi")
        with pytest.raises(PermissionError, match="read_only"):
            await session.registry.execute("run_command", command="echo hi")

        # 2. Dynamically upgrade to WORKSPACE_SAFE
        session.set_permission(PermissionLevel.WORKSPACE_SAFE)
        assert session.store.load_session_meta("sec-test")["security"]["level"] == "workspace_safe"

        # Writing inside workspace succeeds
        res = await session.registry.execute("write_file", filepath=str(workspace / "a.txt"), content="ok")
        assert "Successfully wrote" in res

        # Writing outside workspace or to .env is blocked
        with pytest.raises(PermissionError, match="outside allowed workspace"):
            await session.registry.execute("write_file", filepath=str(outside_file), content="bad")
        with pytest.raises(PermissionError, match="protected path"):
            await session.registry.execute("read_file", filepath=str(workspace / ".env"))

        # 3. Dynamically switch to SUPERVISED (approval_callback allows write_file, denies run_command)
        session.set_permission(PermissionLevel.SUPERVISED)
        await session.registry.execute("write_file", filepath=str(workspace / "b.txt"), content="approved")
        with pytest.raises(PermissionError, match="User denied"):
            await session.registry.execute("run_command", command="echo blocked")
        assert [t for t, _ in approvals] == ["write_file", "run_command"]


@pytest.mark.asyncio
async def test_custom_permission_profile_from_config_json(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    data_dir = tmp_path / ".synapse"

    store = SynapseStore(str(data_dir))
    cfg = store.load_global_config()
    cfg["security"]["profiles"]["docs_only"] = {
        "allow_read": True,
        "allow_write": True,
        "allow_exec": False,
        "allow_network": False,
        "enforce_workspace_jail": True,
        "require_approval_for": [],
    }
    store.save_global_config(cfg)

    async with AgentSession(
        llm=MockAdapter(mock_response="ok"),
        session_id="custom-prof",
        cwd=str(workspace),
        data_dir=str(data_dir),
        builtins=["file_system", "system"],
        permission_level="docs_only",
    ) as session:
        res = await session.registry.execute("write_file", filepath=str(workspace / "doc.md"), content="# hi")
        assert "Successfully wrote" in res
        with pytest.raises(PermissionError, match="docs_only"):
            await session.registry.execute("run_command", command="echo nope")


@pytest.mark.asyncio
async def test_dynamic_system_prompt_add_update_remove(tmp_path):
    async with AgentSession(
        llm=MockAdapter(mock_response="ok"),
        session_id="dyn-prompt",
        system_prompt="Base prompt.",
        cwd=str(tmp_path),
        data_dir=str(tmp_path / ".synapse"),
    ) as session:
        session.memory.add_message("user", "hello")
        key = session.add_system_prompt("Always answer in JSON.", key="output_format")
        assert key == "output_format"

        msgs = session.memory.get_messages()
        assert len(msgs) == 2
        assert "Always answer in JSON." in msgs[0]["content"]
        assert msgs[1]["content"] == "hello"

        # Update same key in-place
        session.add_system_prompt("Always answer in YAML.", key="output_format")
        updated = session.memory.get_messages()[0]["content"]
        assert "YAML" in updated and "JSON" not in updated

        # Remove key
        assert session.remove_system_prompt("output_format") is True
        assert "YAML" not in session.memory.get_messages()[0]["content"]
