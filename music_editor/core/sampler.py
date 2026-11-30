"""Pad sampler: 4 banks of 16 pads, per pad sound shaping, kits on disk and a live voice mixer.

`render_pad` turns a pad into the exact audio it plays (used by the live mixer and by the step
sequencer). `VoiceMixer` mixes playing pads inside the audio callback without allocating.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.signal import butter, sosfilt

from music_editor.core.audio_buffer import AudioBuffer

BANKS = 4
PADS_PER_BANK = 16
# Computer keyboard layout, top row of the grid first.
PAD_KEYS = "1234QWERASDFZXCV"


class PadMode(StrEnum):
    ONE_SHOT = "one_shot"  # plays to the end whatever you do
    HOLD = "hold"  # plays while the key is held, then releases
    LOOP = "loop"  # loops while held


@dataclass
class Pad:
    name: str = ""
    audio: AudioBuffer | None = field(default=None, repr=False, compare=False)
    volume_db: float = 0.0
    pan: float = 0.0  # -1 left .. 1 right
    pitch: float = 0.0  # semitones
    cents: float = 0.0
    start: float = 0.0  # 0..1 of the sample
    end: float = 1.0
    reverse: bool = False
    mode: PadMode = PadMode.ONE_SHOT
    choke: int = 0  # 0 = none; pads in the same group cut each other off
    attack: float = 0.002  # seconds
    decay: float = 0.0
    sustain: float = 1.0  # level 0..1
    release: float = 0.05
    cutoff: float = 20000.0  # Hz low pass; 20000 = off
    resonance: float = 0.0  # 0..1

    @property
    def empty(self) -> bool:
        return self.audio is None or self.audio.frames == 0

    def settings(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("audio", None)
        d["mode"] = str(self.mode)
        return d


def _resample(x: NDArray[np.float32], ratio: float) -> NDArray[np.float32]:
    """Speed up by `ratio` (2 = one octave up), linear interpolation."""
    if abs(ratio - 1) < 1e-6 or x.shape[0] < 2:
        return x
    n = max(1, int(x.shape[0] / ratio))
    pos = np.arange(n) * ratio
    i = np.minimum(pos.astype(np.int64), x.shape[0] - 2)
    f = (pos - i)[:, None].astype(np.float32)
    out: NDArray[np.float32] = (x[i] * (1 - f) + x[i + 1] * f).astype(np.float32)
    return out


def envelope(pad: Pad, frames: int, rate: int, hold_frames: int | None = None) -> NDArray[np.float32]:
    """ADSR gain curve. One-shots sustain to the end and release over the last `release` seconds."""
    a = int(pad.attack * rate)
    d = int(pad.decay * rate)
    r = int(pad.release * rate)
    if hold_frames is None:
        r = min(r, frames // 4)  # a short one-shot must still be heard, not spend itself fading
        hold_frames = max(0, frames - r)
    env = np.full(frames, pad.sustain, np.float32)
    if a > 0:
        env[: min(a, frames)] = np.linspace(0, 1, a, dtype=np.float32)[: min(a, frames)]
    if d > 0 and a < frames:
        seg = np.linspace(1, pad.sustain, d, dtype=np.float32)[: max(0, frames - a)]
        env[a : a + seg.size] = seg
    if r > 0 and hold_frames < frames:
        level = float(env[min(hold_frames, frames - 1)])
        tail = np.linspace(level, 0, r, dtype=np.float32)[: frames - hold_frames]
        env[hold_frames : hold_frames + tail.size] = tail
        env[hold_frames + tail.size :] = 0
    return env


def render_pad(pad: Pad, rate: int, velocity: float = 1.0, hold_seconds: float | None = None) -> AudioBuffer:
    """The audio this pad makes when hit (velocity 0..1). Always stereo at `rate`."""
    if pad.audio is None or pad.empty:
        return AudioBuffer(np.zeros((0, 2), np.float32), rate)
    src = pad.audio
    x = src.samples if src.channels == 2 else np.repeat(src.samples[:, :1], 2, axis=1)
    s = int(np.clip(pad.start, 0, 1) * src.frames)
    e = int(np.clip(pad.end, 0, 1) * src.frames)
    if e <= s:
        e = min(src.frames, s + 1)
    x = x[s:e]
    if pad.reverse:
        x = x[::-1]
    ratio = 2 ** ((pad.pitch + pad.cents / 100) / 12) * src.sample_rate / rate
    x = _resample(np.ascontiguousarray(x, dtype=np.float32), ratio)
    if pad.mode is PadMode.LOOP and hold_seconds is not None and x.shape[0] > 0:
        need = int(hold_seconds * rate) + int(pad.release * rate)
        reps = int(np.ceil(need / x.shape[0]))
        x = np.tile(x, (max(1, reps), 1))[:need]
    hold = None
    if hold_seconds is not None and pad.mode is not PadMode.ONE_SHOT:
        hold = min(x.shape[0], int(hold_seconds * rate))
        x = x[: hold + int(pad.release * rate)]
    if pad.cutoff < 19000 and x.shape[0] > 0:
        q = 0.707 + pad.resonance * 8
        sos = butter(2, min(pad.cutoff, rate / 2 - 100), "low", fs=rate, output="sos")
        x = sosfilt(sos, x, axis=0).astype(np.float32)
        if q > 0.8:  # a little resonant bump at the cutoff
            peak = butter(
                2, [pad.cutoff * 0.85, min(pad.cutoff * 1.15, rate / 2 - 50)], "band", fs=rate, output="sos"
            )
            x = (x + sosfilt(peak, x, axis=0) * pad.resonance * 2).astype(np.float32)
    env = envelope(pad, x.shape[0], rate, hold)
    gain = 10 ** (pad.volume_db / 20) * float(np.clip(velocity, 0, 1))
    angle = (np.clip(pad.pan, -1, 1) + 1) * np.pi / 4
    pan = np.array([np.cos(angle), np.sin(angle)], np.float32) * np.sqrt(2)
    out = (x * env[:, None] * pan[None, :] * gain).astype(np.float32)
    return AudioBuffer(out, rate)


@dataclass
class Kit:
    name: str = "New kit"
    pads: list[Pad] = field(default_factory=lambda: [Pad() for _ in range(BANKS * PADS_PER_BANK)])

    def pad(self, bank: int, index: int) -> Pad:
        return self.pads[bank * PADS_PER_BANK + index]

    def assign(self, slot: int, name: str, audio: AudioBuffer) -> None:
        old = self.pads[slot]
        self.pads[slot] = Pad(name=name, audio=audio, choke=old.choke, mode=old.mode)

    def save(self, folder: Path) -> Path:
        """kit.json plus one WAV per used pad."""
        import soundfile as sf

        folder.mkdir(parents=True, exist_ok=True)
        pads = []
        for i, p in enumerate(self.pads):
            d = p.settings()
            if p.audio is not None and not p.empty:
                fn = f"pad_{i:02d}.wav"
                sf.write(folder / fn, p.audio.samples, p.audio.sample_rate, subtype="FLOAT")
                d["file"] = fn
            pads.append(d)
        path = folder / "kit.json"
        path.write_text(
            json.dumps({"schema_version": 1, "name": self.name, "pads": pads}, indent=2), encoding="utf-8"
        )
        return path

    @classmethod
    def load(cls, folder: Path) -> Kit:
        import soundfile as sf

        data = json.loads((folder / "kit.json").read_text(encoding="utf-8"))
        kit = cls(str(data.get("name", folder.name)))
        fields = set(Pad.__dataclass_fields__) - {"audio"}
        for i, d in enumerate(data.get("pads", [])[: len(kit.pads)]):
            pad = Pad(**{k: v for k, v in d.items() if k in fields})
            pad.mode = PadMode(str(d.get("mode", "one_shot")))
            if d.get("file") and (folder / d["file"]).exists():
                arr, sr = sf.read(folder / d["file"], dtype="float32", always_2d=True)
                pad.audio = AudioBuffer(arr, int(sr))
            kit.pads[i] = pad
        return kit


def key_to_pad(key: str) -> int | None:
    """Pad index 0..15 for a keyboard key, or None."""
    k = key.upper()
    return PAD_KEYS.index(k) if len(k) == 1 and k in PAD_KEYS else None


# ---------------------------------------------------------------- live voices
class VoiceMixer:
    """Fixed pool of voices mixed in the audio callback. Triggering happens on the UI thread."""

    MAX = 32

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: list[NDArray[np.float32] | None] = [None] * self.MAX
        self._pos = [0] * self.MAX
        self._slot = [-1] * self.MAX
        self._choke = [0] * self.MAX
        self._loop = [False] * self.MAX
        self._fade = [0] * self.MAX  # frames left in a release fade, 0 = none
        self._fade_len = [1] * self.MAX
        self._age = [0] * self.MAX
        self._counter = 0

    @property
    def active(self) -> int:
        return sum(d is not None for d in self._data)

    def trigger(self, slot: int, audio: AudioBuffer, choke: int = 0, loop: bool = False) -> None:
        data = np.ascontiguousarray(audio.samples, dtype=np.float32)
        if data.shape[0] == 0:
            return
        with self._lock:
            if choke:
                for v in range(self.MAX):
                    if self._data[v] is not None and self._choke[v] == choke:
                        self._fade[v], self._fade_len[v] = 128, 128
            free = next((v for v in range(self.MAX) if self._data[v] is None), None)
            if free is None:
                free = int(np.argmin(self._age))  # steal the oldest
            self._counter += 1
            self._data[free] = data
            self._pos[free] = 0
            self._slot[free] = slot
            self._choke[free] = choke
            self._loop[free] = loop
            self._fade[free] = 0
            self._age[free] = self._counter

    def release(self, slot: int, frames: int) -> None:
        """Start fading every voice of this pad (key let go)."""
        with self._lock:
            for v in range(self.MAX):
                if self._data[v] is not None and self._slot[v] == slot and not self._fade[v]:
                    self._fade[v] = self._fade_len[v] = max(1, frames)

    def stop_all(self) -> None:
        with self._lock:
            self._data = [None] * self.MAX

    def mix_into(self, out: NDArray[np.float32]) -> None:
        """Add playing voices to `out` (frames, 2). Called from the audio thread."""
        if not self._lock.acquire(blocking=False):
            return
        try:
            frames = out.shape[0]
            for v in range(self.MAX):
                data = self._data[v]
                if data is None:
                    continue
                pos = self._pos[v]
                n = data.shape[0]
                if self._loop[v]:
                    idx = (pos + np.arange(frames)) % n
                    chunk = data[idx]
                    take = frames
                else:
                    take = min(frames, n - pos)
                    chunk = data[pos : pos + take]
                if self._fade[v]:
                    left = self._fade[v]
                    g = np.clip((left - np.arange(take)) / self._fade_len[v], 0, 1).astype(np.float32)
                    out[:take] += chunk * g[:, None]
                    self._fade[v] = max(0, left - take)
                    if self._fade[v] == 0:
                        self._data[v] = None
                        continue
                else:
                    out[:take] += chunk
                self._pos[v] = (pos + take) % n if self._loop[v] else pos + take
                if not self._loop[v] and self._pos[v] >= n:
                    self._data[v] = None
        finally:
            self._lock.release()
