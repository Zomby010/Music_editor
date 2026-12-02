"""Step 4 screens: export presets and tags, batch export, the sound library and the update check."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from music_editor.core import io, metadata, render
from music_editor.core.io import ExportFormat
from music_editor.services import updates
from music_editor.services.settings import Settings
from music_editor.ui.dialogs import export_dialog
from music_editor.ui.dialogs.export_dialog import BatchExportDialog, ExportDialog
from music_editor.ui.main_window import MainWindow
from tests.conftest import sine


@pytest.fixture
def window(qtbot):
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
    path = io.save(sine(440, seconds=3, amp=0.2), tmp_path / "tone.wav")
    window.open_path(path)
    qtbot.waitUntil(lambda: window.doc is not None, timeout=5000)
    return window


def test_choosing_a_preset_fills_the_form(qtbot, tmp_path):
    dlg = ExportDialog(Settings(), "song", True, True, audio=sine(seconds=2))
    qtbot.addWidget(dlg)
    assert "LUFS integrated" in dlg.report.text()
    dlg.preset.setCurrentIndex(dlg.preset.findData("TikTok / Reels / Shorts 30s"))
    p = dlg.current_preset()
    assert p.fmt is ExportFormat.MP3 and p.max_seconds == 30 and p.lufs == -14 and p.true_peak == -1
    assert not dlg.note.isHidden()
    dlg.preset.setCurrentIndex(dlg.preset.findData("Clipping editor"))
    p = dlg.current_preset()
    assert p.fmt is ExportFormat.WAV and p.sidecar and p.sample_rate == 48_000 and p.max_seconds is None
    assert dlg.pattern.text() == "{project}_{region}_{date}"


def test_save_custom_preset(qtbot, monkeypatch):
    dlg = ExportDialog(Settings(), "song", False, False)
    qtbot.addWidget(dlg)
    dlg.normalize.setChecked(True)
    dlg.lufs.setValue(-9)
    monkeypatch.setattr(export_dialog.QInputDialog, "getText", lambda *a, **k: ("Loud one", True))
    dlg._save_preset()
    saved = render.load_user_presets(export_dialog.export_presets_dir())
    assert [p.name for p in saved] == ["Loud one"] and saved[0].lufs == -9
    again = ExportDialog(Settings(), "song", False, False)
    qtbot.addWidget(again)
    assert again.preset.findData("Loud one") > 0


def test_export_with_preset_tags_and_sidecar(opened, tmp_path, monkeypatch, qtbot):
    w = opened
    w.doc.set_selection(0, 48_000)
    w.add_region()

    def fake_exec(self):
        self.preset.setCurrentIndex(self.preset.findData("Clipping editor"))
        self.scope.setCurrentIndex(self.scope.findData("regions"))
        self.path_edit.setText(str(tmp_path / "handoff"))
        self.tags["artist"].setText("Free")
        return ExportDialog.DialogCode.Accepted

    monkeypatch.setattr(ExportDialog, "exec", fake_exec)
    assert w.export_dialog("regions")
    w.jobs.wait(20_000)
    qtbot.waitUntil(lambda: getattr(w, "last_export", None) is not None, timeout=5000)
    wavs = list((tmp_path / "handoff").glob("*.wav"))
    assert len(wavs) == 1 and wavs[0].name.startswith("tone_")
    side = json.loads(wavs[0].with_suffix(".wav.json").read_text(encoding="utf-8"))
    assert side["duration"] == pytest.approx(1.0)
    assert metadata.read(wavs[0])["artist"] == "Free"
    assert w.settings.metadata["tone"]["artist"] == "Free"
    assert w.settings.handoff_folder == str(tmp_path / "handoff")
    assert "Before" in w.last_export.summary()


def test_batch_export_regions(opened, tmp_path, monkeypatch):
    w = opened
    for s, e in ((0, 24_000), (24_000, 72_000)):
        w.doc.set_selection(s, e)
        w.add_region()

    def fake_exec(self):
        self.source.setCurrentIndex(self.source.findData("regions"))
        self.preset.setCurrentIndex(self.preset.findData("SoundCloud (lossless)"))
        self.out_folder.setText(str(tmp_path / "batch"))
        return BatchExportDialog.DialogCode.Accepted

    monkeypatch.setattr(BatchExportDialog, "exec", fake_exec)
    assert w.batch_export()
    w.jobs.wait(20_000)
    assert len(list((tmp_path / "batch").glob("*.flac"))) == 2


def test_batch_export_folder(window, tmp_path, monkeypatch):
    src = tmp_path / "in"
    src.mkdir()
    for n in ("a", "b"):
        io.save(sine(seconds=0.5), src / n)

    def fake_exec(self):
        self.source.setCurrentIndex(self.source.findData("folder"))
        self.in_folder.setText(str(src))
        self.preset.setCurrentIndex(self.preset.findData("YouTube"))
        self.out_folder.setText(str(tmp_path / "out"))
        return BatchExportDialog.DialogCode.Accepted

    monkeypatch.setattr(BatchExportDialog, "exec", fake_exec)
    assert window.batch_export()
    window.jobs.wait(20_000)
    assert sorted(p.name for p in (tmp_path / "out").glob("*.m4a")) == ["a.m4a", "b.m4a"]


def test_library_scan_search_and_preview(window, qtbot, tmp_path, monkeypatch):
    folder = tmp_path / "sounds"
    folder.mkdir()
    io.save(sine(440, seconds=0.4), folder / "zap")
    io.save(sine(220, seconds=0.4), folder / "boom")
    lib = window.library
    lib.add_folder(folder)
    window.library_rescan()
    window.jobs.wait(20_000)
    qtbot.waitUntil(lambda: window.library_panel.table.rowCount() == 2, timeout=5000)
    panel = window.library_panel
    panel.search.setText("zap")
    assert panel.table.rowCount() == 1
    assert panel.table.item(0, 1).text() == "zap"
    panel.table.selectRow(0)
    urls = panel.table.mimeData([]).urls()
    assert [Path(u.toLocalFile()) for u in urls] == [(folder / "zap.wav").resolve()]
    played = []
    monkeypatch.setattr(window.player, "play", lambda buf, start=0: played.append(buf))
    panel._clicked(0, 1)
    window.jobs.wait(5000)
    qtbot.waitUntil(lambda: bool(played), timeout=5000)
    assert played[0].duration == pytest.approx(0.4, abs=0.01)


def test_downloads_and_exports_join_library(window, qtbot, tmp_path):
    f = io.save(sine(seconds=0.5), tmp_path / "dl")
    window.downloader.downloaded.emit(f)
    window.jobs.wait(10_000)
    qtbot.waitUntil(lambda: window.library_panel.table.rowCount() == 1, timeout=5000)
    assert window.library.count() == 1


def test_check_updates_reports(window, monkeypatch):
    shown = []
    monkeypatch.setattr(
        updates, "check", lambda: updates.UpdateInfo(current="0.4.0", latest="0.4.0", url="", notes="")
    )
    from music_editor.ui import library_ui

    monkeypatch.setattr(library_ui.QMessageBox, "information", lambda *a: shown.append(a[2]))
    window.check_updates()
    window.jobs.wait(5000)
    from PySide6.QtCore import QCoreApplication

    for _ in range(20):
        QCoreApplication.processEvents()
        if shown:
            break
    assert shown and "latest version" in shown[0]


def test_new_actions_present(window):
    for k in ("batch_export", "library", "library_add_folder", "check_updates"):
        assert k in window.actions_by_name
    assert window.dock_library in window.left_docks


def test_clear_library(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    song = tmp_path / "song.wav"
    song.write_bytes(b"x")
    window.library.add(song)
    window.library.add_folder(tmp_path)
    panel = window.library_panel
    panel.refresh()

    monkeypatch.setattr(QMessageBox, "question", lambda *_a: QMessageBox.StandardButton.No)
    panel.clear_library()
    assert window.library.count() == 1 and window.library.folders()

    monkeypatch.setattr(QMessageBox, "question", lambda *_a: QMessageBox.StandardButton.Yes)
    panel.clear_library()
    assert window.library.count() == 0 and window.library.folders() == []
    assert panel.table.rowCount() == 0 and song.exists()
