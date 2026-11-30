"""Export presets for platforms, loudness reports, true peak limiting, loop points and sidecar files."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pyloudnorm as pyln
from scipy.signal import resample_poly

from music_editor.core import edits
from music_editor.core.audio_buffer import AudioBuffer
from music_editor.core.io import ExportFormat, ExportOptions


# ---------------------------------------------------------------- loudness
@dataclass
class LoudnessReport:
    integrated: float  # LUFS
    short_term_max: float  # LUFS, 3 s windows
    true_peak: float  # dBTP
    lra: float  # LU

    def text(self) -> str:
        def f(v: float) -> str:
            return "silent" if not np.isfinite(v) else f"{v:.1f}"

        return (
            f"{f(self.integrated)} LUFS integrated, {f(self.short_term_max)} LUFS short term max, "
            f"{f(self.true_peak)} dBTP true peak, {f(self.lra)} LU range"
        )


def true_peak_db(buf: AudioBuffer) -> float:
    """Peak after 4x oversampling, which catches peaks between samples (dBTP)."""
    if buf.frames == 0:
        return float("-inf")
    up = resample_poly(buf.samples.astype(np.float64), 4, 1, axis=0)
    peak = float(np.abs(up).max())
    return 20 * np.log10(peak) if peak > 0 else float("-inf")


def _short_term(buf: AudioBuffer, meter: pyln.Meter) -> list[float]:
    win, hop = int(3 * buf.sample_rate), int(1 * buf.sample_rate)
    if buf.frames < win:
        return [float(meter.integrated_loudness(buf.samples))] if buf.frames > buf.sample_rate // 2 else []
    out = []
    for s in range(0, buf.frames - win + 1, hop):
        out.append(float(meter.integrated_loudness(buf.samples[s : s + win])))
    return out


def loudness_report(buf: AudioBuffer) -> LoudnessReport:
    meter = pyln.Meter(buf.sample_rate)
    if buf.frames < int(0.5 * buf.sample_rate):
        return LoudnessReport(float("-inf"), float("-inf"), true_peak_db(buf), 0.0)
    integrated = float(meter.integrated_loudness(buf.samples))
    st = [v for v in _short_term(buf, meter) if np.isfinite(v)]
    st_max = max(st) if st else float("-inf")
    # Loudness range (EBU R128): spread of gated short term values, 10th to 95th percentile.
    gated = [v for v in st if v > -70]
    if gated:
        rel = 10 * np.log10(np.mean(10 ** (np.array(gated) / 10))) - 20
        gated = [v for v in gated if v > rel]
    lra = float(np.percentile(gated, 95) - np.percentile(gated, 10)) if len(gated) > 1 else 0.0
    return LoudnessReport(integrated, st_max, true_peak_db(buf), lra)


def limit_true_peak(buf: AudioBuffer, ceiling_db: float = -1.0) -> AudioBuffer:
    """Bring the true peak to the ceiling with a limiter, then a final safety trim."""
    tp = true_peak_db(buf)
    if not np.isfinite(tp) or tp <= ceiling_db:
        return buf
    from music_editor.core import dsp

    out = dsp.apply_effect(dsp.make("limiter", threshold=ceiling_db - 0.5, release=60), buf)
    tp = true_peak_db(out)
    if tp > ceiling_db:
        out = out.with_samples((out.samples * 10 ** ((ceiling_db - tp - 0.05) / 20)).astype(np.float32))
    return out


# ---------------------------------------------------------------- loops and length
def find_loop_point(buf: AudioBuffer, target: int, search: float = 0.25, window: int = 2048) -> int:
    """An end frame near `target` (within the last `search` share) where the audio flows back into the start.

    The frames after the chosen end look most like the first frames, so a loop sounds seamless.
    """
    mono = buf.samples.mean(axis=1).astype(np.float64)
    target = min(target, buf.frames - window - 1)
    if target <= window * 2:
        return max(1, min(target, buf.frames))
    head = mono[:window]
    head_n = np.linalg.norm(head) or 1.0
    lo = int(target * (1 - search))
    best, best_score = target, -2.0
    for e in range(lo, target + 1, 64):
        seg = mono[e : e + window]
        score = float(seg @ head / ((np.linalg.norm(seg) or 1.0) * head_n))
        if score > best_score:
            best, best_score = e, score
    # Refine around the best coarse position.
    for e in range(max(lo, best - 64), min(target, best + 64) + 1):
        seg = mono[e : e + window]
        score = float(seg @ head / ((np.linalg.norm(seg) or 1.0) * head_n))
        if score > best_score:
            best, best_score = e, score
    return best


# ---------------------------------------------------------------- presets
@dataclass
class ExportPreset:
    name: str
    fmt: ExportFormat = ExportFormat.WAV
    bit_depth: int = 24
    bitrate_kbps: int = 320
    sample_rate: int | None = None
    lufs: float | None = -14.0
    true_peak: float | None = -1.0
    max_seconds: float | None = None
    fade_out: float = 0.0  # seconds, at the end after trimming
    loop: bool = False  # find a loop point instead of fading
    pattern: str = "{name}"
    sidecar: bool = False
    video: str = ""  # "", "cover" or "waveform": also make an MP4
    platform_note: bool = False  # remind about copyright on platforms
    builtin: bool = field(default=False, compare=False)

    def options(self, tags: dict[str, str] | None = None) -> ExportOptions:
        return ExportOptions(
            self.fmt, self.bit_depth, self.bitrate_kbps, False, self.sample_rate, dict(tags or {})
        )

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["fmt"] = self.fmt.value
        d.pop("builtin")
        return d

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> ExportPreset:
        known = set(cls.__dataclass_fields__) - {"builtin"}
        data = {k: v for k, v in d.items() if k in known}
        data["fmt"] = ExportFormat(str(d.get("fmt", "wav")))
        return cls(**data)


BUILTIN_PRESETS: list[ExportPreset] = [
    ExportPreset(
        "Clipping editor",
        ExportFormat.WAV,
        24,
        sample_rate=48_000,
        lufs=-14,
        true_peak=-1,
        pattern="{project}_{region}_{date}",
        sidecar=True,
    ),
    *[
        ExportPreset(
            f"TikTok / Reels / Shorts {s}s",
            ExportFormat.MP3,
            bitrate_kbps=320,
            sample_rate=48_000,
            lufs=-14,
            true_peak=-1,
            max_seconds=float(s),
            fade_out=1.5,
            platform_note=True,
        )
        for s in (15, 30, 60)
    ],
    ExportPreset(
        "TikTok loop 15s (seamless)",
        ExportFormat.M4A,
        bitrate_kbps=256,
        sample_rate=48_000,
        lufs=-14,
        true_peak=-1,
        max_seconds=15,
        loop=True,
        platform_note=True,
    ),
    ExportPreset(
        "YouTube",
        ExportFormat.M4A,
        bitrate_kbps=256,
        sample_rate=48_000,
        lufs=-14,
        true_peak=-1,
        platform_note=True,
    ),
    ExportPreset("SoundCloud (lossless)", ExportFormat.FLAC, 24, lufs=-14, true_peak=-1, platform_note=True),
    ExportPreset("SoundCloud loud", ExportFormat.WAV, 24, lufs=-10, true_peak=-1, platform_note=True),
    ExportPreset(
        "Spotify (via distributor)",
        ExportFormat.WAV,
        24,
        sample_rate=44_100,
        lufs=-14,
        true_peak=-1,
        platform_note=True,
    ),
    ExportPreset(
        "Video MP4 (cover image)",
        ExportFormat.M4A,
        bitrate_kbps=256,
        sample_rate=48_000,
        lufs=-14,
        true_peak=-1,
        video="cover",
        platform_note=True,
    ),
    ExportPreset(
        "Video MP4 (waveform)",
        ExportFormat.M4A,
        bitrate_kbps=256,
        sample_rate=48_000,
        lufs=-14,
        true_peak=-1,
        video="waveform",
        platform_note=True,
    ),
]
for _p in BUILTIN_PRESETS:
    _p.builtin = True


def load_user_presets(folder: Path) -> list[ExportPreset]:
    out = []
    if folder.is_dir():
        for path in sorted(folder.glob("*.json")):
            try:
                out.append(ExportPreset.from_json(json.loads(path.read_text(encoding="utf-8"))))
            except (OSError, ValueError, TypeError, KeyError):
                continue
    return out


def save_user_preset(folder: Path, preset: ExportPreset) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{safe_name(preset.name)}.json"
    path.write_text(json.dumps(preset.to_json(), indent=2), encoding="utf-8")
    return path


def all_presets(folder: Path) -> list[ExportPreset]:
    return [replace(p) for p in BUILTIN_PRESETS] + load_user_presets(folder)


# ---------------------------------------------------------------- preparing audio
def prepare(buf: AudioBuffer, preset: ExportPreset) -> AudioBuffer:
    """Trim or loop to length, set the loudness and hold the true peak, as the preset asks."""
    out = buf
    if preset.max_seconds and out.duration > preset.max_seconds:
        target = int(preset.max_seconds * out.sample_rate)
        end = find_loop_point(out, target) if preset.loop else target
        out = out.slice(0, end)
    if preset.fade_out > 0 and not preset.loop and out.frames > 2:
        n = min(out.frames - 1, int(preset.fade_out * out.sample_rate))
        out = edits.fade_out(out, out.frames - n, out.frames, edits.FadeCurve.S_CURVE)
    if preset.lufs is not None:
        out = edits.normalize_lufs(out, preset.lufs)
    if preset.true_peak is not None:
        out = limit_true_peak(out, preset.true_peak)
    elif preset.lufs is not None:
        out = out.with_samples(np.clip(out.samples, -1, 1))
    return out


# ---------------------------------------------------------------- names and sidecars
def safe_name(text: str) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip(" .")
    return text or "untitled"


def format_filename(pattern: str, **fields: Any) -> str:
    """Fill `{project}_{region}_{date}` style patterns. Unknown fields stay empty."""
    values = {
        "date": date.today().isoformat(),
        **{k: ("" if v is None else str(v)) for k, v in fields.items()},
    }

    def sub(m: re.Match[str]) -> str:
        return values.get(m.group(1), "")

    name = re.sub(r"\{(\w+)\}", sub, pattern)
    name = re.sub(r"_+", "_", name).strip("_ ")
    return safe_name(name)


def sidecar(
    path: Path,
    buf: AudioBuffer,
    bpm: float | None = None,
    key: str = "",
    markers: list[tuple[int, str]] | None = None,
    beats: list[int] | None = None,
    downbeats: list[int] | None = None,
    offset: int = 0,
    extra: dict[str, Any] | None = None,
) -> Path:
    """Write `<file>.json` next to the export with timing info for a video editor to cut on the beat.

    Positions are seconds relative to the start of the exported audio (`offset` is where it began).
    """
    rate = buf.sample_rate

    def secs(frames: list[int]) -> list[float]:
        return [round((f - offset) / rate, 4) for f in frames if 0 <= f - offset <= buf.frames]

    data = {
        "file": path.name,
        "duration": round(buf.duration, 4),
        "sample_rate": rate,
        "bpm": bpm,
        "key": key,
        "markers": [
            {"time": round((f - offset) / rate, 4), "name": n}
            for f, n in (markers or [])
            if 0 <= f - offset <= buf.frames
        ],
        "beats": secs(beats or []),
        "downbeats": secs(downbeats or []),
        **(extra or {}),
    }
    out = path.with_suffix(path.suffix + ".json")
    out.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return out
