import queue
from typing import Optional
import numpy as np

from synapse.config import SynapseConfig, default_config
from synapse.audio.utils import resample_audio


class AudioStreamer:
    """
    Captures live audio from the microphone using SoundDevice.
    Requires sounddevice and numpy.
    Automatically handles hardware sample rate mismatches by resampling to config sample rate.
    """

    def __init__(
        self,
        sample_rate: Optional[int] = None,
        chunk_duration_ms: Optional[int] = None,
        device: Optional[int] = None,
        config: Optional[SynapseConfig] = None,
    ):
        self.config = config or default_config
        self.target_sample_rate = sample_rate or self.config.audio_sample_rate
        self.chunk_duration_ms = chunk_duration_ms or self.config.audio_chunk_duration_ms
        self.device = device if device is not None else self.config.audio_input_device

        self.audio_queue: "queue.Queue[np.ndarray]" = queue.Queue()
        self.stream = None

        try:
            import sounddevice as sd
        except ImportError:
            raise ImportError(
                "sounddevice is required for AudioStreamer. "
                "Install it with `uv add centrumlib[audio]` or `pip install sounddevice numpy`"
            )
        self.sd = sd

        input_idx = self.device if self.device is not None else self.sd.default.device[0]
        device_info = self.sd.query_devices(input_idx, "input")
        self.native_sr = int(device_info["default_samplerate"])

        self.target_chunk_size = int(self.target_sample_rate * self.chunk_duration_ms / 1000)
        self.native_chunk_size = int(self.native_sr * self.chunk_duration_ms / 1000)

    def _audio_callback(self, indata, frames, time, status):
        """Called by sounddevice for each audio block."""
        if status:
            pass

        audio_data = indata[:, 0].copy()
        if len(audio_data) != self.target_chunk_size:
            audio_data = resample_audio(audio_data, self.target_chunk_size)

        self.audio_queue.put(audio_data)

    def start(self):
        """Starts capturing audio from the configured microphone."""
        kwargs = {
            "samplerate": self.native_sr,
            "channels": 1,
            "blocksize": self.native_chunk_size,
            "dtype": np.float32,
            "callback": self._audio_callback,
        }
        if self.device is not None:
            kwargs["device"] = self.device
        self.stream = self.sd.InputStream(**kwargs)
        self.stream.start()

    def stop(self):
        """Stops capturing audio."""
        if self.stream:
            self.stream.stop()
            self.stream.close()
            self.stream = None

    def flush(self) -> int:
        """Drain any stale queued audio chunks. Returns number of discarded chunks."""
        discarded = 0
        while True:
            try:
                self.audio_queue.get_nowait()
                discarded += 1
            except queue.Empty:
                break
        return discarded

    def get_chunk(self, timeout: Optional[float] = None) -> np.ndarray:
        """
        Gets the next chunk of audio from the queue, blocking until available (or timeout).
        Returns a 1D numpy array.
        """
        return self.audio_queue.get(timeout=timeout)
