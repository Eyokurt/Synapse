import logging
import os
import time
from typing import Callable, Optional
import numpy as np

from synapse.audio.wakeword.base import BaseWakeWordDetector, WakeWordResult
from synapse.config import SynapseConfig, default_config

log = logging.getLogger(__name__)

_tflite_module = None


def _load_tflite():
    """Lazy-load a TFLite interpreter backend (ai-edge-litert -> tflite-runtime -> tensorflow)."""
    global _tflite_module
    if _tflite_module is not None:
        return _tflite_module

    try:
        import ai_edge_litert.interpreter as interpreter

        _tflite_module = interpreter
        return _tflite_module
    except ImportError:
        pass

    try:
        import tflite_runtime.interpreter as interpreter

        _tflite_module = interpreter
        return _tflite_module
    except ImportError:
        pass

    try:
        import tensorflow as tf

        _tflite_module = tf.lite
        return _tflite_module
    except ImportError as exc:
        raise ImportError(
            "No TFLite runtime found. Install one of: "
            "`ai-edge-litert`, `tflite-runtime`, or `tensorflow`."
        ) from exc


def build_ei_mfe_filterbank(
    num_filters: int = 40,
    fft_length: int = 256,
    sampling_freq: int = 16000,
    low_freq: float = 0.0,
    high_freq: float = 8000.0,
) -> np.ndarray:
    """
    Build Edge Impulse SpeechPy v4 Mel filterbank matrix of shape
    (num_filters, fft_length // 2 + 1).
    """
    coefficients = fft_length // 2 + 1
    mel_low = 1127.0 * np.log(1.0 + low_freq / 700.0)
    mel_high = 1127.0 * np.log(1.0 + high_freq / 700.0)
    mels = np.linspace(mel_low, mel_high, num_filters + 2)
    hertz = 700.0 * (np.exp(mels / 1127.0) - 1.0)
    # Edge Impulse SDK parity adjustment for the last FFT bucket
    hertz[-1] = hertz[-1] - 0.001

    freq_index = np.floor((fft_length + 1) * hertz / sampling_freq).astype(int)
    filterbank = np.zeros((num_filters, coefficients), dtype=np.float64)

    for i in range(num_filters):
        left = int(freq_index[i])
        middle = int(freq_index[i + 1])
        right = int(freq_index[i + 2])
        z = np.linspace(left, right, num=right - left + 1)
        tri = np.zeros_like(z, dtype=np.float64)
        if middle > left:
            first_half = np.logical_and(left < z, z <= middle)
            tri[first_half] = (z[first_half] - left) / (middle - left)
        if right > middle:
            second_half = np.logical_and(middle <= z, z < right)
            tri[second_half] = (right - z[second_half]) / (right - middle)
        filterbank[i, left : right + 1] = tri

    return filterbank


class TFLiteMFEDetector(BaseWakeWordDetector):
    """
    Edge Impulse MFE v4 + TFLite Keyword Spotting (KWS) detector.

    Features:
    - Pure-NumPy Edge Impulse MFE v4 DSP parity (pre-emphasis=0.98, fft=256, -52 dB floor)
    - Bounded AGC for quiet microphones
    - Buffer-level RMS gate (avoids cutting off inference right after the word ends)
    - Supports both int8-quantized and float32 TFLite models
    - In-place 1-second rolling buffer with configurable inference stride
    - Optional refractory cooldown and near-miss diagnostic hook
    """

    engine_name = "tflite_mfe"

    def __init__(
        self,
        model_path: str,
        threshold: Optional[float] = None,
        target_class_index: int = 0,
        keyword: Optional[str] = None,
        sample_rate: Optional[int] = None,
        window_seconds: Optional[float] = None,
        inference_stride_samples: Optional[int] = None,
        min_rms: Optional[float] = None,
        expected_features: Optional[int] = None,
        cooldown_sec: Optional[float] = None,
        diagnostic_threshold: Optional[float] = None,
        on_near_miss: Optional[Callable[[np.ndarray, float, float], None]] = None,
        config: Optional[SynapseConfig] = None,
    ):
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"TFLite model not found at: {model_path}")

        self.config = config or default_config
        self.model_path = model_path
        self.threshold = float(threshold if threshold is not None else self.config.wakeword_threshold)
        self.target_class_index = target_class_index
        self.keyword = keyword or os.path.splitext(os.path.basename(model_path))[0]
        self.sample_rate = int(sample_rate or self.config.audio_sample_rate)
        ws = float(window_seconds if window_seconds is not None else self.config.wakeword_window_seconds)
        self.window_samples = int(self.sample_rate * ws)
        stride = inference_stride_samples if inference_stride_samples is not None else self.config.wakeword_inference_stride_samples
        self.inference_stride_samples = max(1, int(stride))
        self.min_rms = float(min_rms if min_rms is not None else self.config.wakeword_min_rms)
        self.cooldown_sec = float(cooldown_sec if cooldown_sec is not None else self.config.wakeword_cooldown_sec)
        self.diagnostic_threshold = diagnostic_threshold
        self.on_near_miss = on_near_miss

        tflite = _load_tflite()
        self._interpreter = tflite.Interpreter(model_path=model_path)
        self._interpreter.allocate_tensors()
        self._input_details = self._interpreter.get_input_details()
        self._output_details = self._interpreter.get_output_details()

        input_shape = self._input_details[0]["shape"]
        inferred_features = int(np.prod(input_shape[1:]))
        self.expected_features = expected_features or inferred_features

        output_class_count = int(self._output_details[0]["shape"][-1])
        if not 0 <= self.target_class_index < output_class_count:
            raise ValueError(
                f"target_class_index={self.target_class_index} is outside "
                f"model output range 0..{output_class_count - 1}"
            )

        self._audio_buffer = np.zeros(self.window_samples, dtype=np.float32)
        self._samples_since_inference = 0
        self._last_trigger_time = 0.0
        self._last_near_miss_time = 0.0
        self._last_score = 0.0

        self._filterbank = build_ei_mfe_filterbank(
            num_filters=self.config.wakeword_mfe_num_filters,
            fft_length=self.config.wakeword_mfe_fft_length,
            sampling_freq=self.sample_rate,
            low_freq=0.0,
            high_freq=self.sample_rate / 2.0,
        )

        log.info(
            "TFLiteMFEDetector ready (model=%s, features=%d, classes=%d, target=%d, threshold=%.2f)",
            model_path,
            self.expected_features,
            output_class_count,
            self.target_class_index,
            self.threshold,
        )

    def _extract_features(self, audio: np.ndarray) -> np.ndarray:
        """Extract Edge Impulse MFE v4 features from a 1D float32 [-1, 1] buffer."""
        signal = np.asarray(audio, dtype=np.float32)

        # 1. Bounded AGC for quiet mics
        peak = float(np.max(np.abs(signal)))
        if peak > 0.01:
            gain = min(self.config.wakeword_agc_target_peak / peak, self.config.wakeword_agc_max_gain)
            if gain > 1.0:
                signal = np.clip(signal * np.float32(gain), -1.0, 1.0)

        # 2. Pre-emphasis matching speechpy.processing.preemphasis
        signal = (signal - np.float32(self.config.wakeword_mfe_pre_emphasis) * np.roll(signal, 1)).astype(np.float64)

        # 3. Framing with zero_padding=False (frame_length=320, frame_stride=160 -> 99 frames @ 1s)
        frame_len = 320
        frame_stride = 160
        num_frames = (len(signal) - (frame_len - frame_stride)) // frame_stride
        if num_frames < 1:
            return np.zeros(self.expected_features, dtype=np.float32)

        shape = (num_frames, frame_len)
        strides = (signal.strides[0] * frame_stride, signal.strides[0])
        frames = np.lib.stride_tricks.as_strided(signal, shape=shape, strides=strides)

        # 4. Power spectrum with configured fft_length (rectangular window, 1/N * |rfft|^2)
        fft_length = self.config.wakeword_mfe_fft_length
        spectrum = np.abs(np.fft.rfft(frames, n=fft_length, axis=-1, norm=None))
        power_spec = (1.0 / fft_length) * np.square(spectrum)

        # 5. Mel filterbank energies + zero handling
        mfe = np.dot(power_spec, self._filterbank.T)
        mfe = np.where(mfe == 0, 1e-10, mfe)

        # 6. dB conversion + noise floor normalization -> [0.0, 1.0]
        noise_floor_db = self.config.wakeword_mfe_noise_floor_db
        mfe = np.clip(mfe, 1e-30, None)
        mfe = 10.0 * np.log10(mfe)
        mfe = (mfe - noise_floor_db) / ((-1.0 * noise_floor_db) + 12.0)
        mfe = np.clip(mfe, 0.0, 1.0)

        # 7. Quantize to 8-bit grid and dequantize back to float32 [0.0, 255/256]
        mfe = np.clip(np.around(mfe * 256.0), 0, 255).astype(np.uint8)
        mfe = mfe.astype(np.float32) / 256.0

        features = mfe.flatten()
        if len(features) > self.expected_features:
            features = features[: self.expected_features]
        elif len(features) < self.expected_features:
            features = np.pad(features, (0, self.expected_features - len(features)), "constant")

        return features

    def _append_to_buffer(self, float_chunk: np.ndarray) -> None:
        n = len(float_chunk)
        if n >= self.window_samples:
            self._audio_buffer[:] = float_chunk[-self.window_samples :]
        elif n > 0:
            self._audio_buffer[:-n] = self._audio_buffer[n:]
            self._audio_buffer[-n:] = float_chunk

    def process(self, audio_chunk: np.ndarray) -> WakeWordResult:
        chunk = np.asarray(audio_chunk)
        if chunk.ndim > 1:
            chunk = chunk.reshape(-1)
        if chunk.dtype == np.int16:
            float_chunk = chunk.astype(np.float32) / 32768.0
        else:
            float_chunk = chunk.astype(np.float32, copy=False)

        self._append_to_buffer(float_chunk)
        self._samples_since_inference += len(float_chunk)

        if self._samples_since_inference < self.inference_stride_samples:
            return WakeWordResult(
                detected=False,
                score=self._last_score,
                threshold=self.threshold,
                engine=self.engine_name,
                keyword=self.keyword,
            )
        self._samples_since_inference = 0

        # Buffer-level RMS gate (int16-equivalent scale)
        buf_rms = float(np.sqrt(np.mean(self._audio_buffer**2))) * 32768.0
        if buf_rms < self.min_rms:
            self._last_score = 0.0
            return WakeWordResult(
                detected=False,
                score=0.0,
                threshold=self.threshold,
                engine=self.engine_name,
                keyword=self.keyword,
            )

        features = self._extract_features(self._audio_buffer)

        input_details = self._input_details[0]
        input_shape = input_details["shape"]
        if input_details["dtype"] == np.int8:
            input_scale, input_zero_point = input_details["quantization"]
            if input_scale != 0:
                quantized = np.clip(
                    np.round(features / input_scale) + input_zero_point, -128, 127
                ).astype(np.int8)
                input_data = quantized.reshape(input_shape)
            else:
                input_data = features.astype(np.int8).reshape(input_shape)
        else:
            input_data = features.astype(input_details["dtype"]).reshape(input_shape)

        self._interpreter.set_tensor(input_details["index"], input_data)
        self._interpreter.invoke()

        output_details = self._output_details[0]
        output_data = self._interpreter.get_tensor(output_details["index"])
        raw_score = output_data[0][self.target_class_index]

        if output_details["dtype"] == np.int8:
            output_scale, output_zero_point = output_details["quantization"]
            score = float((raw_score.astype(np.float32) - output_zero_point) * output_scale)
        else:
            score = float(raw_score)

        self._last_score = score
        now = time.monotonic()

        if score >= self.threshold:
            if (now - self._last_trigger_time) >= self.cooldown_sec:
                self._last_trigger_time = now
                return WakeWordResult(
                    detected=True,
                    score=score,
                    threshold=self.threshold,
                    engine=self.engine_name,
                    keyword=self.keyword,
                )
        elif (
            self.on_near_miss is not None
            and self.diagnostic_threshold is not None
            and score >= self.diagnostic_threshold
            and (now - self._last_near_miss_time) >= 1.5
        ):
            self._last_near_miss_time = now
            self.on_near_miss(self._audio_buffer.copy(), score, self.threshold)

        return WakeWordResult(
            detected=False,
            score=score,
            threshold=self.threshold,
            engine=self.engine_name,
            keyword=self.keyword,
        )

    def reset(self) -> None:
        self._audio_buffer.fill(0.0)
        self._samples_since_inference = 0
        self._last_score = 0.0

    def close(self) -> None:
        self._interpreter = None
