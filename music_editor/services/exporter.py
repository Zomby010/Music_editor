"""Run an export: prepare the audio for a preset, write it, tag it, add sidecar and video, report loudness."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event

from music_editor.core import io, metadata, render
from music_editor.core.audio_buffer import AudioBuffer


@dataclass
class ExportItem:
    audio: AudioBuffer
    name: str  # used for {name}
    region: str = ""  # used for {region}
    offset: int = 0  # where this audio starts in the source (for sidecar times)
    path: Path | None = None  # exact path; None = folder + preset pattern


@dataclass
class Context:
    project: str = ""
    bpm: float | None = None
    key: str = ""
    markers: list[tuple[int, str]] = field(default_factory=list)
    beats: list[int] = field(default_factory=list)
    downbeats: list[int] = field(default_factory=list)


@dataclass
class ExportResult:
    paths: list[Path] = field(default_factory=list)
    before: list[render.LoudnessReport] = field(default_factory=list)
    after: list[render.LoudnessReport] = field(default_factory=list)

    def summary(self) -> str:
        if not self.paths:
            return "Nothing was exported."
        lines = [
            f"Saved {len(self.paths)} file{'s' if len(self.paths) != 1 else ''} to {self.paths[0].parent}"
        ]
        if self.before and self.after:
            lines.append(f"Before: {self.before[0].text()}")
            lines.append(f"After: {self.after[0].text()}")
        return "\n".join(lines)


def target_path(item: ExportItem, preset: render.ExportPreset, folder: Path, ctx: Context) -> Path:
    if item.path is not None:
        return item.path
    name = render.format_filename(
        preset.pattern,
        project=ctx.project or item.name,
        name=item.name,
        region=item.region or item.name,
        preset=preset.name,
        bpm=f"{ctx.bpm:g}" if ctx.bpm else "",
        key=ctx.key.replace(" ", ""),
    )
    return folder / name


def unique(path: Path, taken: set[Path]) -> Path:
    stem, n = path.stem, 2
    while path in taken:
        path = path.with_name(f"{stem}_{n}{path.suffix}")
        n += 1
    taken.add(path)
    return path


def run_export(
    items: list[ExportItem],
    preset: render.ExportPreset,
    folder: Path,
    meta: metadata.Metadata | None = None,
    ctx: Context | None = None,
    progress: Callable[[float, str], None] | None = None,
    cancel: Event | None = None,
    on_file: Callable[[Path, AudioBuffer], None] | None = None,
) -> ExportResult:
    ctx = ctx or Context()
    meta = meta or metadata.Metadata()
    result = ExportResult()
    taken: set[Path] = set()
    for i, item in enumerate(items):
        if cancel and cancel.is_set():
            break
        base = target_path(item, preset, folder, ctx)
        path = unique(base.parent / f"{base.name}.{preset.fmt.value}", taken)  # names may contain dots
        if progress:
            progress(i / max(1, len(items)), f"Exporting {path.name}")
        result.before.append(render.loudness_report(item.audio))
        audio = render.prepare(item.audio, preset)
        result.after.append(render.loudness_report(audio))
        tags = {"title": meta.title or item.name, "artist": meta.artist}
        out = io.save(audio, path, preset.options(tags))
        file_meta = metadata.Metadata(**{**meta.to_json(), "title": meta.title or item.name})
        if not file_meta.bpm and ctx.bpm:
            file_meta.bpm = f"{ctx.bpm:g}"
        if not file_meta.key and ctx.key:
            file_meta.key = ctx.key
        # Tags are a nice extra: never fail an export because of them.
        with contextlib.suppress(Exception):
            metadata.write(out, file_meta)
        result.paths.append(out)
        if preset.sidecar:
            render.sidecar(
                out,
                audio,
                ctx.bpm,
                ctx.key,
                ctx.markers,
                ctx.beats,
                ctx.downbeats,
                item.offset,
                {"loudness": result.after[-1].text(), "project": ctx.project},
            )
        if preset.video:
            from music_editor.services.video import make_video

            cover = Path(meta.cover) if meta.cover else None
            result.paths.append(make_video(out, out.with_suffix(".mp4"), preset.video, cover))
        if on_file:
            on_file(out, audio)
    if progress:
        progress(1.0, "Done")
    return result
