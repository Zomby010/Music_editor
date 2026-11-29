"""Analysis used by the UI: waveform peaks, levels, loudness and spectrograms."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from music_editor.core.audio_buffer import AudioBuffer

Floats = NDArray[np.float32]


class PeakCache:
    """Multi resolution min/max peaks so long files zoom and scroll smoothly.

    Level 0 holds one (min, max) pair per `base` frames; each next level halves the resolution.
    """

    def __init__(self, buf: AudioBuffer, base: int = 64) -> None:
        self.base = base
        self.sample_rate = buf.sample_rate
        self.frames = buf.frames
        self.levels: list[tuple[Floats, Floats]] = []  # per level: (mins, maxs), shaped (bins, channels)
        n = buf.frames // base
        data = (
            buf.samples[: n * base].reshape(n, base, buf.channels) if n else np.zeros((0, base, buf.channels))
        )
        mins = data.min(axis=1).astype(np.float32) if n else np.zeros((0, buf.channels), np.float32)
        maxs = data.max(axis=1).astype(np.float32) if n else np.zeros((0, buf.channels), np.float32)
        if buf.frames % base:
            tail = buf.samples[n * base :]
            mins = np.vstack([mins, tail.min(axis=0, keepdims=True)])
            maxs = np.vstack([maxs, tail.max(axis=0, keepdims=True)])
        self.levels.append((mins, maxs))
        while self.levels[-1][0].shape[0] > 2:
            pm, px = self.levels[-1]
            m = pm.shape[0] // 2 * 2
            nm = np.minimum(pm[:m:2], pm[1:m:2])
            nx = np.maximum(px[:m:2], px[1:m:2])
            if pm.shape[0] % 2:
                nm, nx = np.vstack([nm, pm[-1:]]), np.vstack([nx, px[-1:]])
            self.levels.append((nm, nx))

    def columns(self, start: float, end: float, width: int) -> tuple[Floats, Floats]:
        """Min and max per pixel column for frames [start, end) over `width` pixels.

        Returns arrays shaped (width, channels). Columns past the end of audio are NaN.
        """
        width = max(1, width)
        channels = self.levels[0][0].shape[1] if self.levels[0][0].size else 1
        frames_per_px = max((end - start) / width, 1e-9)
        level = 0
        while level + 1 < len(self.levels) and self.base * 2 ** (level + 1) <= frames_per_px:
            level += 1
        mins, maxs = self.levels[level]
        step = self.base * 2**level
        edges = np.linspace(start, end, width + 1) / step
        lo = np.floor(edges[:-1]).astype(np.int64)
        hi = np.maximum(np.ceil(edges[1:]).astype(np.int64), lo + 1)
        out_min = np.full((width, channels), np.nan, dtype=np.float32)
        out_max = np.full((width, channels), np.nan, dtype=np.float32)
        nbins = mins.shape[0]
        if nbins == 0:
            return out_min, out_max
        valid = (lo < nbins) & (lo >= 0) & (edges[:-1] * step < self.frames)
        if frames_per_px < step:
            # Zoomed in further than the finest level: sample bins directly.
            idx = np.clip(lo, 0, nbins - 1)
            out_min[valid] = mins[idx[valid]]
            out_max[valid] = maxs[idx[valid]]
            return out_min, out_max
        hi = np.clip(hi, 0, nbins)
        for i in np.nonzero(valid)[0]:
            out_min[i] = mins[lo[i] : hi[i]].min(axis=0)
            out_max[i] = maxs[lo[i] : hi[i]].max(axis=0)
        return out_min, out_max


def peak_and_rms_db(samples: NDArray[np.float32]) -> tuple[list[float], list[float]]:
    """Peak and RMS in dBFS for each channel of a block of samples."""
    if samples.size == 0:
        ch = samples.shape[1] if samples.ndim == 2 else 1
        return [-np.inf] * ch, [-np.inf] * ch
    peak = np.max(np.abs(samples), axis=0)
    rms = np.sqrt(np.mean(np.square(samples, dtype=np.float64), axis=0))
    with np.errstate(divide="ignore"):
        return (20 * np.log10(peak)).tolist(), (20 * np.log10(rms)).tolist()


def loudness_lufs(buf: AudioBuffer) -> float:
    """Integrated loudness (ITU-R BS.1770). Returns -inf for silence or very short audio."""
    import pyloudnorm

    if buf.duration < 0.4:
        return float("-inf")
    meter = pyloudnorm.Meter(buf.sample_rate)
    with np.errstate(divide="ignore"):
        value = float(meter.integrated_loudness(buf.samples.astype(np.float64)))
    return value


def spectrogram_db(buf: AudioBuffer, n_fft: int = 2048, hop: int = 512) -> NDArray[np.float32]:
    """Magnitude spectrogram in dB, shaped (freq_bins, time_frames), mono mix, clipped to [-90, 0]."""
    from scipy.signal import stft

    mono = buf.samples.mean(axis=1)
    if mono.size < n_fft:
        mono = np.pad(mono, (0, n_fft - mono.size))
    _, _, z = stft(mono, nperseg=n_fft, noverlap=n_fft - hop, boundary=None, padded=False)
    mag = np.abs(z)
    ref = float(mag.max()) or 1.0
    with np.errstate(divide="ignore"):
        db = 20 * np.log10(np.maximum(mag / ref, 1e-6))
    out: NDArray[np.float32] = np.clip(db, -90, 0).astype(np.float32)
    return out
