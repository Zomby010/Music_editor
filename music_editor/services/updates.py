"""Manual "Check for updates" against the project's GitHub Releases. Nothing is downloaded automatically."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from music_editor import config

RELEASES_API = f"https://api.github.com/repos/{config.GITHUB_REPO}/releases/latest"


@dataclass
class UpdateInfo:
    current: str
    latest: str
    url: str
    notes: str

    @property
    def newer(self) -> bool:
        return version_tuple(self.latest) > version_tuple(self.current)


def version_tuple(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v.split("-")[0])
    return tuple(int(n) for n in nums[:3]) or (0,)


def parse_release(data: dict[str, object], current: str = config.APP_VERSION) -> UpdateInfo:
    tag = str(data.get("tag_name") or data.get("name") or "0")
    return UpdateInfo(
        current, tag.lstrip("vV"), str(data.get("html_url", "")), str(data.get("body") or "")[:2000]
    )


def check(timeout: float = 10.0) -> UpdateInfo:
    """Ask GitHub for the latest release. Raises OSError (with a plain message) when offline."""
    req = urllib.request.Request(
        RELEASES_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "music-editor-update-check"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https URL
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise OSError("No releases have been published yet.") from exc
        raise OSError(f"GitHub answered {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise OSError("Couldn't reach GitHub. Check your internet connection.") from exc
    return parse_release(data)
