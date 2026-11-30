"""Timeline screen: toolbar, the multi-track view and a strip of controls for the selected track."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from music_editor.core.project import Project, Track
from music_editor.ui.widgets.timeline import TimelineView


class TimelinePanel(QWidget):
    addFromEditor = Signal()
    importFile = Signal()
    playRequested = Signal()
    stopRequested = Signal()
    mixdownToEditor = Signal()
    exportMix = Signal()
    newProject = Signal()
    openProject = Signal()
    saveProject = Signal()
    clipToEditor = Signal(str)
    edited = Signal()

    def __init__(self, project: Project, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self._undo: list[str] = []
        self._redo: list[str] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 6, 8, 6)

        def btn(text: str, tip: str, slot: Any) -> QToolButton:
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            bar.addWidget(b)
            return b

        btn("New", "New project", self.newProject.emit)
        btn("Open...", "Open a .mep project", self.openProject.emit)
        btn("Save", "Save the project as a .mep folder", self.saveProject.emit)
        bar.addSpacing(10)
        btn("+ Track", "Add a track", self.add_track)
        btn(
            "+ Editor audio",
            "Add the editor's selection (or whole file) at the cursor",
            self.addFromEditor.emit,
        )
        btn("+ File...", "Import a file onto the selected track", self.importFile.emit)
        btn("Split", "Split the selected clip at the cursor (Ctrl+E)", self.split_at_cursor)
        btn("Delete", "Delete the selected clip", self.delete_clip)
        bar.addSpacing(10)
        bar.addSpacing(6)
        self.snap = QCheckBox("Snap")
        self.snap.setChecked(True)
        self.snap.setToolTip("Snap clips to 1/16 notes (S)")
        self.snap.toggled.connect(self._snap)
        bar.addWidget(self.snap)
        bar.addSpacing(10)
        bar.addWidget(QLabel("BPM"))
        self.bpm = QDoubleSpinBox()
        self.bpm.setRange(40, 300)
        self.bpm.setDecimals(1)
        self.bpm.setValue(project.bpm)
        self.bpm.valueChanged.connect(self._bpm)
        bar.addWidget(self.bpm)
        bar.addStretch(1)
        btn("Play", "Play the mix from the cursor", self.playRequested.emit)
        btn("Stop", "Stop", self.stopRequested.emit)
        btn("Mixdown", "Open the mix in the editor", self.mixdownToEditor.emit)
        btn("Export mix...", "Export the mix", self.exportMix.emit)
        lay.addLayout(bar)

        self.view = TimelineView(project)
        self.view.aboutToEdit.connect(self.snapshot)
        self.view.changed.connect(self._changed)
        self.view.selectionChanged.connect(self._load_track)
        self.view.clipActivated.connect(self.clipToEditor.emit)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.view)
        lay.addWidget(scroll, 1)

        strip = QHBoxLayout()
        strip.setContentsMargins(8, 6, 8, 6)
        strip.addWidget(QLabel("Track"))
        self.name = QLineEdit()
        self.name.setMaximumWidth(180)
        self.name.editingFinished.connect(lambda: self._set_track("name", self.name.text()))
        strip.addWidget(self.name)
        self.color = QPushButton("Colour")
        self.color.clicked.connect(self._pick_color)
        strip.addWidget(self.color)
        strip.addWidget(QLabel("Volume"))
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(-48, 12)
        self.vol.setMaximumWidth(160)
        self.vol.valueChanged.connect(lambda v: self._set_track("volume_db", float(v)))
        strip.addWidget(self.vol)
        strip.addWidget(QLabel("Pan"))
        self.pan = QSlider(Qt.Orientation.Horizontal)
        self.pan.setRange(-100, 100)
        self.pan.setMaximumWidth(120)
        self.pan.valueChanged.connect(lambda v: self._set_track("pan", v / 100))
        strip.addWidget(self.pan)
        strip.addWidget(QLabel("Clip gain"))
        self.clip_gain = QDoubleSpinBox()
        self.clip_gain.setRange(-48, 24)
        self.clip_gain.setSuffix(" dB")
        self.clip_gain.valueChanged.connect(self._set_clip_gain)
        strip.addWidget(self.clip_gain)
        self.remove_track_btn = QPushButton("Remove track")
        self.remove_track_btn.clicked.connect(self.remove_track)
        strip.addWidget(self.remove_track_btn)
        strip.addStretch(1)
        self.pos = QLabel("1.1.000")
        self.pos.setProperty("role", "time")
        self.view.cursorMoved.connect(lambda f: self.pos.setText(self.project.bars_beats(f)))
        strip.addWidget(self.pos)
        lay.addLayout(strip)
        self._loading = False
        self.set_project(project)

    # ----- project -----
    def set_project(self, project: Project) -> None:
        self.project = project
        self._undo.clear()
        self._redo.clear()
        self.bpm.blockSignals(True)
        self.bpm.setValue(project.bpm)
        self.bpm.blockSignals(False)
        self.view.set_project(project)
        self.view.update_height()
        self._load_track()

    def set_tokens(self, tokens: dict[str, str]) -> None:
        self.view.tokens = tokens
        self.view.update()

    def current_track(self) -> Track | None:
        i = self.view.selected_track
        return self.project.tracks[i] if 0 <= i < len(self.project.tracks) else None

    def _load_track(self) -> None:
        t = self.current_track()
        self._loading = True
        for w in (self.name, self.vol, self.pan, self.color, self.remove_track_btn):
            w.setEnabled(t is not None)
        if t:
            self.name.setText(t.name)
            self.vol.setValue(int(t.volume_db))
            self.pan.setValue(int(t.pan * 100))
        found = self.project.find_clip(self.view.selected_clip) if self.view.selected_clip else None
        self.clip_gain.setEnabled(found is not None)
        if found:
            self.clip_gain.setValue(found[1].gain_db)
        self._loading = False

    def _set_track(self, key: str, value: object) -> None:
        t = self.current_track()
        if t is None or self._loading:
            return
        self.snapshot()
        setattr(t, key, value)
        self._changed()

    def _set_clip_gain(self, v: float) -> None:
        if self._loading or not self.view.selected_clip:
            return
        found = self.project.find_clip(self.view.selected_clip)
        if found:
            self.snapshot()
            found[1].gain_db = v
            self._changed()

    def _pick_color(self) -> None:
        t = self.current_track()
        if t:
            from PySide6.QtGui import QColor

            c = QColorDialog.getColor(QColor(t.color), self, "Track colour")
            if c.isValid():
                self._set_track("color", c.name())

    def _snap(self, on: bool) -> None:
        self.view.snap = on

    def _bpm(self, v: float) -> None:
        self.project.bpm = v
        self.view.update()

    # ----- edits -----
    def snapshot(self) -> None:
        self._undo.append(json.dumps([t.to_json() for t in self.project.tracks]))
        del self._undo[:-100]
        self._redo.clear()

    def _restore(self, state: str) -> None:
        self.project.tracks = [Track.from_json(d) for d in json.loads(state)]
        self.view.selected_clip = None
        self.view.update_height()
        self.view.update()
        self._load_track()
        self.edited.emit()

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(json.dumps([t.to_json() for t in self.project.tracks]))
        self._restore(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(json.dumps([t.to_json() for t in self.project.tracks]))
        self._restore(self._redo.pop())
        return True

    def _changed(self) -> None:
        self.view.update_height()
        self.view.update()
        self._load_track()
        self.edited.emit()

    def add_track(self) -> None:
        self.snapshot()
        self.project.add_track()
        self.view.selected_track = len(self.project.tracks) - 1
        self._changed()

    def remove_track(self) -> None:
        t = self.current_track()
        if t:
            self.snapshot()
            self.project.tracks.remove(t)
            self.view.selected_track = max(0, self.view.selected_track - 1)
            self._changed()

    def split_at_cursor(self) -> None:
        if self.view.selected_clip:
            self.snapshot()
            if self.project.split_clip(self.view.selected_clip, self.view.cursor) is None:
                self._undo.pop()
            self._changed()

    def delete_clip(self) -> None:
        if self.view.selected_clip:
            self.snapshot()
            self.project.delete_clip(self.view.selected_clip)
            self.view.selected_clip = None
            self._changed()
