"""Download audio from a link: preview info, choose a time range, queue, progress, history."""

from __future__ import annotations

import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from music_editor.core import io
from music_editor.core.document import SourceInfo
from music_editor.services import downloader
from music_editor.services.jobs import Job, JobRunner
from music_editor.services.settings import Settings
from music_editor.ui.widgets.waveform import format_time

NOTICE = "Only download what you have the right to use. Reposting others' audio can be flagged for copyright."


def parse_time(text: str) -> float | None:
    """'75', '1:15', '0:01:15.5' -> seconds. Empty -> None. Raises ValueError on bad input."""
    text = text.strip()
    if not text:
        return None
    parts = text.split(":")
    if len(parts) > 3:
        raise ValueError(text)
    total = 0.0
    for part in parts:
        total = total * 60 + float(part)
    if total < 0:
        raise ValueError(text)
    return total


class QueueItem(QFrame):
    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.finished = False  # done, failed or cancelled, so "Clear" may remove it
        self.setProperty("role", "card")
        lay = QGridLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        self.title = QLabel(title)
        self.title.setWordWrap(True)
        self.status = QLabel("Waiting")
        self.status.setProperty("role", "muted")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setProperty("variant", "ghost")
        self.retry_btn = QPushButton("Retry")
        self.retry_btn.hide()
        self.open_btn = QPushButton("Open")
        self.open_btn.setProperty("variant", "primary")
        self.open_btn.hide()
        lay.addWidget(self.title, 0, 0, 1, 3)
        lay.addWidget(self.bar, 1, 0, 1, 3)
        lay.addWidget(self.status, 2, 0)
        lay.addWidget(self.retry_btn, 2, 1)
        lay.addWidget(self.cancel_btn, 2, 2)
        lay.addWidget(self.open_btn, 2, 2)

    def set_state(self, state: str) -> None:
        self.finished = True
        self.bar.setProperty("state", state)
        self.bar.style().unpolish(self.bar)
        self.bar.style().polish(self.bar)


class DownloaderPanel(QWidget):
    openRequested = Signal(Path, object)  # path, SourceInfo
    downloaded = Signal(Path)  # each finished download, for the library

    def __init__(self, settings: Settings, jobs: JobRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "panel")
        self.settings = settings
        self.jobs = jobs
        self._info: downloader.LinkInfo | None = None
        self._info_job: Job | None = None

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner.setProperty("role", "panel")
        scroll.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        lay = QVBoxLayout(inner)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        row = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("Search by name, or paste a link")
        self.url.setClearButtonEnabled(True)
        self.url.setToolTip(
            "Links work from YouTube, SoundCloud, Bandcamp, Audiomack, Mixcloud, Internet Archive,\n"
            "TikTok, Instagram and more. Spotify and Apple Music are copy protected."
        )
        self.url.returnPressed.connect(self.fetch_info)
        paste = QPushButton("Paste")
        paste.setToolTip("Paste a link from the clipboard")
        paste.clicked.connect(self.paste_from_clipboard)
        row.addWidget(self.url, 1)
        row.addWidget(paste)
        lay.addLayout(row)

        find_row = QHBoxLayout()
        self.source = QComboBox()
        self.source.addItems(list(downloader.SEARCH_SOURCES))
        self.source.setToolTip("Where to search when you type a name")
        self.info_btn = QPushButton("Search / Get info")
        self.info_btn.clicked.connect(self.fetch_info)
        find_row.addWidget(self.source)
        find_row.addWidget(self.info_btn, 1)
        lay.addLayout(find_row)

        self.results = QListWidget()
        self.results.setMinimumHeight(160)
        self.results.setWordWrap(True)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setToolTip("Click a result, then Download audio")
        self.results.itemClicked.connect(self._pick_result)
        self.results.hide()
        lay.addWidget(self.results)

        self.card = QFrame()
        self.card.setProperty("role", "card")
        cl = QHBoxLayout(self.card)
        self.thumb = QLabel()
        self.thumb.setFixedSize(96, 54)
        self.thumb.setScaledContents(True)
        self.thumb_text = QVBoxLayout()
        self.title_lbl = QLabel()
        self.title_lbl.setWordWrap(True)
        self.title_lbl.setProperty("role", "heading")
        self.meta_lbl = QLabel()
        self.meta_lbl.setProperty("role", "muted")
        self.meta_lbl.setWordWrap(True)
        self.thumb_text.addWidget(self.title_lbl)
        self.thumb_text.addWidget(self.meta_lbl)
        cl.addWidget(self.thumb)
        cl.addLayout(self.thumb_text, 1)
        self.card.hide()
        lay.addWidget(self.card)

        self.part = QCheckBox("Only grab part of it")
        self.part.toggled.connect(lambda on: self.range_row.setVisible(on))
        lay.addWidget(self.part)
        self.range_row = QWidget()
        rl = QHBoxLayout(self.range_row)
        rl.setContentsMargins(0, 0, 0, 0)
        self.start_edit = QLineEdit()
        self.start_edit.setPlaceholderText("Start  e.g. 0:15")
        self.end_edit = QLineEdit()
        self.end_edit.setPlaceholderText("End  e.g. 0:45")
        rl.addWidget(self.start_edit)
        rl.addWidget(self.end_edit)
        self.range_row.hide()
        lay.addWidget(self.range_row)

        self.open_after = QCheckBox("Open in editor when done")
        self.open_after.setChecked(settings.open_after_download)
        self.open_after.toggled.connect(self._remember_open_after)
        lay.addWidget(self.open_after)

        self.download_btn = QPushButton("Download audio")
        self.download_btn.setProperty("variant", "primary")
        self.download_btn.clicked.connect(self.start_download)
        lay.addWidget(self.download_btn)

        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("")
        self.error.setProperty("role", "muted")
        self.error.hide()
        lay.addWidget(self.error)

        self.video_btn = QPushButton("Get audio from video files...")
        self.video_btn.setToolTip(
            "Save the sound of videos on this computer to your downloads (Music) folder.\n"
            "For a video online, paste its link above."
        )
        self.video_btn.clicked.connect(self.choose_videos)
        lay.addWidget(self.video_btn)

        self.clear_queue_btn = self._heading(
            lay, "Queue", "Remove finished and failed items. Running ones stay.", self.clear_queue
        )
        self.queue = QVBoxLayout()
        self.queue.setSpacing(6)
        lay.addLayout(self.queue)
        self.queue_empty = QLabel("Nothing downloading.")
        self.queue_empty.setProperty("role", "muted")
        lay.addWidget(self.queue_empty)

        self.clear_history_btn = self._heading(
            lay, "History", "Empty this list. Downloaded files are kept.", self.clear_history
        )
        self.history = QListWidget()
        self.history.setMinimumHeight(120)
        self.history.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.history.itemDoubleClicked.connect(self._open_history_item)
        self.history.setToolTip("Double click to open")
        lay.addWidget(self.history, 1)

        up = QHBoxLayout()
        self.version_lbl = QLabel(f"yt-dlp {downloader.downloader_version()}")
        self.version_lbl.setProperty("role", "muted")
        self.update_btn = QPushButton("Update downloader")
        self.update_btn.setToolTip("Sites change often. Update if downloads start failing.")
        self.update_btn.clicked.connect(self.update_downloader)
        up.addWidget(self.version_lbl, 1)
        up.addWidget(self.update_btn)
        lay.addLayout(up)

        notice = QLabel(NOTICE)
        notice.setWordWrap(True)
        notice.setProperty("role", "muted")
        lay.addWidget(notice)

        self.refresh_history()

    # ----- helpers -----
    def _heading(self, lay: QVBoxLayout, text: str, tip: str, clear: Callable[[], None]) -> QPushButton:
        """A section title with its Clear button on the right."""
        row = QHBoxLayout()
        label = QLabel(text)
        label.setProperty("role", "heading")
        button = QPushButton("Clear")
        button.setProperty("variant", "ghost")
        button.setToolTip(tip)
        button.clicked.connect(lambda: clear())
        row.addWidget(label, 1)
        row.addWidget(button)
        lay.addLayout(row)
        return button

    def _remember_open_after(self, on: bool) -> None:
        self.settings.open_after_download = on
        self.settings.save()

    def _show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def _cookies(self) -> Path | None:
        return Path(self.settings.cookies_file) if self.settings.cookies_file else None

    def paste_from_clipboard(self) -> None:
        url = downloader.find_url(QGuiApplication.clipboard().text())
        if url:
            self.url.setText(url)
            self.fetch_info()
        else:
            self._show_error("There's no link on the clipboard.")

    def autofill_from_clipboard(self) -> None:
        """Called when the panel is shown: pre-fill a link that is on the clipboard."""
        if not self.url.text():
            url = downloader.find_url(QGuiApplication.clipboard().text())
            if url:
                self.url.setText(url)

    def confirm_notice(self) -> bool:
        if self.settings.copyright_notice_seen:
            return True
        box = QMessageBox(self)
        box.setWindowTitle("Before you download")
        box.setText(NOTICE + "\n\nPlatforms may also flag unchanged copyrighted audio when you post it.")
        box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        dont = QCheckBox("Don't show this again")
        box.setCheckBox(dont)
        ok = box.exec() == QMessageBox.StandardButton.Ok
        if ok and dont.isChecked():
            self.settings.copyright_notice_seen = True
            self.settings.save()
        return ok

    # ----- info -----
    def fetch_info(self) -> None:
        url = self.url.text().strip()
        if not url:
            self._show_error("Type a name or paste a link first.")
            return
        if not downloader.find_url(url):
            self.search(url)
            return
        self._show_error("")
        self.info_btn.setEnabled(False)
        self.info_btn.setText("Looking up...")
        cookies = self._cookies()

        def work(_progress: Any, _cancel: Any) -> tuple[downloader.LinkInfo, bytes]:
            info = downloader.fetch_info(url, cookies)
            thumb = b""
            if info.thumbnail.startswith("http"):
                try:
                    with urllib.request.urlopen(info.thumbnail, timeout=8) as resp:  # noqa: S310
                        thumb = resp.read(2_000_000)
                except Exception:  # noqa: BLE001 - thumbnail is optional
                    thumb = b""
            return info, thumb

        job = Job("info", work)
        job.signals.finished.connect(self._info_ready)
        job.signals.failed.connect(self._info_failed)
        self._info_job = job
        self.jobs.start(job)

    # ----- search -----
    def search(self, query: str) -> None:
        self._show_error("")
        self.card.hide()
        self.results.hide()
        self.info_btn.setEnabled(False)
        self.info_btn.setText("Searching...")
        source = self.source.currentText()
        job = Job("search", lambda _p, _c: downloader.search(query, source))
        job.signals.finished.connect(self._search_ready)
        job.signals.failed.connect(self._info_failed)
        self._info_job = job
        self.jobs.start(job)

    def _search_ready(self, found: list[downloader.LinkInfo]) -> None:
        self._reset_info_btn()
        self.results.clear()
        for info in found:
            length = format_time(info.duration, False) if info.duration else ""
            meta = " · ".join(x for x in (info.uploader, length) if x)
            item = QListWidgetItem(f"{info.title or info.url}\n{meta}")
            item.setToolTip(info.url)
            item.setData(Qt.ItemDataRole.UserRole, info)
            self.results.addItem(item)
        self.results.setVisible(bool(found))
        if not found:
            self._show_error("Nothing found. Try other words or the other site.")

    def _pick_result(self, item: QListWidgetItem) -> None:
        info: downloader.LinkInfo = item.data(Qt.ItemDataRole.UserRole)
        self._info = info
        self.url.setText(info.url)
        self.title_lbl.setText(info.title or info.url)
        self.meta_lbl.setText(info.uploader)
        self.thumb.hide()
        self.card.show()
        self._show_error("")

    def _reset_info_btn(self) -> None:
        self.info_btn.setEnabled(True)
        self.info_btn.setText("Search / Get info")

    def _info_ready(self, result: tuple[downloader.LinkInfo, bytes]) -> None:
        info, thumb = result
        self._info = info
        self._reset_info_btn()
        self.title_lbl.setText(info.title or info.url)
        meta = " · ".join(
            x
            for x in (
                info.uploader,
                format_time(info.duration, False) if info.duration else "",
                info.extractor,
            )
            if x
        )
        self.meta_lbl.setText(meta)
        pm = QPixmap()
        if thumb and pm.loadFromData(thumb):
            self.thumb.setPixmap(pm)
            self.thumb.show()
        else:
            self.thumb.hide()
        self.card.show()

    def _info_failed(self, message: str, _details: str) -> None:
        self._reset_info_btn()
        self._show_error(message)

    # ----- download -----
    def start_download(self) -> None:
        url = self.url.text().strip()
        if not url:
            self._show_error("Type a name or paste a link first.")
            return
        if not downloader.find_url(url):
            self.search(url)
            return
        start = end = None
        if self.part.isChecked():
            try:
                start = parse_time(self.start_edit.text())
                end = parse_time(self.end_edit.text())
            except ValueError:
                self._show_error("Times should look like 15, 0:15 or 1:02:30.")
                return
            if start is not None and end is not None and end <= start:
                self._show_error("The end time must be after the start time.")
                return
        if not self.confirm_notice():
            return
        self._show_error("")
        title = self._info.title if self._info and self._info.url == url else url
        req = downloader.DownloadRequest(url, start, end, self._cookies())
        self._enqueue(req, title)
        self.url.clear()
        self.card.hide()
        self.results.hide()

    def _enqueue(self, req: downloader.DownloadRequest, title: str) -> None:
        item = QueueItem(title)
        self.queue.insertWidget(0, item)
        self.queue_empty.hide()
        out_dir = self.settings.downloads_path()

        def work(progress: Any, cancel: Any) -> downloader.DownloadResult:
            return downloader.download(req, out_dir, progress, cancel)

        job = Job("download", work)

        def on_progress(frac: float, text: str) -> None:
            item.bar.setValue(int(frac * 1000))
            item.status.setText(text or f"{frac:.0%}")

        def on_done(result: downloader.DownloadResult) -> None:
            item.set_state("done")
            item.bar.setValue(1000)
            item.status.setText("Done")
            item.title.setText(result.info.title or result.path.name)
            item.cancel_btn.hide()
            item.open_btn.show()
            item.open_btn.clicked.connect(lambda: self._open_result(result))
            self.refresh_history()
            self.downloaded.emit(result.path)
            if self.open_after.isChecked():
                self._open_result(result)

        def on_fail(message: str, _details: str) -> None:
            item.set_state("error")
            item.status.setText(message)
            item.status.setWordWrap(True)
            item.cancel_btn.hide()
            item.retry_btn.show()

        def retry() -> None:
            item.deleteLater()
            self._enqueue(req, title)

        job.signals.progress.connect(on_progress)
        job.signals.finished.connect(on_done)
        job.signals.failed.connect(on_fail)
        item.cancel_btn.clicked.connect(job.cancel)
        item.retry_btn.clicked.connect(retry)
        self.jobs.start(job)

    # ----- audio from local videos -----
    def choose_videos(self) -> None:
        patterns = " ".join(f"*{e}" for e in sorted(io.VIDEO_EXTENSIONS))
        names, _ = QFileDialog.getOpenFileNames(
            self,
            "Choose videos",
            self.settings.last_open_folder or str(Path.home()),
            f"Videos ({patterns});;All files (*)",
        )
        if names:
            self.settings.last_open_folder = str(Path(names[0]).parent)
            self.settings.save()
        for name in names:
            self.extract_video(Path(name))

    def extract_video(self, video: Path) -> None:
        item = QueueItem(video.name)
        item.status.setText("Getting audio...")
        item.cancel_btn.hide()
        self.queue.insertWidget(0, item)
        self.queue_empty.hide()
        out_dir = self.settings.downloads_path()

        def work(_progress: Any, _cancel: Any) -> downloader.DownloadResult:
            path = io.extract_audio(video, out_dir)
            info = downloader.LinkInfo(url=video.resolve().as_uri(), title=video.stem)
            result = downloader.DownloadResult(path, info)
            downloader.add_to_history(result)
            return result

        job = Job("extract", work)

        def on_done(result: downloader.DownloadResult) -> None:
            item.set_state("done")
            item.bar.setValue(1000)
            item.status.setText(f"Saved {result.path.name}")
            self.downloaded.emit(result.path)
            item.status.setWordWrap(True)
            item.open_btn.show()
            item.open_btn.clicked.connect(lambda: self._open_result(result))
            self.refresh_history()

        def on_fail(message: str, _details: str) -> None:
            item.set_state("error")
            item.status.setText(message)
            item.status.setWordWrap(True)

        job.signals.finished.connect(on_done)
        job.signals.failed.connect(on_fail)
        self.jobs.start(job)

    def _open_result(self, result: downloader.DownloadResult) -> None:
        src = SourceInfo(result.info.url, result.info.title, result.info.uploader, result.downloaded_at)
        self.openRequested.emit(result.path, src)

    # ----- history -----
    def refresh_history(self) -> None:
        self.history.clear()
        for entry in downloader.load_history()[:100]:
            title = entry.get("title") or Path(entry.get("path", "")).name
            item = QListWidgetItem(title)
            item.setToolTip(
                f"{entry.get('url', '')}\n{entry.get('path', '')}\n{entry.get('downloaded_at', '')}"
            )
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.history.addItem(item)

    def _open_history_item(self, item: QListWidgetItem) -> None:
        entry = item.data(Qt.ItemDataRole.UserRole) or {}
        path = Path(entry.get("path", ""))
        if not path.exists():
            self._show_error("That file has been moved or deleted.")
            return
        src = SourceInfo(
            entry.get("url", ""),
            entry.get("title", ""),
            entry.get("uploader", ""),
            entry.get("downloaded_at", ""),
        )
        self.openRequested.emit(path, src)

    # ----- clearing -----
    def clear_queue(self) -> None:
        for i in reversed(range(self.queue.count())):
            item = self.queue.itemAt(i).widget()
            if isinstance(item, QueueItem) and item.finished:
                self.queue.removeWidget(item)
                item.hide()
                item.deleteLater()
        self.queue_empty.setVisible(self.queue.count() == 0)

    def clear_history(self) -> None:
        if not self.history.count():
            return
        answer = QMessageBox.question(
            self, "Clear history", "Clear the download history? Your downloaded files are kept."
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        downloader.clear_history()
        self.refresh_history()

    # ----- updating -----
    def update_downloader(self) -> None:
        self.update_btn.setEnabled(False)
        self.update_btn.setText("Updating...")
        job = Job("update", lambda _p, _c: downloader.update_downloader())

        def done(msg: str) -> None:
            self.update_btn.setEnabled(True)
            self.update_btn.setText("Update downloader")
            self._show_error(msg)

        job.signals.finished.connect(done)
        job.signals.failed.connect(lambda m, _d: done("Update failed: " + m))
        self.jobs.start(job)
