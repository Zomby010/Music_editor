"""Audio playback with sounddevice.

The audio callback only copies from a pre-made array, so it never allocates or blocks.
If no output device exists (for example on a test server) the engine stays silent but keeps the
playhead moving so the UI still works.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import numpy as np

from music_editor.core.audio_buffer import AudioBuffer
from music_editor.core.sampler import VoiceMixer


@dataclass
class Levels:
    peak: tuple[float, float] = (0.0, 0.0)
    rms: tuple[float, float] = (0.0, 0.0)


class PlaybackEngine:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: np.ndarray = np.zeros((0, 2), np.float32)
        self._rate = 48_000
        self._pos = 0.0  # fractional frame (for speed preview)
        self._start = 0
        self._end = 0
        self._loop = False
        self._speed = 1.0
        self._playing = False
        self._stream: object | None = None
        self._stream_rate = 0
        self.levels = Levels()
        self.device_error: str | None = None
        self._fallback_clock: float | None = None
        self._fallback_start = 0.0
        self.voices = VoiceMixer()  # pads played live are mixed on top of playback

    # ----- public API -----
    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def position(self) -> int:
        """Current playhead frame in the buffer."""
        if self._playing and self._stream is None and self._fallback_clock is not None:
            elapsed = time.monotonic() - self._fallback_clock
            pos = self._fallback_start + elapsed * self._rate * self._speed
            if pos >= self._end:
                if self._loop and self._end > self._start:
                    span = self._end - self._start
                    pos = self._start + (pos - self._start) % span
                else:
                    self._playing = False
                    pos = self._end
            self._pos = pos
        return int(self._pos)

    def set_speed(self, speed: float) -> None:
        """Preview speed 0.5x to 2x (changes pitch too, like a tape). The file is not changed."""
        with self._lock:
            if self._stream is None and self._playing:
                self._fallback_start = self.position
                self._fallback_clock = time.monotonic()
            self._speed = float(min(2.0, max(0.5, speed)))

    def play(self, buf: AudioBuffer, start: int, end: int | None = None, loop: bool = False) -> None:
        end = buf.frames if end is None or end <= start else end
        data = buf.samples if buf.channels == 2 else np.repeat(buf.samples[:, :1], 2, axis=1)
        with self._lock:
            self._data = np.ascontiguousarray(data, dtype=np.float32)
            self._rate = buf.sample_rate
            self._start, self._end = max(0, start), min(end, buf.frames)
            self._pos = float(self._start)
            self._loop = loop
            self._playing = True
        self._ensure_stream()
        if self._stream is None:
            self._fallback_start = float(self._start)
            self._fallback_clock = time.monotonic()

    def open_for_pads(self, rate: int) -> None:
        """Keep an output stream open at `rate` so pads sound immediately."""
        if self._stream is None or self._stream_rate != rate:
            if not self._playing:
                self._rate = rate
            self._ensure_stream()

    def trigger(self, slot: int, buf: AudioBuffer, choke: int = 0, loop: bool = False) -> None:
        if self._stream is None or self._stream_rate != buf.sample_rate:
            self.open_for_pads(buf.sample_rate)
        self.voices.trigger(slot, buf, choke, loop)

    def release(self, slot: int, seconds: float) -> None:
        self.voices.release(slot, int(seconds * (self._stream_rate or self._rate)))

    def set_loop(self, loop: bool) -> None:
        self._loop = loop

    def stop(self) -> None:
        self._playing = False
        self.levels = Levels()

    def close(self) -> None:
        self.stop()
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()  # type: ignore[attr-defined]
                stream.close()  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass

    # ----- internals -----
    def _ensure_stream(self) -> None:
        if self._stream is not None and self._stream_rate == self._rate:
            return
        self.close_stream_only()
        try:
            import sounddevice as sd

            self._stream = sd.OutputStream(
                samplerate=self._rate, channels=2, dtype="float32", callback=self._callback, latency=0.05
            )  # "low" gives 2 ms blocks, which a busy interface thread cannot keep filled
            self._stream.start()  # type: ignore[attr-defined]
            self._stream_rate = self._rate
            self.device_error = None
        except Exception as exc:  # noqa: BLE001 - no device, no PortAudio, etc.
            self._stream = None
            self.device_error = f"No audio output available ({exc}). Playback is silent."

    def close_stream_only(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()  # type: ignore[attr-defined]
                stream.close()  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass

    def _callback(self, outdata: np.ndarray, frames: int, _time: object, _status: object) -> None:
        if not self._playing or self._end <= self._start:
            outdata.fill(0)
            self.voices.mix_into(outdata)
            if self.voices.active:
                peak = np.abs(outdata).max(axis=0)
                self.levels = Levels((float(peak[0]), float(peak[1])), (0.0, 0.0))
            return
        speed = self._speed
        idx = self._pos + np.arange(frames) * speed
        if self._loop:
            span = self._end - self._start
            idx = self._start + (idx - self._start) % span
            valid = np.ones(frames, dtype=bool)
        else:
            valid = idx < self._end
        i = np.minimum(idx.astype(np.int64), max(self._end - 1, 0))
        block = self._data[i]
        block[~valid] = 0
        outdata[:] = block
        self.voices.mix_into(outdata)
        block = outdata
        self._pos = float(idx[-1] + speed) if frames else self._pos
        if self._loop and self._pos >= self._end:
            self._pos = self._start + (self._pos - self._start) % (self._end - self._start)
        if not valid.all() or (not self._loop and self._pos >= self._end):
            self._playing = False
            self._pos = float(self._end)
        peak = np.abs(block).max(axis=0)
        rms = np.sqrt(np.mean(block * block, axis=0))
        self.levels = Levels((float(peak[0]), float(peak[1])), (float(rms[0]), float(rms[1])))
