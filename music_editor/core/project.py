"""Multi-track project: tracks of clips on a timeline, tempo, key, kit and patterns.

Saved as a `Name.mep/` folder: `project.json` + `assets/` (float WAV, never changed) + `renders/`
+ `stems/`. The JSON carries `schema_version` and is upgraded by `migrate` when loaded.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from music_editor.core import dsp
from music_editor.core.audio_buffer import AudioBuffer
from music_editor.core.sequencer import Sequencer

SCHEMA_VERSION = 2
OPEN_FILE = "Open project.mep"


def project_folder(path: Path) -> Path:
    """The project folder for a `.mep` folder or the launcher file inside it."""
    return path.parent if path.is_file() else path


def is_project(path: Path) -> bool:
    return (project_folder(path) / "project.json").is_file()


TRACK_COLORS = ["#ff9f1c", "#2ec4b6", "#e71d36", "#b388eb", "#ffd166", "#06d6a0", "#ef476f", "#4cc9f0"]


@dataclass
class Asset:
    id: str
    name: str
    audio: AudioBuffer = field(repr=False)
    url: str = ""
    hash: str = ""


@dataclass
class Clip:
    asset: str  # asset id
    start: int  # timeline position, frames
    offset: int = 0  # where in the asset the clip starts
    length: int = 0  # frames; 0 = to the end of the asset
    gain_db: float = 0.0
    fade_in: int = 0
    fade_out: int = 0
    reverse: bool = False
    effects: list[dsp.Effect] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    @property
    def end(self) -> int:
        return self.start + self.length

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "asset": self.asset,
            "start": self.start,
            "offset": self.offset,
            "length": self.length,
            "gain_db": self.gain_db,
            "fade_in": self.fade_in,
            "fade_out": self.fade_out,
            "reverse": self.reverse,
            "effects": dsp.chain_to_json(self.effects),
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Clip:
        return cls(
            asset=str(d["asset"]),
            start=int(d["start"]),
            offset=int(d.get("offset", 0)),
            length=int(d.get("length", 0)),
            gain_db=float(d.get("gain_db", 0)),
            fade_in=int(d.get("fade_in", 0)),
            fade_out=int(d.get("fade_out", 0)),
            reverse=bool(d.get("reverse", False)),
            effects=dsp.chain_from_json(list(d.get("effects", []))),
            id=str(d.get("id") or uuid.uuid4().hex[:8]),
        )


@dataclass
class Track:
    name: str
    color: str = TRACK_COLORS[0]
    volume_db: float = 0.0
    pan: float = 0.0
    mute: bool = False
    solo: bool = False
    clips: list[Clip] = field(default_factory=list)
    effects: list[dsp.Effect] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "color": self.color,
            "volume_db": self.volume_db,
            "pan": self.pan,
            "mute": self.mute,
            "solo": self.solo,
            "clips": [c.to_json() for c in self.clips],
            "effects": dsp.chain_to_json(self.effects),
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Track:
        return cls(
            name=str(d.get("name", "Track")),
            color=str(d.get("color", TRACK_COLORS[0])),
            volume_db=float(d.get("volume_db", 0)),
            pan=float(d.get("pan", 0)),
            mute=bool(d.get("mute", False)),
            solo=bool(d.get("solo", False)),
            clips=[Clip.from_json(c) for c in d.get("clips", [])],
            effects=dsp.chain_from_json(list(d.get("effects", []))),
        )


@dataclass
class Project:
    name: str = "Untitled project"
    sample_rate: int = 48_000
    bpm: float = 120.0
    time_signature: tuple[int, int] = (4, 4)
    key: str = ""
    tracks: list[Track] = field(default_factory=list)
    assets: dict[str, Asset] = field(default_factory=dict)
    master_effects: list[dsp.Effect] = field(default_factory=list)
    markers: list[dict[str, Any]] = field(default_factory=list)
    sequencer: Sequencer = field(default_factory=Sequencer)
    kit_folder: str = ""
    path: Path | None = None

    # ----- building -----
    def add_asset(self, name: str, audio: AudioBuffer, url: str = "") -> Asset:
        if audio.sample_rate != self.sample_rate:
            audio = dsp.resample_speed(audio, audio.sample_rate / self.sample_rate)
            audio = AudioBuffer(audio.samples, self.sample_rate)
        digest = hashlib.sha1(audio.samples.tobytes()).hexdigest()[:16]
        for a in self.assets.values():
            if a.hash == digest:
                return a
        asset = Asset(uuid.uuid4().hex[:10], name, audio, url, digest)
        self.assets[asset.id] = asset
        return asset

    def add_track(self, name: str | None = None) -> Track:
        t = Track(name or f"Track {len(self.tracks) + 1}", TRACK_COLORS[len(self.tracks) % len(TRACK_COLORS)])
        self.tracks.append(t)
        return t

    def add_clip(self, track: Track, asset: Asset, start: int) -> Clip:
        clip = Clip(asset.id, max(0, start), 0, asset.audio.frames)
        track.clips.append(clip)
        track.clips.sort(key=lambda c: c.start)
        return clip

    def find_clip(self, clip_id: str) -> tuple[Track, Clip] | None:
        for t in self.tracks:
            for c in t.clips:
                if c.id == clip_id:
                    return t, c
        return None

    def move_clip(self, clip_id: str, start: int, track_index: int | None = None) -> None:
        found = self.find_clip(clip_id)
        if not found:
            return
        track, clip = found
        clip.start = max(0, start)
        if (
            track_index is not None
            and 0 <= track_index < len(self.tracks)
            and self.tracks[track_index] is not track
        ):
            track.clips.remove(clip)
            self.tracks[track_index].clips.append(clip)
            track = self.tracks[track_index]
        track.clips.sort(key=lambda c: c.start)

    def trim_clip(self, clip_id: str, left: int | None = None, right: int | None = None) -> None:
        """Move a clip edge to a timeline frame (never past the asset or the other edge)."""
        found = self.find_clip(clip_id)
        if not found:
            return
        _t, c = found
        total = self.assets[c.asset].audio.frames
        if left is not None:
            left = int(np.clip(left, c.start - c.offset, c.end - 1))
            delta = left - c.start
            c.offset += delta
            c.length -= delta
            c.start = left
        if right is not None:
            right = int(np.clip(right, c.start + 1, c.start + total - c.offset))
            c.length = right - c.start

    def split_clip(self, clip_id: str, at: int) -> Clip | None:
        found = self.find_clip(clip_id)
        if not found:
            return None
        track, c = found
        if not c.start < at < c.end:
            return None
        cut = at - c.start
        right = Clip(
            c.asset, at, c.offset + cut, c.length - cut, c.gain_db, 0, c.fade_out, c.reverse, list(c.effects)
        )
        c.length, c.fade_out = cut, 0
        track.clips.append(right)
        track.clips.sort(key=lambda x: x.start)
        return right

    def delete_clip(self, clip_id: str) -> None:
        found = self.find_clip(clip_id)
        if found:
            found[0].clips.remove(found[1])

    @property
    def length(self) -> int:
        return max((c.end for t in self.tracks for c in t.clips), default=0)

    def beat_frames(self) -> float:
        return 60.0 / self.bpm * self.sample_rate

    def snap(self, frame: int, division: int = 1) -> int:
        step = self.beat_frames() / max(1, division)
        return int(round(frame / step) * step)

    def bars_beats(self, frame: int) -> str:
        """'bar.beat.tick' (1 based), 480 ticks per beat."""
        beats = frame / self.beat_frames()
        per_bar = self.time_signature[0]
        bar, beat = divmod(int(beats), per_bar)
        tick = int((beats - int(beats)) * 480)
        return f"{bar + 1}.{beat + 1}.{tick:03d}"

    # ----- rendering -----
    def render_clip(self, clip: Clip) -> AudioBuffer:
        src = self.assets[clip.asset].audio
        x = src.samples[clip.offset : clip.offset + clip.length]
        if x.shape[1] == 1:
            x = np.repeat(x, 2, axis=1)
        x = x[::-1].copy() if clip.reverse else x.astype(np.float32, copy=True)
        x *= np.float32(10 ** (clip.gain_db / 20))
        n = x.shape[0]
        if clip.fade_in > 0:
            k = min(n, clip.fade_in)
            x[:k] *= np.linspace(0, 1, k, dtype=np.float32)[:, None]
        if clip.fade_out > 0:
            k = min(n, clip.fade_out)
            x[n - k :] *= np.linspace(1, 0, k, dtype=np.float32)[:, None]
        buf = AudioBuffer(x, self.sample_rate)
        return dsp.apply_chain(clip.effects, buf) if clip.effects else buf

    def render_track(self, track: Track, length: int | None = None) -> AudioBuffer:
        total = length if length is not None else self.length
        out = np.zeros((total, 2), np.float32)
        for c in track.clips:
            audio = self.render_clip(c).samples
            n = max(0, min(audio.shape[0], total - c.start))
            out[c.start : c.start + n] += audio[:n]
        buf = AudioBuffer(out, self.sample_rate)
        if track.effects:
            buf = dsp.apply_chain(track.effects, buf)
        angle = (np.clip(track.pan, -1, 1) + 1) * np.pi / 4
        g = 10 ** (track.volume_db / 20) * np.sqrt(2) * np.array([np.cos(angle), np.sin(angle)], np.float32)
        return buf.with_samples((buf.samples * g[None, :]).astype(np.float32))

    def mixdown(self, start: int = 0, end: int | None = None) -> AudioBuffer:
        """Sum all audible tracks (solo wins over mute), then the master effects."""
        total = self.length
        soloed = [t for t in self.tracks if t.solo]
        audible = soloed or [t for t in self.tracks if not t.mute]
        parts = [self.render_track(t, total).samples for t in audible]
        length = max([total, *[p.shape[0] for p in parts]])
        out = np.zeros((length, 2), np.float32)
        for p in parts:
            out[: p.shape[0]] += p
        buf = AudioBuffer(out, self.sample_rate)
        if self.master_effects:
            buf = dsp.apply_chain(self.master_effects, buf)
        stop = buf.frames if end is None else min(end, buf.frames)
        return buf.slice(min(start, stop), stop)

    # ----- save / load -----
    def to_json(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "name": self.name,
            "sample_rate": self.sample_rate,
            "bpm": self.bpm,
            "time_signature": list(self.time_signature),
            "key": self.key,
            "assets": [
                {"id": a.id, "name": a.name, "file": f"assets/{a.id}.wav", "url": a.url, "hash": a.hash}
                for a in self.assets.values()
            ],
            "tracks": [t.to_json() for t in self.tracks],
            "master_effects": dsp.chain_to_json(self.master_effects),
            "markers": self.markers,
            "sequencer": self.sequencer.to_json(),
            "kit_folder": self.kit_folder,
        }

    def save(self, folder: Path) -> Path:
        import soundfile as sf

        if folder.suffix != ".mep":
            folder = folder.with_suffix(".mep")
        for sub in ("assets", "renders", "stems"):
            (folder / sub).mkdir(parents=True, exist_ok=True)
        for a in self.assets.values():
            path = folder / "assets" / f"{a.id}.wav"
            if not path.exists():  # assets never change once written
                sf.write(path, a.audio.samples, a.audio.sample_rate, subtype="FLOAT")
        tmp = folder / "project.json.tmp"
        tmp.write_text(json.dumps(self.to_json(), indent=2), encoding="utf-8")
        tmp.replace(folder / "project.json")
        # A folder can't have a file association, so a small launcher file opens the project on double click.
        launcher = folder / OPEN_FILE
        if not launcher.exists():
            launcher.write_text("Double click to open this project in Music Editor.\n", encoding="utf-8")
        self.path = folder
        return folder

    @classmethod
    def load(cls, folder: Path) -> Project:
        import soundfile as sf

        folder = project_folder(folder)
        data = migrate(json.loads((folder / "project.json").read_text(encoding="utf-8")))
        p = cls(
            name=str(data["name"]),
            sample_rate=int(data["sample_rate"]),
            bpm=float(data["bpm"]),
            time_signature=(int(data["time_signature"][0]), int(data["time_signature"][1])),
            key=str(data.get("key", "")),
            master_effects=dsp.chain_from_json(list(data.get("master_effects", []))),
            markers=list(data.get("markers", [])),
            sequencer=Sequencer.from_json(dict(data.get("sequencer", {}))),
            kit_folder=str(data.get("kit_folder", "")),
            path=folder,
        )
        for a in data.get("assets", []):
            arr, sr = sf.read(folder / a["file"], dtype="float32", always_2d=True)
            p.assets[a["id"]] = Asset(
                a["id"],
                a.get("name", a["id"]),
                AudioBuffer(arr, int(sr)),
                a.get("url", ""),
                a.get("hash", ""),
            )
        p.tracks = [Track.from_json(t) for t in data.get("tracks", [])]
        return p


def migrate(data: dict[str, Any]) -> dict[str, Any]:
    """Upgrade older project.json files step by step to SCHEMA_VERSION."""
    version = int(data.get("schema_version", 1))
    if version > SCHEMA_VERSION:
        raise ValueError("This project was saved by a newer version of the app.")
    if version < 2:
        # v1 had no sequencer, master effects or time signature.
        data.setdefault("time_signature", [4, 4])
        data.setdefault("master_effects", [])
        data.setdefault("sequencer", {})
        data.setdefault("key", "")
        data["schema_version"] = 2
    return data
