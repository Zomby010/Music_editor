"""Download a static FFmpeg build for this platform into packaging/build/ffmpeg for bundling.

Builds come from https://github.com/BtbN/FFmpeg-Builds (GPL, static). Set FFMPEG_URL to use another.
"""

from __future__ import annotations

import io
import os
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

BASE = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
URLS = {
    "win32": BASE + "ffmpeg-n7.1-latest-win64-gpl-7.1.zip",
    "linux": BASE + "ffmpeg-n7.1-latest-linux64-gpl-7.1.tar.xz",
}


def fetch(out: Path) -> Path:
    url = os.environ.get("FFMPEG_URL") or URLS.get(sys.platform)
    if not url:
        raise SystemExit(f"No FFmpeg download for {sys.platform}; set FFMPEG_URL.")
    exe = ".exe" if sys.platform == "win32" else ""
    wanted = {f"ffmpeg{exe}", f"ffprobe{exe}"}
    out.mkdir(parents=True, exist_ok=True)
    if all((out / n).exists() for n in wanted):
        print(f"FFmpeg already in {out}")
        return out
    print(f"Downloading {url}")
    with urllib.request.urlopen(url, timeout=300) as r:
        data = r.read()
    if url.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                name = Path(info.filename).name
                if name in wanted:
                    with z.open(info) as src, open(out / name, "wb") as dst:
                        shutil.copyfileobj(src, dst)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as t:
            for member in t.getmembers():
                name = Path(member.name).name
                if name in wanted and member.isfile():
                    src = t.extractfile(member)
                    assert src is not None
                    with open(out / name, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    (out / name).chmod(0o755)
    missing = [n for n in wanted if not (out / n).exists()]
    if missing:
        raise SystemExit(f"FFmpeg archive did not contain {missing}")
    print(f"FFmpeg ready in {out}")
    return out


if __name__ == "__main__":
    fetch(
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).resolve().parents[1] / "packaging" / "build" / "ffmpeg"
    )
