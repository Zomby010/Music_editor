"""Effects, effect chains, pitch and speed, noise reduction.

Most effects come from Spotify's pedalboard (fast C++). A few that pedalboard lacks, such as the
stereo widener, auto pan (8D), tape wobble, vinyl noise, stutter and vocal chop, are written here
with numpy. An effect chain is plain data (a list of `Effect`) so it can be saved as a preset.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pedalboard as pb
from numpy.typing import NDArray
from scipy.signal import istft, stft

from music_editor.core.audio_buffer import AudioBuffer

Samples = NDArray[np.float32]


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    default: float
    lo: float
    hi: float
    unit: str = ""
    choices: tuple[str, ...] = ()  # when set the value is an index into this list


@dataclass(frozen=True)
class EffectInfo:
    kind: str
    label: str
    params: tuple[Param, ...]
    group: str = "Effects"


def _p(name: str, label: str, default: float, lo: float, hi: float, unit: str = "") -> Param:
    return Param(name, label, default, lo, hi, unit)


FILTER_MODES = ("Low pass", "High pass", "Band pass")

EFFECTS: dict[str, EffectInfo] = {
    e.kind: e
    for e in [
        EffectInfo("gain", "Gain", (_p("db", "Gain", 0, -36, 24, "dB"),), "Utility"),
        EffectInfo(
            "eq",
            "EQ band",
            (
                _p("freq", "Frequency", 1000, 20, 20000, "Hz"),
                _p("db", "Gain", 0, -24, 24, "dB"),
                _p("q", "Q", 1, 0.1, 10),
            ),
            "EQ and filters",
        ),
        EffectInfo(
            "low_shelf",
            "Low shelf",
            (_p("freq", "Frequency", 120, 20, 1000, "Hz"), _p("db", "Gain", 0, -24, 24, "dB")),
            "EQ and filters",
        ),
        EffectInfo(
            "high_shelf",
            "High shelf",
            (_p("freq", "Frequency", 6000, 1000, 20000, "Hz"), _p("db", "Gain", 0, -24, 24, "dB")),
            "EQ and filters",
        ),
        EffectInfo("highpass", "High pass", (_p("freq", "Cutoff", 80, 20, 5000, "Hz"),), "EQ and filters"),
        EffectInfo("lowpass", "Low pass", (_p("freq", "Cutoff", 8000, 100, 20000, "Hz"),), "EQ and filters"),
        EffectInfo(
            "filter",
            "Resonant filter + LFO",
            (
                Param("mode", "Mode", 0, 0, 2, "", FILTER_MODES),
                _p("freq", "Cutoff", 1200, 40, 18000, "Hz"),
                _p("res", "Resonance", 0.3, 0, 0.95),
                _p("lfo_rate", "LFO rate", 0, 0, 10, "Hz"),
                _p("lfo_depth", "LFO depth", 0, 0, 4, "oct"),
            ),
            "EQ and filters",
        ),
        EffectInfo(
            "compressor",
            "Compressor",
            (
                _p("threshold", "Threshold", -18, -60, 0, "dB"),
                _p("ratio", "Ratio", 4, 1, 20),
                _p("attack", "Attack", 5, 0.1, 100, "ms"),
                _p("release", "Release", 100, 5, 1000, "ms"),
            ),
            "Dynamics",
        ),
        EffectInfo(
            "limiter",
            "Limiter",
            (_p("threshold", "Ceiling", -1, -24, 0, "dB"), _p("release", "Release", 100, 5, 1000, "ms")),
            "Dynamics",
        ),
        EffectInfo(
            "gate",
            "Noise gate",
            (
                _p("threshold", "Threshold", -50, -90, 0, "dB"),
                _p("ratio", "Ratio", 10, 1, 50),
                _p("release", "Release", 100, 5, 1000, "ms"),
            ),
            "Dynamics",
        ),
        EffectInfo(
            "reverb",
            "Reverb",
            (
                _p("size", "Room size", 0.5, 0, 1),
                _p("damping", "Damping", 0.5, 0, 1),
                _p("wet", "Wet", 0.33, 0, 1),
                _p("width", "Width", 1, 0, 1),
            ),
            "Space",
        ),
        EffectInfo(
            "delay",
            "Delay / echo",
            (
                _p("time", "Time", 0.375, 0.01, 2, "s"),
                _p("feedback", "Feedback", 0.35, 0, 0.95),
                _p("mix", "Mix", 0.3, 0, 1),
            ),
            "Space",
        ),
        EffectInfo(
            "tail", "Add tail (silence for echoes)", (_p("seconds", "Length", 2, 0, 10, "s"),), "Space"
        ),
        EffectInfo(
            "reverse_reverb",
            "Reverse reverb swell",
            (
                _p("size", "Room size", 0.8, 0, 1),
                _p("length", "Swell length", 1.0, 0.1, 4, "s"),
                _p("mix", "Mix", 0.8, 0, 1),
            ),
            "Space",
        ),
        EffectInfo(
            "chorus",
            "Chorus",
            (
                _p("rate", "Rate", 1, 0.05, 10, "Hz"),
                _p("depth", "Depth", 0.25, 0, 1),
                _p("mix", "Mix", 0.5, 0, 1),
            ),
            "Modulation",
        ),
        EffectInfo(
            "phaser",
            "Phaser",
            (
                _p("rate", "Rate", 1, 0.05, 10, "Hz"),
                _p("depth", "Depth", 0.5, 0, 1),
                _p("mix", "Mix", 0.5, 0, 1),
            ),
            "Modulation",
        ),
        EffectInfo(
            "flanger",
            "Flanger",
            (
                _p("rate", "Rate", 0.3, 0.05, 5, "Hz"),
                _p("depth", "Depth", 0.7, 0, 1),
                _p("feedback", "Feedback", 0.5, 0, 0.95),
                _p("mix", "Mix", 0.5, 0, 1),
            ),
            "Modulation",
        ),
        EffectInfo(
            "autopan",
            "Auto pan (8D)",
            (_p("rate", "Rate", 0.15, 0.01, 5, "Hz"), _p("depth", "Depth", 1, 0, 1)),
            "Modulation",
        ),
        EffectInfo(
            "wobble",
            "Tape wobble",
            (_p("rate", "Rate", 0.8, 0.1, 8, "Hz"), _p("depth", "Depth", 3, 0, 20, "ms")),
            "Modulation",
        ),
        EffectInfo("distortion", "Distortion", (_p("drive", "Drive", 15, 0, 60, "dB"),), "Colour"),
        EffectInfo(
            "bitcrush",
            "Bitcrusher",
            (_p("bits", "Bit depth", 8, 2, 16, "bits"), _p("downsample", "Downsample", 1, 1, 32, "x")),
            "Colour",
        ),
        EffectInfo("vinyl", "Vinyl noise", (_p("amount", "Amount", 0.3, 0, 1),), "Colour"),
        EffectInfo("widener", "Stereo widener", (_p("width", "Width", 1.5, 0, 3),), "Utility"),
        EffectInfo(
            "pitch",
            "Pitch shift",
            (_p("semitones", "Semitones", 0, -24, 24, "st"), _p("cents", "Cents", 0, -100, 100)),
            "Pitch and time",
        ),
        EffectInfo(
            "speed",
            "Speed",
            (
                _p("factor", "Speed", 1, 0.25, 4, "x"),
                Param("keep_pitch", "Keep pitch", 0, 0, 1, "", ("No (vinyl)", "Yes")),
            ),
            "Pitch and time",
        ),
        EffectInfo(
            "stutter",
            "Stutter / glitch",
            (
                _p("bpm", "BPM (0 = detect)", 0, 0, 240),
                _p("division", "Notes per beat", 4, 1, 8),
                _p("chance", "Chance", 0.35, 0, 1),
                _p("seed", "Seed", 1, 0, 99),
            ),
            "Creative",
        ),
        EffectInfo(
            "chop",
            "Vocal chop",
            (
                _p("bpm", "BPM (0 = detect)", 0, 0, 240),
                _p("division", "Notes per beat", 2, 1, 4),
                _p("snap_key", "Snap to key", 1, 0, 1),
                _p("seed", "Seed", 3, 0, 99),
            ),
            "Creative",
        ),
        EffectInfo("vst3", "VST3 plugin (experimental)", (), "Plugins"),
    ]
}


@dataclass
class Effect:
    kind: str
    params: dict[str, float] = field(default_factory=dict)
    bypass: bool = False
    path: str = ""  # VST3 plugin file, only for kind "vst3"

    def value(self, name: str) -> float:
        if name in self.params:
            return float(self.params[name])
        for p in EFFECTS[self.kind].params:
            if p.name == name:
                return p.default
        raise KeyError(name)

    @property
    def label(self) -> str:
        if self.kind == "vst3":
            from pathlib import Path

            return f"{Path(self.path).stem} (VST3)"
        return EFFECTS[self.kind].label if self.kind in EFFECTS else self.kind

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {"kind": self.kind, "params": dict(self.params), "bypass": self.bypass}
        if self.path:
            d["path"] = self.path
        return d

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Effect:
        return cls(
            str(d["kind"]),
            {k: float(v) for k, v in d.get("params", {}).items()},
            bool(d.get("bypass", False)),
            str(d.get("path", "")),
        )


def make(kind: str, **params: float) -> Effect:
    if kind not in EFFECTS:
        raise ValueError(f"Unknown effect: {kind}")
    return Effect(kind, {k: float(v) for k, v in params.items()})


# ---------------------------------------------------------------- helpers
def _planar(buf: AudioBuffer) -> Samples:
    """pedalboard wants (channels, frames)."""
    return np.ascontiguousarray(buf.samples.T, dtype=np.float32)


def _from_planar(x: NDArray[Any], rate: int) -> AudioBuffer:
    return AudioBuffer(np.ascontiguousarray(np.asarray(x, dtype=np.float32).T), rate)


def _run(plugin: Any, buf: AudioBuffer) -> AudioBuffer:
    board = pb.Pedalboard([plugin])  # type: ignore[attr-defined]
    out = board(_planar(buf), buf.sample_rate)
    return _from_planar(out, buf.sample_rate)


def _stereo(buf: AudioBuffer) -> AudioBuffer:
    if buf.channels == 2:
        return buf
    return buf.with_samples(np.repeat(buf.samples[:, :1], 2, axis=1))


def resample_speed(buf: AudioBuffer, factor: float) -> AudioBuffer:
    """Play faster or slower like a record: pitch and tempo change together."""
    if factor <= 0 or abs(factor - 1) < 1e-6 or buf.frames < 2:
        return buf
    n = max(1, int(round(buf.frames / factor)))
    src = np.arange(n) * factor
    i = np.minimum(src.astype(np.int64), buf.frames - 2)
    frac = (src - i)[:, None].astype(np.float32)
    s = buf.samples
    return buf.with_samples((s[i] * (1 - frac) + s[i + 1] * frac).astype(np.float32))


def change_tempo(buf: AudioBuffer, factor: float, keep_formants: bool = True) -> AudioBuffer:
    """Faster (factor > 1) or slower without changing pitch."""
    if abs(factor - 1) < 1e-6:
        return buf
    out = pb.time_stretch(
        _planar(buf), buf.sample_rate, stretch_factor=float(factor), preserve_formants=keep_formants
    )
    return _from_planar(out, buf.sample_rate)


def change_pitch(buf: AudioBuffer, semitones: float, keep_formants: bool = False) -> AudioBuffer:
    """Pitch up or down without changing length."""
    if abs(semitones) < 1e-6:
        return buf
    out = pb.time_stretch(
        _planar(buf),
        buf.sample_rate,
        stretch_factor=1.0,
        pitch_shift_in_semitones=float(semitones),
        preserve_formants=keep_formants,
    )
    return _from_planar(out[:, : buf.frames], buf.sample_rate)


def widen(buf: AudioBuffer, width: float) -> AudioBuffer:
    """Mid/side width: 0 = mono, 1 = unchanged, 2 = twice as wide."""
    buf = _stereo(buf)
    s = buf.samples
    mid, side = (s[:, 0] + s[:, 1]) / 2, (s[:, 0] - s[:, 1]) / 2 * width
    return buf.with_samples(np.stack([mid + side, mid - side], axis=1).astype(np.float32))


def autopan(buf: AudioBuffer, rate: float, depth: float) -> AudioBuffer:
    buf = _stereo(buf)
    t = np.arange(buf.frames) / buf.sample_rate
    pan = np.sin(2 * np.pi * rate * t) * depth  # -1 left .. 1 right
    angle = (pan + 1) * np.pi / 4
    mono = buf.samples.mean(axis=1)
    left, right = mono * np.cos(angle) * np.sqrt(2), mono * np.sin(angle) * np.sqrt(2)
    return buf.with_samples(np.stack([left, right], axis=1).astype(np.float32))


def wobble(buf: AudioBuffer, rate: float, depth_ms: float) -> AudioBuffer:
    """Tape wow: a slowly moving delay, read with linear interpolation."""
    if depth_ms <= 0:
        return buf
    n = np.arange(buf.frames)
    d = depth_ms / 1000 * buf.sample_rate
    pos = np.clip(
        n - d * (1 + np.sin(2 * np.pi * rate * n / buf.sample_rate)) / 2 - d / 2, 0, buf.frames - 1.001
    )
    i = pos.astype(np.int64)
    f = (pos - i)[:, None].astype(np.float32)
    s = buf.samples
    j = np.minimum(i + 1, buf.frames - 1)
    return buf.with_samples((s[i] * (1 - f) + s[j] * f).astype(np.float32))


def vinyl(buf: AudioBuffer, amount: float, seed: int = 7) -> AudioBuffer:
    rng = np.random.default_rng(seed)
    hiss = rng.standard_normal(buf.frames).astype(np.float32) * 0.004 * amount
    clicks = np.zeros(buf.frames, np.float32)
    count = int(buf.frames / buf.sample_rate * 6 * amount)
    if count:
        pos = rng.integers(0, buf.frames, count)
        clicks[pos] = rng.uniform(-0.25, 0.25, count).astype(np.float32) * amount
    noise = (hiss + clicks)[:, None]
    return buf.with_samples((buf.samples + noise).astype(np.float32))


def flanger(buf: AudioBuffer, rate: float, depth: float, feedback: float, mix: float) -> AudioBuffer:
    n = buf.frames
    max_d = 0.005 * buf.sample_rate * depth + 1
    t = np.arange(n) / buf.sample_rate
    delay = 1 + (max_d - 1) * (1 + np.sin(2 * np.pi * rate * t)) / 2
    pos = np.clip(np.arange(n) - delay, 0, n - 1.001)
    i = pos.astype(np.int64)
    f = (pos - i)[:, None].astype(np.float32)
    s = buf.samples
    wet = s[i] * (1 - f) + s[np.minimum(i + 1, n - 1)] * f
    # One extra pass approximates feedback without a per sample loop.
    pos2 = np.clip(pos - delay, 0, n - 1.001)
    i2 = pos2.astype(np.int64)
    wet = wet + feedback * s[i2]
    return buf.with_samples(((1 - mix) * s + mix * wet / (1 + feedback)).astype(np.float32))


def ladder(
    buf: AudioBuffer, mode: int, freq: float, res: float, lfo_rate: float, lfo_depth: float
) -> AudioBuffer:
    modes = [pb.LadderFilter.Mode.LPF24, pb.LadderFilter.Mode.HPF24, pb.LadderFilter.Mode.BPF24]
    filt = pb.LadderFilter(mode=modes[int(np.clip(mode, 0, 2))], cutoff_hz=freq, resonance=res)
    x = _planar(buf)
    if lfo_rate <= 0 or lfo_depth <= 0:
        return _from_planar(filt(x, buf.sample_rate), buf.sample_rate)
    block = 256
    out = np.zeros_like(x)
    nyq = buf.sample_rate / 2 - 100
    for start in range(0, x.shape[1], block):
        t = start / buf.sample_rate
        filt.cutoff_hz = float(np.clip(freq * 2 ** (lfo_depth * np.sin(2 * np.pi * lfo_rate * t)), 20, nyq))
        out[:, start : start + block] = filt(x[:, start : start + block], buf.sample_rate, reset=False)
    return _from_planar(out, buf.sample_rate)


def reverse_reverb(buf: AudioBuffer, size: float, length: float, mix: float) -> AudioBuffer:
    """A reverb that swells up into the sound: reverse, reverb (wet only), reverse back, then lay under."""
    pad = int(length * buf.sample_rate)
    rev = AudioBuffer(
        np.vstack([buf.samples[::-1], np.zeros((pad, buf.channels), np.float32)]), buf.sample_rate
    )
    wet = _run(pb.Reverb(room_size=size, wet_level=1.0, dry_level=0.0), rev)
    swell = wet.samples[::-1]  # length frames + pad: swell first, then aligned with the dry sound
    out = swell * mix
    out[pad:] += buf.samples
    return buf.with_samples(out.astype(np.float32))


def _bpm(buf: AudioBuffer, bpm: float) -> float:
    if bpm > 0:
        return bpm
    from music_editor.core.beats import estimate_tempo

    return estimate_tempo(buf)[0]


def stutter(buf: AudioBuffer, bpm: float, division: float, chance: float, seed: float) -> AudioBuffer:
    """Repeat random short slices on the beat grid, like a glitchy beat repeat."""
    step = int(60.0 / _bpm(buf, bpm) / max(1.0, division) * buf.sample_rate)
    if step < 32:
        return buf
    rng = np.random.default_rng(int(seed))
    out = buf.samples.copy()
    for start in range(0, buf.frames - step, step):
        if rng.random() < chance:
            piece = buf.samples[start : start + step // 2]
            out[start : start + step // 2] = piece
            end = min(buf.frames, start + step)
            out[start + step // 2 : end] = piece[: end - start - step // 2]
    return buf.with_samples(out)


def _estimate_pitch(x: NDArray[np.float32], rate: int) -> float:
    """Rough fundamental (Hz) by autocorrelation, 0 when unpitched."""
    if x.size < 1024:
        return 0.0
    x = x[:4096] - x[:4096].mean()
    ac = np.correlate(x, x, "full")[x.size - 1 :]
    if ac[0] <= 0:
        return 0.0
    lo, hi = int(rate / 1000), int(rate / 70)
    hi = min(hi, ac.size - 1)
    if hi <= lo:
        return 0.0
    lag = lo + int(np.argmax(ac[lo:hi]))
    return rate / lag if ac[lag] / ac[0] > 0.3 else 0.0


def vocal_chop(buf: AudioBuffer, bpm: float, division: float, snap_key: float, seed: float) -> AudioBuffer:
    """Cut the sound at its onsets and replay the pieces on a rhythmic grid, tuned to the key."""
    from music_editor.core.beats import NOTE_NAMES, detect_key, detect_onsets

    tempo = _bpm(buf, bpm)
    step = int(60.0 / tempo / max(1.0, division) * buf.sample_rate)
    onsets = detect_onsets(buf, 0.6) or [0]
    pieces = []
    for s, e in zip(onsets, [*onsets[1:], buf.frames], strict=False):
        e = min(e, s + step)
        if e - s > step // 4:
            pieces.append(buf.samples[s:e])
    if not pieces:
        return buf
    scale: list[int] = []
    if snap_key >= 0.5:
        key, _ = detect_key(buf)
        if key:
            root = NOTE_NAMES.index(key.split()[0])
            steps = [0, 2, 4, 5, 7, 9, 11] if key.endswith("major") else [0, 2, 3, 5, 7, 8, 10]
            scale = [(root + i) % 12 for i in steps]
    rng = np.random.default_rng(int(seed))
    out = np.zeros_like(buf.samples)
    fade = np.linspace(1, 0, 64, dtype=np.float32)[:, None]
    for start in range(0, buf.frames - step // 2, step):
        if rng.random() < 0.2:
            continue  # leave gaps so it breathes
        piece = pieces[int(rng.integers(0, len(pieces)))].copy()
        if scale:
            f0 = _estimate_pitch(piece.mean(axis=1), buf.sample_rate)
            if f0 > 0:
                midi = 69 + 12 * np.log2(f0 / 440)
                target = min(
                    (round(midi) + d for d in range(-6, 7) if (round(midi) + d) % 12 in scale),
                    key=lambda m: abs(m - midi),
                )
                piece = change_pitch(AudioBuffer(piece, buf.sample_rate), float(target - midi)).samples
        n = min(piece.shape[0], buf.frames - start, step)
        seg = piece[:n].copy()
        if n > 64:
            seg[-64:] *= fade
        out[start : start + n] += seg
    return buf.with_samples(out.astype(np.float32))


# ---------------------------------------------------------------- chains
def _plugin(e: Effect) -> Any:
    v = e.value
    k = e.kind
    if k == "gain":
        return pb.Gain(gain_db=v("db"))
    if k == "eq":
        return pb.PeakFilter(cutoff_frequency_hz=v("freq"), gain_db=v("db"), q=v("q"))
    if k == "low_shelf":
        return pb.LowShelfFilter(cutoff_frequency_hz=v("freq"), gain_db=v("db"))
    if k == "high_shelf":
        return pb.HighShelfFilter(cutoff_frequency_hz=v("freq"), gain_db=v("db"))
    if k == "highpass":
        return pb.HighpassFilter(cutoff_frequency_hz=v("freq"))
    if k == "lowpass":
        return pb.LowpassFilter(cutoff_frequency_hz=v("freq"))
    if k == "compressor":
        return pb.Compressor(
            threshold_db=v("threshold"), ratio=v("ratio"), attack_ms=v("attack"), release_ms=v("release")
        )
    if k == "limiter":
        return pb.Limiter(threshold_db=v("threshold"), release_ms=v("release"))
    if k == "gate":
        return pb.NoiseGate(threshold_db=v("threshold"), ratio=v("ratio"), release_ms=v("release"))
    if k == "reverb":
        return pb.Reverb(
            room_size=v("size"),
            damping=v("damping"),
            wet_level=v("wet"),
            dry_level=1 - v("wet") / 2,
            width=v("width"),
        )
    if k == "delay":
        return pb.Delay(delay_seconds=v("time"), feedback=v("feedback"), mix=v("mix"))
    if k == "chorus":
        return pb.Chorus(rate_hz=v("rate"), depth=v("depth"), mix=v("mix"))
    if k == "phaser":
        return pb.Phaser(rate_hz=v("rate"), depth=v("depth"), mix=v("mix"))
    if k == "distortion":
        return pb.Distortion(drive_db=v("drive"))
    if k == "bitcrush":
        return pb.Bitcrush(bit_depth=v("bits"))
    if k == "pitch":
        return pb.PitchShift(semitones=v("semitones") + v("cents") / 100)
    return None


def _apply_custom(e: Effect, buf: AudioBuffer) -> AudioBuffer:
    v = e.value
    k = e.kind
    if k == "tail":
        pad = np.zeros((int(v("seconds") * buf.sample_rate), buf.channels), np.float32)
        return buf.with_samples(np.vstack([buf.samples, pad]))
    if k == "filter":
        return ladder(buf, int(v("mode")), v("freq"), v("res"), v("lfo_rate"), v("lfo_depth"))
    if k == "flanger":
        return flanger(buf, v("rate"), v("depth"), v("feedback"), v("mix"))
    if k == "autopan":
        return autopan(buf, v("rate"), v("depth"))
    if k == "wobble":
        return wobble(buf, v("rate"), v("depth"))
    if k == "vinyl":
        return vinyl(buf, v("amount"))
    if k == "widener":
        return widen(buf, v("width"))
    if k == "speed":
        return change_tempo(buf, v("factor")) if v("keep_pitch") >= 0.5 else resample_speed(buf, v("factor"))
    if k == "reverse_reverb":
        return reverse_reverb(buf, v("size"), v("length"), v("mix"))
    if k == "stutter":
        return stutter(buf, v("bpm"), v("division"), v("chance"), v("seed"))
    if k == "chop":
        return vocal_chop(buf, v("bpm"), v("division"), v("snap_key"), v("seed"))
    raise ValueError(f"Unknown effect: {k}")


def _downsample(buf: AudioBuffer, factor: float) -> AudioBuffer:
    f = int(factor)
    if f <= 1:
        return buf
    held = np.repeat(buf.samples[::f], f, axis=0)[: buf.frames]
    return buf.with_samples(np.ascontiguousarray(held, dtype=np.float32))


def apply_effect(e: Effect, buf: AudioBuffer) -> AudioBuffer:
    if e.bypass or buf.frames == 0:
        return buf
    if e.kind == "vst3":
        return apply_vst3(e.path, buf, e.params) if e.path else buf
    plugin = _plugin(e)
    if plugin is None:
        return _apply_custom(e, buf)
    out = _run(plugin, buf)
    if e.kind == "bitcrush":
        out = _downsample(out, e.value("downsample"))
    return out


def apply_chain(
    chain: list[Effect], buf: AudioBuffer, progress: Callable[[float], None] | None = None
) -> AudioBuffer:
    """Run each effect in order. Effects that change length (speed, tail) are fine anywhere."""
    out = buf
    active = [e for e in chain if not e.bypass]
    for i, e in enumerate(active):
        out = apply_effect(e, out)
        if progress:
            progress((i + 1) / len(active))
    return out


def chain_to_json(chain: list[Effect]) -> list[dict[str, Any]]:
    return [e.to_json() for e in chain]


def chain_from_json(data: list[dict[str, Any]]) -> list[Effect]:
    return [Effect.from_json(d) for d in data if d.get("kind") in EFFECTS]


# ---------------------------------------------------------------- noise reduction
def reduce_noise(
    buf: AudioBuffer, noise: AudioBuffer, amount_db: float = 18.0, sensitivity: float = 1.5
) -> AudioBuffer:
    """Spectral gate: learn the noise spectrum from a sample, then turn down anything at or under it."""
    nfft, hop = 2048, 512
    if noise.frames < nfft or buf.frames == 0:
        return buf
    _, _, nz = stft(noise.samples.mean(axis=1), nperseg=nfft, noverlap=nfft - hop)
    profile = np.abs(nz).mean(axis=1) * sensitivity
    floor = 10 ** (-abs(amount_db) / 20)
    out = np.zeros_like(buf.samples)
    for ch in range(buf.channels):
        _, _, z = stft(buf.samples[:, ch], nperseg=nfft, noverlap=nfft - hop)
        mag = np.abs(z)
        mask = np.clip((mag - profile[:, None]) / (mag + 1e-12), 0, 1)
        # Smooth the mask over time and frequency so it does not "chirp".
        k = np.ones((3, 5)) / 15
        from scipy.signal import convolve2d

        mask = convolve2d(mask, k, mode="same", boundary="symm")
        gain = floor + (1 - floor) * mask
        _, y = istft(z * gain, nperseg=nfft, noverlap=nfft - hop)
        y = y[: buf.frames]
        out[: y.size, ch] = y
    return buf.with_samples(out.astype(np.float32))


# ---------------------------------------------------------------- VST3 (experimental)
def scan_vst3(folder: str) -> list[str]:
    from pathlib import Path

    root = Path(folder)
    if not root.is_dir():
        return []
    return sorted(str(p) for p in root.rglob("*.vst3"))


def apply_vst3(path: str, buf: AudioBuffer, params: dict[str, float] | None = None) -> AudioBuffer:
    """Experimental: load a VST3 effect and run the audio through it."""
    plugin = pb.load_plugin(path)  # type: ignore[attr-defined]
    for k, val in (params or {}).items():
        setattr(plugin, k, val)
    return _run(plugin, buf)
