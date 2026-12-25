import numpy as np
from typing import Optional, Callable
from synapse.config import SynapseConfig, default_config
from synapse.audio.vad import SileroVAD
from synapse.audio.stream import AudioStreamer
from synapse.audio.wakeword.base import BaseWakeWordDetector, WakeWordResult


class VoiceLoop:
    """
    Orchestrates live microphone streaming, optional Wakeword detection,
    and Voice Activity Detection (VAD).

    - Without a wakeword detector: always-on VAD mode (backward compatible).
    - With a wakeword detector: stays idle until wakeword triggers, then listens
      for speech via VAD and returns to idle after speech ends or listen timeout expires.
    """

    def __init__(
        self,
        config: Optional[SynapseConfig] = None,
        wakeword: Optional[BaseWakeWordDetector] = None,
    ):
        self.config = config or default_config

        self.vad = SileroVAD(config=self.config)
        self.streamer = AudioStreamer(config=self.config)
        self.wakeword = wakeword

        self.on_speech_start: Optional[Callable[[], None]] = None
        self.on_speech_end: Optional[Callable[[np.ndarray], None]] = None
        self.on_speech_ongoing: Optional[Callable[[], None]] = None
        self.on_wakeword_detected: Optional[Callable[[WakeWordResult], None]] = None
        self.on_wakeword_score: Optional[Callable[[WakeWordResult], None]] = None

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
