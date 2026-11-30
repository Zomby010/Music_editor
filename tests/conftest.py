"""Shared fixtures. All test audio is generated, nothing is stored in the repo."""

from __future__ import annotations

import os

import numpy as np
import pytest

from music_editor.core.audio_buffer import AudioBuffer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

RATE = 48_000


def sine(freq: float = 440.0, seconds: float = 1.0, amp: float = 0.5, rate: int = RATE) -> AudioBuffer:
    t = np.arange(int(seconds * rate)) / rate
    mono = (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    return AudioBuffer(np.stack([mono, mono], axis=1), rate)


@pytest.fixture
def tone() -> AudioBuffer:
    return sine()


@pytest.fixture
def stereo_lr() -> AudioBuffer:
    """Left channel 440 Hz, right channel 660 Hz, so channel mixups are visible."""
    left, right = sine(440).samples[:, 0], sine(660, amp=0.25).samples[:, 0]
    return AudioBuffer(np.stack([left, right], axis=1), RATE)


@pytest.fixture
def ramp() -> AudioBuffer:
    """Values 0..n-1 so positions of every frame can be checked exactly."""
    n = 1000
    data = np.arange(n, dtype=np.float32)[:, None].repeat(2, axis=1) / n
    return AudioBuffer(data, RATE)


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSIC_EDITOR_HOME", str(tmp_path / "home"))
