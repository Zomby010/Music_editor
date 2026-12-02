"""Sound library: an SQLite index of the user's sounds with tags, search, ratings and auto tags."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from music_editor.core.audio_buffer import AudioBuffer

AUDIO_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac", ".aiff", ".aif"}
KINDS = ("loop", "one-shot", "vocal", "fx", "song")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sounds (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    duration REAL DEFAULT 0,
    bpm REAL,
    key TEXT DEFAULT '',
    kind TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    source_url TEXT DEFAULT '',
    rating INTEGER DEFAULT 0,
    favourite INTEGER DEFAULT 0,
    added REAL,
    mtime REAL
);
CREATE TABLE IF NOT EXISTS folders (path TEXT PRIMARY KEY);
CREATE INDEX IF NOT EXISTS sounds_name ON sounds(name);
"""


@dataclass
class Sound:
    id: int
    path: Path
    name: str
    duration: float = 0.0
    bpm: float | None = None
    key: str = ""
    kind: str = ""
    tags: list[str] = field(default_factory=list)
    source_url: str = ""
    rating: int = 0
    favourite: bool = False


@dataclass
class AutoTags:
    bpm: float | None
    key: str
    kind: str
    tags: list[str]


def _vocal_likelihood(buf: AudioBuffer) -> float:
    """Share of 100 ms frames that look like a voice: strong 200 Hz to 3.5 kHz band and a clear pitch."""
    mono = buf.samples.mean(axis=1)
    n = int(0.1 * buf.sample_rate)
    if mono.size < n * 3:
        return 0.0
    hits = total = 0
    freqs = np.fft.rfftfreq(n, 1 / buf.sample_rate)
    band = (freqs > 200) & (freqs < 3500)
    for s in range(0, min(mono.size, buf.sample_rate * 30) - n, n):
        x = mono[s : s + n]
        if np.abs(x).max() < 0.02:
            continue
        total += 1
        spec = np.abs(np.fft.rfft(x * np.hanning(n))) ** 2
        share = spec[band].sum() / (spec.sum() or 1)
        # Harmonic peaks stand far above the band's median for sung or spoken voices.
        peaky = spec[band].max() / (np.median(spec[band]) + 1e-12)
        if share > 0.5 and peaky > 300:
            hits += 1
    return hits / total if total else 0.0


def auto_tags(buf: AudioBuffer) -> AutoTags:
    """Guess BPM, key, kind (loop, one-shot, vocal, fx, song) and tags from the audio."""
    from music_editor.core.beats import detect_key, detect_onsets, estimate_tempo

    dur = buf.duration
    tags: list[str] = []
    if dur < 1.5:
        onsets = detect_onsets(buf, 0.5)
        kind = "one-shot" if len(onsets) <= 2 else "fx"
        return AutoTags(None, "", kind, tags)
    bpm, conf = estimate_tempo(buf)
    key, key_conf = detect_key(buf)
    vocal = _vocal_likelihood(buf) > 0.35
    if vocal:
        tags.append("has vocals")
    if dur > 90:
        kind = "song"
    elif vocal:
        kind = "vocal"
    elif conf > 0.25:
        kind = "loop"
    else:
        kind = "fx"
    return AutoTags(round(bpm, 1) if conf > 0.1 else None, key if key_conf > 0.5 else "", kind, tags)


class Library:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.path = db_path
        self.db = sqlite3.connect(str(db_path))
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    # ----- folders -----
    def folders(self) -> list[Path]:
        return [Path(r[0]) for r in self.db.execute("SELECT path FROM folders ORDER BY path")]

    def add_folder(self, folder: Path) -> None:
        self.db.execute("INSERT OR IGNORE INTO folders(path) VALUES (?)", (str(folder),))
        self.db.commit()

    def remove_folder(self, folder: Path) -> None:
        self.db.execute("DELETE FROM folders WHERE path = ?", (str(folder),))
        self.db.execute("DELETE FROM sounds WHERE path LIKE ?", (str(folder) + "%",))
        self.db.commit()

    def clear(self) -> None:
        """Forget every sound and folder. The files themselves are not touched."""
        self.db.execute("DELETE FROM sounds")
        self.db.execute("DELETE FROM folders")
        self.db.commit()

    # ----- sounds -----
    def add(
        self,
        path: Path,
        duration: float = 0.0,
        bpm: float | None = None,
        key: str = "",
        kind: str = "",
        tags: Iterable[str] = (),
        source_url: str = "",
    ) -> int:
        """Add or update a sound. User set rating and favourite are kept on update."""
        path = path.resolve()
        mtime = path.stat().st_mtime if path.exists() else 0.0
        cur = self.db.execute(
            """INSERT INTO sounds(path, name, duration, bpm, key, kind, tags, source_url, added, mtime)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(path) DO UPDATE SET name=excluded.name, duration=excluded.duration,
               bpm=excluded.bpm, key=excluded.key, kind=excluded.kind,
               tags=CASE WHEN sounds.tags = '' THEN excluded.tags ELSE sounds.tags END,
               source_url=CASE WHEN excluded.source_url = ''
                   THEN sounds.source_url ELSE excluded.source_url END,
               mtime=excluded.mtime
               RETURNING id""",
            (str(path), path.stem, duration, bpm, key, kind, ",".join(tags), source_url, time.time(), mtime),
        )
        row = cur.fetchone()
        self.db.commit()
        return int(row[0])

    def needs_scan(self, path: Path) -> bool:
        row = self.db.execute("SELECT mtime FROM sounds WHERE path = ?", (str(path.resolve()),)).fetchone()
        return row is None or abs(float(row[0] or 0) - path.stat().st_mtime) > 1e-3

    def scan(
        self,
        folder: Path,
        analyze: Callable[[Path], tuple[float, AutoTags] | None],
        progress: Callable[[float, str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> int:
        """Index every audio file under `folder`. `analyze` returns (duration, tags) or None to skip."""
        files = [p for p in folder.rglob("*") if p.suffix.lower() in AUDIO_EXTS and p.is_file()]
        added = 0
        for i, p in enumerate(files):
            if cancel and cancel():
                break
            if progress:
                progress(i / max(1, len(files)), p.name)
            if not self.needs_scan(p):
                continue
            result = analyze(p)
            if result is None:
                continue
            dur, t = result
            self.add(p, dur, t.bpm, t.key, t.kind, t.tags)
            added += 1
        self.prune_missing()
        return added

    def prune_missing(self) -> int:
        rows = [(i,) for (i, p) in self.db.execute("SELECT id, path FROM sounds") if not Path(p).exists()]
        self.db.executemany("DELETE FROM sounds WHERE id = ?", rows)
        self.db.commit()
        return len(rows)

    def get(self, sound_id: int) -> Sound | None:
        row = self.db.execute(f"SELECT {_COLS} FROM sounds WHERE id = ?", (sound_id,)).fetchone()
        return _row(row) if row else None

    def search(
        self,
        text: str = "",
        kind: str = "",
        bpm_range: tuple[float, float] | None = None,
        key: str = "",
        favourites: bool = False,
        limit: int = 1000,
    ) -> list[Sound]:
        """Every word of `text` must match the name, tags or key."""
        where: list[str] = []
        args: list[object] = []
        for word in text.lower().split():
            where.append("(lower(name) LIKE ? OR lower(tags) LIKE ? OR lower(key) LIKE ?)")
            args += [f"%{word}%"] * 3
        if kind:
            where.append("kind = ?")
            args.append(kind)
        if bpm_range:
            where.append("bpm BETWEEN ? AND ?")
            args += [bpm_range[0], bpm_range[1]]
        if key:
            where.append("key = ?")
            args.append(key)
        if favourites:
            where.append("favourite = 1")
        sql = f"SELECT {_COLS} FROM sounds"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY favourite DESC, rating DESC, name COLLATE NOCASE LIMIT ?"
        return [_row(r) for r in self.db.execute(sql, [*args, limit])]

    def set_rating(self, sound_id: int, rating: int) -> None:
        self.db.execute("UPDATE sounds SET rating = ? WHERE id = ?", (max(0, min(5, rating)), sound_id))
        self.db.commit()

    def set_favourite(self, sound_id: int, on: bool) -> None:
        self.db.execute("UPDATE sounds SET favourite = ? WHERE id = ?", (int(on), sound_id))
        self.db.commit()

    def set_tags(self, sound_id: int, tags: Iterable[str]) -> None:
        clean = ",".join(sorted({t.strip() for t in tags if t.strip()}))
        self.db.execute("UPDATE sounds SET tags = ? WHERE id = ?", (clean, sound_id))
        self.db.commit()

    def set_kind(self, sound_id: int, kind: str) -> None:
        self.db.execute("UPDATE sounds SET kind = ? WHERE id = ?", (kind, sound_id))
        self.db.commit()

    def count(self) -> int:
        return int(self.db.execute("SELECT count(*) FROM sounds").fetchone()[0])


_COLS = "id, path, name, duration, bpm, key, kind, tags, source_url, rating, favourite"


def _row(r: tuple[object, ...]) -> Sound:
    return Sound(
        id=int(r[0]),  # type: ignore[call-overload]
        path=Path(str(r[1])),
        name=str(r[2]),
        duration=float(r[3] or 0),  # type: ignore[arg-type]
        bpm=float(r[4]) if r[4] is not None else None,  # type: ignore[arg-type]
        key=str(r[5] or ""),
        kind=str(r[6] or ""),
        tags=[t for t in str(r[7] or "").split(",") if t],
        source_url=str(r[8] or ""),
        rating=int(r[9] or 0),  # type: ignore[call-overload]
        favourite=bool(r[10]),
    )
