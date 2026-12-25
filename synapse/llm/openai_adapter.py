import os
from typing import Any, AsyncIterator, Dict, List, Optional
from openai import AsyncOpenAI

from synapse.llm.base import BaseLLMAdapter, LLMResponse

from synapse.config import SynapseConfig, default_config

class OpenAIAdapter(BaseLLMAdapter):
    def __init__(
        self,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
        config: Optional[SynapseConfig] = None,
    ):
        self.config = config or default_config
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY")
        if not self.api_key:
            raise ValueError("OPENAI_API_KEY environment variable is not set and no api_key was provided")
        self.client = AsyncOpenAI(api_key=self.api_key)
        self.model = model or self.config.default_openai_model
        self.reasoning_effort = (
            reasoning_effort if reasoning_effort is not None else self.config.openai_reasoning_effort
        )

    @staticmethod
    def _format_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        formatted_messages = []
        for msg in messages:
            formatted: Dict[str, Any] = {"role": msg["role"], "content": msg.get("content", "")}
            if "tool_calls" in msg and msg["tool_calls"]:
                formatted["tool_calls"] = [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc["name"],
                            "arguments": tc["arguments"],
                        },
                    }
                    for tc in msg["tool_calls"]
                ]
            if "tool_call_id" in msg:
                formatted["tool_call_id"] = msg["tool_call_id"]
            formatted_messages.append(formatted)
        return formatted_messages

    async def generate(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None
    ) -> LLMResponse:
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": self._format_messages(messages),
        }
        if tools:
            kwargs["tools"] = tools
        if self.reasoning_effort is not None:
            kwargs["reasoning_effort"] = self.reasoning_effort

        response = await self.client.chat.completions.create(**kwargs)
        message = response.choices[0].message
        
        tool_calls = None
        if message.tool_calls:
            tool_calls = []
            for tc in message.tool_calls:
                tool_calls.append({
                    "id": tc.id,
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                })

        usage = None
        if getattr(response, "usage", None) is not None:
            u = response.usage
            if isinstance(getattr(u, "prompt_tokens", None), int):
                usage = {
                    "prompt_tokens": int(u.prompt_tokens),
                    "completion_tokens": int(getattr(u, "completion_tokens", 0) or 0),
                    "total_tokens": int(getattr(u, "total_tokens", 0) or 0),
                }

        return LLMResponse(
            content=message.content,
            tool_calls=tool_calls,
            usage=usage,
            model=self.model,
        )

    async def generate_stream(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> AsyncIterator[str]:
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": self._format_messages(messages),
            "stream": True,
        }
        if tools:
            kwargs["tools"] = tools
        if self.reasoning_effort is not None:
            kwargs["reasoning_effort"] = self.reasoning_effort

        stream = await self.client.chat.completions.create(**kwargs)
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
