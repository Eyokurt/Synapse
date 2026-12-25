import asyncio
import queue
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple
import numpy as np
import pytest

from synapse.audio.utils import SentenceStreamSplitter, calibrate_noise_floor, compute_rms
from synapse.audio.voice_loop import VoiceLoop
from synapse.audio.voice_session import VoiceSession
from synapse.config import SynapseConfig
from synapse.core.session import AgentSession
from synapse.llm.base import BaseLLMAdapter, LLMResponse


class StreamingMockLLM(BaseLLMAdapter):
    def __init__(self, tokens: List[str], delay: float = 0.0):
        self.tokens = tokens
        self.delay = delay

    async def generate(
        self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None
    ) -> LLMResponse:
        return LLMResponse(content="".join(self.tokens))

    async def generate_stream(
        self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None
    ) -> AsyncIterator[str]:
        for tok in self.tokens:
            if self.delay:
                await asyncio.sleep(self.delay)
            yield tok


class DummySTT:
    def __init__(self, text: str = "hello synapse"):
        self.text = text
        self.calls: List[Tuple[int, int]] = []

    async def transcribe(self, audio_data: np.ndarray, sample_rate: int) -> str:
        self.calls.append((len(audio_data), sample_rate))
        return self.text


class DummyTTS:
    def __init__(self, delay: float = 0.0):
        self.delay = delay
        self.spoken: List[str] = []

    async def synthesize(self, text: str) -> Tuple[int, np.ndarray]:
        if self.delay:
            await asyncio.sleep(self.delay)
        self.spoken.append(text)
        return (16000, np.zeros(160, dtype=np.float32))


class DummyPlayer:
    def __init__(self, delay: float = 0.0):
        self.delay = delay
        self.is_playing = False
        self.played_count = 0
        self.stopped_count = 0

    async def play_async(self, audio_data: np.ndarray, source_sr: Optional[int] = None) -> None:
        self.is_playing = True
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            self.played_count += 1
        finally:
            self.is_playing = False

    def stop(self) -> None:
        self.is_playing = False
        self.stopped_count += 1


class FakeStreamer:
    def __init__(self, chunks: List[np.ndarray]):
        self._q: "queue.Queue[np.ndarray]" = queue.Queue()
        for c in chunks:
            self._q.put(c)
        self.started = False
        self.stopped = False
        self.flushed = 0

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def flush(self) -> int:
        self.flushed += 1
        return 0

    def get_chunk(self, timeout: Optional[float] = None) -> np.ndarray:
        return self._q.get(timeout=timeout)


class FakeVAD:
    def __init__(self, flags: List[bool]):
        self._flags = list(flags)

    def is_speech(self, chunk: np.ndarray) -> bool:
        if self._flags:
            return self._flags.pop(0)
        return False


def test_sentence_stream_splitter_handles_decimals_and_flush():
    splitter = SentenceStreamSplitter(delimiters=[".", "!", "?"], min_chars=8)
    out = []
    for tok in ["Pi is 3.", "14 roughly. ", "Second sentence! ", "Tail part"]:
        out.extend(splitter.push(tok))
    tail = splitter.flush()
    if tail:
        out.append(tail)

    assert out == ["Pi is 3.14 roughly.", "Second sentence!", "Tail part"]


def test_compute_rms_and_calibrate_noise_floor():
    quiet = np.full(512, 0.001, dtype=np.float32)  # ~32.77 PCM16 RMS
    assert 30.0 < compute_rms(quiet) < 35.0

    report = calibrate_noise_floor([quiet, quiet * 2.0], rms_multiplier=2.5)
    assert report["chunks_analyzed"] == 2.0
    assert report["ambient_peak_rms"] > report["ambient_mean_rms"]
    assert report["recommended_min_rms"] >= report["ambient_mean_rms"] * 2.5


@pytest.mark.asyncio
async def test_agent_session_forwards_stt_tts_and_streams_sentences():
    llm = StreamingMockLLM(["First sentence here. ", "Second one works!"])
    stt = DummySTT("turn on lights")
    tts = DummyTTS()

    async with AgentSession(llm=llm, stt_adapter=stt, tts_adapter=tts, enable_terminal_tool=False) as session:
        user_txt, ai_txt, tts_audio = await session.process_audio(
            np.zeros(512, dtype=np.float32), agentic_mode=False
        )
        assert user_txt == "turn on lights"
        assert "First sentence here." in ai_txt
        assert tts_audio is not None

        sentences = [s async for s in session.chat_stream_sentences("say two sentences")]
        assert sentences == ["First sentence here.", "Second one works!"]


@pytest.mark.asyncio
async def test_voice_session_streaming_tts_and_barge_in():
    cfg = SynapseConfig(
        voice_streaming_tts_enabled=True,
        voice_min_sentence_chars=8,
        voice_barge_in_enabled=True,
        vad_silence_duration_ms=32,
        audio_chunk_duration_ms=32,
    )
    llm = StreamingMockLLM(["Hello there, friend. ", "How can I help today?"])
    stt = DummySTT("hello")
    tts = DummyTTS()
    player = DummyPlayer()

    transcripts: List[str] = []
    tts_events: List[str] = []
    barge_ins: List[Dict[str, Any]] = []

    session = AgentSession(
        llm=llm, stt_adapter=stt, tts_adapter=tts, enable_terminal_tool=False, config=cfg
    )
    session.event_bus.subscribe("on_voice_transcript", lambda p: transcripts.append(p["text"]))
    session.event_bus.subscribe("on_tts_sentence", lambda p: tts_events.append(p["sentence"]))
    session.event_bus.subscribe("on_barge_in", lambda p: barge_ins.append(p))

    async with VoiceSession(session=session, player=player, config=cfg) as vs:
        user_text, full_text, spoken = await vs.handle_utterance(np.zeros(512, dtype=np.float32))
        assert user_text == "hello"
        assert full_text == "Hello there, friend. How can I help today?"
        assert spoken == ["Hello there, friend.", "How can I help today?"]
        assert transcripts == ["hello"]
        assert tts_events == ["Hello there, friend.", "How can I help today?"]
        assert player.played_count == 2

    # Test barge-in via async VoiceLoop while speaking=True
    chunks = [np.ones(512, dtype=np.float32) * 0.5, np.zeros(512, dtype=np.float32)]
    streamer = FakeStreamer(chunks)
    vad = FakeVAD([True, False])
    loop = VoiceLoop(config=cfg, vad=vad, streamer=streamer)

    stop_event = asyncio.Event()
    barge_triggered = False

    def _on_barge():
        nonlocal barge_triggered
        barge_triggered = True
        stop_event.set()

    loop.on_barge_in = _on_barge
    await loop.start_async(stop_event=stop_event, is_speaking_fn=lambda: True, poll_timeout_sec=0.01)

    assert barge_triggered is True
    assert streamer.started and streamer.stopped
    assert streamer.flushed >= 1
