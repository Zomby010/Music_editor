"""Stems panel: the parts a split produced, with mute, solo and volume so any mix can be heard at once."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from music_editor.core.audio_buffer import AudioBuffer
from music_editor.services.ai import stem_color_token


@dataclass
class Stem:
    name: str
    audio: AudioBuffer
    mute: bool = False
    solo: bool = False
    volume_db: float = 0.0


def mix_stems(stems: list[Stem]) -> AudioBuffer | None:
    """Sum the audible stems (solo wins over mute), applying each volume."""
    if not stems:
        return None
    soloed = [s for s in stems if s.solo]
    audible = soloed or [s for s in stems if not s.mute]
    first = stems[0].audio
    out = np.zeros_like(first.samples)
    for s in audible:
        n = min(out.shape[0], s.audio.frames)
        out[:n] += s.audio.samples[:n] * np.float32(10 ** (s.volume_db / 20))
    return AudioBuffer(out, first.sample_rate)


class StemRow(QFrame):
    changed = Signal()

    def __init__(self, stem: Stem, color: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.stem = stem
        self.setProperty("role", "card")
        lay = QGridLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setHorizontalSpacing(6)
        swatch = QLabel()
        swatch.setFixedSize(10, 28)
        swatch.setStyleSheet(f"background-color: {color}; border-radius: 3px;")
        name = QLabel(stem.name)
        name.setProperty("role", "heading")
        self.mute = QToolButton()
        self.mute.setText("M")
        self.mute.setCheckable(True)
        self.mute.setProperty("role", "mute")
        self.mute.setToolTip("Mute this stem")
        self.solo = QToolButton()
        self.solo.setText("S")
        self.solo.setCheckable(True)
        self.solo.setProperty("role", "solo")
        self.solo.setToolTip("Solo: hear only soloed stems")
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(-40, 12)
        self.vol.setValue(0)
        self.vol.setToolTip("Volume (dB)")
        self.vol.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.open_btn = QPushButton("Open")
        self.open_btn.setToolTip("Open this stem in the editor")
        self.more = QToolButton()
        self.more.setText("…")
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        lay.addWidget(swatch, 0, 0, 2, 1)
        lay.addWidget(name, 0, 1)
        lay.addWidget(self.mute, 0, 2)
        lay.addWidget(self.solo, 0, 3)
        lay.addWidget(self.vol, 1, 1, 1, 3)
        lay.addWidget(self.open_btn, 0, 4)
        lay.addWidget(self.more, 1, 4)
        lay.setColumnStretch(1, 1)
        self.mute.toggled.connect(self._sync)
        self.solo.toggled.connect(self._sync)
        self.vol.valueChanged.connect(self._sync)

    def _sync(self) -> None:
        self.stem.mute = self.mute.isChecked()
        self.stem.solo = self.solo.isChecked()
        self.stem.volume_db = float(self.vol.value())
        self.changed.emit()


class StemsPanel(QWidget):
    openStem = Signal(str, object)  # name, AudioBuffer
    exportStem = Signal(str, object)
    splitDrums = Signal(str, object)
    playMix = Signal(object)
    openMix = Signal(str, object)
    exportAll = Signal(object)  # dict name -> AudioBuffer
    splitRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "panel")
        self.tokens: dict[str, str] = {}
        self.source_name = ""
        self.stems: list[Stem] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        self.header = QLabel("No stems yet.")
        self.header.setWordWrap(True)
        self.header.setProperty("role", "muted")
        outer.addWidget(self.header)
        self.split_btn = QPushButton("Split current audio...")
        self.split_btn.setProperty("variant", "primary")
        self.split_btn.clicked.connect(self.splitRequested.emit)
        outer.addWidget(self.split_btn)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inner = QWidget()
        self.inner.setProperty("role", "panel")
        self.rows = QVBoxLayout(self.inner)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(6)
        self.rows.addStretch(1)
        scroll.setWidget(self.inner)
        outer.addWidget(scroll, 1)
        bottom = QGridLayout()
        self.play_btn = QPushButton("Play mix")
        self.play_btn.clicked.connect(self._play)
        self.open_mix_btn = QPushButton("Open mix")
        self.open_mix_btn.setToolTip("Open what you hear (unmuted stems) as a new file in the editor")
        self.open_mix_btn.clicked.connect(self._open_mix)
        self.export_btn = QPushButton("Export all")
        self.export_btn.clicked.connect(lambda: self.exportAll.emit({s.name: s.audio for s in self.stems}))
        self.play_btn.setProperty("variant", "primary")
        bottom.addWidget(self.play_btn, 0, 0, 1, 2)
        bottom.addWidget(self.open_mix_btn, 1, 0)
        bottom.addWidget(self.export_btn, 1, 1)
        outer.addLayout(bottom)
        self._update_buttons()

    def set_stems(
        self, source_name: str, stems: dict[str, AudioBuffer], model: str = "", cached: bool = False
    ) -> None:
        self.source_name = source_name
        while self.rows.count() > 1:
            item = self.rows.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        self.stems = [Stem(name, buf) for name, buf in stems.items()]
        for stem in self.stems:
            color = self.tokens.get(stem_color_token(stem.name), "#2ec4b6")
            row = StemRow(stem, color)
            row.changed.connect(self._update_buttons)
            row.open_btn.clicked.connect(lambda _=False, s=stem: self.openStem.emit(self._title(s), s.audio))
            menu_parent = row.more
            from PySide6.QtWidgets import QMenu

            menu = QMenu(menu_parent)
            menu.addAction("Export...", lambda s=stem: self.exportStem.emit(self._title(s), s.audio))
            if "drum" in stem.name.lower():
                menu.addAction(
                    "Split into kick, snare, hats...",
                    lambda s=stem: self.splitDrums.emit(self._title(s), s.audio),
                )
            row.more.setMenu(menu)
            self.rows.insertWidget(self.rows.count() - 1, row)
        extra = " (from cache)" if cached else ""
        self.header.setText(
            f"{source_name}: {len(self.stems)} stems{extra}" + (f" · {model}" if model else "")
        )
        self._update_buttons()

    def _title(self, s: Stem) -> str:
        return f"{self.source_name} - {s.name}" if self.source_name else s.name

    def _update_buttons(self) -> None:
        has = bool(self.stems)
        for b in (self.play_btn, self.open_mix_btn, self.export_btn):
            b.setEnabled(has)

    def _play(self) -> None:
        mix = mix_stems(self.stems)
        if mix is not None:
            self.playMix.emit(mix)

    def _open_mix(self) -> None:
        mix = mix_stems(self.stems)
        if mix is not None:
            names = [s.name for s in self.stems if (s.solo or not s.mute)]
            self.openMix.emit(f"{self.source_name} - {'+'.join(names)}", mix)
