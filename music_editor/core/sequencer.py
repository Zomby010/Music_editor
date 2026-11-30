"""Step sequencer: patterns A to H of 16 or 32 steps per pad, swing, song chains and rendering."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from music_editor.core.audio_buffer import AudioBuffer
from music_editor.core.sampler import Kit, PadMode, render_pad

PATTERN_NAMES = "ABCDEFGH"


@dataclass
class Pattern:
    name: str = "A"
    steps: int = 16
    # pad slot -> velocity per step (0 = off, 1..127)
    rows: dict[int, list[int]] = field(default_factory=dict)

    def row(self, slot: int) -> list[int]:
        r = self.rows.setdefault(slot, [0] * self.steps)
        if len(r) != self.steps:
            r[:] = (r + [0] * self.steps)[: self.steps]
        return r

    def toggle(self, slot: int, step: int, velocity: int = 100) -> None:
        r = self.row(slot)
        r[step] = 0 if r[step] else velocity

    def set_steps(self, steps: int) -> None:
        self.steps = steps
        for slot in list(self.rows):
            self.row(slot)

    def clear(self) -> None:
        self.rows.clear()

    @property
    def empty(self) -> bool:
        return not any(any(v) for v in self.rows.values())

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "steps": self.steps,
            "rows": {str(k): v for k, v in self.rows.items() if any(v)},
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Pattern:
        p = cls(str(d.get("name", "A")), int(d.get("steps", 16)))
        p.rows = {int(k): [int(x) for x in v] for k, v in d.get("rows", {}).items()}
        return p


@dataclass
class Sequencer:
    bpm: float = 120.0
    swing: float = 0.0  # 0..0.75: how late the off-beat 16ths are, as a share of a step
    patterns: dict[str, Pattern] = field(default_factory=lambda: {n: Pattern(n) for n in PATTERN_NAMES})
    song: list[str] = field(default_factory=lambda: ["A"])

    def step_seconds(self) -> float:
        return 60.0 / self.bpm / 4  # 16th notes

    def step_time(self, step: int) -> float:
        """Start time (s) of a step within a pattern, swing applied to odd steps."""
        t = step * self.step_seconds()
        if step % 2 == 1:
            t += self.swing * self.step_seconds()
        return t

    def to_json(self) -> dict[str, Any]:
        return {
            "bpm": self.bpm,
            "swing": self.swing,
            "song": list(self.song),
            "patterns": [p.to_json() for p in self.patterns.values() if not p.empty],
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Sequencer:
        s = cls(float(d.get("bpm", 120)), float(d.get("swing", 0)))
        for pd in d.get("patterns", []):
            p = Pattern.from_json(pd)
            s.patterns[p.name] = p
        s.song = [x for x in d.get("song", ["A"]) if x in s.patterns] or ["A"]
        return s


def render_pattern(seq: Sequencer, kit: Kit, pattern: Pattern, rate: int, tail: bool = True) -> AudioBuffer:
    """Render one pattern to audio. With tail, sounds ringing past the end are kept."""
    return render_song(seq, kit, [pattern.name], rate, tail, {pattern.name: pattern})


def render_song(
    seq: Sequencer,
    kit: Kit,
    chain: list[str] | None = None,
    rate: int = 48_000,
    tail: bool = True,
    patterns: dict[str, Pattern] | None = None,
) -> AudioBuffer:
    """Render patterns one after another (the song chain). Choke groups cut earlier hits."""
    pats = patterns or seq.patterns
    chain = chain if chain is not None else seq.song
    step_frames = seq.step_seconds() * rate
    events: list[tuple[int, int, int]] = []  # (frame, slot, velocity)
    offset = 0.0
    for name in chain:
        p = pats.get(name)
        if p is None:
            continue
        for slot, row in p.rows.items():
            for step, vel in enumerate(row[: p.steps]):
                if vel:
                    events.append((int(offset + seq.step_time(step) * rate), slot, vel))
        offset += p.steps * step_frames
    length = int(offset)
    cache: dict[tuple[int, int], np.ndarray] = {}
    rendered: list[tuple[int, int, np.ndarray]] = []
    for frame, slot, vel in sorted(events):
        pad = kit.pads[slot]
        if pad.empty:
            continue
        key = (slot, vel)
        if key not in cache:
            hold = seq.step_seconds() if pad.mode is not PadMode.ONE_SHOT else None
            cache[key] = render_pad(pad, rate, vel / 127, hold).samples
        rendered.append((frame, slot, cache[key]))
    end = max([length, *[f + a.shape[0] for f, _s, a in rendered]]) if tail else length
    out = np.zeros((max(end, 0), 2), np.float32)
    # choke: a hit stops the previous hit of any pad in the same group
    fade = 64
    for i, (frame, slot, audio) in enumerate(rendered):
        stop = frame + audio.shape[0]
        group = kit.pads[slot].choke
        if group:
            nxt = next(
                (f for f, s, _a in rendered[i + 1 :] if kit.pads[s].choke == group and f > frame), None
            )
            if nxt is not None:
                stop = min(stop, nxt + fade)
        n = max(0, min(stop, out.shape[0]) - frame)
        seg = audio[:n].copy()
        if n < audio.shape[0] and n > fade:
            seg[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]
        out[frame : frame + n] += seg
    return AudioBuffer(out, rate)


def quantize(
    hits: list[tuple[float, int, int]], seq: Sequencer, pattern: Pattern, strength: float = 1.0
) -> None:
    """Write live hits (seconds from pattern start, slot, velocity) into the pattern at the nearest step."""
    step = seq.step_seconds()
    length = pattern.steps * step
    for t, slot, vel in hits:
        t = t % length if length > 0 else 0
        idx = int(round(t / step)) % pattern.steps
        if strength < 1.0 and abs(t - idx * step) > step * strength / 2:
            continue
        pattern.row(slot)[idx] = max(1, min(127, vel))
