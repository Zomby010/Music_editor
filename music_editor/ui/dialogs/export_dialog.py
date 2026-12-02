"""Export dialog: platform presets, format, loudness, length, tags, cover, sidecar and video."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, replace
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
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from music_editor import config
from music_editor.core import render
from music_editor.core.audio_buffer import AudioBuffer
from music_editor.core.io import ExportFormat
from music_editor.core.metadata import Metadata
from music_editor.services.settings import Settings

FORMAT_LABELS = {
    ExportFormat.WAV: "WAV (lossless)",
    ExportFormat.MP3: "MP3",
    ExportFormat.FLAC: "FLAC (lossless, smaller)",
    ExportFormat.OGG: "OGG Vorbis",
    ExportFormat.OPUS: "Opus",
    ExportFormat.M4A: "M4A / AAC",
}

PLATFORM_NOTE = (
    "Platforms may mute or flag audio that is someone else's song with few changes. "
    "Only post what you have the rights to use."
)


def export_presets_dir() -> Path:
    return config.data_dir() / "export_presets"


@dataclass
class ExportChoice:
    scope: str  # "all", "selection" or "regions"
    path: Path  # file for all/selection, folder for regions
    preset: render.ExportPreset
    meta: Metadata

    @property
    def folder(self) -> Path:
        return self.path if self.scope == "regions" else self.path.parent


class ExportDialog(QDialog):
    def __init__(
        self,
        settings: Settings,
        default_name: str,
        has_selection: bool,
        has_regions: bool,
        scope: str | None = None,
        parent: QWidget | None = None,
        audio: AudioBuffer | None = None,
        meta: Metadata | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export audio")
        self.settings = settings
        self.default_name = default_name
        self.setMinimumWidth(540)
        lay = QVBoxLayout(self)

        top = QFormLayout()
        preset_row = QHBoxLayout()
        self.preset = QComboBox()
        self.presets = render.all_presets(export_presets_dir())
        self.preset.addItem("Custom", None)
        for p in self.presets:
            self.preset.addItem(p.name if p.builtin else f"★ {p.name}", p.name)
        self.preset.setToolTip("Ready made settings for where the sound is going")
        save_preset = QPushButton("Save as preset...")
        save_preset.clicked.connect(self._save_preset)
        preset_row.addWidget(self.preset, 1)
        preset_row.addWidget(save_preset)
        top.addRow("Preset", preset_row)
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
        top.addRow("Export", self.scope)
        lay.addLayout(top)

        tabs = QTabWidget()
        lay.addWidget(tabs, 1)
        audio_tab = QWidget()
        form = QFormLayout(audio_tab)
        tabs.addTab(audio_tab, "Audio")

        self.fmt = QComboBox()
        for fmt, label in FORMAT_LABELS.items():
            self.fmt.addItem(label, fmt.value)
        self.fmt.setCurrentIndex(max(0, self.fmt.findData(settings.last_export_format)))
        self.fmt.currentIndexChanged.connect(self._update)
        form.addRow("Format", self.fmt)
        self.depth_box = QComboBox()
        for bits, label in ((16, "16 bit"), (24, "24 bit"), (32, "32 bit float")):
            self.depth_box.addItem(label, bits)
        self.depth_box.setCurrentIndex(max(0, self.depth_box.findData(settings.last_export_bit_depth)))
        self.depth_label = QLabel("Bit depth")
        form.addRow(self.depth_label, self.depth_box)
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

        def row(*widgets: QWidget) -> QHBoxLayout:
            box = QHBoxLayout()
            for w in widgets:
                box.addWidget(w)
            box.addStretch(1)
            return box

        self.normalize = QCheckBox("Normalise to")
        self.lufs = QDoubleSpinBox()
        self.lufs.setRange(-30, -5)
        self.lufs.setValue(-14)
        self.lufs.setDecimals(1)
        self.lufs.setSuffix(" LUFS")
        self.lufs.setToolTip("-14 LUFS suits TikTok, YouTube and Spotify")
        form.addRow("Loudness", row(self.normalize, self.lufs))
        self.tp_check = QCheckBox("Limit to")
        self.tp = QDoubleSpinBox()
        self.tp.setRange(-6, 0)
        self.tp.setValue(-1)
        self.tp.setDecimals(1)
        self.tp.setSuffix(" dBTP")
        self.tp_check.setToolTip("Keeps the true peak (including peaks between samples) below this level")
        form.addRow("True peak", row(self.tp_check, self.tp))

        self.trim = QCheckBox("Cut to")
        self.trim.toggled.connect(self._update)
        self.max_len = QDoubleSpinBox()
        self.max_len.setRange(1, 600)
        self.max_len.setValue(30)
        self.max_len.setDecimals(1)
        self.max_len.setSuffix(" s")
        form.addRow("Length", row(self.trim, self.max_len))
        self.fade = QDoubleSpinBox()
        self.fade.setRange(0, 10)
        self.fade.setValue(1.5)
        self.fade.setDecimals(1)
        self.fade.setPrefix("fade out ")
        self.fade.setSuffix(" s")
        self.loop = QCheckBox("Seamless loop instead")
        self.loop.setToolTip("Find an end point that flows back into the start, instead of fading out")
        form.addRow("Ending", row(self.fade, self.loop))

        self.sidecar = QCheckBox("Write a .json with BPM, key, markers and beats")
        self.sidecar.setToolTip("Lets a video editor cut on the beat")
        form.addRow("Sidecar", self.sidecar)
        self.video = QComboBox()
        self.video.addItem("No video", "")
        self.video.addItem("MP4 with the cover image", "cover")
        self.video.addItem("MP4 with a moving waveform", "waveform")
        form.addRow("Video", self.video)
        self.pattern = QLineEdit("{name}")
        self.pattern.setToolTip("File name. Fields: {project} {name} {region} {date} {bpm} {key} {preset}")
        form.addRow("Name pattern", self.pattern)

        path_row = QHBoxLayout()
        folder = settings.export_path()
        self.path_edit = QLineEdit(str(Path(folder) / default_name))
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse)
        self.path_label = QLabel("Save as")
        form.addRow(self.path_label, path_row)

        tags_tab = QWidget()
        tf = QFormLayout(tags_tab)
        tabs.addTab(tags_tab, "Tags and cover")
        m = meta or Metadata()
        self.tags: dict[str, QLineEdit] = {}
        for key, label in (
            ("title", "Title"),
            ("artist", "Artist"),
            ("album", "Album"),
            ("genre", "Genre"),
            ("bpm", "BPM"),
            ("key", "Key"),
            ("year", "Year"),
            ("comment", "Comment"),
        ):
            edit = QLineEdit(getattr(m, key) or (default_name if key == "title" else ""))
            self.tags[key] = edit
            tf.addRow(label, edit)
        cover_row = QHBoxLayout()
        self.cover = QLineEdit(m.cover)
        self.cover.setPlaceholderText("JPEG or PNG")
        pick = QPushButton("Choose...")
        pick.clicked.connect(self._pick_cover)
        cover_row.addWidget(self.cover, 1)
        cover_row.addWidget(pick)
        tf.addRow("Cover art", cover_row)

        self.report = QLabel("")
        self.report.setWordWrap(True)
        self.report.setProperty("role", "muted")
        lay.addWidget(self.report)
        if audio is not None:
            with contextlib.suppress(Exception):  # the report is informational
                self.report.setText("Now: " + render.loudness_report(audio).text())
        self.note = QLabel(PLATFORM_NOTE)
        self.note.setWordWrap(True)
        self.note.setProperty("role", "warning")
        lay.addWidget(self.note)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.addButton("Export", QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setProperty("variant", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self.preset.currentIndexChanged.connect(self._preset_chosen)
        last = self.preset.findData(settings.last_export_preset) if settings.last_export_preset else -1
        if last > 0:
            self.preset.setCurrentIndex(last)
        self._update()

    # ----- presets -----
    def _find(self, name: str | None) -> render.ExportPreset | None:
        return next((p for p in self.presets if p.name == name), None)

    def _preset_chosen(self) -> None:
        p = self._find(self.preset.currentData())
        if p is None:
            self._update()
            return
        self.fmt.setCurrentIndex(self.fmt.findData(p.fmt.value))
        self.depth_box.setCurrentIndex(max(0, self.depth_box.findData(p.bit_depth)))
        self.bitrate.setCurrentIndex(max(0, self.bitrate.findData(p.bitrate_kbps)))
        self.rate.setCurrentIndex(max(0, self.rate.findData(p.sample_rate or 0)))
        self.normalize.setChecked(p.lufs is not None)
        if p.lufs is not None:
            self.lufs.setValue(p.lufs)
        self.tp_check.setChecked(p.true_peak is not None)
        if p.true_peak is not None:
            self.tp.setValue(p.true_peak)
        self.trim.setChecked(p.max_seconds is not None)
        if p.max_seconds:
            self.max_len.setValue(p.max_seconds)
        self.fade.setValue(p.fade_out)
        self.loop.setChecked(p.loop)
        self.sidecar.setChecked(p.sidecar)
        self.video.setCurrentIndex(max(0, self.video.findData(p.video)))
        self.pattern.setText(p.pattern)
        if p.name == "Clipping editor" and self.settings.handoff_folder:
            self.path_edit.setText(str(Path(self.settings.handoff_folder) / Path(self.path_edit.text()).name))
        self._update()

    def current_preset(self) -> render.ExportPreset:
        kbps = int(self.bitrate.currentData())
        base = self._find(self.preset.currentData())
        return render.ExportPreset(
            name=base.name if base else "Custom",
            fmt=self._format(),
            bit_depth=int(self.depth_box.currentData()),
            bitrate_kbps=320 if kbps < 0 else kbps,
            sample_rate=int(self.rate.currentData()) or None,
            lufs=self.lufs.value() if self.normalize.isChecked() else None,
            true_peak=self.tp.value() if self.tp_check.isChecked() else None,
            max_seconds=self.max_len.value() if self.trim.isChecked() else None,
            fade_out=self.fade.value() if self.trim.isChecked() else 0.0,
            loop=self.loop.isChecked() and self.trim.isChecked(),
            pattern=self.pattern.text().strip() or "{name}",
            sidecar=self.sidecar.isChecked(),
            video=str(self.video.currentData()),
            platform_note=bool(base and base.platform_note),
        )

    def _save_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "Save export preset", "Preset name:")
        if not ok or not name.strip():
            return
        preset = replace(self.current_preset(), name=name.strip())
        render.save_user_preset(export_presets_dir(), preset)
        self.presets = [p for p in self.presets if p.name != preset.name] + [preset]
        if self.preset.findData(preset.name) < 0:
            self.preset.addItem(f"★ {preset.name}", preset.name)
        self.preset.setCurrentIndex(self.preset.findData(preset.name))

    # ----- ui -----
    def _format(self) -> ExportFormat:
        return ExportFormat(self.fmt.currentData())

    def _update(self) -> None:
        lossless = self._format() in (ExportFormat.WAV, ExportFormat.FLAC)
        for w in (self.depth_box, self.depth_label):
            w.setVisible(lossless)
        for w in (self.bitrate, self.bitrate_label):
            w.setVisible(not lossless)
        regions = self.scope.currentData() == "regions"
        # A folder for regions, a file name otherwise; swap the default when the scope changes.
        if hasattr(self, "path_edit"):
            folder = str(self.settings.export_path())
            file = str(self.settings.export_path() / self.default_name)
            if regions and self.path_edit.text() == file:
                self.path_edit.setText(folder)
            elif not regions and self.path_edit.text() == folder:
                self.path_edit.setText(file)
        self.path_label.setText("Folder" if regions else "Save as")
        base = self._find(self.preset.currentData())
        self.note.setVisible(bool(base and base.platform_note))
        for w in (self.max_len, self.fade, self.loop):
            w.setEnabled(self.trim.isChecked())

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

    def _pick_cover(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Cover art", "", "Images (*.jpg *.jpeg *.png)")
        if path:
            self.cover.setText(path)

    def metadata(self) -> Metadata:
        return Metadata(
            **{k: e.text().strip() for k, e in self.tags.items()}, cover=self.cover.text().strip()
        )

    def choice(self) -> ExportChoice:
        preset = self.current_preset()
        path = Path(self.path_edit.text()).expanduser()
        scope = str(self.scope.currentData())
        s = self.settings
        s.last_export_format = preset.fmt.value
        s.last_export_bitrate = int(self.bitrate.currentData())
        s.last_export_bit_depth = preset.bit_depth
        s.last_export_preset = str(self.preset.currentData() or "")
        if preset.name == "Clipping editor":
            s.handoff_folder = str(path if scope == "regions" else path.parent)
        s.save()
        return ExportChoice(scope, path, preset, self.metadata())


class BatchExportDialog(QDialog):
    """Export many sounds at once (regions, stems, pads or a folder of files) with one preset."""

    def __init__(self, settings: Settings, sources: dict[str, str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Batch export")
        self.settings = settings
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        lay.addLayout(form)
        self.source = QComboBox()
        for key, label in sources.items():
            self.source.addItem(label, key)
        self.source.currentIndexChanged.connect(self._update)
        form.addRow("Export", self.source)
        folder_row = QHBoxLayout()
        self.in_folder = QLineEdit()
        self.in_folder.setPlaceholderText("Folder with audio files")
        pick_in = QPushButton("Browse...")
        pick_in.clicked.connect(lambda: self._pick(self.in_folder))
        folder_row.addWidget(self.in_folder, 1)
        folder_row.addWidget(pick_in)
        self.in_label = QLabel("From folder")
        form.addRow(self.in_label, folder_row)
        self.preset = QComboBox()
        self.presets = render.all_presets(export_presets_dir())
        for p in self.presets:
            self.preset.addItem(p.name if p.builtin else f"★ {p.name}", p.name)
        last = self.preset.findData(settings.last_export_preset)
        self.preset.setCurrentIndex(max(0, last))
        form.addRow("Preset", self.preset)
        out_row = QHBoxLayout()
        self.out_folder = QLineEdit(str(settings.export_path()))
        pick_out = QPushButton("Browse...")
        pick_out.clicked.connect(lambda: self._pick(self.out_folder))
        out_row.addWidget(self.out_folder, 1)
        out_row.addWidget(pick_out)
        form.addRow("Save to", out_row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.addButton("Export all", QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setProperty("variant", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._update()

    def _update(self) -> None:
        on = self.source.currentData() == "folder"
        self.in_folder.setVisible(on)
        self.in_label.setVisible(on)

    def _pick(self, edit: QLineEdit) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose folder", edit.text())
        if folder:
            edit.setText(folder)

    def choice(self) -> tuple[str, render.ExportPreset, Path, Path | None]:
        """(source, preset, output folder, input folder for the "folder" source)."""
        preset = self.presets[max(0, self.preset.currentIndex())]
        out = Path(self.out_folder.text()).expanduser()
        self.settings.last_export_preset = preset.name
        self.settings.save()
        src = str(self.source.currentData())
        inp = Path(self.in_folder.text()).expanduser() if src == "folder" and self.in_folder.text() else None
        return src, preset, out, inp
