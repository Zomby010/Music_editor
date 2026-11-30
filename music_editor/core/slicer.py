"""Slicing loops into pieces and finding the best one-shot drum hits."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from music_editor.core import edits
from music_editor.core.audio_buffer import AudioBuffer
from music_editor.core.beats import beats_from_bpm, detect_onsets, estimate_tempo


class SliceMode(StrEnum):
    TRANSIENTS = "transients"
    GRID = "grid"
    EQUAL = "equal"


def slice_points(
    buf: AudioBuffer,
    mode: SliceMode,
    sensitivity: float = 0.5,
    division: int = 4,
    parts: int = 8,
    bpm: float | None = None,
) -> list[int]:
    """Start frames of each slice (always includes 0)."""
    if mode is SliceMode.TRANSIENTS:
        pts = detect_onsets(buf, sensitivity)
    elif mode is SliceMode.GRID:
        bpm = bpm or estimate_tempo(buf)[0]
        # division: 1 = whole beats (quarter notes), 2 = eighths, 4 = sixteenths
        beats = beats_from_bpm(bpm * division, 0, buf.frames, buf.sample_rate)
        pts = [b for b in beats if b < buf.frames]
    else:
        parts = max(1, parts)
        pts = [round(i * buf.frames / parts) for i in range(parts)]
    pts = sorted({0, *[int(p) for p in pts if 0 <= p < buf.frames]})
    # Drop slices shorter than 10 ms.
    min_len = int(0.01 * buf.sample_rate)
    out = [pts[0]]
    for p in pts[1:]:
        if p - out[-1] >= min_len:
            out.append(p)
    return out


def make_slices(
    buf: AudioBuffer, points: list[int], trim_silence: bool = True, fade_ms: float = 3.0
) -> list[AudioBuffer]:
    """Cut at the points. Each slice gets tiny fades so it never clicks; trailing silence is trimmed."""
    bounds = [*sorted(points), buf.frames]
    fade = max(1, int(fade_ms / 1000 * buf.sample_rate))
    slices = []
    for s, e in zip(bounds[:-1], bounds[1:], strict=False):
        if e <= s:
            continue
        sl = buf.slice(s, e)
        if trim_silence:
            sl = trim_tail(sl)
        n = min(fade, sl.frames // 2)
        if n > 0:
            sl = edits.fade_in(sl, 0, n)
            sl = edits.fade_out(sl, sl.frames - n, sl.frames)
        slices.append(sl)
    return slices


def trim_tail(buf: AudioBuffer, threshold_db: float = -60.0) -> AudioBuffer:
    level = np.abs(buf.samples).max(axis=1)
    loud = np.nonzero(level > 10 ** (threshold_db / 20))[0]
    if loud.size == 0:
        return buf
    end = min(buf.frames, int(loud[-1]) + int(0.005 * buf.sample_rate))
    return buf.slice(0, max(end, 1))


# ------------------------------------------------------------------ one-shots
@dataclass
class Hit:
    start: int
    audio: AudioBuffer
    centroid: float  # Hz, brightness
    low_ratio: float  # share of energy below 150 Hz
    peak: float
    mid_ratio: float = 0.0  # share of energy 150-1000 Hz (snare body)
    label: str = ""
    group: int = 0


def _features(sl: AudioBuffer) -> tuple[float, float, float, float]:
    """(centroid Hz, low share, mid share, peak) from the power spectrum of the first 100 ms."""
    mono = sl.samples.mean(axis=1)
    n = min(mono.size, int(0.1 * sl.sample_rate)) or mono.size
    spec = np.abs(np.fft.rfft(mono[:n] * np.hanning(n))) ** 2
    freqs = np.fft.rfftfreq(n, 1 / sl.sample_rate)
    total = spec.sum() or 1.0
    centroid = float((spec * freqs).sum() / total)
    low = float(spec[freqs < 150].sum() / total)
    mid = float(spec[(freqs >= 150) & (freqs < 1000)].sum() / total)
    return centroid, low, mid, float(np.abs(mono).max())


def classify(centroid: float, low_ratio: float, mid_ratio: float = 0.0) -> str:
    """Very rough drum type from brightness, bass and body."""
    if low_ratio > 0.35 or centroid < 300:
        return "Kick"
    if mid_ratio > 0.25:
        return "Snare"
    if centroid > 5000:
        return "HiHat"
    if centroid > 2500:
        return "Cymbal"
    return "Snare"


def find_hits(buf: AudioBuffer, sensitivity: float = 0.6, max_len: float = 0.6) -> list[Hit]:
    points = detect_onsets(buf, sensitivity)
    if not points:
        return []
    bounds = [*points, buf.frames]
    hits = []
    max_frames = int(max_len * buf.sample_rate)
    for s, e in zip(bounds[:-1], bounds[1:], strict=False):
        sl = trim_tail(buf.slice(s, min(e, s + max_frames)))
        if sl.frames < int(0.01 * buf.sample_rate):
            continue
        c, low, mid, peak = _features(sl)
        hits.append(Hit(s, sl, c, low, peak, mid, classify(c, low, mid)))
    return hits


def _kmeans(x: NDArray[np.float64], k: int, iters: int = 25) -> NDArray[np.int64]:
    k = max(1, min(k, len(x)))
    # Farthest-point start: deterministic and never puts two starting centres in the same cluster.
    centers = x[[0]]
    for _ in range(k - 1):
        dist = ((x[:, None, :] - centers[None]) ** 2).sum(axis=2).min(axis=1)
        centers = np.vstack([centers, x[int(dist.argmax())]])
    labels = np.zeros(len(x), dtype=np.int64)
    for _ in range(iters):
        d = ((x[:, None, :] - centers[None]) ** 2).sum(axis=2)
        labels = d.argmin(axis=1)
        new = np.array([x[labels == i].mean(axis=0) if np.any(labels == i) else centers[i] for i in range(k)])
        if np.allclose(new, centers):
            break
        centers = new
    return labels


def group_hits(hits: list[Hit], groups: int = 4) -> list[list[Hit]]:
    """Cluster similar hits (by brightness and bass), loudest first in each group."""
    if not hits:
        return []
    feats = np.array([[np.log(max(h.centroid, 20.0)), h.low_ratio * 4, h.mid_ratio * 2] for h in hits])
    feats = (feats - feats.mean(axis=0)) / (feats.std(axis=0) + 1e-9)
    labels = _kmeans(feats, groups)
    out: dict[int, list[Hit]] = {}
    for h, lab in zip(hits, labels, strict=False):
        h.group = int(lab)
        out.setdefault(int(lab), []).append(h)
    grouped = [sorted(v, key=lambda h: -h.peak) for v in out.values()]
    return sorted(grouped, key=lambda g: np.mean([h.centroid for h in g]))


def best_one_shots(buf: AudioBuffer, groups: int = 4, per_group: int = 2) -> list[Hit]:
    """The loudest, cleanest hits of each kind, labelled and numbered (Kick_01, Snare_01...)."""
    picked: list[Hit] = []
    counts: dict[str, int] = {}
    for group in group_hits(find_hits(buf), groups):
        for h in group[:per_group]:
            kind = classify(h.centroid, h.low_ratio, h.mid_ratio)
            counts[kind] = counts.get(kind, 0) + 1
            h.label = f"{kind}_{counts[kind]:02d}"
            picked.append(h)
    return picked


def export_kit(hits: list[Hit], folder: Path) -> list[Path]:
    from music_editor.core import io

    folder.mkdir(parents=True, exist_ok=True)
    return [io.save(edits.normalize_peak(h.audio, -1.0), folder / h.label) for h in hits]
