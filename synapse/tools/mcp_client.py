import asyncio
import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import httpx

from synapse.tools.registry import ToolRegistry

MCP_PROTOCOL_VERSION = "2024-11-05"


@dataclass
class MCPServerConfig:
    """Configuration for an external MCP server (loaded from config.json -> tools.mcp_servers)."""

    name: str
    transport: str = "stdio"  # "stdio" or "http"
    command: Optional[str] = None
    args: List[str] = field(default_factory=list)
    env: Dict[str, str] = field(default_factory=dict)
    url: Optional[str] = None
    headers: Dict[str, str] = field(default_factory=dict)
    category: str = "network"
    tool_prefix: Optional[str] = None
    timeout_sec: float = 30.0
    enabled: bool = True

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MCPServerConfig":
        return cls(
            name=str(data["name"]),
            transport=str(data.get("transport", "stdio")),
            command=data.get("command"),
            args=list(data.get("args", [])),
            env=dict(data.get("env", {})),
            url=data.get("url"),
            headers=dict(data.get("headers", {})),
            category=str(data.get("category", "network")),
            tool_prefix=data.get("tool_prefix"),
            timeout_sec=float(data.get("timeout_sec", 30.0)),
            enabled=bool(data.get("enabled", True)),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "transport": self.transport,
            "command": self.command,
            "args": list(self.args),
            "env": dict(self.env),
            "url": self.url,
            "headers": dict(self.headers),
            "category": self.category,
            "tool_prefix": self.tool_prefix,
            "timeout_sec": self.timeout_sec,
            "enabled": self.enabled,
        }


def _extract_mcp_result_text(result: Any) -> str:
    if isinstance(result, dict) and "content" in result and isinstance(result["content"], list):
        parts: List[str] = []
        for item in result["content"]:
            if isinstance(item, dict):
                if item.get("type") == "text":
                    parts.append(str(item.get("text", "")))
                else:
                    parts.append(json.dumps(item))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    if isinstance(result, (dict, list)):
        return json.dumps(result)
    return str(result)


class StdioMCPClient:
    """Zero-dependency JSON-RPC 2.0 MCP client over stdio."""

    def __init__(self, config: MCPServerConfig) -> None:
        self.config = config
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._req_id = 0
        self._lock = asyncio.Lock()

    async def connect(self) -> None:
        if not self.config.command:
            raise ValueError(f"MCP stdio server '{self.config.name}' requires 'command'.")
        env = dict(os.environ)
        env.update(self.config.env)
        self._proc = await asyncio.create_subprocess_exec(
            self.config.command,
            *self.config.args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        await self._request(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "synapse", "version": "0.1.0"},
            },
        )
        await self._notify("notifications/initialized", {})

    async def _notify(self, method: str, params: Dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise RuntimeError("MCP stdio process is not connected.")
        payload = json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n"
        self._proc.stdin.write(payload.encode("utf-8"))
        await self._proc.stdin.drain()

    async def _request(self, method: str, params: Dict[str, Any]) -> Any:
        if self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
            raise RuntimeError("MCP stdio process is not connected.")
        async with self._lock:
            self._req_id += 1
            req_id = self._req_id
            payload = json.dumps(
                {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}
            ) + "\n"
            self._proc.stdin.write(payload.encode("utf-8"))
            await self._proc.stdin.drain()

            while True:
                line = await asyncio.wait_for(
                    self._proc.stdout.readline(), timeout=self.config.timeout_sec
                )
                if not line:
                    raise RuntimeError(f"MCP server '{self.config.name}' closed stdout unexpectedly.")
                line_str = line.decode("utf-8", errors="replace").strip()
                if not line_str:
                    continue
                msg = json.loads(line_str)
                if msg.get("id") != req_id:
                    continue
                if "error" in msg:
                    raise RuntimeError(f"MCP error from '{self.config.name}': {msg['error']}")
                return msg.get("result")

    async def list_tools(self) -> List[Dict[str, Any]]:
        result = await self._request("tools/list", {})
        return list((result or {}).get("tools", []))

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> str:
        result = await self._request("tools/call", {"name": name, "arguments": arguments})
        return _extract_mcp_result_text(result)

    async def close(self) -> None:
        if self._proc is not None:
            if self._proc.returncode is None:
                self._proc.terminate()
                try:
                    await asyncio.wait_for(self._proc.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    self._proc.kill()
            self._proc = None


class HTTPMCPClient:
    """JSON-RPC 2.0 MCP client over HTTP using core `httpx`."""

    def __init__(self, config: MCPServerConfig) -> None:
        self.config = config
        self._client: Optional[httpx.AsyncClient] = None
        self._req_id = 0

    async def connect(self) -> None:
        if not self.config.url:
            raise ValueError(f"MCP http server '{self.config.name}' requires 'url'.")
        self._client = httpx.AsyncClient(
            headers=self.config.headers,
            timeout=self.config.timeout_sec,
        )
        await self._request(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "synapse", "version": "0.1.0"},
            },
        )

    async def _request(self, method: str, params: Dict[str, Any]) -> Any:
        if self._client is None or not self.config.url:
            raise RuntimeError("MCP HTTP client is not connected.")
        self._req_id += 1
        resp = await self._client.post(
            self.config.url,
            json={"jsonrpc": "2.0", "id": self._req_id, "method": method, "params": params},
        )
        resp.raise_for_status()
        msg = resp.json()
        if "error" in msg:
            raise RuntimeError(f"MCP HTTP error from '{self.config.name}': {msg['error']}")
        return msg.get("result")

    async def list_tools(self) -> List[Dict[str, Any]]:
        result = await self._request("tools/list", {})
        return list((result or {}).get("tools", []))

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> str:
        result = await self._request("tools/call", {"name": name, "arguments": arguments})
        return _extract_mcp_result_text(result)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


class MCPManager:
    """
    Manages configured MCP server connections and registers discovered tools into
    a `ToolRegistry` so they are automatically guarded by `PermissionPolicy`.
    """

    def __init__(self, server_configs: Optional[List[MCPServerConfig]] = None) -> None:
        self.server_configs = server_configs or []
        self.clients: Dict[str, Any] = {}
        self.registered_tools: List[str] = []

    async def connect_and_register(self, registry: ToolRegistry) -> List[str]:
        newly_registered: List[str] = []
        for cfg in self.server_configs:
            if not cfg.enabled:
                continue
            client = StdioMCPClient(cfg) if cfg.transport == "stdio" else HTTPMCPClient(cfg)
            await client.connect()
            self.clients[cfg.name] = client

            tools = await client.list_tools()
            prefix = cfg.tool_prefix if cfg.tool_prefix is not None else f"{cfg.name}_"

            for t in tools:
                remote_name = t["name"]
                local_name = f"{prefix}{remote_name}" if prefix else remote_name
                desc = t.get("description", f"MCP tool '{remote_name}' from '{cfg.name}'")
                schema = t.get("inputSchema", {"type": "object", "properties": {}})

                def _make_handler(c: Any, rname: str):
                    async def _handler(**kwargs: Any) -> str:
                        return await c.call_tool(rname, kwargs)
                    return _handler

                registry.register_external(
                    name=local_name,
                    handler=_make_handler(client, remote_name),
                    description=desc,
                    parameters_schema=schema,
                    category=cfg.category,
                )
                newly_registered.append(local_name)
                self.registered_tools.append(local_name)

        return newly_registered

    async def close(self) -> None:
        for client in self.clients.values():
            await client.close()
        self.clients.clear()
