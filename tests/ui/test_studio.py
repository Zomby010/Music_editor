"""Step 3 screens: beats, slicer, effects, pads, sequencer, timeline and projects."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import Qt

from music_editor.core import dsp, io
from music_editor.core.audio_buffer import AudioBuffer
from music_editor.core.project import Project
from music_editor.core.sampler import PadMode
from music_editor.services.settings import Settings
from music_editor.ui import studio
from music_editor.ui.main_window import MainWindow
from tests.conftest import sine
from tests.unit.test_beats_slicer import click_track, drum_loop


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
    w.project.tracks.clear()
    w.close()
    w.deleteLater()


def open_buf(window, qtbot, buf: AudioBuffer, tmp_path, name="loop.wav"):
    path = io.save(buf, tmp_path / name)
    window.open_path(path)
    qtbot.waitUntil(lambda: window.doc is not None, timeout=5000)
    return window


def test_tabs_and_docks_exist(window):
    tabs = window.center_tabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Editor", "Timeline", "Pads", "Sequencer"]
    assert window.dock_effects in window.right_docks and window.dock_slicer in window.right_docks
    for k in ("analyze", "tap_tempo", "record", "generate", "pitch_speed", "reduce_noise", "split_clip"):
        assert k in window.actions_by_name


def test_analyze_shows_bpm_and_grid(window, qtbot, tmp_path):
    open_buf(window, qtbot, click_track(120, seconds=6, rate=48_000), tmp_path)
    window.actions_by_name["analyze"].trigger()
    qtbot.waitUntil(lambda: window.beat_info is not None, timeout=10_000)
    assert abs(window.beat_info.bpm - 120) < 1.5
    assert "BPM" in window.transport.bpm_label.text()
    assert len(window.wave.beats) >= 10
    window.actions_by_name["bpm_half"].trigger()
    assert abs(window.beat_info.bpm - 60) < 1
    assert window.timeline.bpm.value() == pytest.approx(window.beat_info.bpm)


def test_slicer_finds_slices_and_sends_to_pads(window, qtbot, tmp_path):
    open_buf(window, qtbot, click_track(120, seconds=4, rate=48_000), tmp_path)
    window.slicer_panel.detect_btn.click()
    qtbot.waitUntil(lambda: len(window.slice_points) == 8, timeout=10_000)
    assert window.slicer_panel.slice_list.count() == 8
    assert window.wave.slice_edit
    window.wave.slices.pop()  # like a right click delete
    window.wave.slicesChanged.emit()
    assert window.slicer_panel.slice_list.count() == 7
    window.slicer_panel.to_pads_btn.click()
    assert window.center_tabs.currentIndex() == studio.TAB_PADS
    assert sum(not p.empty for p in window.kit.pads[:16]) == 7


def test_one_shots_to_pads(window, qtbot, tmp_path):
    open_buf(window, qtbot, drum_loop(48_000), tmp_path)
    window.slicer_panel.groups.setValue(3)
    window.slicer_panel.per_group.setValue(1)
    window.slicer_panel.find_btn.click()
    qtbot.waitUntil(lambda: window.slicer_panel.hit_list.count() == 3, timeout=10_000)
    window.slicer_panel.hits_pads_btn.click()
    names = {window.kit.pads[i].name.split("_")[0] for i in range(3)}
    assert names == {"Kick", "Snare", "HiHat"}


def test_effects_apply_is_undoable(window, qtbot, tmp_path):
    open_buf(window, qtbot, sine(440, seconds=1), tmp_path)
    before = window.doc.audio
    window.effects_panel.set_chain([dsp.make("gain", db=-6)])
    window.effects_panel.apply_btn.click()
    qtbot.waitUntil(lambda: window.doc.audio is not before, timeout=10_000)
    assert np.isclose(np.abs(window.doc.audio.samples).max(), 0.5 * 10 ** (-6 / 20), rtol=0.01)
    window.undo()
    assert window.doc.audio is before


def test_viral_preset_loads_into_rack(window):
    panel = window.effects_panel
    idx = panel.preset.findText("Lo-fi")
    assert idx > 0
    panel._load_preset(idx)
    assert [e.kind for e in panel.chain][:2] == ["bitcrush", "lowpass"]
    assert panel.cards.count() - 1 == len(panel.chain)


def test_pads_play_with_keys_and_hold(window, qtbot):
    window.kit.assign(4, "Q pad", sine(300, seconds=2))
    window.center_tabs.setCurrentIndex(studio.TAB_PADS)
    window.pads.refresh()
    window.pads.setFocus()
    qtbot.keyClick(window.pads, Qt.Key.Key_Q)
    assert window.player.voices.active >= 1
    window.player.voices.stop_all()
    window.kit.pads[4].mode = PadMode.LOOP
    window.pad_down(4)
    window.pad_up(4)
    out = np.zeros((48_000, 2), np.float32)
    window.player.voices.mix_into(out)
    assert window.player.voices.active == 0  # released and faded out


def test_r_key_on_pads_screen_plays_a_pad_not_record(window, qtbot, monkeypatch):
    opened = []
    monkeypatch.setattr(window, "record_dialog", lambda: opened.append(1))
    window.kit.assign(7, "R pad", sine(300, seconds=0.2))
    window.center_tabs.setCurrentIndex(studio.TAB_PADS)
    window.pads.setFocus()
    qtbot.keyClick(window.pads, Qt.Key.Key_R)
    assert not opened


def test_sequencer_to_timeline_and_timeline_undo(window, qtbot):
    window.kit.assign(0, "Kick", sine(60, seconds=0.2))
    seq = window.sequencer
    seq.pattern.toggle(0, 0)
    seq.pattern.toggle(0, 8)
    seq.track_btn.click()
    assert window.center_tabs.currentIndex() == studio.TAB_TIMELINE
    assert len(window.project.tracks) == 1 and len(window.project.tracks[0].clips) == 1
    window.undo()  # timeline undo while the timeline is shown
    assert window.project.tracks == []
    window.redo()
    assert len(window.project.tracks) == 1


def test_sequencer_playback_moves_step(window, qtbot):
    window.kit.assign(0, "Kick", sine(60, seconds=0.1))
    window.sequencer.pattern.toggle(0, 0)
    window.center_tabs.setCurrentIndex(studio.TAB_SEQ)
    window.toggle_play()
    assert window._play_target == "seq" and window.player.playing
    qtbot.wait(300)
    window._tick()
    assert window.sequencer.grid.playing_step is not None
    window.toggle_play()
    assert not window.player.playing


def test_timeline_from_editor_split_and_mixdown(window, qtbot, tmp_path):
    open_buf(window, qtbot, sine(440, seconds=2), tmp_path)
    window.send_to_timeline()
    proj = window.project
    clip = proj.tracks[0].clips[0]
    tl = window.timeline
    tl.view.selected_clip = clip.id
    tl.view.cursor = 48_000
    window.actions_by_name["split_clip"].trigger()
    assert len(proj.tracks[0].clips) == 2
    window.mixdown_to_editor()
    qtbot.waitUntil(lambda: window.doc is not None and window.doc.name.endswith("mix"), timeout=10_000)
    assert window.doc.audio.frames == 96_000


def test_project_save_and_open(window, qtbot, tmp_path, monkeypatch):
    open_buf(window, qtbot, sine(440, seconds=1), tmp_path)
    window.send_to_timeline()
    window.kit.assign(0, "Kick", sine(60, seconds=0.1))
    target = tmp_path / "Song.mep"
    monkeypatch.setattr(studio.QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    window.save_project(True)
    qtbot.waitUntil(lambda: (target / "project.json").exists(), timeout=10_000)
    assert (target / "kit" / "kit.json").exists()
    window.set_project(Project.load(target))
    assert len(window.project.tracks) == 1
    assert window.kit.pads[0].name == "Kick"


def test_generator_and_pitch_speed(window, qtbot, tmp_path, monkeypatch):
    from music_editor.ui.dialogs.studio_dialogs import GeneratorDialog, PitchSpeedDialog

    dlg = GeneratorDialog(48_000)
    for i in range(dlg.kind.count()):
        dlg.kind.setCurrentIndex(i)
        assert dlg.build().frames > 0
    open_buf(window, qtbot, sine(440, seconds=1), tmp_path)

    def fake_exec(self):
        self.mode.setCurrentIndex(self.mode.findData("vinyl"))
        self.speed.setValue(2.0)
        return True

    monkeypatch.setattr(PitchSpeedDialog, "exec", fake_exec)
    window.pitch_speed_dialog()
    qtbot.waitUntil(lambda: abs(window.doc.audio.frames - 24_000) <= 1, timeout=10_000)


def test_noise_reduction_uses_learned_noise(window, qtbot, tmp_path, monkeypatch):
    from music_editor.ui.dialogs.studio_dialogs import NoiseDialog

    rng = np.random.default_rng(0)
    noise = (rng.standard_normal((48_000, 1)) * 0.05).astype(np.float32).repeat(2, 1)
    tone = sine(440, seconds=1).samples * 0.5
    buf = AudioBuffer(np.vstack([noise[:24_000], tone + noise]), 48_000)
    open_buf(window, qtbot, buf, tmp_path)
    window.doc.set_selection(0, 24_000)
    window.learn_noise()
    assert window.noise_profile is not None
    monkeypatch.setattr(NoiseDialog, "exec", lambda self: True)
    before = window.doc.audio
    window.reduce_noise_dialog()
    qtbot.waitUntil(lambda: window.doc.audio is not before, timeout=10_000)
    head = window.doc.audio.samples[:20_000]
    assert np.sqrt(np.mean(head**2)) < 0.5 * np.sqrt(np.mean(noise[:20_000] ** 2))


def test_recorder_feed_and_count_in():
    from music_editor.services import recorder

    rec = recorder.Recorder(48_000)
    rec._skip = 100
    rec.feed(np.ones((300, 2), np.float32))
    out = rec.stop()
    assert out.frames == 200 and rec.level == 1.0
    clicks = recorder.click_track(120, 4, 48_000)
    assert clicks.frames == 4 * 24_000


def test_midi_optional():
    from music_editor.services import midi

    ok, why = midi.available()
    assert ok or "MIDI" in why
    assert midi.note_to_pad(36) == 0 and midi.note_to_pad(51) == 15 and midi.note_to_pad(20) is None


def test_effects_on_timeline_track_are_non_destructive(window, qtbot, tmp_path):
    open_buf(window, qtbot, sine(440, seconds=1), tmp_path)
    window.send_to_timeline()
    panel = window.effects_panel
    panel.target.setCurrentIndex(panel.target.findData("track"))
    panel.set_chain([dsp.make("gain", db=-6)])
    panel.apply_btn.click()
    track = window.project.tracks[0]
    assert [e.kind for e in track.effects] == ["gain"]
    mix = window.project.mixdown()
    assert np.isclose(np.abs(mix.samples).max(), 0.5 * 10 ** (-6 / 20), rtol=0.02)
    window.center_tabs.setCurrentIndex(studio.TAB_TIMELINE)
    window.undo()
    assert window.project.tracks[0].effects == []
