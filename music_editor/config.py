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


def downloads_dir() -> Path:
    return data_dir() / "downloads"


def logs_dir() -> Path:
    return data_dir() / "logs"
