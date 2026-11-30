"""Build the offline AI Pack zip for frozen builds: torch (CPU) + audio-separator for this OS.

The installed app downloads this zip from the GitHub release on first use of splitting and unzips it
into its data folder. Must run on the same Python minor version as the app build (3.12).

    python scripts/build_ai_pack.py dist/
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from music_editor import config  # noqa: E402
from music_editor.services.ai import AI_PACK_EXTRAS  # noqa: E402


def main(out: Path) -> int:
    os_name = "windows" if sys.platform == "win32" else "linux"
    target = ROOT / "packaging" / "build" / "ai_pack"
    if target.exists():
        shutil.rmtree(target)
    pip = [sys.executable, "-m", "pip", "install", "--no-cache-dir", "--target", str(target)]
    # One resolve, so audio-separator reuses the CPU torch (the "+cpu" wheels win over PyPI's CUDA ones).
    cpu_index = "https://download.pytorch.org/whl/cpu"
    subprocess.run(
        [
            *pip,
            "--extra-index-url",
            cpu_index,
            "torch",
            "torchvision",
            "audio-separator[cpu]>=0.49",
            *AI_PACK_EXTRAS,
        ],
        check=True,
    )
    out.mkdir(parents=True, exist_ok=True)
    name = out / f"MusicEditor-AI-Pack-{config.APP_VERSION}-{os_name}-cpu"
    shutil.make_archive(str(name), "zip", target)
    print(f"Built {name}.zip")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist"))
