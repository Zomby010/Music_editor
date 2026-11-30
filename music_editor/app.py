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


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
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
    if files and files[0].exists():
        window.open_path(files[0])
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
