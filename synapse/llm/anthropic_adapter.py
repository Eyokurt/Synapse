import json
from typing import Any, AsyncIterator, Dict, List, Optional
from anthropic import AsyncAnthropic
from synapse.llm.base import BaseLLMAdapter, LLMResponse
from synapse.config import SynapseConfig, default_config


class AnthropicAdapter(BaseLLMAdapter):
    """
    Adapter for Anthropic Claude models.
    Automatically maps OpenAI-style message and tool formats to Anthropic formats,
    supporting both standard generation and native token streaming.
    """

    def __init__(
        self,
        api_key: str,
        model: Optional[str] = None,
        max_tokens: int = 1024,
        config: Optional[SynapseConfig] = None,
    ):
        self.config = config or default_config
        self.client = AsyncAnthropic(api_key=api_key)
        self.model = model or self.config.default_anthropic_model
        self.max_tokens = max_tokens

    def _build_request_kwargs(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        system_prompt = ""
        anthropic_messages: List[Dict[str, Any]] = []

        for msg in messages:
            if msg["role"] == "system":
                system_prompt += msg.get("content", "") + "\n"
            elif msg["role"] == "user":
                anthropic_messages.append({"role": "user", "content": msg.get("content", "")})
            elif msg["role"] == "assistant":
                if msg.get("tool_calls"):
                    content: List[Dict[str, Any]] = []
                    if msg.get("content"):
                        content.append({"type": "text", "text": msg["content"]})
                    for tc in msg["tool_calls"]:
                        fn = tc.get("function", tc)
                        args = fn.get("arguments", "{}")
                        if isinstance(args, str):
                            try:
                                args = json.loads(args)
                            except json.JSONDecodeError:
                                args = {}
                        content.append(
                            {
                                "type": "tool_use",
                                "id": tc["id"],
                                "name": fn["name"],
                                "input": args,
                            }
                        )
                    anthropic_messages.append({"role": "assistant", "content": content})
                else:
                    anthropic_messages.append(
                        {"role": "assistant", "content": msg.get("content", "")}
                    )
            elif msg["role"] == "tool":
                anthropic_messages.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": msg.get("tool_call_id", ""),
                                "content": str(msg.get("content", "")),
                            }
                        ],
                    }
                )

        anthropic_tools = []
        if tools:
            for t in tools:
                func = t.get("function", {})
                anthropic_tools.append(
                    {
                        "name": func.get("name", ""),
                        "description": func.get("description", ""),
                        "input_schema": func.get(
                            "parameters", {"type": "object", "properties": {}}
                        ),
                    }
                )

        kwargs: Dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": anthropic_messages,
        }
        if system_prompt:
            kwargs["system"] = system_prompt.strip()
        if anthropic_tools:
            kwargs["tools"] = anthropic_tools
        return kwargs

    async def generate(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> LLMResponse:
        kwargs = self._build_request_kwargs(messages, tools)
        response = await self.client.messages.create(**kwargs)

        text_content = None
        tool_calls = []

        for block in response.content:
            if block.type == "text":
                text_content = block.text
            elif block.type == "tool_use":
                tool_calls.append(
                    {
                        "id": block.id,
                        "type": "function",
                        "function": {
                            "name": block.name,
                            "arguments": json.dumps(block.input),
                        },
                    }
                )

        usage = None
        if getattr(response, "usage", None) is not None:
            u = response.usage
            in_tok = getattr(u, "input_tokens", None)
            out_tok = getattr(u, "output_tokens", None)
            if isinstance(in_tok, int) and isinstance(out_tok, int):
                usage = {
                    "prompt_tokens": in_tok,
                    "completion_tokens": out_tok,
                    "total_tokens": in_tok + out_tok,
                }

        return LLMResponse(
            content=text_content,
            tool_calls=tool_calls if tool_calls else None,
            usage=usage,
            model=self.model,
        )

    async def generate_stream(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> AsyncIterator[str]:
        kwargs = self._build_request_kwargs(messages, tools)
        async with self.client.messages.stream(**kwargs) as stream:
            async for text in stream.text_stream:
                if text:
                    yield text
