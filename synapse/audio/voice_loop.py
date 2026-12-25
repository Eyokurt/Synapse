import asyncio
import inspect
import queue
from typing import Any, Callable, Optional
import numpy as np

from synapse.config import SynapseConfig, default_config
from synapse.audio.vad import SileroVAD
from synapse.audio.stream import AudioStreamer
from synapse.audio.wakeword.base import BaseWakeWordDetector, WakeWordResult


async def _invoke_callback(cb: Optional[Callable[..., Any]], *args: Any) -> Any:
    if cb is None:
        return None
    res = cb(*args)
    if inspect.isawaitable(res):
        return await res
    return res


class VoiceLoop:
    """
    Orchestrates live microphone streaming, optional Wakeword detection,
    Voice Activity Detection (VAD), and optional Barge-In interruption.

    - Without a wakeword detector: always-on VAD mode (backward compatible).
    - With a wakeword detector: stays idle until wakeword triggers, then listens
      for speech via VAD and returns to idle after speech ends or listen timeout expires.
    """

    def __init__(
        self,
        config: Optional[SynapseConfig] = None,
        wakeword: Optional[BaseWakeWordDetector] = None,
        vad: Optional[Any] = None,
        streamer: Optional[Any] = None,
    ):
        self.config = config or default_config

        self.vad = vad if vad is not None else SileroVAD(config=self.config)
        self.streamer = streamer if streamer is not None else AudioStreamer(config=self.config)
        self.wakeword = wakeword

        self.on_speech_start: Optional[Callable[[], Any]] = None
        self.on_speech_end: Optional[Callable[[np.ndarray], Any]] = None
        self.on_speech_ongoing: Optional[Callable[[], Any]] = None
        self.on_wakeword_detected: Optional[Callable[[WakeWordResult], Any]] = None
        self.on_wakeword_score: Optional[Callable[[WakeWordResult], Any]] = None
        self.on_barge_in: Optional[Callable[[], Any]] = None

    def start(self):
        """
        Starts the continuous blocking loop.
        Press Ctrl+C to interrupt.
        """
        chunks_per_second = 1000 / self.config.audio_chunk_duration_ms
        silence_threshold_chunks = int((self.config.vad_silence_duration_ms / 1000) * chunks_per_second)
        listen_timeout_chunks = int((self.config.wakeword_listen_timeout_ms / 1000) * chunks_per_second)

        self.streamer.start()

        awake = self.wakeword is None
        is_talking = False
        silence_chunks = 0
        idle_awake_chunks = 0
        audio_buffer = []

        try:
            while True:
                chunk = self.streamer.get_chunk()

                if not awake and self.wakeword is not None:
                    result = self.wakeword.process(chunk)
                    if self.on_wakeword_score:
                        self.on_wakeword_score(result)
                    if result.detected:
                        self.wakeword.reset()
                        awake = True
                        idle_awake_chunks = 0
                        if self.on_wakeword_detected:
                            self.on_wakeword_detected(result)
                    continue

                has_voice = self.vad.is_speech(chunk)

                if has_voice:
                    idle_awake_chunks = 0
                    if not is_talking:
                        is_talking = True
                        audio_buffer = [chunk]
                        if self.on_speech_start:
                            self.on_speech_start()
                    else:
                        audio_buffer.append(chunk)
                        if self.on_speech_ongoing:
                            self.on_speech_ongoing()
                    silence_chunks = 0
                else:
                    if is_talking:
                        audio_buffer.append(chunk)
                        silence_chunks += 1
                        if silence_chunks >= silence_threshold_chunks:
                            is_talking = False
                            silence_chunks = 0

                            full_audio = np.concatenate(audio_buffer)
                            audio_buffer = []
                            if self.on_speech_end:
                                self.on_speech_end(full_audio)
                            if self.wakeword is not None:
                                awake = False
                    elif self.wakeword is not None:
                        idle_awake_chunks += 1
                        if idle_awake_chunks >= listen_timeout_chunks:
                            awake = False
                            idle_awake_chunks = 0
        except KeyboardInterrupt:
            pass
        finally:
            self.streamer.stop()
            if self.wakeword is not None:
                self.wakeword.close()

    async def start_async(
        self,
        stop_event: Optional[asyncio.Event] = None,
        is_speaking_fn: Optional[Callable[[], bool]] = None,
        poll_timeout_sec: float = 0.1,
    ) -> None:
        """
        Async non-blocking voice loop supporting both sync and async callbacks,
        graceful cancellation via `stop_event`, and barge-in interruption when
        `is_speaking_fn()` is True.
        """
        chunks_per_second = 1000 / self.config.audio_chunk_duration_ms
        silence_threshold_chunks = max(
            1, int((self.config.vad_silence_duration_ms / 1000) * chunks_per_second)
        )
        listen_timeout_chunks = max(
            1, int((self.config.wakeword_listen_timeout_ms / 1000) * chunks_per_second)
        )

        self.streamer.start()
        if hasattr(self.streamer, "flush"):
            self.streamer.flush()

        awake = self.wakeword is None
        is_talking = False
        silence_chunks = 0
        idle_awake_chunks = 0
        audio_buffer = []

        try:
            while stop_event is None or not stop_event.is_set():
                try:
                    chunk = await asyncio.to_thread(self.streamer.get_chunk, poll_timeout_sec)
                except queue.Empty:
                    continue

                speaking = bool(is_speaking_fn()) if is_speaking_fn is not None else False

                if not awake and self.wakeword is not None:
                    result = self.wakeword.process(chunk)
                    await _invoke_callback(self.on_wakeword_score, result)
                    if result.detected:
                        self.wakeword.reset()
                        awake = True
                        idle_awake_chunks = 0
                        if speaking and self.config.voice_barge_in_enabled:
                            await _invoke_callback(self.on_barge_in)
                        await _invoke_callback(self.on_wakeword_detected, result)
                    continue

                has_voice = self.vad.is_speech(chunk)

                if speaking:
                    if has_voice and self.config.voice_barge_in_enabled:
                        await _invoke_callback(self.on_barge_in)
                        is_talking = True
                        audio_buffer = [chunk]
                        silence_chunks = 0
                        idle_awake_chunks = 0
                        await _invoke_callback(self.on_speech_start)
                    continue

                if has_voice:
                    idle_awake_chunks = 0
                    if not is_talking:
                        is_talking = True
                        audio_buffer = [chunk]
                        await _invoke_callback(self.on_speech_start)
                    else:
                        audio_buffer.append(chunk)
                        await _invoke_callback(self.on_speech_ongoing)
                    silence_chunks = 0
                else:
                    if is_talking:
                        audio_buffer.append(chunk)
                        silence_chunks += 1
                        if silence_chunks >= silence_threshold_chunks:
                            is_talking = False
                            silence_chunks = 0

                            full_audio = np.concatenate(audio_buffer)
                            audio_buffer = []
                            await _invoke_callback(self.on_speech_end, full_audio)
                            if self.wakeword is not None:
                                awake = False
                    elif self.wakeword is not None:
                        idle_awake_chunks += 1
                        if idle_awake_chunks >= listen_timeout_chunks:
                            awake = False
                            idle_awake_chunks = 0
        except asyncio.CancelledError:
            pass
        finally:
            self.streamer.stop()
            if self.wakeword is not None:
                self.wakeword.close()
