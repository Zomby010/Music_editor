"""Run slow work off the UI thread and report back with Qt signals."""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable
from threading import Event
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

log = logging.getLogger(__name__)


class JobSignals(QObject):
    progress = Signal(float, str)
    finished = Signal(object)
    failed = Signal(str, str)  # user message, technical details


class Job(QRunnable):
    """Wraps fn(progress, cancel) -> result. `progress(fraction, text)` may be called from the worker."""

    def __init__(self, name: str, fn: Callable[[Callable[[float, str], None], Event], Any]) -> None:
        super().__init__()
        self.name = name
        self.fn = fn
        self.cancel_event = Event()
        self.signals = JobSignals()
        self.setAutoDelete(False)

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            result = self.fn(lambda f, t="": self.signals.progress.emit(float(f), t), self.cancel_event)
        except Exception as exc:  # noqa: BLE001
            log.exception("Job %s failed", self.name)
            self.signals.failed.emit(str(exc) or type(exc).__name__, traceback.format_exc())
            return
        self.signals.finished.emit(result)


class JobRunner(QObject):
    """Keeps running jobs alive and lets the UI list and cancel them."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pool = QThreadPool.globalInstance()
        self.jobs: list[Job] = []

    def start(self, job: Job) -> Job:
        self.jobs.append(job)
        job.signals.finished.connect(lambda _=None, j=job: self._done(j))
        job.signals.failed.connect(lambda *_a, j=job: self._done(j))
        self.pool.start(job)
        self.changed.emit()
        return job

    def _done(self, job: Job) -> None:
        if job in self.jobs:
            self.jobs.remove(job)
        self.changed.emit()

    def wait(self, ms: int = 5000) -> bool:
        return self.pool.waitForDone(ms)
