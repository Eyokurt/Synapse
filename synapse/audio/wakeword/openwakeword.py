import logging
import os
import time
from typing import Optional
import numpy as np

from synapse.audio.wakeword.base import BaseWakeWordDetector, WakeWordResult

log = logging.getLogger(__name__)


class OpenWakeWordDetector(BaseWakeWordDetector):
    """
    ONNX-based openWakeWord detector with automatic frame buffering (1280 samples @ 16kHz)
    and RMS energy gating.
    """

    engine_name = "openwakeword"

    def __init__(
        self,
        model_path: str,
        threshold: float = 0.5,
        keyword: Optional[str] = None,
        sample_rate: int = 16000,
        frame_length: int = 1280,
        min_rms: float = 80.0,
        cooldown_sec: float = 1.5,
    ):
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"openWakeWord model not found at: {model_path}")

        try:
            from openwakeword.model import Model
        except ImportError as exc:
            raise ImportError(
                "openwakeword is required for OpenWakeWordDetector. "
                "Install it with `uv add openwakeword` or `pip install openwakeword`."
            ) from exc

        self.model_path = model_path
        self.threshold = float(threshold)
        self.keyword = keyword or os.path.splitext(os.path.basename(model_path))[0]
        self.sample_rate = sample_rate
        self.frame_length = int(frame_length)
        self.min_rms = float(min_rms)
        self.cooldown_sec = float(cooldown_sec)

        self._model = Model(wakeword_models=[model_path], inference_framework="onnx")
        self._pending = np.empty(0, dtype=np.int16)
        self._last_trigger_time = 0.0
        self._last_score = 0.0

        log.info("OpenWakeWordDetector ready (model=%s, threshold=%.2f)", model_path, self.threshold)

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
        best_score = self._last_score

        while len(self._pending) >= self.frame_length:
            frame = self._pending[: self.frame_length]
            self._pending = self._pending[self.frame_length :]

            rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
            if rms < self.min_rms:
                best_score = 0.0
                continue

            predictions = self._model.predict(frame)
            score = float(max(predictions.values())) if predictions else 0.0
            best_score = score

            now = time.monotonic()
            if score >= self.threshold and (now - self._last_trigger_time) >= self.cooldown_sec:
                self._last_trigger_time = now
                detected = True

        self._last_score = best_score
        return WakeWordResult(
            detected=detected,
            score=best_score,
            threshold=self.threshold,
            engine=self.engine_name,
            keyword=self.keyword,
        )

    def reset(self) -> None:
        self._pending = np.empty(0, dtype=np.int16)
        self._last_score = 0.0
        if self._model is not None:
            self._model.reset()

    def close(self) -> None:
        self._model = None
