"""Loading and saving audio in any format, through soundfile and FFmpeg."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import numpy as np
import soundfile as sf

from music_editor.core.audio_buffer import AudioBuffer

AUDIO_EXTENSIONS = {".wav", ".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac", ".aiff", ".aif", ".wma"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
SUPPORTED_EXTENSIONS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS
_SOUNDFILE_READ = {".wav", ".flac", ".ogg", ".aiff", ".aif"}

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW: hide console on Windows


class AudioIOError(RuntimeError):
    """A file could not be read or written. The message is safe to show to the user."""


def ffmpeg_path() -> str:
    """Find FFmpeg: bundled copy next to the app first, then PATH."""
    here = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    for candidate in (here / "ffmpeg" / name, here / name):
        if candidate.exists():
            return str(candidate)
    found = shutil.which("ffmpeg")
    if not found:
        raise AudioIOError("FFmpeg was not found. Install it or place it next to the app.")
    return found


def _run(args: list[str], stdin: bytes | None = None) -> bytes:
    try:
        proc = subprocess.run(args, input=stdin, capture_output=True, check=False, creationflags=_NO_WINDOW)
    except OSError as exc:
        raise AudioIOError(f"Could not start FFmpeg: {exc}") from exc
    if proc.returncode != 0:
        tail = proc.stderr.decode(errors="replace").strip().splitlines()[-3:]
        raise AudioIOError("FFmpeg failed: " + " ".join(tail))
    return proc.stdout


@dataclass
class AudioInfo:
    duration: float
    sample_rate: int
    channels: int
    codec: str = ""
    tags: dict[str, str] = field(default_factory=dict)


def probe(path: Path) -> AudioInfo:
    """Read duration, rate, channels and tags without decoding the whole file."""
    path = Path(path)
    if path.suffix.lower() in _SOUNDFILE_READ:
        try:
            i = sf.info(str(path))
            return AudioInfo(float(i.duration), int(i.samplerate), int(i.channels), i.format)
        except RuntimeError:
            pass
    probe_exe = str(Path(ffmpeg_path()).with_name("ffprobe" + (".exe" if sys.platform == "win32" else "")))
    if not Path(probe_exe).exists():
        probe_exe = shutil.which("ffprobe") or probe_exe
    out = _run(
        [
            probe_exe,
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-select_streams",
            "a:0",
            "-of",
            "json",
            str(path),
        ]
    )
    data = json.loads(out or b"{}")
    streams = data.get("streams") or []
    if not streams:
        raise AudioIOError(f"No audio found in {path.name}.")
    s = streams[0]
    fmt = data.get("format", {})
    return AudioInfo(
        duration=float(fmt.get("duration") or s.get("duration") or 0.0),
        sample_rate=int(s.get("sample_rate", 0)),
        channels=int(s.get("channels", 0)),
        codec=str(s.get("codec_name", "")),
        tags={str(k).lower(): str(v) for k, v in (fmt.get("tags") or {}).items()},
    )


# Codecs that can be copied straight out of a video into an ordinary audio file.
_COPY_EXTENSIONS = {
    "aac": "m4a",
    "alac": "m4a",
    "mp3": "mp3",
    "opus": "opus",
    "vorbis": "ogg",
    "flac": "flac",
}


def extract_audio(video: Path, out_dir: Path) -> Path:
    """Save the sound of a video as its own file in `out_dir`, never overwriting anything.

    The audio is copied as it is where possible (no quality loss); other codecs become FLAC.
    """
    video, out_dir = Path(video), Path(out_dir)
    if not video.exists():
        raise AudioIOError(f"File not found: {video}")
    ext = _COPY_EXTENSIONS.get(probe(video).codec)
    codec = "copy" if ext else "flac"
    ext = ext or "flac"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{video.stem}.{ext}"
    n = 2
    while out.exists():
        out = out_dir / f"{video.stem} ({n}).{ext}"
        n += 1
    args = [ffmpeg_path(), "-v", "error", "-nostdin", "-n", "-i", str(video), "-map", "0:a:0", "-vn"]
    try:
        _run([*args, "-c:a", codec, str(out)])
    except AudioIOError:
        out.unlink(missing_ok=True)
        raise
    return out


def load(path: Path, sample_rate: int | None = None, channels: int | None = None) -> AudioBuffer:
    """Decode any supported file (including the audio of a video) to float32.

    If `sample_rate` is given the audio is resampled with FFmpeg's high quality soxr resampler.
    If `channels` is given (1 or 2) the audio is mixed or duplicated to that count.
    """
    path = Path(path)
    if not path.exists():
        raise AudioIOError(f"File not found: {path}")
    ext = path.suffix.lower()
    if ext in _SOUNDFILE_READ and sample_rate is None:
        try:
            data, rate = sf.read(str(path), dtype="float32", always_2d=True)
            buf = AudioBuffer(data, int(rate))
            return _fix_channels(buf, channels)
        except (RuntimeError, sf.LibsndfileError):
            pass  # fall back to FFmpeg
    if sample_rate is None or channels is None:
        info = probe(path)
        sample_rate = sample_rate or info.sample_rate or 48_000
        channels = channels or min(max(info.channels, 1), 2)
    # Decode to a temporary raw file rather than a pipe: binary stdout pipes are unreliable on Windows
    # (for example through package manager shims), while files behave the same everywhere.
    with tempfile.TemporaryDirectory(prefix="music-editor-") as tmp:
        raw_path = Path(tmp) / "decoded.f32"
        base = [
            ffmpeg_path(),
            "-v",
            "error",
            "-nostdin",
            "-y",
            "-i",
            str(path),
            "-vn",
            "-ac",
            str(channels),
            "-ar",
            str(sample_rate),
        ]
        out = ["-f", "f32le", "-c:a", "pcm_f32le", str(raw_path)]
        try:
            _run([*base, "-af", "aresample=resampler=soxr", *out])
        except AudioIOError:
            # Some FFmpeg builds have no soxr; fall back to the built-in resampler.
            _run([*base, *out])
        data = np.fromfile(raw_path, dtype=np.float32)
    return AudioBuffer(data.reshape(-1, channels).copy(), sample_rate)


def _fix_channels(buf: AudioBuffer, channels: int | None) -> AudioBuffer:
    if channels is None or channels == buf.channels:
        return buf
    mono = buf.samples.mean(axis=1, keepdims=True)
    return buf.with_samples(mono if channels == 1 else np.repeat(mono, channels, axis=1))


class ExportFormat(StrEnum):
    WAV = "wav"
    MP3 = "mp3"
    FLAC = "flac"
    OGG = "ogg"
    OPUS = "opus"
    M4A = "m4a"


@dataclass
class ExportOptions:
    fmt: ExportFormat = ExportFormat.WAV
    bit_depth: int = 24  # WAV/FLAC: 16, 24 or 32 (32 = float for WAV)
    bitrate_kbps: int = 320  # lossy formats
    vbr: bool = False  # MP3 only
    sample_rate: int | None = None  # None keeps the buffer's rate
    tags: dict[str, str] = field(default_factory=dict)


def save(buf: AudioBuffer, path: Path, options: ExportOptions | None = None) -> Path:
    """Write audio to disk. Lossless formats go through soundfile, lossy through FFmpeg."""
    opts = options or ExportOptions()
    path = Path(path)
    if path.suffix.lower() != "." + opts.fmt.value:
        # Only swap a real audio extension; "Song ft. Someone" must keep its whole name.
        if path.suffix.lower() in {"." + f.value for f in ExportFormat}:
            path = path.with_suffix("." + opts.fmt.value)
        else:
            path = path.with_name(f"{path.name}.{opts.fmt.value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    samples = (
        np.clip(buf.samples, -1.0, 1.0)
        if opts.fmt is not ExportFormat.WAV or opts.bit_depth != 32
        else buf.samples
    )
    rate = opts.sample_rate or buf.sample_rate

    if opts.fmt in (ExportFormat.WAV, ExportFormat.FLAC) and rate == buf.sample_rate and not opts.tags:
        subtype = {16: "PCM_16", 24: "PCM_24", 32: "FLOAT" if opts.fmt is ExportFormat.WAV else "PCM_24"}
        sf.write(str(path), samples, rate, subtype=subtype.get(opts.bit_depth, "PCM_24"))
        return path

    codec_args: dict[ExportFormat, list[str]] = {
        ExportFormat.WAV: [
            "-c:a",
            {16: "pcm_s16le", 24: "pcm_s24le", 32: "pcm_f32le"}.get(opts.bit_depth, "pcm_s24le"),
        ],
        ExportFormat.FLAC: ["-c:a", "flac", "-sample_fmt", "s16" if opts.bit_depth == 16 else "s32"],
        ExportFormat.MP3: ["-c:a", "libmp3lame"]
        + (["-q:a", "0"] if opts.vbr else ["-b:a", f"{opts.bitrate_kbps}k"]),
        ExportFormat.OGG: ["-c:a", "libvorbis", "-b:a", f"{opts.bitrate_kbps}k"],
        ExportFormat.OPUS: ["-c:a", "libopus", "-b:a", f"{min(opts.bitrate_kbps, 256)}k"],
        ExportFormat.M4A: ["-c:a", "aac", "-b:a", f"{opts.bitrate_kbps}k"],
    }
    tag_args: list[str] = []
    for key, value in opts.tags.items():
        if value:
            tag_args += ["-metadata", f"{key}={value}"]
    out_rate = rate
    if opts.fmt is ExportFormat.OPUS:
        out_rate = 48_000
    args = [
        ffmpeg_path(),
        "-v",
        "error",
        "-nostdin",
        "-y",
        "-f",
        "f32le",
        "-ar",
        str(buf.sample_rate),
        "-ac",
        str(buf.channels),
        "-i",
        "pipe:0",
        "-ar",
        str(out_rate),
        *codec_args[opts.fmt],
        *tag_args,
        str(path),
    ]
    _run(args, stdin=np.ascontiguousarray(samples, dtype=np.float32).tobytes())
    return path
