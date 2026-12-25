"""
Interactive Coding IDE-style Assistant built strictly with Synapse library primitives.

Usage:
    uv run python examples/coding_assistant_demo.py --provider ollama --model llama3
    uv run python examples/coding_assistant_demo.py --provider openai --model gpt-4o-mini
    uv run python examples/coding_assistant_demo.py --provider anthropic --model claude-3-haiku-20240307
    uv run python examples/coding_assistant_demo.py --provider mock
"""

import argparse
import asyncio
import os
from dotenv import load_dotenv

from synapse.core.engine import AgentEngine
from synapse.core.event_bus import EventBus
from synapse.core.memory import Memory
from synapse.llm.anthropic_adapter import AnthropicAdapter
from synapse.llm.mock_adapter import MockAdapter
from synapse.llm.ollama_adapter import OllamaAdapter
from synapse.llm.openai_adapter import OpenAIAdapter
from synapse.tools.registry import ToolRegistry

load_dotenv()

SYSTEM_PROMPT = (
    "You are a concise, practical coding assistant inside an IDE. "
    "Use the available file_system, system, and web_search tools when inspecting files, "
    "editing code, or running Python snippets. For normal questions, answer directly."
)


def build_llm(provider: str, model: str | None):
    if provider == "openai":
        return OpenAIAdapter(model=model or "gpt-4o-mini")
    if provider == "anthropic":
        return AnthropicAdapter(model=model or "claude-3-haiku-20240307")
    if provider == "ollama":
        return OllamaAdapter(model=model or "llama3")
    if provider == "mock":
        return MockAdapter(
            responses=[
                "Merhaba! Synapse coding asistanı hazır (mock mod).",
            ]
        )
    raise ValueError(f"Unsupported provider: {provider}")


async def run_repl(provider: str, model: str | None, max_iterations: int) -> None:
    memory = Memory()
    memory.add_message("system", SYSTEM_PROMPT)

    event_bus = EventBus()
    registry = ToolRegistry()
    registry.register_builtins(["file_system", "system", "web_search"])

    async def on_tool_call(name: str, args: dict) -> None:
        print(f"  [tool] {name}({args})")

    event_bus.subscribe("on_tool_call", on_tool_call)

    llm = build_llm(provider, model)
    agent = AgentEngine(
        llm=llm,
        memory=memory,
        event_bus=event_bus,
        tool_registry=registry,
        max_iterations=max_iterations,
    )

    tool_names = [s["function"]["name"] for s in registry.get_schemas()]
    print(f"Synapse Coding Assistant ({provider}) | Tools: {', '.join(tool_names)}")
    print("Type 'exit' or 'quit' to stop.\n")

    while True:
        try:
            user_input = input("You> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            break

        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit"}:
            break

        try:
            reply = await agent.process(user_input, agentic_mode=True)
            print(f"Synapse> {reply}\n")
        except Exception as exc:
            print(f"[Error] {exc}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Synapse Coding Assistant REPL")
    parser.add_argument(
        "--provider",
        choices=["ollama", "openai", "anthropic", "mock"],
        default="openai" if os.getenv("OPENAI_API_KEY") else "ollama",
        help="LLM provider to use",
    )
    parser.add_argument("--model", default=None, help="Override default model name")
    parser.add_argument("--max-iterations", type=int, default=10, help="Max agentic tool iterations")
    args = parser.parse_args()

    asyncio.run(run_repl(args.provider, args.model, args.max_iterations))


if __name__ == "__main__":
    main()
