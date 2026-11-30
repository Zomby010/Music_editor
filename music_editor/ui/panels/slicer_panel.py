"""Slicer: cut a loop into slices, and find the best one-shot drum hits to keep as a kit."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from music_editor.core.slicer import Hit, SliceMode


class SlicerPanel(QWidget):
    detectRequested = Signal(object, float, int, int, float)  # mode, sensitivity, division, parts, bpm
    clearRequested = Signal()
    previewSlice = Signal(int)
    slicesToPads = Signal()
    exportSlices = Signal()
    findHits = Signal(int, int)  # groups, per group
    previewHit = Signal(object)  # Hit
    exportKit = Signal(object)  # list[Hit]
    hitsToPads = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "panel")
        self.hits: list[Hit] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        body.setProperty("role", "panel")
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 8, 8, 8)

        head = QLabel("Slice a loop")
        head.setProperty("role", "heading")
        lay.addWidget(head)
        form = QFormLayout()
        self.mode = QComboBox()
        for m, label in (
            (SliceMode.TRANSIENTS, "Hits (transients)"),
            (SliceMode.GRID, "Beat grid"),
            (SliceMode.EQUAL, "Equal parts"),
        ):
            self.mode.addItem(label, m)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        form.addRow("Cut by", self.mode)
        self.sens = QSlider(Qt.Orientation.Horizontal)
        self.sens.setRange(0, 100)
        self.sens.setValue(50)
        self.sens.setToolTip("Higher finds quieter hits")
        self.sens.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        form.addRow("Sensitivity", self.sens)
        self.division = QComboBox()
        for d, label in ((1, "1/4 notes"), (2, "1/8 notes"), (4, "1/16 notes")):
            self.division.addItem(label, d)
        self.division.setCurrentIndex(1)
        form.addRow("Grid", self.division)
        self.parts = QSpinBox()
        self.parts.setRange(2, 64)
        self.parts.setValue(8)
        form.addRow("Parts", self.parts)
        self.bpm = QDoubleSpinBox()
        self.bpm.setRange(0, 300)
        self.bpm.setDecimals(1)
        self.bpm.setSpecialValueText("Detect")
        self.bpm.setToolTip("Tempo for the beat grid. 'Detect' uses the analysed BPM.")
        form.addRow("BPM", self.bpm)
        lay.addLayout(form)
        row = QGridLayout()
        self.detect_btn = QPushButton("Find slices")
        self.detect_btn.setProperty("variant", "primary")
        self.detect_btn.clicked.connect(self._detect)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.clearRequested.emit)
        row.addWidget(self.detect_btn, 0, 0)
        row.addWidget(self.clear_btn, 0, 1)
        lay.addLayout(row)
        tip = QLabel(
            "Drag slice lines to move them, double click to add one, right click to delete. "
            "Alt+click or double click a slice below to hear it."
        )
        tip.setWordWrap(True)
        tip.setProperty("role", "muted")
        lay.addWidget(tip)
        self.slice_list = QListWidget()
        self.slice_list.setMinimumHeight(90)
        self.slice_list.itemDoubleClicked.connect(lambda it: self.previewSlice.emit(self.slice_list.row(it)))
        lay.addWidget(self.slice_list)
        row = QGridLayout()
        self.to_pads_btn = QPushButton("Send to pads")
        self.to_pads_btn.setToolTip("Put slices on the pads of the current bank")
        self.to_pads_btn.clicked.connect(self.slicesToPads.emit)
        self.export_btn = QPushButton("Export slices...")
        self.export_btn.clicked.connect(self.exportSlices.emit)
        row.addWidget(self.to_pads_btn, 0, 0)
        row.addWidget(self.export_btn, 0, 1)
        lay.addLayout(row)

        head = QLabel("Isolate one-shots")
        head.setProperty("role", "heading")
        lay.addSpacing(8)
        lay.addWidget(head)
        info = QLabel(
            "Works best on a drum stem. Finds every hit, groups similar ones and keeps the loudest."
        )
        info.setWordWrap(True)
        info.setProperty("role", "muted")
        lay.addWidget(info)
        form = QFormLayout()
        self.groups = QSpinBox()
        self.groups.setRange(1, 12)
        self.groups.setValue(4)
        self.groups.setToolTip("How many kinds of sound to look for")
        form.addRow("Kinds", self.groups)
        self.per_group = QSpinBox()
        self.per_group.setRange(1, 8)
        self.per_group.setValue(2)
        form.addRow("Keep per kind", self.per_group)
        lay.addLayout(form)
        self.find_btn = QPushButton("Find one-shots")
        self.find_btn.clicked.connect(lambda: self.findHits.emit(self.groups.value(), self.per_group.value()))
        lay.addWidget(self.find_btn)
        self.hit_list = QListWidget()
        self.hit_list.setMinimumHeight(110)
        self.hit_list.itemDoubleClicked.connect(
            lambda it: self.previewHit.emit(self.hits[self.hit_list.row(it)])
        )
        lay.addWidget(self.hit_list)
        row = QGridLayout()
        self.kit_btn = QPushButton("Export kit...")
        self.kit_btn.clicked.connect(lambda: self.exportKit.emit(self.checked_hits()))
        self.hits_pads_btn = QPushButton("Send to pads")
        self.hits_pads_btn.clicked.connect(lambda: self.hitsToPads.emit(self.checked_hits()))
        row.addWidget(self.kit_btn, 0, 0)
        row.addWidget(self.hits_pads_btn, 0, 1)
        lay.addLayout(row)
        lay.addStretch(1)
        self._mode_changed()
        self.set_slices([], 48_000)
        self.set_hits([])

    def _mode_changed(self) -> None:
        mode = self.mode.currentData()
        self.sens.setEnabled(mode is SliceMode.TRANSIENTS)
        self.division.setEnabled(mode is SliceMode.GRID)
        self.bpm.setEnabled(mode is SliceMode.GRID)
        self.parts.setEnabled(mode is SliceMode.EQUAL)

    def _detect(self) -> None:
        self.detectRequested.emit(
            self.mode.currentData(),
            self.sens.value() / 100,
            int(self.division.currentData()),
            self.parts.value(),
            self.bpm.value(),
        )

    def set_slices(self, points: list[int], rate: int, total: int = 0) -> None:
        self.slice_list.clear()
        bounds = [*points, total]
        for i, (s, e) in enumerate(zip(bounds[:-1], bounds[1:], strict=False)):
            self.slice_list.addItem(f"Slice {i + 1}   {s / rate:.3f}s   ({(e - s) / rate * 1000:.0f} ms)")
        has = bool(points)
        for b in (self.to_pads_btn, self.export_btn, self.clear_btn):
            b.setEnabled(has)

    def set_hits(self, hits: list[Hit]) -> None:
        self.hits = hits
        self.hit_list.clear()
        for h in hits:
            item = QListWidgetItem(f"{h.label}   {h.audio.duration * 1000:.0f} ms   peak {h.peak:.2f}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setToolTip("Double click to hear it. Untick to leave it out.")
            self.hit_list.addItem(item)
        for b in (self.kit_btn, self.hits_pads_btn):
            b.setEnabled(bool(hits))

    def checked_hits(self) -> list[Hit]:
        return [
            h for i, h in enumerate(self.hits) if self.hit_list.item(i).checkState() == Qt.CheckState.Checked
        ]
