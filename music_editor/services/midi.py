"""Optional MIDI input for the pads (needs `mido` and `python-rtmidi`, installed with the [midi] extra)."""

from __future__ import annotations

import contextlib
from typing import Any

FIRST_NOTE = 36  # C1, the usual first pad on drum controllers


def available() -> tuple[bool, str]:
    try:
        import mido

        mido.get_input_names()
        return True, ""
    except ImportError:
        return False, "MIDI needs the optional packages: pip install mido python-rtmidi"
    except Exception as exc:  # noqa: BLE001 - backend missing
        return False, f"MIDI isn't available here ({exc})."


def input_names() -> list[str]:
    ok, _ = available()
    if not ok:
        return []
    import mido

    return list(mido.get_input_names())


def note_to_pad(note: int) -> int | None:
    """MIDI note to pad index 0..15 of the current bank."""
    i = note - FIRST_NOTE
    return i if 0 <= i < 16 else None


class MidiInput:
    """Polled from a Qt timer so pad playing stays on the UI thread."""

    def __init__(self) -> None:
        self.port: Any = None
        self.name = ""

    def open(self, name: str) -> str:
        self.close()
        if not name:
            return ""
        try:
            import mido

            self.port = mido.open_input(name)
            self.name = name
            return f"Listening to {name}."
        except Exception as exc:  # noqa: BLE001
            self.port = None
            return f"Couldn't open {name}: {exc}"

    def poll(self) -> list[tuple[str, int, int]]:
        """Pending (kind, note, velocity) where kind is 'on' or 'off'."""
        out: list[tuple[str, int, int]] = []
        if self.port is None:
            return out
        for msg in self.port.iter_pending():
            if msg.type == "note_on" and msg.velocity > 0:
                out.append(("on", msg.note, msg.velocity))
            elif msg.type in ("note_off", "note_on"):
                out.append(("off", msg.note, 0))
        return out

    def close(self) -> None:
        if self.port is not None:
            with contextlib.suppress(Exception):
                self.port.close()
        self.port = None
        self.name = ""
