"""AI stem splitting: model catalogue, hardware detection, the optional AI Pack, cache and the job runner.

The heavy work happens in a separate process (`separator_worker.py`) so it can be cancelled and can never
freeze or crash the editor. This module has no Qt imports.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from threading import Event

import numpy as np

from music_editor import config
from music_editor.core import io
from music_editor.core.audio_buffer import AudioBuffer

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class AIError(RuntimeError):
    """Something went wrong while splitting. The message is written for the user."""


class Quality(StrEnum):
    FAST = "fast"
    BALANCED = "balanced"
    BEST = "best"


class Mode(StrEnum):
    TWO = "2stems"  # vocals + instrumental
    FOUR = "4stems"  # vocals, drums, bass, other
    SIX = "6stems"  # vocals, drums, bass, guitar, piano, other
    DRUMS = "drums"  # kick, snare, toms, hh, ride, crash
    KARAOKE = "karaoke"  # lead vocals vs backing
    DEREVERB = "dereverb"  # remove echo and reverb
    DENOISE = "denoise"  # remove noise


MODE_LABELS = {
    Mode.TWO: "2 stems: vocals + instrumental (beat)",
    Mode.FOUR: "4 stems: vocals, drums, bass, other",
    Mode.SIX: "6 stems: vocals, drums, bass, guitar, piano, other",
    Mode.DRUMS: "Drum parts: kick, snare, toms, hi-hat, ride, crash",
    Mode.KARAOKE: "Lead vocals vs backing vocals",
    Mode.DEREVERB: "Remove echo and reverb",
    Mode.DENOISE: "Remove noise",
}


@dataclass(frozen=True)
class ModelSpec:
    filename: str
    label: str
    mode: Mode
    quality: Quality
    size_mb: int
    good_at: str
    speed: float  # seconds of processing per second of audio on a typical laptop CPU


MODELS: list[ModelSpec] = [
    ModelSpec(
        "UVR-MDX-NET-Inst_HQ_3.onnx",
        "MDX-Net Inst HQ3",
        Mode.TWO,
        Quality.FAST,
        64,
        "Quick vocal / beat split, runs fine on CPU",
        0.35,
    ),
    ModelSpec(
        "htdemucs_ft.yaml",
        "Demucs v4 fine tuned (2 stem mode)",
        Mode.TWO,
        Quality.BALANCED,
        320,
        "Natural sounding beats with few artefacts",
        1.2,
    ),
    ModelSpec(
        "model_bs_roformer_ep_317_sdr_12.9755.ckpt",
        "BS-RoFormer (SDR 12.97)",
        Mode.TWO,
        Quality.BEST,
        640,
        "Cleanest vocals and instrumentals available for free",
        3.0,
    ),
    ModelSpec(
        "htdemucs.yaml", "Demucs v4", Mode.FOUR, Quality.FAST, 80, "Vocals, drums, bass, other, quickly", 0.6
    ),
    ModelSpec(
        "htdemucs_ft.yaml",
        "Demucs v4 fine tuned",
        Mode.FOUR,
        Quality.BALANCED,
        320,
        "Better drums and bass than plain Demucs",
        1.2,
    ),
    ModelSpec(
        "htdemucs_ft.yaml",
        "Demucs v4 fine tuned",
        Mode.FOUR,
        Quality.BEST,
        320,
        "Best free 4 stem model",
        1.2,
    ),
    ModelSpec(
        "htdemucs_6s.yaml",
        "Demucs v4 6 stems",
        Mode.SIX,
        Quality.BALANCED,
        80,
        "Adds guitar and piano stems",
        0.8,
    ),
    ModelSpec(
        "MDX23C-DrumSep-aufr33-jarredou.ckpt",
        "DrumSep MDX23C",
        Mode.DRUMS,
        Quality.BALANCED,
        420,
        "Splits a drum stem into kick, snare, toms, hi-hat, ride and crash",
        1.5,
    ),
    ModelSpec(
        "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt",
        "Mel-RoFormer Karaoke",
        Mode.KARAOKE,
        Quality.BEST,
        870,
        "Separates the lead singer from backing vocals",
        3.0,
    ),
    ModelSpec(
        "UVR-DeEcho-DeReverb.pth",
        "UVR De-Echo De-Reverb",
        Mode.DEREVERB,
        Quality.BALANCED,
        220,
        "Dries up vocals recorded in a room or with heavy reverb",
        1.0,
    ),
    ModelSpec(
        "UVR-DeNoise.pth",
        "UVR De-Noise",
        Mode.DENOISE,
        Quality.BALANCED,
        120,
        "Removes hiss and background noise",
        0.8,
    ),
]


def pick_model(mode: Mode, quality: Quality) -> ModelSpec:
    """The model for a mode and quality, falling back to the closest quality that exists."""
    order = [quality, Quality.BALANCED, Quality.FAST, Quality.BEST]
    for q in order:
        for m in MODELS:
            if m.mode is mode and m.quality is q:
                return m
    raise AIError(f"No model for {mode}")


def unique_models() -> list[ModelSpec]:
    seen: set[str] = set()
    out = []
    for m in MODELS:
        if m.filename not in seen:
            seen.add(m.filename)
            out.append(m)
    return out


# ------------------------------------------------------------------ AI Pack and hardware
def ai_pack_dir() -> Path:
    return config.data_dir() / "ai_pack"


def models_dir() -> Path:
    return config.data_dir() / "models"


def cache_dir() -> Path:
    return config.data_dir() / "stems_cache"


def ensure_ai_path() -> None:
    """Make packages installed into the AI Pack folder importable."""
    pack = str(ai_pack_dir())
    if ai_pack_dir().is_dir() and pack not in sys.path:
        sys.path.append(pack)


def ai_pack_installed() -> bool:
    ensure_ai_path()
    return importlib.util.find_spec("audio_separator") is not None


@dataclass
class Hardware:
    device: str  # "cuda", "directml" or "cpu"
    name: str
    speedup: float  # how much faster than CPU, for time estimates

    @property
    def label(self) -> str:
        return {"cuda": "NVIDIA GPU", "directml": "GPU (DirectML)", "cpu": "CPU"}[
            self.device
        ] + f" – {self.name}"


def detect_hardware() -> Hardware:
    """Best available device. Imports are guarded: without the AI Pack this reports the CPU."""
    import platform

    cpu = Hardware("cpu", platform.processor() or platform.machine() or "processor", 1.0)
    if not ai_pack_installed():
        return cpu
    try:
        import torch

        if torch.cuda.is_available():
            return Hardware("cuda", torch.cuda.get_device_name(0), 10.0)
    except Exception:  # noqa: BLE001
        pass
    try:
        import onnxruntime

        if "DmlExecutionProvider" in onnxruntime.get_available_providers():
            return Hardware("directml", "DirectML", 4.0)
    except Exception:  # noqa: BLE001
        pass
    return cpu


def estimate_seconds(spec: ModelSpec, duration: float, hw: Hardware) -> float:
    """Rough time to split `duration` seconds of audio. Shown to the user before starting."""
    return max(3.0, spec.speed * duration / hw.speedup + 4.0)


# audio-separator imports these but does not list them, and newer librosa no longer pulls them in.
AI_PACK_EXTRAS = ["audioread"]


def pip_command(gpu: bool) -> list[str]:
    extra = "gpu" if gpu else "cpu"
    if sys.platform == "win32" and not gpu:
        extra = "cpu"
    return [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--upgrade",
        "--target",
        str(ai_pack_dir()),
        f"audio-separator[{extra}]>=0.49",
        *AI_PACK_EXTRAS,
    ]


def install_ai_pack(
    gpu: bool, progress: Callable[[float, str], None] | None = None, cancel: Event | None = None
) -> str:
    """Install the AI runtime (PyTorch, ONNX Runtime, audio-separator) into the user data folder.

    About 1 GB on CPU, 3 GB with NVIDIA support. Returns a message for the user.
    """
    if getattr(sys, "frozen", False):
        return install_ai_pack_zip(progress, cancel)
    ai_pack_dir().mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        pip_command(gpu),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        creationflags=_NO_WINDOW,
    )
    assert proc.stdout is not None
    tail: list[str] = []
    done = 0
    for line in proc.stdout:
        if cancel is not None and cancel.is_set():
            proc.kill()
            raise AIError("AI Pack install cancelled.")
        line = line.strip()
        tail = (tail + [line])[-5:]
        if line.startswith(("Collecting", "Downloading", "Installing")):
            done += 1
            if progress:
                progress(min(0.95, done / 60), line[:90])
    if proc.wait() != 0:
        raise AIError("AI Pack install failed: " + " ".join(tail[-2:]))
    if progress:
        progress(1.0, "Installed")
    return "AI Pack installed."


def ai_pack_zip_url(version: str = config.APP_VERSION) -> str:
    os_name = "windows" if sys.platform == "win32" else "linux"
    return (
        f"https://github.com/{config.GITHUB_REPO}/releases/download/v{version}/"
        f"MusicEditor-AI-Pack-{version}-{os_name}-cpu.zip"
    )


def install_ai_pack_zip(
    progress: Callable[[float, str], None] | None = None,
    cancel: Event | None = None,
    url: str | None = None,
) -> str:
    """Installed builds have no pip: download the prebuilt AI Pack zip from the release and unzip it.

    The download resumes where it stopped if it is interrupted.
    """
    import urllib.request
    import zipfile

    url = url or ai_pack_zip_url()
    part = config.data_dir() / "ai_pack.zip.part"
    part.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() else 0
    req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            resumed = r.status == 206
            total = int(r.headers.get("Content-Length", 0)) + (have if resumed else 0)
            mode = "ab" if resumed else "wb"
            done = have if resumed else 0
            with open(part, mode) as f:
                while chunk := r.read(1 << 20):
                    if cancel is not None and cancel.is_set():
                        raise AIError("AI Pack download paused. Start it again to continue.")
                    f.write(chunk)
                    done += len(chunk)
                    if progress and total:
                        progress(0.9 * done / total, f"Downloading AI Pack: {done >> 20} of {total >> 20} MB")
    except OSError as e:
        raise AIError(f"Couldn't download the AI Pack ({e}). Check your connection and try again.") from e
    if progress:
        progress(0.92, "Unpacking")
    try:
        with zipfile.ZipFile(part) as z:
            z.extractall(ai_pack_dir())
    except zipfile.BadZipFile as e:
        part.unlink(missing_ok=True)
        raise AIError("The AI Pack download was damaged. Please try again.") from e
    part.unlink(missing_ok=True)
    ensure_ai_path()
    if progress:
        progress(1.0, "Installed")
    return "AI Pack installed."


# ------------------------------------------------------------------ models
def model_checksums() -> dict[str, str]:
    try:
        import audio_separator

        path = Path(audio_separator.__file__).parent / "model-checksums.json"
        return dict(json.loads(path.read_text(encoding="utf-8")).get("sha256", {}))
    except Exception:  # noqa: BLE001
        return {}


def model_files(spec: ModelSpec) -> list[Path]:
    """Files on disk that belong to a model (weights plus configs)."""
    d = models_dir()
    if not d.is_dir():
        return []
    stem = Path(spec.filename).stem
    return [p for p in d.iterdir() if p.is_file() and (p.name == spec.filename or stem in p.name)]


def model_installed(spec: ModelSpec) -> bool:
    return any(p.name == spec.filename for p in model_files(spec)) or (
        spec.filename.endswith(".yaml") and bool(model_files(spec))
    )


def model_disk_usage() -> int:
    d = models_dir()
    return sum(p.stat().st_size for p in d.rglob("*") if p.is_file()) if d.is_dir() else 0


def delete_model(spec: ModelSpec) -> None:
    for p in model_files(spec):
        p.unlink(missing_ok=True)


def verify_model(spec: ModelSpec) -> bool | None:
    """Check a downloaded model against the published SHA-256. None when no checksum is published."""
    expected = model_checksums().get(spec.filename)
    path = models_dir() / spec.filename
    if not expected or not path.exists():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest() == expected


# ------------------------------------------------------------------ splitting
STEM_RE = re.compile(r"_\(([^)]+)\)")


def stem_name_from_file(path: Path) -> str:
    """audio-separator writes 'song_(Vocals)_model.wav'. Return 'Vocals'."""
    m = STEM_RE.search(path.stem)
    return m.group(1) if m else path.stem


def audio_hash(buf: AudioBuffer) -> str:
    h = hashlib.sha1()
    h.update(str((buf.sample_rate, buf.samples.shape)).encode())
    h.update(np.ascontiguousarray(buf.samples).tobytes())
    return h.hexdigest()[:16]


@dataclass
class SplitRequest:
    audio: AudioBuffer
    mode: Mode
    quality: Quality = Quality.BALANCED
    device: str = "auto"  # auto, cpu
    name: str = "audio"


@dataclass
class SplitResult:
    stems: dict[str, AudioBuffer] = field(default_factory=dict)
    model: str = ""
    from_cache: bool = False


def worker_command(args: dict[str, object]) -> list[str]:
    if getattr(sys, "frozen", False):
        # Installed builds: the app executable runs the worker when given this flag (see app.main).
        return [sys.executable, "--separator-worker", json.dumps(args)]
    return [sys.executable, "-m", "music_editor.services.separator_worker", json.dumps(args)]


_PCT = re.compile(r"(\d{1,3})%\|")


def run_worker(
    args: dict[str, object], progress: Callable[[float, str], None] | None, cancel: Event | None
) -> dict[str, object]:
    """Run the separation worker process, relay progress, and return its final JSON message."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).resolve().parents[2]), str(ai_pack_dir()), env.get("PYTHONPATH", "")]
    )
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        worker_command(args),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
        creationflags=_NO_WINDOW,
        bufsize=1,
    )
    assert proc.stdout is not None
    result: dict[str, object] = {}
    tail: list[str] = []
    buf = ""
    while True:
        if cancel is not None and cancel.is_set():
            proc.kill()
            raise AIError("Split cancelled.")
        ch = proc.stdout.read(1)
        if not ch:
            break
        if ch not in "\r\n":
            buf += ch
            continue
        line, buf = buf.strip(), ""
        if not line:
            continue
        if line.startswith("@@"):
            msg = json.loads(line[2:])
            if msg.get("type") == "progress" and progress:
                progress(float(msg["value"]), str(msg.get("text", "")))
            elif msg.get("type") in ("result", "error"):
                result = msg
            continue
        tail = (tail + [line])[-6:]
        m = _PCT.search(line)
        if m and progress:
            progress(0.1 + 0.85 * int(m.group(1)) / 100, "Splitting")
    proc.wait()
    if result.get("type") == "error":
        raise AIError(str(result.get("message")))
    if not result:
        raise AIError("The AI process stopped unexpectedly: " + " ".join(tail[-3:]))
    return result


def split(
    req: SplitRequest, progress: Callable[[float, str], None] | None = None, cancel: Event | None = None
) -> SplitResult:
    """Split audio into stems with the chosen model. Results are cached by audio + model + device."""
    if not ai_pack_installed():
        raise AIError("The AI Pack isn't installed yet. Use AI > Install AI Pack first.")
    spec = pick_model(req.mode, req.quality)
    key = f"{audio_hash(req.audio)}_{Path(spec.filename).stem}_{req.mode.value}"
    out_dir = cache_dir() / key
    if out_dir.is_dir() and any(out_dir.glob("*.wav")):
        stems = _load_stems(out_dir, req.audio)
        if stems:
            return SplitResult(stems, spec.label, from_cache=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    if progress:
        progress(0.02, "Preparing audio")
    with tempfile.TemporaryDirectory(prefix="music-editor-split-") as tmp:
        src = io.save(
            req.audio, Path(tmp) / f"{_safe(req.name)}.wav", io.ExportOptions(io.ExportFormat.WAV, 32)
        )
        args = {
            "input": str(src),
            "output_dir": str(out_dir),
            "model": spec.filename,
            "model_dir": str(models_dir()),
            "device": req.device,
        }
        try:
            run_worker(args, progress, cancel)
        except AIError:
            shutil.rmtree(out_dir, ignore_errors=True)
            raise
    stems = _load_stems(out_dir, req.audio)
    if not stems:
        raise AIError("The model finished but produced no stems.")
    if progress:
        progress(1.0, "Done")
    return SplitResult(stems, spec.label)


def download_model(
    spec: ModelSpec, progress: Callable[[float, str], None] | None = None, cancel: Event | None = None
) -> None:
    if not ai_pack_installed():
        raise AIError("Install the AI Pack first.")
    run_worker(
        {"download_only": True, "model": spec.filename, "model_dir": str(models_dir())}, progress, cancel
    )
    if verify_model(spec) is False:
        delete_model(spec)
        raise AIError(f"{spec.label} failed its checksum and was removed. Try downloading it again.")


def _safe(name: str) -> str:
    return re.sub(r"[^\w\- ]", "_", name).strip() or "audio"


def _load_stems(folder: Path, like: AudioBuffer) -> dict[str, AudioBuffer]:
    stems: dict[str, AudioBuffer] = {}
    for p in sorted(folder.glob("*.wav")):
        buf = io.load(p, sample_rate=like.sample_rate, channels=like.channels)
        # Models pad or trim slightly; match the source length so stems line up with the original.
        if buf.frames != like.frames:
            data = np.zeros((like.frames, like.channels), np.float32)
            n = min(like.frames, buf.frames)
            data[:n] = buf.samples[:n]
            buf = AudioBuffer(data, like.sample_rate)
        stems[stem_name_from_file(p)] = buf
    return stems


def clear_cache() -> int:
    size = sum(p.stat().st_size for p in cache_dir().rglob("*") if p.is_file()) if cache_dir().is_dir() else 0
    shutil.rmtree(cache_dir(), ignore_errors=True)
    return size


STEM_COLORS = {
    "vocals": "stem_vocals",
    "lead": "stem_vocals",
    "backing": "stem_vocals",
    "drums": "stem_drums",
    "bass": "stem_bass",
    "other": "stem_other",
    "instrumental": "stem_other",
    "guitar": "stem_other",
    "piano": "stem_other",
    "kick": "stem_kick",
    "snare": "stem_snare",
    "hh": "stem_hats",
    "hihat": "stem_hats",
    "hi-hat": "stem_hats",
    "ride": "stem_hats",
    "crash": "stem_hats",
    "toms": "stem_drums",
}


def stem_color_token(name: str) -> str:
    low = name.lower()
    for key, tok in STEM_COLORS.items():
        if key in low:
            return tok
    return "stem_other"
