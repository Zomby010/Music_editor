"""Effect chain presets: the built-in viral styles plus the user's own (JSON files in a folder)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from music_editor.core.dsp import Effect, chain_from_json, chain_to_json, make

VIRAL: dict[str, list[Effect]] = {
    "Slowed + reverb": [make("speed", factor=0.85), make("reverb", size=0.75, damping=0.4, wet=0.35)],
    "Sped up / nightcore": [make("speed", factor=1.25), make("high_shelf", freq=8000, db=2)],
    "Bass boosted": [
        make("low_shelf", freq=110, db=10),
        make("compressor", threshold=-20, ratio=4, attack=10, release=150),
        make("limiter", threshold=-1),
    ],
    "8D audio": [make("autopan", rate=0.12, depth=1), make("reverb", size=0.6, wet=0.25, width=1)],
    "Lo-fi": [
        make("bitcrush", bits=10, downsample=2),
        make("lowpass", freq=4200),
        make("wobble", rate=0.6, depth=4),
        make("vinyl", amount=0.4),
    ],
    "Phonk distortion": [
        make("low_shelf", freq=90, db=6),
        make("distortion", drive=28),
        make("bitcrush", bits=12),
        make("highpass", freq=40),
        make("limiter", threshold=-1),
    ],
    "Telephone / radio": [
        make("highpass", freq=400),
        make("lowpass", freq=3400),
        make("distortion", drive=8),
        make("gain", db=-4),
    ],
    "Underwater / muffled": [
        make("lowpass", freq=500),
        make("chorus", rate=0.4, depth=0.6, mix=0.5),
        make("reverb", size=0.5, wet=0.3),
    ],
    "Echo tail ending": [
        make("tail", seconds=3),
        make("delay", time=0.375, feedback=0.5, mix=0.35),
        make("reverb", size=0.7, wet=0.25),
    ],
    "Reverse reverb swell": [make("reverse_reverb", size=0.85, length=1.2, mix=0.8)],
    "Vocal chop": [make("chop", division=2, snap_key=1, seed=3)],
    "Stutter / glitch": [make("stutter", division=4, chance=0.35, seed=1)],
}


def _safe(name: str) -> str:
    return re.sub(r"[^\w\- +]", "_", name).strip() or "preset"


def save_preset(folder: Path, name: str, chain: list[Effect]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{_safe(name)}.json"
    path.write_text(json.dumps({"name": name, "effects": chain_to_json(chain)}, indent=2), encoding="utf-8")
    return path


def load_presets(folder: Path) -> dict[str, list[Effect]]:
    """The user's presets. Broken files are skipped."""
    out: dict[str, list[Effect]] = {}
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            out[str(data.get("name", path.stem))] = chain_from_json(list(data.get("effects", [])))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def delete_preset(folder: Path, name: str) -> None:
    (folder / f"{_safe(name)}.json").unlink(missing_ok=True)


def all_presets(folder: Path) -> dict[str, list[Effect]]:
    return {
        **{k: [Effect(e.kind, dict(e.params)) for e in v] for k, v in VIRAL.items()},
        **load_presets(folder),
    }
