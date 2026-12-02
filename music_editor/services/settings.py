"""User settings stored as JSON in the config folder."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from music_editor import config

log = logging.getLogger(__name__)

# Bump when a saved settings file needs changing on load (see _migrate).
SETTINGS_VERSION = 1


@dataclass
class Settings:
    version: int = SETTINGS_VERSION
    # Appearance
    theme: str = "dark"  # dark, light or system
    accent: str = ""  # empty = theme default
    ui_scale: float = 1.0
    compact: bool = False
    animations: bool = True
    # Audio
    output_device: str = ""
    sample_rate: int = config.DEFAULT_SAMPLE_RATE
    # Editing
    default_fade_ms: int = 500
    zero_crossing_snap: bool = False
    undo_memory_mb: int = 2000
    # Paths
    downloads_folder: str = ""
    export_folder: str = ""
    last_open_folder: str = ""
    # Downloader
    cookies_file: str = ""
    open_after_download: bool = True
    copyright_notice_seen: bool = False
    # Export
    last_export_format: str = "wav"
    last_export_bitrate: int = 320
    last_export_bit_depth: int = 24
    last_export_preset: str = ""
    handoff_folder: str = ""  # where the "Clipping editor" preset drops files
    metadata: dict[str, dict[str, str]] = field(default_factory=dict)  # tags remembered per project / file
    library_on_export: bool = True  # add every export to the sound library
    # Lists
    recent_files: list[str] = field(default_factory=list)

    @staticmethod
    def path() -> Path:
        return config.config_dir() / "settings.json"

    @classmethod
    def load(cls) -> Settings:
        try:
            raw = json.loads(cls.path().read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError):
            log.warning("Settings file unreadable, using defaults")
            return cls()
        known = {f.name for f in fields(cls)}
        settings = cls(**{k: v for k, v in raw.items() if k in known})
        if "version" not in raw:
            settings._migrate()
        return settings

    def _migrate(self) -> None:
        """Drop folders that older versions saved without being asked, so the Music defaults apply."""
        # Every export used to overwrite this, so a saved value says nothing about what was chosen.
        self.export_folder = ""
        # The Settings window used to save the old default on OK. A folder picked by hand stays.
        if self.downloads_folder and Path(self.downloads_folder) == config.data_dir() / "downloads":
            self.downloads_folder = ""

    def save(self) -> None:
        p = self.path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        tmp.replace(p)

    def add_recent(self, path: Path, limit: int = 12) -> None:
        s = str(path)
        self.recent_files = [s] + [r for r in self.recent_files if r != s]
        del self.recent_files[limit:]

    def downloads_path(self) -> Path:
        return Path(self.downloads_folder) if self.downloads_folder else config.downloads_dir()

    def export_path(self) -> Path:
        return Path(self.export_folder) if self.export_folder else config.edits_dir()
