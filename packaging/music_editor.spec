# PyInstaller spec: one folder build of Music Editor for Windows and Linux.
# Build with:  python scripts/build.py   (fetches FFmpeg and makes the icon first)
# ruff: noqa
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
BUILD = ROOT / "packaging" / "build"
win = sys.platform == "win32"

datas = [(str(ROOT / "music_editor" / "ui" / "theme" / "tokens.json"), "music_editor/ui/theme")]
datas.append((str(ROOT / "music_editor" / "ui" / "theme" / "theme.qss.template"), "music_editor/ui/theme"))
fonts = ROOT / "music_editor" / "resources" / "fonts"
if fonts.is_dir():
    datas.append((str(fonts), "music_editor/resources/fonts"))
datas += collect_data_files("pyloudnorm")
datas += collect_data_files("yt_dlp")

binaries = []
ffmpeg_dir = BUILD / "ffmpeg"
if ffmpeg_dir.is_dir():
    for exe in ffmpeg_dir.iterdir():
        binaries.append((str(exe), "ffmpeg"))

hidden = collect_submodules("yt_dlp.extractor") + ["sounddevice", "_sounddevice_data", "mutagen", "mido"]

a = Analysis(
    [str(ROOT / "music_editor" / "__main__.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    # The AI runtime is a separate download (the AI Pack), so keep it out of the base build.
    excludes=["torch", "torchvision", "torchaudio", "audio_separator", "onnxruntime", "tkinter", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)
icon = BUILD / ("icon.ico" if win else "icon.png")
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MusicEditor" if win else "music-editor",
    console=False,
    icon=str(icon) if icon.exists() else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="MusicEditor")
