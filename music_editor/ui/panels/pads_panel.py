"""Pad sampler screen: 4x4 pads in 4 banks, a pad editor, kits and MIDI."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QMimeData, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QKeyEvent, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from music_editor.core.sampler import BANKS, PAD_KEYS, PADS_PER_BANK, Kit, PadMode
from music_editor.ui.widgets.waveform import qcolor

BANK_NAMES = "ABCD"


class PadButton(QWidget):
    pressed = Signal(int)
    released = Signal(int)
    fileDropped = Signal(int, str)
    selected = Signal(int)

    def __init__(self, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = index
        self.slot = index
        self.name = ""
        self.has_audio = False
        self.lit = 0.0
        self.current = False
        self.tokens: dict[str, str] = {}
        self.setAcceptDrops(True)
        self.setMinimumSize(56, 48)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setToolTip("Click to play. Drop an audio file here to load it. Right click to edit.")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def flash(self) -> None:
        self.lit = 1.0
        self.update()

    def mousePressEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        self.selected.emit(self.slot)
        if e.button() == Qt.MouseButton.LeftButton:
            self.pressed.emit(self.slot)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.released.emit(self.slot)

    def dragEnterEvent(self, e: QDragEnterEvent) -> None:  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e: QDropEvent) -> None:  # noqa: N802
        md: QMimeData = e.mimeData()
        urls = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        if urls:
            self.fileDropped.emit(self.slot, urls[0])

    def paintEvent(self, _e: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self.tokens
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        base = qcolor(t.get("surface_alt", "#22262e"))
        if self.has_audio:
            base = qcolor(t.get("accent_soft", t.get("surface_alt", "#2b2f3a")))
        if self.lit > 0:
            hot = qcolor(t.get("accent", "#7c5cff"))
            base.setRed(int(base.red() + (hot.red() - base.red()) * self.lit))
            base.setGreen(int(base.green() + (hot.green() - base.green()) * self.lit))
            base.setBlue(int(base.blue() + (hot.blue() - base.blue()) * self.lit))
        p.setBrush(base)
        border = qcolor(t.get("accent" if self.current else "border", "#323844"))
        p.setPen(border)
        p.drawRoundedRect(r, 8, 8)
        p.setPen(qcolor(t.get("text_muted", "#9aa3b2")))
        key = PAD_KEYS[self.index]
        p.drawText(r.adjusted(6, 4, -6, -4), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight, key)
        p.setPen(qcolor(t.get("text", "#e6e8ec")))
        name = self.name or ("" if self.has_audio else "empty")
        p.drawText(
            r.adjusted(6, 4, -6, -6), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, name[:14]
        )
        p.end()


class PadsPanel(QWidget):
    padPressed = Signal(int)  # slot
    padReleased = Signal(int)
    loadFile = Signal(int, str)
    loadFromEditor = Signal(int)
    saveKit = Signal()
    loadKit = Signal()
    clearPad = Signal(int)
    padChanged = Signal(int)
    midiPortChosen = Signal(str)

    def __init__(self, kit: Kit, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kit = kit
        self.bank = 0
        self.current = 0
        self.tokens: dict[str, str] = {}
        self._held: set[int] = set()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)

        left = QVBoxLayout()
        banks = QHBoxLayout()
        self.bank_group = QButtonGroup(self)
        for b in range(BANKS):
            btn = QPushButton(f"Bank {BANK_NAMES[b]}")
            btn.setCheckable(True)
            btn.setChecked(b == 0)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.bank_group.addButton(btn, b)
            banks.addWidget(btn)
        self.bank_group.idClicked.connect(self.set_bank)
        left.addLayout(banks)
        grid = QGridLayout()
        grid.setSpacing(6)
        self.buttons: list[PadButton] = []
        for i in range(PADS_PER_BANK):
            pb = PadButton(i)
            pb.pressed.connect(self._press)
            pb.released.connect(self._release)
            pb.selected.connect(self.select_pad)
            pb.fileDropped.connect(lambda slot, path: self.loadFile.emit(slot, path))
            grid.addWidget(pb, i // 4, i % 4)
            self.buttons.append(pb)
        left.addLayout(grid, 1)
        hint = QLabel("Keys: 1 2 3 4 / Q W E R / A S D F / Z X C V (click here first)")
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        left.addWidget(hint)
        lay.addLayout(left, 3)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(260)
        side = QWidget()
        side.setProperty("role", "panel")
        scroll.setWidget(side)
        form_lay = QVBoxLayout(side)
        form_lay.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel("Pad 1")
        self.title.setProperty("role", "heading")
        form_lay.addWidget(self.title)
        row = QGridLayout()
        self.load_btn = QPushButton("Load file...")
        self.load_btn.clicked.connect(lambda: self.loadFile.emit(self.current, ""))
        self.from_editor_btn = QPushButton("From editor")
        self.from_editor_btn.setToolTip("Use the selection (or the whole file) in the editor")
        self.from_editor_btn.clicked.connect(lambda: self.loadFromEditor.emit(self.current))
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(lambda: self.clearPad.emit(self.current))
        row.addWidget(self.load_btn, 0, 0)
        row.addWidget(self.from_editor_btn, 0, 1)
        row.addWidget(self.clear_btn, 1, 0)
        form_lay.addLayout(row)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.editingFinished.connect(lambda: self._set("name", self.name.text()))
        form.addRow("Name", self.name)
        self.ctrls: dict[str, QDoubleSpinBox] = {}
        for key, label, lo, hi, step, suffix in (
            ("volume_db", "Volume", -48, 12, 0.5, " dB"),
            ("pan", "Pan", -1, 1, 0.05, ""),
            ("pitch", "Pitch", -24, 24, 1, " st"),
            ("cents", "Fine", -100, 100, 1, " ct"),
            ("start", "Start", 0, 1, 0.01, ""),
            ("end", "End", 0, 1, 0.01, ""),
            ("attack", "Attack", 0, 2, 0.005, " s"),
            ("decay", "Decay", 0, 2, 0.01, " s"),
            ("sustain", "Sustain", 0, 1, 0.05, ""),
            ("release", "Release", 0, 4, 0.01, " s"),
            ("cutoff", "Filter", 40, 20000, 50, " Hz"),
            ("resonance", "Resonance", 0, 1, 0.05, ""),
        ):
            box = QDoubleSpinBox()
            box.setRange(lo, hi)
            box.setSingleStep(step)
            box.setDecimals(3 if step < 0.01 else 2 if step < 1 else 0)
            box.setSuffix(suffix)
            box.valueChanged.connect(lambda v, k=key: self._set(k, v))
            self.ctrls[key] = box
            form.addRow(label, box)
        self.reverse = QCheckBox("Reverse")
        self.reverse.toggled.connect(lambda v: self._set("reverse", v))
        form.addRow("", self.reverse)
        self.mode = QComboBox()
        for m, text in (
            (PadMode.ONE_SHOT, "One shot"),
            (PadMode.HOLD, "Hold"),
            (PadMode.LOOP, "Loop while held"),
        ):
            self.mode.addItem(text, m)
        self.mode.currentIndexChanged.connect(lambda _i: self._set("mode", self.mode.currentData()))
        form.addRow("Play mode", self.mode)
        self.choke = QSpinBox()
        self.choke.setRange(0, 8)
        self.choke.setSpecialValueText("None")
        self.choke.setToolTip("Pads in the same group cut each other off (open hat and closed hat)")
        self.choke.valueChanged.connect(lambda v: self._set("choke", v))
        form.addRow("Choke group", self.choke)
        form_lay.addLayout(form)
        kit_head = QLabel("Kit")
        kit_head.setProperty("role", "heading")
        form_lay.addWidget(kit_head)
        self.kit_name = QLineEdit(kit.name)
        self.kit_name.editingFinished.connect(lambda: setattr(self.kit, "name", self.kit_name.text()))
        form_lay.addWidget(self.kit_name)
        row = QGridLayout()
        save = QPushButton("Save kit...")
        save.clicked.connect(self.saveKit.emit)
        load = QPushButton("Load kit...")
        load.clicked.connect(self.loadKit.emit)
        row.addWidget(save, 0, 0)
        row.addWidget(load, 0, 1)
        form_lay.addLayout(row)
        midi_head = QLabel("MIDI controller")
        midi_head.setProperty("role", "heading")
        form_lay.addWidget(midi_head)
        self.midi = QComboBox()
        self.midi.setToolTip("Notes 36 and up play pads 1 to 16 of the current bank")
        self.midi.activated.connect(lambda _i: self.midiPortChosen.emit(self.midi.currentData() or ""))
        form_lay.addWidget(self.midi)
        self.midi_status = QLabel("")
        self.midi_status.setWordWrap(True)
        self.midi_status.setProperty("role", "muted")
        form_lay.addWidget(self.midi_status)
        form_lay.addStretch(1)
        lay.addWidget(scroll, 2)

        self._fade = QTimer(self)
        self._fade.setInterval(40)
        self._fade.timeout.connect(self._fade_lights)
        self._fade.start()
        self._loading = False
        self.refresh()

    # ----- state -----
    def set_tokens(self, tokens: dict[str, str]) -> None:
        self.tokens = tokens
        for b in self.buttons:
            b.tokens = tokens
            b.update()

    def set_kit(self, kit: Kit) -> None:
        self.kit = kit
        self.kit_name.setText(kit.name)
        self.refresh()

    def set_bank(self, bank: int) -> None:
        self.bank = bank
        self.bank_group.button(bank).setChecked(True)
        self.select_pad(bank * PADS_PER_BANK + self.current % PADS_PER_BANK)

    def refresh(self) -> None:
        for i, b in enumerate(self.buttons):
            slot = self.bank * PADS_PER_BANK + i
            pad = self.kit.pads[slot]
            b.slot = slot
            b.name = pad.name
            b.has_audio = not pad.empty
            b.current = slot == self.current
            b.tokens = self.tokens
            b.update()
        self._load_editor()

    def select_pad(self, slot: int) -> None:
        self.current = slot
        self.refresh()

    def _load_editor(self) -> None:
        pad = self.kit.pads[self.current]
        self._loading = True
        self.title.setText(f"Pad {self.current % 16 + 1} (bank {BANK_NAMES[self.current // 16]})")
        self.name.setText(pad.name)
        for key, box in self.ctrls.items():
            box.setValue(float(getattr(pad, key)))
        self.reverse.setChecked(pad.reverse)
        self.mode.setCurrentIndex(self.mode.findData(pad.mode))
        self.choke.setValue(pad.choke)
        self._loading = False

    def _set(self, key: str, value: object) -> None:
        if self._loading:
            return
        setattr(self.kit.pads[self.current], key, value)
        self.padChanged.emit(self.current)
        if key == "name":
            self.refresh()

    # ----- playing -----
    def _press(self, slot: int) -> None:
        self.buttons[slot % PADS_PER_BANK].flash()
        self.padPressed.emit(slot)

    def _release(self, slot: int) -> None:
        self.padReleased.emit(slot)

    def flash_slot(self, slot: int) -> None:
        if slot // PADS_PER_BANK == self.bank:
            self.buttons[slot % PADS_PER_BANK].flash()

    def _fade_lights(self) -> None:
        for b in self.buttons:
            if b.lit > 0:
                b.lit = max(0.0, b.lit - 0.15)
                b.update()

    def event(self, e: QEvent) -> bool:
        # Pad keys win over the window's one-letter shortcuts (R = record, S = snap...) on this screen.
        if e.type() == QEvent.Type.ShortcutOverride and isinstance(e, QKeyEvent):
            mods = e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
            if mods == Qt.KeyboardModifier.NoModifier and e.text() and e.text().upper() in PAD_KEYS:
                e.accept()
                return True
        return super().event(e)

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802
        idx = PAD_KEYS.find(e.text().upper()) if e.text() else -1
        if (
            idx >= 0
            and not e.isAutoRepeat()
            and not isinstance(self.focusWidget(), (QLineEdit, QDoubleSpinBox, QSpinBox))
        ):
            slot = self.bank * PADS_PER_BANK + idx
            self._held.add(slot)
            self._press(slot)
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e: QKeyEvent) -> None:  # noqa: N802
        idx = PAD_KEYS.find(e.text().upper()) if e.text() else -1
        if idx >= 0 and not e.isAutoRepeat():
            slot = self.bank * PADS_PER_BANK + idx
            if slot in self._held:
                self._held.discard(slot)
                self._release(slot)
            return
        super().keyReleaseEvent(e)

    def set_midi_ports(self, ports: list[str], status: str) -> None:
        self.midi.clear()
        self.midi.addItem("No MIDI input", "")
        for p in ports:
            self.midi.addItem(p, p)
        self.midi_status.setText(status)


def default_kit_dir(base: Path) -> Path:
    return base / "kits"
