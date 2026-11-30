"""AudioBuffer: the one in-memory audio type used everywhere in the app."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Samples = NDArray[np.float32]


@dataclass(frozen=True)
class AudioBuffer:
    """Float32 audio shaped (frames, channels) plus its sample rate.

    Buffers are treated as immutable: every edit returns a new buffer, which keeps undo simple and exact.
    """

    samples: Samples
    sample_rate: int

    def __post_init__(self) -> None:
        if self.samples.ndim != 2:
            raise ValueError("samples must be shaped (frames, channels)")
        if self.samples.dtype != np.float32:
            object.__setattr__(self, "samples", self.samples.astype(np.float32))
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")

    @classmethod
    def silence(cls, frames: int, channels: int = 2, sample_rate: int = 48_000) -> AudioBuffer:
        return cls(np.zeros((frames, channels), dtype=np.float32), sample_rate)

    @property
    def frames(self) -> int:
        return int(self.samples.shape[0])

    @property
    def channels(self) -> int:
        return int(self.samples.shape[1])

    @property
    def duration(self) -> float:
        """Length in seconds."""
        return self.frames / self.sample_rate

    @property
    def nbytes(self) -> int:
        return int(self.samples.nbytes)

    def frame_at(self, seconds: float) -> int:
        """Convert seconds to a frame index clamped to the buffer."""
        return max(0, min(self.frames, round(seconds * self.sample_rate)))

    def slice(self, start: int, end: int) -> AudioBuffer:
        start, end = clamp_range(start, end, self.frames)
        return AudioBuffer(self.samples[start:end].copy(), self.sample_rate)

    def with_samples(self, samples: Samples) -> AudioBuffer:
        return AudioBuffer(np.ascontiguousarray(samples, dtype=np.float32), self.sample_rate)


def clamp_range(start: int, end: int, frames: int) -> tuple[int, int]:
    """Order and clamp a frame range to [0, frames]."""
    if end < start:
        start, end = end, start
    return max(0, min(frames, start)), max(0, min(frames, end))
