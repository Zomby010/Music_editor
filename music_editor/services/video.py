"""Make an MP4 from audio for platforms that only take video: a still cover image or a moving waveform."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from music_editor.core.io import AudioIOError, ffmpeg_path

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

SIZES = {"vertical": (1080, 1920), "square": (1080, 1080), "wide": (1920, 1080)}


def video_args(
    audio: Path,
    out: Path,
    style: str = "waveform",
    cover: Path | None = None,
    size: str = "vertical",
    color: str = "0x7c5cff",
    background: str = "0x121418",
) -> list[str]:
    """FFmpeg command for the video. `style` is "cover" (needs `cover`, or a plain colour) or "waveform"."""
    w, h = SIZES.get(size, SIZES["vertical"])
    ff = ffmpeg_path()
    base = [ff, "-v", "error", "-nostdin", "-y"]
    enc = [
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "256k",
        "-shortest",
        "-movflags",
        "+faststart",
    ]
    if style == "cover":
        if cover and cover.is_file():
            src = ["-loop", "1", "-framerate", "2", "-i", str(cover)]
            vf = (
                f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color={background}"
            )
        else:
            src = ["-f", "lavfi", "-i", f"color=c={background}:s={w}x{h}:r=2"]
            vf = "null"
        return [*base, *src, "-i", str(audio), "-vf", vf, "-tune", "stillimage", *enc, str(out)]
    # Moving waveform over a background (cover image if given).
    wave_h = h // 3
    if cover and cover.is_file():
        bg = ["-loop", "1", "-framerate", "30", "-i", str(cover)]
        bg_chain = f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}[bg]"
    else:
        bg = ["-f", "lavfi", "-i", f"color=c={background}:s={w}x{h}:r=30"]
        bg_chain = "[0:v]null[bg]"
    graph = (
        f"{bg_chain};"
        f"[1:a]showwaves=s={w}x{wave_h}:mode=cline:rate=30:colors={color}[wv];"
        f"[bg][wv]overlay=0:(H-h)/2:shortest=1[v]"
    )
    return [
        *base,
        *bg,
        "-i",
        str(audio),
        "-filter_complex",
        graph,
        "-map",
        "[v]",
        "-map",
        "1:a",
        *enc,
        str(out),
    ]


def make_video(
    audio: Path, out: Path, style: str = "waveform", cover: Path | None = None, size: str = "vertical"
) -> Path:
    out = out.with_suffix(".mp4")
    args = video_args(audio, out, style, cover, size)
    try:
        proc = subprocess.run(args, capture_output=True, check=False, creationflags=_NO_WINDOW)
    except OSError as exc:
        raise AudioIOError(f"Could not start FFmpeg: {exc}") from exc
    if proc.returncode != 0:
        tail = proc.stderr.decode(errors="replace").strip().splitlines()[-3:]
        raise AudioIOError("Making the video failed: " + " ".join(tail))
    return out
