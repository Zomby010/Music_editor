"""Export dialog: what to export, format, quality, loudness and tags."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from music_editor.core.io import ExportFormat, ExportOptions
from music_editor.services.settings import Settings

FORMAT_LABELS = {
    ExportFormat.WAV: "WAV (lossless)",
    ExportFormat.MP3: "MP3",
    ExportFormat.FLAC: "FLAC (lossless, smaller)",
    ExportFormat.OGG: "OGG Vorbis",
    ExportFormat.OPUS: "Opus",
    ExportFormat.M4A: "M4A / AAC",
}


@dataclass
class ExportChoice:
    scope: str  # "all", "selection" or "regions"
    path: Path  # file for all/selection, folder for regions
    options: ExportOptions
    normalize_lufs: float | None


class ExportDialog(QDialog):
    def __init__(
        self,
        settings: Settings,
        default_name: str,
        has_selection: bool,
        has_regions: bool,
        scope: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export audio")
        self.settings = settings
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        lay.addLayout(form)

        self.scope = QComboBox()
        self.scope.addItem("Whole file", "all")
        if has_selection:
            self.scope.addItem("Selection only", "selection")
        if has_regions:
            self.scope.addItem("Each region as its own file", "regions")
        if scope:
            idx = self.scope.findData(scope)
            if idx >= 0:
                self.scope.setCurrentIndex(idx)
        elif has_selection:
            self.scope.setCurrentIndex(1)
        self.scope.currentIndexChanged.connect(self._update)
        form.addRow("Export", self.scope)

        self.fmt = QComboBox()
        for fmt, label in FORMAT_LABELS.items():
            self.fmt.addItem(label, fmt.value)
        idx = self.fmt.findData(settings.last_export_format)
        self.fmt.setCurrentIndex(max(0, idx))
        self.fmt.currentIndexChanged.connect(self._update)
        form.addRow("Format", self.fmt)

        self.depth = QComboBox()
        for bits, label in ((16, "16 bit"), (24, "24 bit"), (32, "32 bit float")):
            self.depth.addItem(label, bits)
        self.depth.setCurrentIndex(max(0, self.depth.findData(settings.last_export_bit_depth)))
        self.depth_label = QLabel("Bit depth")
        form.addRow(self.depth_label, self.depth)

        self.bitrate = QComboBox()
        for kbps in (128, 160, 192, 256, 320):
            self.bitrate.addItem(f"{kbps} kbps", kbps)
        self.bitrate.addItem("Best variable (MP3 V0)", -1)
        self.bitrate.setCurrentIndex(max(0, self.bitrate.findData(settings.last_export_bitrate)))
        self.bitrate_label = QLabel("Quality")
        form.addRow(self.bitrate_label, self.bitrate)

        self.rate = QComboBox()
        self.rate.addItem("Keep (project rate)", 0)
        for r in (44_100, 48_000):
            self.rate.addItem(f"{r / 1000:g} kHz", r)
        form.addRow("Sample rate", self.rate)

        norm_row = QHBoxLayout()
        self.normalize = QCheckBox("Normalise loudness to")
        self.lufs = QDoubleSpinBox()
        self.lufs.setRange(-30, -5)
        self.lufs.setValue(-14)
        self.lufs.setSuffix(" LUFS")
        self.lufs.setToolTip("-14 LUFS suits TikTok, YouTube and Spotify")
        norm_row.addWidget(self.normalize)
        norm_row.addWidget(self.lufs)
        norm_row.addStretch(1)
        form.addRow("Loudness", norm_row)

        self.title = QLineEdit(default_name)
        self.artist = QLineEdit()
        form.addRow("Title tag", self.title)
        form.addRow("Artist tag", self.artist)

        path_row = QHBoxLayout()
        folder = settings.export_folder or str(Path.home())
        self.path_edit = QLineEdit(str(Path(folder) / default_name))
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse)
        self.path_label = QLabel("Save as")
        form.addRow(self.path_label, path_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.addButton("Export", QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setProperty("variant", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._update()

    def _format(self) -> ExportFormat:
        return ExportFormat(self.fmt.currentData())

    def _update(self) -> None:
        lossless = self._format() in (ExportFormat.WAV, ExportFormat.FLAC)
        for w in (self.depth, self.depth_label):
            w.setVisible(lossless)
        for w in (self.bitrate, self.bitrate_label):
            w.setVisible(not lossless)
        regions = self.scope.currentData() == "regions"
        self.path_label.setText("Folder" if regions else "Save as")

    def _browse(self) -> None:
        if self.scope.currentData() == "regions":
            folder = QFileDialog.getExistingDirectory(self, "Choose folder", self.path_edit.text())
            if folder:
                self.path_edit.setText(folder)
            return
        ext = self._format().value
        path, _ = QFileDialog.getSaveFileName(
            self, "Export as", self.path_edit.text(), f"{ext.upper()} (*.{ext})"
        )
        if path:
            self.path_edit.setText(path)

    def choice(self) -> ExportChoice:
        fmt = self._format()
        kbps = int(self.bitrate.currentData())
        opts = ExportOptions(
            fmt=fmt,
            bit_depth=int(self.depth.currentData()),
            bitrate_kbps=320 if kbps < 0 else kbps,
            vbr=kbps < 0,
            sample_rate=int(self.rate.currentData()) or None,
            tags={"title": self.title.text(), "artist": self.artist.text()},
        )
        path = Path(self.path_edit.text()).expanduser()
        scope = str(self.scope.currentData())
        # Remember for next time.
        self.settings.last_export_format = fmt.value
        self.settings.last_export_bitrate = kbps
        self.settings.last_export_bit_depth = opts.bit_depth
        self.settings.export_folder = str(path if scope == "regions" else path.parent)
        self.settings.save()
        return ExportChoice(scope, path, opts, self.lufs.value() if self.normalize.isChecked() else None)
