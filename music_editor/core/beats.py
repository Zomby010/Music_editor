"""Beat and key analysis: onsets, tempo (BPM), beat grid and musical key.

Written with numpy/scipy only (no librosa) so it installs everywhere and stays fast.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray
from scipy.signal import find_peaks, stft

from music_editor.core.audio_buffer import AudioBuffer

Floats = NDArray[np.float64]

HOP = 512
NFFT = 2048
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
# Krumhansl-Kessler key profiles
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


@dataclass
class BeatInfo:
    bpm: float
    beats: list[int] = field(default_factory=list)  # frame positions of beats
    downbeats: list[int] = field(default_factory=list)  # every 4th beat, best guess
    key: str = ""
    confidence: float = 0.0


def _mono(buf: AudioBuffer) -> NDArray[np.float32]:
    out: NDArray[np.float32] = buf.samples.mean(axis=1).astype(np.float32)
    return out


def _spectrogram(buf: AudioBuffer) -> Floats:
    mono = _mono(buf)
    if mono.size < NFFT:
        mono = np.pad(mono, (0, NFFT - mono.size))
    # Centred frames: column k describes the audio around sample k * HOP.
    _, _, z = stft(mono, nperseg=NFFT, noverlap=NFFT - HOP, boundary="zeros", padded=True)
    mag: Floats = np.abs(z).astype(np.float64)
    return mag


def onset_envelope(buf: AudioBuffer) -> Floats:
    """Spectral flux on a log magnitude spectrogram, one value per hop of 512 samples."""
    mag = np.log1p(100 * _spectrogram(buf))
    # Diff against silence before the start, so a hit right at frame 0 still counts.
    flux = np.maximum(0.0, np.diff(mag, axis=1, prepend=0.0)).sum(axis=0)
    if flux.max() > 0:
        flux /= flux.max()
    env: Floats = flux
    return env


def detect_onsets(buf: AudioBuffer, sensitivity: float = 0.5, min_gap: float = 0.05) -> list[int]:
    """Frame positions of hits/transients. sensitivity 0..1: higher finds quieter hits."""
    env = onset_envelope(buf)
    if env.size < 3:
        return []
    # Adaptive threshold: local mean plus a margin that shrinks as sensitivity grows.
    win = max(1, int(0.25 * buf.sample_rate / HOP))
    local = np.convolve(env, np.ones(win) / win, mode="same")
    margin = (1.0 - float(np.clip(sensitivity, 0, 1))) * 0.3 + 0.02
    distance = max(1, int(min_gap * buf.sample_rate / HOP))
    # Pad so a peak in the very first column can be found too.
    padded = np.concatenate([[0.0], env])
    peaks, _ = find_peaks(padded, height=np.concatenate([[1.0], local]) + margin, distance=distance)
    frames: list[int] = []
    mono = np.abs(_mono(buf))
    for p in peaks - 1:
        # The column covers NFFT samples around p * HOP: find where the attack starts inside it.
        centre = int(p * HOP)
        lo = max(0, centre - NFFT // 2, frames[-1] + 1 if frames else 0)
        seg = mono[lo : centre + NFFT // 2]
        f = centre
        if seg.size and seg.max() > 0:
            f = lo + int(np.argmax(seg > 0.2 * seg.max()))
        f = min(f, buf.frames - 1)
        if not frames or f - frames[-1] >= distance * HOP // 2:
            frames.append(f)
    return frames


def estimate_tempo(buf: AudioBuffer, lo: float = 60.0, hi: float = 200.0) -> tuple[float, float]:
    """Return (bpm, confidence 0..1) from the autocorrelation of the onset envelope."""
    env = onset_envelope(buf)
    env = env - env.mean()
    if env.size < 8 or not np.any(env):
        return 120.0, 0.0
    ac = np.correlate(env, env, mode="full")[env.size - 1 :]
    ac /= ac[0] or 1.0
    fps = buf.sample_rate / HOP
    lags = np.arange(ac.size)
    with np.errstate(divide="ignore"):
        bpms = 60.0 * fps / np.where(lags == 0, np.inf, lags)
    valid = (bpms >= lo) & (bpms <= hi)
    if not valid.any():
        return 120.0, 0.0
    # Prefer tempos near 120 a little (log-Gaussian weight), like most beat trackers.
    weight = np.exp(-0.5 * (np.log2(np.where(valid, bpms, 1) / 120.0) / 1.0) ** 2)
    score = np.where(valid, ac * weight, -np.inf)
    lag = int(np.argmax(score))
    # Refine with parabolic interpolation for sub-lag precision.
    if 1 <= lag < ac.size - 1:
        a, b, c = ac[lag - 1], ac[lag], ac[lag + 1]
        denom = a - 2 * b + c
        shift = 0.5 * (a - c) / denom if denom else 0.0
    else:
        shift = 0.0
    bpm = 60.0 * fps / (lag + shift)
    return float(bpm), float(max(0.0, min(1.0, ac[lag])))


def beat_grid(buf: AudioBuffer, bpm: float) -> list[int]:
    """Beat frame positions for a steady tempo, phase aligned to the strongest onsets."""
    if bpm <= 0 or buf.frames == 0:
        return []
    period = 60.0 / bpm * buf.sample_rate
    onsets = detect_onsets(buf, 0.5)
    phase = 0.0
    if onsets:
        env = onset_envelope(buf)
        pos = np.array(onsets, dtype=np.float64)
        weight = env[np.minimum((pos / HOP).round().astype(int), env.size - 1)] + 1e-6
        # Circular mean of where each onset falls inside a beat, louder onsets count more.
        angle = float(np.angle((weight * np.exp(2j * np.pi * pos / period)).sum()))
        phase = (angle / (2 * np.pi)) % 1.0 * period
    grid = np.arange(phase - period, buf.frames, period)
    grid = grid[grid >= -0.1 * period]
    return [max(0, int(round(g))) for g in grid]


def detect_key(buf: AudioBuffer) -> tuple[str, float]:
    """Musical key like 'A minor' using a chroma profile and Krumhansl key profiles."""
    mag = _spectrogram(buf)
    freqs = np.fft.rfftfreq(NFFT, 1 / buf.sample_rate)
    ok = (freqs > 55) & (freqs < 2000)
    if not ok.any() or mag[ok].sum() == 0:
        return "", 0.0
    pitch = np.round(12 * np.log2(freqs[ok] / 440.0) + 69).astype(int) % 12
    energy = mag[ok].sum(axis=1)
    chroma = np.bincount(pitch, weights=energy, minlength=12)
    chroma = chroma / (chroma.max() or 1)
    best, name = -2.0, ""
    for i in range(12):
        for profile, mode in ((MAJOR, "major"), (MINOR, "minor")):
            r = float(np.corrcoef(chroma, np.roll(profile, i))[0, 1])
            if r > best:
                best, name = r, f"{NOTE_NAMES[i]} {mode}"
    return name, max(0.0, best)


def analyze(buf: AudioBuffer) -> BeatInfo:
    bpm, conf = estimate_tempo(buf)
    beats = beat_grid(buf, bpm)
    key, _ = detect_key(buf)
    return BeatInfo(round(bpm, 1), beats, beats[::4], key, conf)


def beats_from_bpm(bpm: float, first: int, frames: int, rate: int) -> list[int]:
    step = 60.0 / bpm * rate
    return [int(first + i * step) for i in range(int((frames - first) / step) + 1)]


def tap_tempo(times: list[float]) -> float | None:
    """BPM from tap times in seconds (uses the last 8 taps)."""
    if len(times) < 2:
        return None
    t = np.array(times[-8:])
    gaps = np.diff(t)
    gaps = gaps[(gaps > 0.2) & (gaps < 2.0)]
    if gaps.size == 0:
        return None
    return float(round(60.0 / float(np.median(gaps)), 1))


def snap(frame: int, beats: list[int], subdivisions: int = 1) -> int:
    """Snap a frame to the nearest beat (or subdivision of a beat)."""
    if len(beats) < 2:
        return frame
    grid = np.array(beats, dtype=np.float64)
    if subdivisions > 1:
        pts = [grid[:-1] + (grid[1:] - grid[:-1]) * k / subdivisions for k in range(subdivisions)]
        grid = np.sort(np.concatenate([*pts, grid[-1:]]))
    return int(grid[np.argmin(np.abs(grid - frame))])
