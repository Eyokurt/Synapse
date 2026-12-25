from typing import Any, AsyncIterator, Dict, List, Optional
from unittest.mock import MagicMock, patch
import pytest

from synapse.config import SynapseConfig
from synapse.core.security import PermissionLevel
from synapse.core.session import AgentSession
from synapse.llm.base import BaseLLMAdapter, LLMResponse
from synapse.llm.resilient_adapter import FallbackLLMAdapter


class FlakyLLM(BaseLLMAdapter):
    def __init__(self, fail_times: int, response_text: str = "recovered"):
        self.fail_times = fail_times
        self.calls = 0
        self.response_text = response_text

    async def generate(
        self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None
    ) -> LLMResponse:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError(f"Transient error #{self.calls}")
        return LLMResponse(content=self.response_text)

    async def generate_stream(
        self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None
    ) -> AsyncIterator[str]:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError(f"Stream error #{self.calls}")
        for tok in self.response_text.split(" "):
            yield tok + " "


class ToolCallingSubagentLLM(BaseLLMAdapter):
    """Attempts to call write_file once, then returns the tool result."""

    def __init__(self):
        self.step = 0

    async def generate(
        self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None
    ) -> LLMResponse:
        self.step += 1
        if self.step == 1:
            return LLMResponse(
                content="",
                tool_calls=[
                    {
                        "id": "call_sub_1",
                        "function": {
                            "name": "write_file",
                            "arguments": '{"filepath": "blocked.txt", "content": "nope"}',
                        },
                    }
                ],
            )
        last_tool_msg = messages[-1]["content"]
        return LLMResponse(content=f"Subagent observed: {last_tool_msg}")


@pytest.mark.asyncio
async def test_fallback_llm_retries_then_switches_provider():
    cfg = SynapseConfig(llm_max_retries=1, llm_retry_base_delay_sec=0.0)
    primary = FlakyLLM(fail_times=5, response_text="never")
    backup = FlakyLLM(fail_times=1, response_text="from backup provider")
    fallbacks: List[tuple] = []

    resilient = FallbackLLMAdapter(
        adapters=[primary, backup],
        config=cfg,
        on_fallback=lambda f, t, e: fallbacks.append((f, t, str(e))),
    )

    resp = await resilient.generate([{"role": "user", "content": "hi"}])
    assert resp.content == "from backup provider"
    assert primary.calls == 2  # initial + 1 retry
    assert backup.calls == 2   # initial fail + 1 retry success
    assert len(fallbacks) == 1
    assert fallbacks[0][0] == 0 and fallbacks[0][1] == 1


@pytest.mark.asyncio
async def test_fallback_llm_streaming_switches_before_first_token():
    cfg = SynapseConfig(llm_max_retries=0, llm_retry_base_delay_sec=0.0)
    primary = FlakyLLM(fail_times=1, response_text="fail")
    backup = FlakyLLM(fail_times=0, response_text="hello world")

    resilient = FallbackLLMAdapter(adapters=[primary, backup], config=cfg)
    tokens = [t async for t in resilient.generate_stream([{"role": "user", "content": "hi"}])]
    assert "".join(tokens).strip() == "hello world"


@pytest.mark.asyncio
async def test_anthropic_adapter_native_stream():
    from synapse.llm.anthropic_adapter import AnthropicAdapter

    class _FakeTextStream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            return None

        @property
        def text_stream(self):
            async def _gen():
                yield "Claude "
                yield "streams!"
            return _gen()

    with patch("synapse.llm.anthropic_adapter.AsyncAnthropic") as mock_cls:
        mock_client = mock_cls.return_value
        mock_client.messages.stream = MagicMock(return_value=_FakeTextStream())

        adapter = AnthropicAdapter(api_key="test-key")
        out = [t async for t in adapter.generate_stream([{"role": "user", "content": "hi"}])]
        assert "".join(out) == "Claude streams!"


@pytest.mark.asyncio
async def test_subagent_delegation_enforces_isolated_read_only_policy(tmp_path):
    events: List[str] = []
    sub_llm = ToolCallingSubagentLLM()

    async with AgentSession(
        llm=FlakyLLM(0, "parent ok"),
        cwd=str(tmp_path),
        permission_level=PermissionLevel.WORKSPACE_SAFE,
        enable_terminal_tool=False,
    ) as parent:
        parent.event_bus.subscribe("on_subagent_start", lambda p: events.append(f"start:{p['permission_level']}"))
        parent.event_bus.subscribe("on_subagent_end", lambda p: events.append("end"))
        parent.enable_delegation_tool(default_permission=PermissionLevel.READ_ONLY)
        assert "delegate_task" in parent.registry.tools

        result = await parent.spawn_subagent(
            "Try writing a file",
            permission_level=PermissionLevel.READ_ONLY,
            llm=sub_llm,
            builtins=["file_system"],
        )

        assert "not allowed" in result.lower() or "error" in result.lower()
        assert not (tmp_path / "blocked.txt").exists()
        assert events == ["start:read_only", "end"]
