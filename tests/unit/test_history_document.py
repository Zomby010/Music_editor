from __future__ import annotations

import numpy as np

from music_editor.core import edits
from music_editor.core.document import Document
from music_editor.core.history import History, Step


def test_undo_redo_returns_exact_buffers(ramp):
    doc = Document(ramp)
    doc.set_selection(100, 200)
    clip = doc.cut()
    assert clip is not None and doc.audio.frames == 900
    doc.undo()
    assert np.array_equal(doc.audio.samples, ramp.samples)
    doc.redo()
    assert doc.audio.frames == 900
    doc.cursor = 0
    doc.selection = type(doc.selection)()
    doc.paste(clip)
    assert doc.audio.frames == 1000
    assert [s.label for s in doc.history.steps] == ["Cut", "Paste"]


def test_new_edit_clears_redo(ramp):
    doc = Document(ramp)
    doc.apply("Reverse", edits.reverse(doc.audio))
    doc.undo()
    doc.apply("Invert", edits.invert(doc.audio))
    assert not doc.history.can_redo()
    assert [s.label for s in doc.history.steps] == ["Invert"]


def test_jump_to_history(ramp):
    doc = Document(ramp)
    doc.apply("Gain", edits.gain(doc.audio, 3))
    doc.apply("Reverse", edits.reverse(doc.audio))
    doc.jump_to_history(0)
    assert np.array_equal(doc.audio.samples, ramp.samples)
    doc.jump_to_history(2)
    assert doc.history.index == 2


def test_memory_limit_drops_oldest(ramp):
    h = History(memory_limit_bytes=ramp.nbytes * 3)
    a = ramp
    for i in range(10):
        b = edits.gain(a, 1)
        h.push(Step(f"s{i}", a, b))
        a = b
    assert len(h.steps) <= 3
    assert h.steps[-1].label == "s9"


def test_markers_and_regions(ramp):
    doc = Document(ramp)
    doc.add_marker(500)
    doc.add_marker(100)
    assert [m.frame for m in doc.markers] == [100, 500]
    doc.add_region(900, 100)
    assert doc.regions[0].start == 100 and doc.regions[0].end == 900
    doc.set_selection(0, 800)
    doc.trim()
    assert all(m.frame <= 800 for m in doc.markers)
