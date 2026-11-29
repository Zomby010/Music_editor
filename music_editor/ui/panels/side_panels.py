"""Smaller dock panels: History, Markers and regions, and the Inspector."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from music_editor.core.document import Document
from music_editor.ui.panels.downloader_panel import parse_time
from music_editor.ui.widgets.waveform import format_time


def _panel() -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    w.setProperty("role", "panel")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(8, 8, 8, 8)
    lay.setSpacing(8)
    return w, lay


class HistoryPanel(QWidget):
    """Every edit as a list. Click a row to jump back to that point."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "panel")
        self.doc: Document | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        self.list = QListWidget()
        self.list.itemClicked.connect(self._jump)
        lay.addWidget(self.list)
        hint = QLabel("Click a step to go back to it. A new edit after going back replaces the later steps.")
        hint.setWordWrap(True)
        hint.setProperty("role", "muted")
        lay.addWidget(hint)

    def set_document(self, doc: Document | None) -> None:
        self.doc = doc
        self.refresh()

    def refresh(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        if self.doc:
            self.list.addItem(QListWidgetItem("Original audio"))
            for step in self.doc.history.steps:
                self.list.addItem(QListWidgetItem(step.label))
            current = self.doc.history.index
            for i in range(self.list.count()):
                item = self.list.item(i)
                if i > current:
                    f = item.font()
                    f.setItalic(True)
                    item.setFont(f)
                    item.setForeground(Qt.GlobalColor.gray)
            self.list.setCurrentRow(current)
        self.list.blockSignals(False)

    def _jump(self, item: QListWidgetItem) -> None:
        if self.doc:
            self.doc.jump_to_history(self.list.row(item))


class MarkersPanel(QWidget):
    """Markers and regions. Double click to jump, rename inline, export regions as files."""

    jumpTo = Signal(int)
    exportRegions = Signal()

    def __init__(self, add_marker: QAction, add_region: QAction, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "panel")
        self.doc: Document | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        row = QHBoxLayout()
        for act in (add_marker, add_region):
            b = QToolButton()
            b.setDefaultAction(act)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            row.addWidget(b)
        row.addStretch(1)
        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setProperty("variant", "ghost")
        self.delete_btn.clicked.connect(self._delete)
        row.addWidget(self.delete_btn)
        lay.addLayout(row)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self._jump)
        self.list.itemChanged.connect(self._renamed)
        lay.addWidget(self.list, 1)
        self.export_btn = QPushButton("Export regions as files...")
        self.export_btn.clicked.connect(self.exportRegions.emit)
        lay.addWidget(self.export_btn)

    def set_document(self, doc: Document | None) -> None:
        self.doc = doc
        self.refresh()

    def refresh(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        if self.doc:
            rate = self.doc.audio.sample_rate
            for i, m in enumerate(self.doc.markers):
                it = QListWidgetItem(m.name)
                it.setToolTip(f"Marker at {format_time(m.frame / rate)}")
                it.setData(Qt.ItemDataRole.UserRole, ("marker", i))
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
                self.list.addItem(it)
            for i, r in enumerate(self.doc.regions):
                it = QListWidgetItem(r.name)
                it.setToolTip(f"{format_time(r.start / rate)} to {format_time(r.end / rate)}")
                it.setData(Qt.ItemDataRole.UserRole, ("region", i))
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
                self.list.addItem(it)
        self.export_btn.setEnabled(bool(self.doc and self.doc.regions))
        self.list.blockSignals(False)

    def _target(self, item: QListWidgetItem) -> tuple[str, int] | None:
        data = item.data(Qt.ItemDataRole.UserRole)
        return tuple(data) if data else None  # type: ignore[return-value]

    def _jump(self, item: QListWidgetItem) -> None:
        t = self._target(item)
        if not self.doc or not t:
            return
        kind, i = t
        if kind == "marker":
            self.jumpTo.emit(self.doc.markers[i].frame)
        else:
            r = self.doc.regions[i]
            self.doc.set_selection(r.start, r.end)
            self.jumpTo.emit(r.start)

    def _renamed(self, item: QListWidgetItem) -> None:
        t = self._target(item)
        if not self.doc or not t:
            return
        kind, i = t
        (self.doc.markers if kind == "marker" else self.doc.regions)[i].name = item.text()
        self.doc.modified = True

    def _delete(self) -> None:
        item = self.list.currentItem()
        t = self._target(item) if item else None
        if not self.doc or not t:
            return
        kind, i = t
        del (self.doc.markers if kind == "marker" else self.doc.regions)[i]
        self.doc.modified = True
        self.doc._notify()


class InspectorPanel(QWidget):
    """File details, editable selection times, and one click edits."""

    def __init__(self, edit_actions: list[QAction], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "panel")
        self.doc: Document | None = None
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner, lay = _panel()
        scroll.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        head = QLabel("File")
        head.setProperty("role", "heading")
        lay.addWidget(head)
        self.file_form = QFormLayout()
        self.name_lbl = QLabel("-")
        self.name_lbl.setWordWrap(True)
        self.format_lbl = QLabel("-")
        self.length_lbl = QLabel("-")
        self.source_lbl = QLabel("-")
        self.source_lbl.setWordWrap(True)
        self.source_lbl.setOpenExternalLinks(True)
        self.source_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        for label, w in (
            ("Name", self.name_lbl),
            ("Format", self.format_lbl),
            ("Length", self.length_lbl),
            ("Source", self.source_lbl),
        ):
            self.file_form.addRow(label, w)
        lay.addLayout(self.file_form)

        head2 = QLabel("Selection")
        head2.setProperty("role", "heading")
        lay.addWidget(head2)
        sel_form = QFormLayout()
        self.start_edit = QLineEdit()
        self.end_edit = QLineEdit()
        self.len_lbl = QLabel("-")
        for e in (self.start_edit, self.end_edit):
            e.setMinimumWidth(80)
            e.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            e.setPlaceholderText("m:ss.mmm")
            e.editingFinished.connect(self._apply_times)
        sel_form.addRow("Start", self.start_edit)
        sel_form.addRow("End", self.end_edit)
        sel_form.addRow("Length", self.len_lbl)
        lay.addLayout(sel_form)

        head3 = QLabel("Quick edits")
        head3.setProperty("role", "heading")
        lay.addWidget(head3)
        grid = QGridLayout()
        grid.setSpacing(4)
        for i, act in enumerate(edit_actions):
            b = QToolButton()
            b.setDefaultAction(act)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            b.setMinimumWidth(60)
            grid.addWidget(b, i // 2, i % 2)
        lay.addLayout(grid)
        lay.addStretch(1)

    def set_document(self, doc: Document | None) -> None:
        self.doc = doc
        self.refresh()

    def refresh(self) -> None:
        d = self.doc
        if not d:
            for lbl in (self.name_lbl, self.format_lbl, self.length_lbl, self.source_lbl, self.len_lbl):
                lbl.setText("-")
            return
        a = d.audio
        self.name_lbl.setText(d.name + (" •" if d.modified else ""))
        ch = {1: "mono", 2: "stereo"}.get(a.channels, f"{a.channels} ch")
        self.format_lbl.setText(f"{a.sample_rate / 1000:g} kHz, {ch}")
        self.length_lbl.setText(format_time(a.duration))
        if d.source.url:
            self.source_lbl.setText(f'<a href="{d.source.url}">{d.source.uploader or d.source.url}</a>')
        else:
            self.source_lbl.setText(str(d.path.parent) if d.path else "-")
        sel = d.selection
        if not self.start_edit.hasFocus():
            self.start_edit.setText(format_time(sel.start / a.sample_rate) if not sel.empty else "")
        if not self.end_edit.hasFocus():
            self.end_edit.setText(format_time(sel.end / a.sample_rate) if not sel.empty else "")
        self.len_lbl.setText(format_time((sel.end - sel.start) / a.sample_rate) if not sel.empty else "-")

    def _apply_times(self) -> None:
        if not self.doc:
            return
        try:
            s = parse_time(self.start_edit.text())
            e = parse_time(self.end_edit.text())
        except ValueError:
            self.refresh()
            return
        if s is None or e is None:
            return
        rate = self.doc.audio.sample_rate
        self.doc.set_selection(int(s * rate), int(e * rate))
