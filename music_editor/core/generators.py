"""Sound generators: tones, noise, 808 kick, sub bass, riser, impact and silence."""

from __future__ import annotations

from enum import StrEnum

import numpy as np
from numpy.typing import NDArray
from scipy.signal import butter, sosfilt

from music_editor.core.audio_buffer import AudioBuffer

Floats = NDArray[np.float64]


class Wave(StrEnum):
    SINE = "sine"
    SQUARE = "square"
    SAW = "saw"
    TRIANGLE = "triangle"
    NOISE = "noise"


class NoiseColor(StrEnum):
    WHITE = "white"
    PINK = "pink"
    BROWN = "brown"


def _buf(mono: Floats, rate: int, amp: float = 1.0) -> AudioBuffer:
    x = (np.clip(mono * amp, -1, 1)).astype(np.float32)
    return AudioBuffer(np.stack([x, x], axis=1), rate)


def _osc(wave: Wave, phase: Floats) -> Floats:
    """phase in cycles."""
    frac = phase % 1.0
    if wave is Wave.SQUARE:
        return np.where(frac < 0.5, 1.0, -1.0)
    if wave is Wave.SAW:
        return 2 * frac - 1
    if wave is Wave.TRIANGLE:
        return 4 * np.abs(frac - 0.5) - 1
    return np.sin(2 * np.pi * phase)


def _fade(x: Floats, rate: int, ms: float = 5.0) -> Floats:
    n = min(x.size // 2, int(ms / 1000 * rate))
    if n > 0:
        ramp = np.linspace(0, 1, n)
        x[:n] *= ramp
        x[-n:] *= ramp[::-1]
    return x


def noise(
    seconds: float, color: NoiseColor = NoiseColor.WHITE, amp: float = 0.5, rate: int = 48_000, seed: int = 0
) -> AudioBuffer:
    n = int(seconds * rate)
    rng = np.random.default_rng(seed)
    white = rng.standard_normal(n)
    if color is NoiseColor.WHITE or n == 0:
        x = white
    else:
        spec = np.fft.rfft(white)
        f = np.fft.rfftfreq(n, 1 / rate)
        f[0] = f[1] if f.size > 1 else 1.0
        spec /= np.sqrt(f) if color is NoiseColor.PINK else f
        x = np.fft.irfft(spec, n)
    if x.size:
        x = x / (np.abs(x).max() or 1)
    return _buf(_fade(x, rate), rate, amp)


def tone(wave: Wave, freq: float, seconds: float, amp: float = 0.5, rate: int = 48_000) -> AudioBuffer:
    if wave is Wave.NOISE:
        return noise(seconds, amp=amp, rate=rate)
    t = np.arange(int(seconds * rate)) / rate
    return _buf(_fade(_osc(wave, freq * t), rate), rate, amp)


def silence(seconds: float, rate: int = 48_000) -> AudioBuffer:
    return AudioBuffer(np.zeros((int(seconds * rate), 2), np.float32), rate)


def kick_808(
    freq: float = 50.0,
    start_freq: float = 160.0,
    pitch_decay: float = 0.06,
    decay: float = 0.9,
    drive: float = 0.2,
    click: float = 0.3,
    rate: int = 48_000,
) -> AudioBuffer:
    """Sine with a fast falling pitch envelope and a long amplitude tail, like a classic 808 kick."""
    n = int((decay * 1.5 + 0.05) * rate)
    t = np.arange(n) / rate
    f = freq + (start_freq - freq) * np.exp(-t / max(pitch_decay, 1e-3))
    phase = np.cumsum(f) / rate
    env = np.exp(-t / max(decay / 3, 1e-3))
    x = np.sin(2 * np.pi * phase) * env
    if click > 0:
        x += click * np.random.default_rng(0).standard_normal(n) * np.exp(-t / 0.004)
    if drive > 0:
        x = np.tanh(x * (1 + drive * 8)) / np.tanh(1 + drive * 8)
    return _buf(_fade(x, rate, 2), rate, 0.9)


def sub_bass(
    note_hz: float = 55.0,
    seconds: float = 1.0,
    glide_from: float = 0.0,
    glide_time: float = 0.08,
    rate: int = 48_000,
) -> AudioBuffer:
    """Clean sub bass note, optionally gliding in from another pitch."""
    t = np.arange(int(seconds * rate)) / rate
    f = np.full(t.size, note_hz)
    if glide_from > 0:
        f = note_hz + (glide_from - note_hz) * np.exp(-t / max(glide_time, 1e-3))
    x = np.sin(2 * np.pi * np.cumsum(f) / rate)
    x = np.tanh(1.5 * x) / np.tanh(1.5)
    return _buf(_fade(x, rate, 10), rate, 0.8)


def riser(
    seconds: float = 4.0,
    start_hz: float = 200.0,
    end_hz: float = 4000.0,
    noise_mix: float = 0.5,
    rate: int = 48_000,
) -> AudioBuffer:
    """Rising sweep (saw plus filtered noise) that gets louder, for build ups and transitions."""
    n = int(seconds * rate)
    t = np.arange(n) / rate
    f = start_hz * (end_hz / start_hz) ** (t / max(seconds, 1e-3))
    tonal = _osc(Wave.SAW, np.cumsum(f) / rate) * 0.5
    nz = np.random.default_rng(1).standard_normal(n)
    out = np.zeros(n)
    block = 1024
    for s in range(0, n, block):
        cutoff = float(np.clip(f[s] * 2, 50, rate / 2 - 200))
        sos = butter(2, cutoff, "low", fs=rate, output="sos")
        out[s : s + block] = sosfilt(sos, nz[s : s + block])
    out /= np.abs(out).max() or 1
    x = (1 - noise_mix) * tonal + noise_mix * out
    env = (t / max(seconds, 1e-3)) ** 2
    return _buf(_fade(x * env, rate), rate, 0.8)


def impact(seconds: float = 2.5, rate: int = 48_000) -> AudioBuffer:
    """Boom plus a noise burst: a cinematic hit or whoosh landing."""
    boom = kick_808(freq=38, start_freq=120, pitch_decay=0.1, decay=seconds, drive=0.4, click=0.5, rate=rate)
    n = boom.frames
    t = np.arange(n) / rate
    nz = np.random.default_rng(2).standard_normal(n) * np.exp(-t / 0.25) * 0.4
    sos = butter(2, 3000, "low", fs=rate, output="sos")
    x = boom.samples[:, 0] + sosfilt(sos, nz)
    return _buf(x / (np.abs(x).max() or 1), rate, 0.9)


def whoosh(seconds: float = 1.5, rate: int = 48_000) -> AudioBuffer:
    """Noise swept up then down, for quick transitions."""
    n = int(seconds * rate)
    t = np.arange(n) / rate
    nz = np.random.default_rng(3).standard_normal(n)
    out = np.zeros(n)
    block = 512
    for s in range(0, n, block):
        pos = s / max(n, 1)
        cutoff = 300 + 6000 * np.sin(np.pi * pos) ** 2
        sos = butter(2, cutoff, "low", fs=rate, output="sos")
        out[s : s + block] = sosfilt(sos, nz[s : s + block])
    env = np.sin(np.pi * t / max(seconds, 1e-3)) ** 2
    out = out * env
    return _buf(out / (np.abs(out).max() or 1), rate, 0.7)


def note_to_hz(note: str) -> float:
    """'A4' -> 440.0, 'C#2' -> 69.3."""
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    note = (
        note.strip()
        .upper()
        .replace("DB", "C#")
        .replace("EB", "D#")
        .replace("GB", "F#")
        .replace("AB", "G#")
        .replace("BB", "A#")
    )
    i = 2 if len(note) > 2 and note[1] == "#" else 1
    pitch, octave = note[:i], int(note[i:])
    midi = names.index(pitch) + 12 * (octave + 1)
    return float(440.0 * 2 ** ((midi - 69) / 12))
