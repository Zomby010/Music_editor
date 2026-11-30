"""Render the main window at laptop and desktop sizes in both themes, for review in CI.

Usage: python scripts/screenshots.py OUTPUT_DIR
"""

from __future__ import annotations

import os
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
                parts = {n: buf.with_samples(buf.samples * g) for n, g in
                         (("Vocals", 0.4), ("Drums", 0.8), ("Bass", 0.5), ("Other", 0.3))}
                win.stems_panel.set_stems("_demo", parts, "Demucs v4 fine tuned")
                win.dock_stems.show()
                win.dock_stems.raise_()
                app.processEvents()
                win.grab().save(str(out / f"{theme}_{w}x{h}_stems.png"))
            d.modified = False
            win.close()
    (out / "_demo.wav").unlink(missing_ok=True)
    print(f"Saved screenshots to {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "artifacts/screenshots")
