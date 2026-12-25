import asyncio
import inspect
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Sequence

from synapse.config import SynapseConfig, default_config
from synapse.llm.base import BaseLLMAdapter, LLMResponse


class FallbackLLMAdapter(BaseLLMAdapter):
    """
    Resilient LLM adapter wrapper providing config-driven exponential backoff retries
    and ordered provider/model fallback (e.g. OpenAI -> Anthropic -> Ollama).
    """

    def __init__(
        self,
        adapters: Sequence[BaseLLMAdapter],
        config: Optional[SynapseConfig] = None,
        max_retries: Optional[int] = None,
        base_delay_sec: Optional[float] = None,
        backoff_multiplier: Optional[float] = None,
        on_fallback: Optional[Callable[[int, int, Exception], Any]] = None,
    ) -> None:
        if not adapters:
            raise ValueError("FallbackLLMAdapter requires at least one LLM adapter.")
        self.adapters = list(adapters)
        self.config = config or default_config
        self.max_retries = (
            max_retries if max_retries is not None else self.config.llm_max_retries
        )
        self.base_delay_sec = (
            base_delay_sec
            if base_delay_sec is not None
            else self.config.llm_retry_base_delay_sec
        )
        self.backoff_multiplier = (
            backoff_multiplier
            if backoff_multiplier is not None
            else self.config.llm_retry_backoff_multiplier
        )
        self.on_fallback = on_fallback

    async def _notify_fallback(self, from_idx: int, to_idx: int, exc: Exception) -> None:
        if self.on_fallback is None:
            return
        res = self.on_fallback(from_idx, to_idx, exc)
        if inspect.isawaitable(res):
            await res

    async def generate(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> LLMResponse:
        last_exc: Optional[Exception] = None
        candidates = self.adapters if self.config.llm_fallback_enabled else self.adapters[:1]

        for idx, adapter in enumerate(candidates):
            for attempt in range(self.max_retries + 1):
                try:
                    return await adapter.generate(messages=messages, tools=tools)
                except Exception as exc:
                    last_exc = exc
                    if attempt < self.max_retries:
                        delay = self.base_delay_sec * (self.backoff_multiplier ** attempt)
                        if delay > 0:
                            await asyncio.sleep(delay)
            if idx + 1 < len(candidates) and last_exc is not None:
                await self._notify_fallback(idx, idx + 1, last_exc)

        assert last_exc is not None
        raise last_exc

    async def generate_stream(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> AsyncIterator[str]:
        last_exc: Optional[Exception] = None
        candidates = self.adapters if self.config.llm_fallback_enabled else self.adapters[:1]

        for idx, adapter in enumerate(candidates):
            for attempt in range(self.max_retries + 1):
                yielded_any = False
                try:
                    async for token in adapter.generate_stream(messages=messages, tools=tools):
                        yielded_any = True
                        yield token
                    return
                except Exception as exc:
                    last_exc = exc
                    if yielded_any:
                        # Stream already started emitting to caller; do not duplicate partial text
                        raise
                    if attempt < self.max_retries:
                        delay = self.base_delay_sec * (self.backoff_multiplier ** attempt)
                        if delay > 0:
                            await asyncio.sleep(delay)
            if idx + 1 < len(candidates) and last_exc is not None:
                await self._notify_fallback(idx, idx + 1, last_exc)

        assert last_exc is not None
        raise last_exc
