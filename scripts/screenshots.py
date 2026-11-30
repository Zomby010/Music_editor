"""Render the main window at laptop and desktop sizes in both themes, for review in CI.

Usage: python scripts/screenshots.py OUTPUT_DIR
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MUSIC_EDITOR_HOME", tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from music_editor.core import io  # noqa: E402
from music_editor.core.audio_buffer import AudioBuffer  # noqa: E402
from music_editor.services.settings import Settings  # noqa: E402

SIZES = [(1366, 768), (1920, 1080), (1100, 700)]


def demo_audio(path: Path) -> Path:
    rate = 48_000
    t = np.arange(rate * 12) / rate
    kick = np.sin(2 * np.pi * 55 * t) * np.exp(-((t % 0.5) * 12)) * 0.7
    hats = np.random.default_rng(1).standard_normal(t.size) * np.exp(-((t + 0.25) % 0.5) * 60) * 0.2
    vocal = 0.25 * np.sin(2 * np.pi * (330 + 40 * np.sin(np.pi * t)) * t) * (np.sin(np.pi * t / 2) > 0)
    mix = kick + hats + vocal
    data = np.stack([mix, np.roll(mix, 200) * 0.9], axis=1).astype(np.float32)
    return io.save(AudioBuffer(data, rate), path)


def studio_shots(win, app, buf, out: Path, stem: str) -> None:  # noqa: ANN001
    """Beat grid with slices, effects rack, timeline, pads and sequencer."""
    from music_editor.core.beats import beat_grid
    from music_editor.core.presets import VIRAL

    win.actions_by_name["spectrogram"].setChecked(False)
    grid = beat_grid(buf, 120)
    win.wave.set_beats(grid, grid[::4])
    win._sliced(grid[:16:2])
    win.effects_panel.set_chain([e for e in VIRAL["Lo-fi"]])
    win.dock_effects.show()
    win.dock_effects.raise_()
    app.processEvents()
    win.grab().save(str(out / f"{stem}_slices_effects.png"))
    win.dock_slicer.show()
    win.dock_slicer.raise_()
    app.processEvents()
    win.grab().save(str(out / f"{stem}_slicer.png"))
    win.send_to_timeline()
    track = win.project.add_track("Vocal chop")
    asset = next(iter(win.project.assets.values()))
    win.project.add_clip(track, asset, 4 * 48_000)
    win.timeline._changed()
    win.timeline.view.zoom_fit()
    app.processEvents()
    win.grab().save(str(out / f"{stem}_timeline.png"))
    for i, name in enumerate(["Kick", "Snare", "Hat", "Open hat", "Clap", "808", "Vox", "FX"]):
        win.kit.assign(i, name, buf.slice(i * 24_000, i * 24_000 + 12_000))
    win.pads.refresh()
    win.center_tabs.setCurrentIndex(2)
    app.processEvents()
    win.grab().save(str(out / f"{stem}_pads.png"))
    pat = win.sequencer.pattern
    for step in range(0, 16, 4):
        pat.toggle(0, step)
    for step in (4, 12):
        pat.toggle(1, step)
    for step in range(0, 16, 2):
        pat.toggle(2, step, 70)
    win.center_tabs.setCurrentIndex(3)
    app.processEvents()
    win.grab().save(str(out / f"{stem}_sequencer.png"))
    win.center_tabs.setCurrentIndex(0)


def export_library_shots(win, app, buf, out: Path, stem: str) -> None:  # noqa: ANN001
    """Library dock filled with sounds, and the export dialog on the Clipping editor preset."""
    from music_editor.ui.dialogs.export_dialog import ExportDialog

    sounds = out / "_library"
    sounds.mkdir(exist_ok=True)
    rows = [
        ("Kick 808", 0.6, None, "", "one-shot"),
        ("Snare crack", 0.4, None, "", "one-shot"),
        ("Trap loop 140", 6.9, 140.0, "F minor", "loop"),
        ("Vocal hook", 3.2, 128.0, "A minor", "vocal"),
        ("Riser 4 bars", 7.5, None, "", "fx"),
        ("Viral song (edit)", 154.0, 102.0, "C major", "song"),
    ]
    for name, dur, bpm, key, kind in rows:
        f = sounds / f"{name}.wav"
        io.save(buf.slice(0, 4800), f.with_suffix(""))
        sid = win.library.add(f, dur, bpm, key, kind, ["has vocals"] if kind == "vocal" else [])
        if name.startswith("Kick"):
            win.library.set_favourite(sid, True)
            win.library.set_rating(sid, 4)
    win.library_panel.refresh()
    win.dock_library.show()
    win.dock_library.raise_()
    app.processEvents()
    win.grab().save(str(out / f"{stem}_library.png"))
    dlg = ExportDialog(win.settings, "Viral song (edit)", True, True, None, win, audio=buf)
    dlg.preset.setCurrentIndex(dlg.preset.findData("Clipping editor"))
    dlg.show()
    app.processEvents()
    dlg.grab().save(str(out / f"{stem}_export.png"))
    dlg.close()


def main(out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    from music_editor.ui.main_window import MainWindow

    src = demo_audio(out / "_demo.wav")
    buf = io.load(src)
    for theme in ("dark", "light"):
        for w, h in SIZES:
            s = Settings()
            s.theme = theme
            s.copyright_notice_seen = True
            win = MainWindow(s)
            win.resize(w, h)
            win.show()
            win._opened(src, buf, None)
            d = win.doc
            assert d is not None
            d.add_marker(2 * 48_000, "Drop")
            d.add_region(4 * 48_000, 6 * 48_000, "Hook")
            d.set_selection(7 * 48_000, int(9.5 * 48_000))
            win.apply_breakpoint(force=True)
            app.processEvents()
            win.grab().save(str(out / f"{theme}_{w}x{h}.png"))
            win.actions_by_name["spectrogram"].setChecked(True)
            app.processEvents()
            if (w, h) == (1366, 768):
                win.grab().save(str(out / f"{theme}_{w}x{h}_spectrogram.png"))
            if (w, h) == (1920, 1080):
                win.actions_by_name["spectrogram"].setChecked(False)
                parts = {
                    n: buf.with_samples(buf.samples * g)
                    for n, g in (("Vocals", 0.4), ("Drums", 0.8), ("Bass", 0.5), ("Other", 0.3))
                }
                win.stems_panel.set_stems("_demo", parts, "Demucs v4 fine tuned")
                win.dock_stems.show()
                win.dock_stems.raise_()
                app.processEvents()
                win.grab().save(str(out / f"{theme}_{w}x{h}_stems.png"))
            if (w, h) == (1366, 768):
                studio_shots(win, app, buf, out, f"{theme}_{w}x{h}")
                export_library_shots(win, app, buf, out, f"{theme}_{w}x{h}")
            d.modified = False
            win.project.tracks.clear()
            win.close()
    (out / "_demo.wav").unlink(missing_ok=True)
    shutil.rmtree(out / "_library", ignore_errors=True)
    print(f"Saved screenshots to {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "artifacts/screenshots")
