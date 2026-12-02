"""Settings: appearance, audio, editing, folders and downloader."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from music_editor.services.settings import Settings

ACCENTS = {
    "Theme default": "",
    "Violet": "#7c5cff",
    "Blue": "#3b82f6",
    "Teal": "#14b8a6",
    "Green": "#22c55e",
    "Orange": "#f97316",
    "Pink": "#ec4899",
}


def _path_row(edit: QLineEdit, folder: bool = True) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    btn = QPushButton("Browse...")

    def browse() -> None:
        if folder:
            chosen = QFileDialog.getExistingDirectory(w, "Choose folder", edit.text())
        else:
            chosen, _ = QFileDialog.getOpenFileName(w, "Choose file", edit.text(), "Cookies (*.txt);;All (*)")
        if chosen:
            edit.setText(chosen)

    btn.clicked.connect(browse)
    lay.addWidget(edit, 1)
    lay.addWidget(btn)
    return w


class SettingsDialog(QDialog):
    appearanceChanged = Signal()

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(520)
        self.s = settings
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)

        # Appearance
        ap = QWidget()
        f = QFormLayout(ap)
        self.theme = QComboBox()
        for label, val in (("Dark", "dark"), ("Light", "light"), ("Follow system", "system")):
            self.theme.addItem(label, val)
        self.theme.setCurrentIndex(max(0, self.theme.findData(settings.theme)))
        self.accent = QComboBox()
        for label, val in ACCENTS.items():
            self.accent.addItem(label, val)
        idx = self.accent.findData(settings.accent)
        if idx < 0:
            self.accent.addItem(f"Custom {settings.accent}", settings.accent)
            idx = self.accent.count() - 1
        self.accent.setCurrentIndex(idx)
        self.scale = QSpinBox()
        self.scale.setRange(80, 150)
        self.scale.setSingleStep(5)
        self.scale.setSuffix(" %")
        self.scale.setValue(int(round(settings.ui_scale * 100)))
        self.compact = QCheckBox("Compact mode for small screens")
        self.compact.setChecked(settings.compact)
        self.animations = QCheckBox("Animations")
        self.animations.setChecked(settings.animations)
        f.addRow("Theme", self.theme)
        f.addRow("Accent colour", self.accent)
        f.addRow("UI scale", self.scale)
        f.addRow("", self.compact)
        f.addRow("", self.animations)
        for w in (self.theme, self.accent):
            w.currentIndexChanged.connect(self._live)
        self.scale.valueChanged.connect(self._live)
        self.compact.toggled.connect(self._live)
        tabs.addTab(ap, "Appearance")

        # Audio
        au = QWidget()
        f = QFormLayout(au)
        self.device = QComboBox()
        self.device.addItem("System default", "")
        try:
            import sounddevice as sd

            for d in sd.query_devices():
                if d.get("max_output_channels", 0) > 0:
                    self.device.addItem(d["name"], d["name"])
        except Exception:  # noqa: BLE001 - no audio system available
            pass
        self.device.setCurrentIndex(max(0, self.device.findData(settings.output_device)))
        self.rate = QComboBox()
        for r in (44_100, 48_000):
            self.rate.addItem(f"{r / 1000:g} kHz", r)
        self.rate.setCurrentIndex(max(0, self.rate.findData(settings.sample_rate)))
        f.addRow("Output device", self.device)
        f.addRow("Editing sample rate", self.rate)
        tabs.addTab(au, "Audio")

        # Editing
        ed = QWidget()
        f = QFormLayout(ed)
        self.fade = QSpinBox()
        self.fade.setRange(1, 10_000)
        self.fade.setSuffix(" ms")
        self.fade.setValue(settings.default_fade_ms)
        self.zero = QCheckBox("Snap selections to zero crossings (avoids clicks)")
        self.zero.setChecked(settings.zero_crossing_snap)
        self.undo_mb = QSpinBox()
        self.undo_mb.setRange(200, 16_000)
        self.undo_mb.setSuffix(" MB")
        self.undo_mb.setValue(settings.undo_memory_mb)
        f.addRow("Fade length (no selection)", self.fade)
        f.addRow("", self.zero)
        f.addRow("Undo memory limit", self.undo_mb)
        tabs.addTab(ed, "Editing")

        # Folders and downloader
        fo = QWidget()
        f = QFormLayout(fo)
        self.downloads = QLineEdit(str(settings.downloads_path()))
        self.export = QLineEdit(str(settings.export_path()))
        self.cookies = QLineEdit(settings.cookies_file)
        self.cookies.setPlaceholderText("Optional: cookies.txt exported from your browser")
        f.addRow("Downloads", _path_row(self.downloads))
        f.addRow("Audio edits", _path_row(self.export))
        f.addRow("Cookies file", _path_row(self.cookies, folder=False))
        tabs.addTab(fo, "Folders")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self._cancel)
        lay.addWidget(buttons)
        self._original = (settings.theme, settings.accent, settings.ui_scale, settings.compact)

    def _live(self) -> None:
        self.s.theme = str(self.theme.currentData())
        self.s.accent = str(self.accent.currentData())
        self.s.ui_scale = self.scale.value() / 100
        self.s.compact = self.compact.isChecked()
        self.appearanceChanged.emit()

    def _cancel(self) -> None:
        self.s.theme, self.s.accent, self.s.ui_scale, self.s.compact = self._original
        self.appearanceChanged.emit()
        self.reject()

    def _save(self) -> None:
        self._live()
        s = self.s
        s.animations = self.animations.isChecked()
        s.output_device = str(self.device.currentData())
        s.sample_rate = int(self.rate.currentData())
        s.default_fade_ms = self.fade.value()
        s.zero_crossing_snap = self.zero.isChecked()
        s.undo_memory_mb = self.undo_mb.value()
        s.downloads_folder = self.downloads.text().strip()
        s.export_folder = self.export.text().strip()
        s.cookies_file = self.cookies.text().strip()
        s.save()
        self.accept()
