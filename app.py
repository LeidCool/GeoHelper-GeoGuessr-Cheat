"""Modern PyQt6 GeoGuessr External Helper — rounded UI, customizable glow & fluid animations."""

from __future__ import annotations

import html
import os
import re
import sys
import threading
import traceback
import webbrowser
from pathlib import Path
from typing import Optional

import mss
from dotenv import load_dotenv
from pynput import keyboard
from PyQt6.QtCore import QEasingCurve, QPoint, QPointF, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QPolygonF,
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSlider,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ai_client import AnalysisResult, GeoVisionClient, RequestCancelledError
from map_widget import InteractiveMapWidget
from screen_capture import capture_screen, list_monitors
from settings_dialog import SettingsDialog
from settings_store import UiSettings, load_ui_settings, save_ui_settings
from themes import Theme, hex_to_rgba_css, resolve_theme
from tray_icon import QtTrayController, create_app_icon
from ui_effects import AnimatedButton, ConfidenceMeterBar, ShimmerProgressBar, ToastBanner

APP_DIR = Path(__file__).resolve().parent
GLOW_MARGIN = 18
IPC_SERVER_NAME = "GeoGuessrExternalHelper_IPC_v1"


def _env_int(name: str, default: int, min_v: int, max_v: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(min_v, min(max_v, int(raw)))
    except ValueError:
        return default


def _parse_fkey(name: str, default: keyboard.Key) -> keyboard.Key:
    clean = name.strip().lower().replace("<", "").replace(">", "")
    key_attr = getattr(keyboard.Key, clean, None)
    return key_attr if isinstance(key_attr, keyboard.Key) else default


def _virtual_desktop_bounds() -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) covering all connected monitors."""
    try:
        with mss.mss() as sct:
            v = sct.monitors[0]
            return v["left"], v["top"], v["left"] + v["width"], v["top"] + v["height"]
    except Exception:
        return 0, 0, 1920, 1080


def _inline_md_html(text: str) -> str:
    """Escape HTML and convert **bold** markdown spans into <b>bold</b>."""
    esc = html.escape(text)
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc)


def _format_analysis_html(text: str, theme: Theme, font_size: int) -> str:
    """Convert structured GeoGuessr analysis text into rich, theme-colored HTML (Markdown-safe)."""
    lines_html: list[str] = []
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            lines_html.append("<div style='height:5px;'></div>")
            continue

        # Normalize optional Markdown bold around keys (e.g. '**🌍 Страна:** Франция')
        clean_line = re.sub(r"^\s*\*\*([^*]+?):\*\*", r"\1:", raw_line)
        clean_line = re.sub(r"^\s*\*\*([^*]+?)\*\*:", r"\1:", clean_line)
        clean_stripped = clean_line.strip()

        if clean_stripped.startswith(("🌐 Континент:", "🌍 Страна:")):
            key_p, _, val_p = clean_line.partition(":")
            val_clean = val_p.replace("**", "")
            m = re.search(r"\([^)]*?(\d{1,3})\s*%[^)]*\)", val_clean)
            if m:
                pct = int(m.group(1))
                c_hex = theme.success if pct >= 80 else (theme.warning if pct >= 55 else theme.error)
                before = html.escape(val_clean[: m.start()])
                badge = html.escape(val_clean[m.start() : m.end()])
                after = html.escape(val_clean[m.end() :])
                val_html = (
                    f"<span style='color:{theme.fg}; font-weight:700;'>{before}</span>"
                    f"<span style='color:{c_hex}; font-weight:700;'>{badge}</span>"
                    f"<span style='color:{theme.fg}; font-weight:700;'>{after}</span>"
                )
            else:
                val_html = f"<span style='color:{theme.fg}; font-weight:700;'>{html.escape(val_clean)}</span>"
            lines_html.append(
                f"<div style='font-size:{font_size + 1}pt; margin-bottom:2px;'>"
                f"<span style='color:{theme.tag_key}; font-weight:700;'>{html.escape(key_p.strip())}:</span>"
                f"{val_html}</div>"
            )
        elif clean_stripped.startswith("🧭 Координаты:"):
            key_p, _, val_p = clean_line.partition(":")
            val_clean = val_p.replace("**", "")
            lines_html.append(
                f"<div style='margin-bottom:2px;'>"
                f"<span style='color:{theme.tag_key}; font-weight:700;'>{html.escape(key_p.strip())}:</span>"
                f"<span style='color:{theme.tag_coord}; font-family:Consolas,monospace; font-weight:700;'>"
                f"{html.escape(val_clean)}</span></div>"
            )
        elif clean_stripped.startswith(("📍 Регион:", "🏙️ Город", "🔀 Альтернативы:")):
            key_p, _, val_p = clean_line.partition(":")
            val_clr = theme.muted if clean_stripped.startswith("🔀") else theme.fg
            lines_html.append(
                f"<div style='margin-bottom:2px;'>"
                f"<span style='color:{theme.tag_key}; font-weight:700;'>{html.escape(key_p.strip())}:</span>"
                f"<span style='color:{val_clr};'>{_inline_md_html(val_p)}</span></div>"
            )
        elif clean_stripped.startswith("🔎"):
            sec_text = clean_stripped.strip("*")
            lines_html.append(
                f"<div style='color:{theme.accent}; font-weight:700; margin-top:4px; margin-bottom:2px;'>"
                f"{html.escape(sec_text)}</div>"
            )
        elif clean_stripped.startswith(("•", "-", "*")) and len(clean_stripped) > 2:
            body = _inline_md_html(clean_stripped[1:].strip())
            lines_html.append(
                f"<div style='margin-left:4px; margin-bottom:2px;'>"
                f"<span style='color:{theme.tag_bullet}; font-weight:700;'>• </span>"
                f"<span style='color:{theme.fg};'>{body}</span></div>"
            )
        else:
            lines_html.append(f"<div style='color:{theme.fg}; margin-bottom:2px;'>{_inline_md_html(raw_line)}</div>")

    return (
        f"<div style='font-family:\"Segoe UI\",sans-serif; font-size:{font_size}pt; line-height:1.35;'>"
        + "".join(lines_html)
        + "</div>"
    )


class ResizeGripWidget(QWidget):
    """Crisp anti-aliased bottom-right triangle resize handle that glows on hover."""

    def __init__(self, target_window: "GeoOverlayWindow", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._win = target_window
        self._hovered = False
        self._start_pos: Optional[QPoint] = None
        self._start_size = (0, 0)
        self.setFixedSize(20, 20)
        self.setCursor(Qt.CursorShape.SizeFDiagCursor)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._start_pos = event.globalPosition().toPoint()
            self._start_size = (self._win.width(), self._win.height())
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._start_pos is not None:
            delta = event.globalPosition().toPoint() - self._start_pos
            self._win.resize_from_grip(
                self._start_size[0] + delta.x(),
                self._start_size[1] + delta.y(),
            )
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._start_pos is not None:
            self._start_pos = None
            self._win.on_resize_finished()
            event.accept()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = self._win.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        fill_clr = QColor(t.accent) if self._hovered else QColor(t.border)
        if not self._hovered:
            fill_clr.setAlpha(180)
        rib_clr = QColor(t.accent_fg) if self._hovered else QColor(t.accent)

        tri = QPolygonF([QPointF(18, 3), QPointF(18, 18), QPointF(3, 18)])
        p.setBrush(fill_clr)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(tri)

        p.setPen(QPen(rib_clr, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(7, 17), QPointF(17, 7))
        p.drawLine(QPointF(11, 17), QPointF(17, 11))
        p.drawLine(QPointF(14.5, 17), QPointF(17, 14.5))
        p.end()


class ClickableSummaryCard(QFrame):
    """Summary card that highlights subtly on hover and emits clicked (for 1-click copy)."""

    clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
        else:
            super().mousePressEvent(event)


class GeoOverlayWindow(QWidget):
    MIN_CARD_W = 300
    MIN_CARD_H = 440

    # Thread-safe Qt signals for global hotkeys and background workers
    sigCaptureHotkey = pyqtSignal(bool)
    sigToggleHotkey = pyqtSignal()
    sigMapHotkey = pyqtSignal()
    sigModelsLoaded = pyqtSignal(list)
    sigFallbackStatus = pyqtSignal(int, str, str, str)
    sigAnalysisDone = pyqtSignal(int, object)
    sigAnalysisError = pyqtSignal(int, str)
    sigVisionTestDone = pyqtSignal(int, bool, str)

    def __init__(self) -> None:
        super().__init__()
        self.ui_cfg: UiSettings = load_ui_settings()
        self.theme_key = self.ui_cfg.theme
        self.custom_accent = self.ui_cfg.custom_accent
        self.font_size = self.ui_cfg.font_size
        self.pref_map_height = self.ui_cfg.map_height
        self.corner_radius = self.ui_cfg.corner_radius
        self.glow_enabled = self.ui_cfg.glow_enabled
        self.glow_color = self.ui_cfg.glow_color
        self.glow_strength = self.ui_cfg.glow_strength
        self.opacity_val = self.ui_cfg.opacity
        self.theme: Theme = resolve_theme(self.theme_key, self.custom_accent)

        self.monitors = list_monitors()
        self.busy = False
        self._analysis_req_id = 0
        self.last_coords: Optional[tuple[float, float]] = None
        self.last_output_text = ""
        self.last_confidence: Optional[int] = None
        self._status_kind = "success"

        self._drag_offset: Optional[QPoint] = None
        self._edge_resize_mode: Optional[str] = None
        self._edge_start_pos: Optional[QPoint] = None
        self._edge_start_size = (0, 0)
        self._shift_down = False
        self._listener: Optional[keyboard.Listener] = None
        self._settings_dlg: Optional[SettingsDialog] = None
        self._ipc_server: Optional[QLocalServer] = None
        self._anim_buttons: list[AnimatedButton] = []

        # Smooth window fade animation
        self._fade_anim = QVariantAnimation(self)
        self._fade_anim.setDuration(190)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))

        # Breathing outer glow animation while AI analyzes
        self._pulse_anim = QVariantAnimation(self)
        self._pulse_anim.setDuration(900)
        self._pulse_anim.setStartValue(0.0)
        self._pulse_anim.setEndValue(1.0)
        self._pulse_anim.setLoopCount(-1)
        self._pulse_anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._pulse_anim.valueChanged.connect(self._on_pulse_tick)
        self._pulse_dir_forward = True
        self._pulse_anim.currentLoopChanged.connect(self._flip_pulse_dir)

        self._load_env_config()
        self._connect_signals()
        self._build_ui()
        self._start_tray()
        self._apply_theme()
        self._set_welcome_text()
        self._restore_geometry()
        self._start_hotkeys()
        self._start_ipc_server()
        self._load_models_async()

    def _connect_signals(self) -> None:
        self.sigCaptureHotkey.connect(lambda f: self.trigger_capture(followup=f))
        self.sigToggleHotkey.connect(self.toggle_visibility)
        self.sigMapHotkey.connect(self.open_last_map)
        self.sigModelsLoaded.connect(self._on_models_loaded)
        self.sigFallbackStatus.connect(self._on_fallback_status)
        self.sigAnalysisDone.connect(self._on_analysis_success)
        self.sigAnalysisError.connect(self._on_analysis_error)
        self.sigVisionTestDone.connect(self._on_vision_test_done)

    def _load_env_config(self) -> None:
        load_dotenv(APP_DIR / ".env", override=True)

        self.api_format = os.getenv("API_FORMAT", "gemini").strip().lower() or "gemini"
        self.api_key = os.getenv("API_KEY", "").strip()
        self.base_url = os.getenv("API_BASE_URL", "").strip()
        self.default_model = os.getenv("MODEL", "gemini-3.5-flash").strip() or "gemini-3.5-flash"
        self.max_tokens = _env_int("MAX_TOKENS", 4096, 256, 32768)
        self.max_image_dim = _env_int("MAX_IMAGE_DIM", 1600, 400, 3840)
        self.jpeg_quality = _env_int("JPEG_QUALITY", 85, 40, 100)
        self.save_screenshots = os.getenv("SAVE_SCREENSHOTS", "false").lower() == "true"

        self.hk_capture_name = os.getenv("HOTKEY_CAPTURE", "f8").strip().lower() or "f8"
        self.hk_toggle_name = os.getenv("HOTKEY_TOGGLE", "f9").strip().lower() or "f9"
        self.hk_map_name = os.getenv("HOTKEY_MAP", "f10").strip().lower() or "f10"

        self.hotkey_capture = _parse_fkey(self.hk_capture_name, keyboard.Key.f8)
        self.hotkey_toggle = _parse_fkey(self.hk_toggle_name, keyboard.Key.f9)
        self.hotkey_map = _parse_fkey(self.hk_map_name, keyboard.Key.f10)

        raw_fallbacks = os.getenv("FALLBACK_MODELS", "").strip()
        fallback_models = [m.strip() for m in raw_fallbacks.split(",") if m.strip()] or None

        self.client = GeoVisionClient(
            api_format=self.api_format,
            api_key=self.api_key,
            base_url=self.base_url,
            model=self.default_model,
            max_tokens=self.max_tokens,
            fallback_models=fallback_models,
        )

    def _current_env_dict(self) -> dict[str, str]:
        return {
            "API_FORMAT": self.api_format,
            "API_KEY": self.api_key,
            "API_BASE_URL": self.base_url,
            "MODEL": self.default_model,
            "HOTKEY_CAPTURE": self.hk_capture_name,
            "HOTKEY_TOGGLE": self.hk_toggle_name,
            "HOTKEY_MAP": self.hk_map_name,
            "MAX_TOKENS": str(self.max_tokens),
            "MAX_IMAGE_DIM": str(self.max_image_dim),
            "JPEG_QUALITY": str(self.jpeg_quality),
        }

    def _current_appearance_dict(self) -> dict[str, object]:
        return {
            "theme": self.theme_key,
            "custom_accent": self.custom_accent,
            "font_size": self.font_size,
            "map_height": self.pref_map_height,
            "opacity": self.opacity_val,
            "corner_radius": self.corner_radius,
            "glow_enabled": self.glow_enabled,
            "glow_color": self.glow_color,
            "glow_strength": self.glow_strength,
        }

    def _register_btn(self, btn: AnimatedButton) -> AnimatedButton:
        self._anim_buttons.append(btn)
        return btn

    def _build_ui(self) -> None:
        self.setWindowTitle("GeoHelper")
        self.setWindowIcon(create_app_icon())
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowOpacity(self.opacity_val)
        self.setMouseTracking(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(GLOW_MARGIN, GLOW_MARGIN, GLOW_MARGIN, GLOW_MARGIN)
        outer.setSpacing(0)

        self.card = QFrame(self)
        self.card.setObjectName("mainCard")
        self.card.setMouseTracking(True)
        outer.addWidget(self.card)

        self.glow_effect = QGraphicsDropShadowEffect(self.card)
        self.glow_effect.setOffset(0, 0)
        self.card.setGraphicsEffect(self.glow_effect)

        card_lay = QVBoxLayout(self.card)
        card_lay.setContentsMargins(14, 10, 14, 10)
        card_lay.setSpacing(7)

        # --- Title Bar (clean: 🎨, ⚙, —, ✕ — no Mini-HUD button, no GEMINI badge) ---
        self.title_bar = QWidget(self.card)
        self.title_bar.setFixedHeight(32)
        tb_lay = QHBoxLayout(self.title_bar)
        tb_lay.setContentsMargins(2, 0, 0, 0)
        tb_lay.setSpacing(3)

        self.title_lbl = QLabel("🌍 GeoHelper")
        self.title_lbl.setObjectName("appTitle")
        tb_lay.addWidget(self.title_lbl)
        tb_lay.addStretch()

        def _icon_btn(text: str, tip: str, slot, variant: str = "icon") -> AnimatedButton:
            b = self._register_btn(AnimatedButton(text, variant=variant, radius=9, font_size=10, bold=True))
            b.setToolTip(tip)
            b.setFixedSize(31, 31)
            b.clicked.connect(slot)
            tb_lay.addWidget(b)
            return b

        _icon_btn("🎨", "Настройки внешнего вида и подсветки", lambda: self.open_settings("appearance"))
        _icon_btn("⚙", "Настройки API и горячих клавиш", lambda: self.open_settings("api"))
        _icon_btn("—", "Свернуть в трей", self.toggle_visibility)
        _icon_btn("✕", "Выход", self.quit_app, variant="close")
        card_lay.addWidget(self.title_bar)

        # Animated shimmer loading bar (invisible when idle, glides smoothly during AI analysis)
        self.shimmer_bar = ShimmerProgressBar(self.card)
        card_lay.addWidget(self.shimmer_bar)

        # --- Model & Monitor Selectors ---
        cfg_lay = QHBoxLayout()
        cfg_lay.setContentsMargins(0, 0, 0, 0)
        cfg_lay.setSpacing(6)

        initial_model = self.ui_cfg.model or self.default_model
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model_combo.setMinimumContentsLength(6)
        self.model_combo.setMinimumWidth(80)
        self.model_combo.view().setMinimumWidth(210)
        self.model_combo.addItem(initial_model)
        self.model_combo.setCurrentText(initial_model)
        self.model_combo.setFixedHeight(30)
        self.model_combo.currentTextChanged.connect(self._on_model_changed)
        cfg_lay.addWidget(self.model_combo, 3)

        monitor_labels = ["Авто (курсор)"] + [m["label"] for m in self.monitors]
        saved_mon = self.ui_cfg.monitor if self.ui_cfg.monitor in monitor_labels else monitor_labels[0]
        self.monitor_combo = QComboBox()
        self.monitor_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.monitor_combo.setMinimumContentsLength(6)
        self.monitor_combo.setMinimumWidth(95)
        self.monitor_combo.view().setMinimumWidth(190)
        self.monitor_combo.addItems(monitor_labels)
        self.monitor_combo.setCurrentText(saved_mon)
        self.monitor_combo.setFixedHeight(30)
        self.monitor_combo.currentTextChanged.connect(lambda _t: self._save_ui_state())
        cfg_lay.addWidget(self.monitor_combo, 2)
        card_lay.addLayout(cfg_lay)

        # --- Animated Action Buttons ---
        btn_row = QHBoxLayout()
        btn_row.setSpacing(5)

        self.capture_btn = self._register_btn(
            AnimatedButton(f"📷 Анализ ({self.hk_capture_name.upper()})", variant="primary", radius=10, font_size=9, bold=True)
        )
        self.capture_btn.setFixedHeight(38)
        self.capture_btn.setMinimumWidth(0)
        self.capture_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.capture_btn.clicked.connect(self._on_capture_or_cancel_clicked)
        btn_row.addWidget(self.capture_btn, 1)

        self.followup_btn = self._register_btn(
            AnimatedButton(f"➕ Уточнить (Shift+{self.hk_capture_name.upper()})", variant="secondary", radius=10, font_size=9)
        )
        self.followup_btn.setFixedHeight(38)
        self.followup_btn.setMinimumWidth(0)
        self.followup_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.followup_btn.clicked.connect(lambda: self.trigger_capture(followup=True))
        btn_row.addWidget(self.followup_btn, 1)

        self.map_btn = self._register_btn(
            AnimatedButton("🗺️", variant="secondary", radius=10, font_size=10)
        )
        self.map_btn.setToolTip(f"Открыть в Google Maps ({self.hk_map_name.upper()})")
        self.map_btn.setFixedSize(38, 38)
        self.map_btn.setEnabled(False)
        self.map_btn.clicked.connect(self.open_last_map)
        btn_row.addWidget(self.map_btn)
        card_lay.addLayout(btn_row)

        # --- Clickable Hero Summary Card with Animated Confidence Meter ---
        self.summary_card = ClickableSummaryCard(self.card)
        self.summary_card.setObjectName("summaryCard")
        self.summary_card.setToolTip("Нажмите, чтобы скопировать координаты и локацию")
        self.summary_card.clicked.connect(self._copy_location_to_clipboard)

        sum_outer = QVBoxLayout(self.summary_card)
        sum_outer.setContentsMargins(0, 0, 0, 0)
        sum_outer.setSpacing(0)

        sum_top = QHBoxLayout()
        sum_top.setContentsMargins(0, 0, 10, 0)
        sum_top.setSpacing(10)

        self.summary_stripe = QFrame(self.summary_card)
        self.summary_stripe.setFixedWidth(5)
        self.summary_stripe.setFixedHeight(34)
        sum_top.addWidget(self.summary_stripe)

        self.summary_lbl = QLabel(f"Нажмите {self.hk_capture_name.upper()} для определения локации")
        self.summary_lbl.setObjectName("summaryLbl")
        self.summary_lbl.setMinimumWidth(0)
        self.summary_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sum_top.addWidget(self.summary_lbl, 1)

        self.copy_hint = QLabel("📋")
        self.copy_hint.setObjectName("mutedLbl")
        sum_top.addWidget(self.copy_hint)
        sum_outer.addLayout(sum_top)

        self.confidence_bar = ConfidenceMeterBar(self.summary_card)
        sum_outer.addWidget(self.confidence_bar)
        card_lay.addWidget(self.summary_card)

        # --- Dynamic Interactive Map Widget ---
        self.map_widget = InteractiveMapWidget(self.theme, map_style=self.ui_cfg.map_style, parent=self.card)
        self.map_widget.setFixedHeight(self.pref_map_height)
        self.map_widget.styleChanged.connect(lambda _s: self._save_ui_state())
        card_lay.addWidget(self.map_widget)

        # --- Rich HTML Output TextBrowser (with clean scrollbar — zero checkerboard!) ---
        self.output_box = QTextBrowser(self.card)
        self.output_box.setObjectName("outputBox")
        self.output_box.setOpenExternalLinks(True)
        self.output_box.setReadOnly(True)
        card_lay.addWidget(self.output_box, 1)

        # --- Footer Bar ---
        self.footer = QFrame(self.card)
        self.footer.setObjectName("footerBar")
        self.footer.setFixedHeight(34)
        f_lay = QHBoxLayout(self.footer)
        f_lay.setContentsMargins(10, 0, 4, 0)
        f_lay.setSpacing(6)

        self.status_lbl = QLabel(f"● Готов ({self.hk_capture_name.upper()})")
        self.status_lbl.setObjectName("statusLbl")
        self.status_lbl.setMinimumWidth(0)
        self.status_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        f_lay.addWidget(self.status_lbl, 1)

        self.sun_lbl = QLabel("☀")
        self.sun_lbl.setObjectName("mutedLbl")
        f_lay.addWidget(self.sun_lbl)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(45, 100)
        self.opacity_slider.setValue(int(round(self.opacity_val * 100)))
        self.opacity_slider.setFixedWidth(64)
        self.opacity_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.opacity_slider.setToolTip("Прозрачность окна")
        self.opacity_slider.valueChanged.connect(self._on_opacity_slider)
        self.opacity_slider.sliderReleased.connect(self._save_ui_state)
        f_lay.addWidget(self.opacity_slider)

        self.test_btn = self._register_btn(
            AnimatedButton("🧪 Тест", variant="tiny", radius=7, font_size=8, bold=True)
        )
        self.test_btn.setFixedSize(64, 26)
        self.test_btn.clicked.connect(self.trigger_vision_test)
        f_lay.addWidget(self.test_btn)

        self.resize_grip = ResizeGripWidget(self, self.footer)
        f_lay.addWidget(self.resize_grip, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        card_lay.addWidget(self.footer)

        # Floating toast pill overlay
        self.toast = ToastBanner(self.card)

    def _restore_geometry(self) -> None:
        w = max(self.MIN_CARD_W, self.ui_cfg.width) + GLOW_MARGIN * 2
        h = max(self.MIN_CARD_H, self.ui_cfg.height) + GLOW_MARGIN * 2
        self.resize(w, h)

        v_left, v_top, v_right, v_bottom = _virtual_desktop_bounds()
        if self.ui_cfg.x < v_left - w + 80 or self.ui_cfg.x > v_right - 80:
            screen = QApplication.primaryScreen()
            sw = screen.availableGeometry().right() if screen else 1920
            x = max(v_left + 10, sw - w - 12)
        else:
            x = self.ui_cfg.x
        y = max(v_top, min(self.ui_cfg.y, v_bottom - 100))
        self.move(x, y)

    # --- Theme, Glow & Breathing Animation ---

    def _apply_glow(self, boost: float = 0.0) -> None:
        t = self.theme
        glow_hex = self.glow_color or t.accent
        if self.glow_enabled and self.glow_strength > 0:
            blur = min(44.0, self.glow_strength + boost * 10.0)
            self.glow_effect.setBlurRadius(blur)
            gc = QColor(glow_hex)
            gc.setAlpha(min(235, int(95 + self.glow_strength * 3 + boost * 55)))
            self.glow_effect.setColor(gc)
            self.glow_effect.setOffset(0, 0)
        else:
            self.glow_effect.setBlurRadius(14)
            self.glow_effect.setColor(QColor(0, 0, 0, 110))
            self.glow_effect.setOffset(0, 4)

    def _flip_pulse_dir(self) -> None:
        self._pulse_dir_forward = not self._pulse_dir_forward

    def _on_pulse_tick(self, v: object) -> None:
        fv = float(v)
        wave = fv if self._pulse_dir_forward else (1.0 - fv)
        self._apply_glow(boost=wave)

    def _start_loading_fx(self) -> None:
        self.shimmer_bar.start()
        if self.glow_enabled:
            self._pulse_dir_forward = True
            self._pulse_anim.start()

    def _stop_loading_fx(self) -> None:
        self.shimmer_bar.stop()
        self._pulse_anim.stop()
        self._apply_glow(boost=0.0)

    def _fade_in_window(self) -> None:
        self._fade_anim.stop()
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(self.opacity_val)
        self._fade_anim.start()

    def _apply_theme(self) -> None:
        t = self.theme
        r = self.corner_radius
        glow_hex = self.glow_color or t.accent
        border_col = hex_to_rgba_css(glow_hex, 0.58) if self.glow_enabled else t.border
        self._apply_glow(boost=0.0)

        self.setStyleSheet(
            f"""
            * {{ outline: none; }}
            QFrame#mainCard {{
                background: {t.bg};
                border: 1.5px solid {border_col};
                border-radius: {r}px;
            }}
            QLabel {{
                color: {t.fg};
                font-family: "Segoe UI";
                background: transparent;
            }}
            QLabel#appTitle {{
                font-size: 11pt;
                font-weight: 700;
                letter-spacing: 0.2px;
            }}
            QLabel#summaryLbl {{
                font-size: 9.5pt;
                font-weight: 700;
            }}
            QLabel#mutedLbl {{
                color: {t.muted};
                font-size: 9pt;
            }}
            QComboBox {{
                background: {t.surface};
                color: {t.fg};
                border: 1px solid {t.border};
                border-radius: 9px;
                padding: 3px 9px;
                font-family: "Segoe UI";
                font-size: 8.5pt;
            }}
            QComboBox:hover, QComboBox:focus {{
                border-color: {t.accent};
            }}
            QComboBox::drop-down {{
                border: none;
                width: 22px;
                subcontrol-origin: padding;
                subcontrol-position: top right;
            }}
            QComboBox::down-arrow {{
                image: none;
                width: 0px;
                height: 0px;
            }}
            QComboBox QAbstractItemView {{
                background: {t.surface};
                color: {t.fg};
                border: 1px solid {t.border};
                border-radius: 6px;
                selection-background-color: {t.accent};
                selection-color: {t.accent_fg};
            }}
            QFrame#summaryCard {{
                background: {t.surface};
                border: 1px solid {t.border};
                border-radius: 10px;
            }}
            QFrame#summaryCard:hover {{
                border-color: {t.accent};
            }}
            QTextBrowser#outputBox {{
                background: {t.surface_alt};
                color: {t.fg};
                border: 1px solid {t.border};
                border-radius: 12px;
                padding: 8px 10px;
                selection-background-color: {t.accent};
                selection-color: {t.accent_fg};
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 7px;
                margin: 6px 2px 6px 0;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {t.border};
                border-radius: 3px;
                min-height: 28px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {t.accent};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                background: none;
                border: none;
                height: 0px;
                width: 0px;
            }}
            QScrollBar::up-arrow:vertical, QScrollBar::down-arrow:vertical {{
                background: none;
                width: 0px;
                height: 0px;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: transparent;
            }}
            QFrame#footerBar {{
                background: {t.surface};
                border: 1px solid {t.border};
                border-radius: 10px;
            }}
            QSlider::groove:horizontal {{
                height: 4px;
                background: {t.bg};
                border-radius: 2px;
            }}
            QSlider::sub-page:horizontal {{
                background: {t.accent};
                border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                width: 12px;
                height: 12px;
                margin: -4px 0;
                border-radius: 6px;
                background: {t.fg};
                border: 2px solid {t.accent};
            }}
            """
        )

        for b in self._anim_buttons:
            b.set_theme(t)
        self.shimmer_bar.set_accent(t.accent)
        self.confidence_bar.set_track(t.bg)
        self._update_summary_stripe()
        self._refresh_status_color()
        self.map_widget.apply_theme(t)
        self.resize_grip.update()
        if hasattr(self, "_tray"):
            self._tray.apply_theme(t)
        if self.last_output_text:
            self._set_output(self.last_output_text)

    def _confidence_color(self) -> str:
        t = self.theme
        c = self.last_confidence
        if c is None:
            return t.accent
        if c >= 80:
            return t.success
        if c >= 55:
            return t.warning
        return t.error

    def _update_summary_stripe(self) -> None:
        clr = self._confidence_color()
        self.summary_stripe.setStyleSheet(
            f"background: {clr}; border: none; border-top-left-radius: 9px;"
        )

    def _refresh_status_color(self) -> None:
        clr = getattr(self.theme, self._status_kind, self.theme.success)
        self.status_lbl.setStyleSheet(f"color: {clr}; font-size: 8.5pt; font-weight: 700;")

    def apply_appearance(self, cfg: dict[str, object], save: bool = False) -> None:
        self.theme_key = str(cfg.get("theme", self.theme_key))
        self.custom_accent = str(cfg.get("custom_accent", self.custom_accent))
        self.font_size = max(8, min(15, int(cfg.get("font_size", self.font_size))))
        self.pref_map_height = max(140, min(380, int(cfg.get("map_height", self.pref_map_height))))
        self.corner_radius = max(4, min(26, int(cfg.get("corner_radius", self.corner_radius))))
        self.glow_enabled = bool(cfg.get("glow_enabled", self.glow_enabled))
        self.glow_color = str(cfg.get("glow_color", self.glow_color))
        self.glow_strength = max(0, min(42, int(cfg.get("glow_strength", self.glow_strength))))
        self.opacity_val = max(0.45, min(1.0, float(cfg.get("opacity", self.opacity_val))))

        self.theme = resolve_theme(self.theme_key, self.custom_accent)
        self.setWindowOpacity(self.opacity_val)
        self.opacity_slider.blockSignals(True)
        self.opacity_slider.setValue(int(round(self.opacity_val * 100)))
        self.opacity_slider.blockSignals(False)
        self.map_widget.setFixedHeight(self.pref_map_height)

        self._apply_theme()
        if save:
            self._save_ui_state()

    def _set_welcome_text(self) -> None:
        self._set_output(
            "🔎 Готов к работе:\n"
            f"• {self.hk_capture_name.upper()} — скриншот и определение локации\n"
            f"• Shift+{self.hk_capture_name.upper()} — уточнить текущий раунд новым кадром\n"
            f"• {self.hk_toggle_name.upper()} — скрыть / показать окно (или иконка в трее)\n"
            f"• {self.hk_map_name.upper()} — открыть точку в Google Maps\n\n"
            "• Кнопка 🎨 — темы, внешняя подсветка (Glow), углы и шрифт\n"
            "• Карту можно двигать мышкой и зумить колёсиком\n"
            "• Клик по строке сводки копирует координаты в буфер"
        )

    def _set_output(self, text: str) -> None:
        self.last_output_text = text
        self.output_box.setHtml(_format_analysis_html(text, self.theme, self.font_size))

    def _set_status(self, text: str, kind: str = "success") -> None:
        self._status_kind = kind
        self.status_lbl.setText(text)
        self._refresh_status_color()

    def _set_busy(self, is_busy: bool) -> None:
        self.busy = is_busy
        self.followup_btn.setEnabled(not is_busy)
        self.test_btn.setEnabled(not is_busy)
        if is_busy:
            self.capture_btn.setEnabled(True)
            self.capture_btn.set_variant("danger")
            self.capture_btn.setText("⏹ Отмена (Esc)")
            self._start_loading_fx()
        else:
            self.capture_btn.setEnabled(True)
            self.capture_btn.set_variant("primary")
            self._update_responsive_labels()
            self._stop_loading_fx()

    def _on_capture_or_cancel_clicked(self) -> None:
        if self.busy:
            self.cancel_active_analysis()
        else:
            self.trigger_capture(followup=False)

    def cancel_active_analysis(self) -> None:
        if not self.busy:
            return
        self._analysis_req_id += 1
        self.client.cancel_active_request()
        self._set_busy(False)
        self._set_status("● Запрос отменён", "warning")
        self.summary_lbl.setText("Запрос отменён")
        self._update_summary_stripe()
        self.toast.show_message("✕ Запрос отменён", self.theme)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape and self.busy:
            self.cancel_active_analysis()
            event.accept()
            return
        super().keyPressEvent(event)

    def _copy_location_to_clipboard(self) -> None:
        cb = QApplication.clipboard()
        if cb is None:
            return
        if self.last_coords is not None:
            lat, lon = self.last_coords
            text = f"{lat:.5f}, {lon:.5f}"
            cb.setText(text)
            self.toast.show_message(f"✓ Скопировано: {text}", self.theme)
        elif self.summary_lbl.text():
            cb.setText(self.summary_lbl.text())
            self.toast.show_message("✓ Локация скопирована", self.theme)

    # --- Dragging & Resizing (Titlebar + Right/Bottom Edges + Corner Grip) ---

    def resize_from_grip(self, new_w: int, new_h: int) -> None:
        min_w = self.MIN_CARD_W + GLOW_MARGIN * 2
        min_h = self.MIN_CARD_H + GLOW_MARGIN * 2
        self.resize(max(min_w, min(980, new_w)), max(min_h, min(1100, new_h)))
        self._update_responsive_labels()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_responsive_labels()

    def _update_responsive_labels(self) -> None:
        if not hasattr(self, "capture_btn") or not hasattr(self, "followup_btn"):
            return
        card_w = self.width() - GLOW_MARGIN * 2
        hk = self.hk_capture_name.upper()
        if not self.busy:
            self.capture_btn.setText(f"📷 Анализ ({hk})")
        if card_w < 415:
            self.followup_btn.setText("➕ Уточнить")
        else:
            self.followup_btn.setText(f"➕ Уточнить (Shift+{hk})")

    def on_resize_finished(self) -> None:
        self._save_ui_state()

    def _hit_edge(self, pos: QPoint) -> Optional[str]:
        cr = self.card.geometry()
        on_right = abs(pos.x() - cr.right()) <= 6 and cr.top() + 36 <= pos.y() <= cr.bottom() - 20
        on_bottom = abs(pos.y() - cr.bottom()) <= 6 and cr.left() + 14 <= pos.x() <= cr.right() - 22
        if on_right and on_bottom:
            return "se"
        if on_right:
            return "e"
        if on_bottom:
            return "s"
        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            edge = self._hit_edge(pos)
            if edge:
                self._edge_resize_mode = edge
                self._edge_start_pos = event.globalPosition().toPoint()
                self._edge_start_size = (self.width(), self.height())
                event.accept()
                return
            tb_geo = self.title_bar.geometry().translated(self.card.pos())
            if tb_geo.contains(pos):
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._edge_resize_mode and self._edge_start_pos is not None:
            delta = event.globalPosition().toPoint() - self._edge_start_pos
            nw, nh = self._edge_start_size
            if "e" in self._edge_resize_mode:
                nw += delta.x()
            if "s" in self._edge_resize_mode:
                nh += delta.y()
            self.resize_from_grip(nw, nh)
            event.accept()
            return
        if self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        edge = self._hit_edge(event.position().toPoint())
        if edge == "e":
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif edge == "s":
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif edge == "se":
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        else:
            self.unsetCursor()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._edge_resize_mode is not None:
            self._edge_resize_mode = None
            self._edge_start_pos = None
            self.on_resize_finished()
        if self._drag_offset is not None:
            self._drag_offset = None
            self._save_ui_state()

    def _on_opacity_slider(self, val: int) -> None:
        self.opacity_val = max(0.45, min(1.0, val / 100.0))
        self.setWindowOpacity(self.opacity_val)

    def _on_model_changed(self, text: str) -> None:
        self.client.clear_exhausted(text)
        self._save_ui_state()

    def _save_ui_state(self) -> None:
        try:
            card_w = max(self.MIN_CARD_W, self.width() - GLOW_MARGIN * 2)
            card_h = max(self.MIN_CARD_H, self.height() - GLOW_MARGIN * 2)
            state = UiSettings(
                x=self.x(),
                y=self.y(),
                width=card_w,
                height=card_h,
                monitor=self.monitor_combo.currentText(),
                map_style=self.map_widget.map_style,
                opacity=self.opacity_val,
                model=self.model_combo.currentText().strip(),
                theme=self.theme_key,
                custom_accent=self.custom_accent,
                font_size=self.font_size,
                map_height=self.pref_map_height,
                corner_radius=self.corner_radius,
                glow_enabled=self.glow_enabled,
                glow_color=self.glow_color,
                glow_strength=self.glow_strength,
            )
            save_ui_settings(state)
        except Exception:
            pass

    # --- Settings Dialog ---

    def open_settings(self, initial_tab: str = "appearance") -> None:
        if not self.isVisible():
            self.toggle_visibility()
        if self._settings_dlg is not None and self._settings_dlg.isVisible():
            self._settings_dlg.select_tab(initial_tab)
            self._settings_dlg.raise_()
            self._settings_dlg.activateWindow()
            return
        self._settings_dlg = SettingsDialog(
            self,
            current_env=self._current_env_dict(),
            current_appearance=self._current_appearance_dict(),
            on_preview_appearance=lambda cfg: self.apply_appearance(cfg, save=False),
            on_saved=self._on_settings_saved,
            initial_tab=initial_tab,
        )
        self._settings_dlg.show()

    def _on_settings_saved(self, env_updates: dict[str, str], appearance_cfg: dict[str, object]) -> None:
        old_env = self._current_env_dict()
        api_keys = ("API_FORMAT", "API_KEY", "API_BASE_URL", "MODEL", "MAX_TOKENS")
        hk_keys = ("HOTKEY_CAPTURE", "HOTKEY_TOGGLE", "HOTKEY_MAP")
        img_keys = ("MAX_IMAGE_DIM", "JPEG_QUALITY")

        api_changed = any(old_env.get(k, "") != env_updates.get(k, "") for k in api_keys)
        hk_changed = any(old_env.get(k, "").lower() != env_updates.get(k, "").lower() for k in hk_keys)
        img_changed = any(old_env.get(k, "") != env_updates.get(k, "") for k in img_keys)

        self.apply_appearance(appearance_cfg, save=False)

        if api_changed or img_changed or hk_changed:
            if api_changed:
                self._load_env_config()
                self.model_combo.blockSignals(True)
                self.model_combo.clear()
                self.model_combo.addItem(self.default_model)
                self.model_combo.setCurrentText(self.default_model)
                self.model_combo.blockSignals(False)
                self._load_models_async()
            else:
                # Preserve existing GeoVisionClient round history & exhausted 429 cache
                load_dotenv(APP_DIR / ".env", override=True)
                self.max_image_dim = _env_int("MAX_IMAGE_DIM", 1600, 400, 3840)
                self.jpeg_quality = _env_int("JPEG_QUALITY", 85, 40, 100)
                self.hk_capture_name = os.getenv("HOTKEY_CAPTURE", "f8").strip().lower() or "f8"
                self.hk_toggle_name = os.getenv("HOTKEY_TOGGLE", "f9").strip().lower() or "f9"
                self.hk_map_name = os.getenv("HOTKEY_MAP", "f10").strip().lower() or "f10"
                self.hotkey_capture = _parse_fkey(self.hk_capture_name, keyboard.Key.f8)
                self.hotkey_toggle = _parse_fkey(self.hk_toggle_name, keyboard.Key.f9)
                self.hotkey_map = _parse_fkey(self.hk_map_name, keyboard.Key.f10)

            if hk_changed:
                self._restart_hotkeys()
                self._update_responsive_labels()
                self.map_btn.setToolTip(f"Открыть в Google Maps ({self.hk_map_name.upper()})")

        self._set_status(f"● Настройки сохранены ({self.hk_capture_name.upper()})", "success")
        self.toast.show_message("✓ Настройки применены", self.theme)
        self._save_ui_state()

    # --- Model List & Hotkeys & Tray ---

    def _load_models_async(self) -> None:
        def worker() -> None:
            models = self.client.list_models()
            if models:
                self.sigModelsLoaded.emit(models)

        threading.Thread(target=worker, daemon=True).start()

    def _on_models_loaded(self, models: list[str]) -> None:
        cur = self.model_combo.currentText().strip() or self.default_model
        if cur and cur not in models:
            models = [cur] + models
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(models)
        self.model_combo.setCurrentText(cur)
        self.model_combo.blockSignals(False)

    def _start_hotkeys(self) -> None:
        def on_press(key: keyboard.Key | keyboard.KeyCode) -> None:
            if key in (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r):
                self._shift_down = True
            elif key == self.hotkey_capture:
                self.sigCaptureHotkey.emit(self._shift_down)
            elif key == self.hotkey_toggle:
                self.sigToggleHotkey.emit()
            elif key == self.hotkey_map:
                self.sigMapHotkey.emit()

        def on_release(key: keyboard.Key | keyboard.KeyCode) -> None:
            if key in (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r):
                self._shift_down = False

        self._listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        self._listener.daemon = True
        self._listener.start()

    def _restart_hotkeys(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
        self._shift_down = False
        self._start_hotkeys()

    def _start_tray(self) -> None:
        self._tray = QtTrayController(
            parent=self,
            on_toggle=self.toggle_visibility,
            on_capture=lambda: self.trigger_capture(followup=False),
            on_settings=lambda: self.open_settings("appearance"),
            on_quit=self.quit_app,
        )
        self._tray.show()

    def _start_ipc_server(self) -> None:
        """Listen for secondary launches and bring this existing window to the front."""
        QLocalServer.removeServer(IPC_SERVER_NAME)
        server = QLocalServer(self)
        if server.listen(IPC_SERVER_NAME):
            server.newConnection.connect(self._on_ipc_connection)
            self._ipc_server = server

    def _on_ipc_connection(self) -> None:
        if self._ipc_server is None:
            return
        while self._ipc_server.hasPendingConnections():
            sock = self._ipc_server.nextPendingConnection()
            if sock is not None:
                sock.waitForReadyRead(100)
                sock.readAll()
                sock.disconnectFromServer()
                sock.deleteLater()
        if not self.isVisible():
            self._fade_in_window()
        else:
            self.raise_()
        self.activateWindow()
        self.toast.show_message("🌍 GeoHelper уже запущен", self.theme)

    def _on_fallback_status(self, req_id: int, failed: str, next_model: str, reason: str) -> None:
        if req_id != self._analysis_req_id:
            return
        self._set_status(f"⏳ {failed} ({reason}) → {next_model}...", "warning")

    def toggle_visibility(self) -> None:
        if self.isVisible():
            self._save_ui_state()
            self.hide()
        else:
            self._fade_in_window()
            self.activateWindow()

    def open_last_map(self) -> None:
        if not self.last_coords:
            return
        lat, lon = self.last_coords
        webbrowser.open(f"https://www.google.com/maps?q={lat:.5f},{lon:.5f}&z={max(6, self.map_widget.zoom)}")

    # --- Capture & Vision Analysis ---

    def _selected_monitor_index(self) -> int:
        val = self.monitor_combo.currentText()
        if val.startswith("Авто"):
            return 0
        for m in self.monitors:
            if m["label"] == val:
                return m["index"]
        return 0

    def trigger_capture(self, followup: bool = False) -> None:
        if self.busy:
            return
        if not self.api_key or "your-" in self.api_key.lower() or "вставьте" in self.api_key.lower():
            if not self.isVisible():
                self._fade_in_window()
            self._set_output(
                "Сначала укажите API-ключ: нажмите кнопку ⚙ (Настройки) вверху окна.\n\n"
                "Бесплатный ключ Gemini: https://aistudio.google.com/apikey"
            )
            self._set_status("● Укажите API_KEY (⚙)", "error")
            return

        self._analysis_req_id += 1
        req_id = self._analysis_req_id
        self._set_busy(True)
        was_visible = self.isVisible()
        if was_visible:
            self.hide()
            QApplication.processEvents()

        QTimer.singleShot(90, lambda: self._capture_and_analyze(req_id, followup, was_visible))

    def _capture_and_analyze(self, req_id: int, followup: bool, restore_visible: bool) -> None:
        if req_id != self._analysis_req_id:
            return
        try:
            save_path = (APP_DIR / "screenshots" / "last.jpg") if self.save_screenshots else None
            frame = capture_screen(
                monitor_index=self._selected_monitor_index(),
                max_dimension=self.max_image_dim,
                jpeg_quality=self.jpeg_quality,
                save_path=save_path,
            )
        except Exception as exc:
            if restore_visible:
                self._fade_in_window()
            if req_id == self._analysis_req_id:
                self._set_output(f"Не удалось сделать скриншот:\n{exc}")
                self._set_status("● Ошибка захвата", "error")
                self._set_busy(False)
            return

        self._fade_in_window()

        model = self.model_combo.currentText().strip() or self.default_model
        mode_lbl = "уточнение" if followup else "новый раунд"
        self.last_confidence = None
        self.summary_stripe.setStyleSheet(
            f"background: {self.theme.warning}; border: none; border-top-left-radius: 9px;"
        )
        self.confidence_bar.animate_to(0, self.theme.warning)
        self.summary_lbl.setText(f"Анализ ({mode_lbl})...")
        self._set_status(
            f"⏳ {mode_lbl} • {frame.width}×{frame.height} ({frame.size_kb:.0f} КБ)...",
            "warning",
        )
        self._set_output(f"Скриншот монитора #{frame.monitor_index} отправлен в {model}...\nОжидаем ответ...")

        def worker() -> None:
            try:
                res = self.client.analyze_screenshot(
                    frame.base64_jpeg,
                    followup=followup,
                    model_override=model,
                    on_fallback=lambda f, n, r: self.sigFallbackStatus.emit(req_id, f, n, r),
                )
                self.sigAnalysisDone.emit(req_id, res)
            except RequestCancelledError:
                return
            except Exception as exc:
                self.sigAnalysisError.emit(req_id, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_analysis_success(self, req_id: int, res: AnalysisResult) -> None:
        if req_id != self._analysis_req_id:
            return
        self._set_output(res.text)
        self.last_confidence = res.confidence
        self._update_summary_stripe()
        self.confidence_bar.animate_to(res.confidence, self._confidence_color())
        self.summary_lbl.setText(res.summary_line or "Локация определена")

        if res.latitude is not None and res.longitude is not None:
            self.last_coords = (res.latitude, res.longitude)
            self.map_btn.setEnabled(True)
            self.map_widget.show_location(res.latitude, res.longitude, zoom=res.suggested_zoom)
        else:
            self.last_coords = None
            self.map_btn.setEnabled(False)
            self.map_widget.set_placeholder("🗺️ Координаты не найдены в ответе")

        if res.switched_from:
            self.model_combo.blockSignals(True)
            self.model_combo.setCurrentText(res.model)
            self.model_combo.blockSignals(False)
            self._save_ui_state()

        switch_info = " • авто" if res.switched_from else ""
        self._set_status(
            f"● {res.elapsed_sec:.1f}с • {res.model}{switch_info} • z{self.map_widget.zoom}",
            "success",
        )
        self._set_busy(False)

    def _on_analysis_error(self, req_id: int, err_msg: str) -> None:
        if req_id != self._analysis_req_id:
            return
        self.last_confidence = 0
        self._update_summary_stripe()
        self.confidence_bar.animate_to(0, self.theme.error)
        self.summary_lbl.setText("Ошибка запроса к API")
        self._set_output(f"Ошибка при обращении к API:\n\n{err_msg}")
        self._set_status("● Ошибка API", "error")
        self._set_busy(False)

    def trigger_vision_test(self) -> None:
        if self.busy:
            return
        self._analysis_req_id += 1
        req_id = self._analysis_req_id
        self._set_busy(True)
        model = self.model_combo.currentText().strip() or self.default_model
        self._set_status(f"⏳ Тест Vision ({model})...", "warning")
        self._set_output(f"Отправляем тестовую картинку с текстом «TOKYO JAPAN 2026» в {model}...")

        def worker() -> None:
            try:
                ok, message = self.client.test_vision(model_override=model)
                self.sigVisionTestDone.emit(req_id, ok, message)
            except RequestCancelledError:
                return
            except Exception as exc:
                self.sigVisionTestDone.emit(req_id, False, f"Ошибка запроса:\n{exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_vision_test_done(self, req_id: int, ok: bool, message: str) -> None:
        if req_id != self._analysis_req_id:
            return
        if ok and self.client.model:
            self.model_combo.blockSignals(True)
            self.model_combo.setCurrentText(self.client.model)
            self.model_combo.blockSignals(False)
            self._save_ui_state()
        prefix = "✅ " if ok else "⚠️ "
        self._set_output(prefix + message)
        self._set_status(
            "● Vision работает" if ok else "● Ошибка Vision",
            "success" if ok else "error",
        )
        self._set_busy(False)

    def quit_app(self) -> None:
        self.client.cancel_active_request()
        self._stop_loading_fx()
        self._save_ui_state()
        if self._ipc_server is not None:
            try:
                self._ipc_server.close()
                QLocalServer.removeServer(IPC_SERVER_NAME)
            except Exception:
                pass
            self._ipc_server = None
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
        if hasattr(self, "_tray"):
            self._tray.hide()
        QApplication.quit()


def _notify_existing_instance() -> bool:
    """Return True if another GeoHelper instance is already running and was signaled to show."""
    sock = QLocalSocket()
    sock.connectToServer(IPC_SERVER_NAME)
    if sock.waitForConnected(220):
        sock.write(b"SHOW")
        sock.flush()
        sock.waitForBytesWritten(200)
        sock.disconnectFromServer()
        return True
    return False


def _install_excepthook() -> None:
    def _hook(exc_type, exc_val, exc_tb) -> None:
        msg = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        try:
            with (APP_DIR / "error.log").open("a", encoding="utf-8") as fh:
                fh.write("\n--- Unhandled Exception ---\n" + msg)
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc_val, exc_tb)

    sys.excepthook = _hook


def main() -> int:
    _install_excepthook()
    app = QApplication(sys.argv)
    if _notify_existing_instance():
        return 0
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Segoe UI", 9))
    win = GeoOverlayWindow()
    win._fade_in_window()
    return app.exec()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        (APP_DIR / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise
