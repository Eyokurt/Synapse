import asyncio
from typing import Any, List, Optional, Tuple
import numpy as np

from synapse.audio.utils import SentenceStreamSplitter
from synapse.audio.voice_loop import VoiceLoop
from synapse.audio.wakeword.base import BaseWakeWordDetector
from synapse.config import SynapseConfig
from synapse.core.session import AgentSession


class VoiceSession:
    """
    High-level library wrapper unifying:
    WakeWord + async VoiceLoop + AudioStreamer.flush() + STT + AgentSession + Sentence-Level Streaming TTS + AudioPlayer + Barge-In.

    All components are injectable for custom pipelines or headless testing.
    """

    def __init__(
        self,
        session: AgentSession,
        stt_adapter: Optional[Any] = None,
        tts_adapter: Optional[Any] = None,
        wakeword: Optional[BaseWakeWordDetector] = None,
        player: Optional[Any] = None,
        voice_loop: Optional[VoiceLoop] = None,
        agentic_mode: bool = False,
        config: Optional[SynapseConfig] = None,
    ) -> None:
        self.session = session
        self.config = config or session.config
        self.stt_adapter = stt_adapter or session.stt_adapter
        self.tts_adapter = tts_adapter or session.tts_adapter
        self.wakeword = wakeword
        self.agentic_mode = agentic_mode

        if player is not None:
            self.player = player
        elif self.tts_adapter is not None:
            from synapse.audio.player import AudioPlayer
            self.player = AudioPlayer(config=self.config)
        else:
            self.player = None

        self.voice_loop = voice_loop
        self._stop_event = asyncio.Event()
        self._speaking = False
        self._active_response_task: Optional[asyncio.Task] = None

    @property
    def is_speaking(self) -> bool:
        return self._speaking or bool(self.player and getattr(self.player, "is_playing", False))

    async def interrupt(self) -> None:
        """
        Barge-in handler: immediately cancel any in-flight LLM/TTS playback task,
        stop the AudioPlayer, and emit `on_barge_in`.
        """
        self._speaking = False
        if self.player is not None:
            self.player.stop()

        if self._active_response_task and not self._active_response_task.done():
            self._active_response_task.cancel()
            try:
                await self._active_response_task
            except asyncio.CancelledError:
                pass
            self._active_response_task = None

        await self.session.event_bus.emit(
            "on_barge_in",
            {"session_id": self.session.session_id},
        )

    async def _play_audio(self, sample_rate: int, audio: np.ndarray) -> None:
        if self.player is None:
            return
        if hasattr(self.player, "play_async"):
            await self.player.play_async(audio, source_sr=sample_rate)
        else:
            await asyncio.to_thread(self.player.play, audio, sample_rate, True)

    async def handle_utterance(
        self,
        audio_data: np.ndarray,
        sample_rate: Optional[int] = None,
        agentic_mode: Optional[bool] = None,
    ) -> Tuple[str, str, List[str]]:
        """
        Process a single captured speech utterance:
        STT -> AgentSession (streaming or agentic) -> Sentence-Level Streaming TTS -> AudioPlayer.

        Returns:
            (user_text, full_response_text, spoken_sentences)
        """
        if self.stt_adapter is None:
            raise ValueError("VoiceSession requires an stt_adapter.")

        sr = sample_rate or self.config.audio_sample_rate
        user_text = await self.stt_adapter.transcribe(audio_data, sr)
        if not user_text or not user_text.strip():
            return ("", "", [])

        await self.session.event_bus.emit(
            "on_voice_transcript",
            {"session_id": self.session.session_id, "text": user_text},
        )

        use_agentic = self.agentic_mode if agentic_mode is None else agentic_mode
        spoken_sentences: List[str] = []

        # Streaming TTS path: overlap LLM token generation with sentence-by-sentence TTS playback
        if self.config.voice_streaming_tts_enabled and self.tts_adapter is not None and not use_agentic:
            splitter = SentenceStreamSplitter(
                delimiters=self.config.voice_sentence_delimiters,
                min_chars=self.config.voice_min_sentence_chars,
            )
            tts_queue: "asyncio.Queue[Optional[str]]" = asyncio.Queue()
            full_tokens: List[str] = []

            async def _tts_consumer() -> None:
                self._speaking = True
                try:
                    while True:
                        sentence = await tts_queue.get()
                        if sentence is None:
                            break
                        spoken_sentences.append(sentence)
                        await self.session.event_bus.emit(
                            "on_tts_sentence",
                            {"session_id": self.session.session_id, "sentence": sentence},
                        )
                        tts_sr, tts_audio = await self.tts_adapter.synthesize(sentence)
                        await self._play_audio(tts_sr, tts_audio)
                finally:
                    self._speaking = False

            consumer_task = asyncio.create_task(_tts_consumer())
            try:
                async for token in self.session.chat_stream(user_text):
                    full_tokens.append(token)
                    for sentence in splitter.push(token):
                        await tts_queue.put(sentence)

                tail = splitter.flush()
                if tail:
                    await tts_queue.put(tail)
                await tts_queue.put(None)
                await consumer_task
            except asyncio.CancelledError:
                consumer_task.cancel()
                try:
                    await consumer_task
                except asyncio.CancelledError:
                    pass
                raise

            if self.voice_loop and hasattr(self.voice_loop.streamer, "flush"):
                self.voice_loop.streamer.flush()
            return (user_text, "".join(full_tokens), spoken_sentences)

        # Non-streaming / agentic path
        response_text = await self.session.chat(user_text, agentic_mode=use_agentic)
        if self.tts_adapter is not None and response_text.strip():
            self._speaking = True
            try:
                spoken_sentences.append(response_text)
                await self.session.event_bus.emit(
                    "on_tts_sentence",
                    {"session_id": self.session.session_id, "sentence": response_text},
                )
                tts_sr, tts_audio = await self.tts_adapter.synthesize(response_text)
                await self._play_audio(tts_sr, tts_audio)
            finally:
                self._speaking = False
            if self.voice_loop and hasattr(self.voice_loop.streamer, "flush"):
                self.voice_loop.streamer.flush()

        return (user_text, response_text, spoken_sentences)

    async def start(self) -> None:
        """Start the async VoiceLoop and wire callbacks to `handle_utterance` & `interrupt`."""
        if self.voice_loop is None:
            self.voice_loop = VoiceLoop(config=self.config, wakeword=self.wakeword)

        self._stop_event.clear()

        async def _on_speech_end(audio_data: np.ndarray) -> None:
            if self._active_response_task and not self._active_response_task.done():
                await self.interrupt()
            self._active_response_task = asyncio.create_task(self.handle_utterance(audio_data))

        self.voice_loop.on_speech_end = _on_speech_end
        self.voice_loop.on_barge_in = self.interrupt

        await self.voice_loop.start_async(
            stop_event=self._stop_event,
            is_speaking_fn=lambda: self.is_speaking,
        )

    async def stop(self) -> None:
        """Gracefully stop the voice loop and cancel any active response playback."""
        self._stop_event.set()
        await self.interrupt()

    async def __aenter__(self) -> "VoiceSession":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.stop()
        await self.session.close()
