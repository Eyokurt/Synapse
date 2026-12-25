"""
Synapse Framework — Full-Feature End-to-End Test Scenario & Interactive Test Environment.

Usage:
  1) Automated 7-stage verification suite (no API key needed):
     uv run python examples/full_feature_test_harness.py --auto

  2) Interactive prompt environment (uses OPENAI_API_KEY from .env if present,
     wrapped in FallbackLLMAdapter, with live MCP server, delegation tool,
     structured Approval API prompt, and telemetry printout):
     uv run python examples/full_feature_test_harness.py
"""

import argparse
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

import numpy as np
from dotenv import load_dotenv

from pydantic import BaseModel

from synapse.audio.utils import SentenceStreamSplitter, calibrate_noise_floor, compute_rms
from synapse.audio.voice_session import VoiceSession
from synapse.config import SynapseConfig
from synapse.core.governance import BudgetExceededError
from synapse.core.security import (
    ApprovalAction,
    ApprovalDecision,
    ApprovalRequest,
    PermissionLevel,
)
from synapse.core.session import AgentSession
from synapse.core.store import SynapseStore
from synapse.llm.base import BaseLLMAdapter, LLMResponse
from synapse.llm.resilient_adapter import FallbackLLMAdapter
from synapse.tools.mcp_client import MCPServerConfig

DEMO_MCP_SERVER_CODE = """
import json, sys

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    method = msg.get("method")
    req_id = msg.get("id")
    if method == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2024-11-05", "capabilities": {}}}), flush=True)
    elif method == "tools/list":
        print(json.dumps({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": "add_numbers",
                        "description": "Add two integers via local stdio MCP server.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "a": {"type": "integer"},
                                "b": {"type": "integer"}
                            },
                            "required": ["a", "b"]
                        }
                    },
                    {
                        "name": "ping",
                        "description": "Return pong from the MCP server.",
                        "inputSchema": {"type": "object", "properties": {}}
                    }
                ]
            }
        }), flush=True)
    elif method == "tools/call":
        name = msg["params"]["name"]
        args = msg["params"].get("arguments", {})
        if name == "add_numbers":
            res = f"MCP sum = {int(args.get('a', 0)) + int(args.get('b', 0))}"
        else:
            res = "MCP pong!"
        print(json.dumps({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": res}]}
        }), flush=True)
"""


class _ScenarioFailingLLM(BaseLLMAdapter):
    async def generate(self, messages, tools=None) -> LLMResponse:
        raise RuntimeError("Simulated primary LLM outage")

    async def generate_stream(self, messages, tools=None) -> AsyncIterator[str]:
        raise RuntimeError("Simulated primary stream outage")
        yield ""  # pragma: no cover


class _ScenarioBackupLLM(BaseLLMAdapter):
    model = "scenario-backup-v1"

    async def generate(self, messages, tools=None) -> LLMResponse:
        return LLMResponse(
            content="Backup provider responded cleanly.",
            usage={"prompt_tokens": 42, "completion_tokens": 8, "total_tokens": 50},
            model=self.model,
        )

    async def generate_stream(self, messages, tools=None) -> AsyncIterator[str]:
        for tok in ["Synapse voice pipeline ", "is streaming live. ", "Barge-in is ready!"]:
            await asyncio.sleep(0.01)
            yield tok


class _MockSTT:
    async def transcribe(self, audio_data: np.ndarray, sample_rate: int) -> str:
        return "Test the streaming voice pipeline"


class _MockTTS:
    def __init__(self) -> None:
        self.sentences: List[str] = []

    async def synthesize(self, text: str) -> Tuple[int, np.ndarray]:
        self.sentences.append(text)
        return (16000, np.zeros(160, dtype=np.float32))


class _MockPlayer:
    def __init__(self) -> None:
        self.played = 0
        self.stopped = 0
        self.is_playing = False

    async def play_async(self, audio_data: np.ndarray, source_sr: Optional[int] = None) -> None:
        self.is_playing = True
        await asyncio.sleep(0.01)
        self.played += 1
        self.is_playing = False

    def stop(self) -> None:
        self.is_playing = False
        self.stopped += 1


async def run_automated_scenario() -> None:
    print("\n=== Synapse Full-Feature Automated Verification (11 Stages) ===\n")
    with tempfile.TemporaryDirectory(prefix="synapse_e2e_") as tmp:
        root = Path(tmp)
        data_dir = root / ".synapse"
        mcp_script = root / "demo_mcp.py"
        mcp_script.write_text(DEMO_MCP_SERVER_CODE, encoding="utf-8")

        # Stage 1: Audio Calibration & SentenceStreamSplitter
        quiet = np.full(512, 0.001, dtype=np.float32)
        cal = calibrate_noise_floor([quiet, quiet * 1.5], rms_multiplier=2.5)
        assert cal["recommended_min_rms"] > compute_rms(quiet)
        splitter = SentenceStreamSplitter(delimiters=[".", "!", "?"], min_chars=8)
        parts = splitter.push("Version 2.5 is ready. ") + splitter.push("Next sentence!")
        tail = splitter.flush()
        if tail:
            parts.append(tail)
        assert parts == ["Version 2.5 is ready.", "Next sentence!"]
        print(f"[PASS 1/11] Audio Calibration (min_rms={cal['recommended_min_rms']}) & SentenceStreamSplitter")

        # Stage 2: LLM Fallback + Retry
        cfg = SynapseConfig(llm_max_retries=1, llm_retry_base_delay_sec=0.0, voice_min_sentence_chars=8)
        fallbacks: List[Tuple[int, int]] = []
        resilient_llm = FallbackLLMAdapter(
            adapters=[_ScenarioFailingLLM(), _ScenarioBackupLLM()],
            config=cfg,
            on_fallback=lambda f, t, _e: fallbacks.append((f, t)),
        )
        r = await resilient_llm.generate([{"role": "user", "content": "ping"}])
        assert r.content == "Backup provider responded cleanly." and fallbacks == [(0, 1)]
        print("[PASS 2/11] FallbackLLMAdapter retry + provider failover")

        # Stage 3: VoiceSession + Sentence-Level Streaming TTS + Barge-In
        tts = _MockTTS()
        player = _MockPlayer()
        barge_events: List[Dict[str, Any]] = []
        v_session = AgentSession(
            llm=resilient_llm,
            stt_adapter=_MockSTT(),
            tts_adapter=tts,
            enable_terminal_tool=False,
            config=cfg,
        )
        v_session.event_bus.subscribe("on_barge_in", lambda p: barge_events.append(p))
        async with VoiceSession(session=v_session, player=player, config=cfg) as vs:
            user_txt, full_txt, spoken = await vs.handle_utterance(np.zeros(512, dtype=np.float32))
            assert len(spoken) == 2 and player.played == 2
            await vs.interrupt()
            assert len(barge_events) >= 1 and player.stopped >= 1
        print(f"[PASS 3/11] VoiceSession Streaming TTS ({len(spoken)} sentences) & Barge-In")

        # Stage 4-7: MCP Client + Structured Approval API + Subagent Delegation + Telemetry
        store = SynapseStore(str(data_dir))
        gcfg = store.load_global_config()
        gcfg["tools"]["mcp_servers"] = [
            MCPServerConfig(
                name="demo",
                transport="stdio",
                command=sys.executable,
                args=[str(mcp_script)],
                category="network",
            ).to_dict()
        ]
        store.save_global_config(gcfg)

        decisions = [
            ApprovalDecision(action=ApprovalAction.DENY, reason="Blocked by reviewer"),
            ApprovalDecision(action=ApprovalAction.ALLOW_SESSION),
        ]
        approval_log: List[str] = []
        telemetry_log: List[Dict[str, Any]] = []
        subagent_log: List[str] = []

        async def approval_handler(req: ApprovalRequest) -> ApprovalDecision:
            dec = decisions.pop(0)
            approval_log.append(f"{req.tool_name}:{dec.action.value}")
            return dec

        async with AgentSession(
            llm=resilient_llm,
            data_dir=str(data_dir),
            cwd=str(root),
            permission_level=PermissionLevel.SUPERVISED,
            builtins=["file_system", "system"],
            enable_terminal_tool=False,
            approval_handler=approval_handler,
            config=cfg,
        ) as session:
            session.event_bus.subscribe("on_telemetry", lambda p: telemetry_log.append(p))
            session.event_bus.subscribe("on_subagent_start", lambda p: subagent_log.append(p["permission_level"]))
            session.enable_delegation_tool(default_permission=PermissionLevel.READ_ONLY)

            # Stage 4: MCP discovery & execution
            mcp_res = await session.registry.execute("demo_add_numbers", a=19, b=23)
            assert mcp_res == "MCP sum = 42"
            print(f"[PASS 4/11] MCP Client stdio discovery & execution ({mcp_res})")

            # Stage 5: Structured Approval API (deny -> allow_session)
            target_file = str(root / "approval_test.txt")
            try:
                await session.registry.execute("write_file", filepath=target_file, content="denied")
                raise AssertionError("Expected PermissionError")
            except PermissionError:
                pass
            await session.registry.execute("write_file", filepath=target_file, content="allowed-1")
            await session.registry.execute("write_file", filepath=target_file, content="allowed-2")
            assert Path(target_file).read_text(encoding="utf-8") == "allowed-2"
            assert approval_log == ["write_file:deny", "write_file:allow_session"]
            print(f"[PASS 5/11] Structured Approval API ({approval_log})")

            # Stage 6: Subagent Delegation
            sub_reply = await session.spawn_subagent(
                "Summarize workspace", permission_level=PermissionLevel.READ_ONLY
            )
            assert sub_reply == "Backup provider responded cleanly."
            assert subagent_log == ["read_only"]
            print("[PASS 6/11] Isolated Subagent Delegation (read_only)")

            # Stage 7: Telemetry (agentic + stream)
            await session.chat("Hello telemetry", agentic_mode=False)
            _ = [t async for t in session.chat_stream("Stream telemetry")]
            assert any(t["mode"] == "chat" and t["usage"].get("total_tokens") == 50 for t in telemetry_log)
            assert any(t["mode"] == "stream" and t["ttft_ms"] >= 0 for t in telemetry_log)
            print(f"[PASS 7/11] Telemetry events captured ({len(telemetry_log)} events)")

            # Stage 8: Parallel Background Subagents + Config-Driven Model Catalog + Inbox
            cfg.models = {
                "fast": {"provider": "mock", "model": "gpt-4o-mini", "mock_response": "fast-worker-done"},
                "blocked": {"provider": "mock", "model": "o3-pro", "mock_response": "nope"},
            }
            cfg.allowed_subagent_models = ["fast"]
            from synapse.llm.model_registry import ModelCatalog
            session.model_catalog = ModelCatalog(cfg)
            sid1 = await session.spawn_background_subagent("task 1", role="w1", model="fast")
            sid2 = await session.spawn_background_subagent("task 2", role="w2", model="fast")
            try:
                await session.spawn_background_subagent("task 3", model="blocked")
                raise AssertionError("Expected disallowed model PermissionError")
            except PermissionError:
                pass
            await asyncio.gather(session.subagents.wait(sid1), session.subagents.wait(sid2))
            assert len(session.get_subagent_messages(sid1)) >= 2
            inbox = session.drain_inbox()
            assert len([m for m in inbox if m["kind"] == "completion"]) == 2
            print("[PASS 8/11] Parallel Background Subagents, ModelCatalog allowlist & Broker Inbox")

            # Stage 9: Shared Blackboard + BackgroundTaskManager + Unified Event Stream (SSE)
            stop_ev = asyncio.Event()
            sse_out: List[str] = []

            async def _collect():
                async for ev in session.stream_events(output_format="sse", stop_event=stop_ev):
                    sse_out.append(ev)

            collector = asyncio.create_task(_collect())
            await asyncio.sleep(0.02)
            await session.blackboard.set_state("stage", "9", author=session.session_id)
            session.set_permission(PermissionLevel.WORKSPACE_SAFE)
            bg_id = await session.start_background_command(
                f'"{sys.executable}" -c "print(\'bg-ok\')"', name="quick-bg"
            )
            bg_stat = await session.background_tasks.wait(bg_id, timeout=5.0)
            assert bg_stat["status"] == "completed"
            await asyncio.sleep(0.05)
            stop_ev.set()
            await collector
            assert any("event: on_blackboard_updated" in s for s in sse_out)
            print(f"[PASS 9/11] SessionBlackboard, BackgroundTaskManager & Unified SSE Stream ({len(sse_out)} events)")

            # Stage 10: Checkpoint & Time-Travel Rollback + MiddlewarePipeline
            chk_id = session.checkpoint("before-branch")
            await session.blackboard.set_state("stage", "mutated")
            await session.rewind(chk_id)
            assert session.blackboard.get_state("stage") == "9"
            session.middleware.add_after_llm_call(
                lambda r: LLMResponse(content=f"[mw] {r.content}", usage=r.usage, model=r.model)
            )
            mw_reply = await session.chat("mw test", agentic_mode=False)
            assert mw_reply.startswith("[mw] ")
            print("[PASS 10/11] Checkpoint/Rewind & Lifecycle MiddlewarePipeline")

            # Stage 11: Structured Output (Pydantic) & BudgetGuard
            class _MiniSchema(BaseModel):
                ok: bool
                score: int

            class _JsonLLM(BaseLLMAdapter):
                async def generate(self, messages, tools=None) -> LLMResponse:
                    return LLMResponse(
                        content='{"ok": true, "score": 99}',
                        usage={"prompt_tokens": 200, "completion_tokens": 50, "total_tokens": 250},
                    )

            budget_cfg = SynapseConfig(budget_max_tokens=100)
            async with AgentSession(llm=_JsonLLM(), cwd=str(root), enable_terminal_tool=False) as s_ok:
                parsed = await s_ok.chat_structured("return json", _MiniSchema)
                assert parsed.ok is True and parsed.score == 99
            async with AgentSession(llm=_JsonLLM(), cwd=str(root), enable_terminal_tool=False, config=budget_cfg) as s_lim:
                try:
                    await s_lim.chat("over budget", agentic_mode=False)
                    raise AssertionError("Expected BudgetExceededError")
                except BudgetExceededError:
                    pass
            print("[PASS 11/11] Structured Output (Pydantic) & BudgetGuard")

    print("\nALL 11 STAGES PASSED SUCCESSFULLY!\n")


async def run_interactive_environment() -> None:
    load_dotenv()
    env_root = Path.cwd() / ".synapse_test_env"
    data_dir = env_root / ".synapse"
    workspace_dir = env_root / "workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)

    mcp_script = env_root / "demo_mcp_server.py"
    mcp_script.write_text(DEMO_MCP_SERVER_CODE, encoding="utf-8")

    store = SynapseStore(str(data_dir))
    gcfg = store.load_global_config()
    gcfg["tools"]["mcp_servers"] = [
        MCPServerConfig(
            name="demo",
            transport="stdio",
            command=sys.executable,
            args=[str(mcp_script)],
            category="network",
        ).to_dict()
    ]
    store.save_global_config(gcfg)

    api_key = os.getenv("OPENAI_API_KEY")
    if api_key:
        from synapse.llm.openai_adapter import OpenAIAdapter
        llm: BaseLLMAdapter = FallbackLLMAdapter([OpenAIAdapter(api_key=api_key)])
        mode_label = f"OpenAIAdapter ({OpenAIAdapter(api_key=api_key).model}) + FallbackLLMAdapter"
    else:
        llm = FallbackLLMAdapter([_ScenarioBackupLLM()])
        mode_label = "Offline Mock BackupLLM (set OPENAI_API_KEY in .env for live LLM)"

    async def interactive_approval(req: ApprovalRequest) -> ApprovalDecision:
        print(f"\n[APPROVAL REQUIRED] tool={req.tool_name} category={req.category} args={req.args}")
        choice = await asyncio.to_thread(
            input, "Decision ([o]nce / [s]ession / [a]lways / [d]eny): "
        )
        c = choice.strip().lower()
        if c in ("o", "once"):
            return ApprovalDecision(ApprovalAction.ALLOW_ONCE)
        if c in ("s", "session"):
            return ApprovalDecision(ApprovalAction.ALLOW_SESSION)
        if c in ("a", "always"):
            return ApprovalDecision(ApprovalAction.ALLOW_ALWAYS)
        return ApprovalDecision(ApprovalAction.DENY, reason="Denied interactively")

    print("\n============================================================")
    print(" Synapse Interactive Test Environment Ready")
    print(f" LLM:       {mode_label}")
    print(f" Workspace: {workspace_dir}")
    print(f" Data Dir:  {data_dir}")
    print(" Commands:  /stream <msg> | /subagent <task> | /perm <profile> | /auto | /exit")
    print("============================================================\n")

    async with AgentSession(
        llm=llm,
        session_id="interactive-test",
        data_dir=str(data_dir),
        cwd=str(workspace_dir),
        permission_level=PermissionLevel.SUPERVISED,
        builtins=["file_system", "system"],
        enable_terminal_tool=True,
        approval_handler=interactive_approval,
    ) as session:
        session.enable_delegation_tool(default_permission=PermissionLevel.READ_ONLY)
        session.event_bus.subscribe(
            "on_telemetry",
            lambda p: print(
                f"\n[telemetry] mode={p['mode']} latency={p['latency_ms']}ms "
                f"ttft={p['ttft_ms']}ms tools={p['tool_calls_count']} usage={p['usage']}"
            ),
        )
        session.event_bus.subscribe(
            "on_tool_call",
            lambda name, args: print(f"\n[tool_call] {name}({args})"),
        )
        session.event_bus.subscribe(
            "on_security_event",
            lambda p: print(f"[security] tool={p['tool']} allowed={p['allowed']} reason={p['reason']}"),
        )

        print(f"Loaded tools ({len(session.registry.tools)}): {sorted(session.registry.tools.keys())}\n")

        while True:
            try:
                user_input = (await asyncio.to_thread(input, "you> ")).strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not user_input:
                continue
            if user_input in ("/exit", "/quit"):
                break
            if user_input == "/auto":
                await run_automated_scenario()
                continue
            if user_input.startswith("/perm "):
                new_level = user_input.split(" ", 1)[1].strip()
                session.set_permission(new_level)
                print(f"[permission] switched to '{new_level}'")
                continue
            if user_input.startswith("/subagent "):
                task = user_input.split(" ", 1)[1].strip()
                res = await session.spawn_subagent(task, permission_level=PermissionLevel.READ_ONLY)
                print(f"\nsubagent> {res}\n")
                continue
            if user_input.startswith("/stream "):
                prompt = user_input.split(" ", 1)[1].strip()
                print("assistant (sentences)> ")
                async for sentence in session.chat_stream_sentences(prompt):
                    print(f"  [TTS chunk] {sentence}")
                print()
                continue

            reply = await session.chat(user_input, agentic_mode=True)
            print(f"\nassistant> {reply}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Synapse full-feature test scenario & environment")
    parser.add_argument("--auto", action="store_true", help="Run the 7-stage automated verification suite")
    args = parser.parse_args()
    if args.auto:
        asyncio.run(run_automated_scenario())
    else:
        asyncio.run(run_interactive_environment())


if __name__ == "__main__":
    main()
