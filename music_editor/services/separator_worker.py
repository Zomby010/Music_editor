"""Separate process that runs audio-separator. Talks to the app with '@@{json}' lines on stdout.

Run as: python -m music_editor.services.separator_worker '{"input": ..., "output_dir": ..., "model": ...}'
"""

from __future__ import annotations

import json
import logging
import sys
import traceback


def emit(kind: str, **data: object) -> None:
    print("@@" + json.dumps({"type": kind, **data}), flush=True)


def main(argv: list[str]) -> int:
    args = json.loads(argv[1])
    try:
        from audio_separator.separator import Separator
    except ImportError as exc:
        missing = getattr(exc, "name", None) or ""
        if not missing or missing.startswith("audio_separator"):
            emit("error", message="The AI Pack isn't installed. Use AI > Install AI Pack.", details=str(exc))
        else:
            # audio-separator is there but one of its parts failed to load.
            emit(
                "error",
                message=f"The AI Pack is incomplete ({exc}). Reinstall it from AI > Install AI Pack.",
                details=traceback.format_exc(),
            )
        return 2
    try:
        emit("progress", value=0.03, text="Loading model")
        kwargs: dict[str, object] = {
            "log_level": logging.WARNING,
            "model_file_dir": args["model_dir"],
            "output_dir": args.get("output_dir"),
            "output_format": "WAV",
        }
        if args.get("device") == "cpu":
            import os

            os.environ["CUDA_VISIBLE_DEVICES"] = ""
        sep = Separator(**kwargs)
        sep.load_model(model_filename=args["model"])
        if args.get("download_only"):
            emit("result", files=[])
            return 0
        emit("progress", value=0.1, text="Splitting")
        files = sep.separate(args["input"])
        out_dir = args.get("output_dir") or ""
        paths = [f if f.startswith(("/", "\\")) or ":" in f[:3] else f"{out_dir}/{f}" for f in files]
        emit("result", files=paths)
        return 0
    except MemoryError:
        emit("error", message="Ran out of memory. Try a shorter selection or the Fast quality.")
    except Exception as exc:  # noqa: BLE001
        text = str(exc)
        if "CUDA out of memory" in text:
            emit("error", message="The graphics card ran out of memory. Choose CPU in the split dialog.")
        elif "urlopen" in text or "HTTPSConnection" in text or "ConnectionError" in text:
            emit("error", message="Couldn't download the model. Check your internet connection.")
        else:
            emit("error", message=f"Split failed: {text[:300]}", details=traceback.format_exc())
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
