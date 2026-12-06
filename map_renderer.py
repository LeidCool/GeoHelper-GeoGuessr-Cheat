"""Fast interactive Web Mercator slippy map renderer with keep-alive pooling, panning & prefetch."""

from __future__ import annotations

import io
import math
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

import httpx
from PIL import Image, ImageDraw

TILE_SIZE = 256
MAX_CACHE_TILES = 512
USER_AGENT = "GeoGuessrExternalHelper/1.1 (+local-desktop)"

_CACHE_LOCK = threading.Lock()
_TILE_CACHE: OrderedDict[tuple[str, int, int, int], Image.Image] = OrderedDict()

# Persistent keep-alive HTTP client avoids repeated TLS handshakes per tile (3-5x faster!)
_HTTP_CLIENT = httpx.Client(
    timeout=8.0,
    follow_redirects=True,
    headers={"User-Agent": USER_AGENT},
    limits=httpx.Limits(max_connections=16, max_keepalive_connections=10),
)


def latlon_to_pixel(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    """Convert WGS84 (lat, lon) to global Web Mercator pixel coordinates at `zoom`."""
    lat_clamped = max(-85.05112878, min(85.05112878, lat))
    n = 2**zoom
    x = (lon + 180.0) / 360.0 * n * TILE_SIZE
    lat_rad = math.radians(lat_clamped)
    y = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n * TILE_SIZE
    return x, y


def pixel_to_latlon(px: float, py: float, zoom: int) -> tuple[float, float]:
    """Convert global Web Mercator pixel coordinates back to WGS84 (lat, lon)."""
    n = 2**zoom
    world_px = n * TILE_SIZE
    lon = (px / world_px) * 360.0 - 180.0
    # Wrap longitude into [-180, 180]
    lon = ((lon + 180.0) % 360.0) - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1.0 - 2.0 * py / world_px)))
    lat = max(-85.0, min(85.0, math.degrees(lat_rad)))
    return lat, lon


def pan_latlon(lat: float, lon: float, zoom: int, dx_px: float, dy_px: float) -> tuple[float, float]:
    """Shift map center by (dx_px, dy_px) screen drag pixels (drag right => view moves west)."""
    px, py = latlon_to_pixel(lat, lon, zoom)
    return pixel_to_latlon(px - dx_px, py - dy_px, zoom)


def _get_cached_tile(style: str, zoom: int, x_wrapped: int, y: int) -> Optional[Image.Image]:
    key = (style, zoom, x_wrapped, y)
    with _CACHE_LOCK:
        img = _TILE_CACHE.get(key)
        if img is not None:
            _TILE_CACHE.move_to_end(key)
        return img


def _put_cached_tile(style: str, zoom: int, x_wrapped: int, y: int, img: Image.Image) -> None:
    key = (style, zoom, x_wrapped, y)
    with _CACHE_LOCK:
        _TILE_CACHE[key] = img
        _TILE_CACHE.move_to_end(key)
        while len(_TILE_CACHE) > MAX_CACHE_TILES:
            _TILE_CACHE.popitem(last=False)


def _fetch_tile(zoom: int, x: int, y: int, style: str = "osm") -> Optional[Image.Image]:
    n = 2**zoom
    if y < 0 or y >= n:
        return None
    x_wrapped = x % n

    cached = _get_cached_tile(style, zoom, x_wrapped, y)
    if cached is not None:
        return cached

    osm_url = f"https://tile.openstreetmap.org/{zoom}/{x_wrapped}/{y}.png"
    esri_url = (
        f"https://server.arcgisonline.com/ArcGIS/rest/services/"
        f"World_Street_Map/MapServer/tile/{zoom}/{y}/{x_wrapped}"
    )
    urls = [esri_url, osm_url] if style == "esri" else [osm_url, esri_url]

    for url in urls:
        try:
            resp = _HTTP_CLIENT.get(url)
            if resp.status_code == 200 and resp.content:
                img = Image.open(io.BytesIO(resp.content)).convert("RGB")
                _put_cached_tile(style, zoom, x_wrapped, y, img)
                return img
        except Exception:
            continue
    return None


def _draw_badge(canvas: Image.Image, pin_lat: float, pin_lon: float, zoom: int) -> Image.Image:
    """Draw coordinate + zoom badge (moves to top-left on narrow viewports so it never overlaps zoom pills)."""
    result = canvas.convert("RGBA")
    w, h = result.size
    narrow = w < 355
    badge_text = f"{pin_lat:.2f}, {pin_lon:.2f} | z{zoom}" if narrow else f"{pin_lat:.4f}, {pin_lon:.4f} | z{zoom}"
    draw = ImageDraw.Draw(result)
    bbox = draw.textbbox((0, 0), badge_text)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 7, 4
    bx0 = 8
    bx1 = bx0 + tw + pad_x * 2
    if narrow:
        by0 = 8
        by1 = by0 + th + pad_y * 2
    else:
        by0 = h - th - pad_y * 2 - 8
        by1 = h - 8
    draw.rounded_rectangle([bx0, by0, bx1, by1], radius=6, fill=(16, 20, 30, 210))
    draw.text((bx0 + pad_x, by0 + pad_y - 1), badge_text, fill=(235, 240, 248, 255))
    return result.convert("RGB")


def _draw_pin_at(
    canvas: Image.Image,
    pin_screen_x: float,
    pin_screen_y: float,
    pin_lat: float,
    pin_lon: float,
    zoom: int,
) -> Image.Image:
    """Draw a sharp anti-aliased red pin at (pin_screen_x, pin_screen_y) if inside viewport."""
    w, h = canvas.size
    cx, cy = int(round(pin_screen_x)), int(round(pin_screen_y))

    if -35 <= cx <= w + 35 and -35 <= cy <= h + 45:
        scale = 2
        ov = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        scx, scy = cx * scale, cy * scale

        r_halo = 22 * scale
        d.ellipse(
            [scx - r_halo, scy - r_halo, scx + r_halo, scy + r_halo],
            fill=(255, 59, 48, 46),
            outline=(255, 59, 48, 175),
            width=2 * scale,
        )

        r_sh = 7 * scale
        d.ellipse(
            [scx - r_sh, scy - 2 * scale, scx + r_sh, scy + 4 * scale],
            fill=(0, 0, 0, 95),
        )

        pin_top_y = scy - 22 * scale
        pin_r = 9 * scale
        d.polygon(
            [
                (scx, scy),
                (scx - pin_r + 2, pin_top_y + 3 * scale),
                (scx + pin_r - 2, pin_top_y + 3 * scale),
            ],
            fill=(235, 45, 45, 255),
        )
        d.ellipse(
            [scx - pin_r, pin_top_y - pin_r, scx + pin_r, pin_top_y + pin_r],
            fill=(235, 45, 45, 255),
            outline=(255, 255, 255, 255),
            width=2 * scale,
        )
        r_in = 3 * scale
        d.ellipse(
            [scx - r_in, pin_top_y - r_in, scx + r_in, pin_top_y + r_in],
            fill=(255, 255, 255, 255),
        )
        r_dot = 3 * scale
        d.ellipse(
            [scx - r_dot, scy - r_dot, scx + r_dot, scy + r_dot],
            fill=(235, 45, 45, 255),
            outline=(255, 255, 255, 255),
            width=1 * scale,
        )

        ov_smooth = ov.resize((w, h), Image.Resampling.LANCZOS)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), ov_smooth).convert("RGB")

    return _draw_badge(canvas, pin_lat, pin_lon, zoom)


def _tile_grid_for_viewport(
    view_lat: float, view_lon: float, zoom: int, width: int, height: int
) -> tuple[float, float, list[tuple[int, int]]]:
    px, py = latlon_to_pixel(view_lat, view_lon, zoom)
    top_left_x = px - width / 2.0
    top_left_y = py - height / 2.0

    min_tx = math.floor(top_left_x / TILE_SIZE)
    max_tx = math.floor((top_left_x + width - 1) / TILE_SIZE)
    min_ty = math.floor(top_left_y / TILE_SIZE)
    max_ty = math.floor((top_left_y + height - 1) / TILE_SIZE)

    coords = [
        (tx, ty)
        for tx in range(min_tx, max_tx + 1)
        for ty in range(min_ty, max_ty + 1)
    ]
    return top_left_x, top_left_y, coords


def make_instant_zoom_preview(
    prev_img: Image.Image,
    old_zoom: int,
    new_zoom: int,
) -> Image.Image:
    """Instantly scale/crop the previous map image (<5ms) while sharp tiles download."""
    w, h = prev_img.size
    dz = new_zoom - old_zoom
    if dz == 0:
        return prev_img

    factor = 2.0**dz
    if factor > 1.0:
        # Zooming in: crop center and scale up
        crop_w = max(16, int(round(w / factor)))
        crop_h = max(16, int(round(h / factor)))
        x0 = (w - crop_w) // 2
        y0 = (h - crop_h) // 2
        cropped = prev_img.crop((x0, y0, x0 + crop_w, y0 + crop_h))
        return cropped.resize((w, h), Image.Resampling.BILINEAR)
    else:
        # Zooming out: shrink into center over dark map canvas
        small_w = max(16, int(round(w * factor)))
        small_h = max(16, int(round(h * factor)))
        shrunk = prev_img.resize((small_w, small_h), Image.Resampling.BILINEAR)
        canvas = Image.new("RGB", (w, h), (26, 33, 46))
        canvas.paste(shrunk, ((w - small_w) // 2, (h - small_h) // 2))
        return canvas


def render_map_pin(
    lat: float,
    lon: float,
    zoom: int = 5,
    width: int = 416,
    height: int = 195,
    style: str = "osm",
    view_lat: Optional[float] = None,
    view_lon: Optional[float] = None,
) -> Image.Image:
    """
    Download/compose map tiles centered on (view_lat, view_lon) — defaulting to (lat, lon) —
    and draw the red location pin at (lat, lon).
    """
    zoom = max(2, min(15, zoom))
    v_lat = lat if view_lat is None else view_lat
    v_lon = lon if view_lon is None else view_lon

    top_left_x, top_left_y, coords = _tile_grid_for_viewport(v_lat, v_lon, zoom, width, height)

    tiles: dict[tuple[int, int], Optional[Image.Image]] = {}
    missing: list[tuple[int, int]] = []
    n = 2**zoom
    for tx, ty in coords:
        if 0 <= ty < n:
            cached = _get_cached_tile(style, zoom, tx % n, ty)
            if cached is not None:
                tiles[(tx, ty)] = cached
                continue
        missing.append((tx, ty))

    if missing:
        with ThreadPoolExecutor(max_workers=min(8, len(missing))) as pool:
            futures = {pool.submit(_fetch_tile, zoom, tx, ty, style): (tx, ty) for tx, ty in missing}
            for fut, key in futures.items():
                tiles[key] = fut.result()

    canvas = Image.new("RGB", (width, height), (28, 34, 46))
    for (tx, ty), tile_img in tiles.items():
        if tile_img is None:
            continue
        paste_x = int(round(tx * TILE_SIZE - top_left_x))
        paste_y = int(round(ty * TILE_SIZE - top_left_y))
        canvas.paste(tile_img, (paste_x, paste_y))

    # Project pin onto current camera viewport (handling longitude wrap across antimeridian)
    pin_px, pin_py = latlon_to_pixel(lat, lon, zoom)
    world_px = n * TILE_SIZE
    pin_sx = pin_px - top_left_x
    if pin_sx < -world_px / 2:
        pin_sx += world_px
    elif pin_sx > world_px / 2:
        pin_sx -= world_px
    pin_sy = pin_py - top_left_y

    return _draw_pin_at(canvas, pin_sx, pin_sy, lat, lon, zoom)


def prefetch_adjacent_zooms(
    view_lat: float,
    view_lon: float,
    zoom: int,
    width: int,
    height: int,
    style: str = "osm",
) -> None:
    """Quietly warm the tile cache for zoom-1 and zoom+1 so the next zoom is instantaneous."""
    for target_z in (zoom - 1, zoom + 1):
        if not (2 <= target_z <= 15):
            continue
        _, _, coords = _tile_grid_for_viewport(view_lat, view_lon, target_z, width, height)
        n = 2**target_z
        to_fetch = [
            (tx, ty)
            for tx, ty in coords
            if 0 <= ty < n and _get_cached_tile(style, target_z, tx % n, ty) is None
        ]
        if not to_fetch:
            continue
        with ThreadPoolExecutor(max_workers=min(4, len(to_fetch))) as pool:
            list(pool.map(lambda c: _fetch_tile(target_z, c[0], c[1], style), to_fetch))
