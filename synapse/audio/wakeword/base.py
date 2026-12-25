from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional
import numpy as np


@dataclass
class WakeWordResult:
    """Standardized output returned by every wakeword detector."""

    detected: bool
    score: float
    threshold: float
    engine: str
    keyword: Optional[str] = None


class BaseWakeWordDetector(ABC):
    """
    Abstract base class for all Synapse wakeword detectors.

    All detectors accept 1D float32 audio chunks in [-1.0, 1.0] (16 kHz mono by default)
    and internally handle any backend-specific framing or int16 conversion.
    """

    engine_name: str = "base"
    sample_rate: int = 16000

    @abstractmethod
    def process(self, audio_chunk: np.ndarray) -> WakeWordResult:
        """
        Process a 1D float32 audio chunk (range [-1.0, 1.0]) and return a WakeWordResult.
        """

    @abstractmethod
    def reset(self) -> None:
        """Reset internal buffers and state to prevent post-trigger momentum."""

    def close(self) -> None:
        """Release any underlying native resources."""
        return None

    def __enter__(self) -> "BaseWakeWordDetector":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
