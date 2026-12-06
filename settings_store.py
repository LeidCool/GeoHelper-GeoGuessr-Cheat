"""Persistent UI state (settings.json) and .env config helpers."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from dotenv import set_key

from themes import THEMES

APP_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = APP_DIR / "settings.json"
ENV_PATH = APP_DIR / ".env"


@dataclass
class UiSettings:
    x: int = -1
    y: int = 32
    width: int = 460
    height: int = 720
    monitor: str = "Авто (курсор)"
    map_style: str = "osm"
    opacity: float = 0.94
    model: str = ""
    theme: str = "cyber_midnight"
    custom_accent: str = ""
    font_size: int = 10
    map_height: int = 215
    corner_radius: int = 16
    glow_enabled: bool = True
    glow_color: str = ""
    glow_strength: int = 24


def _valid_hex(val: str) -> str:
    s = val.strip()
    return s if s.startswith("#") and len(s) == 7 else ""


def load_ui_settings() -> UiSettings:
    """Load persisted UI settings from settings.json, falling back to defaults."""
    if not SETTINGS_PATH.exists():
        return UiSettings()
    try:
        raw: dict[str, Any] = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        base = asdict(UiSettings())
        for k in base:
            if k in raw and raw[k] is not None:
                base[k] = raw[k]
        theme_key = str(base["theme"])
        if theme_key not in THEMES:
            theme_key = "cyber_midnight"
        return UiSettings(
            x=int(base["x"]),
            y=int(base["y"]),
            width=max(300, min(960, int(base["width"]))),
            height=max(320, min(1100, int(base["height"]))),
            monitor=str(base["monitor"]),
            map_style=str(base["map_style"]) if str(base["map_style"]) in ("osm", "esri") else "osm",
            opacity=max(0.45, min(1.0, float(base["opacity"]))),
            model=str(base["model"]),
            theme=theme_key,
            custom_accent=_valid_hex(str(base["custom_accent"])),
            font_size=max(8, min(15, int(base["font_size"]))),
            map_height=max(140, min(380, int(base["map_height"]))),
            corner_radius=max(4, min(26, int(base["corner_radius"]))),
            glow_enabled=bool(base["glow_enabled"]),
            glow_color=_valid_hex(str(base["glow_color"])),
            glow_strength=max(0, min(42, int(base["glow_strength"]))),
        )
    except Exception:
        return UiSettings()


def save_ui_settings(settings: UiSettings) -> None:
    """Persist UI state cleanly to settings.json."""
    try:
        SETTINGS_PATH.write_text(
            json.dumps(asdict(settings), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def update_env_values(updates: dict[str, str]) -> None:
    """Write updated key=value pairs into .env while preserving existing comments."""
    if not ENV_PATH.exists():
        ENV_PATH.write_text("", encoding="utf-8")
    for key, value in updates.items():
        set_key(str(ENV_PATH), key, str(value).strip(), quote_mode="never")
