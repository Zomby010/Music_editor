"""Dialogs for making sounds: generators, recording, pitch and speed, noise reduction."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from music_editor.core import generators as gen
from music_editor.core.audio_buffer import AudioBuffer
from music_editor.services import recorder


def _spin(
    lo: float, hi: float, value: float, suffix: str = "", decimals: int = 2, step: float = 0.1
) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(decimals)
    s.setSingleStep(step)
    s.setValue(value)
    if suffix:
        s.setSuffix(suffix)
    return s


class GeneratorDialog(QDialog):
    """Make a tone, noise, 808 kick, sub bass, riser, impact, whoosh or silence."""

    preview = Signal(object)

    KINDS = (
        ("tone", "Tone"),
        ("noise", "Noise"),
        ("kick", "808 kick"),
        ("sub", "Sub bass"),
        ("riser", "Riser"),
        ("impact", "Impact"),
        ("whoosh", "Whoosh"),
        ("silence", "Silence"),
    )

    def __init__(self, rate: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Generate a sound")
        self.rate = rate
        self.result_buffer: AudioBuffer | None = None
        self.insert = False
        lay = QVBoxLayout(self)
        self.kind = QComboBox()
        for key, label in self.KINDS:
            self.kind.addItem(label, key)
        lay.addWidget(self.kind)
        self.pages = QStackedWidget()
        lay.addWidget(self.pages)
        self.ctrl: dict[str, dict[str, QWidget]] = {}

        def page(key: str, rows: list[tuple[str, str, QWidget]]) -> None:
            w = QWidget()
            f = QFormLayout(w)
            self.ctrl[key] = {}
            for name, label, widget in rows:
                f.addRow(label, widget)
                self.ctrl[key][name] = widget
            self.pages.addWidget(w)

        wave = QComboBox()
        for wv in gen.Wave:
            wave.addItem(wv.value.title(), wv)
        page(
            "tone",
            [
                ("wave", "Wave", wave),
                ("freq", "Frequency", _spin(20, 20000, 440, " Hz", 1, 10)),
                ("seconds", "Length", _spin(0.05, 60, 2, " s")),
            ],
        )
        color = QComboBox()
        for c in gen.NoiseColor:
            color.addItem(c.value.title(), c)
        page("noise", [("color", "Colour", color), ("seconds", "Length", _spin(0.05, 60, 2, " s"))])
        page(
            "kick",
            [
                ("freq", "Pitch", _spin(25, 120, 50, " Hz", 1, 1)),
                ("start", "Start pitch", _spin(60, 400, 160, " Hz", 0, 5)),
                ("decay", "Length", _spin(0.1, 4, 0.9, " s")),
                ("drive", "Drive", _spin(0, 1, 0.2)),
                ("click", "Click", _spin(0, 1, 0.3)),
            ],
        )
        note = QComboBox()
        for n in ("C1", "D1", "E1", "F1", "G1", "A1", "B1", "C2", "D2", "E2", "F2", "G2", "A2"):
            note.addItem(n)
        note.setCurrentText("A1")
        page(
            "sub",
            [
                ("note", "Note", note),
                ("seconds", "Length", _spin(0.1, 8, 1, " s")),
                ("glide", "Glide from", _spin(0, 200, 0, " Hz", 0, 5)),
            ],
        )
        page(
            "riser",
            [
                ("seconds", "Length", _spin(0.5, 30, 4, " s")),
                ("start", "Start", _spin(40, 2000, 200, " Hz", 0, 10)),
                ("end", "End", _spin(200, 16000, 4000, " Hz", 0, 100)),
                ("noise", "Noise", _spin(0, 1, 0.5)),
            ],
        )
        page("impact", [("seconds", "Length", _spin(0.3, 8, 2.5, " s"))])
        page("whoosh", [("seconds", "Length", _spin(0.2, 8, 1.5, " s"))])
        page("silence", [("seconds", "Length", _spin(0.01, 600, 1, " s"))])
        self.kind.currentIndexChanged.connect(self.pages.setCurrentIndex)
        row = QHBoxLayout()
        prev = QPushButton("Preview")
        prev.clicked.connect(lambda: self.preview.emit(self.build()))
        row.addWidget(prev)
        row.addStretch(1)
        lay.addLayout(row)
        box = QDialogButtonBox()
        self.open_btn = box.addButton("Open as new file", QDialogButtonBox.ButtonRole.AcceptRole)
        self.insert_btn = box.addButton("Insert at cursor", QDialogButtonBox.ButtonRole.AcceptRole)
        box.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.open_btn.clicked.connect(lambda: self._done(False))
        self.insert_btn.clicked.connect(lambda: self._done(True))
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def set_can_insert(self, on: bool) -> None:
        self.insert_btn.setEnabled(on)

    def _v(self, key: str, name: str) -> float:
        w = self.ctrl[key][name]
        assert isinstance(w, QDoubleSpinBox)
        return float(w.value())

    def build(self) -> AudioBuffer:
        key = str(self.kind.currentData())
        r = self.rate
        if key == "tone":
            w = self.ctrl[key]["wave"]
            assert isinstance(w, QComboBox)
            return gen.tone(w.currentData(), self._v(key, "freq"), self._v(key, "seconds"), rate=r)
        if key == "noise":
            c = self.ctrl[key]["color"]
            assert isinstance(c, QComboBox)
            return gen.noise(self._v(key, "seconds"), c.currentData(), rate=r)
        if key == "kick":
            return gen.kick_808(
                self._v(key, "freq"),
                self._v(key, "start"),
                decay=self._v(key, "decay"),
                drive=self._v(key, "drive"),
                click=self._v(key, "click"),
                rate=r,
            )
        if key == "sub":
            n = self.ctrl[key]["note"]
            assert isinstance(n, QComboBox)
            return gen.sub_bass(
                gen.note_to_hz(n.currentText()), self._v(key, "seconds"), self._v(key, "glide"), rate=r
            )
        if key == "riser":
            return gen.riser(
                self._v(key, "seconds"),
                self._v(key, "start"),
                self._v(key, "end"),
                self._v(key, "noise"),
                rate=r,
            )
        if key == "impact":
            return gen.impact(self._v(key, "seconds"), rate=r)
        if key == "whoosh":
            return gen.whoosh(self._v(key, "seconds"), rate=r)
        return gen.silence(self._v(key, "seconds"), rate=r)

    def _done(self, insert: bool) -> None:
        self.insert = insert
        self.result_buffer = self.build()
        self.accept()


class RecordDialog(QDialog):
    """Record from an input with a level meter, optional count in, monitoring and punch in."""

    def __init__(
        self,
        rate: int,
        bpm: float,
        can_punch: bool,
        play_clicks: Callable[[AudioBuffer], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Record")
        self.rate = rate
        self.play_clicks = play_clicks
        self.result_buffer: AudioBuffer | None = None
        self.rec: recorder.Recorder | None = None
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.device = QComboBox()
        devices = recorder.input_devices()
        self.device.addItem("Default input", None)
        for i, name in devices:
            self.device.addItem(name, i)
        form.addRow("Input", self.device)
        self.count_in = QSpinBox()
        self.count_in.setRange(0, 4)
        self.count_in.setValue(1)
        self.count_in.setSuffix(" bar(s)")
        self.count_in.setSpecialValueText("No count in")
        form.addRow("Count in", self.count_in)
        self.bpm = _spin(40, 300, bpm, " BPM", 1, 1)
        form.addRow("Tempo", self.bpm)
        self.monitor = QCheckBox("Hear the input while recording")
        form.addRow("Monitoring", self.monitor)
        self.punch = QCheckBox("Replace the selection (punch in)")
        self.punch.setEnabled(can_punch)
        self.punch.setChecked(can_punch)
        form.addRow("Punch in", self.punch)
        lay.addLayout(form)
        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        lay.addWidget(QLabel("Input level"))
        lay.addWidget(self.meter)
        self.status = QLabel(
            "" if devices else "No input device was found. Plug in a microphone and reopen this."
        )
        self.status.setWordWrap(True)
        self.status.setProperty("role", "muted")
        lay.addWidget(self.status)
        row = QHBoxLayout()
        self.rec_btn = QPushButton("● Record")
        self.rec_btn.setProperty("variant", "primary")
        self.rec_btn.clicked.connect(self.toggle)
        row.addWidget(self.rec_btn)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        lay.addLayout(row)
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self._tick)
        self.elapsed = 0.0

    def toggle(self) -> None:
        if self.rec and self.rec.recording:
            self.result_buffer = self.rec.stop()
            self.timer.stop()
            self.accept()
            return
        self.rec = recorder.Recorder(self.rate, 2, self.device.currentData())
        self.rec.monitor = self.monitor.isChecked()
        beats = self.count_in.value() * 4
        skip = 0
        if beats:
            clicks = recorder.click_track(self.bpm.value(), beats, self.rate)
            skip = clicks.frames
            self.play_clicks(clicks)
        if not self.rec.start(skip):
            self.status.setText(self.rec.error or "Couldn't start recording.")
            return
        self.rec_btn.setText("■ Stop")
        self.status.setText("Counting in..." if beats else "Recording...")
        self.elapsed = 0.0
        self.timer.start()

    def _tick(self) -> None:
        if self.rec:
            self.meter.setValue(int(min(1.0, self.rec.level) * 100))
            self.elapsed += 0.05
            if self.rec._skip <= 0:  # noqa: SLF001 - read only
                self.status.setText(f"Recording... {self.elapsed:.1f}s")

    def reject(self) -> None:
        if self.rec and self.rec.recording:
            self.rec.stop()
        super().reject()


class PitchSpeedDialog(QDialog):
    MODES = (
        ("tempo", "Change tempo, keep pitch"),
        ("pitch", "Change pitch, keep tempo"),
        ("vinyl", "Both together (vinyl)"),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pitch and speed")
        lay = QFormLayout(self)
        self.mode = QComboBox()
        for k, label in self.MODES:
            self.mode.addItem(label, k)
        lay.addRow("Mode", self.mode)
        self.speed = _spin(0.25, 4, 1.0, "x", 3, 0.01)
        lay.addRow("Speed", self.speed)
        self.semis = _spin(-24, 24, 0, " semitones", 1, 1)
        lay.addRow("Pitch", self.semis)
        self.formants = QCheckBox("Keep voice character (formants)")
        self.formants.setChecked(True)
        lay.addRow("", self.formants)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addRow(box)
        self.mode.currentIndexChanged.connect(self._sync)
        self._sync()

    def _sync(self) -> None:
        m = self.mode.currentData()
        self.speed.setEnabled(m in ("tempo", "vinyl"))
        self.semis.setEnabled(m == "pitch")
        self.formants.setEnabled(m != "vinyl")


class NoiseDialog(QDialog):
    def __init__(self, has_profile: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Reduce noise")
        lay = QFormLayout(self)
        note = QLabel(
            "Using the noise sample you picked."
            if has_profile
            else "Tip: select a part with only the noise and use Audio > Learn noise from selection first. "
            "Without it, the quietest part of the audio is used."
        )
        note.setWordWrap(True)
        lay.addRow(note)
        self.amount = _spin(3, 40, 18, " dB", 0, 1)
        lay.addRow("Reduce by", self.amount)
        self.sens = _spin(0.5, 4, 1.5, "", 2, 0.1)
        self.sens.setToolTip("Higher removes more, but may dull the sound")
        lay.addRow("Strength", self.sens)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addRow(box)


def quietest_part(buf: AudioBuffer, seconds: float = 0.5) -> AudioBuffer:
    """The quietest stretch of audio, used as a noise sample when none was picked."""
    import numpy as np

    n = int(seconds * buf.sample_rate)
    if buf.frames <= n:
        return buf
    hop = n // 2
    energy = [float(np.mean(buf.samples[i : i + n] ** 2)) for i in range(0, buf.frames - n, hop)]
    i = int(np.argmin(energy)) * hop
    return buf.slice(i, i + n)
