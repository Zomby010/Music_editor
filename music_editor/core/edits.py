"""Editing operations. Each takes a buffer (and a frame range) and returns a NEW buffer."""

from __future__ import annotations

from enum import StrEnum

import numpy as np

from music_editor.core.audio_buffer import AudioBuffer, Samples, clamp_range


class FadeCurve(StrEnum):
    LINEAR = "linear"
    LOG = "log"
    S_CURVE = "s-curve"


def _concat(rate: int, *parts: Samples) -> AudioBuffer:
    return AudioBuffer(np.concatenate(parts, axis=0).astype(np.float32), rate)


def _match_channels(clip: AudioBuffer, channels: int) -> Samples:
    if clip.channels == channels:
        return clip.samples
    if clip.channels == 1:
        return np.repeat(clip.samples, channels, axis=1)
    mono = clip.samples.mean(axis=1, keepdims=True)
    return np.repeat(mono, channels, axis=1).astype(np.float32)


def copy(buf: AudioBuffer, start: int, end: int) -> AudioBuffer:
    return buf.slice(start, end)


def delete(buf: AudioBuffer, start: int, end: int) -> AudioBuffer:
    start, end = clamp_range(start, end, buf.frames)
    return _concat(buf.sample_rate, buf.samples[:start], buf.samples[end:])


def cut(buf: AudioBuffer, start: int, end: int) -> tuple[AudioBuffer, AudioBuffer]:
    """Return (remaining audio, clipboard)."""
    return delete(buf, start, end), copy(buf, start, end)


def trim(buf: AudioBuffer, start: int, end: int) -> AudioBuffer:
    """Keep only the selection (crop)."""
    return buf.slice(start, end)


def insert(buf: AudioBuffer, at: int, clip: AudioBuffer) -> AudioBuffer:
    """Insert clip at a frame. The clip is converted to the buffer's channel count."""
    if clip.sample_rate != buf.sample_rate:
        raise ValueError("sample rates differ; resample the clip first")
    at = max(0, min(buf.frames, at))
    return _concat(buf.sample_rate, buf.samples[:at], _match_channels(clip, buf.channels), buf.samples[at:])


def paste(buf: AudioBuffer, start: int, end: int, clip: AudioBuffer) -> AudioBuffer:
    """Replace the selection (which may be empty) with the clip."""
    start, end = clamp_range(start, end, buf.frames)
    return insert(delete(buf, start, end), start, clip)


def insert_silence(buf: AudioBuffer, at: int, frames: int) -> AudioBuffer:
    return insert(buf, at, AudioBuffer.silence(frames, buf.channels, buf.sample_rate))


def duplicate(buf: AudioBuffer, start: int, end: int) -> AudioBuffer:
    """Repeat the selection right after itself."""
    start, end = clamp_range(start, end, buf.frames)
    return insert(buf, end, buf.slice(start, end))


def _curve(n: int, shape: FadeCurve) -> Samples:
    t = np.linspace(0.0, 1.0, n, dtype=np.float64)
    if shape is FadeCurve.LOG:
        g = np.log10(1 + 9 * t)
    elif shape is FadeCurve.S_CURVE:
        g = 0.5 - 0.5 * np.cos(np.pi * t)
    else:
        g = t
    return g.astype(np.float32)[:, None]


def _apply_gain_curve(buf: AudioBuffer, start: int, end: int, gain: Samples) -> AudioBuffer:
    out = buf.samples.copy()
    out[start:end] *= gain
    return buf.with_samples(out)


def fade_in(buf: AudioBuffer, start: int, end: int, shape: FadeCurve = FadeCurve.LINEAR) -> AudioBuffer:
    start, end = clamp_range(start, end, buf.frames)
    return _apply_gain_curve(buf, start, end, _curve(end - start, shape))


def fade_out(buf: AudioBuffer, start: int, end: int, shape: FadeCurve = FadeCurve.LINEAR) -> AudioBuffer:
    start, end = clamp_range(start, end, buf.frames)
    return _apply_gain_curve(buf, start, end, _curve(end - start, shape)[::-1])


def gain(buf: AudioBuffer, db: float, start: int = 0, end: int | None = None) -> AudioBuffer:
    start, end = clamp_range(start, buf.frames if end is None else end, buf.frames)
    out = buf.samples.copy()
    out[start:end] *= np.float32(10 ** (db / 20))
    return buf.with_samples(out)


def peak_db(samples: Samples) -> float:
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    return -np.inf if peak == 0 else 20 * float(np.log10(peak))


def normalize_peak(
    buf: AudioBuffer, target_db: float = -1.0, start: int = 0, end: int | None = None
) -> AudioBuffer:
    start, end = clamp_range(start, buf.frames if end is None else end, buf.frames)
    current = peak_db(buf.samples[start:end])
    if not np.isfinite(current):
        return buf
    return gain(buf, target_db - current, start, end)


def normalize_lufs(buf: AudioBuffer, target_lufs: float = -14.0) -> AudioBuffer:
    """Normalise integrated loudness of the whole buffer."""
    from music_editor.core.analysis import loudness_lufs

    current = loudness_lufs(buf)
    if not np.isfinite(current):
        return buf
    return gain(buf, target_lufs - current)


def reverse(buf: AudioBuffer, start: int = 0, end: int | None = None) -> AudioBuffer:
    start, end = clamp_range(start, buf.frames if end is None else end, buf.frames)
    out = buf.samples.copy()
    out[start:end] = out[start:end][::-1]
    return buf.with_samples(out)


def invert(buf: AudioBuffer, start: int = 0, end: int | None = None) -> AudioBuffer:
    start, end = clamp_range(start, buf.frames if end is None else end, buf.frames)
    out = buf.samples.copy()
    out[start:end] *= -1
    return buf.with_samples(out)


def to_mono(buf: AudioBuffer) -> AudioBuffer:
    return buf.with_samples(buf.samples.mean(axis=1, keepdims=True))


def to_stereo(buf: AudioBuffer) -> AudioBuffer:
    if buf.channels == 2:
        return buf
    mono = buf.samples.mean(axis=1, keepdims=True)
    return buf.with_samples(np.repeat(mono, 2, axis=1))


def crossfade_join(a: AudioBuffer, b: AudioBuffer, frames: int) -> AudioBuffer:
    """Join a then b, overlapping the last/first `frames` with an equal power crossfade."""
    frames = max(0, min(frames, a.frames, b.frames))
    bs = _match_channels(b, a.channels)
    if frames == 0:
        return _concat(a.sample_rate, a.samples, bs)
    t = np.linspace(0, np.pi / 2, frames, dtype=np.float32)[:, None]
    mid = a.samples[-frames:] * np.cos(t) + bs[:frames] * np.sin(t)
    return _concat(a.sample_rate, a.samples[:-frames], mid.astype(np.float32), bs[frames:])


def remove_silence(
    buf: AudioBuffer, threshold_db: float = -50.0, min_silence: float = 0.3, keep: float = 0.05
) -> AudioBuffer:
    """Remove stretches quieter than threshold that last at least min_silence seconds.

    `keep` seconds of each silent stretch are left at both edges so cuts are not abrupt.
    """
    win = max(1, int(buf.sample_rate * 0.01))
    level = np.abs(buf.samples).max(axis=1)
    n_win = buf.frames // win
    if n_win == 0:
        return buf
    env = level[: n_win * win].reshape(n_win, win).max(axis=1)
    quiet = env < 10 ** (threshold_db / 20)
    keep_mask = np.ones(buf.frames, dtype=bool)
    min_wins = max(1, int(min_silence * buf.sample_rate / win))
    keep_frames = int(keep * buf.sample_rate)
    i = 0
    while i < n_win:
        if quiet[i]:
            j = i
            while j < n_win and quiet[j]:
                j += 1
            if j - i >= min_wins:
                s, e = i * win + keep_frames, j * win - keep_frames
                if e > s:
                    keep_mask[s:e] = False
            i = j
        else:
            i += 1
    return buf.with_samples(buf.samples[keep_mask])


def nearest_zero_crossing(buf: AudioBuffer, frame: int, search: int = 1000) -> int:
    """Return the frame of the zero crossing closest to `frame` (mixed to mono), or `frame` if none."""
    if buf.frames < 2:
        return frame
    lo, hi = max(0, frame - search), min(buf.frames - 1, frame + search)
    mono = buf.samples[lo : hi + 1].mean(axis=1)
    signs = np.signbit(mono)
    crossings = np.nonzero(signs[1:] != signs[:-1])[0] + lo + 1
    if crossings.size == 0:
        return frame
    return int(crossings[np.argmin(np.abs(crossings - frame))])
