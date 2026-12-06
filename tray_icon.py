"""Native PyQt6 system tray icon with custom QPainter globe+pin vector art."""

from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from themes import Theme


def create_app_icon() -> QIcon:
    """Render a crisp 64x64 anti-aliased globe + red location pin icon."""
    size = 64
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # Outer globe sphere
    p.setBrush(QColor("#141e33"))
    p.setPen(QPen(QColor("#5b8cff"), 4.0))
    p.drawEllipse(4, 4, 56, 56)

    # Subtle meridian & equator
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(91, 140, 255, 115), 2.0))
    p.drawEllipse(18, 6, 28, 52)
    p.drawLine(6, 32, 58, 32)

    # Red location pin
    p.setBrush(QColor("#ef4444"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawPolygon(QPolygonF([QPointF(32, 51), QPointF(21, 29), QPointF(43, 29)]))
    p.setPen(QPen(QColor("#ffffff"), 2.0))
    p.drawEllipse(21, 13, 22, 22)
    p.setBrush(QColor("#ffffff"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(28, 20, 8, 8)
    p.end()

    return QIcon(pix)


class QtTrayController:
    """Manages a native QSystemTrayIcon on the main Qt event loop."""

    def __init__(
        self,
        parent: Optional[QWidget],
        on_toggle: Callable[[], None],
        on_capture: Callable[[], None],
        on_settings: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._on_toggle = on_toggle
        self._tray = QSystemTrayIcon(create_app_icon(), parent)
        self._tray.setToolTip("GeoGuessr Helper")

        menu = QMenu()
        self._menu = menu
        self._apply_default_menu_style()

        act_toggle = QAction("Показать / Скрыть", menu)
        act_toggle.triggered.connect(on_toggle)
        act_capture = QAction("Анализ экрана", menu)
        act_capture.triggered.connect(on_capture)
        act_settings = QAction("Настройки...", menu)
        act_settings.triggered.connect(on_settings)
        act_quit = QAction("Выход", menu)
        act_quit.triggered.connect(on_quit)

        menu.addAction(act_toggle)
        menu.addAction(act_capture)
        menu.addAction(act_settings)
        menu.addSeparator()
        menu.addAction(act_quit)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_activated)

    def _apply_default_menu_style(self) -> None:
        self._menu.setStyleSheet(
            """
            QMenu {
                background: #151b2b;
                color: #eef3fc;
                border: 1px solid #2a3652;
                border-radius: 8px;
                padding: 4px;
                font-family: "Segoe UI";
                font-size: 9pt;
            }
            QMenu::item {
                padding: 6px 18px;
                border-radius: 5px;
            }
            QMenu::item:selected {
                background: #5b8cff;
                color: #ffffff;
            }
            QMenu::separator {
                height: 1px;
                background: #27324d;
                margin: 4px 8px;
            }
            """
        )

    def apply_theme(self, theme: Theme) -> None:
        """Keep the tray right-click menu synced with the active UI theme."""
        self._menu.setStyleSheet(
            f"""
            QMenu {{
                background: {theme.surface};
                color: {theme.fg};
                border: 1px solid {theme.border};
                border-radius: 8px;
                padding: 4px;
                font-family: "Segoe UI";
                font-size: 9pt;
            }}
            QMenu::item {{
                padding: 6px 18px;
                border-radius: 5px;
            }}
            QMenu::item:selected {{
                background: {theme.accent};
                color: {theme.accent_fg};
            }}
            QMenu::separator {{
                height: 1px;
                background: {theme.border};
                margin: 4px 8px;
            }}
            """
        )

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._on_toggle()

    def show(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.show()

    def hide(self) -> None:
        self._tray.hide()
