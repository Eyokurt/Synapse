import asyncio
from typing import Optional
import numpy as np

from synapse.config import SynapseConfig, default_config
from synapse.audio.utils import resample_audio


class AudioPlayer:
    """
    Plays audio through the default or configured speaker/output device using sounddevice.
    Automatically resamples from the source sample rate to the hardware's native sample rate.
    """

    def __init__(
        self,
        device: Optional[int] = None,
        config: Optional[SynapseConfig] = None,
    ):
        self.config = config or default_config
        self.device = device if device is not None else self.config.audio_output_device
        self._playing = False

        try:
            import sounddevice as sd
        except ImportError:
            raise ImportError(
                "sounddevice is required for AudioPlayer. "
                "Install it with `uv add centrumlib[audio]` or `pip install sounddevice numpy`"
            )
        self.sd = sd

        output_idx = self.device if self.device is not None else self.sd.default.device[1]
        device_info = self.sd.query_devices(output_idx, "output")
        self.native_sr = int(device_info["default_samplerate"])

    @property
    def is_playing(self) -> bool:
        return self._playing

    def play(self, audio_data: np.ndarray, source_sr: Optional[int] = None, blocking: bool = True):
        """
        Plays a 1D numpy array of audio data.
        If source_sr is not provided, assumes config.audio_sample_rate.
        """
        source_sr = source_sr or self.config.audio_sample_rate

        if source_sr != self.native_sr:
            duration = len(audio_data) / source_sr
            target_len = max(1, int(duration * self.native_sr))
            audio_data = resample_audio(audio_data, target_len)

        self._playing = True
        try:
            kwargs = {"samplerate": self.native_sr, "blocking": blocking}
            if self.device is not None:
                kwargs["device"] = self.device
            self.sd.play(audio_data, **kwargs)
        finally:
            if blocking:
                self._playing = False

    async def play_async(self, audio_data: np.ndarray, source_sr: Optional[int] = None) -> None:
        """Play audio asynchronously without blocking the event loop."""
        await asyncio.to_thread(self.play, audio_data, source_sr, True)

    def stop(self):
        """Immediately stops any currently playing audio (used for barge-in)."""
        self._playing = False
        self.sd.stop()
