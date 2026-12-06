"""Modern frameless rounded PyQt6 Settings dialog with Appearance (themes, glow, radius) & API tabs."""

from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import QEasingCurve, QPoint, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QMouseEvent
from PyQt6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from settings_store import update_env_values
from themes import ACCENT_SWATCHES, THEMES, Theme, hex_to_rgba_css, resolve_theme
from ui_effects import AnimatedButton

FKEYS = [f"f{i}" for i in range(1, 13)]
FORMATS = ["gemini", "deepseek", "openai", "anthropic"]
PROVIDER_HINTS = {
    "gemini": ("", "gemini-3.5-flash"),
    "deepseek": ("https://api.deepseek.com", "deepseek-flash"),
    "openai": ("https://openrouter.ai/api/v1", "google/gemini-2.5-flash"),
    "anthropic": ("https://api.anthropic.com", "claude-sonnet-4-5"),
}


class ThemedColorDialog(QDialog):
    """Frameless rounded color picker matching the active GeoHelper theme with live preview."""

    def __init__(
        self,
        parent: QWidget,
        title: str,
        initial_color: QColor,
        theme: Theme,
        corner_radius: int,
        glow_enabled: bool,
        glow_color: str,
        glow_strength: int,
        on_live_color: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._initial = QColor(initial_color)
        self._selected = QColor(initial_color)
        self._on_live = on_live_color
        self._drag_offset: Optional[QPoint] = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Dialog
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)

        card = QFrame(self)
        card.setObjectName("colorCard")
        outer.addWidget(card)

        shadow = QGraphicsDropShadowEffect(card)
        shadow.setOffset(0, 4)
        g_hex = glow_color or theme.accent
        if glow_enabled and glow_strength > 0:
            shadow.setBlurRadius(min(30, glow_strength + 4))
            sc = QColor(g_hex)
            sc.setAlpha(130)
            shadow.setColor(sc)
        else:
            shadow.setBlurRadius(16)
            shadow.setColor(QColor(0, 0, 0, 115))
        card.setGraphicsEffect(shadow)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        # Header
        tb = QHBoxLayout()
        t_lbl = QLabel(f"🎨 {title}")
        t_lbl.setObjectName("dlgTitle")
        tb.addWidget(t_lbl)
        tb.addStretch()
        x_btn = QPushButton("✕")
        x_btn.setObjectName("closeBtn")
        x_btn.setFixedSize(26, 26)
        x_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        x_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        x_btn.clicked.connect(self._cancel)
        tb.addWidget(x_btn)
        lay.addLayout(tb)

        # Embedded non-native QColorDialog without default ugly Windows buttons
        self._picker = QColorDialog(initial_color, card)
        self._picker.setWindowFlags(Qt.WindowType.Widget)
        self._picker.setOptions(
            QColorDialog.ColorDialogOption.DontUseNativeDialog
            | QColorDialog.ColorDialogOption.NoButtons
        )
        self._picker.currentColorChanged.connect(self._on_color_changed)
        lay.addWidget(self._picker)

        # Footer buttons
        foot = QHBoxLayout()
        foot.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setObjectName("secondaryBtn")
        cancel_btn.setFixedHeight(32)
        cancel_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self._cancel)
        foot.addWidget(cancel_btn)

        ok_btn = QPushButton("✓ Выбрать")
        ok_btn.setObjectName("primaryBtn")
        ok_btn.setFixedHeight(32)
        ok_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.clicked.connect(self._accept)
        foot.addWidget(ok_btn)
        lay.addLayout(foot)

        border_col = hex_to_rgba_css(g_hex, 0.55) if glow_enabled else theme.border
        self.setStyleSheet(
            f"""
            * {{ outline: none; }}
            QFrame#colorCard {{
                background: {theme.bg};
                border: 1.5px solid {border_col};
                border-radius: {corner_radius}px;
            }}
            QColorDialog, QColorDialog QWidget {{
                background: {theme.bg};
                color: {theme.fg};
                font-family: "Segoe UI";
                font-size: 9pt;
            }}
            QLabel {{
                color: {theme.fg};
                background: transparent;
                font-family: "Segoe UI";
                font-size: 9pt;
            }}
            QLabel#dlgTitle {{
                font-size: 10.5pt;
                font-weight: 700;
            }}
            QLineEdit, QSpinBox {{
                background: {theme.surface};
                color: {theme.fg};
                border: 1px solid {theme.border};
                border-radius: 6px;
                padding: 3px 6px;
                selection-background-color: {theme.accent};
                selection-color: {theme.accent_fg};
            }}
            QLineEdit:focus, QSpinBox:focus {{
                border-color: {theme.accent};
            }}
            QSpinBox::up-button, QSpinBox::down-button {{
                background: {theme.surface_alt};
                border: none;
                width: 14px;
            }}
            QPushButton {{
                background: {theme.surface};
                color: {theme.fg};
                border: 1px solid {theme.border};
                border-radius: 7px;
                padding: 4px 10px;
                font-family: "Segoe UI";
                font-size: 8.5pt;
                outline: none;
            }}
            QPushButton:hover {{
                border-color: {theme.accent};
                background: {hex_to_rgba_css(theme.accent, 0.16)};
            }}
            QPushButton#primaryBtn {{
                background: {theme.accent};
                color: {theme.accent_fg};
                border: none;
                border-radius: 8px;
                font-weight: 700;
                padding: 0 16px;
            }}
            QPushButton#primaryBtn:hover {{
                background: {theme.accent_hover};
            }}
            QPushButton#closeBtn {{
                background: {theme.surface};
                color: {theme.muted};
                border: none;
                border-radius: 13px;
                font-weight: 700;
                padding: 0;
            }}
            QPushButton#closeBtn:hover {{
                background: #e11d48;
                color: #ffffff;
            }}
            """
        )

    def _on_color_changed(self, clr: QColor) -> None:
        if clr.isValid():
            self._selected = clr
            if self._on_live is not None:
                self._on_live(clr.name())

    def _accept(self) -> None:
        self._selected = self._picker.currentColor()
        self.accept()

    def _cancel(self) -> None:
        if self._on_live is not None and self._initial.isValid():
            self._on_live(self._initial.name())
        self.reject()

    def selected_hex(self) -> Optional[str]:
        return self._selected.name() if self._selected.isValid() else None

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 52:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_offset = None


class SettingsDialog(QDialog):
    def __init__(
        self,
        parent: QWidget,
        current_env: dict[str, str],
        current_appearance: dict[str, object],
        on_preview_appearance: Callable[[dict[str, object]], None],
        on_saved: Callable[[dict[str, str], dict[str, object]], None],
        initial_tab: str = "appearance",
    ) -> None:
        super().__init__(parent)
        self._on_preview = on_preview_appearance
        self._on_saved = on_saved
        self._initial_appearance = dict(current_appearance)
        self._committed = False
        self._drag_offset: Optional[QPoint] = None

        self._theme_key = str(current_appearance.get("theme", "cyber_midnight"))
        self._custom_accent = str(current_appearance.get("custom_accent", ""))
        self._font_size = int(current_appearance.get("font_size", 10))
        self._map_height = int(current_appearance.get("map_height", 215))
        self._opacity = float(current_appearance.get("opacity", 0.94))
        self._corner_radius = int(current_appearance.get("corner_radius", 16))
        self._glow_enabled = bool(current_appearance.get("glow_enabled", True))
        self._glow_color = str(current_appearance.get("glow_color", ""))
        self._glow_strength = int(current_appearance.get("glow_strength", 24))

        self._theme: Theme = resolve_theme(self._theme_key, self._custom_accent)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Dialog
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedWidth(500)

        self._current_env = current_env
        self._theme_cards: dict[str, AnimatedButton] = {}
        self._anim_btns: list[AnimatedButton] = []
        self._build_ui()
        self._apply_dialog_style()
        self._switch_tab(0 if initial_tab == "appearance" else 1)

        # Smooth fade-in when opening Settings
        self._fade_anim = QVariantAnimation(self)
        self._fade_anim.setDuration(170)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))

        self.adjustSize()
        # Center nicely relative to parent window
        p_geo = parent.frameGeometry()
        cx = p_geo.x() + (p_geo.width() - self.width()) // 2
        cy = p_geo.y() + 24
        screen = parent.screen()
        if screen is not None:
            sg = screen.availableGeometry()
            cx = max(sg.left() + 10, min(cx, sg.right() - self.width() - 10))
            cy = max(sg.top() + 10, min(cy, sg.bottom() - self.height() - 10))
        self.move(cx, cy)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)

        self._card = QFrame(self)
        self._card.setObjectName("settingsCard")
        outer.addWidget(self._card)

        self._shadow = QGraphicsDropShadowEffect(self._card)
        self._shadow.setOffset(0, 4)
        self._card.setGraphicsEffect(self._shadow)

        root = QVBoxLayout(self._card)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # --- Draggable Title Bar ---
        tb = QHBoxLayout()
        tb.setSpacing(8)
        self._title_lbl = QLabel("⚙ Настройки GeoHelper")
        self._title_lbl.setObjectName("dlgTitle")
        tb.addWidget(self._title_lbl)
        tb.addStretch()

        self._close_btn = AnimatedButton("✕", variant="close", radius=14, font_size=10, bold=True)
        self._close_btn.setFixedSize(30, 30)
        self._close_btn.clicked.connect(self._cancel)
        self._anim_btns.append(self._close_btn)
        tb.addWidget(self._close_btn)
        root.addLayout(tb)

        # --- Pill Tab Switcher ---
        tab_wrap = QFrame()
        tab_wrap.setObjectName("tabWrap")
        tab_lay = QHBoxLayout(tab_wrap)
        tab_lay.setContentsMargins(4, 4, 4, 4)
        tab_lay.setSpacing(4)

        self._tab_app_btn = QPushButton("🎨 Интерфейс и подсветка")
        self._tab_api_btn = QPushButton("🔌 API и клавиши")
        for idx, b in enumerate((self._tab_app_btn, self._tab_api_btn)):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(32)
            b.clicked.connect(lambda _c=False, i=idx: self._switch_tab(i))
            tab_lay.addWidget(b)
        root.addWidget(tab_wrap)

        # --- Pages ---
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_appearance_page())
        self._stack.addWidget(self._build_api_page())
        root.addWidget(self._stack)

        # --- Footer ---
        foot = QHBoxLayout()
        foot.addStretch()

        self._cancel_btn = AnimatedButton("Отмена", variant="secondary", radius=9, font_size=9)
        self._cancel_btn.setFixedSize(92, 38)
        self._cancel_btn.clicked.connect(self._cancel)
        self._anim_btns.append(self._cancel_btn)
        foot.addWidget(self._cancel_btn)

        self._save_btn = AnimatedButton("💾 Сохранить и применить", variant="primary", radius=9, font_size=9, bold=True)
        self._save_btn.setFixedSize(200, 38)
        self._save_btn.clicked.connect(self._save)
        self._anim_btns.append(self._save_btn)
        foot.addWidget(self._save_btn)
        root.addLayout(foot)

        for btn in self.findChildren(QPushButton):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def _build_appearance_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 2)
        lay.setSpacing(10)

        # 1. Theme cards 2x3
        lbl1 = QLabel("Цветовая тема (живой предпросмотр)")
        lbl1.setObjectName("secLabel")
        lay.addWidget(lbl1)

        grid = QGridLayout()
        grid.setSpacing(4)
        for idx, (key, th) in enumerate(THEMES.items()):
            r, c = divmod(idx, 2)
            btn = AnimatedButton(f"●  {th.name}", variant="secondary", radius=9, font_size=9, bold=True)
            btn.setFixedHeight(38)
            btn.clicked.connect(lambda _ch=False, k=key: self._pick_theme(k))
            self._theme_cards[key] = btn
            self._anim_btns.append(btn)
            grid.addWidget(btn, r, c)
        lay.addLayout(grid)

        # 2. Accent color swatches
        lbl2 = QLabel("Цвет акцента")
        lbl2.setObjectName("secLabel")
        lay.addWidget(lbl2)

        acc_row = QHBoxLayout()
        acc_row.setSpacing(4)
        for clr in ACCENT_SWATCHES:
            sw = AnimatedButton("", variant="secondary", radius=13, font_size=8)
            sw.setFixedSize(28, 28)
            sw.set_custom_palette(bg=clr, fg="#ffffff", border="#44ffffff")
            sw.clicked.connect(lambda _ch=False, c=clr: self._pick_accent(c))
            self._anim_btns.append(sw)
            acc_row.addWidget(sw)

        acc_row.addStretch()
        self._btn_custom_acc = AnimatedButton("🎨 Свой", variant="secondary", radius=8, font_size=8, bold=True)
        self._btn_custom_acc.setFixedSize(78, 30)
        self._btn_custom_acc.clicked.connect(self._choose_accent_color)
        self._anim_btns.append(self._btn_custom_acc)
        acc_row.addWidget(self._btn_custom_acc)

        self._btn_reset_acc = AnimatedButton("Сброс", variant="secondary", radius=8, font_size=8)
        self._btn_reset_acc.setFixedSize(62, 30)
        self._btn_reset_acc.clicked.connect(lambda: self._pick_accent(""))
        self._anim_btns.append(self._btn_reset_acc)
        acc_row.addWidget(self._btn_reset_acc)
        lay.addLayout(acc_row)

        # 3. Glow (Подсветка) card
        glow_box = QFrame()
        glow_box.setObjectName("groupBox")
        gb_lay = QVBoxLayout(glow_box)
        gb_lay.setContentsMargins(12, 10, 12, 10)
        gb_lay.setSpacing(8)

        glow_top = QHBoxLayout()
        glow_lbl = QLabel("Внешняя подсветка (Glow)")
        glow_lbl.setObjectName("secLabel")
        glow_top.addWidget(glow_lbl)

        self._glow_toggle = AnimatedButton(
            "ВКЛ" if self._glow_enabled else "ВЫКЛ", variant="accent_pill", radius=12, font_size=8, bold=True
        )
        self._glow_toggle.setCheckable(True)
        self._glow_toggle.setChecked(self._glow_enabled)
        self._glow_toggle.setFixedSize(56, 26)
        self._glow_toggle.toggled.connect(self._on_glow_toggled)
        self._anim_btns.append(self._glow_toggle)
        glow_top.addWidget(self._glow_toggle)
        glow_top.addStretch()

        self._glow_clr_btn = AnimatedButton("Цвет", variant="secondary", radius=8, font_size=8, bold=True)
        self._glow_clr_btn.setFixedSize(64, 28)
        self._glow_clr_btn.clicked.connect(self._choose_glow_color)
        self._anim_btns.append(self._glow_clr_btn)
        glow_top.addWidget(self._glow_clr_btn)
        gb_lay.addLayout(glow_top)

        self._glow_slider, self._glow_val = self._make_slider_row(
            gb_lay, "Сила подсветки:", 0, 38, self._glow_strength, " px", self._on_glow_strength
        )
        self._radius_slider, self._radius_val = self._make_slider_row(
            gb_lay, "Закругление углов:", 4, 24, self._corner_radius, " px", self._on_radius_change
        )
        lay.addWidget(glow_box)

        # 4. Typography & layout sliders
        size_box = QFrame()
        size_box.setObjectName("groupBox")
        sb_lay = QVBoxLayout(size_box)
        sb_lay.setContentsMargins(12, 10, 12, 10)
        sb_lay.setSpacing(6)

        self._font_slider, self._font_val = self._make_slider_row(
            sb_lay, "Размер шрифта:", 8, 14, self._font_size, " pt", self._on_font_change
        )
        self._map_slider, self._map_val = self._make_slider_row(
            sb_lay, "Высота карты:", 150, 340, self._map_height, " px", self._on_map_height_change
        )
        self._op_slider, self._op_val = self._make_slider_row(
            sb_lay, "Прозрачность:", 45, 100, int(round(self._opacity * 100)), "%", self._on_opacity_change
        )
        lay.addWidget(size_box)
        return page

    def _make_slider_row(
        self,
        parent_lay: QVBoxLayout,
        title: str,
        min_v: int,
        max_v: int,
        initial: int,
        suffix: str,
        callback: Callable[[int], None],
    ) -> tuple[QSlider, QLabel]:
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl = QLabel(title)
        lbl.setFixedWidth(135)
        row.addWidget(lbl)

        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(min_v, max_v)
        slider.setValue(initial)
        slider.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(slider, 1)

        val_lbl = QLabel(f"{initial}{suffix}")
        val_lbl.setObjectName("valLabel")
        val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        val_lbl.setFixedWidth(48)
        row.addWidget(val_lbl)

        def on_val(v: int) -> None:
            val_lbl.setText(f"{v}{suffix}")
            callback(v)

        slider.valueChanged.connect(on_val)
        parent_lay.addLayout(row)
        return slider, val_lbl

    def _build_api_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 2)
        lay.setSpacing(8)

        # Provider
        lay.addWidget(self._muted_lbl("Провайдер (API_FORMAT):"))
        self._cb_format = QComboBox()
        self._cb_format.addItems(FORMATS)
        self._cb_format.setCurrentText(self._current_env.get("API_FORMAT", "gemini"))
        self._cb_format.currentTextChanged.connect(self._on_format_change)
        lay.addWidget(self._cb_format)

        # API Key
        lay.addWidget(self._muted_lbl("API-ключ:"))
        key_row = QHBoxLayout()
        key_row.setSpacing(6)
        self._ed_key = QLineEdit(self._current_env.get("API_KEY", ""))
        self._ed_key.setEchoMode(QLineEdit.EchoMode.Password)
        key_row.addWidget(self._ed_key, 1)
        self._btn_eye = QPushButton("👁")
        self._btn_eye.setObjectName("smallBtn")
        self._btn_eye.setFixedSize(34, 32)
        self._btn_eye.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_eye.clicked.connect(self._toggle_key_echo)
        key_row.addWidget(self._btn_eye)
        lay.addLayout(key_row)

        # Base URL
        lay.addWidget(self._muted_lbl("Base URL (для Gemini оставьте пустым):"))
        self._ed_base = QLineEdit(self._current_env.get("API_BASE_URL", ""))
        lay.addWidget(self._ed_base)

        # Model
        lay.addWidget(self._muted_lbl("Модель по умолчанию:"))
        self._ed_model = QLineEdit(self._current_env.get("MODEL", "gemini-3.5-flash"))
        lay.addWidget(self._ed_model)

        # Hotkeys row
        hk_box = QFrame()
        hk_box.setObjectName("groupBox")
        hk_grid = QGridLayout(hk_box)
        hk_grid.setContentsMargins(10, 8, 10, 8)
        hk_grid.setSpacing(8)

        self._hk_combos: dict[str, QComboBox] = {}
        for col, (lbl, env_k, default_k) in enumerate(
            (
                ("Анализ", "HOTKEY_CAPTURE", "f8"),
                ("Скрыть", "HOTKEY_TOGGLE", "f9"),
                ("Карта", "HOTKEY_MAP", "f10"),
            )
        ):
            hk_grid.addWidget(self._muted_lbl(lbl), 0, col)
            cb = QComboBox()
            cb.addItems([k.upper() for k in FKEYS])
            cb.setCurrentText(self._current_env.get(env_k, default_k).upper())
            hk_grid.addWidget(cb, 1, col)
            self._hk_combos[env_k] = cb
        lay.addWidget(hk_box)

        # Numeric row
        num_row = QGridLayout()
        num_row.setSpacing(8)
        self._ed_dim = QLineEdit(self._current_env.get("MAX_IMAGE_DIM", "1600"))
        self._ed_jpg = QLineEdit(self._current_env.get("JPEG_QUALITY", "85"))
        self._ed_tok = QLineEdit(self._current_env.get("MAX_TOKENS", "4096"))
        for col, (lbl, ed) in enumerate(
            (("Макс. px", self._ed_dim), ("JPEG (50-95)", self._ed_jpg), ("MAX_TOKENS", self._ed_tok))
        ):
            num_row.addWidget(self._muted_lbl(lbl), 0, col)
            num_row.addWidget(ed, 1, col)
        lay.addLayout(num_row)
        lay.addStretch()
        return page

    def _muted_lbl(self, text: str) -> QLabel:
        l = QLabel(text)
        l.setObjectName("mutedLbl")
        return l

    def select_tab(self, tab_name: str) -> None:
        self._switch_tab(0 if tab_name == "appearance" else 1)

    def _switch_tab(self, index: int) -> None:
        self._stack.setCurrentIndex(index)
        t = self._theme
        for idx, btn in enumerate((self._tab_app_btn, self._tab_api_btn)):
            if idx == index:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {t.accent}; color: {t.accent_fg}; "
                    f"border: none; border-radius: 8px; font-weight: 700; font-size: 9pt; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: transparent; color: {t.muted}; "
                    f"border: none; border-radius: 8px; font-weight: 600; font-size: 9pt; }}"
                    f"QPushButton:hover {{ color: {t.fg}; }}"
                )

    def _apply_dialog_style(self) -> None:
        t = self._theme
        r = self._corner_radius
        glow_hex = self._glow_color or t.accent
        border_col = hex_to_rgba_css(glow_hex, 0.55) if self._glow_enabled else t.border

        if self._glow_enabled and self._glow_strength > 0:
            self._shadow.setBlurRadius(min(32, self._glow_strength + 4))
            c = QColor(glow_hex)
            c.setAlpha(125)
            self._shadow.setColor(c)
        else:
            self._shadow.setBlurRadius(16)
            self._shadow.setColor(QColor(0, 0, 0, 110))

        self.setStyleSheet(
            f"""
            * {{ outline: none; }}
            QFrame#settingsCard {{
                background: {t.bg};
                border: 1.5px solid {border_col};
                border-radius: {r}px;
            }}
            QLabel {{
                color: {t.fg};
                font-family: "Segoe UI";
                font-size: 9pt;
                background: transparent;
            }}
            QLabel#dlgTitle {{
                font-size: 11pt;
                font-weight: 700;
            }}
            QLabel#secLabel {{
                font-size: 9pt;
                font-weight: 700;
                color: {t.fg};
            }}
            QLabel#mutedLbl {{
                color: {t.muted};
                font-size: 8.5pt;
            }}
            QLabel#valLabel {{
                color: {t.accent};
                font-weight: 700;
            }}
            QFrame#tabWrap, QFrame#groupBox {{
                background: {t.surface};
                border: 1px solid {t.border};
                border-radius: 10px;
            }}
            QPushButton#closeBtn {{
                background: {t.surface};
                color: {t.muted};
                border: none;
                border-radius: 14px;
                font-weight: 700;
            }}
            QPushButton#closeBtn:hover {{
                background: #e11d48;
                color: #ffffff;
            }}
            QPushButton#primaryBtn {{
                background: {t.accent};
                color: {t.accent_fg};
                border: none;
                border-radius: 9px;
                font-weight: 700;
                padding: 0 16px;
            }}
            QPushButton#primaryBtn:hover {{
                background: {t.accent_hover};
            }}
            QPushButton#secondaryBtn, QPushButton#smallBtn {{
                background: {t.surface};
                color: {t.fg};
                border: 1px solid {t.border};
                border-radius: 8px;
                padding: 4px 10px;
                font-size: 8.5pt;
            }}
            QPushButton#secondaryBtn:hover, QPushButton#smallBtn:hover {{
                border-color: {t.accent};
                background: {hex_to_rgba_css(t.accent, 0.16)};
            }}
            QLineEdit, QComboBox {{
                background: {t.surface};
                color: {t.fg};
                border: 1px solid {t.border};
                border-radius: 8px;
                padding: 5px 9px;
                font-family: "Segoe UI";
                font-size: 9pt;
            }}
            QLineEdit:focus, QComboBox:focus {{
                border: 1px solid {t.accent};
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
                selection-background-color: {t.accent};
                selection-color: {t.accent_fg};
            }}
            QCheckBox {{
                color: {t.fg};
                font-family: "Segoe UI";
                font-size: 9pt;
                font-weight: 600;
                spacing: 8px;
            }}
            QCheckBox::indicator {{
                width: 16px;
                height: 16px;
                border-radius: 5px;
                border: 1px solid {t.border};
                background: {t.bg};
            }}
            QCheckBox::indicator:checked {{
                background: {t.accent};
                border-color: {t.accent};
            }}
            QSlider::groove:horizontal {{
                height: 5px;
                background: {t.bg};
                border-radius: 3px;
            }}
            QSlider::sub-page:horizontal {{
                background: {t.accent};
                border-radius: 3px;
            }}
            QSlider::handle:horizontal {{
                width: 14px;
                height: 14px;
                margin: -5px 0;
                border-radius: 7px;
                background: {t.fg};
                border: 2px solid {t.accent};
            }}
            """
        )

        # Style AnimatedButtons & theme cards
        for b in self._anim_btns:
            b.set_theme(t)

        for k, btn in self._theme_cards.items():
            th = THEMES[k]
            selected = k == self._theme_key
            btn.set_custom_palette(
                bg=th.surface,
                fg=th.fg,
                border=th.accent if selected else th.border,
                selected=selected,
                align_left=True,
            )
            btn.setText(f"●  {th.name}")

        self._glow_toggle.setText("ВКЛ" if self._glow_enabled else "ВЫКЛ")
        self._glow_toggle.update()

        self._switch_tab(self._stack.currentIndex())

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._fade_anim.stop()
        self.setWindowOpacity(0.0)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.start()

    # --- Live Appearance Handlers ---

    def _current_appearance(self) -> dict[str, object]:
        return {
            "theme": self._theme_key,
            "custom_accent": self._custom_accent,
            "font_size": self._font_size,
            "map_height": self._map_height,
            "opacity": self._opacity,
            "corner_radius": self._corner_radius,
            "glow_enabled": self._glow_enabled,
            "glow_color": self._glow_color,
            "glow_strength": self._glow_strength,
        }

    def _emit_preview(self) -> None:
        self._theme = resolve_theme(self._theme_key, self._custom_accent)
        self._apply_dialog_style()
        self._on_preview(self._current_appearance())

    def _pick_theme(self, key: str) -> None:
        self._theme_key = key
        self._custom_accent = ""
        self._emit_preview()

    def _pick_accent(self, hex_color: str) -> None:
        self._custom_accent = hex_color
        self._emit_preview()

    def _choose_accent_color(self) -> None:
        prev_accent = self._custom_accent
        init = QColor(self._custom_accent or self._theme.accent)
        dlg = ThemedColorDialog(
            parent=self,
            title="Выберите цвет акцента",
            initial_color=init,
            theme=self._theme,
            corner_radius=self._corner_radius,
            glow_enabled=self._glow_enabled,
            glow_color=self._glow_color,
            glow_strength=self._glow_strength,
            on_live_color=self._pick_accent,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_hex():
            self._pick_accent(dlg.selected_hex() or "")
        else:
            self._pick_accent(prev_accent)

    def _on_glow_toggled(self, checked: bool) -> None:
        self._glow_enabled = checked
        self._emit_preview()

    def _set_glow_color(self, hex_color: str) -> None:
        self._glow_color = hex_color
        self._emit_preview()

    def _choose_glow_color(self) -> None:
        prev_glow = self._glow_color
        init = QColor(self._glow_color or self._theme.accent)
        dlg = ThemedColorDialog(
            parent=self,
            title="Выберите цвет подсветки",
            initial_color=init,
            theme=self._theme,
            corner_radius=self._corner_radius,
            glow_enabled=self._glow_enabled,
            glow_color=self._glow_color,
            glow_strength=self._glow_strength,
            on_live_color=self._set_glow_color,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_hex():
            self._set_glow_color(dlg.selected_hex() or "")
        else:
            self._set_glow_color(prev_glow)

    def _on_glow_strength(self, val: int) -> None:
        self._glow_strength = val
        self._emit_preview()

    def _on_radius_change(self, val: int) -> None:
        self._corner_radius = val
        self._emit_preview()

    def _on_font_change(self, val: int) -> None:
        self._font_size = val
        self._emit_preview()

    def _on_map_height_change(self, val: int) -> None:
        self._map_height = val
        self._emit_preview()

    def _on_opacity_change(self, val: int) -> None:
        self._opacity = max(0.45, min(1.0, val / 100.0))
        self._emit_preview()

    # --- API Tab Helpers ---

    def _on_format_change(self, fmt: str) -> None:
        base_h, model_h = PROVIDER_HINTS.get(fmt.strip().lower(), ("", ""))
        self._ed_base.setText(base_h)
        self._ed_model.setText(model_h)

    def _toggle_key_echo(self) -> None:
        if self._ed_key.echoMode() == QLineEdit.EchoMode.Password:
            self._ed_key.setEchoMode(QLineEdit.EchoMode.Normal)
        else:
            self._ed_key.setEchoMode(QLineEdit.EchoMode.Password)

    # --- Drag Frameless Dialog ---

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 60:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_offset = None

    # --- Save / Cancel ---

    def _cancel(self) -> None:
        if not self._committed:
            self._on_preview(self._initial_appearance)
        self.reject()

    def _save(self) -> None:
        try:
            max_dim = int(self._ed_dim.text().strip())
            jpeg_q = int(self._ed_jpg.text().strip())
            max_tok = int(self._ed_tok.text().strip())
            if not (400 <= max_dim <= 3840) or not (40 <= jpeg_q <= 100) or not (256 <= max_tok <= 32768):
                raise ValueError("out of range")
        except ValueError:
            QMessageBox.warning(
                self,
                "Ошибка параметров",
                "Проверьте числовые поля:\n• Макс. px: 400..3840\n• JPEG: 40..100\n• MAX_TOKENS: 256..32768",
            )
            return

        hk_cap = self._hk_combos["HOTKEY_CAPTURE"].currentText().lower()
        hk_tog = self._hk_combos["HOTKEY_TOGGLE"].currentText().lower()
        hk_map = self._hk_combos["HOTKEY_MAP"].currentText().lower()
        if len({hk_cap, hk_tog, hk_map}) != 3:
            QMessageBox.warning(
                self,
                "Конфликт клавиш",
                "Горячие клавиши для анализа, скрытия и карты должны быть разными.",
            )
            return

        env_updates = {
            "API_FORMAT": self._cb_format.currentText().strip().lower(),
            "API_KEY": self._ed_key.text().strip(),
            "API_BASE_URL": self._ed_base.text().strip(),
            "MODEL": self._ed_model.text().strip(),
            "HOTKEY_CAPTURE": hk_cap,
            "HOTKEY_TOGGLE": hk_tog,
            "HOTKEY_MAP": hk_map,
            "MAX_IMAGE_DIM": str(max_dim),
            "JPEG_QUALITY": str(jpeg_q),
            "MAX_TOKENS": str(max_tok),
        }
        update_env_values(env_updates)
        self._committed = True
        self._on_saved(env_updates, self._current_appearance())
        self.accept()
