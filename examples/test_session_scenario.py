"""
End-to-end AgentSession test scenario:
Tests normal chat, get_current_time, write_file, grep_search, edit_file,
and per-session isolated terminal streaming (run_command + on_terminal_output).
"""

import asyncio
import os
import tempfile
from dotenv import load_dotenv

from synapse.core.session import AgentSession
from synapse.llm.openai_adapter import OpenAIAdapter
from synapse.tools.terminal import TerminalChunk

load_dotenv()

SYSTEM_PROMPT = (
    "You are an autonomous coding assistant running inside an isolated Synapse AgentSession. "
    "Always use the provided tools (write_file, edit_file, read_file, grep_search, find_files, "
    "get_current_time, run_command) to complete tasks. Keep final responses brief."
)


async def main() -> None:
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY not found in .env or environment.")

    with tempfile.TemporaryDirectory(prefix="synapse_ide_test_") as workdir:
        demo_file = os.path.join(workdir, "calc.py")
        llm = OpenAIAdapter(model="gpt-4o-mini")

        async with AgentSession(
            llm=llm,
            session_id="ide-scenario-01",
            system_prompt=SYSTEM_PROMPT,
            cwd=workdir,
            builtins=["file_system", "system"],
            enable_terminal_tool=True,
        ) as session:
            async def on_tool_call(name: str, args: dict) -> None:
                print(f"  [tool] {name}({args})")

            async def on_terminal_output(chunk: TerminalChunk) -> None:
                print(f"  [stream:{chunk.session_id}:{chunk.stream}] {chunk.line}")

            session.event_bus.subscribe("on_tool_call", on_tool_call)
            session.event_bus.subscribe("on_terminal_output", on_terminal_output)

            prompts = [
                "1) Kisaca merhaba de ve su anki saati (Europe/Istanbul) soyle.",
                f"2) {demo_file} dosyasini olustur; icine add(a, b) fonksiyonu yaz (a + b dondursun) ve altinda print('SUM:', add(2, 3)) calistirsin.",
                f"3) {workdir} icinde 'def add' ifadesini grep_search ile ara.",
                f"4) {demo_file} dosyasini edit_file ile duzenle: add(2, 3) yerine add(10, 25) yaz.",
                f"5) Session terminalinde `python {demo_file}` komutunu run_command ile calistir ve ciktisini soyle.",
            ]

            for prompt in prompts:
                print(f"\n=== USER: {prompt}")
                reply = await session.chat(prompt, agentic_mode=True)
                print(f"AGENT> {reply}")


if __name__ == "__main__":
    asyncio.run(main())
