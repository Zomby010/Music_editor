"""Transport bar: play controls, time readouts, speed preview and level meters."""

from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QAction, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from music_editor.ui.widgets.waveform import qcolor


class LevelMeter(QWidget):
    """Two horizontal bars (L and R). Green, then orange from -12 dB, red from -3 dB, clip light at 0 dB."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tokens: dict[str, str] = {}
        self.peak = (0.0, 0.0)
        self.rms = (0.0, 0.0)
        self.clipped = False
        self.setMinimumWidth(120)
        self.setFixedHeight(18)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip("Output level (peak bright, RMS solid). Click to reset the clip light.")

    def set_levels(self, peak: tuple[float, float], rms: tuple[float, float]) -> None:
        self.peak, self.rms = peak, rms
        if max(peak) >= 1.0:
            self.clipped = True
        self.update()

    def mousePressEvent(self, _event: object) -> None:  # noqa: N802
        self.clipped = False
        self.update()

    @staticmethod
    def _pos(lin: float) -> float:
        if lin <= 0:
            return 0.0
        db = 20 * math.log10(lin)
        return max(0.0, min(1.0, (db + 60) / 60))

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        t = self.tokens
        w, h = self.width() - 10, self.height()
        bar_h = (h - 3) / 2
        p.fillRect(self.rect(), qcolor(t.get("surface_alt", "#22262e")))
        for i in range(2):
            y = 1 + i * (bar_h + 1)
            pk, rm = self._pos(self.peak[i]), self._pos(self.rms[i])
            for frac, alpha in ((pk, 110), (rm, 255)):
                for lo, hi, name in (
                    (0, 0.8, "meter_low"),
                    (0.8, 0.95, "meter_mid"),
                    (0.95, 1.0, "meter_high"),
                ):
                    if frac > lo:
                        c = qcolor(t.get(name, "#3ddc97"))
                        c.setAlpha(alpha)
                        p.fillRect(QRectF(lo * w, y, (min(frac, hi) - lo) * w, bar_h), c)
        clip = qcolor(t.get("meter_high" if self.clipped else "border", "#323844"))
        p.fillRect(QRectF(w + 2, 1, 7, h - 2), clip)


class TransportBar(QFrame):
    speedChanged = Signal(float)

    def __init__(self, actions: dict[str, QAction], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TransportBar")
        self._outer = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._outer.setContentsMargins(8, 4, 8, 4)
        self._outer.setSpacing(8)

        self.controls = QWidget()
        cl = QHBoxLayout(self.controls)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(4)
        for key in ("to_start", "play", "stop", "loop"):
            btn = QToolButton()
            btn.setDefaultAction(actions[key])
            btn.setProperty("role", "transport")
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            cl.addWidget(btn)

        self.time_label = QLabel("00:00.000")
        self.time_label.setProperty("role", "time")
        self.time_label.setToolTip("Playhead / cursor position")
        cl.addWidget(self.time_label)
        cl.addSpacing(8)
        self.bpm_label = QLabel("--- BPM")
        self.bpm_label.setProperty("role", "time")
        self.bpm_label.setToolTip("Tempo (Ctrl+B to detect, T to tap)")
        self.key_label = QLabel("")
        self.key_label.setProperty("role", "muted")
        self.key_label.setToolTip("Musical key")
        cl.addWidget(self.bpm_label)
        for key, text in (("bpm_half", "½"), ("bpm_double", "2×"), ("tap_tempo", "Tap")):
            if key in actions:
                b = QToolButton()
                b.setDefaultAction(actions[key])
                actions[key].setIconText(text)
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
                cl.addWidget(b)
        cl.addWidget(self.key_label)

        self.info = QWidget()
        il = QHBoxLayout(self.info)
        il.setContentsMargins(0, 0, 0, 0)
        il.setSpacing(10)
        self.sel_label = QLabel("Selection: none")
        self.sel_label.setProperty("role", "muted")
        self.fmt_label = QLabel("")
        self.fmt_label.setProperty("role", "muted")
        il.addWidget(self.sel_label)
        il.addWidget(self.fmt_label)

        speed_lbl = QLabel("Speed")
        speed_lbl.setProperty("role", "muted")
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.5, 2.0)
        self.speed.setSingleStep(0.05)
        self.speed.setValue(1.0)
        self.speed.setSuffix("x")
        self.speed.setToolTip("Preview speed. Changes playback only, not the file.")
        self.speed.valueChanged.connect(self.speedChanged.emit)
        il.addWidget(speed_lbl)
        il.addWidget(self.speed)

        self.meter = LevelMeter()
        self.job_label = QLabel("")
        self.job_label.setProperty("role", "muted")
        il.addWidget(self.meter, 1)
        il.addWidget(self.job_label)

        self._outer.addWidget(self.controls)
        self._outer.addWidget(self.info, 1)
        self._two_rows = False

    def set_beat_info(self, info: object | None) -> None:
        bpm = getattr(info, "bpm", None)
        self.bpm_label.setText(f"{bpm:g} BPM" if bpm else "--- BPM")
        self.key_label.setText(str(getattr(info, "key", "") or ""))

    def set_two_rows(self, on: bool) -> None:
        """On narrow windows wrap the bar into two rows so nothing is cut off."""
        if on == self._two_rows:
            return
        self._two_rows = on
        self._outer.setDirection(QBoxLayout.Direction.TopToBottom if on else QBoxLayout.Direction.LeftToRight)
        self.setProperty("compact", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)
