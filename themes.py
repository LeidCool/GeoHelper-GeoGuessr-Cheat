"""Curated modern UI color themes, glow helpers, and QSS utilities for PyQt6 GeoHelper."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    bg: str           # Window base background
    surface: str      # Elevated card / titlebar background
    surface_alt: str  # Text / map container background
    border: str       # Subtle card border
    fg: str           # Primary text
    muted: str        # Secondary / muted text
    accent: str       # Primary accent (buttons, active highlights)
    accent_hover: str # Hover accent
    accent_fg: str    # Text on accent buttons
    success: str      # High confidence / OK
    warning: str      # Medium confidence / loading
    error: str        # Low confidence / error
    tag_key: str      # Highlight color for field labels
    tag_bullet: str   # Highlight color for bullet points
    tag_coord: str    # Highlight color for coordinates


THEMES: dict[str, Theme] = {
    "cyber_midnight": Theme(
        key="cyber_midnight",
        name="Cyber Midnight",
        bg="#0c101a",
        surface="#151b2b",
        surface_alt="#101522",
        border="#27324d",
        fg="#eef3fc",
        muted="#8b9ab8",
        accent="#5b8cff",
        accent_hover="#4374f0",
        accent_fg="#ffffff",
        success="#3ddc97",
        warning="#ffb84d",
        error="#ff6b7a",
        tag_key="#79b8ff",
        tag_bullet="#3ddc97",
        tag_coord="#a78bfa",
    ),
    "emerald_atlas": Theme(
        key="emerald_atlas",
        name="Emerald Atlas",
        bg="#091412",
        surface="#122320",
        surface_alt="#0d1b18",
        border="#204039",
        fg="#e9f7f3",
        muted="#7fa69d",
        accent="#10b981",
        accent_hover="#059669",
        accent_fg="#ffffff",
        success="#34d399",
        warning="#fbbf24",
        error="#f87171",
        tag_key="#5eead4",
        tag_bullet="#fbbf24",
        tag_coord="#6ee7b7",
    ),
    "neon_synthwave": Theme(
        key="neon_synthwave",
        name="Neon Synthwave",
        bg="#120c1d",
        surface="#1d142f",
        surface_alt="#171026",
        border="#3b2859",
        fg="#f5eeff",
        muted="#a38cc4",
        accent="#c084fc",
        accent_hover="#a855f7",
        accent_fg="#12091c",
        success="#4ade80",
        warning="#facc15",
        error="#fb7185",
        tag_key="#f472b6",
        tag_bullet="#38bdf8",
        tag_coord="#c084fc",
    ),
    "amber_sunset": Theme(
        key="amber_sunset",
        name="Amber Sunset",
        bg="#15110f",
        surface="#221b17",
        surface_alt="#1a1512",
        border="#3e3129",
        fg="#fbf3ec",
        muted="#ad998a",
        accent="#f59e0b",
        accent_hover="#d97706",
        accent_fg="#18120c",
        success="#4ade80",
        warning="#fbbf24",
        error="#f87171",
        tag_key="#fdba74",
        tag_bullet="#f59e0b",
        tag_coord="#fcd34d",
    ),
    "nordic_frost": Theme(
        key="nordic_frost",
        name="Nordic Frost",
        bg="#181f29",
        surface="#222c3a",
        surface_alt="#1c2531",
        border="#364659",
        fg="#eceff4",
        muted="#91a4ba",
        accent="#38bdf8",
        accent_hover="#0ea5e9",
        accent_fg="#0b1924",
        success="#a3be8c",
        warning="#ebcb8b",
        error="#bf616a",
        tag_key="#88c0d0",
        tag_bullet="#a3be8c",
        tag_coord="#b48ead",
    ),
    "clean_light": Theme(
        key="clean_light",
        name="Clean Light",
        bg="#eff4fa",
        surface="#ffffff",
        surface_alt="#f8fafc",
        border="#cbd5e1",
        fg="#0f172a",
        muted="#64748b",
        accent="#2563eb",
        accent_hover="#1d4ed8",
        accent_fg="#ffffff",
        success="#059669",
        warning="#d97706",
        error="#dc2626",
        tag_key="#1d4ed8",
        tag_bullet="#059669",
        tag_coord="#7c3aed",
    ),
}

ACCENT_SWATCHES = [
    "#5b8cff",  # Indigo Blue
    "#10b981",  # Emerald
    "#c084fc",  # Violet
    "#f43f5e",  # Rose
    "#f59e0b",  # Amber
    "#38bdf8",  # Sky Cyan
    "#ec4899",  # Pink
    "#84cc16",  # Lime
]


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (91, 140, 255)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return (91, 140, 255)


def hex_to_rgba_css(hex_color: str, alpha: float) -> str:
    r, g, b = hex_to_rgb(hex_color)
    return f"rgba({r}, {g}, {b}, {max(0.0, min(1.0, alpha)):.2f})"


def _darken_hex(hex_color: str, factor: float = 0.85) -> str:
    r, g, b = hex_to_rgb(hex_color)
    return f"#{int(r * factor):02x}{int(g * factor):02x}{int(b * factor):02x}"


def _contrast_fg(hex_color: str) -> str:
    r, g, b = hex_to_rgb(hex_color)
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return "#111622" if luminance > 165 else "#ffffff"


def resolve_theme(theme_key: str, custom_accent: str = "") -> Theme:
    """Return Theme by key, optionally overriding the accent color."""
    base = THEMES.get(theme_key, THEMES["cyber_midnight"])
    accent = custom_accent.strip()
    if accent.startswith("#") and len(accent) == 7:
        return Theme(
            key=base.key,
            name=base.name,
            bg=base.bg,
            surface=base.surface,
            surface_alt=base.surface_alt,
            border=base.border,
            fg=base.fg,
            muted=base.muted,
            accent=accent,
            accent_hover=_darken_hex(accent, 0.85),
            accent_fg=_contrast_fg(accent),
            success=base.success,
            warning=base.warning,
            error=base.error,
            tag_key=accent if base.key != "clean_light" else _darken_hex(accent, 0.85),
            tag_bullet=base.tag_bullet,
            tag_coord=base.tag_coord,
        )
    return base
