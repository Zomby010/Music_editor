from __future__ import annotations

import numpy as np
import pytest

from music_editor.core import beats, slicer
from music_editor.core.audio_buffer import AudioBuffer

RATE = 44_100


def click_track(bpm: float, seconds: float = 8.0, rate: int = RATE) -> AudioBuffer:
    n = int(seconds * rate)
    out = np.zeros(n, np.float32)
    step = 60.0 / bpm * rate
    k = np.arange(800)
    click = (np.exp(-k / 120) * np.sin(2 * np.pi * 1500 * k / rate)).astype(np.float32)
    pos = 0.0
    while int(pos) + click.size < n:
        out[int(pos) : int(pos) + click.size] += click
        pos += step
    return AudioBuffer(np.stack([out, out], axis=1), rate)


def drum(kind: str, rate: int = RATE) -> np.ndarray:
    t = np.arange(int(0.25 * rate)) / rate
    if kind == "kick":
        return (np.sin(2 * np.pi * (50 + 100 * np.exp(-t * 40)) * t) * np.exp(-t * 12)).astype(np.float32)
    rng = np.random.default_rng(1)
    noise = rng.standard_normal(t.size)
    if kind == "hat":
        noise = np.diff(np.diff(noise, prepend=0), prepend=0)  # high-passed
        noise /= np.abs(noise).max()
        return (noise * np.exp(-t * 60) * 0.4).astype(np.float32)
    body = np.sin(2 * np.pi * 200 * t)
    return ((0.5 * noise + body) * np.exp(-t * 25) * 0.5).astype(np.float32)


def drum_loop(rate: int = RATE) -> AudioBuffer:
    pattern = ["kick", "hat", "snare", "hat"] * 4
    gap = int(0.3 * rate)
    out = np.zeros(gap * len(pattern) + rate, np.float32)
    for i, k in enumerate(pattern):
        d = drum(k)
        out[i * gap : i * gap + d.size] += d
    return AudioBuffer(np.stack([out, out], axis=1), rate)


@pytest.mark.parametrize("bpm", [90.0, 120.0, 140.0])
def test_tempo_of_click_track(bpm):
    found, conf = beats.estimate_tempo(click_track(bpm))
    assert abs(found - bpm) < 1.0
    assert conf > 0.2


def test_onsets_line_up_with_clicks():
    buf = click_track(120, seconds=4)
    on = beats.detect_onsets(buf, 0.5)
    expected = [int(i * 0.5 * RATE) for i in range(8)]
    assert len(on) == len(expected)
    assert all(abs(a - b) < 0.01 * RATE for a, b in zip(on, expected, strict=True))


def test_beat_grid_phase():
    buf = click_track(100, seconds=6)
    grid = beats.beat_grid(buf, 100)
    assert abs(grid[0]) < 0.02 * RATE
    assert abs((grid[1] - grid[0]) - 0.6 * RATE) < 0.02 * RATE


def test_key_of_a_minor_chord():
    t = np.arange(RATE * 2) / RATE
    notes = [220.0, 261.63, 329.63, 110.0]  # A C E A
    mono = sum(np.sin(2 * np.pi * f * t) for f in notes).astype(np.float32) * 0.2
    key, conf = beats.detect_key(AudioBuffer(np.stack([mono, mono], 1), RATE))
    assert key in {"A minor", "C major"}
    assert conf > 0


def test_tap_tempo_and_snap():
    assert beats.tap_tempo([0, 0.5, 1.0, 1.5]) == 120.0
    assert beats.tap_tempo([0]) is None
    grid = [0, 100, 200]
    assert beats.snap(130, grid) == 100
    assert beats.snap(130, grid, subdivisions=4) == 125


def test_slice_modes():
    buf = click_track(120, seconds=4)
    assert len(slicer.slice_points(buf, slicer.SliceMode.TRANSIENTS)) == 8
    assert len(slicer.slice_points(buf, slicer.SliceMode.EQUAL, parts=5)) == 5
    grid = slicer.slice_points(buf, slicer.SliceMode.GRID, division=2, bpm=120)
    assert len(grid) == 16
    pts = slicer.slice_points(buf, slicer.SliceMode.EQUAL, parts=4)
    pieces = slicer.make_slices(buf, pts, trim_silence=False)
    assert sum(p.frames for p in pieces) == buf.frames
    assert all(abs(p.samples[0]).max() < 1e-3 for p in pieces)  # faded in, no click


def test_one_shots_find_each_drum():
    hits = slicer.best_one_shots(drum_loop(), groups=3, per_group=1)
    labels = {h.label.split("_")[0] for h in hits}
    assert labels == {"Kick", "Snare", "HiHat"}
    assert len(hits) == 3


def test_export_kit(tmp_path):
    hits = slicer.best_one_shots(drum_loop(), groups=3, per_group=1)
    paths = slicer.export_kit(hits, tmp_path / "kit")
    assert len(paths) == 3 and all(p.exists() for p in paths)
