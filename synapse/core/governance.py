import copy
import inspect
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from synapse.config import SynapseConfig


class BudgetExceededError(RuntimeError):
    """Raised when a session or subagent exceeds its configured token, tool-call, or cost budget."""


@dataclass
class BudgetGuard:
    """
    Config-driven token, tool-call, and estimated USD cost guard for an AgentSession.
    """

    max_tokens: Optional[int] = None
    max_tool_calls: Optional[int] = None
    max_cost_usd: Optional[float] = None
    cost_per_1k_prompt_tokens: float = 0.0
    cost_per_1k_completion_tokens: float = 0.0

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    tool_calls: int = 0
    estimated_cost_usd: float = 0.0

    @classmethod
    def from_config(cls, config: SynapseConfig) -> "BudgetGuard":
        return cls(
            max_tokens=config.budget_max_tokens,
            max_tool_calls=config.budget_max_tool_calls,
            max_cost_usd=config.budget_max_cost_usd,
            cost_per_1k_prompt_tokens=config.budget_cost_per_1k_prompt_tokens,
            cost_per_1k_completion_tokens=config.budget_cost_per_1k_completion_tokens,
        )

    def record_usage(self, usage: Optional[Dict[str, int]]) -> None:
        if not usage:
            return
        pt = int(usage.get("prompt_tokens", 0) or 0)
        ct = int(usage.get("completion_tokens", 0) or 0)
        tt = int(usage.get("total_tokens", pt + ct) or (pt + ct))
        self.prompt_tokens += pt
        self.completion_tokens += ct
        self.total_tokens += tt
        self.estimated_cost_usd += (
            (pt / 1000.0) * self.cost_per_1k_prompt_tokens
            + (ct / 1000.0) * self.cost_per_1k_completion_tokens
        )

    def record_tool_call(self, count: int = 1) -> None:
        self.tool_calls += count

    def check_limits(self) -> None:
        if self.max_tokens is not None and self.total_tokens > self.max_tokens:
            raise BudgetExceededError(
                f"Token budget exceeded: {self.total_tokens} > {self.max_tokens}"
            )
        if self.max_tool_calls is not None and self.tool_calls > self.max_tool_calls:
            raise BudgetExceededError(
                f"Tool-call budget exceeded: {self.tool_calls} > {self.max_tool_calls}"
            )
        if self.max_cost_usd is not None and self.estimated_cost_usd > self.max_cost_usd:
            raise BudgetExceededError(
                f"Cost budget exceeded: ${self.estimated_cost_usd:.6f} > ${self.max_cost_usd:.6f}"
            )

    def get_summary(self) -> Dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "tool_calls": self.tool_calls,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "limits": {
                "max_tokens": self.max_tokens,
                "max_tool_calls": self.max_tool_calls,
                "max_cost_usd": self.max_cost_usd,
            },
        }


class MiddlewarePipeline:
    """
    Extensible lifecycle middleware/hook pipeline for cross-cutting concerns
    (PII redaction, prompt filtering, caching, response post-processing, error auditing).
    """

    def __init__(self) -> None:
        self._before_llm: List[Callable[[List[Dict[str, Any]]], Any]] = []
        self._after_llm: List[Callable[[Any], Any]] = []
        self._before_tool_result: List[Callable[[str, str], Any]] = []
        self._on_error: List[Callable[[Exception], Any]] = []

    def add_before_llm_call(self, fn: Callable[[List[Dict[str, Any]]], Any]) -> None:
        self._before_llm.append(fn)

    def add_after_llm_call(self, fn: Callable[[Any], Any]) -> None:
        self._after_llm.append(fn)

    def add_before_tool_result(self, fn: Callable[[str, str], Any]) -> None:
        self._before_tool_result.append(fn)

    def add_on_error(self, fn: Callable[[Exception], Any]) -> None:
        self._on_error.append(fn)

    async def run_before_llm_call(
        self, messages: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        current = messages
        for fn in self._before_llm:
            res = fn(current)
            if inspect.isawaitable(res):
                res = await res
            if res is not None:
                current = res
        return current

    async def run_after_llm_call(self, response: Any) -> Any:
        current = response
        for fn in self._after_llm:
            res = fn(current)
            if inspect.isawaitable(res):
                res = await res
            if res is not None:
                current = res
        return current

    async def run_before_tool_result(self, tool_name: str, result_str: str) -> str:
        current = result_str
        for fn in self._before_tool_result:
            res = fn(tool_name, current)
            if inspect.isawaitable(res):
                res = await res
            if res is not None:
                current = str(res)
        return current

    async def run_on_error(self, exc: Exception) -> None:
        for fn in self._on_error:
            res = fn(exc)
            if inspect.isawaitable(res):
                await res


@dataclass
class CheckpointSnapshot:
    checkpoint_id: str
    label: str
    created_at: float
    messages: List[Dict[str, Any]]
    blackboard: Dict[str, Any] = field(default_factory=dict)

    def metadata(self) -> Dict[str, Any]:
        return {
            "checkpoint_id": self.checkpoint_id,
            "label": self.label,
            "created_at": self.created_at,
            "message_count": len(self.messages),
            "blackboard_keys": sorted(self.blackboard.keys()),
        }


class CheckpointManager:
    """In-session checkpoint & time-travel rollback store for conversation history and blackboard."""

    def __init__(self) -> None:
        self._snapshots: Dict[str, CheckpointSnapshot] = {}
        self._order: List[str] = []

    def create(
        self,
        *,
        label: str,
        messages: List[Dict[str, Any]],
        blackboard: Optional[Dict[str, Any]] = None,
    ) -> str:
        cid = f"chk-{uuid.uuid4().hex[:8]}"
        snap = CheckpointSnapshot(
            checkpoint_id=cid,
            label=label,
            created_at=time.time(),
            messages=copy.deepcopy(messages),
            blackboard=copy.deepcopy(blackboard or {}),
        )
        self._snapshots[cid] = snap
        self._order.append(cid)
        return cid

    def get(self, checkpoint_id: str) -> CheckpointSnapshot:
        if checkpoint_id not in self._snapshots:
            raise ValueError(f"Unknown checkpoint '{checkpoint_id}'.")
        return self._snapshots[checkpoint_id]

    def list_checkpoints(self) -> List[Dict[str, Any]]:
        return [self._snapshots[cid].metadata() for cid in self._order]
