"""Small SVG icon set drawn for this app. Icons are tinted with the theme's text colour."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

# 24x24 stroke icons (lines, round caps). Only the inner SVG elements are stored here.
_PATHS: dict[str, str] = {
    "open": '<path d="M3 7h6l2 2h10v10H3z"/>',
    "download": '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
    "export": '<path d="M12 15V4M7 9l5-5 5 5M5 20h14"/>',
    "save": '<path d="M5 4h11l3 3v13H5zM8 4v5h7V4M8 20v-6h8v6"/>',
    "undo": '<path d="M9 7H4v5M4 12a8 8 0 1 0 3-6"/>',
    "redo": '<path d="M15 7h5v5M20 12a8 8 0 1 1-3-6"/>',
    "cut": '<circle cx="6" cy="18" r="3"/><circle cx="18" cy="18" r="3"/><path d="M8 16 19 4M16 16 5 4"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M4 16V4h12"/>',
    "paste": '<rect x="5" y="5" width="14" height="16" rx="2"/><path d="M9 3h6v4H9z"/>',
    "delete": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    "trim": '<path d="M6 3v14h15M3 6h14v15"/>',
    "play": '<path d="M7 4l13 8-13 8z" fill="currentColor"/>',
    "pause": '<path d="M7 4h3v16H7zM14 4h3v16h-3z" fill="currentColor"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" fill="currentColor"/>',
    "to_start": '<path d="M6 4v16M19 4 9 12l10 8z" fill="currentColor"/>',
    "loop": '<path d="M4 11V9a3 3 0 0 1 3-3h12l-3-3M20 13v2a3 3 0 0 1-3 3H5l3 3"/>',
    "zoom_in": '<circle cx="10" cy="10" r="6"/><path d="M20 20l-5-5M7 10h6M10 7v6"/>',
    "zoom_out": '<circle cx="10" cy="10" r="6"/><path d="M20 20l-5-5M7 10h6"/>',
    "fit": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    "marker": '<path d="M6 3h12v8l-6 4-6-4zM12 15v6"/>',
    "region": '<path d="M4 4v16M20 4v16"/><rect x="7" y="8" width="10" height="8"/>',
    "settings": '<circle cx="12" cy="12" r="3"/>'
    '<path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"/>',
    "history": '<circle cx="12" cy="12" r="8"/><path d="M12 7v5l3 2"/>',
    "list": '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h.01"/>',
    "spectrum": '<path d="M4 20V10M8 20V4M12 20v-8M16 20V7M20 20v-5"/>',
    "wave": '<path d="M2 12h2l2-6 3 12 3-15 3 15 3-9 2 3h2"/>',
    "fade_in": '<path d="M3 20 21 4v16z"/>',
    "fade_out": '<path d="M3 4l18 16H3z"/>',
    "normalize": '<path d="M4 4h16M4 20h16M8 8v8M12 6v12M16 9v6"/>',
    "reverse": '<path d="M20 12H4M9 7l-5 5 5 5"/>',
    "command": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 10l3 2-3 2M12 15h5"/>',
    "focus": '<path d="M3 8V3h5M21 8V3h-5M3 16v5h5M21 16v5h-5"/><circle cx="12" cy="12" r="2"/>',
    "volume": '<path d="M4 9h4l5-4v14l-5-4H4zM17 9a4 4 0 0 1 0 6"/>',
    "silence": '<path d="M4 12h4M16 12h4M10 8v8M14 8v8"/>',
    "effects": (
        '<path d="M5 4v16M12 4v16M19 4v16"/>'
        '<circle cx="5" cy="9" r="2"/><circle cx="12" cy="15" r="2"/><circle cx="19" cy="7" r="2"/>'
    ),
    "slice": '<path d="M4 18 18 4M14 4h4v4M8 20l-4-4M12 20v-4M16 20v-8M20 20v-6"/>',
    "pads": (
        '<rect x="4" y="4" width="7" height="7" rx="1"/><rect x="13" y="4" width="7" height="7" rx="1"/>'
        '<rect x="4" y="13" width="7" height="7" rx="1"/><rect x="13" y="13" width="7" height="7" rx="1"/>'
    ),
    "library": '<path d="M4 4h4v16H4zM10 4h4v16h-4zM16 5l3.5-1 2.5 15.5-3.5 1z"/>',
    "record": '<circle cx="12" cy="12" r="6" fill="currentColor"/>',
    "split": '<path d="M12 3v6M12 9 5 16M12 9l7 7M12 9v12"/>'
    '<circle cx="5" cy="18" r="2"/><circle cx="19" cy="18" r="2"/>',
    "panel": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
}

_cache: dict[tuple[str, str], QIcon] = {}


def icon(name: str, color: str = "#e6e8ec", size: int = 24) -> QIcon:
    key = (name, color)
    if key in _cache:
        return _cache[key]
    body = _PATHS.get(name, _PATHS["info"]).replace("currentColor", color)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    ic = QIcon()
    for px in (size, size * 2):
        pm = QPixmap(QSize(px, px))
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        renderer.render(painter)
        painter.end()
        ic.addPixmap(pm)
    _cache[key] = ic
    return ic


def names() -> list[str]:
    return list(_PATHS)
