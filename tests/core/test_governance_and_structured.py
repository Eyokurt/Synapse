from typing import Any, Dict, List, Optional
from pydantic import BaseModel
import pytest

from synapse.config import SynapseConfig
from synapse.core.governance import BudgetExceededError
from synapse.core.session import AgentSession
from synapse.llm.base import BaseLLMAdapter, LLMResponse


class TaskPlan(BaseModel):
    title: str
    steps: List[str]
    priority: int


class SequenceLLM(BaseLLMAdapter):
    def __init__(self, responses: List[LLMResponse]):
        self.responses = list(responses)
        self.seen_messages: List[List[Dict[str, Any]]] = []

    async def generate(
        self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None
    ) -> LLMResponse:
        self.seen_messages.append(list(messages))
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_chat_structured_with_repair_retry(tmp_path):
    llm = SequenceLLM(
        [
            LLMResponse(content="not valid json at all"),
            LLMResponse(content='```json\n{"title": "Deploy", "steps": ["build", "test"], "priority": 1}\n```'),
        ]
    )
    async with AgentSession(llm=llm, cwd=str(tmp_path), enable_terminal_tool=False) as session:
        plan = await session.chat_structured("Create a deploy plan", TaskPlan, max_retries=1)
        assert isinstance(plan, TaskPlan)
        assert plan.title == "Deploy"
        assert plan.steps == ["build", "test"]
        assert plan.priority == 1


@pytest.mark.asyncio
async def test_checkpoint_and_time_travel_rewind_with_sqlite_and_blackboard(tmp_path):
    llm = SequenceLLM(
        [
            LLMResponse(content="turn 1 reply"),
            LLMResponse(content="turn 2 bad branch"),
        ]
    )
    rewound_events: List[Dict[str, Any]] = []

    async with AgentSession(
        llm=llm,
        data_dir=str(tmp_path / ".synapse"),
        cwd=str(tmp_path),
        enable_terminal_tool=False,
    ) as session:
        session.event_bus.subscribe("on_session_rewound", lambda p: rewound_events.append(p))

        await session.chat("turn 1", agentic_mode=False)
        await session.blackboard.set_state("phase", "v1")
        chk_id = session.checkpoint(label="after-turn-1")

        await session.chat("turn 2", agentic_mode=False)
        await session.blackboard.set_state("phase", "v2-broken")
        assert len(session.memory.get_messages()) > 3

        await session.rewind(chk_id)
        msgs = session.memory.get_messages()
        assert all("turn 2" not in m.get("content", "") for m in msgs)
        assert session.blackboard.get_state("phase") == "v1"
        assert len(rewound_events) == 1
        assert rewound_events[0]["checkpoint_id"] == chk_id


@pytest.mark.asyncio
async def test_middleware_pipeline_pii_redaction_and_response_transform(tmp_path):
    llm = SequenceLLM([LLMResponse(content="Received message.")])

    async with AgentSession(llm=llm, cwd=str(tmp_path), enable_terminal_tool=False) as session:
        def redact_secret(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            return [
                {**m, "content": str(m.get("content", "")).replace("SECRET-123", "[REDACTED]")}
                for m in messages
            ]

        def tag_response(resp: LLMResponse) -> LLMResponse:
            return LLMResponse(
                content=f"[verified] {resp.content}",
                tool_calls=resp.tool_calls,
                usage=resp.usage,
                model=resp.model,
            )

        session.middleware.add_before_llm_call(redact_secret)
        session.middleware.add_after_llm_call(tag_response)

        reply = await session.chat("My token is SECRET-123", agentic_mode=False)
        assert reply == "[verified] Received message."
        sent_user = llm.seen_messages[0][-1]["content"]
        assert "SECRET-123" not in sent_user
        assert "[REDACTED]" in sent_user


@pytest.mark.asyncio
async def test_budget_guard_enforces_token_and_cost_limits(tmp_path):
    cfg = SynapseConfig(
        budget_max_tokens=100,
        budget_cost_per_1k_prompt_tokens=0.01,
        budget_cost_per_1k_completion_tokens=0.03,
    )
    llm = SequenceLLM(
        [
            LLMResponse(
                content="ok",
                usage={"prompt_tokens": 80, "completion_tokens": 50, "total_tokens": 130},
            )
        ]
    )
    exceeded_events: List[Dict[str, Any]] = []

    async with AgentSession(
        llm=llm, cwd=str(tmp_path), enable_terminal_tool=False, config=cfg
    ) as session:
        session.event_bus.subscribe("on_budget_exceeded", lambda p: exceeded_events.append(p))
        with pytest.raises(BudgetExceededError, match="Token budget exceeded"):
            await session.chat("expensive turn", agentic_mode=False)

    assert len(exceeded_events) == 1
    assert exceeded_events[0]["total_tokens"] == 130
