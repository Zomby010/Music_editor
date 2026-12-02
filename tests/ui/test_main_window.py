"""UI tests run offscreen (QT_QPA_PLATFORM=offscreen)."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt

from music_editor.core import io
from music_editor.services.settings import Settings
from music_editor.ui.icons import icon, names
from music_editor.ui.main_window import MainWindow
from music_editor.ui.theme.theme_loader import build_stylesheet, load_tokens
from tests.conftest import sine


@pytest.fixture
def window(qtbot, tmp_path):
    s = Settings()
    s.copyright_notice_seen = True
    w = MainWindow(s)
    w.resize(1366, 768)
    w.show()
    qtbot.waitExposed(w)
    yield w
    if w.doc:
        w.doc.modified = False
    w.close()
    w.deleteLater()


@pytest.fixture
def opened(window, qtbot, tmp_path):
    path = io.save(sine(440, seconds=3), tmp_path / "tone.wav")
    window.open_path(path)
    qtbot.waitUntil(lambda: window.doc is not None, timeout=5000)
    return window


def test_theme_has_no_missing_tokens():
    for mode in ("dark", "light"):
        for scale in (0.8, 1.0, 1.5):
            css = build_stylesheet(load_tokens(mode, scale))
            assert "{{" not in css


def test_all_icons_render(qapp):
    for n in names():
        assert not icon(n).isNull()


def test_every_action_is_reachable(window):
    menu_actions = set()
    for top in window.menuBar().actions():
        stack = [top.menu()]
        while stack:
            m = stack.pop()
            for a in m.actions():
                menu_actions.add(a)
                if a.menu():
                    stack.append(a.menu())
    missing = [
        n
        for n, a in window.actions_by_name.items()
        if a not in menu_actions and not a.shortcut().toString() and not n.startswith("curve_")
    ]
    assert missing == []


@pytest.mark.parametrize(
    "size,left,right", [((1920, 1080), True, True), ((1366, 768), False, True), ((1100, 700), False, False)]
)
def test_docks_collapse_by_width(window, qtbot, size, left, right):
    window.resize(*size)
    qtbot.wait(50)
    window.apply_breakpoint(force=True)
    assert window.dock_download.isVisible() is left
    assert window.dock_inspector.isVisible() is right
    assert window.left_strip.isVisible() is (not left)
    assert window.right_strip.isVisible() is (not right)


@pytest.mark.parametrize("size", [(1280, 720), (1366, 768), (1920, 1080)])
def test_nothing_cut_off(window, qtbot, size):
    window.resize(*size)
    qtbot.wait(50)
    window.apply_breakpoint(force=True)
    assert window.width() <= size[0] + 1
    for w in (window.transport.time_label, window.transport.speed, window.wave):
        geo = w.geometry()
        top_left = w.mapTo(window, QPoint(0, 0))
        assert top_left.x() >= 0 and top_left.x() + geo.width() <= window.width() + 1, w


def test_open_select_cut_undo(opened, qtbot):
    w = opened
    doc = w.doc
    n = doc.audio.frames
    doc.set_selection(48_000, 96_000)
    w.update_actions()
    w.actions_by_name["cut"].trigger()
    assert doc.audio.frames == n - 48_000
    assert w.clipboard is not None and w.clipboard.frames == 48_000
    w.actions_by_name["undo"].trigger()
    assert doc.audio.frames == n
    w.actions_by_name["redo"].trigger()
    assert doc.audio.frames == n - 48_000
    assert w.history_panel.list.count() == 2


def test_mouse_drag_selects(opened, qtbot):
    w = opened
    wave = w.wave
    y = wave.height() // 2
    qtbot.mousePress(wave, Qt.MouseButton.LeftButton, pos=QPoint(100, y))
    qtbot.mouseMove(wave, QPoint(300, y))
    qtbot.mouseRelease(wave, Qt.MouseButton.LeftButton, pos=QPoint(300, y))
    sel = w.doc.selection
    assert not sel.empty and sel.start < sel.end


def test_zoom_and_scroll(opened):
    wave = opened.wave
    fit = wave.frames_per_px
    wave.zoom(0.25)
    assert wave.frames_per_px < fit
    wave.scroll_px(100)
    assert wave.view_start > 0
    wave.zoom_fit()
    assert wave.view_start == 0


def test_edits_from_menu(opened):
    w = opened
    doc = w.doc
    before = doc.audio.samples.copy()
    for name in ("fade_in", "fade_out", "normalize", "reverse", "invert"):
        w.actions_by_name[name].trigger()
    assert doc.history.index == 5
    assert not np.array_equal(before, doc.audio.samples)
    w.actions_by_name["to_mono"].trigger()
    assert doc.audio.channels == 1


def test_markers_regions_and_export(opened, tmp_path, monkeypatch):
    w = opened
    w.actions_by_name["add_marker"].trigger()
    w.doc.set_selection(0, 24_000)
    w.actions_by_name["add_region"].trigger()
    assert len(w.doc.markers) == 1 and len(w.doc.regions) == 1
    assert w.markers_panel.list.count() == 2

    from music_editor.ui.dialogs import export_dialog

    def fake_exec(self):
        self.scope.setCurrentIndex(self.scope.findData("regions"))
        self.path_edit.setText(str(tmp_path / "out"))
        return export_dialog.ExportDialog.DialogCode.Accepted

    monkeypatch.setattr(export_dialog.ExportDialog, "exec", fake_exec)
    assert w.export_dialog("regions")
    w.jobs.wait(10_000)
    files = list((tmp_path / "out").glob("*.wav"))
    assert len(files) == 1 and io.load(files[0]).frames == 24_000


def test_theme_switch_live(window):
    window.settings.theme = "light"
    window.apply_appearance()
    assert window.tokens["bg"] == load_tokens("light")["bg"]
    window.settings.ui_scale = 1.25
    window.apply_appearance()
    assert window.tokens["font_size"] == str(round(13 * 1.25))


def test_focus_mode_hides_panels(window, qtbot):
    window.resize(1920, 1080)
    window.apply_breakpoint(force=True)
    window.actions_by_name["focus"].setChecked(True)
    assert not window.dock_inspector.isVisible()
    window.actions_by_name["focus"].setChecked(False)
    assert window.dock_inspector.isVisible()


def test_command_palette_filters(window):
    from music_editor.ui.dialogs.command_palette import CommandPalette

    pal = CommandPalette(list(window.actions_by_name.values()), window)
    pal.search.setText("reset lay")
    texts = [pal.list.item(i).text() for i in range(pal.list.count())]
    assert texts == ["Reset layout"]
    pal.search.setText("zoom")  # disabled until a file is open
    assert pal.list.count() == 0


def test_downloader_parse_time():
    from music_editor.ui.panels.downloader_panel import parse_time

    assert parse_time("75") == 75
    assert parse_time("1:15") == 75
    assert parse_time("0:01:15.5") == 75.5
    assert parse_time("") is None
    with pytest.raises(ValueError):
        parse_time("abc")


def test_split_flow_fills_stems_panel(opened, qtbot, monkeypatch):
    from music_editor.services import ai

    w = opened
    buf = w.doc.audio
    fake = ai.SplitResult(
        {"Vocals": buf.with_samples(buf.samples * 0.3), "Drums": buf.with_samples(buf.samples * 0.7)},
        "Fake model",
    )
    monkeypatch.setattr(ai, "ai_pack_installed", lambda: True)
    monkeypatch.setattr(ai, "split", lambda req, p=None, c=None: fake)
    w.run_split(buf, "tone", ai.Mode.TWO)
    qtbot.waitUntil(lambda: len(w.stems_panel.stems) == 2, timeout=5000)
    assert "2 stems" in w.stems_panel.header.text()
    # Open one stem as a new document
    w.doc.modified = False
    w.stems_panel.openStem.emit("tone - Vocals", fake.stems["Vocals"])
    assert w.doc.name == "tone - Vocals"


def test_remove_vocals_is_undoable(opened, qtbot, monkeypatch):
    from music_editor.services import ai

    w = opened
    buf = w.doc.audio
    beat = buf.with_samples(buf.samples * 0.5)
    fake = ai.SplitResult({"Vocals": buf, "Instrumental": beat}, "Fake")
    monkeypatch.setattr(ai, "ai_pack_installed", lambda: True)
    monkeypatch.setattr(ai, "split", lambda req, p=None, c=None: fake)
    w.actions_by_name["remove_vocals"].trigger()
    qtbot.waitUntil(lambda: w.doc.history.can_undo(), timeout=5000)
    assert np.allclose(w.doc.audio.samples, beat.samples)
    w.actions_by_name["undo"].trigger()
    assert np.allclose(w.doc.audio.samples, buf.samples)


def test_split_dialog_estimates(qapp):
    from music_editor.services.jobs import JobRunner
    from music_editor.ui.dialogs.ai_dialogs import ModelManagerDialog, SplitDialog

    d = SplitDialog(180, 20)
    assert "About" in d.info.text()
    mode, quality, device, sel = d.choice()
    assert sel and device == "auto"
    m = ModelManagerDialog(JobRunner())
    assert m.table.rowCount() >= 8


def test_clear_queue_and_history(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from music_editor.services import downloader
    from music_editor.ui.panels.downloader_panel import QueueItem

    panel = window.downloader
    song = tmp_path / "song.wav"
    song.write_bytes(b"x")
    downloader.add_to_history(downloader.DownloadResult(song, downloader.LinkInfo(url="u", title="Song")))
    panel.refresh_history()

    running, done = QueueItem("running"), QueueItem("done")
    done.set_state("done")
    panel.queue.addWidget(running)
    panel.queue.addWidget(done)
    panel.clear_queue()
    assert [panel.queue.itemAt(i).widget() for i in range(panel.queue.count())] == [running]

    monkeypatch.setattr(QMessageBox, "question", lambda *_a: QMessageBox.StandardButton.No)
    panel.clear_history()
    assert panel.history.count() == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: QMessageBox.StandardButton.Yes)
    panel.clear_history()
    assert panel.history.count() == 0 and downloader.load_history() == []
    assert song.exists()
