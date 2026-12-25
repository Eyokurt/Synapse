"""
Full-Access Wakeword-Triggered Voice Assistant powered by Synapse.

Pipeline:
    Mic (AudioStreamer) -> Wakeword (TFLiteMFEDetector) -> SileroVAD (VoiceLoop)
    -> OpenAISTTAdapter -> AgentSession (FULL_ACCESS, tools + terminal)
    -> OpenAITTSAdapter -> AudioPlayer

Usage:
    uv run python examples/voice_full_access_demo.py
    uv run python examples/voice_full_access_demo.py --model gpt-5.6-luna --threshold 0.75
"""

import argparse
import asyncio
import os
import sys
from dotenv import load_dotenv

from synapse.audio.player import AudioPlayer
from synapse.audio.stt.openai_stt import OpenAISTTAdapter
from synapse.audio.tts.openai_tts import OpenAITTSAdapter
from synapse.audio.voice_loop import VoiceLoop
from synapse.audio.wakeword import TFLiteMFEDetector
from synapse.config import SynapseConfig
from synapse.core.security import PermissionLevel
from synapse.core.session import AgentSession
from synapse.llm.openai_adapter import OpenAIAdapter
from synapse.tools.terminal import TerminalChunk

load_dotenv()


def _drain_streamer_queue(voice_loop: VoiceLoop) -> None:
    """Flush buffered mic audio captured while TTS was speaking to avoid echo/self-trigger."""
    q = voice_loop.streamer.audio_queue
    while not q.empty():
        try:
            q.get_nowait()
        except Exception:
            break


def main() -> None:
    parser = argparse.ArgumentParser(description="Synapse Full-Access Wakeword Voice Assistant")
    parser.add_argument("--model", default="gpt-5.6-luna", help="OpenAI LLM model name")
    parser.add_argument("--reasoning-effort", default="none", help="OpenAI reasoning_effort (e.g. none, low, medium)")
    parser.add_argument("--wakeword-model", default="assets/models/centrumkws.lite", help="TFLite KWS model path")
    parser.add_argument("--threshold", type=float, default=0.75, help="Wakeword detection threshold")
    parser.add_argument("--target-class", type=int, default=0, help="Target class index in KWS model")
    parser.add_argument("--voice", default="alloy", help="OpenAI TTS voice (alloy, echo, fable, onyx, nova, shimmer)")
    parser.add_argument("--language", default="tr", help="STT language code (default: tr)")
    parser.add_argument("--data-dir", default=".synapse", help="Synapse store directory")
    parser.add_argument("--session-id", default="voice-full-access", help="Session ID")
    args = parser.parse_args()

    if not os.getenv("OPENAI_API_KEY"):
        print("Error: OPENAI_API_KEY is not set in .env or environment.", file=sys.stderr)
        sys.exit(1)

    if not os.path.exists(args.wakeword_model):
        print(f"Error: Wakeword model not found at {args.wakeword_model}", file=sys.stderr)
        sys.exit(1)

    config = SynapseConfig(
        wakeword_threshold=args.threshold,
        global_memory_enabled=True,
        openai_reasoning_effort=args.reasoning_effort if args.model.startswith("gpt-5") else None,
    )

    # 1. Core Async Session (FULL_ACCESS + builtins + isolated terminal + global memory)
    llm = OpenAIAdapter(model=args.model, config=config)
    stt = OpenAISTTAdapter(language=args.language)
    tts = OpenAITTSAdapter(voice=args.voice)
    player = AudioPlayer(config=config)

    # Dedicated event loop for bridging sync VoiceLoop callbacks -> async AgentSession
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    session = AgentSession(
        llm=llm,
        session_id=args.session_id,
        cwd=os.getcwd(),
        data_dir=args.data_dir,
        builtins=["file_system", "system", "web_search"],
        enable_terminal_tool=True,
        permission_level=PermissionLevel.FULL_ACCESS,
        config=config,
    )
    session.add_system_prompt(
        "Sen sesli kontrol edilen bir asistansin. Yanitlarin kisa, dogal ve sesli okunmaya uygun olsun.",
        key="voice_mode",
    )

    async def on_tool_call(name: str, tool_args: dict):
        print(f"  [tool] {name}({tool_args})")

    async def on_terminal_output(chunk: TerminalChunk):
        print(f"  [terminal:{chunk.stream}] {chunk.line}")

    session.event_bus.subscribe("on_tool_call", on_tool_call)
    session.event_bus.subscribe("on_terminal_output", on_terminal_output)

    # 2. Wakeword + VoiceLoop (Silero VAD v5)
    wakeword = TFLiteMFEDetector(
        model_path=args.wakeword_model,
        threshold=args.threshold,
        target_class_index=args.target_class,
        config=config,
    )
    voice_loop = VoiceLoop(config=config, wakeword=wakeword)

    def on_wakeword(res):
        print(f"\n[WAKEWORD] Tetiklendi! (score={res.score:.3f}) — Dinliyorum...")

    def on_speech_start():
        print("[VAD] Konusma algilandi...")

    def on_speech_end(audio_data):
        print("[STT] Yazıya çevriliyor...")

        async def _handle_turn():
            user_text = await stt.transcribe(audio_data, config.audio_sample_rate)
            if not user_text.strip():
                print("[STT] Boş ses, atlandı.")
                return
            print(f"YOU> {user_text}")
            reply = await session.chat(user_text, agentic_mode=True)
            print(f"SYNAPSE> {reply}")
            if reply.strip():
                sr, wav_audio = await tts.synthesize(reply)
                player.play(wav_audio, source_sr=sr, blocking=True)

        try:
            loop.run_until_complete(_handle_turn())
        except Exception as exc:
            print(f"[ERROR] {exc}")
        finally:
            _drain_streamer_queue(voice_loop)
            wakeword.reset()
            print("\n[IDLE] Wakeword bekleniyor...")

    voice_loop.on_wakeword_detected = on_wakeword
    voice_loop.on_speech_start = on_speech_start
    voice_loop.on_speech_end = on_speech_end

    print(
        f"Synapse Voice Assistant hazir | model={args.model} | "
        f"permission=FULL_ACCESS | wakeword={args.wakeword_model}"
    )
    print("Wakeword bekleniyor... (Çıkmak için Ctrl+C)\n")
    try:
        voice_loop.start()
    finally:
        loop.run_until_complete(session.close())
        loop.close()


if __name__ == "__main__":
    main()
