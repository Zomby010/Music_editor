"""Library, batch export and update check, mixed into the main window (Step 4)."""

from __future__ import annotations

import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox

from music_editor import config
from music_editor.core import dsp, io
from music_editor.core.library import AutoTags, Library, auto_tags
from music_editor.services import updates
from music_editor.services.jobs import Job
from music_editor.ui.panels.library_panel import LibraryPanel

if TYPE_CHECKING:
    from music_editor.ui.main_window import MainWindow


def library_path() -> Path:
    return config.data_dir() / "library.sqlite"


def analyze_file(path: Path) -> tuple[float, AutoTags] | None:
    """Duration and auto tags for one file, or None when it can't be read."""
    try:
        buf = io.load(path)
    except Exception:  # noqa: BLE001 - unreadable files are skipped, not fatal
        return None
    return buf.duration, auto_tags(buf)


class LibraryMixin:
    """Mixed into MainWindow. `self` is the window."""

    def _build_library_actions(self: MainWindow) -> None:
        a = self._act
        a("batch_export", "&Batch export...", lambda: self.batch_export(), "", "export")
        a("library", "Sound &library", self.show_library, "Ctrl+Shift+L", "library")
        a("library_add_folder", "Add folder to &library...", self.library_add_folder)
        a("check_updates", "Check for &updates...", self.check_updates)

    def _build_library_dock(self: MainWindow) -> None:
        self.library = Library(library_path())
        self.library_panel = LibraryPanel(self.library)
        lp = self.library_panel
        lp.openSound.connect(lambda p: self.open_path(p))
        lp.previewSound.connect(self.library_preview)
        lp.sendToPad.connect(lambda p: self.load_pad_file(self.pads.current, str(p)))
        lp.sendToTimeline.connect(self.library_to_timeline)
        lp.addFolder.connect(self.library_add_folder)
        lp.rescan.connect(self.library_rescan)
        self.dock_library = self._dock(
            "LibraryDock", "Library", lp, Qt.DockWidgetArea.LeftDockWidgetArea, "library"
        )
        self.tabifyDockWidget(self.dock_markers, self.dock_library)
        self.dock_download.raise_()
        self.left_docks.append(self.dock_library)
        self.downloader.downloaded.connect(lambda p: self.library_add_files([p]))

    def show_library(self: MainWindow) -> None:
        self.dock_library.show()
        self.dock_library.raise_()
        self.library_panel.search.setFocus()

    # ----- filling the library -----
    def library_add_folder(self: MainWindow) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Add a folder of sounds", str(Path.home()))
        if folder:
            self.library.add_folder(Path(folder))
            self.library_rescan()

    def library_rescan(self: MainWindow) -> None:
        folders = self.library.folders()
        if not folders:
            self.status("Add a folder to the library first.")
            return
        db = library_path()

        def work(progress: Any, cancel: Any) -> int:
            lib = Library(db)  # SQLite connections stay on the thread that made them
            try:
                total = 0
                for i, f in enumerate(folders):
                    if f.is_dir():

                        def step(frac: float, name: str, i: int = i) -> None:
                            progress((i + frac) / len(folders), f"Scanning {name}")

                        total += lib.scan(f, analyze_file, step, cancel.is_set)
                return total
            finally:
                lib.close()

        job = Job("library-scan", work)
        job.signals.progress.connect(lambda f, t: self.status(t))
        job.signals.finished.connect(self._library_scanned)
        job.signals.failed.connect(lambda m, d: self.show_error("Library scan failed", m, d))
        self.jobs.start(job)

    def _library_scanned(self: MainWindow, added: int) -> None:
        if self.library_panel.library is None:  # the window is closing
            return
        self.library_panel.refresh()
        self.status(f"Library updated: {added} new or changed sounds, {self.library.count()} in total")

    def library_add_files(self: MainWindow, paths: list[Path]) -> None:
        paths = [p for p in paths if p.is_file()]
        if not paths:
            return
        db = library_path()

        def work(_progress: Any, _cancel: Any) -> int:
            lib = Library(db)
            try:
                n = 0
                for p in paths:
                    result = analyze_file(p)
                    if result is not None:
                        dur, t = result
                        lib.add(p, dur, t.bpm, t.key, t.kind, t.tags)
                        n += 1
                return n
            finally:
                lib.close()

        job = Job("library-add", work)
        job.signals.finished.connect(lambda _n: self.library_panel.refresh())
        job.signals.failed.connect(lambda m, _d: self.status(f"Couldn't add to the library: {m}"))
        self.jobs.start(job)

    # ----- using sounds -----
    def library_preview(self: MainWindow, path: Path, bpm: float, sync: bool) -> None:
        target = self.project.bpm if sync else 0.0

        def work(_p: Any, _c: Any) -> Any:
            buf = io.load(path)
            if target and bpm and abs(target / bpm - 1) > 0.005:
                buf = dsp.change_tempo(buf, target / bpm)
            return buf

        job = Job("preview", work)
        job.signals.finished.connect(self.play_buffer)
        job.signals.failed.connect(lambda m, _d: self.status(f"Couldn't preview {path.name}: {m}"))
        self.jobs.start(job)

    def library_to_timeline(self: MainWindow, path: Path) -> None:
        rate = self.project.sample_rate
        job = Job("import", lambda _p, _c: io.load(path, sample_rate=rate))
        job.signals.finished.connect(lambda buf: self._add_to_timeline(path.stem, buf))
        job.signals.failed.connect(lambda m, d: self.show_error(f"Couldn't open {path.name}", m, d))
        self.jobs.start(job)

    # ----- updates -----
    def check_updates(self: MainWindow) -> None:
        self.status("Checking for updates...")
        job = Job("updates", lambda _p, _c: updates.check())
        job.signals.finished.connect(self._update_checked)
        job.signals.failed.connect(lambda m, _d: self.show_error("Couldn't check for updates", m))
        self.jobs.start(job)

    def _update_checked(self: MainWindow, info: updates.UpdateInfo) -> None:
        if not info.newer:
            self.status(f"You have the latest version ({config.APP_VERSION}).")
            QMessageBox.information(
                self, "Up to date", f"You have the latest version ({config.APP_VERSION})."
            )
            return
        res = QMessageBox.question(
            self,
            "Update available",
            f"Version {info.latest} is out (you have {config.APP_VERSION}).\n\n"
            f"{info.notes[:600]}\n\nOpen the download page?",
        )
        if res == QMessageBox.StandardButton.Yes:
            webbrowser.open(info.url)
