"""Entry point: logging, crash handler, fonts, theme and the main window."""

from __future__ import annotations

import logging
import logging.handlers
import sys
import traceback
from pathlib import Path
from types import TracebackType

from music_editor import config


def setup_logging() -> None:
    logs = config.logs_dir()
    logs.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        logs / "music-editor.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def install_crash_handler() -> None:
    """Show a friendly dialog instead of closing silently on an unexpected error."""

    def hook(exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> None:
        details = "".join(traceback.format_exception(exc_type, exc, tb))
        logging.getLogger("crash").error("Unhandled error\n%s", details)
        try:
            from PySide6.QtGui import QGuiApplication
            from PySide6.QtWidgets import QApplication, QMessageBox

            if QApplication.instance() is not None:
                box = QMessageBox()
                box.setIcon(QMessageBox.Icon.Critical)
                box.setWindowTitle("Something went wrong")
                box.setText(
                    "An unexpected error happened. Your work is autosaved every 2 minutes.\n\n"
                    f"{exc_type.__name__}: {exc}"
                )
                box.setDetailedText(details)
                copy_btn = box.addButton("Copy details", QMessageBox.ButtonRole.ActionRole)
                copy_btn.clicked.disconnect()
                copy_btn.clicked.connect(lambda: QGuiApplication.clipboard().setText(details))
                box.addButton(QMessageBox.StandardButton.Ok)
                box.exec()
        except Exception:  # noqa: BLE001
            sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook


def load_fonts() -> None:
    from PySide6.QtGui import QFontDatabase

    fonts = Path(__file__).parent / "resources" / "fonts"
    if fonts.is_dir():
        for f in fonts.glob("*.[ot]tf"):
            QFontDatabase.addApplicationFont(str(f))


def self_test() -> int:
    """Check the install works without opening a window. Used by the installers' smoke tests."""
    import tempfile

    import numpy as np

    from music_editor.core import io, render
    from music_editor.core.audio_buffer import AudioBuffer

    checks: list[tuple[str, bool, str]] = []

    def check(name: str, fn: object) -> None:
        try:
            detail = fn()  # type: ignore[operator]
            checks.append((name, True, str(detail or "")))
        except Exception as e:  # noqa: BLE001 - report every failure, keep going
            checks.append((name, False, f"{type(e).__name__}: {e}"))

    t = np.arange(48_000) / 48_000
    tone = AudioBuffer(
        np.repeat((0.3 * np.sin(2 * np.pi * 440 * t))[:, None], 2, 1).astype(np.float32), 48_000
    )

    def roundtrip() -> str:
        with tempfile.TemporaryDirectory() as d:
            out = io.save(tone, Path(d) / "test", io.ExportOptions(io.ExportFormat.WAV))
            back = io.load(out)
            return f"{back.duration:.2f} s"

    def mp3() -> str:
        with tempfile.TemporaryDirectory() as d:
            out = io.save(tone, Path(d) / "test", io.ExportOptions(io.ExportFormat.MP3))
            return f"{out.stat().st_size} bytes"

    check("FFmpeg", io.ffmpeg_path)
    check("WAV write and read", roundtrip)
    check("MP3 export", mp3)
    check("Loudness", lambda: render.loudness_report(tone).text())
    check("Qt", lambda: __import__("PySide6.QtWidgets").__version__)
    check("Effects (pedalboard)", lambda: __import__("pedalboard").__version__)
    check("Downloader (yt-dlp)", lambda: __import__("yt_dlp.version").version.__version__)

    def window() -> str:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from music_editor.ui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        w = MainWindow()
        title = w.windowTitle()
        w.player.close()
        w.library.close()
        w.deleteLater()
        app.processEvents()
        return title

    check("Main window", window)
    for name, ok, detail in checks:
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}")
    return 0 if all(ok for _, ok, _ in checks) else 1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    if "--version" in argv[1:]:
        print(f"{config.APP_NAME} {config.APP_VERSION}")
        return 0
    if "--self-test" in argv[1:]:
        return self_test()
    if len(argv) > 2 and argv[1] == "--separator-worker":
        from music_editor.services import ai, separator_worker

        ai.ensure_ai_path()
        return separator_worker.main([argv[0], argv[2]])
    setup_logging()
    install_crash_handler()
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setApplicationName(config.APP_NAME)
    app.setOrganizationName("MusicEditor")
    app.setApplicationVersion(config.APP_VERSION)
    load_fonts()

    from music_editor.ui.main_window import MainWindow

    window = MainWindow()
    window.show()
    files = [Path(a) for a in argv[1:] if not a.startswith("-")]
    from music_editor.core.project import is_project, project_folder

    if files and is_project(files[0]):
        window.open_project(project_folder(files[0]))
    elif files and files[0].exists():
        window.open_path(files[0])
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
