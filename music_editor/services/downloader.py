"""Download audio from links with yt-dlp.

No Qt here so it can be tested on its own; the UI runs these functions in a worker thread.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from typing import Any

from music_editor import config

URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


class DownloadError(RuntimeError):
    """A download failed. The message is written for the user."""


class DownloadCancelled(DownloadError):
    pass


@dataclass
class LinkInfo:
    url: str
    title: str = ""
    uploader: str = ""
    duration: float = 0.0
    thumbnail: str = ""
    extractor: str = ""


@dataclass
class DownloadResult:
    path: Path
    info: LinkInfo
    downloaded_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))


@dataclass
class DownloadRequest:
    url: str
    start: float | None = None  # seconds, only grab part of the audio
    end: float | None = None
    cookies_file: Path | None = None


def find_url(text: str) -> str | None:
    """Return the first link in some text (used for clipboard detection)."""
    m = URL_RE.search(text or "")
    return m.group(0).rstrip(").,;") if m else None


def friendly_error(exc: BaseException) -> str:
    """Turn yt-dlp errors into short messages a person can act on."""
    text = str(exc)
    low = text.lower()
    if "private" in low:
        return "This link is private. Use a cookies file from a browser where you are signed in."
    if "sign in" in low or "login" in low or "cookies" in low:
        return "This site wants you to be signed in. Choose a cookies file in Settings and try again."
    if "unsupported url" in low:
        return "This website isn't supported, or the link isn't a page with audio or video."
    if "http error 429" in low or "too many requests" in low:
        return "The site is limiting downloads right now. Wait a few minutes and try again."
    if "http error 403" in low or "forbidden" in low:
        return "The site blocked the download. Try 'Update downloader', then try again."
    if "unavailable" in low or "removed" in low or "not available" in low:
        return "This video or sound is unavailable (removed, region locked or age restricted)."
    if "unable to download" in low or "network" in low or "timed out" in low or "resolve" in low:
        return "Couldn't reach the site. Check your internet connection."
    if "ffmpeg" in low:
        return "FFmpeg is needed for this download but wasn't found."
    first = text.replace("ERROR:", "").strip().splitlines()[0] if text.strip() else type(exc).__name__
    return f"Download failed: {first[:200]}"


def _base_opts(req: DownloadRequest | None = None) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "noprogress": True,
        "socket_timeout": 20,
        "retries": 3,
    }
    try:
        from music_editor.core.io import ffmpeg_path

        opts["ffmpeg_location"] = ffmpeg_path()
    except Exception:  # noqa: BLE001 - yt-dlp will report it if it needs ffmpeg
        pass
    if req and req.cookies_file:
        opts["cookiefile"] = str(req.cookies_file)
    return opts


def _info_from(url: str, data: dict[str, Any]) -> LinkInfo:
    return LinkInfo(
        url=url,
        title=str(data.get("title") or ""),
        uploader=str(data.get("uploader") or data.get("channel") or data.get("creator") or ""),
        duration=float(data.get("duration") or 0.0),
        thumbnail=str(data.get("thumbnail") or ""),
        extractor=str(data.get("extractor_key") or data.get("extractor") or ""),
    )


def fetch_info(url: str, cookies_file: Path | None = None) -> LinkInfo:
    """Look up title, uploader, duration and thumbnail without downloading."""
    import yt_dlp

    try:
        with yt_dlp.YoutubeDL(_base_opts(DownloadRequest(url, cookies_file=cookies_file))) as ydl:
            data = ydl.extract_info(url, download=False)
    except Exception as exc:  # noqa: BLE001
        raise DownloadError(friendly_error(exc)) from exc
    if data is None:
        raise DownloadError("Nothing found at this link.")
    return _info_from(url, data)


# Sites yt-dlp can search by name. Other sites work by pasting a link.
SEARCH_SOURCES = {"YouTube": "ytsearch", "SoundCloud": "scsearch"}


def search(query: str, source: str = "YouTube", limit: int = 10) -> list[LinkInfo]:
    """Search a site by name without downloading anything."""
    import yt_dlp

    opts = _base_opts()
    opts.update({"extract_flat": "in_playlist", "noplaylist": False})
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            data = ydl.extract_info(f"{SEARCH_SOURCES[source]}{limit}:{query}", download=False)
    except Exception as exc:  # noqa: BLE001
        raise DownloadError(friendly_error(exc)) from exc
    results = []
    for entry in (data or {}).get("entries") or []:
        url = str((entry or {}).get("webpage_url") or (entry or {}).get("url") or "")
        if url.startswith("http"):
            results.append(_info_from(url, entry))
    return results


def safe_filename(name: str, max_len: int = 120) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "download"
    return cleaned[:max_len]


def download(
    req: DownloadRequest,
    out_dir: Path | None = None,
    progress: Callable[[float, str], None] | None = None,
    cancel: Event | None = None,
) -> DownloadResult:
    """Download the best audio for a link. `progress(fraction, text)` is called as data arrives."""
    import yt_dlp

    out_dir = Path(out_dir or config.downloads_dir())
    out_dir.mkdir(parents=True, exist_ok=True)

    def hook(d: dict[str, Any]) -> None:
        if cancel is not None and cancel.is_set():
            raise DownloadCancelled("Download cancelled.")
        if progress is None:
            return
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            frac = (done / total) if total else 0.0
            speed = d.get("_speed_str") or ""
            progress(min(frac, 0.99), f"Downloading {speed}".strip())
        elif d.get("status") == "finished":
            progress(0.99, "Finishing")

    opts = _base_opts(req)
    opts.update(
        {
            "format": "bestaudio/best",
            "outtmpl": str(out_dir / "%(title).100B [%(id)s].%(ext)s"),
            "progress_hooks": [hook],
            "restrictfilenames": False,
            "windowsfilenames": True,
            "writethumbnail": False,
            # Keep the source's own codec (no re-encoding, so no quality loss), but put it in a
            # plain audio file that music players recognise, with title and artist tags.
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "best"},
                {"key": "FFmpegMetadata", "add_metadata": True},
            ],
        }
    )
    if req.start is not None or req.end is not None:
        from yt_dlp.utils import download_range_func

        start = req.start or 0.0
        end = req.end if req.end is not None else float("inf")
        opts["download_ranges"] = download_range_func(None, [(start, end)])
        opts["force_keyframes_at_cuts"] = True

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            data = ydl.extract_info(req.url, download=True)
            if data is None:
                raise DownloadError("Nothing found at this link.")
            if data.get("_type") == "playlist" and data.get("entries"):
                data = next(e for e in data["entries"] if e)
            path = Path(ydl.prepare_filename(data))
            requested = data.get("requested_downloads") or []
            if requested and requested[0].get("filepath"):
                path = Path(requested[0]["filepath"])
    except DownloadError:
        raise
    except Exception as exc:  # noqa: BLE001
        if cancel is not None and cancel.is_set():
            raise DownloadCancelled("Download cancelled.") from exc
        raise DownloadError(friendly_error(exc)) from exc
    if not path.exists():
        raise DownloadError("The download finished but the file is missing.")
    result = DownloadResult(path, _info_from(req.url, data))
    if progress:
        progress(1.0, "Done")
    add_to_history(result)
    return result


# ----- history -----
def history_file() -> Path:
    return config.data_dir() / "download_history.json"


def load_history() -> list[dict[str, Any]]:
    try:
        data = json.loads(history_file().read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def add_to_history(result: DownloadResult, limit: int = 500) -> None:
    items = load_history()
    entry = {"path": str(result.path), "downloaded_at": result.downloaded_at, **asdict(result.info)}
    items.insert(0, entry)
    history_file().parent.mkdir(parents=True, exist_ok=True)
    history_file().write_text(json.dumps(items[:limit], indent=2), encoding="utf-8")


def clear_history() -> None:
    """Forget past downloads. The files themselves are not touched."""
    history_file().unlink(missing_ok=True)


# ----- updating yt-dlp -----
def downloader_version() -> str:
    try:
        from yt_dlp.version import __version__

        return str(__version__)
    except ImportError:
        return "not installed"


def update_downloader() -> str:
    """Update yt-dlp in place. Returns a message for the user."""
    if getattr(sys, "frozen", False):
        return "This build updates the downloader with the app. Use Help > Check for updates."
    proc = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return "Update failed: " + (proc.stderr.strip().splitlines() or ["unknown error"])[-1]
    return "Downloader updated. Restart the app to use the new version."
