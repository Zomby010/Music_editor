# mutagen has no type hints; each format branch uses its own mutagen class.
# mypy: disable-error-code="no-untyped-call,assignment,attr-defined"
"""Write and read tags (title, artist, album, genre, BPM, key, year, comment, cover art) with mutagen."""

from __future__ import annotations

import base64
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass
class Metadata:
    title: str = ""
    artist: str = ""
    album: str = ""
    genre: str = ""
    bpm: str = ""
    key: str = ""
    year: str = ""
    comment: str = ""
    cover: str = ""  # path to a JPEG or PNG

    def to_json(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Metadata:
        return cls(**{k: str(v) for k, v in d.items() if k in cls.__dataclass_fields__})


def _cover(meta: Metadata) -> tuple[bytes, str] | None:
    if not meta.cover:
        return None
    p = Path(meta.cover)
    if not p.is_file():
        return None
    mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    return p.read_bytes(), mime


def _bpm_int(meta: Metadata) -> int | None:
    try:
        return round(float(meta.bpm)) if meta.bpm else None
    except ValueError:
        return None


def _id3(tags: Any, meta: Metadata) -> None:
    from mutagen import id3

    pairs = [
        (id3.TIT2, meta.title),
        (id3.TPE1, meta.artist),
        (id3.TALB, meta.album),
        (id3.TCON, meta.genre),
        (id3.TKEY, meta.key),
        (id3.TDRC, meta.year),
    ]
    for frame, value in pairs:
        if value:
            tags.add(frame(encoding=3, text=value))
    if _bpm_int(meta) is not None:
        tags.add(id3.TBPM(encoding=3, text=str(_bpm_int(meta))))
    if meta.comment:
        tags.add(id3.COMM(encoding=3, lang="eng", desc="", text=meta.comment))
    cover = _cover(meta)
    if cover:
        tags.add(id3.APIC(encoding=3, mime=cover[1], type=3, desc="Cover", data=cover[0]))


def _vorbis(tags: Any, meta: Metadata) -> None:
    for k, v in (
        ("title", meta.title),
        ("artist", meta.artist),
        ("album", meta.album),
        ("genre", meta.genre),
        ("date", meta.year),
        ("comment", meta.comment),
        ("initialkey", meta.key),
    ):
        if v:
            tags[k] = v
    if _bpm_int(meta) is not None:
        tags["bpm"] = str(_bpm_int(meta))


def _picture(meta: Metadata) -> Any:
    from mutagen.flac import Picture

    cover = _cover(meta)
    if not cover:
        return None
    pic = Picture()
    pic.data, pic.mime, pic.type, pic.desc = cover[0], cover[1], 3, "Cover"
    return pic


def write(path: Path, meta: Metadata) -> None:
    """Tag a file in place. Unknown formats are left alone."""
    ext = path.suffix.lower()
    if ext == ".mp3":
        from mutagen.id3 import ID3, ID3NoHeaderError

        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            tags = ID3()
        _id3(tags, meta)
        tags.save(path)
    elif ext == ".wav":
        from mutagen.wave import WAVE

        f = WAVE(path)
        if f.tags is None:
            f.add_tags()
        _id3(f.tags, meta)
        f.save()
    elif ext == ".flac":
        from mutagen.flac import FLAC

        f = FLAC(path)
        _vorbis(f, meta)
        pic = _picture(meta)
        if pic is not None:
            f.clear_pictures()
            f.add_picture(pic)
        f.save()
    elif ext in (".ogg", ".opus"):
        from mutagen.oggopus import OggOpus
        from mutagen.oggvorbis import OggVorbis

        f = OggOpus(path) if ext == ".opus" else OggVorbis(path)
        _vorbis(f, meta)
        pic = _picture(meta)
        if pic is not None:
            f["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
        f.save()
    elif ext in (".m4a", ".mp4"):
        from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm

        f = MP4(path)
        for k, v in (
            ("\xa9nam", meta.title),
            ("\xa9ART", meta.artist),
            ("\xa9alb", meta.album),
            ("\xa9gen", meta.genre),
            ("\xa9day", meta.year),
            ("\xa9cmt", meta.comment),
        ):
            if v:
                f[k] = [v]
        if _bpm_int(meta) is not None:
            f["tmpo"] = [_bpm_int(meta)]
        if meta.key:
            f["----:com.apple.iTunes:initialkey"] = [MP4FreeForm(meta.key.encode())]
        cover = _cover(meta)
        if cover:
            fmt = MP4Cover.FORMAT_PNG if cover[1] == "image/png" else MP4Cover.FORMAT_JPEG
            f["covr"] = [MP4Cover(cover[0], imageformat=fmt)]
        f.save()


def read(path: Path) -> dict[str, str]:
    """Plain text tags (title, artist, bpm, key, ...) from any file mutagen understands."""
    if path.suffix.lower() == ".wav":
        return _read_wav(path)
    try:
        import mutagen

        f = mutagen.File(path, easy=True)
    except Exception:  # noqa: BLE001
        return {}
    if f is None or not f.tags:
        return {}
    out: dict[str, str] = {}
    for k in ("title", "artist", "album", "genre", "bpm", "date", "comment", "initialkey"):
        try:
            v = f.tags.get(k)
        except (KeyError, ValueError):
            v = None
        if v:
            out[k] = str(v[0] if isinstance(v, list) else v)
    return out


_ID3_NAMES = {
    "TIT2": "title",
    "TPE1": "artist",
    "TALB": "album",
    "TCON": "genre",
    "TBPM": "bpm",
    "TDRC": "date",
    "TKEY": "initialkey",
}


def _read_wav(path: Path) -> dict[str, str]:
    """mutagen's easy interface doesn't cover WAV, so read its ID3 chunk frame by frame."""
    try:
        from mutagen.wave import WAVE

        tags = WAVE(path).tags
    except Exception:  # noqa: BLE001
        return {}
    if not tags:
        return {}
    out: dict[str, str] = {}
    for frame_id, name in _ID3_NAMES.items():
        frame = tags.get(frame_id)
        if frame is not None and frame.text:
            out[name] = str(frame.text[0])
    comments = tags.getall("COMM")
    if comments and comments[0].text:
        out["comment"] = str(comments[0].text[0])
    return out
