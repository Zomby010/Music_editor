"""Step sequencer screen: a grid of steps per pad, patterns A to H, swing and a song chain."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QMouseEvent, QPainter, QPaintEvent, QWheelEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from music_editor.core.sampler import PADS_PER_BANK, Kit
from music_editor.core.sequencer import PATTERN_NAMES, Pattern, Sequencer
from music_editor.ui.widgets.waveform import qcolor

NAME_W = 110
ROW_H = 26


class StepGrid(QWidget):
    """Rows are the 16 pads of the shown bank, columns are steps. Click toggles a step.

    Shift+click adds a soft hit; the mouse wheel over a step changes its velocity.
    """

    changed = Signal()
    rowClicked = Signal(int)  # slot, to audition

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pattern = Pattern()
        self.kit = Kit()
        self.bank = 0
        self.playing_step: int | None = None
        self.tokens: dict[str, str] = {}
        self._paint_value: int | None = None
        self.setMouseTracking(False)
        self.setMinimumHeight(ROW_H * PADS_PER_BANK + 4)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def step_w(self) -> float:
        return max(14.0, (self.width() - NAME_W - 4) / self.pattern.steps)

    def _cell(self, x: float, y: float) -> tuple[int, int] | None:
        row = int(y // ROW_H)
        if not 0 <= row < PADS_PER_BANK:
            return None
        if x < NAME_W:
            return row, -1
        step = int((x - NAME_W) // self.step_w())
        return (row, step) if 0 <= step < self.pattern.steps else None

    def mousePressEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        cell = self._cell(e.position().x(), e.position().y())
        if cell is None:
            return
        row, step = cell
        slot = self.bank * PADS_PER_BANK + row
        if step < 0:
            self.rowClicked.emit(slot)
            return
        r = self.pattern.row(slot)
        soft = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._paint_value = 0 if r[step] else (60 if soft else 100)
        r[step] = self._paint_value
        self.changed.emit()
        self.update()

    def mouseMoveEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        """Drag across steps to paint (or erase) several at once."""
        if self._paint_value is None:
            return
        cell = self._cell(e.position().x(), e.position().y())
        if cell and cell[1] >= 0:
            slot = self.bank * PADS_PER_BANK + cell[0]
            row = self.pattern.row(slot)
            if row[cell[1]] != self._paint_value:
                row[cell[1]] = self._paint_value
                self.changed.emit()
                self.update()

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:  # noqa: N802
        self._paint_value = None

    def wheelEvent(self, e: QWheelEvent) -> None:  # noqa: N802
        cell = self._cell(e.position().x(), e.position().y())
        if not cell or cell[1] < 0:
            e.ignore()
            return
        row = self.pattern.row(self.bank * PADS_PER_BANK + cell[0])
        if row[cell[1]]:
            row[cell[1]] = max(1, min(127, row[cell[1]] + (8 if e.angleDelta().y() > 0 else -8)))
            self.changed.emit()
            self.update()
        e.accept()

    def paintEvent(self, _e: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        t = self.tokens
        p.fillRect(self.rect(), qcolor(t.get("bg", "#121418")))
        sw = self.step_w()
        accent = qcolor(t.get("accent", "#7c5cff"))
        for row in range(PADS_PER_BANK):
            slot = self.bank * PADS_PER_BANK + row
            pad = self.kit.pads[slot]
            y = row * ROW_H
            p.setPen(qcolor(t.get("text" if not pad.empty else "text_muted", "#e6e8ec")))
            p.drawText(
                QRectF(6, y, NAME_W - 10, ROW_H), Qt.AlignmentFlag.AlignVCenter, pad.name or f"Pad {row + 1}"
            )
            vals = self.pattern.rows.get(slot, [])
            for step in range(self.pattern.steps):
                x = NAME_W + step * sw
                cell = QRectF(x + 1, y + 2, sw - 2, ROW_H - 4)
                beat = step // 4 % 2 == 0
                bg = qcolor(t.get("surface_alt" if beat else "surface", "#22262e"))
                if self.playing_step == step:
                    bg = qcolor(t.get("border", "#323844"))
                p.fillRect(cell, bg)
                v = vals[step] if step < len(vals) else 0
                if v:
                    c = accent
                    c.setAlpha(int(90 + 165 * v / 127))
                    p.fillRect(cell.adjusted(2, 2, -2, -2), c)
        p.end()


class SequencerPanel(QWidget):
    playRequested = Signal(bool)  # True = whole song chain
    stopRequested = Signal()
    renderToTrack = Signal()
    renderToEditor = Signal(bool)
    audition = Signal(int)
    recordToggled = Signal(bool)
    changed = Signal()

    def __init__(self, seq: Sequencer, kit: Kit, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.seq = seq
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        top = QHBoxLayout()
        self.pattern_group = QButtonGroup(self)
        for i, name in enumerate(PATTERN_NAMES):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setFixedWidth(34)
            b.setToolTip(f"Pattern {name}")
            self.pattern_group.addButton(b, i)
            top.addWidget(b)
        self.pattern_group.idClicked.connect(lambda i: self.show_pattern(PATTERN_NAMES[i]))
        top.addSpacing(8)
        self.steps = QComboBox()
        self.steps.addItem("16 steps", 16)
        self.steps.addItem("32 steps", 32)
        self.steps.currentIndexChanged.connect(self._steps_changed)
        top.addWidget(self.steps)
        self.bank = QComboBox()
        for b in "ABCD":
            self.bank.addItem(f"Bank {b}")
        self.bank.currentIndexChanged.connect(self._bank_changed)
        top.addWidget(self.bank)
        top.addStretch(1)
        lay.addLayout(top)

        ctl = QGridLayout()
        ctl.addWidget(QLabel("BPM"), 0, 0)
        self.bpm = QDoubleSpinBox()
        self.bpm.setRange(40, 300)
        self.bpm.setDecimals(1)
        self.bpm.setValue(seq.bpm)
        self.bpm.valueChanged.connect(self._bpm_changed)
        ctl.addWidget(self.bpm, 0, 1)
        ctl.addWidget(QLabel("Swing"), 0, 2)
        self.swing = QSlider(Qt.Orientation.Horizontal)
        self.swing.setRange(0, 75)
        self.swing.setValue(int(seq.swing * 100))
        self.swing.setToolTip("Delays every second 16th note for a shuffled groove")
        self.swing.valueChanged.connect(self._swing_changed)
        ctl.addWidget(self.swing, 0, 3)
        ctl.addWidget(QLabel("Song"), 1, 0)
        self.song = QLineEdit(" ".join(seq.song))
        self.song.setPlaceholderText("A A B A")
        self.song.setToolTip("Pattern letters in the order to play them")
        self.song.editingFinished.connect(self._song_changed)
        ctl.addWidget(self.song, 1, 1, 1, 3)
        ctl.setColumnStretch(3, 1)
        lay.addLayout(ctl)

        self.grid = StepGrid()
        self.grid.kit = kit
        self.grid.changed.connect(self.changed.emit)
        self.grid.rowClicked.connect(self.audition.emit)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.grid)
        lay.addWidget(scroll, 1)
        tip = QLabel(
            "Click steps to add hits, drag to paint, Shift+click for a soft hit, "
            "scroll on a hit to change its velocity."
        )
        tip.setWordWrap(True)
        tip.setProperty("role", "muted")
        lay.addWidget(tip)

        bottom = QGridLayout()
        self.play_btn = QPushButton("Play pattern")
        self.play_btn.setProperty("variant", "primary")
        self.play_btn.clicked.connect(lambda: self.playRequested.emit(False))
        self.song_btn = QPushButton("Play song")
        self.song_btn.clicked.connect(lambda: self.playRequested.emit(True))
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.stopRequested.emit)
        self.rec_btn = QPushButton("Record pads")
        self.rec_btn.setCheckable(True)
        self.rec_btn.setToolTip("While the pattern plays, pads you hit are written to the nearest step")
        self.rec_btn.toggled.connect(self.recordToggled.emit)
        self.clear_btn = QPushButton("Clear pattern")
        self.clear_btn.clicked.connect(self._clear)
        self.track_btn = QPushButton("Render to track")
        self.track_btn.setToolTip("Turn the song into audio on a new timeline track")
        self.track_btn.clicked.connect(self.renderToTrack.emit)
        self.editor_btn = QPushButton("Open in editor")
        self.editor_btn.clicked.connect(lambda: self.renderToEditor.emit(True))
        for i, b in enumerate(
            (
                self.play_btn,
                self.song_btn,
                self.stop_btn,
                self.rec_btn,
                self.clear_btn,
                self.track_btn,
                self.editor_btn,
            )
        ):
            bottom.addWidget(b, i // 4, i % 4)
        lay.addLayout(bottom)
        self.show_pattern("A")

    @property
    def pattern(self) -> Pattern:
        return self.grid.pattern

    def set_tokens(self, tokens: dict[str, str]) -> None:
        self.grid.tokens = tokens
        self.grid.update()

    def set_data(self, seq: Sequencer, kit: Kit) -> None:
        self.seq = seq
        self.grid.kit = kit
        self.bpm.setValue(seq.bpm)
        self.swing.setValue(int(seq.swing * 100))
        self.song.setText(" ".join(seq.song))
        self.show_pattern(self.grid.pattern.name)

    def show_pattern(self, name: str) -> None:
        self.grid.pattern = self.seq.patterns[name]
        self.pattern_group.button(PATTERN_NAMES.index(name)).setChecked(True)
        self.steps.blockSignals(True)
        self.steps.setCurrentIndex(self.steps.findData(self.grid.pattern.steps))
        self.steps.blockSignals(False)
        self.grid.update()

    def refresh(self) -> None:
        self.grid.update()

    def set_playing_step(self, step: int | None) -> None:
        if step != self.grid.playing_step:
            self.grid.playing_step = step
            self.grid.update()

    def _steps_changed(self) -> None:
        self.grid.pattern.set_steps(int(self.steps.currentData()))
        self.grid.update()
        self.changed.emit()

    def _bank_changed(self, i: int) -> None:
        self.grid.bank = i
        self.grid.update()

    def _bpm_changed(self, v: float) -> None:
        self.seq.bpm = v
        self.changed.emit()

    def _swing_changed(self, v: int) -> None:
        self.seq.swing = v / 100
        self.changed.emit()

    def _song_changed(self) -> None:
        names = [c for c in self.song.text().upper() if c in PATTERN_NAMES]
        self.seq.song = names or [self.grid.pattern.name]
        self.song.setText(" ".join(self.seq.song))
        self.changed.emit()

    def _clear(self) -> None:
        self.grid.pattern.clear()
        self.grid.update()
        self.changed.emit()
