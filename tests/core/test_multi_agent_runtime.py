import asyncio
from typing import Any, Dict, List, Optional
import pytest

from synapse.config import SynapseConfig
from synapse.core.security import PermissionLevel
from synapse.core.session import AgentSession
from synapse.llm.base import BaseLLMAdapter, LLMResponse


class DelayedEchoLLM(BaseLLMAdapter):
    def __init__(self, tag: str, delay: float = 0.05):
        self.tag = tag
        self.delay = delay
        self.seen_prompts: List[str] = []

    async def generate(
        self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None
    ) -> LLMResponse:
        last_user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        self.seen_prompts.append(last_user)
        if self.delay:
            await asyncio.sleep(self.delay)
        return LLMResponse(content=f"[{self.tag}] {last_user}")


@pytest.mark.asyncio
async def test_parallel_background_subagents_inbox_and_inspection(tmp_path):
    parent_llm = DelayedEchoLLM("parent", delay=0.0)
    worker_a_llm = DelayedEchoLLM("worker-a", delay=0.08)
    worker_b_llm = DelayedEchoLLM("worker-b", delay=0.08)

    completed_events: List[Dict[str, Any]] = []
    broker_events: List[Dict[str, Any]] = []

    async with AgentSession(
        llm=parent_llm,
        session_id="parent-1",
        cwd=str(tmp_path),
        enable_terminal_tool=False,
    ) as parent:
        parent.event_bus.subscribe("on_subagent_completed", lambda p: completed_events.append(p))
        parent.event_bus.subscribe("on_agent_message", lambda p: broker_events.append(p))
        parent.enable_multi_agent_tools()

        # Spawn 2 background subagents in parallel; parent does NOT wait
        sid_a = await parent.spawn_background_subagent("analyze module A", role="analyzer-a", llm=worker_a_llm)
        sid_b = await parent.spawn_background_subagent("analyze module B", role="analyzer-b", llm=worker_b_llm)

        assert parent.get_subagent_status(sid_a)["status"] == "running"
        assert parent.get_subagent_status(sid_b)["status"] == "running"

        # Parent immediately continues its own work while subagents run
        parent_reply = await parent.chat("parent continues immediately", agentic_mode=False)
        assert "[parent] parent continues immediately" in parent_reply

        # Wait for both subagents to complete
        await asyncio.gather(parent.subagents.wait(sid_a), parent.subagents.wait(sid_b))

        assert parent.get_subagent_status(sid_a)["status"] == "completed"
        assert parent.get_subagent_status(sid_b)["status"] == "completed"
        assert len(completed_events) == 2
        assert len(broker_events) >= 2

        # Inspect subagent conversation history
        msgs_a = parent.get_subagent_messages(sid_a)
        assert any("analyze module A" in m.get("content", "") for m in msgs_a)
        assert any("[worker-a]" in m.get("content", "") for m in msgs_a)

        # Peer-to-peer message between subagent A and subagent B
        peer_msg = await parent.broker.send(sid_a, sid_b, "Found bug in A, check B")
        assert peer_msg.sender_id == sid_a and peer_msg.recipient_id == sid_b

        # Next parent chat automatically receives drained inbox completion notifications
        await parent.chat("what finished?", agentic_mode=False)
        assert "[Incoming Agent/Task Notifications]" in parent_llm.seen_prompts[-1]
        assert "[worker-a] analyze module A" in parent_llm.seen_prompts[-1]
        assert "[worker-b] analyze module B" in parent_llm.seen_prompts[-1]

        # Continue an existing completed subagent with a follow-up message
        await parent.send_agent_message(sid_a, "follow-up check")
        await parent.subagents.wait(sid_a)
        assert parent.get_subagent_status(sid_a)["result"] == "[worker-a] follow-up check"


@pytest.mark.asyncio
async def test_subagent_cancel_and_auto_wake(tmp_path):
    cfg = SynapseConfig(subagent_auto_wake=True)
    parent_llm = DelayedEchoLLM("parent", delay=0.0)
    fast_worker = DelayedEchoLLM("fast", delay=0.02)
    slow_worker = DelayedEchoLLM("slow", delay=5.0)
    wake_events: List[Dict[str, Any]] = []

    async with AgentSession(
        llm=parent_llm,
        cwd=str(tmp_path),
        enable_terminal_tool=False,
        config=cfg,
    ) as parent:
        parent.event_bus.subscribe("on_auto_wake_response", lambda p: wake_events.append(p))

        sid_fast = await parent.spawn_background_subagent("quick job", llm=fast_worker)
        sid_slow = await parent.spawn_background_subagent("very slow job", llm=slow_worker)

        cancelled = await parent.cancel_subagent(sid_slow)
        assert cancelled is True
        assert parent.get_subagent_status(sid_slow)["status"] == "cancelled"

        await parent.subagents.wait(sid_fast)
        await asyncio.sleep(0.05)  # allow auto-wake task to finish
        assert len(wake_events) == 1
        assert "quick job" in wake_events[0]["trigger"]["content"]


@pytest.mark.asyncio
async def test_config_driven_model_catalog_enforces_allowed_subagent_models(tmp_path):
    cfg = SynapseConfig(
        models={
            "fast": {"provider": "mock", "model": "gpt-4o-mini", "mock_response": "from-fast-model"},
            "heavy": {"provider": "mock", "model": "o3-pro", "mock_response": "from-heavy-model"},
        },
        allowed_subagent_models=["fast"],
    )

    async with AgentSession(
        llm=DelayedEchoLLM("parent", delay=0.0),
        cwd=str(tmp_path),
        enable_terminal_tool=False,
        config=cfg,
    ) as parent:
        assert parent.model_catalog.list_allowed_subagent_models() == ["fast"]

        # Allowed model succeeds
        sid = await parent.spawn_background_subagent("run fast", model="fast")
        status = await parent.subagents.wait(sid)
        assert status["model_alias"] == "fast"
        assert status["result"] == "from-fast-model"

        # Disallowed model is rejected by config policy
        with pytest.raises(PermissionError, match="not allowed for subagents"):
            await parent.spawn_background_subagent("run heavy", model="heavy")
