import asyncio
from typing import Any, AsyncIterator, Dict, List, Optional
import pytest

from synapse.core.security import (
    ApprovalAction,
    ApprovalDecision,
    ApprovalRequest,
    PermissionLevel,
    SecurityConfig,
)
from synapse.core.session import AgentSession
from synapse.llm.base import BaseLLMAdapter, LLMResponse


class TelemetryMockLLM(BaseLLMAdapter):
    def __init__(self, target_file: str = "a.txt"):
        self.model = "mock-telemetry-v1"
        self.target_file = target_file
        self.turn = 0

    async def generate(
        self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None
    ) -> LLMResponse:
        self.turn += 1
        if self.turn == 1 and tools:
            import json
            return LLMResponse(
                content="",
                tool_calls=[
                    {
                        "id": "tc_1",
                        "function": {
                            "name": "write_file",
                            "arguments": json.dumps({"filepath": self.target_file, "content": "hi"}),
                        },
                    }
                ],
                usage={"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
                model=self.model,
            )
        return LLMResponse(
            content="Done writing file.",
            usage={"prompt_tokens": 150, "completion_tokens": 10, "total_tokens": 160},
            model=self.model,
        )

    async def generate_stream(
        self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None
    ) -> AsyncIterator[str]:
        await asyncio.sleep(0.01)
        yield "Hello "
        yield "telemetry!"


@pytest.mark.asyncio
async def test_structured_approval_actions_and_persistence(tmp_path):
    data_dir = tmp_path / ".synapse"
    requested: List[Dict[str, Any]] = []
    resolved: List[Dict[str, Any]] = []
    decisions = [
        ApprovalDecision(action=ApprovalAction.DENY, reason="Not now"),
        ApprovalDecision(action=ApprovalAction.ALLOW_ONCE),
        ApprovalDecision(action=ApprovalAction.ALLOW_SESSION),
        ApprovalDecision(action=ApprovalAction.ALLOW_ALWAYS),
    ]
    handler_calls = 0

    async def handler(req: ApprovalRequest) -> ApprovalDecision:
        nonlocal handler_calls
        handler_calls += 1
        return decisions.pop(0)

    async with AgentSession(
        llm=TelemetryMockLLM(),
        data_dir=str(data_dir),
        cwd=str(tmp_path),
        permission_level=PermissionLevel.SUPERVISED,
        builtins=["file_system"],
        enable_terminal_tool=False,
        approval_handler=handler,
    ) as session:
        session.event_bus.subscribe("on_approval_requested", lambda p: requested.append(p))
        session.event_bus.subscribe("on_approval_resolved", lambda p: resolved.append(p))

        target = str(tmp_path / "x.txt")
        # 1. DENY
        with pytest.raises(PermissionError, match="Not now"):
            await session.registry.execute("write_file", filepath=target, content="1")

        # 2. ALLOW_ONCE
        await session.registry.execute("write_file", filepath=target, content="2")
        assert (tmp_path / "x.txt").read_text(encoding="utf-8") == "2"

        # 3. ALLOW_SESSION -> caches for rest of session (no handler call on 2nd write)
        await session.registry.execute("write_file", filepath=target, content="3")
        calls_after_session_allow = handler_calls
        await session.registry.execute("write_file", filepath=target, content="4")
        assert handler_calls == calls_after_session_allow

        # 4. ALLOW_ALWAYS on edit_file -> persisted in session.json
        await session.registry.execute("edit_file", filepath=target, target="4", replacement="5")
        assert "edit_file" in session.policy.config.always_allowed_tools

    assert len(requested) == 4
    assert [r["action"] for r in resolved] == ["deny", "allow_once", "allow_session", "allow_always"]


@pytest.mark.asyncio
async def test_approval_timeout_denies_execution(tmp_path):
    async def slow_handler(req: ApprovalRequest) -> ApprovalDecision:
        await asyncio.sleep(0.5)
        return ApprovalDecision(action=ApprovalAction.ALLOW_ONCE)

    sec = SecurityConfig(level=PermissionLevel.SUPERVISED, approval_timeout_sec=0.05)
    async with AgentSession(
        llm=TelemetryMockLLM(),
        cwd=str(tmp_path),
        security_config=sec,
        builtins=["file_system"],
        enable_terminal_tool=False,
        approval_handler=slow_handler,
    ) as session:
        with pytest.raises(PermissionError, match="timed out"):
            await session.registry.execute("write_file", filepath="t.txt", content="x")


@pytest.mark.asyncio
async def test_telemetry_events_for_agentic_and_stream(tmp_path):
    telemetry_events: List[Dict[str, Any]] = []
    async with AgentSession(
        llm=TelemetryMockLLM(target_file=str(tmp_path / "a.txt")),
        cwd=str(tmp_path),
        permission_level=PermissionLevel.WORKSPACE_SAFE,
        builtins=["file_system"],
        enable_terminal_tool=False,
    ) as session:
        session.event_bus.subscribe("on_telemetry", lambda p: telemetry_events.append(p))

        reply = await session.chat("write a.txt", agentic_mode=True)
        assert reply == "Done writing file."

        tokens = [t async for t in session.chat_stream("stream please")]
        assert "".join(tokens) == "Hello telemetry!"

    assert len(telemetry_events) == 2
    agentic_tel = telemetry_events[0]
    assert agentic_tel["mode"] == "agentic"
    assert agentic_tel["usage"]["total_tokens"] == 280
    assert agentic_tel["tool_calls_count"] == 1
    assert agentic_tel["tool_timings"][0]["tool"] == "write_file"
    assert agentic_tel["tool_timings"][0]["ok"] is True

    stream_tel = telemetry_events[1]
    assert stream_tel["mode"] == "stream"
    assert stream_tel["ttft_ms"] >= 0
    assert stream_tel["latency_ms"] >= stream_tel["ttft_ms"]


@pytest.mark.asyncio
async def test_filesystem_builtins_respect_session_cwd_isolation(tmp_path):
    ws = tmp_path / "isolated_ws"
    ws.mkdir()

    async with AgentSession(
        llm=TelemetryMockLLM(),
        cwd=str(ws),
        permission_level=PermissionLevel.WORKSPACE_SAFE,
        builtins=["file_system"],
        enable_terminal_tool=False,
    ) as session:
        # Relative write_file must land inside session.cwd, NOT process cwd
        await session.registry.execute("write_file", filepath="hello.txt", content="isolated")
        assert (ws / "hello.txt").read_text(encoding="utf-8") == "isolated"

        entries = await session.registry.execute("list_directory", path=".")
        assert entries == ["hello.txt"]

        await session.registry.execute("edit_file", filepath="hello.txt", target="isolated", replacement="updated")
        content = await session.registry.execute("read_file", filepath="hello.txt")
        assert content == "updated"

        # ToolContext must stay hidden from LLM JSON schemas
        schemas = {s["function"]["name"]: s["function"] for s in session.registry.get_schemas()}
        assert "ctx" not in schemas["write_file"]["parameters"]["properties"]

