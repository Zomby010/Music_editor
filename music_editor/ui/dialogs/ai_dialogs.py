"""Split dialog, AI Pack install dialog and model manager."""

from __future__ import annotations

import sys
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from music_editor.services import ai
from music_editor.services.jobs import Job, JobRunner
from music_editor.ui.widgets.waveform import format_time


class SplitDialog(QDialog):
    def __init__(
        self,
        duration: float,
        selection_duration: float | None,
        mode: ai.Mode | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Split into stems")
        self.setMinimumWidth(480)
        self.duration = duration
        self.selection_duration = selection_duration
        self.hw = ai.detect_hardware()
        lay = QVBoxLayout(self)
        form = QFormLayout()
        lay.addLayout(form)
        self.mode = QComboBox()
        for m, label in ai.MODE_LABELS.items():
            self.mode.addItem(label, m.value)
        if mode:
            self.mode.setCurrentIndex(self.mode.findData(mode.value))
        else:
            self.mode.setCurrentIndex(self.mode.findData(ai.Mode.FOUR.value))
        form.addRow("Split into", self.mode)
        self.quality = QComboBox()
        for q, label in (
            (ai.Quality.FAST, "Fast (good on any computer)"),
            (ai.Quality.BALANCED, "Balanced"),
            (ai.Quality.BEST, "Best (slow without a graphics card)"),
        ):
            self.quality.addItem(label, q.value)
        self.quality.setCurrentIndex(1)
        form.addRow("Quality", self.quality)
        self.device = QComboBox()
        self.device.addItem(f"Automatic ({self.hw.label})", "auto")
        self.device.addItem("CPU only", "cpu")
        form.addRow("Run on", self.device)
        self.selection_only = QCheckBox("Only the selection (faster)")
        self.selection_only.setEnabled(selection_duration is not None)
        self.selection_only.setChecked(selection_duration is not None)
        form.addRow("", self.selection_only)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setProperty("role", "muted")
        lay.addWidget(self.info)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.addButton("Split", QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setProperty("variant", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        for w in (self.mode, self.quality, self.device):
            w.currentIndexChanged.connect(self._update)
        self.selection_only.toggled.connect(self._update)
        self._update()

    def choice(self) -> tuple[ai.Mode, ai.Quality, str, bool]:
        return (
            ai.Mode(self.mode.currentData()),
            ai.Quality(self.quality.currentData()),
            str(self.device.currentData()),
            self.selection_only.isChecked(),
        )

    def _update(self) -> None:
        mode, quality, device, sel = self.choice()
        spec = ai.pick_model(mode, quality)
        hw = ai.Hardware("cpu", "", 1.0) if device == "cpu" else self.hw
        dur = self.selection_duration if sel and self.selection_duration else self.duration
        secs = ai.estimate_seconds(spec, dur, hw)
        installed = ai.model_installed(spec)
        download = "" if installed else f" The model ({spec.size_mb} MB) downloads first."
        self.info.setText(
            f"Model: {spec.label}. {spec.good_at}.\nAbout {format_time(secs, False)} on {hw.label}."
            + download
        )


class InstallAIPackDialog(QDialog):
    """Explains the download, then installs with a progress bar."""

    def __init__(self, jobs: JobRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Install the AI Pack")
        self.setMinimumWidth(480)
        self.jobs = jobs
        self.job: Job | None = None
        lay = QVBoxLayout(self)
        text = QLabel(
            "Splitting songs uses AI models that need an extra download (the AI Pack: PyTorch, ONNX Runtime "
            "and audio-separator). It installs into your user folder, not the system.\n\n"
            "• CPU version: about 1 GB. Works on every computer.\n"
            "• NVIDIA version: about 3 GB. Much faster if you have an NVIDIA graphics card.\n\n"
            "Each model downloads the first time you use it (60 to 900 MB)."
        )
        text.setWordWrap(True)
        lay.addWidget(text)
        self.gpu = QCheckBox("I have an NVIDIA graphics card (install the faster GPU version)")
        # Installed builds download the prebuilt CPU pack; the GPU version needs a Python install.
        self.gpu.setVisible(not getattr(sys, "frozen", False))
        lay.addWidget(self.gpu)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()
        self.status = QLabel()
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)
        lay.addWidget(self.bar)
        lay.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.install_btn = self.buttons.addButton("Install", QDialogButtonBox.ButtonRole.ActionRole)
        self.install_btn.setProperty("variant", "primary")
        self.install_btn.clicked.connect(self._start)
        self.buttons.rejected.connect(self._cancel)
        lay.addWidget(self.buttons)

    def _start(self) -> None:
        gpu = self.gpu.isChecked()
        self.install_btn.setEnabled(False)
        self.gpu.setEnabled(False)
        self.bar.show()
        job = Job("ai-pack", lambda p, c: ai.install_ai_pack(gpu, p, c))
        job.signals.progress.connect(lambda f, t: (self.bar.setValue(int(f * 1000)), self.status.setText(t)))
        job.signals.finished.connect(self._done)
        job.signals.failed.connect(self._failed)
        self.job = job
        self.jobs.start(job)

    def _done(self, msg: str) -> None:
        self.status.setText(msg)
        self.bar.setValue(1000)
        self.bar.setProperty("state", "done")
        self.accept()

    def _failed(self, msg: str, _details: str) -> None:
        self.status.setText(msg)
        self.bar.setProperty("state", "error")
        self.bar.style().unpolish(self.bar)
        self.bar.style().polish(self.bar)
        self.install_btn.setEnabled(True)
        self.gpu.setEnabled(True)

    def _cancel(self) -> None:
        if self.job is not None:
            self.job.cancel()
        self.reject()


class ModelManagerDialog(QDialog):
    def __init__(self, jobs: JobRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("AI models")
        self.resize(760, 420)
        self.jobs = jobs
        lay = QVBoxLayout(self)
        self.hw_label = QLabel()
        self.hw_label.setProperty("role", "muted")
        lay.addWidget(self.hw_label)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Model", "Used for", "Good at", "Size", "Status"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(True)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.total = QLabel()
        self.total.setProperty("role", "muted")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.hide()
        self.download_btn = QPushButton("Download")
        self.download_btn.setProperty("variant", "primary")
        self.download_btn.clicked.connect(self._download)
        self.delete_btn = QPushButton("Delete")
        self.delete_btn.clicked.connect(self._delete)
        self.clear_btn = QPushButton("Clear split cache")
        self.clear_btn.clicked.connect(self._clear_cache)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(self.total, 1)
        row.addWidget(self.progress, 1)
        for b in (self.download_btn, self.delete_btn, self.clear_btn, close):
            row.addWidget(b)
        lay.addLayout(row)
        self.refresh()

    def _selected(self) -> ai.ModelSpec | None:
        r = self.table.currentRow()
        if r < 0:
            return None
        spec: Any = self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
        return spec if isinstance(spec, ai.ModelSpec) else None

    def refresh(self) -> None:
        pack = ai.ai_pack_installed()
        self.hw_label.setText(
            f"Running on: {ai.detect_hardware().label}"
            if pack
            else "The AI Pack isn't installed yet (AI > Install AI Pack)."
        )
        models = ai.unique_models()
        self.table.setRowCount(len(models))
        for i, m in enumerate(models):
            uses = sorted({x.mode for x in ai.MODELS if x.filename == m.filename}, key=list(ai.Mode).index)
            items = [
                m.label,
                ", ".join(ai.MODE_LABELS[u].split(":")[0] for u in uses),
                m.good_at,
                f"{m.size_mb} MB",
                "Installed" if ai.model_installed(m) else "Not downloaded",
            ]
            for c, text in enumerate(items):
                it = QTableWidgetItem(text)
                if c == 0:
                    it.setData(Qt.ItemDataRole.UserRole, m)
                self.table.setItem(i, c, it)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(2, 260)
        self.total.setText(f"Models use {ai.model_disk_usage() / 1e6:.0f} MB")
        self.download_btn.setEnabled(pack)

    def _download(self) -> None:
        spec = self._selected()
        if not spec:
            return
        self.progress.show()
        self.download_btn.setEnabled(False)
        job = Job("model", lambda p, c: ai.download_model(spec, p, c))
        job.signals.progress.connect(lambda f, _t: self.progress.setValue(int(f * 1000)))
        job.signals.finished.connect(lambda _r: (self.progress.hide(), self.refresh()))
        job.signals.failed.connect(
            lambda m, _d: (
                self.progress.hide(),
                self.refresh(),
                QMessageBox.warning(self, "Download failed", m),
            )
        )
        self.jobs.start(job)

    def _delete(self) -> None:
        spec = self._selected()
        if (
            spec
            and QMessageBox.question(self, "Delete model", f"Delete {spec.label}?")
            == QMessageBox.StandardButton.Yes
        ):
            ai.delete_model(spec)
            self.refresh()

    def _clear_cache(self) -> None:
        freed = ai.clear_cache()
        self.total.setText(f"Cleared {freed / 1e6:.0f} MB of cached stems")
