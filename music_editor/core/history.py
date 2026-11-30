"""Undo/redo history.

Each step stores the audio before and after the edit. Buffers are immutable, so a step is cheap to
store when edits share data, and undo always returns the exact previous audio.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from music_editor.core.audio_buffer import AudioBuffer


@dataclass
class Selection:
    start: int = 0
    end: int = 0

    @property
    def empty(self) -> bool:
        return self.start == self.end


@dataclass
class Step:
    label: str
    before: AudioBuffer
    after: AudioBuffer
    selection_before: Selection = field(default_factory=Selection)
    selection_after: Selection = field(default_factory=Selection)

    @property
    def nbytes(self) -> int:
        return self.before.nbytes + self.after.nbytes


class History:
    """A linear undo stack with a memory cap. The oldest steps are dropped first."""

    def __init__(self, memory_limit_bytes: int = 2_000_000_000) -> None:
        self.memory_limit = memory_limit_bytes
        self._steps: list[Step] = []
        self._index = 0  # number of applied steps
        self.listeners: list[Callable[[], None]] = []

    @property
    def steps(self) -> list[Step]:
        return list(self._steps)

    @property
    def index(self) -> int:
        return self._index

    def can_undo(self) -> bool:
        return self._index > 0

    def can_redo(self) -> bool:
        return self._index < len(self._steps)

    def push(self, step: Step) -> None:
        del self._steps[self._index :]
        self._steps.append(step)
        self._index = len(self._steps)
        self._enforce_limit()
        self._notify()

    def undo(self) -> Step | None:
        if not self.can_undo():
            return None
        self._index -= 1
        self._notify()
        return self._steps[self._index]

    def redo(self) -> Step | None:
        if not self.can_redo():
            return None
        step = self._steps[self._index]
        self._index += 1
        self._notify()
        return step

    def jump_to(self, index: int) -> AudioBuffer | None:
        """Move to just after step `index - 1` (0 = original audio). Returns the audio at that point."""
        index = max(0, min(index, len(self._steps)))
        if not self._steps:
            return None
        self._index = index
        self._notify()
        return self._steps[0].before if index == 0 else self._steps[index - 1].after

    def clear(self) -> None:
        self._steps.clear()
        self._index = 0
        self._notify()

    def _enforce_limit(self) -> None:
        seen: set[int] = set()

        def total() -> int:
            seen.clear()
            size = 0
            for s in self._steps:
                for b in (s.before, s.after):
                    if id(b.samples) not in seen:
                        seen.add(id(b.samples))
                        size += b.nbytes
            return size

        while len(self._steps) > 1 and total() > self.memory_limit:
            self._steps.pop(0)
            self._index = max(0, self._index - 1)

    def _notify(self) -> None:
        for fn in list(self.listeners):
            fn()
