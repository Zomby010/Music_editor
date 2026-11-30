"""Main window: menus, toolbar, editor, side panels, transport and the laptop friendly layout."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QGuiApplication,
    QKeySequence,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDockWidget,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from music_editor import config
from music_editor.core import edits, io, library
from music_editor.core.audio_buffer import AudioBuffer
from music_editor.core.document import Document, SourceInfo
from music_editor.core.history import History
from music_editor.core.metadata import Metadata
from music_editor.core.render import ExportPreset
from music_editor.services import ai, exporter
from music_editor.services.jobs import Job, JobRunner
from music_editor.services.playback import PlaybackEngine
from music_editor.services.settings import Settings
from music_editor.ui.dialogs.ai_dialogs import InstallAIPackDialog, ModelManagerDialog, SplitDialog
from music_editor.ui.dialogs.command_palette import CommandPalette
from music_editor.ui.dialogs.export_dialog import BatchExportDialog, ExportDialog
from music_editor.ui.dialogs.settings_dialog import SettingsDialog
from music_editor.ui.icons import icon
from music_editor.ui.library_ui import LibraryMixin
from music_editor.ui.panels.downloader_panel import DownloaderPanel
from music_editor.ui.panels.side_panels import HistoryPanel, InspectorPanel, MarkersPanel
from music_editor.ui.panels.stems_panel import StemsPanel
from music_editor.ui.studio import StudioMixin
from music_editor.ui.theme.theme_loader import apply_theme
from music_editor.ui.widgets.transport import TransportBar
from music_editor.ui.widgets.waveform import OverviewStrip, WaveformView, format_time

log = logging.getLogger(__name__)

WIDE = 1600  # both docks open
MEDIUM = 1280  # right dock open, left collapsed
SHORT = 800  # hide overview strip below this height
AUTOSAVE_MS = 120_000


def resolve_theme(choice: str) -> str:
    if choice != "system":
        return choice
    hints = QGuiApplication.styleHints()
    return "dark" if hints.colorScheme() != Qt.ColorScheme.Light else "light"


class MainWindow(StudioMixin, LibraryMixin, QMainWindow):
    def __init__(self, settings: Settings | None = None) -> None:
        super().__init__()
        self.settings = settings or Settings.load()
        self.setWindowTitle(config.APP_NAME)
        self.setMinimumSize(960, 600)
        self.setAcceptDrops(True)
        self.setDockOptions(QMainWindow.DockOption.AllowTabbedDocks | QMainWindow.DockOption.AnimatedDocks)
        self.jobs = JobRunner(self)
        self.player = PlaybackEngine()
        self.doc: Document | None = None
        self.clipboard: AudioBuffer | None = None
        self.tokens: dict[str, str] = {}
        self._breakpoint: str | None = None
        self._focus_mode = False
        self._loading = False

        self.actions_by_name: dict[str, QAction] = {}
        self._build_actions()
        self._build_central()
        self._build_docks()
        self._build_menus()
        self._build_toolbars()
        self.apply_appearance()
        self._restore_layout()

        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setInterval(AUTOSAVE_MS)
        self.autosave_timer.timeout.connect(self.autosave)
        self.autosave_timer.start()
        self.update_actions()
        QTimer.singleShot(0, self._offer_recovery)

    # ================================================================ actions
    def _act(
        self,
        name: str,
        text: str,
        slot: Callable[[], Any] | None,
        shortcut: str | list[str] = "",
        icon_name: str = "",
        tip: str = "",
        checkable: bool = False,
    ) -> QAction:
        act = QAction(text, self)
        if shortcut:
            seqs = [QKeySequence(s) for s in ([shortcut] if isinstance(shortcut, str) else shortcut)]
            act.setShortcuts(seqs)
            act.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        act.setCheckable(checkable)
        sc = act.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
        act.setToolTip(f"{tip or text.replace('&', '').rstrip('.')}" + (f"  ({sc})" if sc else ""))
        act.setStatusTip(tip or text.replace("&", ""))
        if icon_name:
            act.setData(icon_name)
        if slot is not None:
            if checkable:
                act.toggled.connect(slot)
            else:
                act.triggered.connect(lambda _=False, s=slot: s())
        self.addAction(act)
        self.actions_by_name[name] = act
        return act

    def _build_actions(self) -> None:
        a = self._act
        # File
        a("open", "&Open...", self.open_dialog, "Ctrl+O", "open")
        a(
            "download",
            "&Download from link...",
            self.show_downloader,
            "Ctrl+D",
            "download",
            "Download audio from a link",
        )
        a("export", "&Export...", self.export_dialog, "Ctrl+Shift+E", "export")
        a(
            "save_copy",
            "Save a &copy...",
            lambda: self.export_dialog("all"),
            "Ctrl+S",
            "save",
            "Save the edited audio as a new file (the original is never changed)",
        )
        a("export_regions", "Export &regions...", lambda: self.export_dialog("regions"), "", "region")
        a("close", "&Close file", self.close_document, "Ctrl+W")
        a("quit", "&Quit", self.close, "Ctrl+Q")
        # Edit
        a("undo", "&Undo", self.undo, "Ctrl+Z", "undo")
        a("redo", "&Redo", self.redo, ["Ctrl+Shift+Z", "Ctrl+Y"], "redo")
        a("cut", "Cu&t", self.cut, "Ctrl+X", "cut")
        a("copy", "&Copy", self.copy, "Ctrl+C", "copy")
        a("paste", "&Paste", self.paste, "Ctrl+V", "paste")
        a("delete", "&Delete", lambda: self.edit_doc(lambda d: d.delete()), "Delete", "delete")
        a("select_all", "Select &all", lambda: self._with_doc(lambda d: d.select_all()), "Ctrl+A")
        a("select_none", "Select &none", self.select_none, "Escape")
        a("select_to_start", "Select to start", self.select_to_start, "Shift+Home")
        a("select_to_end", "Select to end", self.select_to_end, "Shift+End")
        trim = a("trim", "&Trim to selection", lambda: self.edit_doc(lambda d: d.trim()), "Ctrl+T", "trim")
        trim.setIconText("Trim")
        a("duplicate", "D&uplicate selection", self.duplicate, "Ctrl+Shift+D")
        a("insert_silence", "Insert &silence...", self.insert_silence, "", "silence")
        # Audio
        a("fade_in", "Fade &in", lambda: self.fade(True), "Ctrl+Shift+I", "fade_in")
        a("fade_out", "Fade &out", lambda: self.fade(False), "Ctrl+Shift+O", "fade_out")
        a("gain", "&Gain...", self.gain_dialog, "Ctrl+G", "volume")
        a("normalize", "&Normalise peak", self.normalize_peak, "Ctrl+Shift+N", "normalize")
        a("normalize_lufs", "Normalise &loudness (LUFS)...", self.normalize_lufs, "", "normalize")
        a("reverse", "&Reverse", lambda: self.simple_edit("Reverse", edits.reverse), "", "reverse")
        a("invert", "In&vert polarity", lambda: self.simple_edit("Invert", edits.invert))
        a("to_mono", "Convert to &mono", lambda: self.whole_edit("Convert to mono", edits.to_mono))
        a("to_stereo", "Convert to &stereo", lambda: self.whole_edit("Convert to stereo", edits.to_stereo))
        a("remove_silence", "Remove si&lence...", self.remove_silence)
        # Fade curve choice
        self.fade_curve = edits.FadeCurve.S_CURVE
        group = QActionGroup(self)
        for curve, label in (
            (edits.FadeCurve.LINEAR, "Linear"),
            (edits.FadeCurve.LOG, "Logarithmic"),
            (edits.FadeCurve.S_CURVE, "S curve"),
        ):
            act = a(f"curve_{curve.value}", label, None, checkable=True)
            act.setChecked(curve is self.fade_curve)
            act.triggered.connect(lambda _=False, c=curve: setattr(self, "fade_curve", c))
            group.addAction(act)
        # Markers
        a("add_marker", "Add &marker", self.add_marker, "M", "marker")
        a("add_region", "Add r&egion from selection", self.add_region, "Ctrl+R", "region")
        a("next_marker", "Next marker", lambda: self.jump_marker(1), ".")
        a("prev_marker", "Previous marker", lambda: self.jump_marker(-1), ",")
        # Transport
        a("play", "&Play / pause", self.toggle_play, "Space", "play")
        a("play_selection", "Play &selection", self.play_selection, "Shift+Space")
        a("stop", "&Stop", self.stop, "", "stop")
        a("to_start", "Go to &start", self.to_start, ["Home", "Return"], "to_start")
        a("to_end", "Go to &end", self.to_end, "End")
        a("loop", "&Loop", self.set_loop, "L", "loop", "Loop playback of the selection", checkable=True)
        # View
        a("zoom_in", "Zoom &in", lambda: self.wave.zoom(0.5), ["Ctrl+=", "Ctrl++"], "zoom_in")
        a("zoom_out", "Zoom &out", lambda: self.wave.zoom(2.0), "Ctrl+-", "zoom_out")
        a("zoom_fit", "Zoom to &fit", lambda: self.wave.zoom_fit(), "Ctrl+0", "fit")
        a("zoom_sel", "Zoom to &selection", lambda: self.wave.zoom_selection(), "Ctrl+Shift+0")
        a(
            "spectrogram",
            "S&pectrogram view",
            self.toggle_spectrogram,
            "Ctrl+Shift+G",
            "spectrum",
            "Show frequencies instead of the waveform",
            checkable=True,
        )
        a("snap_zero", "Snap to &zero crossings", self.toggle_snap, "", "", checkable=True)
        a("compact", "&Compact mode", self.toggle_compact, "Ctrl+Shift+M", checkable=True)
        a("focus", "&Focus mode", self.toggle_focus, ["F11", "Ctrl+Shift+F"], "focus", checkable=True)
        a("reset_layout", "&Reset layout", self.reset_layout)
        a("palette", "&Command palette...", self.show_palette, "Ctrl+K", "command")
        a("settings", "&Settings...", self.show_settings, "Ctrl+,", "settings")
        # Help
        a("logs", "Open &logs folder", lambda: self._open_folder(config.logs_dir()))
        a(
            "downloads_folder",
            "Open &downloads folder",
            lambda: self._open_folder(self.settings.downloads_path()),
        )
        a("about", "&About", self.about)
        # AI
        a(
            "split",
            "&Split into stems...",
            self.split_dialog,
            "Ctrl+Shift+S",
            "split",
            "Split into vocals, drums, bass and more with AI",
        )
        a("split_drums", "Split &drums into kick, snare, hats...", lambda: self.split_dialog(ai.Mode.DRUMS))
        a("remove_vocals", "&Remove vocals (keep the beat)", lambda: self.quick_split(keep_vocals=False))
        a("keep_vocals", "&Keep only vocals", lambda: self.quick_split(keep_vocals=True))
        a("models", "AI &models...", self.show_models)
        a("install_ai", "&Install AI Pack...", self.install_ai)
        self._build_studio_actions()
        self._build_library_actions()

    def _with_doc(self, fn: Callable[[Document], Any]) -> None:
        if self.doc:
            fn(self.doc)

    # ================================================================ layout
    def _build_central(self) -> None:
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.wave = WaveformView()
        self.wave.selectionChanged.connect(self.update_actions)
        self.wave.cursorMoved.connect(self._cursor_moved)
        self.overview = OverviewStrip(self.wave)
        self.transport = TransportBar(self.actions_by_name)
        self.transport.speedChanged.connect(self.player.set_speed)
        editor = QWidget()
        el = QVBoxLayout(editor)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(0)
        el.addWidget(self.wave, 1)
        el.addWidget(self.overview)
        lay.addWidget(self._build_center_tabs(editor), 1)
        lay.addWidget(self.transport)
        self.setCentralWidget(central)
        self.status_label = QLabel("")
        self.statusBar().addPermanentWidget(self.status_label)

    def _dock(
        self, name: str, title: str, widget: QWidget, area: Qt.DockWidgetArea, icon_name: str
    ) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setWidget(widget)
        dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        dock.setMinimumWidth(240)
        toggle = dock.toggleViewAction()
        toggle.setData(icon_name)
        toggle.setToolTip(f"Show or hide {title}")
        self.addDockWidget(area, dock)
        return dock

    def _build_docks(self) -> None:
        a = self.actions_by_name
        self.downloader = DownloaderPanel(self.settings, self.jobs)
        self.downloader.openRequested.connect(self.open_path)
        self.history_panel = HistoryPanel()
        self.markers_panel = MarkersPanel(a["add_marker"], a["add_region"])
        self.markers_panel.jumpTo.connect(self._jump_to)
        self.markers_panel.exportRegions.connect(lambda: self.export_dialog("regions"))
        quick = [
            a[k]
            for k in (
                "fade_in",
                "fade_out",
                "normalize",
                "gain",
                "reverse",
                "trim",
                "insert_silence",
                "remove_silence",
            )
        ]
        self.inspector = InspectorPanel(quick)

        L, R = Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea
        self.dock_download = self._dock("DownloadsDock", "Downloads", self.downloader, L, "download")
        self.dock_history = self._dock("HistoryDock", "History", self.history_panel, L, "history")
        self.dock_markers = self._dock("MarkersDock", "Markers", self.markers_panel, L, "marker")
        self.tabifyDockWidget(self.dock_download, self.dock_history)
        self.tabifyDockWidget(self.dock_history, self.dock_markers)
        self.dock_download.raise_()
        self.dock_inspector = self._dock("InspectorDock", "Inspector", self.inspector, R, "info")
        self.left_docks = [self.dock_download, self.dock_history, self.dock_markers]
        self.stems_panel = StemsPanel()
        self.stems_panel.splitRequested.connect(self.split_dialog)
        self.stems_panel.openStem.connect(self.open_buffer)
        self.stems_panel.openMix.connect(self.open_buffer)
        self.stems_panel.playMix.connect(self.play_buffer)
        self.stems_panel.exportStem.connect(lambda name, buf: self.export_buffers({name: buf}))
        self.stems_panel.exportAll.connect(
            lambda stems: self.export_buffers(
                {f"{self.stems_panel.source_name} - {k}": v for k, v in stems.items()}
            )
        )
        self.stems_panel.splitDrums.connect(lambda name, buf: self.run_split(buf, name, ai.Mode.DRUMS))
        self.dock_stems = self._dock("StemsDock", "Stems", self.stems_panel, R, "split")
        self.tabifyDockWidget(self.dock_inspector, self.dock_stems)
        self.dock_inspector.raise_()
        self.right_docks = [self.dock_inspector, self.dock_stems]
        self.dock_download.visibilityChanged.connect(
            lambda vis: vis and self.downloader.autofill_from_clipboard()
        )
        self._build_studio_docks()
        self._build_library_dock()

    def _build_menus(self) -> None:
        a = self.actions_by_name
        mb = self.menuBar()
        m = mb.addMenu("&File")
        for k in ("open", "download", "library", "library_add_folder"):
            m.addAction(a[k])
        self.recent_menu = m.addMenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        for k in ("new_project", "open_project", "save_project", "save_project_as"):
            m.addAction(a[k])
        m.addSeparator()
        for k in ("save_copy", "export", "export_regions", "batch_export"):
            m.addAction(a[k])
        m.addSeparator()
        m.addAction(a["close"])
        m.addAction(a["quit"])

        m = mb.addMenu("&Edit")
        for k in (
            "undo",
            "redo",
            None,
            "cut",
            "copy",
            "paste",
            "delete",
            None,
            "select_all",
            "select_none",
            "select_to_start",
            "select_to_end",
            None,
            "trim",
            "duplicate",
            "insert_silence",
            None,
            "paste_track",
            "send_timeline",
            "split_clip",
            None,
            "add_marker",
            "add_region",
            "next_marker",
            "prev_marker",
            None,
            "settings",
        ):
            m.addSeparator() if k is None else m.addAction(a[k])

        m = mb.addMenu("&View")
        for k in (
            "zoom_in",
            "zoom_out",
            "zoom_fit",
            "zoom_sel",
            None,
            "spectrogram",
            "snap_zero",
            "snap_beats",
            None,
            "show_editor",
            "show_timeline",
            "show_pads",
            "show_sequencer",
            None,
            "compact",
            "focus",
            None,
            "palette",
        ):
            m.addSeparator() if k is None else m.addAction(a[k])
        m.addSeparator()
        panels = m.addMenu("&Panels")
        for d in self.left_docks + self.right_docks:
            panels.addAction(d.toggleViewAction())
        m.addAction(a["reset_layout"])

        m = mb.addMenu("&Audio")
        for k in (
            "play",
            "play_selection",
            "stop",
            "to_start",
            "to_end",
            "loop",
            None,
            "fade_in",
            "fade_out",
        ):
            m.addSeparator() if k is None else m.addAction(a[k])
        curves = m.addMenu("Fade &shape")
        for c in edits.FadeCurve:
            curves.addAction(a[f"curve_{c.value}"])
        for k in (
            None,
            "gain",
            "normalize",
            "normalize_lufs",
            None,
            "reverse",
            "invert",
            "to_mono",
            "to_stereo",
            "remove_silence",
            None,
            "pitch_speed",
            "learn_noise",
            "reduce_noise",
            None,
            "analyze",
            "bpm_half",
            "bpm_double",
            "tap_tempo",
        ):
            m.addSeparator() if k is None else m.addAction(a[k])

        m = mb.addMenu("A&I")
        for k in ("split", "split_drums", None, "remove_vocals", "keep_vocals", None, "models", "install_ai"):
            m.addSeparator() if k is None else m.addAction(a[k])

        m = mb.addMenu("&Tools")
        for k in ("generate", "record", None, "show_timeline", "show_pads", "show_sequencer"):
            m.addSeparator() if k is None else m.addAction(a[k])
        m.addAction(self.dock_effects.toggleViewAction())
        m.addAction(self.dock_slicer.toggleViewAction())

        m = mb.addMenu("&Help")
        for k in ("palette", "downloads_folder", "logs", None, "check_updates", "about"):
            m.addSeparator() if k is None else m.addAction(a[k])

    def _build_toolbars(self) -> None:
        a = self.actions_by_name
        tb = QToolBar("Main toolbar")
        tb.setObjectName("MainToolbar")
        tb.setMovable(False)
        for k in (
            "open",
            "download",
            None,
            "undo",
            "redo",
            None,
            "cut",
            "copy",
            "paste",
            "trim",
            None,
            "fade_in",
            "fade_out",
            "normalize",
            None,
            "zoom_in",
            "zoom_out",
            "zoom_fit",
            "spectrogram",
            None,
            "export",
        ):
            tb.addSeparator() if k is None else tb.addAction(a[k])
        self.main_toolbar = tb
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)

        # Icon strips: shown when docks are collapsed on narrow screens.
        self.left_strip = QToolBar("Left panels")
        self.left_strip.setObjectName("LeftStrip")
        self.left_strip.setProperty("role", "icon-strip")
        self.left_strip.setMovable(False)
        for d in self.left_docks:
            self.left_strip.addAction(d.toggleViewAction())
        self.right_strip = QToolBar("Right panels")
        self.right_strip.setObjectName("RightStrip")
        self.right_strip.setProperty("role", "icon-strip")
        self.right_strip.setMovable(False)
        for d in self.right_docks:
            self.right_strip.addAction(d.toggleViewAction())
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, self.left_strip)
        self.addToolBar(Qt.ToolBarArea.RightToolBarArea, self.right_strip)
        self.left_strip.hide()
        self.right_strip.hide()

    # ================================================================ appearance and responsive layout
    def apply_appearance(self) -> None:
        app = QApplication.instance()
        mode = resolve_theme(self.settings.theme)
        self.tokens = apply_theme(app, mode, self.settings.ui_scale, self.settings.accent or None)  # type: ignore[arg-type]
        color = self.tokens["text"]
        for act in self.actions().copy() + [d.toggleViewAction() for d in self.left_docks + self.right_docks]:
            name = act.data()
            if isinstance(name, str) and name:
                act.setIcon(icon(name, color))
        self.wave.set_tokens(self.tokens)
        self.transport.meter.tokens = self.tokens
        self.stems_panel.tokens = self.tokens
        self.apply_studio_tokens()
        self.overview.update()
        self.actions_by_name["compact"].blockSignals(True)
        self.actions_by_name["compact"].setChecked(self.settings.compact)
        self.actions_by_name["compact"].blockSignals(False)
        self._apply_compact()

    def _apply_compact(self) -> None:
        narrow = self.width() < MEDIUM
        compact = self.settings.compact or narrow
        for tb in (self.main_toolbar,):
            tb.setProperty("compact", "true" if compact else "false")
            tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            tb.style().unpolish(tb)
            tb.style().polish(tb)
        size = 16 if compact else 20
        self.main_toolbar.setIconSize(
            self.main_toolbar.iconSize().scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio)
        )
        self.transport.set_two_rows(self.width() < WIDE)

    def breakpoint_for(self, width: int) -> str:
        if width >= WIDE:
            return "wide"
        if width >= MEDIUM:
            return "medium"
        return "narrow"

    def apply_breakpoint(self, force: bool = False) -> None:
        """Collapse docks to icon strips as the window gets narrower. Only acts when crossing a breakpoint,
        so panels the user opens by hand stay open until the window size changes class."""
        bp = self.breakpoint_for(self.width())
        self.overview.setVisible(self.height() >= SHORT and not self._focus_mode)
        if (bp == self._breakpoint and not force) or self._focus_mode:
            return
        self._breakpoint = bp
        left_open = bp == "wide"
        right_open = bp in ("wide", "medium")
        if left_open:
            self.dock_download.show()
            for d in self.left_docks:
                d.setFloating(False)
            self.dock_history.show()
            self.dock_markers.show()
            self.dock_download.raise_()
        else:
            for d in self.left_docks:
                d.hide()
        for d in self.right_docks:
            d.setVisible(right_open)
        self.left_strip.setVisible(not left_open)
        self.right_strip.setVisible(not right_open)
        self._apply_compact()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.apply_breakpoint()

    def toggle_compact(self, on: bool) -> None:
        self.settings.compact = on
        self.settings.save()
        self._apply_compact()

    def toggle_focus(self, on: bool) -> None:
        self._focus_mode = on
        if on:
            self._pre_focus = [d for d in self.left_docks + self.right_docks if d.isVisible()]
            for d in self.left_docks + self.right_docks:
                d.hide()
            self.left_strip.hide()
            self.right_strip.hide()
            self.overview.hide()
        else:
            self.apply_breakpoint(force=True)
            for d in getattr(self, "_pre_focus", []):
                d.show()

    def reset_layout(self) -> None:
        for d in self.left_docks + self.right_docks:
            d.setFloating(False)
        self.removeDockWidget(self.dock_inspector)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_inspector)
        self.apply_breakpoint(force=True)

    def _restore_layout(self) -> None:
        qs = QSettings(str(config.config_dir() / "layout.ini"), QSettings.Format.IniFormat)
        geo = qs.value("geometry")
        if isinstance(geo, QByteArray):
            self.restoreGeometry(geo)
        else:
            screen = QGuiApplication.primaryScreen()
            if screen:
                avail = screen.availableGeometry()
                self.resize(min(1600, int(avail.width() * 0.92)), min(960, int(avail.height() * 0.9)))
        state = qs.value("state")
        if isinstance(state, QByteArray):
            self.restoreState(state)
        self.apply_breakpoint(force=True)

    def _save_layout(self) -> None:
        qs = QSettings(str(config.config_dir() / "layout.ini"), QSettings.Format.IniFormat)
        qs.setValue("geometry", self.saveGeometry())
        qs.setValue("state", self.saveState())

    # ================================================================ files
    def open_dialog(self) -> None:
        if not self.confirm_discard():
            return
        exts = " ".join(f"*{e}" for e in sorted(io.SUPPORTED_EXTENSIONS))
        start = self.settings.last_open_folder or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, "Open audio or video", start, f"Audio and video ({exts});;All files (*)"
        )
        if path:
            self.open_path(Path(path))

    def open_path(self, path: Path, source: SourceInfo | None = None, confirmed: bool = False) -> None:
        path = Path(path)
        if not confirmed and self.doc is not None and not self.confirm_discard():
            return
        self.settings.last_open_folder = str(path.parent)
        self.status(f"Opening {path.name}...")
        rate = self.settings.sample_rate
        self._loading = True

        def work(_p: Any, _c: Any) -> AudioBuffer:
            buf = io.load(path)
            if buf.sample_rate != rate or buf.channels > 2:
                buf = io.load(path, sample_rate=rate, channels=min(2, buf.channels))
            return buf

        job = Job("open", work)
        job.signals.finished.connect(lambda buf: self._opened(path, buf, source))
        job.signals.failed.connect(lambda msg, details: self._open_failed(path, msg, details))
        self.jobs.start(job)

    def _opened(self, path: Path, buf: AudioBuffer, source: SourceInfo | None) -> None:
        self._loading = False
        self.player.stop()
        history = History(self.settings.undo_memory_mb * 1_000_000)
        doc = Document(buf, path=path, source=source or SourceInfo(), history=history)
        self.set_document(doc)
        self.settings.add_recent(path)
        self.settings.save()
        self.status(f"Opened {path.name} ({format_time(buf.duration, False)})")

    def _open_failed(self, path: Path, msg: str, details: str) -> None:
        self._loading = False
        self.show_error(f"Couldn't open {path.name}", msg, details)

    def set_document(self, doc: Document | None) -> None:
        self.doc = doc
        if doc is not None:
            doc.listeners.append(self._doc_changed)
            doc.history.listeners.append(self.history_panel.refresh)
        self.wave.set_document(doc)
        self.history_panel.set_document(doc)
        self.markers_panel.set_document(doc)
        self.inspector.set_document(doc)
        self.studio_document_changed()
        self._last_audio_id = id(doc.audio) if doc else None
        self.update_title()
        self.update_actions()

    def close_document(self) -> None:
        if self.confirm_discard():
            self.player.stop()
            self.set_document(None)
            self._clear_autosave()

    def confirm_discard(self) -> bool:
        if not self.doc or not self.doc.modified:
            return True
        res = QMessageBox.question(
            self,
            "Unsaved changes",
            f"'{self.doc.name}' has edits that haven't been saved. Save a copy first?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if res == QMessageBox.StandardButton.Save:
            return self.export_dialog("all")
        return res == QMessageBox.StandardButton.Discard

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        for p in self.settings.recent_files:
            act = self.recent_menu.addAction(Path(p).name)
            act.setToolTip(p)
            act.triggered.connect(lambda _=False, path=p: self.open_path(Path(path)))
        if not self.settings.recent_files:
            self.recent_menu.addAction("No recent files").setEnabled(False)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        md = event.mimeData()
        for url in md.urls():
            if url.isLocalFile():
                p = Path(url.toLocalFile())
                if p.suffix.lower() in io.SUPPORTED_EXTENSIONS:
                    self.open_path(p)
                    return
            elif url.scheme().startswith("http"):
                self.show_downloader(url.toString())
                return
        if md.hasText() and md.text().startswith("http"):
            self.show_downloader(md.text().strip())

    # ================================================================ export
    def export_context(self) -> exporter.Context:
        d = self.doc
        info = self.beat_info
        return exporter.Context(
            project=self.project.name if self.project.name != "Untitled project" else (d.name if d else ""),
            bpm=info.bpm if info else None,
            key=info.key if info else "",
            markers=[(m.frame, m.name) for m in d.markers] if d else [],
            beats=list(info.beats) if info else [],
            downbeats=list(info.downbeats) if info else [],
        )

    def export_dialog(self, scope: str | None = None) -> bool:
        if not self.doc:
            return False
        d = self.doc
        meta = Metadata.from_json(self.settings.metadata.get(d.name, {}))
        dlg = ExportDialog(
            self.settings,
            d.name + ("_edit" if d.modified else ""),
            not d.selection.empty,
            bool(d.regions),
            scope,
            self,
            audio=d.audio,
            meta=meta,
        )
        if dlg.exec() != ExportDialog.DialogCode.Accepted:
            return False
        choice = dlg.choice()
        self.settings.metadata[d.name] = choice.meta.to_json()
        self.settings.save()
        items: list[exporter.ExportItem] = []
        if choice.scope == "regions":
            for i, r in enumerate(d.regions, 1):
                name = r.name or f"region_{i}"
                items.append(
                    exporter.ExportItem(
                        d.audio.slice(r.start, r.end), f"{d.name}_{i:02d}_{name}", name, r.start
                    )
                )
        elif choice.scope == "selection":
            s = d.selection
            items.append(exporter.ExportItem(d.audio.slice(s.start, s.end), d.name, "", s.start, choice.path))
        else:
            items.append(exporter.ExportItem(d.audio, d.name, "", 0, choice.path))
        doc, audio = d, d.audio

        def saved(result: exporter.ExportResult) -> None:
            # Only a full export of the current audio counts as saving.
            if choice.scope == "all" and self.doc is doc and doc.audio is audio:
                doc.modified = False
                self.update_title()
                self.inspector.refresh()
                self._clear_autosave()

        self.run_export_job(items, choice.preset, choice.folder, choice.meta, self.export_context(), saved)
        return True

    def run_export_job(
        self,
        items: list[exporter.ExportItem],
        preset: ExportPreset,
        folder: Path,
        meta: Metadata | None = None,
        ctx: exporter.Context | None = None,
        then: Callable[[exporter.ExportResult], None] | None = None,
    ) -> None:
        add_to_library = self.settings.library_on_export

        def work(progress: Callable[[float, str], None], cancel: Any) -> exporter.ExportResult:
            return exporter.run_export(items, preset, folder, meta, ctx, progress, cancel)

        job = Job("export", work)
        job.signals.progress.connect(lambda f, t: self.status(t))

        def done(result: exporter.ExportResult) -> None:
            if then:
                then(result)
            if add_to_library:
                self.library_add_files([p for p in result.paths if p.suffix != ".mp4"])
            self.last_export = result
            self._exported(result.paths)
            if result.paths:
                self.status(result.summary().replace("\n", "   "))

        job.signals.finished.connect(done)
        job.signals.failed.connect(lambda m, det: self.show_error("Export failed", m, det))
        self.jobs.start(job)

    def _exported(self, paths: list[Path]) -> None:
        if not paths:
            self.status("Nothing was exported")
        elif len(paths) == 1:
            self.status(f"Saved {paths[0]}")
        else:
            self.status(f"Saved {len(paths)} files to {paths[0].parent}")

    def batch_export(self, given: dict[str, AudioBuffer] | None = None) -> bool:
        """One preset for many sounds: regions, stems, pads, a folder of files, or `given` buffers."""
        sources: dict[str, str] = {}
        if given:
            sources["given"] = f"These {len(given)} sounds"
        if self.doc and self.doc.regions:
            sources["regions"] = f"All {len(self.doc.regions)} regions"
        if self.stems_panel.stems:
            sources["stems"] = f"All {len(self.stems_panel.stems)} stems"
        filled = [p for p in self.kit.pads if p.audio is not None and not p.empty]
        if filled:
            sources["pads"] = f"All {len(filled)} pads"
        sources["folder"] = "Every audio file in a folder"
        dlg = BatchExportDialog(self.settings, sources, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        src, preset, out, inp = dlg.choice()
        items: list[exporter.ExportItem] = []
        if src == "given" and given:
            items = [exporter.ExportItem(b, n) for n, b in given.items()]
        elif src == "regions" and self.doc:
            d = self.doc
            items = [
                exporter.ExportItem(d.audio.slice(r.start, r.end), f"{d.name}_{r.name}", r.name, r.start)
                for r in d.regions
            ]
        elif src == "stems":
            base = self.stems_panel.source_name
            items = [exporter.ExportItem(st.audio, f"{base} - {st.name}") for st in self.stems_panel.stems]
        elif src == "pads":
            items = [
                exporter.ExportItem(p.audio, p.name or f"pad_{i + 1}")
                for i, p in enumerate(filled)
                if p.audio is not None
            ]
        elif src == "folder":
            if inp is None or not inp.is_dir():
                self.show_error("Batch export", "Choose a folder with audio files to export.")
                return False
            for f in sorted(inp.iterdir()):
                if f.suffix.lower() in library.AUDIO_EXTS:
                    try:
                        items.append(exporter.ExportItem(io.load(f), f.stem))
                    except Exception as e:  # noqa: BLE001 - skip unreadable files
                        log.warning("Skipping %s: %s", f, e)
        if not items:
            self.status("Nothing to export")
            return False
        ctx = self.export_context() if src == "regions" else exporter.Context()
        self.run_export_job(items, preset, out, None, ctx)
        return True

    # ================================================================ editing
    def edit_doc(self, fn: Callable[[Document], Any]) -> None:
        if self.doc:
            self.player.stop()
            fn(self.doc)

    def _range(self) -> tuple[int, int]:
        assert self.doc
        return self.doc.selection_or_all()

    def simple_edit(self, label: str, fn: Callable[[AudioBuffer, int, int], AudioBuffer]) -> None:
        """Apply an edit to the selection, or the whole file when nothing is selected."""
        if not self.doc:
            return
        s, e = self._range()
        self.edit_doc(lambda d: d.apply(label, fn(d.audio, s, e)))

    def whole_edit(self, label: str, fn: Callable[[AudioBuffer], AudioBuffer]) -> None:
        self.edit_doc(lambda d: d.apply(label, fn(d.audio)))

    def cut(self) -> None:
        if self.doc and not self.doc.selection.empty:
            self.player.stop()
            self.clipboard = self.doc.cut()
            self.update_actions()

    def copy(self) -> None:
        if self.doc:
            clip = self.doc.copy()
            if clip is not None:
                self.clipboard = clip
                self.status(f"Copied {format_time(clip.duration)}")
                self.update_actions()

    def paste(self) -> None:
        if self.doc and self.clipboard is not None:
            clip = self.clipboard
            if clip.sample_rate != self.doc.audio.sample_rate:
                self.show_error("Can't paste", "The copied audio has a different sample rate.")
                return
            self.edit_doc(lambda d: d.paste(clip))

    def duplicate(self) -> None:
        if self.doc and not self.doc.selection.empty:
            s, e = self.doc.selection.start, self.doc.selection.end
            self.edit_doc(lambda d: d.apply("Duplicate", edits.duplicate(d.audio, s, e)))

    def select_none(self) -> None:
        if self.doc:
            self.doc.set_selection(self.doc.cursor, self.doc.cursor)

    def select_to_start(self) -> None:
        if self.doc:
            self.doc.set_selection(0, self.doc.cursor)

    def select_to_end(self) -> None:
        if self.doc:
            self.doc.set_selection(self.doc.cursor, self.doc.audio.frames)

    def insert_silence(self) -> None:
        if not self.doc:
            return
        secs, ok = QInputDialog.getDouble(self, "Insert silence", "Seconds of silence:", 1.0, 0.01, 600, 2)
        if ok:
            frames = int(secs * self.doc.audio.sample_rate)
            at = self.doc.cursor
            self.edit_doc(lambda d: d.apply("Insert silence", edits.insert_silence(d.audio, at, frames)))

    def fade(self, fade_in: bool) -> None:
        if not self.doc:
            return
        d = self.doc
        if d.selection.empty:
            n = int(self.settings.default_fade_ms / 1000 * d.audio.sample_rate)
            s, e = (0, n) if fade_in else (d.audio.frames - n, d.audio.frames)
        else:
            s, e = d.selection.start, d.selection.end
        fn = edits.fade_in if fade_in else edits.fade_out
        self.edit_doc(
            lambda doc: doc.apply("Fade in" if fade_in else "Fade out", fn(doc.audio, s, e, self.fade_curve))
        )

    def gain_dialog(self) -> None:
        if not self.doc:
            return
        db, ok = QInputDialog.getDouble(self, "Gain", "Change volume by (dB):", 3.0, -60, 40, 1)
        if ok:
            s, e = self._range()
            self.edit_doc(lambda d: d.apply(f"Gain {db:+.1f} dB", edits.gain(d.audio, db, s, e)))

    def normalize_peak(self) -> None:
        if self.doc:
            s, e = self._range()
            self.edit_doc(lambda d: d.apply("Normalise peak", edits.normalize_peak(d.audio, -1.0, s, e)))

    def normalize_lufs(self) -> None:
        if not self.doc:
            return
        target, ok = QInputDialog.getDouble(
            self, "Normalise loudness", "Target loudness (LUFS):", -14, -30, -5, 1
        )
        if ok:
            self.edit_doc(
                lambda d: d.apply(f"Normalise to {target:g} LUFS", edits.normalize_lufs(d.audio, target))
            )

    def remove_silence(self) -> None:
        if not self.doc:
            return
        db, ok = QInputDialog.getDouble(self, "Remove silence", "Quieter than (dB):", -45, -90, -10, 0)
        if not ok:
            return
        length, ok = QInputDialog.getDouble(
            self, "Remove silence", "Gaps longer than (seconds):", 0.4, 0.05, 30, 2
        )
        if ok:
            self.edit_doc(lambda d: d.apply("Remove silence", edits.remove_silence(d.audio, db, length)))

    def undo(self) -> None:
        if self.studio_undo():
            return
        if self.doc:
            self.player.stop()
            label = self.doc.undo()
            if label:
                self.status(f"Undid {label}")

    def redo(self) -> None:
        if self.studio_undo(redo=True):
            return
        if self.doc:
            self.player.stop()
            label = self.doc.redo()
            if label:
                self.status(f"Redid {label}")

    # ================================================================ markers
    def _current_frame(self) -> int:
        if self.player.playing:
            return self.player.position
        return self.doc.cursor if self.doc else 0

    def add_marker(self) -> None:
        if self.doc:
            self.doc.add_marker(self._current_frame())

    def add_region(self) -> None:
        if self.doc and not self.doc.selection.empty:
            self.doc.add_region(self.doc.selection.start, self.doc.selection.end)
        elif self.doc:
            self.status("Select part of the audio first, then add a region.")

    def jump_marker(self, direction: int) -> None:
        if not self.doc:
            return
        here = self._current_frame()
        points = sorted({m.frame for m in self.doc.markers} | {r.start for r in self.doc.regions})
        target = (
            next((p for p in points if p > here), None)
            if direction > 0
            else next((p for p in reversed(points) if p < here - 10), None)
        )
        if target is not None:
            self._jump_to(target)

    def _jump_to(self, frame: int) -> None:
        if not self.doc:
            return
        self.doc.cursor = frame
        self.wave.center_on(frame)
        if self.player.playing and self._play_target == "editor":
            self.player.play(self.doc.audio, frame, None, self.player._loop)
        self._doc_changed()

    def _cursor_moved(self, frame: int) -> None:
        if self.player.playing and self.doc and self._play_target == "editor":
            self.player.play(self.doc.audio, frame, None, False)

    # ================================================================ transport
    def toggle_play(self) -> None:
        if self.studio_toggle_play():
            return
        if self.player.playing and self._play_target != "editor":
            self.stop()
            return
        if not self.doc:
            return
        self._play_target = "editor"
        if self.player.playing:
            pos = self.player.position
            self.player.stop()
            self.doc.cursor = pos
            self._doc_changed()
            return
        d = self.doc
        loop = self.actions_by_name["loop"].isChecked() and not d.selection.empty
        if loop:
            self.player.play(d.audio, d.selection.start, d.selection.end, loop=True)
        else:
            start = d.cursor if d.cursor < d.audio.frames else 0
            self.player.play(d.audio, start)
        if self.player.device_error:
            self.status(self.player.device_error)

    def play_selection(self) -> None:
        if not self.doc:
            return
        d = self.doc
        s, e = d.selection_or_all()
        self._play_target = "editor"
        self.player.play(d.audio, s, e, loop=self.actions_by_name["loop"].isChecked())

    def stop(self) -> None:
        self.player.stop()
        self.wave.set_playhead(None)

    def to_start(self) -> None:
        self.stop()
        if self.doc:
            self.doc.cursor = 0
            self.wave.ensure_visible(0)
            self._doc_changed()

    def to_end(self) -> None:
        self.stop()
        if self.doc:
            self.doc.cursor = self.doc.audio.frames
            self.wave.ensure_visible(self.doc.cursor)
            self._doc_changed()

    def set_loop(self, on: bool) -> None:
        self.player.set_loop(on)

    def toggle_spectrogram(self, on: bool) -> None:
        self.wave.set_spectrogram(on)

    def toggle_snap(self, on: bool) -> None:
        self.wave.snap_zero = on

    def _tick(self) -> None:
        playing = self.player.playing
        self.actions_by_name["play"].setIcon(
            icon("pause" if playing else "play", self.tokens.get("text", "#fff"))
        )
        self.studio_tick()
        if playing and self._play_target != "editor":
            lv = self.player.levels
            self.transport.meter.set_levels(lv.peak, lv.rms)
        elif playing:
            pos = self.player.position
            self.wave.set_playhead(pos)
            self.overview.update()
            lv = self.player.levels
            self.transport.meter.set_levels(lv.peak, lv.rms)
            if self.doc:
                self.transport.time_label.setText(format_time(pos / self.doc.audio.sample_rate))
        elif self.wave.playhead is not None:
            self.wave.set_playhead(None)
            self.transport.meter.set_levels((0.0, 0.0), (0.0, 0.0))
            self._doc_changed()
        jobs = len(self.jobs.jobs)
        self.transport.job_label.setText(f"{jobs} job{'s' if jobs != 1 else ''} running" if jobs else "")

    # ================================================================ state
    def _doc_changed(self) -> None:
        d = self.doc
        if d is not None and id(d.audio) != getattr(self, "_last_audio_id", None):
            self._last_audio_id = id(d.audio)
            self.wave.audio_changed()
            self.overview.update()
        self.wave.update()
        self.markers_panel.refresh()
        self.inspector.refresh()
        if d is not None:
            rate = d.audio.sample_rate
            if not self.player.playing:
                self.transport.time_label.setText(format_time(d.cursor / rate))
            sel = d.selection
            self.transport.sel_label.setText(
                "Selection: none"
                if sel.empty
                else f"Selection: {format_time(sel.start / rate)} to {format_time(sel.end / rate)}"
                f"  ({format_time((sel.end - sel.start) / rate)})"
            )
            ch = "stereo" if d.audio.channels == 2 else "mono"
            self.transport.fmt_label.setText(f"{rate / 1000:g} kHz {ch}")
        self.update_title()
        self.update_actions()

    def update_title(self) -> None:
        if self.doc:
            mark = "• " if self.doc.modified else ""
            self.setWindowTitle(f"{mark}{self.doc.name} – {config.APP_NAME}")
        else:
            self.setWindowTitle(config.APP_NAME)

    def update_actions(self) -> None:
        a = self.actions_by_name
        has = self.doc is not None
        sel = has and not self.doc.selection.empty  # type: ignore[union-attr]
        for k in (
            "export",
            "save_copy",
            "close",
            "select_all",
            "select_none",
            "select_to_start",
            "select_to_end",
            "insert_silence",
            "fade_in",
            "fade_out",
            "gain",
            "normalize",
            "normalize_lufs",
            "reverse",
            "invert",
            "to_mono",
            "to_stereo",
            "remove_silence",
            "add_marker",
            "next_marker",
            "prev_marker",
            "play",
            "play_selection",
            "stop",
            "to_start",
            "to_end",
            "zoom_in",
            "zoom_out",
            "zoom_fit",
        ):
            a[k].setEnabled(has)
        for k in ("cut", "copy", "delete", "trim", "duplicate", "add_region", "zoom_sel"):
            a[k].setEnabled(bool(sel))
        a["paste"].setEnabled(has and self.clipboard is not None)
        a["undo"].setEnabled(has and self.doc.history.can_undo())  # type: ignore[union-attr]
        a["redo"].setEnabled(has and self.doc.history.can_redo())  # type: ignore[union-attr]
        a["export_regions"].setEnabled(has and bool(self.doc.regions))  # type: ignore[union-attr]
        for k in ("split", "split_drums", "remove_vocals", "keep_vocals"):
            a[k].setEnabled(has)
        self.update_studio_actions()
        if has:
            u = (
                self.doc.history.steps[self.doc.history.index - 1].label
                if self.doc.history.can_undo()
                else ""
            )  # type: ignore[union-attr]
            a["undo"].setText(f"&Undo {u}" if u else "&Undo")

    def status(self, text: str) -> None:
        self.statusBar().showMessage(text, 6000)

    def show_error(self, title: str, message: str, details: str = "") -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(message)
        if details:
            box.setDetailedText(details)
            copy_btn = box.addButton("Copy details", QMessageBox.ButtonRole.ActionRole)
            copy_btn.clicked.disconnect()
            copy_btn.clicked.connect(lambda: QGuiApplication.clipboard().setText(f"{message}\n\n{details}"))
        box.addButton(QMessageBox.StandardButton.Ok)
        box.open()
        log.warning("%s: %s", title, message)

    # ================================================================ panels and dialogs
    # ================================================================ AI splitting
    def open_buffer(self, name: str, buf: AudioBuffer) -> None:
        """Open audio that isn't a file yet (a stem or a mix) as a new, unsaved document."""
        if not self.confirm_discard():
            return
        self.player.stop()
        doc = Document(
            buf,
            source=SourceInfo(title=name),
            modified=True,
            history=History(self.settings.undo_memory_mb * 1_000_000),
        )
        self.set_document(doc)
        self.status(f"Opened {name}")

    def play_buffer(self, buf: AudioBuffer) -> None:
        self._play_target = "other"
        self.player.play(buf, 0)

    def export_buffers(self, items: dict[str, AudioBuffer]) -> None:
        self.batch_export(items)

    def install_ai(self) -> bool:
        dlg = InstallAIPackDialog(self.jobs, self)
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        if ok:
            self.status("AI Pack installed. You can split songs now.")
        return ok

    def _need_ai(self) -> bool:
        if ai.ai_pack_installed():
            return True
        res = QMessageBox.question(
            self,
            "AI Pack needed",
            "Splitting needs the AI Pack (a one time download of about 1 GB). Install it now?",
        )
        return res == QMessageBox.StandardButton.Yes and self.install_ai()

    def show_models(self) -> None:
        ModelManagerDialog(self.jobs, self).exec()

    def split_dialog(self, mode: ai.Mode | None = None) -> None:
        if not self.doc or not self._need_ai():
            return
        d = self.doc
        rate = d.audio.sample_rate
        sel = None if d.selection.empty else (d.selection.end - d.selection.start) / rate
        dlg = SplitDialog(d.audio.duration, sel, mode if isinstance(mode, ai.Mode) else None, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        mode_c, quality, device, sel_only = dlg.choice()
        buf = d.audio.slice(d.selection.start, d.selection.end) if sel_only and sel else d.audio
        self.run_split(buf, d.name, mode_c, quality, device)

    def quick_split(self, keep_vocals: bool) -> None:
        """Remove vocals / keep only vocals: a 2 stem split that replaces the audio (undoable)."""
        if not self.doc or not self._need_ai():
            return
        doc = self.doc

        def apply(result: ai.SplitResult) -> None:
            want = "vocal" if keep_vocals else "instrument"
            match = next((b for n, b in result.stems.items() if want in n.lower()), None)
            if match is None:
                self.show_error("Split", "The model didn't return the expected stem.")
                return
            if self.doc is doc:
                doc.apply("Keep only vocals" if keep_vocals else "Remove vocals", match)

        self.run_split(doc.audio, doc.name, ai.Mode.TWO, ai.Quality.BALANCED, "auto", on_done=apply)

    def run_split(
        self,
        buf: AudioBuffer,
        name: str,
        mode: ai.Mode,
        quality: ai.Quality = ai.Quality.BALANCED,
        device: str = "auto",
        on_done: Callable[[ai.SplitResult], None] | None = None,
    ) -> None:
        if not self._need_ai():
            return
        req = ai.SplitRequest(buf, mode, quality, device, name)
        job = Job("split", lambda p, c: ai.split(req, p, c))
        self.dock_stems.show()
        self.dock_stems.raise_()
        self.stems_panel.header.setText(f"Splitting {name}...")
        self._split_job = job

        def done(result: ai.SplitResult) -> None:
            if on_done:
                on_done(result)
            self.stems_panel.set_stems(name, result.stems, result.model, result.from_cache)
            self.status(f"Split {name} into {len(result.stems)} stems")

        def failed(msg: str, details: str) -> None:
            self.stems_panel.header.setText(msg)
            if "cancelled" not in msg:
                self.show_error("Split failed", msg, details)

        job.signals.progress.connect(lambda f, t: self.status(f"{t} {f:.0%}"))
        job.signals.progress.connect(lambda f, t: self.stems_panel.header.setText(f"{t}… {f:.0%}"))
        job.signals.finished.connect(done)
        job.signals.failed.connect(failed)
        self.jobs.start(job)

    def show_downloader(self, url: str | None = None) -> None:
        if self._focus_mode:
            self.actions_by_name["focus"].setChecked(False)
        self.dock_download.show()
        self.dock_download.raise_()
        if url:
            self.downloader.url.setText(url)
            self.downloader.fetch_info()
        self.downloader.url.setFocus()

    def show_palette(self) -> None:
        palette = CommandPalette(list(self.actions_by_name.values()), self)
        palette.show_centered()

    def show_settings(self) -> None:
        dlg = SettingsDialog(self.settings, self)
        dlg.appearanceChanged.connect(self.apply_appearance)
        if dlg.exec():
            self.wave.snap_zero = self.settings.zero_crossing_snap
            self.actions_by_name["snap_zero"].setChecked(self.settings.zero_crossing_snap)
            if self.doc:
                self.doc.history.memory_limit = self.settings.undo_memory_mb * 1_000_000
        self.apply_appearance()

    def about(self) -> None:
        QMessageBox.about(
            self,
            f"About {config.APP_NAME}",
            f"<b>{config.APP_NAME}</b> {config.APP_VERSION}<br>"
            "A personal sound workshop: download, edit, split and create audio.",
        )

    def _open_folder(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    # ================================================================ autosave and recovery
    def _autosave_paths(self) -> tuple[Path, Path]:
        base = config.data_dir() / "autosave"
        return base / "current.wav", base / "current.json"

    def autosave(self) -> None:
        if not self.doc or not self.doc.modified:
            return
        wav, meta = self._autosave_paths()
        d = self.doc
        try:
            io.save(d.audio, wav, io.ExportOptions(io.ExportFormat.WAV, bit_depth=32))
            meta.write_text(
                json.dumps(
                    {
                        "name": d.name,
                        "path": str(d.path or ""),
                        "url": d.source.url,
                        "title": d.source.title,
                        "markers": [[m.frame, m.name] for m in d.markers],
                        "regions": [[r.start, r.end, r.name] for r in d.regions],
                    }
                ),
                encoding="utf-8",
            )
        except Exception:  # noqa: BLE001
            log.exception("Autosave failed")

    def _clear_autosave(self) -> None:
        for p in self._autosave_paths():
            p.unlink(missing_ok=True)

    def _offer_recovery(self) -> None:
        wav, meta = self._autosave_paths()
        if not (wav.exists() and meta.exists()):
            return
        try:
            info = json.loads(meta.read_text(encoding="utf-8"))
        except ValueError:
            return
        res = QMessageBox.question(
            self,
            "Recover unsaved work?",
            f"The app closed with unsaved edits to '{info.get('name', 'a file')}'. Recover them?",
        )
        if res != QMessageBox.StandardButton.Yes:
            self._clear_autosave()
            return
        try:
            buf = io.load(wav)
        except io.AudioIOError as exc:
            self.show_error("Recovery failed", str(exc))
            return
        from music_editor.core.document import Marker, Region

        src = SourceInfo(info.get("url", ""), info.get("title", ""))
        doc = Document(buf, path=Path(info["path"]) if info.get("path") else None, source=src, modified=True)
        doc.markers = [Marker(f, n) for f, n in info.get("markers", [])]
        doc.regions = [Region(s, e, n) for s, e, n in info.get("regions", [])]
        self.set_document(doc)
        self.status("Recovered your unsaved work.")

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if not self.confirm_discard():
            event.ignore()
            return
        self.player.close()
        self.midi_in.close()
        for job in list(self.jobs.jobs):
            job.cancel()
        self.jobs.wait(3000)
        self.library_panel.library = None  # late job results must not touch a closed database
        self.library.close()
        self._save_layout()
        self.settings.save()
        if not (self.doc and self.doc.modified):
            self._clear_autosave()
        event.accept()
