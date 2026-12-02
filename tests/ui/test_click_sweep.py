"""Click-through sweep: trigger every action and poke every clickable control in the app.

Modal dialogs, file pickers, message boxes and OS calls are stubbed so the sweep never blocks and
never touches the network. Anything that raises inside a Qt slot fails the test (pytest-qt captures
those), and Qt warnings are collected and asserted empty.

Each phase runs once with no file open and once with audio open, with every panel visible.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import shiboken6
from PySide6.QtCore import QPoint, Qt, QtMsgType, qInstallMessageHandler
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMenu,
    QMessageBox,
    QSlider,
    QTabBar,
    QTabWidget,
    QWidget,
)

from music_editor.core import io
from music_editor.services.settings import Settings
from music_editor.ui.main_window import MainWindow
from tests.conftest import sine
from tests.unit.test_beats_slicer import drum_loop

# Actions that must not run in a generic sweep: they end the session or need the network/model downloads.
# They get their own dedicated checks below.
SKIP_ACTIONS = {"quit", "close", "install_ai"}


@pytest.fixture
def qt_warnings():
    seen: list[str] = []

    def handler(mode, _ctx, message):
        if mode in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            if "This plugin does not support" in message:  # offscreen/xcb platform noise, not an app bug
                return
            seen.append(message)

    previous = qInstallMessageHandler(handler)
    yield seen
    qInstallMessageHandler(previous)


@pytest.fixture
def stubbed(monkeypatch, tmp_path):
    """Replace everything that blocks or reaches outside the process."""
    log: dict[str, list] = {"dialogs": [], "files": []}
    (tmp_path / "pick").mkdir()
    audio = io.save(sine(330, seconds=2), tmp_path / "pick" / "pick.wav")

    def fake_exec(self, *a, **k):
        log["dialogs"].append(type(self).__name__)
        # Click every control inside the dialog (except the buttons that close it), then accept.
        for b in self.findChildren(QAbstractButton):
            if not shiboken6.isValid(b) or not b.isEnabled() or not b.isVisibleTo(self):
                continue
            if b.text().replace("&", "").lower() in {"cancel", "close", "ok", "save", "apply"}:
                continue
            b.click()
        return QDialog.DialogCode.Accepted.value if isinstance(self, QDialog) else 1

    monkeypatch.setattr(QDialog, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.StandardButton.Ok)
    for name in ("question", "information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(QMessageBox, "about", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QMenu, "exec", lambda self, *a, **k: None)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(audio), "")))
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: ([str(audio)], "")))
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(tmp_path / "out.wav"), ""))
    )
    monkeypatch.setattr(
        QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path / "pick"))
    )
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("sweep", True)))
    monkeypatch.setattr(QInputDialog, "getDouble", staticmethod(lambda *a, **k: (1.0, True)))
    monkeypatch.setattr(QInputDialog, "getInt", staticmethod(lambda *a, **k: (1, True)))
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", staticmethod(lambda *a, **k: True))
    monkeypatch.setattr(
        "music_editor.ui.main_window.QDesktopServices.openUrl", staticmethod(lambda *a, **k: True)
    )
    log["audio"] = audio
    _stub_audio_devices(monkeypatch)
    _stub_network(monkeypatch, tmp_path, audio)
    return log


def _stub_audio_devices(monkeypatch):
    """Never open a real PortAudio stream: with no device the callback thread segfaults."""
    import sys
    import types

    class FakeStream:
        def __init__(self, *a, **k):
            pass

        def start(self):
            pass

        def stop(self):
            pass

        def close(self):
            pass

    try:
        import sounddevice as sd
    except Exception:  # PortAudio can fail at import time on headless machines (e.g. CI)
        sd = types.ModuleType("sounddevice")
        sd.query_devices = lambda *a, **k: []  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "sounddevice", sd)
    for name in ("Stream", "InputStream", "OutputStream"):
        monkeypatch.setattr(sd, name, FakeStream, raising=False)


def _stub_network(monkeypatch, tmp_path, audio):
    """Fake every service that would touch the internet, pip, or the user's real environment."""
    from music_editor.services import ai, downloader, updates

    def info(url="https://example.com/v"):
        return downloader.LinkInfo(url, "Fake song", "Fake artist", 30.0, "", "generic")

    monkeypatch.setattr(downloader, "fetch_info", lambda url, cookies_file=None: info(url))
    monkeypatch.setattr(
        downloader, "search", lambda q, source="YouTube", limit=10: [info(), info("https://example.com/b")]
    )

    def fake_download(req, out_dir=None, progress=None, cancel=None):
        import shutil

        out = Path(out_dir or tmp_path / "dl")
        out.mkdir(parents=True, exist_ok=True)
        dest = out / "Fake song.wav"
        shutil.copy(audio, dest)
        if progress:
            progress(1.0, "Done")
        return downloader.DownloadResult(dest, info(req.url))

    monkeypatch.setattr(downloader, "download", fake_download)
    monkeypatch.setattr(downloader, "update_downloader", lambda: "Downloader updated (fake).")
    monkeypatch.setattr(
        updates,
        "check",
        lambda timeout=10.0: updates.UpdateInfo("0.0.1", "9.9.9", "https://example.com", "notes"),
    )
    monkeypatch.setattr(
        ai, "install_ai_pack", lambda gpu=False, progress=None, cancel=None: "AI Pack installed (fake)."
    )
    monkeypatch.setattr(ai, "install_ai_pack_zip", lambda *a, **k: "fake")
    monkeypatch.setattr(ai, "download_model", lambda spec, progress=None, cancel=None: "fake")


@pytest.fixture
def window(qtbot, stubbed):
    s = Settings()
    s.copyright_notice_seen = True
    w = MainWindow(s)
    w.resize(1920, 1080)  # wide enough that every dock is visible at once
    w.show()
    qtbot.waitExposed(w)
    w.apply_breakpoint(force=True)
    yield w
    w.jobs.wait(10_000)
    if w.doc:
        w.doc.modified = False
    w.project.tracks.clear()
    w.close()
    w.deleteLater()


def _settle(window, qtbot, ms: int = 30) -> None:
    window.jobs.wait(15_000)
    qtbot.wait(ms)


def _alive(w) -> bool:
    return shiboken6.isValid(w)


def poke_controls(window, qtbot, root: QWidget | None = None) -> dict[str, int]:
    """Click every button, step every combo, nudge every slider/spin box, visit every tab."""
    root = root or window
    counts = {"buttons": 0, "combos": 0, "sliders": 0, "spins": 0, "tabs": 0, "edits": 0}

    for tabs in root.findChildren(QTabWidget):
        if not _alive(tabs):
            continue
        for i in range(tabs.count()):
            if tabs.isTabEnabled(i):
                tabs.setCurrentIndex(i)
                counts["tabs"] += 1
                _settle(window, qtbot, 5)
    for bar in root.findChildren(QTabBar):
        if not _alive(bar):
            continue
        for i in range(bar.count()):
            bar.setCurrentIndex(i)
        bar.setCurrentIndex(0)

    for combo in root.findChildren(QComboBox):
        if not _alive(combo) or not combo.isEnabled():
            continue
        original = combo.currentIndex()
        for i in range(combo.count()):
            combo.setCurrentIndex(i)
            counts["combos"] += 1
        combo.setCurrentIndex(original)

    for slider in root.findChildren(QSlider):
        if not _alive(slider) or not slider.isEnabled():
            continue
        original = slider.value()
        for v in (slider.minimum(), slider.maximum(), (slider.minimum() + slider.maximum()) // 2, original):
            slider.setValue(v)
            counts["sliders"] += 1

    for spin in root.findChildren(QAbstractSpinBox):
        if not _alive(spin) or not spin.isEnabled():
            continue
        spin.stepUp()
        spin.stepDown()
        spin.setValue(spin.minimum()) if hasattr(spin, "setValue") else None
        spin.setValue(spin.maximum()) if hasattr(spin, "setValue") else None
        counts["spins"] += 1

    for edit in root.findChildren(QLineEdit):
        if not _alive(edit) or not edit.isEnabled() or edit.isReadOnly():
            continue
        keep = edit.text()
        edit.setText("sweep test")
        edit.setText(keep)
        counts["edits"] += 1

    for btn in root.findChildren(QAbstractButton):
        if not _alive(btn) or not btn.isEnabled() or not btn.isVisibleTo(window):
            continue
        # The window's own close button and the notice dismissals are fine to click.
        btn.click()
        counts["buttons"] += 1
        _settle(window, qtbot, 5)
    return counts


def trigger_all_actions(window, qtbot) -> list[str]:
    ran = []
    for name, act in list(window.actions_by_name.items()):
        if name in SKIP_ACTIONS or not _alive(act):
            continue
        if act.isCheckable():
            for state in (not act.isChecked(), act.isChecked()):
                act.setChecked(state)
        elif act.isEnabled():
            act.trigger()
        else:
            continue  # disabled: it can't be clicked in the real app either
        ran.append(name)
        _settle(window, qtbot, 5)
        if window.doc:
            window.doc.modified = False
    return ran


def walk_menus(window, qtbot) -> int:
    """Open every menu and fire every enabled entry the way a user clicking the menu bar would."""
    fired = 0
    seen: set[int] = set()

    def visit(menu: QMenu):
        nonlocal fired
        if id(menu) in seen:
            return
        seen.add(id(menu))
        menu.aboutToShow.emit()  # populates dynamic menus such as Open recent
        for act in menu.actions():
            if act.menu():
                visit(act.menu())
            elif act.isEnabled() and not act.isSeparator():
                if act.data() == "quit" or act.text().replace("&", "") in {"Quit", "Close file"}:
                    continue
                if act is window.actions_by_name.get("install_ai"):
                    continue
                act.trigger()
                fired += 1
                _settle(window, qtbot, 5)
                if window.doc:
                    window.doc.modified = False

    for top in window.menuBar().actions():
        if top.menu():
            visit(top.menu())
    return fired


def key_sweep(window, qtbot) -> None:
    """Press every shortcut the app registers through the real key path."""
    for name, act in list(window.actions_by_name.items()):
        if name in SKIP_ACTIONS or not _alive(act) or not act.isEnabled():
            continue
        for seq in act.shortcuts():
            if seq.isEmpty():
                continue
            qtbot.keyClick(window, seq[0].key(), seq[0].keyboardModifiers())
        _settle(window, qtbot, 2)
        if window.doc:
            window.doc.modified = False


# ------------------------------------------------------------------- phases
def test_sweep_without_a_file(window, qtbot, qt_warnings):
    ran = trigger_all_actions(window, qtbot)
    assert len(ran) > 40
    walk_menus(window, qtbot)
    counts = poke_controls(window, qtbot)
    assert counts["buttons"] > 20
    key_sweep(window, qtbot)
    assert qt_warnings == []


def test_sweep_with_a_file(window, qtbot, qt_warnings, tmp_path):
    window.open_path(
        io.save(drum_loop(), tmp_path / "loop.wav")
        if False
        else io.save(sine(220, seconds=4), tmp_path / "loop.wav")
    )
    qtbot.waitUntil(lambda: window.doc is not None, timeout=8000)
    window.doc.set_selection(1000, 40_000) if hasattr(window.doc, "set_selection") else None
    ran = trigger_all_actions(window, qtbot)
    assert len(ran) > 60
    # Everything above edits the file; reopen so the next passes start from clean audio.
    window.open_path(io.save(sine(220, seconds=4), tmp_path / "loop2.wav"), confirmed=True)
    qtbot.waitUntil(
        lambda: (
            window.doc is not None and window.doc.source_path == tmp_path / "loop2.wav"
            if hasattr(window.doc, "source_path")
            else True
        ),
        timeout=8000,
    )
    walk_menus(window, qtbot)
    counts = poke_controls(window, qtbot)
    assert counts["buttons"] > 40
    key_sweep(window, qtbot)
    assert qt_warnings == []


@pytest.mark.parametrize("tab", [0, 1, 2, 3])
def test_every_centre_tab_with_a_file(window, qtbot, qt_warnings, tmp_path, tab):
    window.open_path(io.save(sine(220, seconds=4), tmp_path / "loop.wav"))
    qtbot.waitUntil(lambda: window.doc is not None, timeout=8000)
    window.center_tabs.setCurrentIndex(tab)
    page = window.center_tabs.currentWidget()
    poke_controls(window, qtbot, page)
    assert qt_warnings == []


def test_waveform_mouse_and_wheel(window, qtbot, qt_warnings, tmp_path):
    window.open_path(io.save(sine(220, seconds=6), tmp_path / "loop.wav"))
    qtbot.waitUntil(lambda: window.doc is not None, timeout=8000)
    wave = window.wave
    w, h = wave.width(), wave.height()
    # click, drag-select, double click, right click, wheel zoom/scroll, in both views
    for spectro in (False, True):
        window.actions_by_name["spectrogram"].setChecked(spectro)
        qtbot.mouseClick(wave, Qt.MouseButton.LeftButton, pos=QPoint(w // 3, h // 2))
        qtbot.mousePress(wave, Qt.MouseButton.LeftButton, pos=QPoint(w // 4, h // 2))
        qtbot.mouseMove(wave, QPoint(w // 2, h // 2))
        qtbot.mouseRelease(wave, Qt.MouseButton.LeftButton, pos=QPoint(w // 2, h // 2))
        qtbot.mouseDClick(wave, Qt.MouseButton.LeftButton, pos=QPoint(w // 2, h // 2))
        qtbot.mouseClick(wave, Qt.MouseButton.RightButton, pos=QPoint(w // 2, h // 2))
        qtbot.mouseClick(wave, Qt.MouseButton.MiddleButton, pos=QPoint(w // 2, h // 2))
        for mods in (
            Qt.KeyboardModifier.NoModifier,
            Qt.KeyboardModifier.ControlModifier,
            Qt.KeyboardModifier.ShiftModifier,
        ):
            qtbot.wheel = None
            from PySide6.QtCore import QPointF
            from PySide6.QtGui import QWheelEvent

            for dy in (120, -120):
                ev = QWheelEvent(
                    QPointF(w // 2, h // 2),
                    QPointF(wave.mapToGlobal(QPoint(w // 2, h // 2))),
                    QPoint(0, 0),
                    QPoint(0, dy),
                    Qt.MouseButton.NoButton,
                    mods,
                    Qt.ScrollPhase.NoScrollPhase,
                    False,
                )
                wave.wheelEvent(ev)
    for key in (
        Qt.Key.Key_Left,
        Qt.Key.Key_Right,
        Qt.Key.Key_Up,
        Qt.Key.Key_Down,
        Qt.Key.Key_Plus,
        Qt.Key.Key_Minus,
    ):
        qtbot.keyClick(wave, key)
    assert qt_warnings == []


def test_close_and_quit_actions(window, qtbot, tmp_path):
    window.open_path(io.save(sine(220, seconds=2), tmp_path / "loop.wav"))
    qtbot.waitUntil(lambda: window.doc is not None, timeout=8000)
    window.actions_by_name["close"].trigger()
    assert window.doc is None
    window.actions_by_name["quit"].trigger()
    assert not window.isVisible()


def test_install_ai_dialog_opens(window, qtbot, stubbed):
    window.actions_by_name["install_ai"].trigger()
    assert "InstallAIPackDialog" in stubbed["dialogs"]
