import json
import logging
import time
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple
import numpy as np

from synapse.core.memory import Memory
from synapse.core.event_bus import EventBus
from synapse.core.governance import BudgetExceededError, BudgetGuard, MiddlewarePipeline
from synapse.tools.registry import ToolRegistry
from synapse.llm.base import BaseLLMAdapter
from synapse.config import SynapseConfig, default_config

try:
    from synapse.audio.stt.base import BaseSTTAdapter
    from synapse.audio.tts.base import BaseTTSAdapter
except ImportError:
    BaseSTTAdapter = None
    BaseTTSAdapter = None

logger = logging.getLogger(__name__)


class AgentEngine:
    def __init__(
        self,
        llm: BaseLLMAdapter,
        memory: Memory,
        event_bus: EventBus,
        tool_registry: ToolRegistry,
        stt_adapter: Optional["BaseSTTAdapter"] = None,
        tts_adapter: Optional["BaseTTSAdapter"] = None,
        middleware: Optional[MiddlewarePipeline] = None,
        budget_guard: Optional[BudgetGuard] = None,
        max_iterations: Optional[int] = None,
        config: Optional[SynapseConfig] = None,
    ) -> None:
        self.config = config or default_config
        self.llm = llm
        self.memory = memory
        self.event_bus = event_bus
        self.tool_registry = tool_registry
        self.stt_adapter = stt_adapter
        self.tts_adapter = tts_adapter
        self.middleware = middleware
        self.budget_guard = budget_guard
        self.agentic_mode = False
        self.max_iterations = max_iterations or self.config.max_agentic_iterations

    async def _enforce_budget(self) -> None:
        if self.budget_guard is None:
            return
        try:
            self.budget_guard.check_limits()
        except BudgetExceededError as exc:
            await self.event_bus.emit(
                "on_budget_exceeded",
                {"error": str(exc), **self.budget_guard.get_summary()},
            )
            raise

    async def process(self, user_input: str, agentic_mode: bool = False) -> str:
        self.agentic_mode = agentic_mode
        if self.agentic_mode:
            return await self._run_agentic_loop(user_input)

        t0 = time.perf_counter()
        await self._enforce_budget()
        self.memory.add_message("user", user_input)

        messages = self.memory.get_messages()
        if self.middleware is not None:
            messages = await self.middleware.run_before_llm_call(messages)
        try:
            response = await self.llm.generate(messages=messages)
        except Exception as exc:
            if self.middleware is not None:
                await self.middleware.run_on_error(exc)
            raise
        if self.middleware is not None:
            response = await self.middleware.run_after_llm_call(response)

        if self.budget_guard is not None:
            self.budget_guard.record_usage(response.usage)
            await self._enforce_budget()

        response_text = response.content or ""
        self.memory.add_message("assistant", response_text)

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        await self.event_bus.emit("on_response", response_text)
        await self.event_bus.emit(
            "on_telemetry",
            {
                "mode": "chat",
                "model": response.model,
                "latency_ms": latency_ms,
                "ttft_ms": latency_ms,
                "usage": response.usage or {},
                "tool_calls_count": 0,
                "tool_timings": [],
            },
        )
        return response_text

    async def process_stream(self, user_input: str) -> AsyncIterator[str]:
        """Stream response tokens live, emitting `on_token`, `on_response`, and `on_telemetry` (with TTFT)."""
        t0 = time.perf_counter()
        ttft_ms: Optional[float] = None
        await self._enforce_budget()

        self.memory.add_message("user", user_input)
        messages = self.memory.get_messages()
        if self.middleware is not None:
            messages = await self.middleware.run_before_llm_call(messages)

        chunks: List[str] = []
        async for token in self.llm.generate_stream(messages=messages):
            if ttft_ms is None:
                ttft_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            chunks.append(token)
            await self.event_bus.emit("on_token", token)
            yield token

        full_text = "".join(chunks)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self.memory.add_message("assistant", full_text)
        await self.event_bus.emit("on_response", full_text)
        await self.event_bus.emit(
            "on_telemetry",
            {
                "mode": "stream",
                "model": getattr(self.llm, "model", None),
                "latency_ms": latency_ms,
                "ttft_ms": ttft_ms if ttft_ms is not None else latency_ms,
                "usage": {},
                "tool_calls_count": 0,
                "tool_timings": [],
            },
        )

    async def process_audio(
        self, audio_data: np.ndarray, sample_rate: int, agentic_mode: bool = False
    ) -> Tuple[str, str, Optional[Tuple[int, np.ndarray]]]:
        """
        Takes raw audio data, transcribes it using STT, processes it with the LLM,
        and optionally synthesizes the response using TTS.
        """
        if not self.stt_adapter:
            raise ValueError("STT adapter is not configured for this AgentEngine.")

        user_text = await self.stt_adapter.transcribe(audio_data, sample_rate)
        if not user_text.strip():
            return ("", "", None)

        ai_response = await self.process(user_text, agentic_mode=agentic_mode)

        tts_audio = None
        if self.tts_adapter and ai_response:
            tts_audio = await self.tts_adapter.synthesize(ai_response)

        return (user_text, ai_response, tts_audio)

    async def _run_agentic_loop(self, user_input: str) -> str:
        t0 = time.perf_counter()
        self.memory.add_message("user", user_input)

        total_usage: Dict[str, int] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }
        has_usage = False
        tool_timings: List[Dict[str, Any]] = []
        last_model: Optional[str] = None

        for _ in range(self.max_iterations):
            await self._enforce_budget()
            messages = self.memory.get_messages()
            if self.middleware is not None:
                messages = await self.middleware.run_before_llm_call(messages)
            tools = self.tool_registry.get_schemas()

            try:
                response = await self.llm.generate(messages=messages, tools=tools)
            except Exception as exc:
                if self.middleware is not None:
                    await self.middleware.run_on_error(exc)
                raise
            if self.middleware is not None:
                response = await self.middleware.run_after_llm_call(response)

            if response.model:
                last_model = response.model
            if response.usage:
                has_usage = True
                for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    total_usage[k] += int(response.usage.get(k, 0))
                if self.budget_guard is not None:
                    self.budget_guard.record_usage(response.usage)
                    await self._enforce_budget()

            response_text = response.content or ""
            self.memory.add_message("assistant", response_text, tool_calls=response.tool_calls)

            if response_text:
                await self.event_bus.emit("on_response", response_text)

            if not response.tool_calls:
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                await self.event_bus.emit(
                    "on_telemetry",
                    {
                        "mode": "agentic",
                        "model": last_model,
                        "latency_ms": latency_ms,
                        "ttft_ms": latency_ms,
                        "usage": total_usage if has_usage else {},
                        "tool_calls_count": len(tool_timings),
                        "tool_timings": tool_timings,
                    },
                )
                return response_text

            for tool_call in response.tool_calls:
                tool_call_id = tool_call.get("id")
                func = tool_call.get("function", tool_call)
                name = func.get("name", "")
                args_str = func.get("arguments", "{}")

                try:
                    args = json.loads(args_str)
                except json.JSONDecodeError:
                    args = {}

                if self.budget_guard is not None:
                    self.budget_guard.record_tool_call(1)
                    await self._enforce_budget()
                t_tool = time.perf_counter()
                ok = True
                try:
                    await self.event_bus.emit("on_tool_call", name, args)
                    result = await self.tool_registry.execute(name, **args)
                    result_str = str(result)
                except Exception as e:
                    ok = False
                    result_str = f"Error: {str(e)}"
                    logger.error(f"Tool {name} failed: {e}")
                    if self.middleware is not None:
                        await self.middleware.run_on_error(e)
                if self.middleware is not None:
                    result_str = await self.middleware.run_before_tool_result(name, result_str)
                tool_timings.append(
                    {
                        "tool": name,
                        "duration_ms": round((time.perf_counter() - t_tool) * 1000.0, 2),
                        "ok": ok,
                    }
                )

                self.memory.add_message("tool", result_str, tool_call_id=tool_call_id)

        raise RuntimeError(
            f"Max iterations ({self.max_iterations}) reached without completing the task."
        )
