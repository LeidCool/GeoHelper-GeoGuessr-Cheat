"""Interactive PyQt6 Slippy Map Widget with rounded clipping, 60 FPS panning & instant zoom."""

from __future__ import annotations

import threading
from typing import Optional

from PIL import Image
from PyQt6.QtCore import QPoint, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from map_renderer import (
    latlon_to_pixel,
    make_instant_zoom_preview,
    pan_latlon,
    pixel_to_latlon,
    prefetch_adjacent_zooms,
    render_map_pin,
)
from themes import Theme, hex_to_rgba_css


def pil_to_qpixmap(img: Image.Image) -> QPixmap:
    """Fast lossless conversion from RGB Pillow Image to QPixmap."""
    rgb = img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


class InteractiveMapWidget(QWidget):
    """Rounded interactive map widget supporting mouse panning, wheel/double-click zoom & style toggle."""

    _mapReady = pyqtSignal(int, object)  # req_id, PIL.Image
    _mapFailed = pyqtSignal(int)
    styleChanged = pyqtSignal(str)
    zoomChanged = pyqtSignal(int)

    def __init__(self, theme: Theme, map_style: str = "osm", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self.map_style = map_style
        self.pin_coords: Optional[tuple[float, float]] = None
        self.view_coords: Optional[tuple[float, float]] = None
        self.zoom = 5

        self._pil_img: Optional[Image.Image] = None
        self._pixmap: Optional[QPixmap] = None
        self._placeholder_text = (
            "🗺️ Карта с точкой появится здесь\n"
            "Колёсико — зум  •  Тяните мышкой — двигать карту"
        )

        self._req_id = 0
        self._drag_start: Optional[QPoint] = None
        self._drag_offset = QPoint(0, 0)
        self._dragged = False

        self._zoom_timer = QTimer(self)
        self._zoom_timer.setSingleShot(True)
        self._zoom_timer.setInterval(70)
        self._zoom_timer.timeout.connect(self._commit_zoom)

        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(130)
        self._resize_timer.timeout.connect(self._on_resize_settled)

        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setMinimumSize(180, 140)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        self._mapReady.connect(self._apply_rendered_image)
        self._mapFailed.connect(self._apply_render_error)

        self._build_overlays()
        self.apply_theme(theme)

    def _build_overlays(self) -> None:
        # Top-right floating glassmorphic control pill
        self._top_bar = QWidget(self)
        top_lay = QHBoxLayout(self._top_bar)
        top_lay.setContentsMargins(4, 3, 4, 3)
        top_lay.setSpacing(3)

        self._btn_plus = self._make_pill_btn("+", lambda: self.set_zoom_interactive(self.zoom + 1), 24)
        self._btn_minus = self._make_pill_btn("−", lambda: self.set_zoom_interactive(self.zoom - 1), 24)
        self._btn_center = self._make_pill_btn("◎", self.recenter, 24)
        self._btn_center.setToolTip("Вернуться на красную точку")
        self._btn_style = self._make_pill_btn(
            "OSM" if self.map_style == "esri" else "ESRI",
            self.toggle_style,
            40,
        )
        self._btn_style.setToolTip("Переключить стиль карты (OSM / ESRI)")

        for b in (self._btn_plus, self._btn_minus, self._btn_center, self._btn_style):
            top_lay.addWidget(b)
        self._top_bar.adjustSize()

        # Bottom-right quick zoom presets pill
        self._zoom_bar = QWidget(self)
        z_lay = QHBoxLayout(self._zoom_bar)
        z_lay.setContentsMargins(4, 3, 4, 3)
        z_lay.setSpacing(3)

        self._preset_btns: dict[int, QPushButton] = {}
        for zv, label in ((3, "Мир"), (5, "Стр"), (8, "Рег"), (11, "Гор")):
            b = self._make_pill_btn(label, lambda _checked=False, z=zv: self.set_zoom_interactive(z), 34)
            z_lay.addWidget(b)
            self._preset_btns[zv] = b
        self._zoom_bar.adjustSize()

    def _make_pill_btn(self, text: str, callback, min_w: int) -> QPushButton:
        b = QPushButton(text, self)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setFixedHeight(22)
        b.setMinimumWidth(min_w)
        b.clicked.connect(callback)
        return b

    def apply_theme(self, theme: Theme) -> None:
        self._theme = theme
        bar_qss = (
            "QWidget { background: rgba(16, 20, 30, 0.78); "
            "border: 1px solid rgba(255, 255, 255, 0.12); border-radius: 8px; }"
        )
        self._top_bar.setStyleSheet(bar_qss)
        self._zoom_bar.setStyleSheet(bar_qss)

        btn_qss = f"""
            QPushButton {{
                background: transparent;
                color: #e8eef9;
                border: none;
                border-radius: 5px;
                font-family: "Segoe UI";
                font-size: 8.5pt;
                font-weight: 700;
                padding: 0 4px;
            }}
            QPushButton:hover {{
                background: {hex_to_rgba_css(theme.accent, 0.85)};
                color: {theme.accent_fg};
            }}
        """
        for b in (self._btn_plus, self._btn_minus, self._btn_center, self._btn_style):
            b.setStyleSheet(btn_qss)
        self._refresh_preset_styles()
        self.update()

    def _refresh_preset_styles(self) -> None:
        t = self._theme
        for zv, btn in self._preset_btns.items():
            active = self.pin_coords is not None and abs(self.zoom - zv) <= 1
            bg = t.accent if active else "transparent"
            fg = t.accent_fg if active else "#cbd5e1"
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: {bg};
                    color: {fg};
                    border: none;
                    border-radius: 5px;
                    font-family: "Segoe UI";
                    font-size: 7.5pt;
                    font-weight: 700;
                    padding: 0 4px;
                }}
                QPushButton:hover {{
                    background: {hex_to_rgba_css(t.accent, 0.85)};
                    color: {t.accent_fg};
                }}
                """
            )

    def _position_overlays(self) -> None:
        margin = 8
        self._top_bar.adjustSize()
        self._top_bar.move(max(margin, self.width() - self._top_bar.width() - margin), margin)
        self._zoom_bar.adjustSize()
        self._zoom_bar.move(
            max(margin, self.width() - self._zoom_bar.width() - margin),
            max(margin, self.height() - self._zoom_bar.height() - margin),
        )

    # --- Public API ---

    def set_placeholder(self, text: str) -> None:
        self.pin_coords = None
        self.view_coords = None
        self._pil_img = None
        self._pixmap = None
        self._drag_offset = QPoint(0, 0)
        self._placeholder_text = text
        self._refresh_preset_styles()
        self.update()

    def show_location(self, lat: float, lon: float, zoom: int = 5) -> None:
        self.pin_coords = (lat, lon)
        self.view_coords = (lat, lon)
        self.zoom = max(2, min(15, zoom))
        self._drag_offset = QPoint(0, 0)
        self._refresh_preset_styles()
        self.zoomChanged.emit(self.zoom)
        self._render_async()

    def recenter(self) -> None:
        if self.pin_coords is None:
            return
        self.view_coords = self.pin_coords
        self._drag_offset = QPoint(0, 0)
        self._render_async()

    def toggle_style(self) -> None:
        if self.map_style == "osm":
            self.map_style = "esri"
            self._btn_style.setText("OSM")
        else:
            self.map_style = "osm"
            self._btn_style.setText("ESRI")
        self.styleChanged.emit(self.map_style)
        if self.pin_coords is not None:
            self._render_async()

    def set_zoom_interactive(self, target_zoom: int) -> None:
        if self.pin_coords is None:
            return
        old_zoom = self.zoom
        new_zoom = max(2, min(15, target_zoom))
        if new_zoom == old_zoom:
            return
        self.zoom = new_zoom
        self._drag_offset = QPoint(0, 0)
        self._refresh_preset_styles()
        self.zoomChanged.emit(self.zoom)

        # Instant scaled preview (<2ms) while crisp tiles load
        if self._pil_img is not None:
            preview = make_instant_zoom_preview(self._pil_img, old_zoom, new_zoom)
            self._pil_img = preview
            self._pixmap = pil_to_qpixmap(preview)
            self.update()

        self._zoom_timer.start()

    def _commit_zoom(self) -> None:
        if self.pin_coords is not None:
            self._render_async()

    def _on_resize_settled(self) -> None:
        if self.pin_coords is not None:
            self._render_async()

    def _render_async(self) -> None:
        if self.pin_coords is None:
            return
        self._req_id += 1
        req_id = self._req_id
        lat, lon = self.pin_coords
        v_lat, v_lon = self.view_coords or self.pin_coords
        zoom = self.zoom
        style = self.map_style
        w = max(180, self.width())
        h = max(130, self.height())

        if self._pixmap is None:
            self._placeholder_text = "⏳ Загрузка карты..."
            self.update()

        def worker() -> None:
            try:
                img = render_map_pin(
                    lat=lat,
                    lon=lon,
                    zoom=zoom,
                    width=w,
                    height=h,
                    style=style,
                    view_lat=v_lat,
                    view_lon=v_lon,
                )
                self._mapReady.emit(req_id, img)
                if req_id == self._req_id:
                    prefetch_adjacent_zooms(v_lat, v_lon, zoom, w, h, style=style)
            except Exception:
                self._mapFailed.emit(req_id)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_rendered_image(self, req_id: int, img: Image.Image) -> None:
        if req_id != self._req_id:
            return
        self._pil_img = img
        self._pixmap = pil_to_qpixmap(img)
        self._drag_offset = QPoint(0, 0)
        self._refresh_preset_styles()
        self.update()

    def _apply_render_error(self, req_id: int) -> None:
        if req_id != self._req_id:
            return
        self._pixmap = None
        self._placeholder_text = "⚠️ Не удалось загрузить тайлы карты"
        self.update()

    # --- Qt Events ---

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._position_overlays()
        if self.pin_coords is not None:
            self._resize_timer.start()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        if self.pin_coords is None:
            return
        dy = event.angleDelta().y()
        if dy != 0:
            self.set_zoom_interactive(self.zoom + (1 if dy > 0 else -1))
            event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.pin_coords is not None:
            self._drag_start = event.position().toPoint()
            self._dragged = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_start is not None:
            delta = event.position().toPoint() - self._drag_start
            if abs(delta.x()) > 2 or abs(delta.y()) > 2:
                self._dragged = True
            self._drag_offset = delta
            self.update()
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._drag_start is not None:
            delta = event.position().toPoint() - self._drag_start
            self._drag_start = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if self._dragged and self.pin_coords is not None and self.view_coords is not None:
                vlat, vlon = self.view_coords
                self.view_coords = pan_latlon(vlat, vlon, self.zoom, delta.x(), delta.y())
                self._render_async()
            else:
                self._drag_offset = QPoint(0, 0)
                self.update()
            event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.pin_coords is not None and self.view_coords is not None:
            pos = event.position()
            vx, vy = latlon_to_pixel(self.view_coords[0], self.view_coords[1], self.zoom)
            dx = pos.x() - self.width() / 2.0
            dy = pos.y() - self.height() / 2.0
            self.view_coords = pixel_to_latlon(vx + dx, vy + dy, self.zoom)
            self.set_zoom_interactive(self.zoom + 2)
            event.accept()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        radius = 12.0
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, radius, radius)

        painter.save()
        painter.setClipPath(clip_path)
        painter.fillRect(rect, QColor(self._theme.surface_alt))

        if self._pixmap is not None:
            painter.drawPixmap(self._drag_offset.x(), self._drag_offset.y(), self._pixmap)
        else:
            painter.setPen(QColor(self._theme.muted))
            painter.setFont(QFont("Segoe UI", 9))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._placeholder_text)
        painter.restore()

        # Subtle rounded border stroke
        painter.setPen(QPen(QColor(self._theme.border), 1.0))
        painter.drawPath(clip_path)
        painter.end()
