"""An open audio file in the editor: audio, selection, markers, regions and undo history."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from music_editor.core import edits
from music_editor.core.audio_buffer import AudioBuffer, clamp_range
from music_editor.core.history import History, Selection, Step


@dataclass
class Marker:
    frame: int
    name: str = ""


@dataclass
class Region:
    start: int
    end: int
    name: str = ""


@dataclass
class SourceInfo:
    """Where the audio came from. Filled in for downloads."""

    url: str = ""
    title: str = ""
    uploader: str = ""
    downloaded_at: str = ""


@dataclass
class Document:
    audio: AudioBuffer
    path: Path | None = None
    source: SourceInfo = field(default_factory=SourceInfo)
    selection: Selection = field(default_factory=Selection)
    cursor: int = 0
    markers: list[Marker] = field(default_factory=list)
    regions: list[Region] = field(default_factory=list)
    history: History = field(default_factory=History)
    modified: bool = False
    listeners: list[Callable[[], None]] = field(default_factory=list)

    @property
    def name(self) -> str:
        if self.path:
            return self.path.stem
        return self.source.title or "Untitled"

    # ----- selection helpers -----
    def set_selection(self, start: int, end: int) -> None:
        s, e = clamp_range(start, end, self.audio.frames)
        self.selection = Selection(s, e)
        self._notify()

    def select_all(self) -> None:
        self.set_selection(0, self.audio.frames)

    def selection_or_all(self) -> tuple[int, int]:
        if self.selection.empty:
            return 0, self.audio.frames
        return self.selection.start, self.selection.end

    # ----- editing -----
    def apply(self, label: str, new_audio: AudioBuffer, new_selection: Selection | None = None) -> None:
        """Replace the audio and record an undo step."""
        sel_after = new_selection or Selection(
            min(self.selection.start, new_audio.frames), min(self.selection.end, new_audio.frames)
        )
        self.history.push(Step(label, self.audio, new_audio, self.selection, sel_after))
        self.audio = new_audio
        self.selection = sel_after
        self.cursor = min(self.cursor, new_audio.frames)
        self._shift_markers_after_length_change()
        self.modified = True
        self._notify()

    def undo(self) -> str | None:
        step = self.history.undo()
        if step is None:
            return None
        self.audio, self.selection = step.before, step.selection_before
        self.modified = True
        self._notify()
        return step.label

    def redo(self) -> str | None:
        step = self.history.redo()
        if step is None:
            return None
        self.audio, self.selection = step.after, step.selection_after
        self.modified = True
        self._notify()
        return step.label

    def jump_to_history(self, index: int) -> None:
        audio = self.history.jump_to(index)
        if audio is not None:
            self.audio = audio
            self.selection = Selection()
            self.modified = True
            self._notify()

    # Common edits with good undo labels. Clipboard is managed by the caller.
    def cut(self) -> AudioBuffer | None:
        if self.selection.empty:
            return None
        s, e = self.selection.start, self.selection.end
        rest, clip = edits.cut(self.audio, s, e)
        self.apply("Cut", rest, Selection(s, s))
        self.cursor = s
        return clip

    def copy(self) -> AudioBuffer | None:
        if self.selection.empty:
            return None
        return edits.copy(self.audio, self.selection.start, self.selection.end)

    def paste(self, clip: AudioBuffer) -> None:
        if self.selection.empty:
            s = e = self.cursor
        else:
            s, e = self.selection.start, self.selection.end
        self.apply("Paste", edits.paste(self.audio, s, e, clip), Selection(s, s + clip.frames))

    def delete(self) -> None:
        if self.selection.empty:
            return
        s, e = self.selection.start, self.selection.end
        self.apply("Delete", edits.delete(self.audio, s, e), Selection(s, s))
        self.cursor = s

    def trim(self) -> None:
        if self.selection.empty:
            return
        s, e = self.selection.start, self.selection.end
        self.apply("Trim to selection", edits.trim(self.audio, s, e), Selection(0, e - s))
        self.cursor = 0

    def add_marker(self, frame: int, name: str = "") -> Marker:
        marker = Marker(frame, name or f"Marker {len(self.markers) + 1}")
        self.markers.append(marker)
        self.markers.sort(key=lambda m: m.frame)
        self.modified = True
        self._notify()
        return marker

    def add_region(self, start: int, end: int, name: str = "") -> Region:
        s, e = clamp_range(start, end, self.audio.frames)
        region = Region(s, e, name or f"Region {len(self.regions) + 1}")
        self.regions.append(region)
        self.regions.sort(key=lambda r: r.start)
        self.modified = True
        self._notify()
        return region

    def _shift_markers_after_length_change(self) -> None:
        n = self.audio.frames
        self.markers = [m for m in self.markers if m.frame <= n]
        self.regions = [Region(r.start, min(r.end, n), r.name) for r in self.regions if r.start < n]

    def _notify(self) -> None:
        for fn in list(self.listeners):
            fn()
