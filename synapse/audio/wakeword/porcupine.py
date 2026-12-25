import logging
import os
import time
from typing import Optional
import numpy as np

from synapse.audio.wakeword.base import BaseWakeWordDetector, WakeWordResult

log = logging.getLogger(__name__)


class PorcupineDetector(BaseWakeWordDetector):
    """
    Picovoice Porcupine wakeword detector with automatic frame buffering
    and proper native resource cleanup.
    """

    engine_name = "porcupine"

    def __init__(
        self,
        access_key: str,
        keyword_path: str,
        model_path: Optional[str] = None,
        sensitivity: float = 0.5,
        keyword: Optional[str] = None,
        cooldown_sec: float = 1.5,
    ):
        if not os.path.exists(keyword_path):
            raise FileNotFoundError(f"Porcupine keyword file not found at: {keyword_path}")

        try:
            import pvporcupine
        except ImportError as exc:
            raise ImportError(
                "pvporcupine is required for PorcupineDetector. "
                "Install it with `uv add pvporcupine` or `pip install pvporcupine`."
            ) from exc

        kwargs = {
            "access_key": access_key,
            "keyword_paths": [keyword_path],
            "sensitivities": [float(sensitivity)],
        }
        if model_path and os.path.exists(model_path):
            kwargs["model_path"] = model_path

        self._handle = pvporcupine.create(**kwargs)
        self.sample_rate = self._handle.sample_rate
        self.frame_length = self._handle.frame_length
        self.threshold = float(sensitivity)
        self.keyword = keyword or os.path.splitext(os.path.basename(keyword_path))[0]
        self.cooldown_sec = float(cooldown_sec)

        self._pending = np.empty(0, dtype=np.int16)
        self._last_trigger_time = 0.0

        log.info("PorcupineDetector ready (keyword=%s, sensitivity=%.2f)", self.keyword, sensitivity)

    def process(self, audio_chunk: np.ndarray) -> WakeWordResult:
        chunk = np.asarray(audio_chunk)
        if chunk.ndim > 1:
            chunk = chunk.reshape(-1)
        if chunk.dtype == np.int16:
            pcm = chunk
        else:
            pcm = np.clip(chunk * 32767.0, -32768, 32767).astype(np.int16)

        self._pending = np.concatenate((self._pending, pcm))
        detected = False
        score = 0.0

        while len(self._pending) >= self.frame_length:
            frame = self._pending[: self.frame_length]
            self._pending = self._pending[self.frame_length :]

            res = self._handle.process(frame)
            if res >= 0:
                score = 1.0
                now = time.monotonic()
                if (now - self._last_trigger_time) >= self.cooldown_sec:
                    self._last_trigger_time = now
                    detected = True

        return WakeWordResult(
            detected=detected,
            score=score,
            threshold=self.threshold,
            engine=self.engine_name,
            keyword=self.keyword,
        )

    def reset(self) -> None:
        self._pending = np.empty(0, dtype=np.int16)

    def close(self) -> None:
        if self._handle is not None:
            self._handle.delete()
            self._handle = None
