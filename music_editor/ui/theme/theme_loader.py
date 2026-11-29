"""Fill theme.qss.template from tokens.json and apply it. Lives in ui/theme/theme_loader.py."""

from __future__ import annotations

import json
import re
from pathlib import Path

from PySide6.QtWidgets import QApplication

THEME_DIR = Path(__file__).parent
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def load_tokens(mode: str = "dark", scale: float = 1.0, accent: str | None = None) -> dict[str, str]:
    """Return every token as a string. mode is "dark" or "light". scale is the UI scale (0.8 to 1.5)."""
    data = json.loads((THEME_DIR / "tokens.json").read_text(encoding="utf-8"))
    tokens: dict[str, str] = {k: str(round(v * scale)) for k, v in data["sizes"].items()}
    tokens.update(data["fonts"])
    tokens.update(data[mode])
    if accent:
        tokens["accent"] = accent
        tokens["accent_hover"] = accent
    return tokens


def build_stylesheet(tokens: dict[str, str]) -> str:
    template = (THEME_DIR / "theme.qss.template").read_text(encoding="utf-8")

    def sub(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in tokens:
            raise KeyError(f"theme token missing: {name}")
        return tokens[name]

    return _PLACEHOLDER.sub(sub, template)


def apply_theme(
    app: QApplication, mode: str = "dark", scale: float = 1.0, accent: str | None = None
) -> dict[str, str]:
    """Apply live, no restart. Custom painted widgets should read the returned tokens and call update()."""
    tokens = load_tokens(mode, scale, accent)
    app.setStyleSheet(build_stylesheet(tokens))
    return tokens
