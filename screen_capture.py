"""Screen capture utilities using mss + Pillow."""

from __future__ import annotations

import base64
import ctypes
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import mss
from PIL import Image, ImageGrab


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


@dataclass
class CapturedFrame:
    base64_jpeg: str
    width: int
    height: int
    monitor_index: int
    size_kb: float


def get_cursor_pos() -> Optional[tuple[int, int]]:
    """Return current Windows cursor coordinates (x, y), or None on error."""
    try:
        pt = _POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return pt.x, pt.y
    except Exception:
        pass
    return None


def list_monitors() -> list[dict]:
    """Return list of physical monitors (1-based index matching mss)."""
    with mss.mss() as sct:
        # sct.monitors[0] is virtual bounding box of all monitors
        result = []
        for idx, mon in enumerate(sct.monitors[1:], start=1):
            result.append(
                {
                    "index": idx,
                    "left": mon["left"],
                    "top": mon["top"],
                    "width": mon["width"],
                    "height": mon["height"],
                    "label": f"Монитор {idx} ({mon['width']}×{mon['height']})",
                }
            )
        return result


def find_cursor_monitor_index(monitors: list[dict]) -> int:
    """Find 1-based monitor index containing the mouse cursor, defaulting to 1."""
    pos = get_cursor_pos()
    if pos is None or not monitors:
        return 1
    cx, cy = pos
    for mon in monitors:
        if (
            mon["left"] <= cx < mon["left"] + mon["width"]
            and mon["top"] <= cy < mon["top"] + mon["height"]
        ):
            return mon["index"]
    return 1


def capture_screen(
    monitor_index: int = 0,
    max_dimension: int = 1600,
    jpeg_quality: int = 85,
    save_path: Optional[Path] = None,
) -> CapturedFrame:
    """
    Capture a screenshot and return a base64-encoded JPEG.

    monitor_index:
        0 = monitor where cursor currently is (falls back to primary monitor 1)
        1..N = specific monitor index
    """
    with mss.mss() as sct:
        monitors = list_monitors()
        if monitor_index == 0:
            target_idx = find_cursor_monitor_index(monitors)
        else:
            target_idx = min(max(1, monitor_index), len(sct.monitors) - 1)

        mon = sct.monitors[target_idx]
        try:
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        except Exception:
            bbox = (
                mon["left"],
                mon["top"],
                mon["left"] + mon["width"],
                mon["top"] + mon["height"],
            )
            img = ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")

    if max_dimension > 0 and max(img.width, img.height) > max_dimension:
        img.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
    jpeg_bytes = buf.getvalue()

    if save_path is not None:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_bytes(jpeg_bytes)

    b64 = base64.b64encode(jpeg_bytes).decode("ascii")
    return CapturedFrame(
        base64_jpeg=b64,
        width=img.width,
        height=img.height,
        monitor_index=target_idx,
        size_kb=len(jpeg_bytes) / 1024.0,
    )
