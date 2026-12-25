import json
import sys
import pytest

from synapse.core.security import PermissionLevel, SecurityConfig
from synapse.core.session import AgentSession
from synapse.core.store import SynapseStore
from synapse.llm.mock_adapter import MockAdapter
from synapse.tools.mcp_client import MCPServerConfig


MINI_MCP_SERVER = """
import json, sys

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    method = msg.get("method")
    req_id = msg.get("id")
    if method == "initialize":
        resp = {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2024-11-05", "capabilities": {}}}
        print(json.dumps(resp), flush=True)
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": "add_numbers",
                        "description": "Add two integers via MCP.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "a": {"type": "integer"},
                                "b": {"type": "integer"},
                            },
                            "required": ["a", "b"],
                        },
                    }
                ]
            },
        }
        print(json.dumps(resp), flush=True)
    elif method == "tools/call":
        args = msg["params"].get("arguments", {})
        total = int(args.get("a", 0)) + int(args.get("b", 0))
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": f"sum={total}"}]},
        }
        print(json.dumps(resp), flush=True)
"""


@pytest.mark.asyncio
async def test_mcp_stdio_discovery_execution_and_security_guard(tmp_path):
    server_script = tmp_path / "mini_mcp.py"
    server_script.write_text(MINI_MCP_SERVER, encoding="utf-8")

    data_dir = tmp_path / ".synapse"
    store = SynapseStore(str(data_dir))
    cfg = store.load_global_config()
    cfg["tools"]["mcp_servers"] = [
        MCPServerConfig(
            name="math",
            transport="stdio",
            command=sys.executable,
            args=[str(server_script)],
            category="network",
        ).to_dict()
    ]
    store.save_global_config(cfg)

    async with AgentSession(
        llm=MockAdapter("ok"),
        data_dir=str(data_dir),
        cwd=str(tmp_path),
        enable_terminal_tool=False,
    ) as session:
        assert "math_add_numbers" in session.registry.tools
        schemas = {s["function"]["name"]: s["function"] for s in session.registry.get_schemas()}
        assert "math_add_numbers" in schemas
        assert schemas["math_add_numbers"]["parameters"]["required"] == ["a", "b"]

        result = await session.registry.execute("math_add_numbers", a=7, b=5)
        assert result == "sum=12"

        # Verify PermissionPolicy guards MCP tools (network disabled -> blocked)
        session.policy.config.allow_network = False
        with pytest.raises(PermissionError):
            await session.registry.execute("math_add_numbers", a=1, b=2)
