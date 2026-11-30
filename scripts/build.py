"""Build the app for this platform: icon, FFmpeg, PyInstaller folder, portable zip and installer.

    python scripts/build.py                 # everything for this OS
    python scripts/build.py --no-installer  # just the folder and the portable zip
    python scripts/build.py --no-ffmpeg     # use FFmpeg from PATH at runtime instead of bundling it

Output goes to dist/. Needs `pip install -e ".[package]"`. The Windows installer needs Inno Setup
(iscc on PATH or in Program Files); the AppImage downloads appimagetool on first use.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "packaging" / "build"
DIST = ROOT / "dist"
sys.path.insert(0, str(ROOT))

from music_editor import config  # noqa: E402

WIN = sys.platform == "win32"
OS_NAME = "windows" if WIN else "linux"


def run(*args: str | Path) -> None:
    print("+", " ".join(str(a) for a in args), flush=True)
    subprocess.run([str(a) for a in args], check=True, cwd=ROOT)


def find_iscc() -> str | None:
    found = shutil.which("iscc")
    if found:
        return found
    for base in (Path("C:/Program Files (x86)"), Path("C:/Program Files")):
        cand = base / "Inno Setup 6" / "ISCC.exe"
        if cand.exists():
            return str(cand)
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-ffmpeg", action="store_true")
    ap.add_argument("--no-installer", action="store_true")
    ap.add_argument("--no-zip", action="store_true")
    args = ap.parse_args()
    version = config.APP_VERSION
    BUILD.mkdir(parents=True, exist_ok=True)

    run(sys.executable, ROOT / "scripts" / "make_icon.py", BUILD)
    if not args.no_ffmpeg:
        run(sys.executable, ROOT / "scripts" / "fetch_ffmpeg.py", BUILD / "ffmpeg")
    elif (BUILD / "ffmpeg").exists():
        shutil.rmtree(BUILD / "ffmpeg")
    run(
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--distpath", DIST, "--workpath", BUILD / "pyinstaller",
        ROOT / "packaging" / "music_editor.spec",
    )  # fmt: skip
    app_dir = DIST / "MusicEditor"
    exe = app_dir / ("MusicEditor.exe" if WIN else "music-editor")
    if not exe.exists():
        print(f"Build failed: {exe} is missing")
        return 1

    if not args.no_zip:
        # Portable: the same folder, zipped. Settings still go to the user's folders.
        zip_base = DIST / f"MusicEditor-{version}-{OS_NAME}-portable"
        shutil.make_archive(str(zip_base), "zip", DIST, "MusicEditor")
        print(f"Built {zip_base}.zip")

    if not args.no_installer:
        if WIN:
            iscc = find_iscc()
            if iscc is None:
                print("Inno Setup not found; skipping the installer.")
            else:
                run(
                    iscc, f"/DAppVersion={version}", f"/DSourceDir={app_dir}", f"/DOutputDir={DIST}",
                    f"/DIconFile={BUILD / 'icon.ico'}", ROOT / "packaging" / "windows" / "music_editor.iss",
                )  # fmt: skip
        else:
            run("bash", ROOT / "packaging" / "linux" / "build_appimage.sh", version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
