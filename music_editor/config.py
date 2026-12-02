"""App wide constants and user folders."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "Music Editor"
APP_ID = "music-editor"
APP_VERSION = "0.4.0"
GITHUB_REPO = "Zomby010/Music_editor"
DEFAULT_SAMPLE_RATE = 48_000


def _base(env: str, fallback: Path) -> Path:
    value = os.environ.get(env)
    return Path(value) if value else fallback


def config_dir() -> Path:
    """Settings folder: %APPDATA%/MusicEditor on Windows, ~/.config/music-editor on Linux."""
    if override := os.environ.get("MUSIC_EDITOR_HOME"):
        return Path(override) / "config"
    if sys.platform == "win32":
        return _base("APPDATA", Path.home() / "AppData" / "Roaming") / "MusicEditor"
    return _base("XDG_CONFIG_HOME", Path.home() / ".config") / APP_ID


def data_dir() -> Path:
    """Data folder for downloads, logs, cache and models."""
    if override := os.environ.get("MUSIC_EDITOR_HOME"):
        return Path(override) / "data"
    if sys.platform == "win32":
        return _base("LOCALAPPDATA", Path.home() / "AppData" / "Local") / "MusicEditor"
    return _base("XDG_DATA_HOME", Path.home() / ".local" / "share") / APP_ID


def music_dir() -> Path:
    """The user's Music folder."""
    if override := os.environ.get("MUSIC_EDITOR_HOME"):
        return Path(override) / "Music"
    if sys.platform != "win32":
        dirs = _base("XDG_CONFIG_HOME", Path.home() / ".config") / "user-dirs.dirs"
        try:
            for line in dirs.read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition("=")
                if key.strip() == "XDG_MUSIC_DIR":
                    return Path(value.strip().strip('"').replace("$HOME", str(Path.home())))
        except OSError:
            pass
    return Path.home() / "Music"


def downloads_dir() -> Path:
    return music_dir()


def edits_dir() -> Path:
    return music_dir() / "Audio edits"


def logs_dir() -> Path:
    return data_dir() / "logs"
