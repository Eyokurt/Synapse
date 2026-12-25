import math
from typing import Any, Dict, Iterable, List, Optional, Sequence
import numpy as np


def resample_audio(data: np.ndarray, target_len: int) -> np.ndarray:
    """
    Resamples a 1D audio numpy array to exactly target_len using linear interpolation.
    This guarantees that models like Silero VAD receive exactly the frame size they expect (e.g. 512),
    preventing STFT window failures that cause 0.1% confidence.
    """
    if len(data) == target_len:
        return data

    x = np.arange(len(data))
    x_new = np.linspace(0, len(data) - 1, target_len)

    resampled = np.interp(x_new, x, data).astype(np.float32)
    return resampled


def compute_rms(audio: np.ndarray, pcm16_scale: bool = True) -> float:
    """
    Compute the root-mean-square energy of a 1D audio chunk.
    When `pcm16_scale=True` and input is floating-point in [-1, 1], scales by 32768.0
    to match `SynapseConfig.wakeword_min_rms` units.
    """
    if audio.size == 0:
        return 0.0
    arr = audio.astype(np.float64, copy=False)
    if pcm16_scale and np.issubdtype(audio.dtype, np.floating):
        arr = arr * 32768.0
    return float(math.sqrt(float(np.mean(arr * arr))))


def calibrate_noise_floor(
    chunks: Iterable[np.ndarray],
    rms_multiplier: float = 2.5,
    min_floor: float = 10.0,
) -> Dict[str, float]:
    """
    Analyze ambient audio chunks and recommend a `wakeword_min_rms` threshold.
    """
    rms_values = [compute_rms(chunk, pcm16_scale=True) for chunk in chunks if chunk.size > 0]
    if not rms_values:
        return {
            "ambient_mean_rms": 0.0,
            "ambient_peak_rms": 0.0,
            "recommended_min_rms": min_floor,
            "chunks_analyzed": 0.0,
        }
    mean_rms = float(sum(rms_values) / len(rms_values))
    peak_rms = float(max(rms_values))
    recommended = max(min_floor, round(max(mean_rms * rms_multiplier, peak_rms * 1.25), 2))
    return {
        "ambient_mean_rms": round(mean_rms, 2),
        "ambient_peak_rms": round(peak_rms, 2),
        "recommended_min_rms": recommended,
        "chunks_analyzed": float(len(rms_values)),
    }


def list_audio_devices() -> Dict[str, Any]:
    """
    Programmatically list available input and output audio devices via sounddevice.
    """
    try:
        import sounddevice as sd
    except ImportError as exc:
        raise ImportError(
            "sounddevice is required for list_audio_devices(). "
            "Install it with `uv add centrumlib[audio]` or `pip install sounddevice`"
        ) from exc

    devices = sd.query_devices()
    default_in, default_out = sd.default.device
    inputs: List[Dict[str, Any]] = []
    outputs: List[Dict[str, Any]] = []

    for idx, dev in enumerate(devices):
        info = {
            "index": idx,
            "name": str(dev["name"]),
            "default_samplerate": int(dev["default_samplerate"]),
            "max_input_channels": int(dev["max_input_channels"]),
            "max_output_channels": int(dev["max_output_channels"]),
        }
        if info["max_input_channels"] > 0:
            inputs.append({**info, "is_default": idx == default_in})
        if info["max_output_channels"] > 0:
            outputs.append({**info, "is_default": idx == default_out})

    return {
        "default_input": default_in,
        "default_output": default_out,
        "inputs": inputs,
        "outputs": outputs,
    }


class SentenceStreamSplitter:
    """
    Incrementally splits a streaming token sequence into speakable sentences
    for low-latency Sentence-Level Streaming TTS.
    """

    def __init__(
        self,
        delimiters: Optional[Sequence[str]] = None,
        min_chars: int = 12,
    ) -> None:
        self.delimiters = tuple(delimiters if delimiters is not None else (".", "!", "?", "\n"))
        self.min_chars = max(1, int(min_chars))
        self._buffer: str = ""

    def push(self, token: str) -> List[str]:
        """Feed a token chunk and return any completed sentences ready for TTS."""
        if not token:
            return []
        self._buffer += token
        completed: List[str] = []

        while True:
            split_idx = self._find_split_index(self._buffer)
            if split_idx is None:
                break
            sentence = self._buffer[: split_idx + 1].strip()
            self._buffer = self._buffer[split_idx + 1 :].lstrip()
            if sentence:
                completed.append(sentence)

        return completed

    def flush(self) -> Optional[str]:
        """Flush any remaining buffered text at the end of the stream."""
        remaining = self._buffer.strip()
        self._buffer = ""
        return remaining or None

    def _find_split_index(self, text: str) -> Optional[int]:
        for idx, ch in enumerate(text):
            if ch in self.delimiters and (idx + 1) >= self.min_chars:
                # Avoid splitting decimal numbers like "3.14" even across token boundaries
                if ch == "." and idx > 0 and text[idx - 1].isdigit():
                    if idx + 1 >= len(text) or text[idx + 1].isdigit():
                        continue
                return idx
        return None
