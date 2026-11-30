"""Recording from a microphone or line input, with an input level, count in and optional monitoring."""

from __future__ import annotations

import threading
from typing import Any

import numpy as np

from music_editor.core.audio_buffer import AudioBuffer


def input_devices() -> list[tuple[int, str]]:
    """(index, name) of every input device, or an empty list without PortAudio."""
    try:
        import sounddevice as sd

        return [
            (i, str(d["name"]))
            for i, d in enumerate(sd.query_devices())
            if int(d.get("max_input_channels", 0)) > 0
        ]
    except Exception:  # noqa: BLE001
        return []


def click_track(bpm: float, beats: int, rate: int) -> AudioBuffer:
    """Count in clicks: a higher click on the first beat of each bar."""
    step = int(60.0 / bpm * rate)
    out = np.zeros((step * beats, 2), np.float32)
    n = int(0.03 * rate)
    t = np.arange(n) / rate
    for b in range(beats):
        freq = 1600 if b % 4 == 0 else 1000
        click = (np.sin(2 * np.pi * freq * t) * np.exp(-t * 120) * 0.6).astype(np.float32)
        out[b * step : b * step + n] += click[:, None]
    return AudioBuffer(out, rate)


class Recorder:
    """Captures blocks in the audio callback. `level` is the latest input peak (0..1)."""

    def __init__(self, rate: int = 48_000, channels: int = 2, device: int | None = None) -> None:
        self.rate = rate
        self.channels = channels
        self.device = device
        self.monitor = False
        self.level = 0.0
        self.error: str | None = None
        self._blocks: list[np.ndarray] = []
        self._lock = threading.Lock()
        self._stream: Any = None
        self._skip = 0  # frames to drop at the start (the count in)
        self.recording = False

    def start(self, skip_frames: int = 0) -> bool:
        self._blocks = []
        self._skip = skip_frames
        try:
            import sounddevice as sd

            kwargs: dict[str, Any] = {"samplerate": self.rate, "channels": self.channels, "dtype": "float32"}
            if self.device is not None:
                kwargs["device"] = (self.device, None) if self.monitor else self.device
            if self.monitor:
                self._stream = sd.Stream(callback=self._duplex, **kwargs)
            else:
                self._stream = sd.InputStream(callback=self._input, **kwargs)
            self._stream.start()
            self.recording = True
            self.error = None
            return True
        except Exception as exc:  # noqa: BLE001
            self.error = f"Couldn't open the input ({exc})."
            self._stream = None
            return False

    def _store(self, indata: np.ndarray) -> None:
        self.level = float(np.abs(indata).max()) if indata.size else 0.0
        data = indata
        if self._skip > 0:
            drop = min(self._skip, data.shape[0])
            self._skip -= drop
            data = data[drop:]
        if data.shape[0]:
            with self._lock:
                self._blocks.append(data.copy())

    def _input(self, indata: np.ndarray, _frames: int, _time: object, _status: object) -> None:
        self._store(indata)

    def _duplex(self, indata: np.ndarray, outdata: np.ndarray, _frames: int, _t: object, _s: object) -> None:
        self._store(indata)
        outdata[:] = indata[:, : outdata.shape[1]] if indata.shape[1] >= outdata.shape[1] else indata[:, :1]

    def stop(self) -> AudioBuffer:
        stream, self._stream = self._stream, None
        self.recording = False
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:  # noqa: BLE001
                pass
        with self._lock:
            data = np.concatenate(self._blocks) if self._blocks else np.zeros((0, self.channels), np.float32)
            self._blocks = []
        if data.shape[1] == 1:
            data = np.repeat(data, 2, axis=1)
        return AudioBuffer(np.ascontiguousarray(data, dtype=np.float32), self.rate)

    def feed(self, block: np.ndarray) -> None:
        """Push a block as if it came from the device (used by tests)."""
        self._store(block.astype(np.float32))
