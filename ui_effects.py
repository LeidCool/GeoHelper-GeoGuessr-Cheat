"""Smooth 60 FPS PyQt6 micro-interactions: spring hover-scale buttons, progress shimmer & toast."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PyQt6.QtWidgets import QPushButton, QWidget

from themes import Theme, hex_to_rgb


class AnimatedButton(QPushButton):
    """
    Modern vector-painted button that smoothly scales up on hover (~7%) and presses down (~4%)
    using spring easing, without ever shifting neighboring layout widgets.
    """

    def __init__(
        self,
        text: str = "",
        variant: str = "secondary",  # primary | secondary | icon | close | tiny | accent_pill
        radius: int = 10,
        font_size: int = 9,
        bold: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(text, parent)
        self._variant = variant
        self._radius = radius
        self._font_size = font_size
        self._bold = bold
        self._theme: Optional[Theme] = None
        self._custom_bg: Optional[str] = None
        self._custom_fg: Optional[str] = None
        self._custom_border: Optional[str] = None
        self._selected = False
        self._align_left = False

        # Hover factor: 0.0 (rest) -> 1.0 (hovered), -0.6 (pressed)
        self._anim_val = 0.0
        self._hovered = False
        self._pressed = False

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self._anim.valueChanged.connect(self._on_anim_val)

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAutoFillBackground(False)
        self.setFlat(True)
        self.setStyleSheet("background: transparent; border: none; outline: none;")

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    def set_variant(self, variant: str) -> None:
        self._variant = variant
        self.update()

    def set_custom_palette(
        self,
        bg: str,
        fg: str,
        border: str,
        selected: bool = False,
        align_left: bool = False,
    ) -> None:
        self._custom_bg = bg
        self._custom_fg = fg
        self._custom_border = border
        self._selected = selected
        self._align_left = align_left
        self.update()

    def _animate_to(self, target: float, duration: int = 155, curve=QEasingCurve.Type.OutBack) -> None:
        self._anim.stop()
        self._anim.setDuration(duration)
        self._anim.setEasingCurve(curve)
        self._anim.setStartValue(self._anim_val)
        self._anim.setEndValue(target)
        self._anim.start()

    def _on_anim_val(self, val: object) -> None:
        self._anim_val = float(val)
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        if self.isEnabled():
            self._animate_to(1.0, 165, QEasingCurve.Type.OutBack)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._pressed = False
        self._animate_to(0.0, 145, QEasingCurve.Type.OutCubic)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._pressed = True
            self._animate_to(-0.55, 75, QEasingCurve.Type.OutCubic)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        was_pressed = self._pressed
        self._pressed = False
        super().mouseReleaseEvent(event)
        if was_pressed:
            try:
                if self.isVisible():
                    self._animate_to(1.0 if self._hovered else 0.0, 140, QEasingCurve.Type.OutBack)
            except RuntimeError:
                pass

    @staticmethod
    def _blend(c1: QColor, c2: QColor, t: float) -> QColor:
        t = max(0.0, min(1.0, t))
        return QColor(
            int(c1.red() + (c2.red() - c1.red()) * t),
            int(c1.green() + (c2.green() - c1.green()) * t),
            int(c1.blue() + (c2.blue() - c1.blue()) * t),
            int(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
        )

    def paintEvent(self, event) -> None:  # noqa: N802
        t = self._theme
        if t is None:
            super().paintEvent(event)
            return

        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

            inset = max(0.4, 2.2 - self._anim_val * 1.8)
            rw = self.width() - inset * 2.0
            rh = self.height() - inset * 2.0
            if rw < 2.0 or rh < 2.0:
                return
            rect = QRectF(inset, inset, rw, rh)
            hover_t = max(0.0, min(1.0, self._anim_val))
            enabled = self.isEnabled()

            path = QPainterPath()
            rad = min(float(self._radius), rect.height() / 2.0)
            path.addRoundedRect(rect, rad, rad)

            border_pen: Optional[QPen] = None
            text_color = QColor(t.fg)

            if self._custom_bg is not None:
                bg_c = QColor(self._custom_bg)
                p.fillPath(path, bg_c)
                b_c = QColor(self._custom_border or t.border)
                bw = 2.0 if (self._selected or hover_t > 0.3) else 1.0
                if hover_t > 0.05 and not self._selected:
                    b_c = self._blend(b_c, QColor(t.accent), hover_t)
                border_pen = QPen(b_c, bw)
                text_color = QColor(self._custom_fg or t.fg)

            elif self._variant == "primary":
                if not enabled:
                    p.fillPath(path, QColor(t.border))
                    text_color = QColor(t.muted)
                else:
                    grad = QLinearGradient(rect.topLeft(), rect.topRight())
                    c1 = QColor(t.accent)
                    c2 = QColor(t.accent_hover)
                    if hover_t > 0:
                        c1 = c1.lighter(int(100 + hover_t * 10))
                        c2 = c2.lighter(int(100 + hover_t * 12))
                    grad.setColorAt(0.0, c1)
                    grad.setColorAt(1.0, c2)
                    p.fillPath(path, grad)
                    if hover_t > 0.05:
                        glow_b = QColor(255, 255, 255, int(65 * hover_t))
                        border_pen = QPen(glow_b, 1.2)
                    text_color = QColor(t.accent_fg)

            elif self._variant in ("secondary", "tiny"):
                base_bg = QColor(t.surface if self._variant == "secondary" else t.bg)
                if not enabled:
                    p.fillPath(path, QColor(t.surface_alt))
                    border_pen = QPen(QColor(t.border), 1.0)
                    text_color = QColor(t.muted)
                else:
                    r, g, b = hex_to_rgb(t.accent)
                    tint = QColor(r, g, b, int(46 * hover_t))
                    p.fillPath(path, base_bg)
                    if hover_t > 0.01:
                        p.fillPath(path, tint)
                    b_clr = self._blend(QColor(t.border), QColor(t.accent), hover_t)
                    border_pen = QPen(b_clr, 1.0 + 0.4 * hover_t)
                    text_color = QColor(t.fg if self._variant == "secondary" else t.muted)
                    if self._variant == "tiny" and hover_t > 0:
                        text_color = self._blend(QColor(t.muted), QColor(t.fg), hover_t)

            elif self._variant == "icon":
                r, g, b = hex_to_rgb(t.accent)
                bg_c = QColor(r, g, b, int(62 * hover_t))
                p.fillPath(path, bg_c)
                text_color = self._blend(QColor(t.muted), QColor(t.fg), hover_t)

            elif self._variant == "danger":
                grad = QLinearGradient(rect.topLeft(), rect.topRight())
                c1 = QColor("#e11d48")
                c2 = QColor("#be123c")
                if hover_t > 0:
                    c1 = c1.lighter(int(100 + hover_t * 10))
                    c2 = c2.lighter(int(100 + hover_t * 12))
                grad.setColorAt(0.0, c1)
                grad.setColorAt(1.0, c2)
                p.fillPath(path, grad)
                if hover_t > 0.05:
                    border_pen = QPen(QColor(255, 255, 255, int(70 * hover_t)), 1.2)
                text_color = QColor("#ffffff")

            elif self._variant == "close":
                bg_c = QColor(225, 29, 72, int(235 * hover_t))
                p.fillPath(path, bg_c)
                text_color = self._blend(QColor(t.muted), QColor("#ffffff"), hover_t)

            elif self._variant == "accent_pill":
                bg_c = QColor(t.accent) if self.isChecked() else QColor(t.bg)
                if hover_t > 0 and self.isChecked():
                    bg_c = bg_c.lighter(108)
                p.fillPath(path, bg_c)
                if not self.isChecked():
                    border_pen = QPen(self._blend(QColor(t.border), QColor(t.accent), hover_t), 1.0)
                text_color = QColor(t.accent_fg if self.isChecked() else t.muted)

            if border_pen is not None:
                p.setPen(border_pen)
                p.drawPath(path)

            font = QFont("Segoe UI", int(self._font_size))
            font.setWeight(QFont.Weight.Bold if self._bold else QFont.Weight.DemiBold)
            if hover_t > 0.05 and self._variant in ("icon", "close"):
                font.setPointSizeF(float(self._font_size) + 0.7 * hover_t)
            p.setFont(font)
            p.setPen(text_color)

            if self._align_left:
                text_rect = rect.adjusted(10, 0, -8, 0)
                p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
            else:
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())
        finally:
            p.end()


class ShimmerProgressBar(QWidget):
    """Ultra-slim 3px animated accent shimmer bar shown while AI analyzes the screenshot."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(3)
        self._accent = "#5b8cff"
        self._pos = -0.35
        self._active = False

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(1050)
        self._anim.setStartValue(-0.35)
        self._anim.setEndValue(1.35)
        self._anim.setLoopCount(-1)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._anim.valueChanged.connect(self._on_tick)

    def set_accent(self, hex_color: str) -> None:
        self._accent = hex_color
        self.update()

    def start(self) -> None:
        self._active = True
        self._anim.start()
        self.update()

    def stop(self) -> None:
        self._active = False
        self._anim.stop()
        self.update()

    def _on_tick(self, v: object) -> None:
        self._pos = float(v)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._active:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())

        r, g, b = hex_to_rgb(self._accent)
        # Soft track
        p.fillRect(QRectF(0, 0, w, h), QColor(r, g, b, 35))

        # Gliding luminous beam
        beam_w = w * 0.36
        cx = self._pos * w
        grad = QLinearGradient(QPointF(cx - beam_w / 2, 0), QPointF(cx + beam_w / 2, 0))
        grad.setColorAt(0.0, QColor(r, g, b, 0))
        grad.setColorAt(0.5, QColor(r, g, b, 245))
        grad.setColorAt(1.0, QColor(r, g, b, 0))
        p.fillRect(QRectF(max(0.0, cx - beam_w / 2), 0, beam_w, h), grad)
        p.end()


class ConfidenceMeterBar(QWidget):
    """Smoothly animated 3px confidence bar along the bottom of the summary card."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(3)
        self._ratio = 0.0
        self._color = "#5b8cff"
        self._track = "#1b2234"

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(520)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_val)

    def set_track(self, hex_color: str) -> None:
        self._track = hex_color
        self.update()

    def animate_to(self, percent: Optional[int], color_hex: str) -> None:
        self._color = color_hex
        target = 0.0 if percent is None else max(0.0, min(1.0, percent / 100.0))
        self._anim.stop()
        self._anim.setStartValue(self._ratio)
        self._anim.setEndValue(target)
        self._anim.start()

    def _on_val(self, v: object) -> None:
        self._ratio = float(v)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        p.fillRect(QRectF(0, 0, w, h), QColor(self._track))
        if self._ratio > 0.005:
            p.fillRect(QRectF(0, 0, w * self._ratio, h), QColor(self._color))
        p.end()


class ToastBanner(QWidget):
    """Floating pill toast inside the overlay (e.g., '✓ Координаты скопированы')."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._text = ""
        self._alpha = 0.0
        self._bg = "#151b2b"
        self._fg = "#eef3fc"
        self._accent = "#5b8cff"
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hide()

        self._fade = QVariantAnimation(self)
        self._fade.setDuration(220)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.valueChanged.connect(self._on_alpha)
        self._fade.finished.connect(self._on_fade_done)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._fade_out)

    def show_message(self, text: str, theme: Theme, duration_ms: int = 1600) -> None:
        self._text = text
        self._bg = theme.surface
        self._fg = theme.fg
        self._accent = theme.accent
        self.resize(min(290, max(160, len(text) * 8 + 36)), 30)
        if self.parentWidget() is not None:
            pw, ph = self.parentWidget().width(), self.parentWidget().height()
            self.move((pw - self.width()) // 2, ph - 58)
        self.raise_()
        self.show()

        self._hide_timer.stop()
        self._fade.stop()
        self._fade.setStartValue(self._alpha)
        self._fade.setEndValue(1.0)
        self._fade.start()
        self._hide_timer.start(duration_ms)

    def _fade_out(self) -> None:
        self._fade.stop()
        self._fade.setStartValue(self._alpha)
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _on_alpha(self, v: object) -> None:
        self._alpha = float(v)
        self.update()

    def _on_fade_done(self) -> None:
        if self._alpha <= 0.01:
            self.hide()

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._alpha <= 0.01:
            return
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setOpacity(self._alpha)

            rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
            path = QPainterPath()
            path.addRoundedRect(rect, 14, 14)

            p.fillPath(path, QColor(self._bg))
            p.setPen(QPen(QColor(self._accent), 1.4))
            p.drawPath(path)

            p.setPen(QColor(self._fg))
            font = QFont("Segoe UI", 9)
            font.setWeight(QFont.Weight.Bold)
            p.setFont(font)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._text)
        finally:
            p.end()
