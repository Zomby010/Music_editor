"""Step 3 features for the main window: beats and key, slicer, effects, pads, sequencer, timeline,
recording, generators, pitch and speed, noise reduction.

Kept as a mixin so main_window.py stays readable. Everything heavy runs as a Job.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox, QTabWidget, QWidget

from music_editor import config
from music_editor.core import beats, dsp, edits, io, slicer
from music_editor.core.audio_buffer import AudioBuffer
from music_editor.core.beats import BeatInfo
from music_editor.core.project import Project
from music_editor.core.sampler import PADS_PER_BANK, Kit, Pad, PadMode, render_pad
from music_editor.core.sequencer import quantize, render_pattern, render_song
from music_editor.services import midi
from music_editor.services.jobs import Job
from music_editor.ui.dialogs.studio_dialogs import (
    GeneratorDialog,
    NoiseDialog,
    PitchSpeedDialog,
    RecordDialog,
    quietest_part,
)
from music_editor.ui.panels.effects_panel import EffectsPanel
from music_editor.ui.panels.pads_panel import PadsPanel
from music_editor.ui.panels.sequencer_panel import SequencerPanel
from music_editor.ui.panels.slicer_panel import SlicerPanel
from music_editor.ui.panels.timeline_panel import TimelinePanel

if TYPE_CHECKING:
    from music_editor.ui.main_window import MainWindow

AUDIO_FILTER = (
    "Audio and video (*.wav *.mp3 *.flac *.ogg *.opus *.m4a *.aac *.aiff *.aif *.mp4 *.mkv *.webm *.mov)"
    ";;All files (*)"
)

TAB_EDITOR, TAB_TIMELINE, TAB_PADS, TAB_SEQ = range(4)


def presets_dir() -> Path:
    return config.data_dir() / "presets"


def kits_dir() -> Path:
    return config.data_dir() / "kits"


def projects_dir() -> Path:
    return config.data_dir() / "projects"


class StudioMixin:
    """Mixed into MainWindow. `self` is the window."""

    # ================================================================ setup
    def _init_studio(self: MainWindow) -> None:
        self.project = Project()
        self.kit = Kit()
        self.beat_info: BeatInfo | None = None
        self.noise_profile: AudioBuffer | None = None
        self.taps: list[float] = []
        self.slice_points: list[int] = []
        self._play_target = "editor"
        self._play_offset = 0  # timeline frame where the current mix playback started
        self._seq_step_frames = 0.0
        self._seq_steps = 16
        self._seq_record = False
        self._fx_a: AudioBuffer | None = None  # processed preview
        self._fx_b: AudioBuffer | None = None  # original
        self.midi_in = midi.MidiInput()

    def _build_studio_actions(self: MainWindow) -> None:
        a = self._act
        a(
            "analyze",
            "Detect &BPM and key",
            self.analyze_beats,
            "Ctrl+B",
            "",
            "Find the tempo, beat grid and key",
        )
        a(
            "bpm_half",
            "Half tempo",
            lambda: self.scale_bpm(0.5),
            "",
            "",
            "The BPM was detected twice too fast",
        )
        a(
            "bpm_double",
            "Double tempo",
            lambda: self.scale_bpm(2.0),
            "",
            "",
            "The BPM was detected twice too slow",
        )
        a("tap_tempo", "&Tap tempo", self.tap_tempo, "T", "", "Tap along to the beat to set the BPM")
        a(
            "snap_beats",
            "Snap to &beats",
            self.toggle_snap_beats,
            "S",
            "",
            "Snap selections to the beat grid",
            True,
        )
        a("pitch_speed", "&Pitch and speed...", self.pitch_speed_dialog, "Ctrl+Shift+P")
        a("learn_noise", "&Learn noise from selection", self.learn_noise)
        a("reduce_noise", "Reduce &noise...", self.reduce_noise_dialog)
        a("generate", "&Generate sound...", self.generate_dialog, "", "", "Tones, 808s, risers, impacts")
        a("record", "&Record...", self.record_dialog, "R", "", "Record from a microphone or line in")
        a("split_clip", "Split clip at cursor", self.split_clip, "Ctrl+E")
        a("paste_track", "Paste as new &track", self.paste_as_track, "Ctrl+Shift+V")
        a(
            "send_timeline",
            "Send to &timeline",
            self.send_to_timeline,
            "",
            "",
            "Add the selection to the timeline",
        )
        a("new_project", "&New project", self.new_project)
        a("open_project", "Open p&roject...", self.open_project)
        a("save_project", "Sa&ve project", self.save_project)
        a("save_project_as", "Save project &as...", lambda: self.save_project(True))
        a("show_editor", "&Editor", lambda: self.center_tabs.setCurrentIndex(TAB_EDITOR), "Ctrl+1")
        a("show_timeline", "&Timeline", lambda: self.center_tabs.setCurrentIndex(TAB_TIMELINE), "Ctrl+2")
        a("show_pads", "&Pads", lambda: self.center_tabs.setCurrentIndex(TAB_PADS), "Ctrl+3")
        a("show_sequencer", "&Sequencer", lambda: self.center_tabs.setCurrentIndex(TAB_SEQ), "Ctrl+4")

    def _build_center_tabs(self: MainWindow, editor: QWidget) -> QTabWidget:
        self._init_studio()
        tabs = QTabWidget()
        tabs.setObjectName("CenterTabs")
        tabs.setDocumentMode(True)
        tabs.addTab(editor, "Editor")
        self.timeline = TimelinePanel(self.project)
        self.pads = PadsPanel(self.kit)
        self.sequencer = SequencerPanel(self.project.sequencer, self.kit)
        tabs.addTab(self.timeline, "Timeline")
        tabs.addTab(self.pads, "Pads")
        tabs.addTab(self.sequencer, "Sequencer")
        tabs.currentChanged.connect(self._tab_changed)
        self.center_tabs = tabs
        self._connect_studio_panels()
        return tabs

    def _build_studio_docks(self: MainWindow) -> None:
        from PySide6.QtCore import Qt

        self.effects_panel = EffectsPanel(presets_dir())
        self.effects_panel.previewRequested.connect(self.preview_effects)
        self.effects_panel.applyRequested.connect(self.apply_effects)
        self.effects_panel.stopRequested.connect(self.stop)
        self.effects_panel.abChanged.connect(self.effects_ab)
        self.effects_panel.targetChanged.connect(self._load_target_chain)
        self.slicer_panel = SlicerPanel()
        sp = self.slicer_panel
        sp.detectRequested.connect(self.detect_slices)
        sp.clearRequested.connect(self.clear_slices)
        sp.previewSlice.connect(self.preview_slice)
        sp.slicesToPads.connect(self.slices_to_pads)
        sp.exportSlices.connect(self.export_slices)
        sp.findHits.connect(self.find_one_shots)
        sp.previewHit.connect(lambda h: self.play_buffer(h.audio))
        sp.exportKit.connect(self.export_one_shot_kit)
        sp.hitsToPads.connect(self.hits_to_pads)
        self.wave.slicesChanged.connect(self._slices_edited)
        self.wave.sliceClicked.connect(self.preview_slice)
        R = Qt.DockWidgetArea.RightDockWidgetArea
        self.dock_effects = self._dock("EffectsDock", "Effects", self.effects_panel, R, "effects")
        self.dock_slicer = self._dock("SlicerDock", "Slicer", self.slicer_panel, R, "slice")
        self.tabifyDockWidget(self.dock_stems, self.dock_effects)
        self.tabifyDockWidget(self.dock_effects, self.dock_slicer)
        self.dock_inspector.raise_()
        self.right_docks += [self.dock_effects, self.dock_slicer]

    def _connect_studio_panels(self: MainWindow) -> None:
        tl = self.timeline
        tl.addFromEditor.connect(self.send_to_timeline)
        tl.importFile.connect(self.import_to_timeline)
        tl.playRequested.connect(self.play_timeline)
        tl.stopRequested.connect(self.stop)
        tl.mixdownToEditor.connect(self.mixdown_to_editor)
        tl.exportMix.connect(self.export_mix)
        tl.newProject.connect(self.new_project)
        tl.openProject.connect(self.open_project)
        tl.saveProject.connect(self.save_project)
        tl.clipToEditor.connect(self.clip_to_editor)
        pads = self.pads
        pads.padPressed.connect(self.pad_down)
        pads.padReleased.connect(self.pad_up)
        pads.loadFile.connect(self.load_pad_file)
        pads.loadFromEditor.connect(self.pad_from_editor)
        pads.clearPad.connect(self.clear_pad)
        pads.saveKit.connect(self.save_kit)
        pads.loadKit.connect(self.load_kit)
        pads.padChanged.connect(lambda _s: self.sequencer.refresh())
        pads.midiPortChosen.connect(self.open_midi)
        ok, why = midi.available()
        pads.set_midi_ports(midi.input_names() if ok else [], why)
        seq = self.sequencer
        seq.playRequested.connect(self.play_sequence)
        seq.stopRequested.connect(self.stop)
        seq.renderToTrack.connect(self.sequence_to_track)
        seq.renderToEditor.connect(lambda _x: self.sequence_to_editor())
        seq.audition.connect(lambda slot: self.pad_down(slot, flash=False))
        seq.recordToggled.connect(lambda on: setattr(self, "_seq_record", on))
        self.midi_timer = QTimer(self)
        self.midi_timer.setInterval(5)
        self.midi_timer.timeout.connect(self._poll_midi)
        self.midi_timer.start()

    def _tab_changed(self: MainWindow, index: int) -> None:
        if index == TAB_PADS:
            self.pads.setFocus()
            self.player.open_for_pads(self.project.sample_rate)
        elif index == TAB_TIMELINE:
            self.timeline.view.update()
        self.update_actions()

    def apply_studio_tokens(self: MainWindow) -> None:
        self.timeline.set_tokens(self.tokens)
        self.pads.set_tokens(self.tokens)
        self.sequencer.set_tokens(self.tokens)

    def update_studio_actions(self: MainWindow) -> None:
        a = self.actions_by_name
        has = self.doc is not None
        sel = has and not self.doc.selection.empty  # type: ignore[union-attr]
        for k in ("analyze", "tap_tempo", "pitch_speed", "reduce_noise", "send_timeline"):
            a[k].setEnabled(has)
        a["learn_noise"].setEnabled(bool(sel))
        a["bpm_half"].setEnabled(self.beat_info is not None)
        a["bpm_double"].setEnabled(self.beat_info is not None)
        a["paste_track"].setEnabled(self.clipboard is not None)
        tab = self.center_tabs.currentIndex()
        a["split_clip"].setEnabled(tab == TAB_TIMELINE)
        if tab in (TAB_TIMELINE, TAB_SEQ, TAB_PADS):
            # Space and undo work on the screen you're looking at.
            a["play"].setEnabled(True)
            a["undo"].setEnabled(tab == TAB_TIMELINE or a["undo"].isEnabled())
            a["redo"].setEnabled(tab == TAB_TIMELINE or a["redo"].isEnabled())

    def studio_document_changed(self: MainWindow) -> None:
        """A different file is open: forget its beats and slices."""
        self.beat_info = None
        self.wave.set_beats([])
        self.clear_slices()
        self.slicer_panel.set_hits([])
        self.transport.set_beat_info(None)

    # ================================================================ beats and key
    def analyze_beats(self: MainWindow) -> None:
        if not self.doc:
            return
        buf = self.doc.audio
        job = Job("analyze", lambda _p, _c: beats.analyze(buf))
        job.signals.finished.connect(self._analyzed)
        job.signals.failed.connect(lambda m, d: self.show_error("Couldn't analyse the beat", m, d))
        self.jobs.start(job)
        self.status("Finding the tempo and key...")

    def _analyzed(self: MainWindow, info: BeatInfo) -> None:
        self.beat_info = info
        self.wave.set_beats(info.beats, info.downbeats)
        self.transport.set_beat_info(info)
        self.project.bpm = info.bpm
        self.timeline.bpm.setValue(info.bpm)
        self.sequencer.bpm.setValue(info.bpm)
        if info.key:
            self.project.key = info.key
        self.status(
            f"{info.bpm:g} BPM, {info.key or 'key unknown'}. Use Half or Double if the tempo looks off."
        )
        self.update_actions()

    def scale_bpm(self: MainWindow, factor: float) -> None:
        if not self.doc or not self.beat_info:
            return
        self.set_bpm(round(self.beat_info.bpm * factor, 1))

    def set_bpm(self: MainWindow, bpm: float) -> None:
        if not self.doc:
            return
        grid = beats.beat_grid(self.doc.audio, bpm)
        key = self.beat_info.key if self.beat_info else ""
        self.beat_info = BeatInfo(
            bpm, grid, grid[::4], key, self.beat_info.confidence if self.beat_info else 0.0
        )
        self._analyzed(self.beat_info)

    def tap_tempo(self: MainWindow) -> None:
        now = time.monotonic()
        if self.taps and now - self.taps[-1] > 2.5:
            self.taps = []
        self.taps.append(now)
        bpm = beats.tap_tempo(self.taps)
        if bpm:
            self.status(f"Tapped {bpm:g} BPM")
            if self.doc:
                self.set_bpm(bpm)
        else:
            self.status("Keep tapping along to the beat...")

    def toggle_snap_beats(self: MainWindow, on: bool) -> None:
        self.wave.snap_beats = on
        self.timeline.snap.setChecked(on or self.timeline.snap.isChecked())
        if on and not self.wave.beats and self.doc:
            self.analyze_beats()

    # ================================================================ slicer
    def detect_slices(
        self: MainWindow, mode: slicer.SliceMode, sens: float, division: int, parts: int, bpm: float
    ) -> None:
        if not self.doc:
            self.status("Open a loop or stem first.")
            return
        s, e = self.doc.selection_or_all()
        buf = self.doc.audio.slice(s, e)
        tempo = bpm or (self.beat_info.bpm if self.beat_info else None)

        def work(_p: Any, _c: Any) -> list[int]:
            return [p + s for p in slicer.slice_points(buf, mode, sens, division, parts, tempo)]

        job = Job("slice", work)
        job.signals.finished.connect(self._sliced)
        job.signals.failed.connect(lambda m, d: self.show_error("Couldn't slice", m, d))
        self.jobs.start(job)

    def _sliced(self: MainWindow, points: list[int]) -> None:
        self.slice_points = points
        self.wave.set_slices(points)
        self._refresh_slice_list()
        self.status(
            f"{len(points)} slices. Drag lines to adjust, double click to add, right click to remove."
        )

    def _slice_end(self: MainWindow) -> int:
        assert self.doc
        sel = self.doc.selection
        return sel.end if not sel.empty else self.doc.audio.frames

    def _refresh_slice_list(self: MainWindow) -> None:
        if self.doc:
            self.slicer_panel.set_slices(self.slice_points, self.doc.audio.sample_rate, self._slice_end())

    def _slices_edited(self: MainWindow) -> None:
        self.slice_points = list(self.wave.slices)
        self._refresh_slice_list()

    def clear_slices(self: MainWindow) -> None:
        self.slice_points = []
        self.wave.set_slices([])
        self.slicer_panel.set_slices([], 48_000)

    def current_slices(self: MainWindow) -> list[AudioBuffer]:
        if not self.doc or not self.slice_points:
            return []
        end = self._slice_end()
        buf = self.doc.audio.slice(0, end)
        return slicer.make_slices(buf, self.slice_points)

    def preview_slice(self: MainWindow, index: int) -> None:
        pieces = self.current_slices()
        if 0 <= index < len(pieces):
            self.play_buffer(pieces[index])

    def slices_to_pads(self: MainWindow) -> None:
        pieces = self.current_slices()
        base = self.pads.bank * PADS_PER_BANK
        for i, piece in enumerate(pieces[:PADS_PER_BANK]):
            self.kit.assign(base + i, f"Slice {i + 1}", piece)
        self.pads.refresh()
        self.sequencer.refresh()
        self.center_tabs.setCurrentIndex(TAB_PADS)
        self.status(f"Put {min(len(pieces), PADS_PER_BANK)} slices on bank {'ABCD'[self.pads.bank]}.")

    def export_slices(self: MainWindow) -> None:
        pieces = self.current_slices()
        if not pieces or not self.doc:
            return
        name = self.doc.name
        self.export_buffers({f"{name} - slice {i + 1:02d}": p for i, p in enumerate(pieces)})

    def find_one_shots(self: MainWindow, groups: int, per_group: int) -> None:
        if not self.doc:
            self.status("Open a drum loop or drum stem first.")
            return
        s, e = self.doc.selection_or_all()
        buf = self.doc.audio.slice(s, e)
        job = Job("one-shots", lambda _p, _c: slicer.best_one_shots(buf, groups, per_group))
        job.signals.finished.connect(self._found_hits)
        job.signals.failed.connect(lambda m, d: self.show_error("Couldn't find hits", m, d))
        self.jobs.start(job)
        self.status("Looking for drum hits...")

    def _found_hits(self: MainWindow, hits: list[slicer.Hit]) -> None:
        self.slicer_panel.set_hits(hits)
        self.dock_slicer.show()
        self.dock_slicer.raise_()
        self.status(f"Found {len(hits)} one-shots." if hits else "No clear hits found. Try a drum stem.")

    def export_one_shot_kit(self: MainWindow, hits: list[slicer.Hit]) -> None:
        if not hits:
            return
        start = str(self.settings.downloads_path())
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder for the kit", start)
        if not folder:
            return
        name = (self.doc.name if self.doc else "Kit") + " kit"
        target = Path(folder) / name
        job = Job("export kit", lambda _p, _c: slicer.export_kit(hits, target))
        job.signals.finished.connect(lambda paths: self._exported(paths))
        job.signals.failed.connect(lambda m, d: self.show_error("Couldn't export the kit", m, d))
        self.jobs.start(job)

    def hits_to_pads(self: MainWindow, hits: list[slicer.Hit]) -> None:
        base = self.pads.bank * PADS_PER_BANK
        for i, h in enumerate(hits[:PADS_PER_BANK]):
            self.kit.assign(base + i, h.label, h.audio)
            if h.label.startswith("HiHat"):
                self.kit.pads[base + i].choke = 1
        self.pads.refresh()
        self.sequencer.refresh()
        self.center_tabs.setCurrentIndex(TAB_PADS)

    # ================================================================ effects
    def _fx_range(self: MainWindow) -> tuple[int, int]:
        assert self.doc
        return self.doc.selection_or_all()

    def _render_chain(
        self: MainWindow, chain: list[dsp.Effect], done: Callable[[AudioBuffer, AudioBuffer], None]
    ) -> None:
        if not self.doc:
            self.status("Open some audio first.")
            return
        s, e = self._fx_range()
        original = self.doc.audio.slice(s, e)
        chain = [dsp.Effect(x.kind, dict(x.params), x.bypass, x.path) for x in chain]

        def work(progress: Callable[[float, str], None], _c: Any) -> AudioBuffer:
            return dsp.apply_chain(chain, original, lambda f: progress(f, "Effects"))

        job = Job("effects", work)
        job.signals.finished.connect(lambda out: done(original, out))
        job.signals.failed.connect(lambda m, d: self.show_error("The effects failed", m, d))
        self.jobs.start(job)
        self.status("Rendering effects...")

    def preview_effects(self: MainWindow, chain: list[dsp.Effect]) -> None:
        def done(original: AudioBuffer, out: AudioBuffer) -> None:
            self._fx_a, self._fx_b = out, original
            b = self.effects_panel.ab_btn.isChecked()
            self.play_buffer(original if b else out)
            self.status("Previewing. Press A/B to compare with the original.")

        self._render_chain(chain, done)

    def effects_ab(self: MainWindow, original: bool) -> None:
        buf = self._fx_b if original else self._fx_a
        if buf is None or not self.player.playing or self._play_target != "other":
            return
        pos = self.player.position
        self.player.play(buf, min(pos, buf.frames - 1))

    def _target_chain(self: MainWindow, target: str) -> list[dsp.Effect] | None:
        """The live effect list of a timeline target, or None when nothing is selected."""
        if target == "master":
            return self.project.master_effects
        if target == "track":
            t = self.timeline.current_track()
            return t.effects if t else None
        if target == "clip" and self.timeline.view.selected_clip:
            found = self.project.find_clip(self.timeline.view.selected_clip)
            return found[1].effects if found else None
        return None

    def _load_target_chain(self: MainWindow, target: str) -> None:
        chain = self._target_chain(target)
        if chain is not None:
            copies = [dsp.Effect(e.kind, dict(e.params), e.bypass, e.path) for e in chain]
            self.effects_panel.set_chain(copies)

    def apply_effects(self: MainWindow, chain: list[dsp.Effect]) -> None:
        target = self.effects_panel.target_key
        if target != "editor":
            live = self._target_chain(target)
            if live is None:
                self.status("Select a clip or track on the timeline first.")
                return
            self.timeline.snapshot()
            live[:] = [dsp.Effect(e.kind, dict(e.params), e.bypass, e.path) for e in chain]
            self.timeline._changed()  # noqa: SLF001
            self.status(f"Effects set on the {target}. They play in the mix and can be changed any time.")
            return
        if not self.doc:
            return
        s, e = self._fx_range()
        label = "Effects: " + ", ".join(x.label for x in chain if not x.bypass)[:60]

        def done(_orig: AudioBuffer, out: AudioBuffer) -> None:
            if out.channels != self.doc.audio.channels:  # type: ignore[union-attr]
                out = edits.to_stereo(out) if out.channels == 1 else edits.to_mono(out)
            self.edit_doc(lambda d: d.apply(label, edits.paste(d.audio, s, e, out)))
            self.status("Applied. Ctrl+Z to undo.")

        self._render_chain(chain, done)

    # ================================================================ pitch, speed and noise
    def pitch_speed_dialog(self: MainWindow) -> None:
        if not self.doc:
            return
        dlg = PitchSpeedDialog(self)
        if not dlg.exec():
            return
        mode, speed, semis, formants = (
            dlg.mode.currentData(),
            dlg.speed.value(),
            dlg.semis.value(),
            dlg.formants.isChecked(),
        )
        s, e = self.doc.selection_or_all()
        part = self.doc.audio.slice(s, e)

        def work(_p: Any, _c: Any) -> AudioBuffer:
            if mode == "tempo":
                return dsp.change_tempo(part, speed, formants)
            if mode == "pitch":
                return dsp.change_pitch(part, semis, formants)
            return dsp.resample_speed(part, speed)

        label = {"tempo": f"Tempo x{speed:g}", "pitch": f"Pitch {semis:+g}", "vinyl": f"Speed x{speed:g}"}[
            mode
        ]
        job = Job("pitch", work)
        job.signals.finished.connect(
            lambda out: self.edit_doc(lambda d: d.apply(label, edits.paste(d.audio, s, e, out)))
        )
        job.signals.failed.connect(lambda m, d: self.show_error("Couldn't change pitch or speed", m, d))
        self.jobs.start(job)

    def learn_noise(self: MainWindow) -> None:
        if self.doc and not self.doc.selection.empty:
            self.noise_profile = self.doc.audio.slice(self.doc.selection.start, self.doc.selection.end)
            self.status(f"Learned the noise from {self.noise_profile.duration:.2f}s of audio.")

    def reduce_noise_dialog(self: MainWindow) -> None:
        if not self.doc:
            return
        dlg = NoiseDialog(self.noise_profile is not None, self)
        if not dlg.exec():
            return
        amount, sens = dlg.amount.value(), dlg.sens.value()
        s, e = self.doc.selection_or_all()
        if self.noise_profile is not None and s == self.doc.selection.start and not self.doc.selection.empty:
            s, e = 0, self.doc.audio.frames  # the selection was the noise sample: clean everything
        part = self.doc.audio.slice(s, e)
        profile = self.noise_profile or quietest_part(self.doc.audio)
        job = Job("denoise", lambda _p, _c: dsp.reduce_noise(part, profile, amount, sens))
        job.signals.finished.connect(
            lambda out: self.edit_doc(lambda d: d.apply("Reduce noise", edits.paste(d.audio, s, e, out)))
        )
        job.signals.failed.connect(lambda m, d: self.show_error("Noise reduction failed", m, d))
        self.jobs.start(job)

    # ================================================================ generators and recording
    def generate_dialog(self: MainWindow) -> None:
        rate = self.doc.audio.sample_rate if self.doc else self.project.sample_rate
        dlg = GeneratorDialog(rate, self)
        dlg.set_can_insert(self.doc is not None)
        dlg.preview.connect(self.play_buffer)
        if not dlg.exec() or dlg.result_buffer is None:
            return
        buf = dlg.result_buffer
        name = dlg.kind.currentText()
        if dlg.insert and self.doc:
            at = self.doc.cursor
            if self.doc.audio.channels == 1:
                buf = edits.to_mono(buf)
            self.edit_doc(lambda d: d.apply(f"Generate {name}", edits.insert(d.audio, at, buf)))
        else:
            self.open_buffer(name, buf)

    def record_dialog(self: MainWindow) -> None:
        rate = self.doc.audio.sample_rate if self.doc else self.project.sample_rate
        can_punch = bool(self.doc and not self.doc.selection.empty)
        dlg = RecordDialog(rate, self.project.bpm, can_punch, self.play_buffer, self)
        if not dlg.exec() or dlg.result_buffer is None or dlg.result_buffer.frames == 0:
            return
        take = dlg.result_buffer
        if self.doc and dlg.punch.isChecked() and can_punch:
            s, e = self.doc.selection.start, self.doc.selection.end
            piece = take.slice(0, min(take.frames, e - s))
            if self.doc.audio.channels == 1:
                piece = edits.to_mono(piece)
            self.edit_doc(lambda d: d.apply("Punch in", edits.paste(d.audio, s, s + piece.frames, piece)))
        else:
            self.open_buffer("Recording", take)

    # ================================================================ pads
    def pad_down(self: MainWindow, slot: int, flash: bool = True, velocity: float = 1.0) -> None:
        pad = self.kit.pads[slot]
        if flash:
            self.pads.flash_slot(slot)
        if pad.empty:
            return
        rate = self.project.sample_rate
        if pad.mode is PadMode.ONE_SHOT:
            audio = render_pad(pad, rate, velocity)
            self.player.trigger(slot, audio, pad.choke)
        else:
            cycle = Pad(**{**pad.settings(), "mode": PadMode.HOLD, "release": 0.0})  # type: ignore[arg-type]
            cycle.audio = pad.audio
            audio = render_pad(cycle, rate, velocity, hold_seconds=pad.audio.duration * 4 if pad.audio else 1)
            self.player.trigger(slot, audio, pad.choke, loop=pad.mode is PadMode.LOOP)
        if self._seq_record and self._play_target == "seq" and self.player.playing:
            t = self.player.position / rate
            quantize([(t, slot, int(velocity * 127))], self.project.sequencer, self.sequencer.pattern)
            self.sequencer.refresh()

    def pad_up(self: MainWindow, slot: int) -> None:
        pad = self.kit.pads[slot]
        if pad.mode is not PadMode.ONE_SHOT:
            self.player.release(slot, max(0.005, pad.release))

    def load_pad_file(self: MainWindow, slot: int, path: str) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Load a sound onto the pad", "", AUDIO_FILTER)
            if not path:
                return
        p = Path(path)
        rate = self.project.sample_rate
        job = Job("pad", lambda _p, _c: io.load(p, sample_rate=rate))
        job.signals.finished.connect(lambda buf: self._pad_loaded(slot, p.stem, buf))
        job.signals.failed.connect(lambda m, d: self.show_error(f"Couldn't load {p.name}", m, d))
        self.jobs.start(job)

    def _pad_loaded(self: MainWindow, slot: int, name: str, buf: AudioBuffer) -> None:
        self.kit.assign(slot, name, buf)
        self.pads.select_pad(slot)
        self.sequencer.refresh()

    def pad_from_editor(self: MainWindow, slot: int) -> None:
        if not self.doc:
            self.status("Open some audio in the editor first.")
            return
        s, e = self.doc.selection_or_all()
        buf = self.doc.audio.slice(s, e)
        if buf.sample_rate != self.project.sample_rate:
            buf = AudioBuffer(
                dsp.resample_speed(buf, buf.sample_rate / self.project.sample_rate).samples,
                self.project.sample_rate,
            )
        self._pad_loaded(slot, self.doc.name[:12], buf)

    def clear_pad(self: MainWindow, slot: int) -> None:
        self.kit.pads[slot] = Pad()
        self.pads.refresh()
        self.sequencer.refresh()

    def save_kit(self: MainWindow) -> None:
        kits_dir().mkdir(parents=True, exist_ok=True)
        folder = QFileDialog.getExistingDirectory(self, "Choose where to save the kit", str(kits_dir()))
        if folder:
            target = Path(folder) / self.kit.name if Path(folder) == kits_dir() else Path(folder)
            self.kit.save(target)
            self.status(f"Saved kit to {target}")

    def load_kit(self: MainWindow) -> None:
        kits_dir().mkdir(parents=True, exist_ok=True)
        folder = QFileDialog.getExistingDirectory(self, "Choose a kit folder", str(kits_dir()))
        if not folder:
            return
        try:
            kit = Kit.load(Path(folder))
        except (OSError, ValueError, KeyError) as exc:
            self.show_error("Couldn't load the kit", "That folder has no readable kit.json.", str(exc))
            return
        self.set_kit(kit)

    def set_kit(self: MainWindow, kit: Kit) -> None:
        self.kit = kit
        self.pads.set_kit(kit)
        self.sequencer.set_data(self.project.sequencer, kit)

    def open_midi(self: MainWindow, name: str) -> None:
        self.pads.midi_status.setText(self.midi_in.open(name))

    def _poll_midi(self: MainWindow) -> None:
        if self.midi_in.port is None:
            return
        for kind, note, vel in self.midi_in.poll():
            idx = midi.note_to_pad(note)
            if idx is None:
                continue
            slot = self.pads.bank * PADS_PER_BANK + idx
            if kind == "on":
                self.pad_down(slot, velocity=vel / 127)
            else:
                self.pad_up(slot)

    # ================================================================ sequencer
    def play_sequence(self: MainWindow, song: bool) -> None:
        seq = self.project.sequencer
        rate = self.project.sample_rate
        pattern = self.sequencer.pattern
        try:
            buf = (
                render_song(seq, self.kit, rate=rate, tail=False)
                if song
                else render_pattern(seq, self.kit, pattern, rate, tail=False)
            )
        except Exception as exc:  # noqa: BLE001
            self.show_error("Couldn't play the pattern", str(exc))
            return
        if buf.frames == 0:
            return
        self._seq_step_frames = seq.step_seconds() * rate
        self._seq_steps = pattern.steps
        self._play_target = "seq"
        self.player.play(buf, 0, None, loop=not song)

    def sequence_to_track(self: MainWindow) -> None:
        buf = render_song(self.project.sequencer, self.kit, rate=self.project.sample_rate)
        if buf.frames == 0:
            self.status("The pattern is empty.")
            return
        self.timeline.snapshot()
        asset = self.project.add_asset("Beat " + "".join(self.project.sequencer.song), buf)
        track = self.project.add_track("Beat")
        self.project.add_clip(track, asset, self.timeline.view.cursor)
        self.timeline.view.selected_track = len(self.project.tracks) - 1
        self.timeline._changed()  # noqa: SLF001
        self.center_tabs.setCurrentIndex(TAB_TIMELINE)

    def sequence_to_editor(self: MainWindow) -> None:
        buf = render_song(self.project.sequencer, self.kit, rate=self.project.sample_rate)
        if buf.frames:
            self.open_buffer("Beat", buf)
            self.center_tabs.setCurrentIndex(TAB_EDITOR)

    # ================================================================ timeline and project
    def _editor_part(self: MainWindow) -> tuple[str, AudioBuffer] | None:
        if not self.doc:
            return None
        s, e = self.doc.selection_or_all()
        return self.doc.name, self.doc.audio.slice(s, e)

    def _add_to_timeline(self: MainWindow, name: str, buf: AudioBuffer, new_track: bool = False) -> None:
        self.timeline.snapshot()
        asset = self.project.add_asset(name, buf)
        if new_track or not self.project.tracks:
            track = self.project.add_track(name[:24])
            self.timeline.view.selected_track = len(self.project.tracks) - 1
        else:
            track = self.timeline.current_track() or self.project.tracks[0]
        self.project.add_clip(track, asset, self.timeline.view.cursor)
        self.timeline._changed()  # noqa: SLF001
        if self.project.length and self.timeline.view.frames_per_px * 200 > self.project.length:
            self.timeline.view.zoom_fit()

    def send_to_timeline(self: MainWindow) -> None:
        part = self._editor_part()
        if part:
            self._add_to_timeline(*part)
            self.center_tabs.setCurrentIndex(TAB_TIMELINE)

    def paste_as_track(self: MainWindow) -> None:
        if self.clipboard is not None:
            self._add_to_timeline("Pasted", self.clipboard, new_track=True)
            self.center_tabs.setCurrentIndex(TAB_TIMELINE)

    def import_to_timeline(self: MainWindow) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Add a file to the timeline", "", AUDIO_FILTER)
        if not path:
            return
        p = Path(path)
        rate = self.project.sample_rate
        job = Job("import", lambda _p, _c: io.load(p, sample_rate=rate))
        job.signals.finished.connect(lambda buf: self._add_to_timeline(p.stem, buf))
        job.signals.failed.connect(lambda m, d: self.show_error(f"Couldn't open {p.name}", m, d))
        self.jobs.start(job)

    def split_clip(self: MainWindow) -> None:
        if self.center_tabs.currentIndex() == TAB_TIMELINE:
            self.timeline.split_at_cursor()

    def clip_to_editor(self: MainWindow, clip_id: str) -> None:
        found = self.project.find_clip(clip_id)
        if found:
            self.open_buffer(self.project.assets[found[1].asset].name, self.project.render_clip(found[1]))
            self.center_tabs.setCurrentIndex(TAB_EDITOR)

    def _mix_job(self: MainWindow, start: int, done: Callable[[AudioBuffer], None]) -> None:
        if not self.project.tracks or self.project.length == 0:
            self.status("The timeline is empty.")
            return
        project = self.project
        job = Job("mixdown", lambda _p, _c: project.mixdown(start))
        job.signals.finished.connect(done)
        job.signals.failed.connect(lambda m, d: self.show_error("Mixdown failed", m, d))
        self.jobs.start(job)

    def play_timeline(self: MainWindow) -> None:
        start = self.timeline.view.cursor

        def go(buf: AudioBuffer) -> None:
            if buf.frames:
                self._play_target = "timeline"
                self._play_offset = start
                self.player.play(buf, 0)

        self._mix_job(start, go)

    def mixdown_to_editor(self: MainWindow) -> None:
        self._mix_job(
            0,
            lambda buf: (
                self.open_buffer(f"{self.project.name} mix", buf),
                self.center_tabs.setCurrentIndex(TAB_EDITOR),
            ),
        )

    def export_mix(self: MainWindow) -> None:
        self._mix_job(0, lambda buf: self.export_buffers({f"{self.project.name} mix": buf}))

    def new_project(self: MainWindow) -> None:
        if (
            self.project.tracks
            and QMessageBox.question(
                self, "New project", "Start a new project? Unsaved timeline changes are lost."
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.set_project(Project())

    def set_project(self: MainWindow, project: Project) -> None:
        self.project = project
        self.timeline.set_project(project)
        self.sequencer.set_data(project.sequencer, self.kit)
        if project.kit_folder and Path(project.kit_folder, "kit.json").exists():
            with contextlib.suppress(OSError, ValueError, KeyError):
                self.set_kit(Kit.load(Path(project.kit_folder)))

    def open_project(self: MainWindow, folder: Path | str | None = None) -> None:
        if not folder:
            projects_dir().mkdir(parents=True, exist_ok=True)
            folder = QFileDialog.getExistingDirectory(
                self, "Open a project (.mep folder)", str(projects_dir())
            )
        if not folder:
            return
        path = Path(folder)
        job = Job("open project", lambda _p, _c: Project.load(path))
        job.signals.finished.connect(
            lambda p: (self.set_project(p), self.center_tabs.setCurrentIndex(TAB_TIMELINE))
        )
        job.signals.failed.connect(lambda m, d: self.show_error("Couldn't open the project", m, d))
        self.jobs.start(job)

    def save_project(self: MainWindow, ask: bool = False) -> None:
        path = self.project.path
        if ask or path is None:
            projects_dir().mkdir(parents=True, exist_ok=True)
            name, _ = QFileDialog.getSaveFileName(
                self, "Save project", str(projects_dir() / f"{self.project.name}.mep"), "Projects (*.mep)"
            )
            if not name:
                return
            path = Path(name)
            self.project.name = path.stem
        assert path is not None
        if any(not p.empty for p in self.kit.pads):
            kit_folder = path.with_suffix(".mep") / "kit"
            self.kit.save(kit_folder)
            self.project.kit_folder = str(kit_folder)
        project = self.project
        job = Job("save project", lambda _p, _c: project.save(path))
        job.signals.finished.connect(lambda p: self.status(f"Saved project to {p}"))
        job.signals.failed.connect(lambda m, d: self.show_error("Couldn't save the project", m, d))
        self.jobs.start(job)

    # ================================================================ shared transport
    def studio_toggle_play(self: MainWindow) -> bool:
        """Space on the Timeline or Sequencer screens plays that screen. Returns True if handled."""
        tab = self.center_tabs.currentIndex()
        if tab not in (TAB_TIMELINE, TAB_SEQ):
            return False
        if self.player.playing:
            self.stop()
        elif tab == TAB_TIMELINE:
            self.play_timeline()
        else:
            self.play_sequence(False)
        return True

    def studio_tick(self: MainWindow) -> None:
        playing = self.player.playing
        if self._play_target == "timeline":
            self.timeline.view.playhead = self._play_offset + self.player.position if playing else None
            self.timeline.view.update()
        if self._play_target == "seq":
            step = (
                int(self.player.position / self._seq_step_frames) % max(1, self._seq_steps)
                if playing and self._seq_step_frames
                else None
            )
            self.sequencer.set_playing_step(step)
        if not playing and self.player.voices.active:
            lv = self.player.levels
            self.transport.meter.set_levels(lv.peak, lv.rms)

    def studio_undo(self: MainWindow, redo: bool = False) -> bool:
        if self.center_tabs.currentIndex() != TAB_TIMELINE:
            return False
        ok = self.timeline.redo() if redo else self.timeline.undo()
        self.status(
            ("Redid" if redo else "Undid") + " timeline edit" if ok else "Nothing to undo on the timeline"
        )
        return True
