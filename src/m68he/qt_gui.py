"""Desktop workbench for the M68 HE. Visual styling lives in theme.qss."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from importlib import resources
import json
import math
import sys
import time

from PySide6.QtCore import (
    QEasingCurve, QEvent, QMetaObject, QObject, QPoint, QPointF, QRect, QRectF,
    QSize, Qt, QThread, QTimer, QVariantAnimation, Signal, Slot,
)
from PySide6.QtGui import (
    QAction, QActionGroup, QColor, QCursor, QFont, QFontDatabase, QIcon, QImage, QKeyEvent, QKeySequence,
    QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QShortcut,
    QPolygonF, QRegion, QTransform,
)
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QApplication, QColorDialog,
    QComboBox, QDoubleSpinBox, QFileDialog, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QSlider, QSpinBox, QStackedWidget, QTableWidget, QTabWidget,
    QVBoxLayout, QWidget, QSystemTrayIcon,
)

from .actuation import SwitchDepthWidget

from .keymap import (
    KEYCODE_CATEGORIES,
    KeymapLayer,
    KeymapSystem,
    VISIBLE_LAYERS,
    VISIBLE_SYSTEMS,
    catalog_for_category,
    decode_keycode,
    encode_rapid_fire_keycode,
    layer_protocol_param,
    layer_ui_label,
    summarize_layer_diff,
    system_ui_label,
)
from .lighting import (
    BRIGHTNESS_MAX, BRIGHTNESS_MIN, COLOR_INDEX_RANDOM,
    CONNECT_FX_TOTAL_S, CUSTOM_EFFECT_ID, MAIN_RGB_EFFECTS,
    MAX_EDITABLE_EFFECT_ID, PRESET_COLORS, SPEED_MAX, SPEED_MIN,
    LightingService, compute_center_m_key_ids, compute_key_radial_distances,
    effect_name, format_rgb_summary,
    get_effect_spec, is_editable_record, render_connect_wave_frame,
)
from .mural import (
    BUILTIN_PRESETS,
    MediaFrameSource,
    MuralCrop,
    MuralSettings,
    MuralSetup,
    MuralStats,
    MuralStrategy,
    check_wayland_portal_available,
    is_uniform_color_map,
    load_mural_setups,
    normalize_layout_rects,
    sample_image_for_keys,
    save_mural_setups,
    select_mural_strategy,
)
from .protocol import (
    CustomRgbWriteResult, DeviceFeatures, MainRgb, ONBOARD_PROFILE_COUNT,
    RapidTrigger, exchange, get_active_profile, get_key_travel, get_keymaps,
    get_model_code, get_rapid_trigger, reset_keymap_layer, set_active_profile,
    set_key_travel, set_keymaps, set_rapid_trigger,
)
from .themes import (
    IOS_THEME, OBSIDIAN_THEME, THEMES, TOKENS, ThemeSpec, get_theme,
    load_saved_theme_id, load_theme_qss, motion_duration, prefers_reduced_motion,
    save_theme_id,
)
from .transport import DeviceInfo, HidTransport, find_devices
from .widgets import (
    AnimatedTabWidget,
    ConnectionRequiredOverlay,
    FluidBackgroundWidget,
    FluidConnectionButton,
    KeycapPaletteTile,
    MIME_KEYCODE,
    MuralCanvasWidget,
    VisualKeyboardPickerWidget,
)

ONBOARD_PROFILES: tuple[tuple[int, str, str, str], ...] = (
    (
        0,
        "Configuração a bordo 1",
        "Fn+X",
        "Perfil padrão de fábrica. No firmware 02 01, o Modo personalizado (ID 19 / 0x06/00) é somente leitura neste perfil.",
    ),
    (
        1,
        "Configuração a bordo 2",
        "Fn+C",
        "Perfil editável — gravação e persistência em flash do Modo personalizado (ID 19 / 0x06/00) confirmadas no hardware.",
    ),
    (
        2,
        "Configuração a bordo 3",
        "Fn+V",
        "Perfil editável — gravação e persistência em flash do Modo personalizado (ID 19 / 0x06/00) confirmadas no hardware.",
    ),
)


# ISO pt-BR keycap legends verified against docs/reference/rgb.png
LABELS_ISO = {
    1: "Esc", 15: "1!", 16: "2@", 17: "3#", 18: "4$", 19: "5%",
    20: "6¨", 21: "7&", 22: "8*", 23: "9(", 24: "0)", 25: "-_", 26: "=+",
    27: "Backspace", 28: "Tab", 29: "Q", 30: "W", 31: "E", 32: "R",
    33: "T", 34: "Y", 35: "U", 36: "I", 37: "O", 38: "P", 39: "´",
    40: "[{", 42: "Caps", 43: "A", 44: "S", 45: "D", 46: "F", 47: "G",
    48: "H", 49: "J", 50: "K", 51: "L", 52: "Ç", 53: "~^", 54: "Enter",
    55: "L-Shift", 56: "Z", 57: "X", 58: "C", 59: "V", 60: "B", 61: "N",
    62: "M", 63: ",<", 64: ".>", 65: ";:", 66: "R-Shift", 67: "L-Ctrl",
    68: "Win", 69: "Alt", 70: "Space", 71: "AltGr", 72: "Fn", 73: "R-Ctrl",
    74: "↑", 75: "↓", 76: "←", 77: "→", 98: "Insert", 99: "Delete",
    102: "PgUp", 103: "PgDn", 105: "\\|", 111: "]}",
}

LABELS_ANSI = {
    **LABELS_ISO,
    20: "6^",
    39: "[{",
    40: "]}",
    41: "\\|",
    52: ";:",
    53: "'\"",
    65: "/?",
}

WASD_IDS = {30, 43, 44, 45}
ARROW_IDS = {74, 75, 76, 77}

MODEL_NAMES = {
    0x110000000064: ("ISO pt-BR", "layout_iso_pt_br.json", LABELS_ISO),
    0x110000000061: ("ANSI US", "layout_ansi.json", LABELS_ANSI),
}


@dataclass
class KeyState:
    travel: int | None = None
    rapid: RapidTrigger | None = None
    confirmed: bool = False


class AnimatedDeviceCard(QWidget):
    """Clickable presentation card for the M68 HE boot screen."""

    activated = Signal()
    hover_changed = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(280, 280)
        self.setMaximumSize(460, 460)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAccessibleName("Abrir o M68 HE Control")
        self._tilt_x = self._tilt_y = 0.0
        self._target_tilt_x = self._target_tilt_y = 0.0
        self._shine = self._target_shine = 0.0
        self._shine_x = -0.5
        self._shine_hovered = False
        self._shine_animation = QVariantAnimation(self)
        self._shine_animation.setDuration(650)
        self._shine_animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._shine_animation.valueChanged.connect(self._set_shine_position)
        self._shine_animation.finished.connect(self._finish_shine_sweep)
        self._tilt_timer = QTimer(self)
        self._tilt_timer.setInterval(16)
        self._tilt_timer.timeout.connect(self._advance_tilt)

        self._art = QPixmap()
        try:
            image_data = resources.files("m68he").joinpath("assets/m68he.png").read_bytes()
            full_art = QPixmap()
            if full_art.loadFromData(image_data, "PNG"):
                visible_bounds = QRegion(full_art.mask()).boundingRect()
                self._art = full_art.copy(visible_bounds) if not visible_bounds.isEmpty() else full_art
        except (FileNotFoundError, OSError):
            pass

    def sizeHint(self) -> QSize:  # type: ignore[override]
        return QSize(420, 420)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.activated.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event) -> None:
        position = event.position()
        x = max(-1.0, min(1.0, 2.0 * position.x() / max(1, self.width()) - 1.0))
        y = max(-1.0, min(1.0, 2.0 * position.y() / max(1, self.height()) - 1.0))
        self._target_tilt_x = -y * 0.27
        self._target_tilt_y = x * 0.27
        if not self._tilt_timer.isActive():
            self._tilt_timer.start()
        super().mouseMoveEvent(event)

    def _advance_tilt(self) -> None:
        self._tilt_x += (self._target_tilt_x - self._tilt_x) * 0.18
        self._tilt_y += (self._target_tilt_y - self._tilt_y) * 0.18
        self._shine += (self._target_shine - self._shine) * 0.14
        if (abs(self._tilt_x - self._target_tilt_x) < 0.0002
                and abs(self._tilt_y - self._target_tilt_y) < 0.0002
                and abs(self._shine - self._target_shine) < 0.001):
            self._tilt_x = self._target_tilt_x
            self._tilt_y = self._target_tilt_y
            self._shine = self._target_shine
            self._tilt_timer.stop()
        self.update()

    def _set_shine_position(self, value: object) -> None:
        self._shine_x = float(value)
        self.update()

    def _sweep_shine_to(self, position: float) -> None:
        self._shine_animation.stop()
        self._shine_animation.setStartValue(self._shine_x)
        self._shine_animation.setEndValue(position)
        self._shine_animation.start()

    def _finish_shine_sweep(self) -> None:
        if not self._shine_hovered:
            self._target_shine = 0.0
            self._tilt_timer.start()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._shine_hovered = True
        self._target_shine = 1.0
        self._tilt_timer.start()
        self._sweep_shine_to(1.5)
        self.hover_changed.emit(True)

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._shine_hovered = False
        self._target_tilt_x = self._target_tilt_y = 0.0
        self._tilt_timer.start()
        self._sweep_shine_to(-0.5)
        self.hover_changed.emit(False)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        bounds = QRectF(self.rect()).adjusted(10, 16, -10, -10)
        card = bounds
        radius = 24.0

        if self._tilt_x or self._tilt_y:
            center = card.center()
            distance = max(card.width(), card.height()) * 4.0
            cx, sx = math.cos(self._tilt_x), math.sin(self._tilt_x)
            cy, sy = math.cos(self._tilt_y), math.sin(self._tilt_y)
            corners = [card.topLeft(), card.topRight(), card.bottomRight(), card.bottomLeft()]
            projected = []
            for point in corners:
                x, y = point.x() - center.x(), point.y() - center.y()
                rotated_x, depth = x * cy, -x * sy
                rotated_y = y * cx - depth * sx
                depth = y * sx + depth * cx
                perspective = distance / (distance - depth)
                projected.append(QPointF(center.x() + rotated_x * perspective,
                                         center.y() + rotated_y * perspective))
            transform = QTransform()
            if QTransform.quadToQuad(QPolygonF(corners), QPolygonF(projected), transform):
                painter.setTransform(transform)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#030303"))
        painter.drawRoundedRect(card, radius, radius)
        painter.setPen(QPen(QColor(255, 255, 255, 24), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

        if not self._art.isNull():
            content = card.adjusted(28, 28, -28, -28)
            size = self._art.size()
            image_area = QSize(
                round(content.width() * 0.88),
                round(content.height() * 0.72),
            )
            size.scale(image_area, Qt.AspectRatioMode.KeepAspectRatio)
            target = QRectF(
                content.center().x() - size.width() / 2,
                content.center().y() - size.height() / 2,
                size.width(),
                size.height(),
            )
            painter.drawPixmap(target, self._art, QRectF(self._art.rect()))

        if self._shine > 0.001:
            painter.save()
            clip = QPainterPath()
            clip.addRoundedRect(card, radius, radius)
            painter.setClipPath(clip)
            start = card.left() + card.width() * (self._shine_x - 0.45)
            end = card.left() + card.width() * (self._shine_x + 0.35)
            light = QLinearGradient(start, card.bottom(), end, card.top())
            light.setColorAt(0.0, QColor(255, 255, 255, 0))
            light.setColorAt(0.38, QColor(255, 255, 255, round(8 * self._shine)))
            light.setColorAt(0.52, QColor(255, 255, 255, round(34 * self._shine)))
            light.setColorAt(0.68, QColor(255, 255, 255, round(8 * self._shine)))
            light.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(card, light)
            painter.restore()

        painter.end()


def format_mm_compact(hundredths: int) -> str:
    value = f"{hundredths / 100:.2f}".rstrip("0").rstrip(".")
    return value


def repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def load_app_icon() -> QIcon:
    try:
        png_bytes = resources.files("m68he").joinpath("assets/m68he-control.png").read_bytes()
        pixmap = QPixmap()
        if pixmap.loadFromData(png_bytes, "PNG"):
            return QIcon(pixmap)
    except (FileNotFoundError, OSError):
        pass
    return QIcon()


def make_m68_logo_pixmap(color: str = "#0A0A0A", height: int = 24) -> QPixmap:
    """Render the exact Figma M68 Control split-geometric M monogram at 2x DPI."""
    width = max(16, round(height * (152.0 / 144.0)))
    pm = QPixmap(width * 2, height * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale((width * 2.0) / 152.0, (height * 2.0) / 144.0)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))

    # Left pole (exact coordinates from Figma node 14:6858)
    left = QPainterPath()
    left.moveTo(5, 0)
    left.lineTo(28, 0)
    left.cubicTo(30, 0, 31.67, 1, 33, 3)
    left.lineTo(72, 58)
    left.cubicTo(72.67, 59.33, 73, 60.67, 73, 62)
    left.lineTo(73, 108)
    left.cubicTo(73, 110.67, 72, 110.67, 70, 108)
    left.lineTo(34, 59)
    left.lineTo(34, 139)
    left.cubicTo(34, 142.33, 32.33, 144, 29, 144)
    left.lineTo(5, 144)
    left.cubicTo(1.67, 144, 0, 142.33, 0, 139)
    left.lineTo(0, 5)
    left.cubicTo(0, 1.67, 1.67, 0, 5, 0)
    left.closeSubpath()
    p.drawPath(left)

    # Right pole (exact coordinates from Figma node 14:6859)
    right = QPainterPath()
    right.moveTo(147, 0)
    right.lineTo(124, 0)
    right.cubicTo(122, 0, 120.33, 1, 119, 3)
    right.lineTo(80, 58)
    right.cubicTo(79.33, 59.33, 79, 60.67, 79, 62)
    right.lineTo(79, 108)
    right.cubicTo(79, 110.67, 80, 110.67, 82, 108)
    right.lineTo(118, 59)
    right.lineTo(118, 139)
    right.cubicTo(118, 142.33, 119.67, 144, 123, 144)
    right.lineTo(147, 144)
    right.cubicTo(150.33, 144, 152, 142.33, 152, 139)
    right.lineTo(152, 5)
    right.cubicTo(152, 1.67, 150.33, 0, 147, 0)
    right.closeSubpath()
    p.drawPath(right)

    p.end()
    pm.setDevicePixelRatio(2.0)
    return pm


def make_vector_icon(kind: str, color: str = "#cbd5e1", size: int = 16) -> QIcon:
    """Render minimalist monochrome vector icons via QPainter."""
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2.0, 2.0)
    pen = QPen(QColor(color), 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if kind == "rgb":
        p.drawEllipse(QRectF(2.2, 2.2, 11.6, 11.6))
        p.setBrush(QColor(color))
        for cx, cy in ((6.0, 6.2), (10.0, 6.2), (6.0, 10.0), (10.2, 9.6)):
            p.drawEllipse(QPointF(cx, cy), 1.0, 1.0)
    elif kind == "mural":
        p.drawRoundedRect(QRectF(2.2, 2.6, 11.6, 10.8), 2.0, 2.0)
        p.drawPolyline([QPointF(3.2, 11.4), QPointF(6.5, 7.6), QPointF(9.0, 10.0), QPointF(11.2, 8.2), QPointF(13.0, 11.4)])
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(10.8, 5.4), 1.0, 1.0)
    elif kind == "basic":
        p.drawLine(QPointF(2.5, 5.0), QPointF(13.0, 5.0))
        p.drawPolyline([QPointF(10.5, 2.8), QPointF(13.2, 5.0), QPointF(10.5, 7.2)])
        p.drawLine(QPointF(13.5, 11.0), QPointF(3.0, 11.0))
        p.drawPolyline([QPointF(5.5, 8.8), QPointF(2.8, 11.0), QPointF(5.5, 13.2)])
    elif kind == "advanced":
        p.drawLine(QPointF(2.5, 5.0), QPointF(13.5, 5.0))
        p.drawLine(QPointF(2.5, 11.0), QPointF(13.5, 11.0))
        p.setBrush(QColor("#0a0e18"))
        p.drawEllipse(QPointF(6.0, 5.0), 2.1, 2.1)
        p.drawEllipse(QPointF(10.5, 11.0), 2.1, 2.1)
    elif kind == "macro":
        for x, y in ((3.2, 3.2), (9.6, 3.2), (3.2, 9.6), (9.6, 9.6)):
            p.drawRoundedRect(QRectF(x, y, 3.2, 3.2), 1.1, 1.1)
        p.drawRect(QRectF(6.4, 6.4, 3.2, 3.2))
    elif kind == "parameters":
        p.drawEllipse(QPointF(8.0, 8.0), 2.6, 2.6)
        p.drawEllipse(QPointF(8.0, 8.0), 5.6, 5.6)
        for dx, dy in ((0, -6.8), (0, 6.8), (-6.8, 0), (6.8, 0)):
            p.drawLine(QPointF(8.0 + dx * 0.82, 8.0 + dy * 0.82), QPointF(8.0 + dx, 8.0 + dy))
    elif kind == "functions":
        p.drawRoundedRect(QRectF(2.0, 4.4, 12.0, 7.2), 3.6, 3.6)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(10.4, 8.0), 2.0, 2.0)
    elif kind == "device_info":
        p.drawRoundedRect(QRectF(2.2, 2.6, 11.6, 8.2), 1.6, 1.6)
        p.drawLine(QPointF(5.4, 13.4), QPointF(10.6, 13.4))
        p.drawLine(QPointF(8.0, 10.8), QPointF(8.0, 13.4))
    elif kind == "profiles":
        path = QPainterPath()
        path.moveTo(2.2, 4.2)
        path.lineTo(6.4, 4.2)
        path.lineTo(7.8, 5.8)
        path.lineTo(13.8, 5.8)
        path.lineTo(13.8, 12.6)
        path.lineTo(2.2, 12.6)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "monitor":
        p.drawRoundedRect(QRectF(2.0, 2.6, 12.0, 10.8), 2.0, 2.0)
        p.drawPolyline([QPointF(4.6, 6.2), QPointF(6.8, 8.0), QPointF(4.6, 9.8)])
        p.drawLine(QPointF(8.4, 9.8), QPointF(11.4, 9.8))
    elif kind == "refresh":
        p.drawArc(QRectF(2.8, 2.8, 10.4, 10.4), 35 * 16, 285 * 16)
        p.drawPolyline([QPointF(11.2, 2.6), QPointF(13.0, 4.8), QPointF(10.4, 5.6)])
    elif kind == "usb":
        p.drawRoundedRect(QRectF(5.5, 2.2, 5.0, 4.2), 1.0, 1.0)
        p.drawLine(QPointF(8.0, 6.4), QPointF(8.0, 13.6))
        p.drawLine(QPointF(5.4, 11.2), QPointF(10.6, 11.2))
    elif kind == "themes":
        p.drawRoundedRect(QRectF(2.2, 2.2, 11.6, 11.6), 3.0, 3.0)
        p.drawLine(QPointF(6.2, 2.2), QPointF(6.2, 13.8))
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(10.2, 6.0), 1.5, 1.5)
        p.drawEllipse(QPointF(10.2, 10.2), 1.2, 1.2)
    elif kind == "nav-back":
        p.drawLine(QPointF(12.6, 8.0), QPointF(3.8, 8.0))
        p.drawPolyline([QPointF(7.4, 4.4), QPointF(3.8, 8.0), QPointF(7.4, 11.6)])
    elif kind == "nav-forward":
        p.drawLine(QPointF(3.4, 8.0), QPointF(12.2, 8.0))
        p.drawPolyline([QPointF(8.6, 4.4), QPointF(12.2, 8.0), QPointF(8.6, 11.6)])
    elif kind == "sidebar-toggle":
        p.drawRoundedRect(QRectF(2.2, 3.0, 11.6, 10.0), 2.2, 2.2)
        p.drawLine(QPointF(6.4, 3.0), QPointF(6.4, 13.0))
    elif kind == "win-min":
        p.drawLine(QPointF(4.2, 10.2), QPointF(11.8, 10.2))
    elif kind == "win-max":
        p.drawRoundedRect(QRectF(4.2, 4.2, 7.6, 7.6), 1.0, 1.0)
    elif kind == "win-restore":
        p.drawRoundedRect(QRectF(3.6, 5.6, 6.6, 6.6), 0.9, 0.9)
        path = QPainterPath()
        path.moveTo(5.8, 5.6)
        path.lineTo(5.8, 3.8)
        path.lineTo(12.2, 3.8)
        path.lineTo(12.2, 10.2)
        path.lineTo(10.2, 10.2)
        p.drawPath(path)
    elif kind == "welcome":
        p.drawPolyline([QPointF(2.4, 8.2), QPointF(8.0, 2.8), QPointF(13.6, 8.2)])
        p.drawPolyline([QPointF(4.2, 7.2), QPointF(4.2, 13.4), QPointF(11.8, 13.4), QPointF(11.8, 7.2)])
    elif kind == "win-close":
        p.drawLine(QPointF(4.4, 4.4), QPointF(11.6, 11.6))
        p.drawLine(QPointF(11.6, 4.4), QPointF(4.4, 11.6))
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


def panel(title: str, description: str = "", badge: tuple[str, str] | None = None) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setProperty("role", "panel")
    frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    box = QVBoxLayout(frame)
    box.setContentsMargins(14, 12, 14, 12)
    box.setSpacing(8)

    header = QHBoxLayout()
    header.setContentsMargins(0, 0, 0, 0)
    header.setSpacing(6)
    heading = QLabel(title)
    heading.setProperty("role", "panel-title")
    heading.setWordWrap(True)
    header.addWidget(heading, 1)
    if badge:
        badge_text, badge_role = badge
        pill = QLabel(badge_text)
        pill.setProperty("role", badge_role)
        pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        header.addWidget(pill, 0, Qt.AlignmentFlag.AlignTop)
        frame._badge_label = pill  # type: ignore[attr-defined]
    box.addLayout(header)

    if description:
        caption = QLabel(description)
        caption.setWordWrap(True)
        caption.setProperty("role", "muted")
        box.addWidget(caption)
        frame._desc_label = caption  # type: ignore[attr-defined]
    return frame, box


def page(title: str) -> tuple[QWidget, QVBoxLayout]:
    from .profile_background import ProfileBackgroundPage
    widget = ProfileBackgroundPage()
    box = QVBoxLayout(widget)
    box.setContentsMargins(TOKENS.space_4, TOKENS.space_2, TOKENS.space_4, TOKENS.space_4)
    box.setSpacing(TOKENS.space_3)
    heading = QLabel(title)
    heading.setProperty("role", "page-title")
    box.addWidget(heading)
    widget._page_title_label = heading  # type: ignore[attr-defined]
    return widget, box


def _lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    u = max(0.0, min(1.0, float(t)))
    return QColor(
        round(c1.red() + (c2.red() - c1.red()) * u),
        round(c1.green() + (c2.green() - c1.green()) * u),
        round(c1.blue() + (c2.blue() - c1.blue()) * u),
        round(c1.alpha() + (c2.alpha() - c1.alpha()) * u),
    )


class ToggleSwitch(QAbstractButton):
    """Sleek animated pill toggle switch adapting smoothly to active ThemeSpec."""

    def __init__(
        self,
        checked: bool = False,
        parent: QWidget | None = None,
        theme: ThemeSpec = OBSIDIAN_THEME,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._progress = 1.0 if checked else 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(motion_duration(TOKENS.motion_fast))
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_value)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(46, 26)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _on_anim_value(self, value: object) -> None:
        self._progress = float(value)
        self.update()

    def _animate_to(self, target: float) -> None:
        if not self.isVisible() or prefers_reduced_motion():
            self._anim.stop()
            self._progress = target
            self.update()
            return
        if abs(self._progress - target) < 0.001 and self._anim.state() != QVariantAnimation.State.Running:
            self._progress = target
            self.update()
            return
        self._anim.stop()
        self._anim.setStartValue(self._progress)
        self._anim.setEndValue(target)
        self._anim.start()

    def checkStateSet(self) -> None:
        super().checkStateSet()
        self._animate_to(1.0 if self.isChecked() else 0.0)

    def nextCheckState(self) -> None:
        super().nextCheckState()
        self._animate_to(1.0 if self.isChecked() else 0.0)

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(46, 26)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        radius = rect.height() / 2.0
        t = self._theme
        u = self._progress

        if not self.isEnabled():
            track_color = QColor(t.toggle_disabled_track)
            border_color = QColor(t.toggle_disabled_border)
            thumb_color = QColor(t.toggle_disabled_thumb)
        else:
            track_color = _lerp_color(QColor(t.toggle_off_track), QColor(t.toggle_on_track), u)
            border_color = _lerp_color(QColor(t.toggle_off_border), QColor(t.toggle_on_border), u)
            thumb_color = _lerp_color(QColor(t.toggle_off_thumb), QColor(t.toggle_thumb), u)

        if self.hasFocus() and self.isEnabled():
            border_color = QColor(t.toggle_focus_border)

        p.setPen(QPen(border_color, 1.1))
        p.setBrush(track_color)
        p.drawRoundedRect(rect, radius, radius)

        knob_d = rect.height() - 6.0
        left_x = rect.left() + 3.0
        right_x = rect.right() - knob_d - 3.0
        knob_x = left_x + (right_x - left_x) * u
        knob_y = rect.top() + 3.0

        # Subtle depth shadow under thumb
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 38))
        p.drawEllipse(QRectF(knob_x, knob_y + 1.0, knob_d, knob_d))

        p.setBrush(thumb_color)
        p.drawEllipse(QRectF(knob_x, knob_y, knob_d, knob_d))
        p.end()


class _BootDiveOverlay(QWidget):
    """Fade and recede the welcome content while the background stays live."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._image = QPixmap()
        self._source = QRectF()
        self._progress = 0.0
        self.hide()

    def begin(self, content: QWidget) -> None:
        self._image = content.grab()
        pos = content.mapTo(self.parentWidget(), QPoint(0, 0))
        self._source = QRectF(pos.x(), pos.y(), content.width(), content.height())
        self._progress = 0.0
        self.setGeometry(self.parentWidget().rect())
        content.hide()
        self.show()
        self.raise_()
        self.update()

    def set_progress(self, progress: float) -> None:
        self._progress = max(0.0, min(1.0, progress))
        self.update()

    def paintEvent(self, _event) -> None:
        if self._image.isNull():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(max(0.0, 1.0 - self._progress * 2.5))
        scale = 1.0 - 0.22 * self._progress
        center = self._source.center() + QPointF(0, -35 * self._progress)
        target = QRectF(0, 0, self._source.width() * scale, self._source.height() * scale)
        target.moveCenter(center)
        p.drawPixmap(target, self._image, QRectF(self._image.rect()))
        p.end()


class _WorkbenchAssemblyOverlay(QWidget):
    """Reveal the workbench in quick, independently moving sections."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._image = QPixmap()
        self._parts: list[tuple[QRectF, float]] = []
        self._progress = 0.0
        self._background = QColor("#06070a")
        self.hide()

    def begin(self, shell: QWidget, sidebar: QWidget, stage: QWidget,
              content: QWidget, color: str) -> None:
        self._image = shell.grab()
        self._background = QColor(color)
        self._progress = 0.0
        width, height = shell.width(), shell.height()
        side = sidebar.width() if sidebar.isVisible() else 0
        top = sidebar.mapTo(shell, QPoint(0, 0)).y() if side else 0
        stage_y = stage.mapTo(shell, QPoint(0, 0)).y()
        content_y = content.mapTo(shell, QPoint(0, 0)).y()
        top = max(0, min(height, top))
        stage_y = max(top, min(height, stage_y))
        content_y = max(stage_y, min(height, content_y))
        self._parts = []
        def add(x: int, y: int, w: int, h: int, delay: float) -> None:
            if w > 0 and h > 0:
                self._parts.append((QRectF(x, y, w, h), delay))
        add(0, 0, width, top, 0.0)
        add(0, top, side, height-top, 0.05)
        add(side, top, width-side, stage_y-top, 0.10)
        add(side, stage_y, width-side, content_y-stage_y, 0.18)
        remaining = height-content_y
        header_height = min(100, remaining//3)
        add(side, content_y, width-side, header_height, 0.28)
        available_width = width-side
        for index in range(3):
            start = available_width*index//3
            end = available_width*(index+1)//3
            add(side+start, content_y+header_height, end-start,
                remaining-header_height, 0.34+index*0.07)
        self.setGeometry(shell.geometry())
        self.show()
        self.raise_()
        self.update()

    def set_progress(self, value: object) -> None:
        self._progress = float(value)
        self.update()

    def clear(self) -> None:
        self.hide()
        self._image = QPixmap()
        self._parts.clear()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), self._background)
        ratio = self._image.devicePixelRatio()
        for rect, delay in self._parts:
            t = max(0.0, min(1.0, (self._progress-delay)/0.48))
            eased = 1.0-(1.0-t)**3
            if eased <= 0:
                continue
            p.save()
            p.setOpacity(eased)
            target = rect.translated(0, 12*(1-eased))
            source = QRectF(rect.x()*ratio, rect.y()*ratio, rect.width()*ratio, rect.height()*ratio)
            p.drawPixmap(target, self._image, source)
            p.restore()
        p.end()


class _PageTransitionOverlay(QWidget):
    """Lightweight crossfade + translate overlay for AnimatedStackedWidget."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, False)
        self._old_pix: QPixmap | None = None
        self._new_pix: QPixmap | None = None
        self._progress: float = 0.0
        self._direction: int = 0  # 0 = vertical tab switch, -1 = back, +1 = forward
        self._bg_color = QColor("#0d121d")
        self.hide()

    def set_bg_color(self, color: str) -> None:
        self._bg_color = QColor(color)

    def start_frames(self, old_pix: QPixmap, new_pix: QPixmap, direction: int = 0) -> None:
        self._old_pix = old_pix
        self._new_pix = new_pix
        self._direction = direction
        self._progress = 0.0
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.update()

    def set_progress(self, progress: float) -> None:
        self._progress = max(0.0, min(1.0, float(progress)))
        self.update()

    def clear_frames(self) -> None:
        self._old_pix = None
        self._new_pix = None
        self.hide()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), self._bg_color)
        t = self._progress

        # Outgoing page: crisp fade out + subtle translate away
        if self._old_pix is not None and not self._old_pix.isNull() and t < 0.38:
            out_u = t / 0.38
            out_eased = out_u * out_u
            out_alpha = max(0.0, 1.0 - out_eased)
            if self._direction != 0:
                dx = -20.0 * self._direction * out_eased
                dy = 0.0
            else:
                dx = 0.0
                dy = -10.0 * out_eased
            p.save()
            p.setOpacity(out_alpha)
            p.translate(dx, dy)
            p.drawPixmap(0, 0, self._old_pix)
            p.restore()

        # Incoming page: smooth fade in + translate into place right as outgoing clears
        if self._new_pix is not None and not self._new_pix.isNull() and t > 0.28:
            in_u = max(0.0, min(1.0, (t - 0.28) / 0.72))
            in_eased = 1.0 - (1.0 - in_u) ** 3
            if self._direction != 0:
                dx = 26.0 * self._direction * (1.0 - in_eased)
                dy = 0.0
            else:
                dx = 0.0
                dy = 16.0 * (1.0 - in_eased)
            p.save()
            p.setOpacity(in_eased)
            p.translate(dx, dy)
            p.drawPixmap(0, 0, self._new_pix)
            p.restore()

        p.end()


class AnimatedStackedWidget(QStackedWidget):
    """QStackedWidget with fade-out + fade-in + translate transitions on page changes."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._overlay = _PageTransitionOverlay(self)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(motion_duration(TOKENS.motion_medium))
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.Linear)
        self._anim.valueChanged.connect(self._on_step)
        self._anim.finished.connect(self._on_finished)

    def set_theme(self, theme: ThemeSpec) -> None:
        self._overlay.set_bg_color(theme.canvas_bg)

    def _on_step(self, value: object) -> None:
        self._overlay.set_progress(float(value))

    def _on_finished(self) -> None:
        self._overlay.clear_frames()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._overlay.isVisible():
            self._overlay.setGeometry(self.rect())

    def transition_to(self, widget: QWidget, direction: int = 0, animate: bool = True) -> None:
        current = self.currentWidget()
        if current is widget:
            return
        if (
            not animate
            or prefers_reduced_motion()
            or current is None
            or not self.isVisible()
            or self.width() <= 10
            or self.height() <= 10
        ):
            self._anim.stop()
            self._overlay.clear_frames()
            self.setCurrentWidget(widget)
            return

        if self._anim.state() == QVariantAnimation.State.Running and self._overlay.isVisible():
            old_pix = self._overlay.grab()
            self._anim.stop()
        else:
            old_pix = current.grab()

        self._overlay.hide()
        self.setCurrentWidget(widget)
        widget.resize(self.size())
        if widget.layout() is not None:
            widget.layout().activate()
        new_pix = widget.grab()

        self._overlay.start_frames(old_pix, new_pix, direction=direction)
        self._anim.start()


class CustomTitleBar(QFrame):
    """Frameless custom window header with history arrows, sidebar toggle, app menus, and window buttons."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self._window = window
        self._theme = OBSIDIAN_THEME
        self._drag_pos: QPoint | None = None
        self.setObjectName("window-titlebar")
        self.setFixedHeight(38)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 4, 0)
        lay.setSpacing(2)

        # Left: Navigation history (← →) + Sidebar toggle ([|])
        self.back_btn = QPushButton()
        self.back_btn.setProperty("role", "titlebar-icon")
        self.back_btn.setFixedSize(28, 26)
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.setToolTip("Voltar (Alt+←)")
        self.back_btn.setEnabled(False)
        lay.addWidget(self.back_btn)

        self.forward_btn = QPushButton()
        self.forward_btn.setProperty("role", "titlebar-icon")
        self.forward_btn.setFixedSize(28, 26)
        self.forward_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.forward_btn.setToolTip("Avançar (Alt+→)")
        self.forward_btn.setEnabled(False)
        lay.addWidget(self.forward_btn)

        self.sidebar_btn = QPushButton()
        self.sidebar_btn.setProperty("role", "titlebar-icon")
        self.sidebar_btn.setFixedSize(28, 26)
        self.sidebar_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_btn.setToolTip("Alternar barra lateral (Ctrl+B)")
        lay.addWidget(self.sidebar_btn)

        lay.addSpacing(4)

        # Own menu buttons: Arquivo · Editar · Exibir · Ajuda
        self.menu_buttons: list[QPushButton] = []
        self.file_menu = QMenu(self)
        self.edit_menu = QMenu(self)
        self.view_menu = QMenu(self)
        self.help_menu = QMenu(self)

        for label, menu in (
            ("Arquivo", self.file_menu),
            ("Editar", self.edit_menu),
            ("Exibir", self.view_menu),
            ("Ajuda", self.help_menu),
        ):
            btn = QPushButton(label)
            btn.setProperty("role", "titlebar-menu")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMenu(menu)
            lay.addWidget(btn)
            self.menu_buttons.append(btn)

        # Draggable stretch region
        lay.addStretch(1)

        # Right: Minimize · Maximize/Restore · Close
        self.min_btn = QPushButton()
        self.min_btn.setProperty("role", "titlebar-win")
        self.min_btn.setFixedSize(38, 30)
        self.min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.min_btn.setToolTip("Minimizar")
        self.min_btn.clicked.connect(window.showMinimized)
        lay.addWidget(self.min_btn)

        self.max_btn = QPushButton()
        self.max_btn.setProperty("role", "titlebar-win")
        self.max_btn.setFixedSize(38, 30)
        self.max_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.max_btn.setToolTip("Maximizar")
        self.max_btn.clicked.connect(window._toggle_maximize)
        lay.addWidget(self.max_btn)

        self.close_btn = QPushButton()
        self.close_btn.setProperty("role", "titlebar-close")
        self.close_btn.setFixedSize(38, 30)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setToolTip("Fechar")
        self.close_btn.clicked.connect(window.close)
        self.close_btn.installEventFilter(self)
        lay.addWidget(self.close_btn)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.close_btn:
            if event.type() == QEvent.Type.Enter:
                self.close_btn.setIcon(make_vector_icon("win-close", "#FFFFFF", 13))
            elif event.type() == QEvent.Type.Leave:
                self.close_btn.setIcon(make_vector_icon("win-close", self._theme.text_primary, 13))
        return super().eventFilter(watched, event)

    def set_navigation_visible(self, visible: bool) -> None:
        for widget in (self.back_btn, self.forward_btn, self.sidebar_btn, *self.menu_buttons):
            widget.setVisible(visible)

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.refresh_icons()

    def refresh_icons(self) -> None:
        muted = self._theme.text_muted
        active = self._theme.text_primary
        self.back_btn.setIcon(make_vector_icon("nav-back", active if self.back_btn.isEnabled() else muted, 14))
        self.back_btn.setIconSize(QSize(14, 14))
        self.forward_btn.setIcon(make_vector_icon("nav-forward", active if self.forward_btn.isEnabled() else muted, 14))
        self.forward_btn.setIconSize(QSize(14, 14))
        self.sidebar_btn.setIcon(make_vector_icon("sidebar-toggle", active, 15))
        self.sidebar_btn.setIconSize(QSize(15, 15))

        self.min_btn.setIcon(make_vector_icon("win-min", active, 13))
        self.min_btn.setIconSize(QSize(13, 13))
        max_kind = "win-restore" if self._window.isMaximized() else "win-max"
        self.max_btn.setIcon(make_vector_icon(max_kind, active, 13))
        self.max_btn.setIconSize(QSize(13, 13))
        self.max_btn.setToolTip("Restaurar" if self._window.isMaximized() else "Maximizar")
        self.close_btn.setIcon(make_vector_icon("win-close", active, 13))
        self.close_btn.setIconSize(QSize(13, 13))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None and handle.startSystemMove():
                event.accept()
                return
            self._drag_pos = event.globalPosition().toPoint() - self._window.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            if self._window.isMaximized():
                self._window.showNormal()
            self._window.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._window._toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class ThemeMockupPreview(QWidget):
    """Custom QPainter miniature UI preview card for the Themes page."""

    clicked = Signal()

    def __init__(self, theme: ThemeSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.setFixedHeight(148)
        self.setMinimumWidth(240)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        t = self.theme

        outer = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
        p.setPen(QPen(QColor(t.border_color), 1.0))
        p.setBrush(QColor(t.canvas_bg))
        p.drawRoundedRect(outer, 10.0, 10.0)

        # Mini sidebar
        side_w = w * 0.26
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.surface_bg))
        p.drawRoundedRect(QRectF(2.0, 2.0, side_w, h - 4.0), 9.0, 9.0)
        p.drawRect(QRectF(side_w - 6.0, 2.0, 8.0, h - 4.0))

        # Mini sidebar active item pill + nav rows
        p.setBrush(QColor(t.elevated_bg))
        p.drawRoundedRect(QRectF(8.0, 28.0, side_w - 16.0, 14.0), 7.0, 7.0)
        p.setBrush(QColor(t.accent))
        p.drawEllipse(QPointF(14.0, 35.0), 2.8, 2.8)
        p.setBrush(QColor(t.text_primary))
        p.drawRoundedRect(QRectF(20.0, 33.0, side_w - 34.0, 4.0), 2.0, 2.0)

        for row_idx in range(3):
            ry = 48.0 + row_idx * 15.0
            p.setBrush(QColor(t.nav_icon_color))
            p.drawEllipse(QPointF(14.0, ry + 2.0), 2.3, 2.3)
            p.setBrush(QColor(t.text_muted))
            p.drawRoundedRect(QRectF(20.0, ry, side_w - 38.0, 3.6), 1.8, 1.8)

        # Mini device status dot
        p.setBrush(QColor(t.success))
        p.drawEllipse(QPointF(13.0, 14.0), 3.0, 3.0)
        p.setBrush(QColor(t.text_primary))
        p.drawRoundedRect(QRectF(20.0, 11.5, side_w - 34.0, 5.0), 2.5, 2.5)

        # Mini workspace: keyboard chassis
        wx = side_w + 10.0
        ww = w - wx - 10.0
        kb = QRectF(wx, 12.0, ww, 50.0)
        p.setPen(QPen(QColor(t.border_color), 0.9))
        p.setBrush(QColor(t.surface_bg))
        p.drawRoundedRect(kb, 7.0, 7.0)

        # Mini keycaps inside keyboard chassis
        cols, rows = 11, 3
        kw = (kb.width() - 14.0) / cols
        kh = (kb.height() - 12.0) / rows
        for r in range(rows):
            for c in range(cols):
                is_sel = r == 0 and c == 0
                is_wasd = (r == 1 and c == 2) or (r == 2 and c in (1, 2, 3))
                if is_sel:
                    p.setBrush(QColor(t.key_selected_top))
                    p.setPen(QPen(QColor(t.key_selected_border), 0.8))
                else:
                    p.setBrush(QColor(t.key_bg_top))
                    p.setPen(QPen(QColor(t.key_custom_border if is_wasd else t.key_border), 0.7))
                p.drawRoundedRect(
                    QRectF(kb.left() + 7.0 + c * kw + 1.0, kb.top() + 6.0 + r * kh + 1.0, kw - 2.0, kh - 2.0),
                    2.5, 2.5,
                )

        # Two mini bottom cards
        c1 = QRectF(wx, 70.0, ww * 0.56 - 4.0, h - 82.0)
        c2 = QRectF(wx + ww * 0.56 + 4.0, 70.0, ww * 0.44 - 4.0, h - 82.0)
        for card in (c1, c2):
            p.setPen(QPen(QColor(t.border_color), 0.9))
            p.setBrush(QColor(t.surface_bg))
            p.drawRoundedRect(card, 8.0, 8.0)

        # Mini pills in left card
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(6):
            px = c1.left() + 8.0 + (i % 2) * ((c1.width() - 20.0) / 2.0 + 4.0)
            py = c1.top() + 12.0 + (i // 2) * 16.0
            pw = (c1.width() - 20.0) / 2.0
            p.setBrush(QColor(t.accent if i == 3 else t.elevated_bg))
            p.drawRoundedRect(QRectF(px, py, pw, 11.0), 5.5 if t.theme_id == "ios" else 3.0, 5.5 if t.theme_id == "ios" else 3.0)

        # Mini slider + primary CTA pill in right card
        p.setBrush(QColor(t.elevated_bg))
        p.drawRoundedRect(QRectF(c2.left() + 8.0, c2.top() + 16.0, c2.width() - 16.0, 4.0), 2.0, 2.0)
        p.setBrush(QColor(t.accent))
        p.drawRoundedRect(QRectF(c2.left() + 8.0, c2.top() + 16.0, (c2.width() - 16.0) * 0.65, 4.0), 2.0, 2.0)
        p.setPen(QPen(QColor(t.accent), 1.2))
        p.setBrush(QColor(t.canvas_bg if t.shell_mode == "shadcn" else "#ffffff"))
        p.drawEllipse(QPointF(c2.left() + 8.0 + (c2.width() - 16.0) * 0.65, c2.top() + 18.0), 4.2, 4.2)

        # Mini CTA button
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.accent))
        p.drawRoundedRect(
            QRectF(c2.left() + 8.0, c2.bottom() - 20.0, c2.width() - 16.0, 12.0),
            6.0 if t.theme_id == "ios" else 4.0,
            6.0 if t.theme_id == "ios" else 4.0,
        )
        p.end()


class ColorSpectrumPicker(QWidget):
    """Interactive HSV color spectrum picker matching docs/reference/rgb.png."""

    color_changed = Signal(QColor)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._hue = 0.0  # 0..359
        self._sat = 1.0  # 0..1
        self._val = 1.0  # 0..1
        self._drag_mode: str | None = None
        self.setMinimumSize(164, 152)
        self.setMaximumWidth(220)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def color(self) -> QColor:
        return QColor.fromHsvF(self._hue / 360.0, self._sat, self._val)

    def set_color(self, color: QColor) -> None:
        if not color.isValid():
            return
        h, s, v, _ = color.getHsvF()
        if h >= 0.0:
            self._hue = h * 360.0
        self._sat = max(0.0, min(1.0, s))
        self._val = max(0.0, min(1.0, v))
        self.update()

    def _rects(self) -> tuple[QRectF, QRectF]:
        w, h = self.width(), self.height()
        sq = QRectF(8.0, 8.0, max(20.0, w - 16.0), max(20.0, h - 38.0))
        bar = QRectF(8.0, h - 22.0, max(20.0, w - 16.0), 14.0)
        return sq, bar

    def mousePressEvent(self, event) -> None:
        if not self.isEnabled() or event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        sq, bar = self._rects()
        if bar.adjusted(0, -4, 0, 4).contains(pos):
            self._drag_mode = "hue"
            self._update_from_pos(pos)
        elif sq.contains(pos):
            self._drag_mode = "sv"
            self._update_from_pos(pos)
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if not self.isEnabled() or self._drag_mode is None:
            return
        self._update_from_pos(event.position())
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_mode = None
        super().mouseReleaseEvent(event)

    def _update_from_pos(self, pos: QPointF) -> None:
        sq, bar = self._rects()
        if self._drag_mode == "hue":
            ratio = (pos.x() - bar.left()) / max(1.0, bar.width())
            self._hue = max(0.0, min(359.0, ratio * 359.0))
        elif self._drag_mode == "sv":
            self._sat = max(0.0, min(1.0, (pos.x() - sq.left()) / max(1.0, sq.width())))
            self._val = max(0.0, min(1.0, 1.0 - (pos.y() - sq.top()) / max(1.0, sq.height())))
        self.update()
        self.color_changed.emit(self.color())

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        sq, bar = self._rects()

        # Saturation horizontal gradient for current hue
        pure_hue = QColor.fromHsvF(self._hue / 360.0, 1.0, 1.0)
        grad_h = QLinearGradient(sq.left(), sq.top(), sq.right(), sq.top())
        grad_h.setColorAt(0.0, QColor("#ffffff"))
        grad_h.setColorAt(1.0, pure_hue)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad_h)
        p.drawRoundedRect(sq, 7.0, 7.0)

        # Value vertical dark overlay
        grad_v = QLinearGradient(sq.left(), sq.top(), sq.left(), sq.bottom())
        grad_v.setColorAt(0.0, QColor(0, 0, 0, 0))
        grad_v.setColorAt(1.0, QColor(0, 0, 0, 255))
        p.setBrush(grad_v)
        p.drawRoundedRect(sq, 7.0, 7.0)

        p.setPen(QPen(QColor("#28344c"), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(sq, 7.0, 7.0)

        # Hue rainbow strip below
        hue_grad = QLinearGradient(bar.left(), bar.top(), bar.right(), bar.top())
        for pos_stop, col in (
            (0.0, "#ff0000"), (0.17, "#ffff00"), (0.33, "#00ff00"),
            (0.5, "#00ffff"), (0.67, "#0000ff"), (0.83, "#ff00ff"), (1.0, "#ff0000"),
        ):
            hue_grad.setColorAt(pos_stop, QColor(col))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(hue_grad)
        p.drawRoundedRect(bar, 6.0, 6.0)

        # Picker handles
        sv_x = sq.left() + self._sat * sq.width()
        sv_y = sq.top() + (1.0 - self._val) * sq.height()
        p.setPen(QPen(QColor("#080b13"), 2.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(sv_x, sv_y), 6.0, 6.0)
        p.setPen(QPen(QColor("#ffffff"), 1.6))
        p.drawEllipse(QPointF(sv_x, sv_y), 6.0, 6.0)

        hue_x = bar.left() + (self._hue / 359.0) * bar.width()
        hue_y = bar.center().y()
        p.setPen(QPen(QColor("#080b13"), 2.2))
        p.setBrush(pure_hue)
        p.drawEllipse(QPointF(hue_x, hue_y), 6.0, 6.0)
        p.setPen(QPen(QColor("#ffffff"), 1.5))
        p.drawEllipse(QPointF(hue_x, hue_y), 6.0, 6.0)

        if not self.isEnabled():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(8, 11, 19, 130))
            p.drawRoundedRect(sq, 7.0, 7.0)
            p.drawRoundedRect(bar, 6.0, 6.0)
        p.end()


class MuralPreviewWidget(QWidget):
    """Local-only keyboard coverage preview for the Mural page (never sends HID)."""

    def __init__(self, parent: QWidget | None = None, theme: ThemeSpec = OBSIDIAN_THEME) -> None:
        super().__init__(parent)
        self._theme = theme
        self.setMinimumHeight(210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._stops: list[tuple[float, str]] = [
            (0.0, "#123b56"), (0.45, "#155e63"), (0.78, "#1d4ed8"), (1.0, "#3b1d5a"),
        ]
        self._label = "Gradiente Aurora"

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.update()

    def set_theme_stops(self, label: str, stops: list[tuple[float, str]]) -> None:
        self._label = label
        self._stops = stops
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        outer = QRectF(1, 1, w - 2, h - 2)

        grad = QLinearGradient(outer.left(), outer.top(), outer.right(), outer.bottom())
        for pos_stop, color_hex in self._stops:
            grad.setColorAt(pos_stop, QColor(color_hex))
        p.setPen(QPen(QColor("#2c3c5a"), 1.2))
        p.setBrush(grad)
        p.drawRoundedRect(outer, 12.0, 12.0)

        # Keyboard silhouette overlay + crop frame
        pad_x, pad_y = 26.0, 20.0
        kb = QRectF(pad_x, pad_y, w - pad_x * 2, h - pad_y * 2)
        p.setPen(QPen(QColor(255, 255, 255, 160), 1.4, Qt.PenStyle.SolidLine))
        p.setBrush(QColor(10, 15, 26, 155))
        p.drawRoundedRect(kb, 8.0, 8.0)

        # Subtle key grid inside silhouette
        cols, rows = 15, 5
        cw = (kb.width() - 18) / cols
        rh = (kb.height() - 18) / rows
        p.setPen(QPen(QColor(255, 255, 255, 42), 1.0))
        p.setBrush(QColor(255, 255, 255, 18))
        for r in range(rows):
            for c in range(cols):
                if r == 4 and 4 <= c <= 8:
                    continue
                p.drawRoundedRect(QRectF(kb.left() + 9 + c * cw + 1.5, kb.top() + 9 + r * rh + 1.5, cw - 3, rh - 3), 2.5, 2.5)
        p.drawRoundedRect(QRectF(kb.left() + 9 + 4 * cw + 1.5, kb.top() + 9 + 4 * rh + 1.5, cw * 5 - 3, rh - 3), 2.5, 2.5)

        # Corner handles
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#f8fafc"))
        for x in (kb.left() - 4, kb.right() - 4):
            for y in (kb.top() - 4, kb.bottom() - 4):
                p.drawRoundedRect(QRectF(x, y, 8, 8), 2.0, 2.0)

        # Explicit local preview watermark pill (sized dynamically to avoid clipping)
        font = QFont(self.font())
        font.setPointSize(8)
        font.setBold(True)
        p.setFont(font)
        badge_text = f"Prévia local ({self._label}) · sem envio HID"
        badge_w = min(outer.width() - 24.0, float(p.fontMetrics().horizontalAdvance(badge_text) + 18))
        badge_rect = QRectF(outer.left() + 12.0, outer.bottom() - 28.0, badge_w, 20.0)
        p.setBrush(QColor(8, 12, 22, 210))
        p.setPen(QPen(QColor(56, 189, 248, 150), 1.0))
        p.drawRoundedRect(badge_rect, 6.0, 6.0)
        p.setPen(QColor("#7dd3fc"))
        p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)
        p.end()


# Physical keyboard scancode / Qt.Key -> M68 HE key_id maps (Linux XKB/Wayland + Windows + fallback)
_LINUX_SCANCODE_TO_KEY_ID = {
    9: 1,     # Esc
    10: 15, 11: 16, 12: 17, 13: 18, 14: 19, 15: 20, 16: 21, 17: 22, 18: 23, 19: 24,  # 1..0
    20: 25, 21: 26, 22: 27,  # - = Backspace
    23: 28,   # Tab
    24: 29, 25: 30, 26: 31, 27: 32, 28: 33, 29: 34, 30: 35, 31: 36, 32: 37, 33: 38,  # Q..P
    34: 39, 35: 40, 36: 54,  # ´ [{ Enter
    37: 67,   # L-Ctrl
    38: 43, 39: 44, 40: 45, 41: 46, 42: 47, 43: 48, 44: 49, 45: 50, 46: 51,  # A..L
    47: 52, 48: 53, 50: 55, 51: 111,  # Ç ~^ L-Shift ]}
    52: 56, 53: 57, 54: 58, 55: 59, 56: 60, 57: 61, 58: 62,  # Z..M
    59: 63, 60: 64, 61: 65, 62: 66,  # , . ; R-Shift
    64: 69, 65: 70, 66: 42,  # Alt Space Caps
    94: 105,  # \| (ISO left of Z)
    105: 73, 108: 71,  # R-Ctrl AltGr
    111: 74, 112: 102, 113: 76, 114: 77, 116: 75, 117: 103, 118: 98, 119: 99,  # Arrows + Nav
    133: 68,  # Win / Super
}

_WIN_SCANCODE_TO_KEY_ID = {
    0x01: 1,
    0x02: 15, 0x03: 16, 0x04: 17, 0x05: 18, 0x06: 19, 0x07: 20, 0x08: 21, 0x09: 22, 0x0A: 23, 0x0B: 24,
    0x0C: 25, 0x0D: 26, 0x0E: 27,
    0x0F: 28,
    0x10: 29, 0x11: 30, 0x12: 31, 0x13: 32, 0x14: 33, 0x15: 34, 0x16: 35, 0x17: 36, 0x18: 37, 0x19: 38,
    0x1A: 39, 0x1B: 40, 0x1C: 54,
    0x1D: 67,
    0x1E: 43, 0x1F: 44, 0x20: 45, 0x21: 46, 0x22: 47, 0x23: 48, 0x24: 49, 0x25: 50, 0x26: 51,
    0x27: 52, 0x28: 53, 0x2A: 55, 0x2B: 111,
    0x2C: 56, 0x2D: 57, 0x2E: 58, 0x2F: 59, 0x30: 60, 0x31: 61, 0x32: 62,
    0x33: 63, 0x34: 64, 0x35: 65, 0x36: 66,
    0x38: 69, 0x39: 70, 0x3A: 42,
    0x56: 105,
    0x11D: 73, 0x138: 71, 0x15B: 68,
    0x148: 74, 0x150: 75, 0x14B: 76, 0x14D: 77,
    0x152: 98, 0x153: 99, 0x149: 102, 0x151: 103,
}

_QT_KEY_TO_KEY_ID = {
    Qt.Key.Key_Escape: 1,
    Qt.Key.Key_1: 15, Qt.Key.Key_Exclam: 15,
    Qt.Key.Key_2: 16, Qt.Key.Key_At: 16,
    Qt.Key.Key_3: 17, Qt.Key.Key_NumberSign: 17,
    Qt.Key.Key_4: 18, Qt.Key.Key_Dollar: 18,
    Qt.Key.Key_5: 19, Qt.Key.Key_Percent: 19,
    Qt.Key.Key_6: 20, Qt.Key.Key_diaeresis: 20, Qt.Key.Key_Dead_Diaeresis: 20,
    Qt.Key.Key_7: 21, Qt.Key.Key_Ampersand: 21,
    Qt.Key.Key_8: 22, Qt.Key.Key_Asterisk: 22,
    Qt.Key.Key_9: 23, Qt.Key.Key_ParenLeft: 23,
    Qt.Key.Key_0: 24, Qt.Key.Key_ParenRight: 24,
    Qt.Key.Key_Minus: 25, Qt.Key.Key_Underscore: 25,
    Qt.Key.Key_Equal: 26, Qt.Key.Key_Plus: 26,
    Qt.Key.Key_Backspace: 27,
    Qt.Key.Key_Tab: 28, Qt.Key.Key_Backtab: 28,
    Qt.Key.Key_Q: 29, Qt.Key.Key_W: 30, Qt.Key.Key_E: 31, Qt.Key.Key_R: 32, Qt.Key.Key_T: 33,
    Qt.Key.Key_Y: 34, Qt.Key.Key_U: 35, Qt.Key.Key_I: 36, Qt.Key.Key_O: 37, Qt.Key.Key_P: 38,
    Qt.Key.Key_acute: 39, Qt.Key.Key_Dead_Acute: 39, Qt.Key.Key_Dead_Grave: 39,
    Qt.Key.Key_BracketLeft: 40, Qt.Key.Key_BraceLeft: 40,
    Qt.Key.Key_CapsLock: 42,
    Qt.Key.Key_A: 43, Qt.Key.Key_S: 44, Qt.Key.Key_D: 45, Qt.Key.Key_F: 46, Qt.Key.Key_G: 47,
    Qt.Key.Key_H: 48, Qt.Key.Key_J: 49, Qt.Key.Key_K: 50, Qt.Key.Key_L: 51,
    Qt.Key.Key_Ccedilla: 52,
    Qt.Key.Key_AsciiTilde: 53, Qt.Key.Key_Dead_Tilde: 53, Qt.Key.Key_Dead_Circumflex: 53,
    Qt.Key.Key_Return: 54, Qt.Key.Key_Enter: 54,
    Qt.Key.Key_Shift: 55,
    Qt.Key.Key_Z: 56, Qt.Key.Key_X: 57, Qt.Key.Key_C: 58, Qt.Key.Key_V: 59,
    Qt.Key.Key_B: 60, Qt.Key.Key_N: 61, Qt.Key.Key_M: 62,
    Qt.Key.Key_Comma: 63, Qt.Key.Key_Less: 63,
    Qt.Key.Key_Period: 64, Qt.Key.Key_Greater: 64,
    Qt.Key.Key_Semicolon: 65, Qt.Key.Key_Colon: 65,
    Qt.Key.Key_Control: 67,
    Qt.Key.Key_Meta: 68, Qt.Key.Key_Super_L: 68,
    Qt.Key.Key_Alt: 69,
    Qt.Key.Key_Space: 70,
    Qt.Key.Key_AltGr: 71,
    Qt.Key.Key_Up: 74, Qt.Key.Key_Down: 75, Qt.Key.Key_Left: 76, Qt.Key.Key_Right: 77,
    Qt.Key.Key_Insert: 98, Qt.Key.Key_Delete: 99,
    Qt.Key.Key_PageUp: 102, Qt.Key.Key_PageDown: 103,
    Qt.Key.Key_Backslash: 105, Qt.Key.Key_Bar: 105,
    Qt.Key.Key_BracketRight: 111, Qt.Key.Key_BraceRight: 111,
}


def map_key_event_to_id(event: QKeyEvent) -> int | None:
    """Resolve a Qt physical key event to an M68 HE layout key_id."""
    sc = int(event.nativeScanCode() or 0)
    if sc:
        if sys.platform.startswith("linux") and sc in _LINUX_SCANCODE_TO_KEY_ID:
            return _LINUX_SCANCODE_TO_KEY_ID[sc]
        if sys.platform == "win32" and sc in _WIN_SCANCODE_TO_KEY_ID:
            return _WIN_SCANCODE_TO_KEY_ID[sc]
    return _QT_KEY_TO_KEY_ID.get(Qt.Key(event.key()))


def _segment_intersects_rect(p1: QPoint, p2: QPoint, rect: QRect) -> bool:
    """Return True if the closed line segment p1->p2 touches or crosses rect (Liang-Barsky)."""
    x1, y1 = float(p1.x()), float(p1.y())
    x2, y2 = float(p2.x()), float(p2.y())
    dx = x2 - x1
    dy = y2 - y1
    left = float(rect.left())
    right = float(rect.right())
    top = float(rect.top())
    bottom = float(rect.bottom())

    if dx == 0.0 and dy == 0.0:
        return left <= x1 <= right and top <= y1 <= bottom

    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, x1 - left),
        (dx, right - x1),
        (-dy, y1 - top),
        (dy, bottom - y1),
    ):
        if p == 0.0:
            if q < 0.0:
                return False
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


class _SelectionTrailOverlay(QWidget):
    """Subtle glowing pointer trail overlay for click-and-drag freehand key selection."""

    MAX_POINTS = 28

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._points: list[QPoint] = []
        self._is_light = False
        self.hide()

    def set_light_mode(self, is_light: bool) -> None:
        self._is_light = is_light
        if self.isVisible():
            self.update()

    def start_trail(self, origin: QPoint) -> None:
        self._points = [QPoint(origin)]
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.update()

    def add_point(self, point: QPoint) -> None:
        if not self._points:
            self.start_trail(point)
            return
        if (point - self._points[-1]).manhattanLength() >= 2:
            self._points.append(QPoint(point))
            if len(self._points) > self.MAX_POINTS:
                self._points = self._points[-self.MAX_POINTS :]
            self.update()

    def clear_trail(self) -> None:
        self._points.clear()
        self.hide()

    def paintEvent(self, _event) -> None:
        if len(self._points) < 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base_rgb = (23, 23, 23) if self._is_light else (255, 255, 255)
        total = len(self._points) - 1
        for idx in range(total):
            u = (idx + 1) / float(total)
            p0 = QPointF(self._points[idx])
            p1 = QPointF(self._points[idx + 1])

            halo_alpha = int((42 if self._is_light else 64) * (u ** 1.6))
            if halo_alpha > 1:
                halo_pen = QPen(
                    QColor(base_rgb[0], base_rgb[1], base_rgb[2], halo_alpha),
                    2.5 + 5.5 * u,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
                p.setPen(halo_pen)
                p.drawLine(p0, p1)

            core_alpha = int((175 if self._is_light else 220) * (u ** 1.35))
            if core_alpha > 1:
                core_pen = QPen(
                    QColor(base_rgb[0], base_rgb[1], base_rgb[2], core_alpha),
                    1.0 + 2.0 * u,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
                p.setPen(core_pen)
                p.drawLine(p0, p1)

        tip = QPointF(self._points[-1])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(base_rgb[0], base_rgb[1], base_rgb[2], 170 if self._is_light else 210))
        p.drawEllipse(tip, 2.6, 2.6)
        p.end()


class KeyboardViewMode(str, Enum):
    """Per-screen visual and interaction behavior for KeyboardView / KeycapButton."""

    PARAMETERS = "parameters"   # Actuation depth (mm) + Rapid Trigger badges + key selection
    RGB_EFFECT = "rgb_effect"   # Global RGB effect preview (IDs 0..18); read-only lighting preview
    RGB_CUSTOM = "rgb_custom"   # Per-key custom RGB painter (ID 19); click/drag paint + draft swatch
    MURAL = "mural"             # Live Mural per-key RGB map preview; read-only lighting preview
    KEYMAP = "keymap"           # Basic Key layer remapping; layer legends + dirty cue + selection + drops
    SELECT = "select"           # Advanced Key / Macro; clean base key selection
    MONITOR = "monitor"         # Device overview / Functions / Profiles / Monitor HID; read-only live view


class KeycapButton(QPushButton):
    """Custom painted keycap whose visuals and interaction adapt strictly to its active screen mode."""

    def __init__(
        self,
        key_id: int,
        label: str,
        parent: QWidget | None = None,
        theme: ThemeSpec = OBSIDIAN_THEME,
    ) -> None:
        super().__init__(label, parent)
        self.key_id = key_id
        self.label_text = label
        self.base_label_text = label
        self.layer_override_dirty = False
        self.profile_modified = False
        self._theme = theme
        self.mode: KeyboardViewMode = KeyboardViewMode.PARAMETERS
        self.is_selected = False
        self.dim_level = 0.0
        self.live_press_level = 0.0
        self.live_held = False
        self.live_pulse = 0.0
        self.is_connected = False
        self.show_indicators = True
        self.rgb_preview_color: QColor | None = None
        self.custom_confirmed_color: QColor | None = None
        self.custom_unsaved: bool = False
        self.state = KeyState()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAcceptDrops(False)
        self._hovered = False
        self._drop_hover = False

    def set_mode(self, mode: KeyboardViewMode) -> None:
        self.mode = mode
        self.show_indicators = mode == KeyboardViewMode.PARAMETERS
        accepts_drops = mode == KeyboardViewMode.KEYMAP
        self.setAcceptDrops(accepts_drops)
        if not accepts_drops:
            self._drop_hover = False
        interactive = mode in (
            KeyboardViewMode.PARAMETERS,
            KeyboardViewMode.RGB_CUSTOM,
            KeyboardViewMode.KEYMAP,
            KeyboardViewMode.SELECT,
        )
        self.setCursor(Qt.CursorShape.PointingHandCursor if interactive else Qt.CursorShape.ArrowCursor)
        self.update()

    def dragEnterEvent(self, event) -> None:
        if self.mode == KeyboardViewMode.KEYMAP and event.mimeData().hasFormat(MIME_KEYCODE):
            self._drop_hover = True
            self.update()
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragLeaveEvent(self, event) -> None:
        self._drop_hover = False
        self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self._drop_hover = False
        self.update()
        if self.mode == KeyboardViewMode.KEYMAP and event.mimeData().hasFormat(MIME_KEYCODE):
            raw_hex = bytes(event.mimeData().data(MIME_KEYCODE)).decode("ascii", errors="ignore").strip()
            try:
                keycode = int(raw_hex, 16)
            except ValueError:
                return
            parent = self.parentWidget()
            if isinstance(parent, KeyboardView):
                parent.keycode_dropped.emit(self.key_id, keycode)
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            parent = self.parentWidget()
            if isinstance(parent, KeyboardView):
                parent._on_canvas_mouse_press(
                    self.mapToParent(event.position().toPoint()),
                    event.modifiers(),
                    self.key_id,
                )
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            parent = self.parentWidget()
            if isinstance(parent, KeyboardView):
                parent._on_canvas_mouse_move(self.mapToParent(event.position().toPoint()))
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            parent = self.parentWidget()
            if isinstance(parent, KeyboardView):
                parent._on_canvas_mouse_release(
                    self.mapToParent(event.position().toPoint()),
                    event.modifiers(),
                )
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        t = self._theme
        is_light = QColor(t.canvas_bg).lightness() > 160

        mode = self.mode
        is_lighting_mode = mode in (
            KeyboardViewMode.RGB_EFFECT,
            KeyboardViewMode.RGB_CUSTOM,
            KeyboardViewMode.MURAL,
        )
        is_parameters_mode = mode == KeyboardViewMode.PARAMETERS
        is_keymap_mode = mode == KeyboardViewMode.KEYMAP
        is_selectable_mode = mode in (
            KeyboardViewMode.PARAMETERS,
            KeyboardViewMode.KEYMAP,
            KeyboardViewMode.SELECT,
        )
        effective_selected = is_selectable_mode and self.is_selected

        # 1) Determine base appearance strictly from the active screen mode
        if is_lighting_mode:
            if self.rgb_preview_color is not None:
                glow = self.rgb_preview_color
                alpha = glow.alpha() / 255.0
                base_c = QColor(t.key_bg_top)
                top_mix = 0.48 if mode == KeyboardViewMode.RGB_CUSTOM else 0.28
                bot_mix = 0.34 if mode == KeyboardViewMode.RGB_CUSTOM else 0.20
                bg_top = QColor(
                    int(base_c.red() + (glow.red() - base_c.red()) * top_mix * alpha),
                    int(base_c.green() + (glow.green() - base_c.green()) * top_mix * alpha),
                    int(base_c.blue() + (glow.blue() - base_c.blue()) * top_mix * alpha),
                )
                bg_bot = QColor(
                    int(base_c.red() + (glow.red() - base_c.red()) * bot_mix * alpha),
                    int(base_c.green() + (glow.green() - base_c.green()) * bot_mix * alpha),
                    int(base_c.blue() + (glow.blue() - base_c.blue()) * bot_mix * alpha),
                )
                b_base = QColor(t.key_border)
                b_mix = 0.95 if mode == KeyboardViewMode.RGB_CUSTOM else 0.85
                border = QColor(
                    int(b_base.red() + (glow.red() - b_base.red()) * min(1.0, alpha * b_mix)),
                    int(b_base.green() + (glow.green() - b_base.green()) * min(1.0, alpha * b_mix)),
                    int(b_base.blue() + (glow.blue() - b_base.blue()) * min(1.0, alpha * b_mix)),
                )
                border_w = (1.65 if mode == KeyboardViewMode.RGB_CUSTOM else 1.45) if alpha > 0.08 else 1.0
                if alpha > 0.12:
                    lum = 0.299 * bg_top.red() + 0.587 * bg_top.green() + 0.114 * bg_top.blue()
                    text_col = QColor("#0A0A0A") if lum > 158 else QColor("#FFFFFF")
                else:
                    text_col = QColor(t.key_offline_text)
            else:
                bg_top = QColor(t.key_bg_top)
                bg_bot = QColor(t.key_bg_bot)
                border = QColor(t.key_border)
                border_w = 1.0
                text_col = QColor(t.key_text)
            if mode == KeyboardViewMode.RGB_CUSTOM and self._hovered:
                border = QColor(t.key_hover_border) if border_w <= 1.0 else border.lighter(120)
                border_w = max(border_w, 1.6)
        elif is_keymap_mode and self._drop_hover:
            bg_top = QColor(t.key_hover_top)
            bg_bot = QColor(t.key_hover_bot)
            border = QColor(t.accent)
            border_w = 1.8
            text_col = QColor(t.key_text)
        elif self.profile_modified:
            from .themes import PROFILE_CHANGED_BG, PROFILE_CHANGED_FG
            bg_top = QColor(PROFILE_CHANGED_BG)
            bg_bot = QColor(PROFILE_CHANGED_BG).darker(105)
            border = QColor(PROFILE_CHANGED_FG if effective_selected else PROFILE_CHANGED_BG).darker(120)
            border_w = 1.8 if effective_selected else 1.0
            text_col = QColor(PROFILE_CHANGED_FG)
        elif effective_selected:
            bg_top = QColor(t.key_selected_top)
            bg_bot = QColor(t.key_selected_bot)
            border = QColor(t.key_selected_border)
            border_w = 1.8
            text_col = QColor(t.key_selected_text)
        elif is_selectable_mode and self._hovered and self.is_connected:
            bg_top = QColor(t.key_hover_top)
            bg_bot = QColor(t.key_hover_bot)
            border = QColor(t.key_hover_border)
            border_w = 1.2
            text_col = QColor(t.key_text)
        else:
            bg_top = QColor(t.key_bg_top if self.is_connected else t.key_offline_top)
            bg_bot = QColor(t.key_bg_bot if self.is_connected else t.key_offline_bot)
            custom_actuation = (
                is_parameters_mode
                and self.is_connected
                and self.show_indicators
                and self.state.travel is not None
                and self.state.travel != 200
            )
            keymap_dirty = is_keymap_mode and self.layer_override_dirty
            if custom_actuation:
                border = QColor(t.key_custom_border)
                border_w = 1.25
            elif keymap_dirty:
                border = QColor(t.warning)
                border_w = 1.35
            else:
                border = QColor(t.key_border if self.is_connected else t.key_offline_border)
                border_w = 1.0
            text_col = QColor(t.key_text if self.is_connected else t.key_offline_text)

        # 2) Live physical keyboard press flash / hold animation (unselected keys)
        live = self.live_press_level if not effective_selected else 0.0
        if live > 0.005:
            pulse_boost = 0.88 + 0.12 * self.live_pulse if self.live_held else 1.0
            eff = min(1.0, live * pulse_boost)
            flash_top = QColor("#FFFFFF")
            flash_bot = QColor("#E5E7EB" if not is_light else "#F8FAFC")
            flash_border = QColor("#171717" if is_light else "#FFFFFF")
            bg_top = _lerp_color(bg_top, flash_top, eff)
            bg_bot = _lerp_color(bg_bot, flash_bot, eff)
            border = _lerp_color(border, flash_border, eff)
            border_w = max(border_w, 1.0 + 1.0 * eff)
            text_col = _lerp_color(text_col, QColor("#0A0A0A"), min(1.0, eff * 1.25))

        # Optional bottom keycap shadow lip
        body_rect = r
        if t.key_shadow_lip:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.key_shadow_lip))
            p.drawRoundedRect(QRectF(r.left(), r.top() + 1.5, r.width(), r.height() - 1.0), t.key_radius, t.key_radius)
            body_rect = QRectF(r.left(), r.top(), r.width(), r.height() - 1.5)

        # Subtle outer glow halo for live physical key press
        if live > 0.05:
            halo_alpha = int((95 if not is_light else 55) * live)
            halo_col = QColor(23, 23, 23, halo_alpha) if is_light else QColor(255, 255, 255, halo_alpha)
            p.setPen(QPen(halo_col, 2.8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(body_rect.adjusted(0.6, 0.6, -0.6, -0.6), t.key_radius, t.key_radius)

        grad = QLinearGradient(body_rect.left(), body_rect.top(), body_rect.left(), body_rect.bottom())
        grad.setColorAt(0.0, bg_top)
        grad.setColorAt(1.0, bg_bot)
        p.setPen(QPen(border, border_w))
        p.setBrush(grad)
        p.drawRoundedRect(body_rect, t.key_radius, t.key_radius)

        # 3) Screen-specific overlays (strictly mutually exclusive per mode)
        if mode == KeyboardViewMode.RGB_CUSTOM and self.custom_unsaved:
            # Unsaved custom RGB draft indicator: dashed amber inner rim + bottom-right confirmed HW color swatch
            warn_pen = QPen(QColor("#F59E0B"), 1.25, Qt.PenStyle.DashLine)
            p.setPen(warn_pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(
                body_rect.adjusted(1.5, 1.5, -1.5, -1.5),
                max(1.0, t.key_radius - 1.0),
                max(1.0, t.key_radius - 1.0),
            )

            sw_size = 7.0
            sw_rect = QRectF(
                body_rect.right() - sw_size - 3.0,
                body_rect.bottom() - sw_size - 3.0,
                sw_size,
                sw_size,
            )
            hw_col = self.custom_confirmed_color if self.custom_confirmed_color is not None else QColor(18, 18, 20)
            p.setPen(QPen(QColor("#F8FAFC" if not is_light else "#171717"), 1.0))
            p.setBrush(hw_col)
            p.drawEllipse(sw_rect)
        elif is_parameters_mode and self.show_indicators and self.state.travel is not None:
            # Actuation height (top-left) + Rapid Trigger flame or confirmed dot (top-right)
            ind_font = QFont(self.font())
            ind_font.setPointSize(7)
            ind_font.setBold(self.state.travel != 200 or effective_selected)
            p.setFont(ind_font)
            depth_txt = format_mm_compact(self.state.travel)
            if live > 0.5:
                ind_col = QColor("#171717")
            elif effective_selected:
                ind_col = QColor(t.key_selected_text)
            else:
                ind_col = QColor(t.key_indicator_custom if self.state.travel != 200 else t.key_indicator_default)
            p.setPen(ind_col)
            p.drawText(
                QRectF(r.left() + 4, r.top() + 2, r.width() - 14, 12),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                depth_txt,
            )

            if self.state.rapid and self.state.rapid.enabled:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(t.key_rt_badge))
                cx, cy = r.right() - 7.0, r.top() + 7.5
                flame = QPainterPath()
                flame.moveTo(cx, cy - 3.6)
                flame.quadTo(cx + 3.0, cy + 0.5, cx, cy + 3.2)
                flame.quadTo(cx - 3.0, cy + 0.5, cx, cy - 3.6)
                p.drawPath(flame)
            elif self.state.confirmed:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(t.success))
                p.drawEllipse(QPointF(r.right() - 6.5, r.top() + 6.5), 2.3, 2.3)
        elif is_keymap_mode and self.layer_override_dirty:
            # Pending remap dot (top-right) in Basic Key mode
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.warning))
            p.drawEllipse(QPointF(r.right() - 6.5, r.top() + 6.5), 2.5, 2.5)

        # 4) Center legend (layer legend only in KEYMAP mode; base physical legend everywhere else)
        legend = self.label_text if is_keymap_mode else self.base_label_text
        main_font = QFont(self.font())
        if len(legend) >= 6:
            main_font.setPointSize(7)
        elif len(legend) >= 4:
            main_font.setPointSize(8)
        else:
            main_font.setPointSize(9)
        main_font.setBold(effective_selected or live > 0.45)
        p.setFont(main_font)
        p.setPen(text_col)
        y_shift = 4.0 if (is_parameters_mode and self.show_indicators and self.state.travel is not None) else 0.0
        p.drawText(
            QRectF(r.left() + 2, r.top() + y_shift, r.width() - 4, r.height() - y_shift - 2),
            Qt.AlignmentFlag.AlignCenter,
            legend,
        )
        p.end()


class KeyboardView(QFrame):
    """Responsive anodized chassis with per-screen modes for Parameters, RGB, Mural, Keymap, and Monitor."""

    selection_changed = Signal(list)
    custom_keys_painted = Signal(list)
    custom_paint_finished = Signal()
    keycode_dropped = Signal(int, int)  # (key_id, keycode_u32)

    def __init__(self, theme: ThemeSpec = OBSIDIAN_THEME) -> None:
        super().__init__()
        self._theme = theme
        self.setObjectName("keyboard-chassis")
        self.setMinimumHeight(214)
        self.setMaximumHeight(238)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.keys: list[tuple[dict, KeycapButton]] = []
        self.key_by_id: dict[int, KeycapButton] = {}
        self.selected_ids: list[int] = []
        self._connected = False
        self._mode: KeyboardViewMode = KeyboardViewMode.PARAMETERS
        self._show_indicators = True
        self._rgb_preview_enabled = False
        self._custom_paint_mode = False
        self._custom_key_colors: dict[int, tuple[int, int, int]] = {}
        self._custom_confirmed_colors: dict[int, tuple[int, int, int]] = {}
        self._custom_dirty_keys: dict[int, tuple[int, int, int]] = {}
        self._mural_stops: list[tuple[float, str]] | None = None
        self._mural_live_colors: dict[int, tuple[int, int, int]] | None = None
        self._keymap_legends: dict[int, str] | None = None
        self._keymap_dirty_ids: set[int] = set()
        self._keymap_tooltips: dict[int, str] = {}
        self._rgb_effect = 2
        self._rgb_random = True
        self._rgb_color = QColor(61, 220, 151)
        self._rgb_brightness = 15
        self._rgb_speed = 1
        self._rgb_phase = 0.0
        self._rgb_timer = QTimer(self)
        self._rgb_timer.timeout.connect(self._tick_rgb_preview)

        # Spotlight dim animation (kept inactive for software UI; physical LEDs handle focus)
        self._dim_level = 0.0
        self._dim_anim = QVariantAnimation(self)
        self._dim_anim.setDuration(180)
        self._dim_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._dim_anim.valueChanged.connect(self._on_dim_step)

        # Click-and-drag trail selection / custom paint drag state
        self._trail_overlay = _SelectionTrailOverlay(self)
        self._drag_origin: QPoint | None = None
        self._drag_last_pos: QPoint | None = None
        self._drag_start_key: int | None = None
        self._drag_modifiers = Qt.KeyboardModifier.NoModifier
        self._drag_base_selection: set[int] = set()
        self._trail_hit_ids: set[int] = set()
        self._drag_deselect_mode = False
        self._is_dragging = False
        self._painted_in_drag: set[int] = set()

        # Live physical keyboard press flash / hold animation
        self._held_keys: dict[int, float] = {}
        self._fading_keys: dict[int, tuple[float, float]] = {}  # key_id -> (release_time, start_level)
        self._live_anim_timer = QTimer(self)
        self._live_anim_timer.setInterval(16)
        self._live_anim_timer.timeout.connect(self._tick_live_press_anim)

        self._current_model = 0x110000000064
        self.load(self._current_model, connected=False)

    @property
    def mode(self) -> KeyboardViewMode:
        return self._mode

    def _is_selectable_mode(self) -> bool:
        return self._mode in (
            KeyboardViewMode.PARAMETERS,
            KeyboardViewMode.KEYMAP,
            KeyboardViewMode.SELECT,
        )

    def _cancel_active_drag(self) -> None:
        self._drag_origin = None
        self._drag_last_pos = None
        self._drag_start_key = None
        self._is_dragging = False
        self._drag_deselect_mode = False
        self._trail_hit_ids.clear()
        self._painted_in_drag.clear()
        self._trail_overlay.clear_trail()

    def set_mode(self, mode: KeyboardViewMode) -> None:
        """Switch KeyboardView cleanly to a screen-specific visual and interaction mode."""
        if mode != self._mode:
            self._cancel_active_drag()
        self._mode = mode
        self._show_indicators = mode == KeyboardViewMode.PARAMETERS
        self._rgb_preview_enabled = mode in (KeyboardViewMode.RGB_EFFECT, KeyboardViewMode.RGB_CUSTOM)
        self._custom_paint_mode = mode == KeyboardViewMode.RGB_CUSTOM

        for _, button in self.keys:
            button.set_mode(mode)

        if mode == KeyboardViewMode.RGB_EFFECT:
            for _, button in self.keys:
                button.custom_confirmed_color = None
                button.custom_unsaved = False
                button.label_text = button.base_label_text
                button.layer_override_dirty = False
            self._apply_rgb_preview_frame()
            if self._rgb_effect not in (0, CUSTOM_EFFECT_ID):
                if not self._rgb_timer.isActive():
                    self._rgb_timer.start(55)
            else:
                self._rgb_timer.stop()
        elif mode == KeyboardViewMode.RGB_CUSTOM:
            self._rgb_timer.stop()
            for _, button in self.keys:
                button.label_text = button.base_label_text
                button.layer_override_dirty = False
            self._apply_rgb_preview_frame()
        elif mode == KeyboardViewMode.MURAL:
            self._rgb_timer.stop()
            for _, button in self.keys:
                button.custom_confirmed_color = None
                button.custom_unsaved = False
                button.label_text = button.base_label_text
                button.layer_override_dirty = False
            self._apply_mural_visuals()
        else:
            self._rgb_timer.stop()
            for key, button in self.keys:
                kid = key["id"]
                button.rgb_preview_color = None
                button.custom_confirmed_color = None
                button.custom_unsaved = False
                if mode == KeyboardViewMode.KEYMAP and self._keymap_legends is not None:
                    button.label_text = self._keymap_legends.get(kid, button.base_label_text)
                    button.layer_override_dirty = kid in self._keymap_dirty_ids
                else:
                    button.label_text = button.base_label_text
                    button.layer_override_dirty = False
                self._refresh_button_tooltip(button)
                button.update()

    def _on_dim_step(self, value: object) -> None:
        self._dim_level = float(value)
        for _, button in self.keys:
            button.dim_level = self._dim_level
            button.update()

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self._trail_overlay.set_light_mode(QColor(theme.canvas_bg).lightness() > 160)
        for _, button in self.keys:
            button.set_theme(theme)
        self.update()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if (
            self._mode == KeyboardViewMode.RGB_EFFECT
            and self._rgb_effect not in (0, CUSTOM_EFFECT_ID)
            and not self._rgb_timer.isActive()
        ):
            self._rgb_timer.start(55)

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._rgb_timer.stop()
        self._live_anim_timer.stop()
        self._cancel_active_drag()
        super().hideEvent(event)

    def _apply_mural_visuals(self) -> None:
        if self._mode != KeyboardViewMode.MURAL:
            return
        if self._mural_live_colors is not None:
            for key, button in self.keys:
                r, g, b = self._mural_live_colors.get(key["id"], (0, 0, 0))
                if (r, g, b) == (0, 0, 0):
                    button.rgb_preview_color = QColor(0, 0, 0, 0)
                else:
                    col = QColor(r, g, b)
                    col.setAlpha(230)
                    button.rgb_preview_color = col
                self._refresh_button_tooltip(button)
                button.update()
        elif self._mural_stops:
            for key, button in self.keys:
                ratio = max(0.0, min(1.0, (key["x"] + key["width"] * 0.5) / 16.0))
                col = self._sample_gradient(self._mural_stops, ratio)
                col.setAlpha(215)
                button.rgb_preview_color = col
                self._refresh_button_tooltip(button)
                button.update()
        else:
            for _, button in self.keys:
                button.rgb_preview_color = None
                self._refresh_button_tooltip(button)
                button.update()

    def set_mural_preview_stops(self, stops: list[tuple[float, str]] | None) -> None:
        """Render a static local gradient across real keycaps (Mural mode only, zero HID)."""
        self._mural_stops = stops
        if self._mode == KeyboardViewMode.MURAL:
            self._rgb_timer.stop()
            self._apply_mural_visuals()

    @staticmethod
    def _sample_gradient(stops: list[tuple[float, str]], ratio: float) -> QColor:
        if not stops:
            return QColor("#0091FF")
        if ratio <= stops[0][0]:
            return QColor(stops[0][1])
        for idx in range(len(stops) - 1):
            p0, c0 = stops[idx]
            p1, c1 = stops[idx + 1]
            if p0 <= ratio <= p1:
                span = max(1e-6, p1 - p0)
                t = (ratio - p0) / span
                q0, q1 = QColor(c0), QColor(c1)
                return QColor(
                    int(q0.red() + (q1.red() - q0.red()) * t),
                    int(q0.green() + (q1.green() - q0.green()) * t),
                    int(q0.blue() + (q1.blue() - q0.blue()) * t),
                )
        return QColor(stops[-1][1])

    def load(self, model: int, connected: bool = True) -> None:
        self._current_model = model if model in MODEL_NAMES else 0x110000000064
        self._connected = connected
        for _, button in self.keys:
            button.hide()
            button.setParent(None)
            button.deleteLater()
        self.keys.clear()
        self.key_by_id.clear()
        self.selected_ids.clear()

        _, filename, labels = MODEL_NAMES[self._current_model]
        layout = json.loads(resources.files("m68he").joinpath(filename).read_text("utf-8"))
        for key in layout:
            key_id = key["id"]
            label = labels.get(key_id, f"{key_id:X}")
            button = KeycapButton(key_id, label, self, theme=self._theme)
            button.is_connected = connected
            button.dim_level = self._dim_level
            self.keys.append((key, button))
            self.key_by_id[key_id] = button
            button.show()
        self.set_mode(self._mode)
        self._arrange()

    def set_connected(self, connected: bool) -> None:
        self._connected = connected
        for _, button in self.keys:
            button.is_connected = connected
            if not connected:
                button.state = KeyState()
                button.is_selected = False
                button.dim_level = 0.0
            self._refresh_button_tooltip(button)
            button.update()
        if not connected:
            self.selected_ids.clear()
            self._dim_anim.stop()
            self._dim_level = 0.0

    def set_show_indicators(self, visible: bool) -> None:
        self._show_indicators = visible and self._mode == KeyboardViewMode.PARAMETERS
        for _, button in self.keys:
            button.show_indicators = self._show_indicators
            button.update()

    def set_rgb_preview_mode(self, enabled: bool) -> None:
        if enabled:
            target = KeyboardViewMode.RGB_CUSTOM if self._rgb_effect == CUSTOM_EFFECT_ID else KeyboardViewMode.RGB_EFFECT
            self.set_mode(target)
        else:
            self._rgb_timer.stop()
            self._rgb_preview_enabled = False
            self._custom_paint_mode = False
            if self._mode in (KeyboardViewMode.RGB_EFFECT, KeyboardViewMode.RGB_CUSTOM):
                self.set_mode(KeyboardViewMode.PARAMETERS)
            else:
                for _, button in self.keys:
                    if button.rgb_preview_color is not None or button.custom_unsaved or button.custom_confirmed_color is not None:
                        button.rgb_preview_color = None
                        button.custom_confirmed_color = None
                        button.custom_unsaved = False
                        self._refresh_button_tooltip(button)
                        button.update()

    def set_rgb_preview_params(
        self,
        *,
        effect: int,
        random_color: bool,
        color: QColor,
        brightness: int,
        speed: int,
    ) -> None:
        self._rgb_effect = effect
        self._rgb_random = random_color
        self._rgb_color = QColor(color)
        self._rgb_brightness = max(BRIGHTNESS_MIN, min(BRIGHTNESS_MAX, brightness))
        self._rgb_speed = max(SPEED_MIN, min(SPEED_MAX, speed))
        if self._mode in (KeyboardViewMode.RGB_EFFECT, KeyboardViewMode.RGB_CUSTOM):
            target = KeyboardViewMode.RGB_CUSTOM if effect == CUSTOM_EFFECT_ID else KeyboardViewMode.RGB_EFFECT
            if target != self._mode:
                self.set_mode(target)
            else:
                self._apply_rgb_preview_frame()
                if effect in (0, CUSTOM_EFFECT_ID):
                    self._rgb_timer.stop()
                elif not self._rgb_timer.isActive():
                    self._rgb_timer.start(55)

    def _tick_rgb_preview(self) -> None:
        if self._mode != KeyboardViewMode.RGB_EFFECT or not self.isVisible():
            return
        self._rgb_phase = (self._rgb_phase + 0.035 * self._rgb_speed) % (math.tau * 4.0)
        self._apply_rgb_preview_frame()

    def set_custom_paint_mode(self, enabled: bool) -> None:
        if enabled:
            self._rgb_effect = CUSTOM_EFFECT_ID
            self.set_mode(KeyboardViewMode.RGB_CUSTOM)
        elif self._mode == KeyboardViewMode.RGB_CUSTOM:
            self.set_mode(KeyboardViewMode.RGB_EFFECT)

    def set_custom_key_colors(self, colors: dict[int, tuple[int, int, int]]) -> None:
        self._custom_key_colors = dict(colors)
        if not self._custom_dirty_keys:
            self._custom_confirmed_colors = dict(colors)
        if self._mode == KeyboardViewMode.RGB_CUSTOM:
            self._apply_rgb_preview_frame()

    def set_custom_key_states(
        self,
        confirmed: dict[int, tuple[int, int, int]],
        dirty: dict[int, tuple[int, int, int]],
    ) -> None:
        """Store intended (dirty draft) and hardware-confirmed (0x86/00) colors; render only in RGB_CUSTOM mode."""
        self._custom_confirmed_colors = dict(confirmed)
        self._custom_dirty_keys = dict(dirty)
        merged = dict(confirmed)
        merged.update(dirty)
        self._custom_key_colors = merged
        if self._mode == KeyboardViewMode.RGB_CUSTOM:
            self._apply_rgb_preview_frame()

    def set_live_rgb_map(self, colors: dict[int, tuple[int, int, int]] | None) -> None:
        """Store live per-key RGB colors (e.g. Mural preview) and render only while in MURAL mode."""
        self._mural_live_colors = dict(colors) if colors is not None else None
        if self._mode == KeyboardViewMode.MURAL:
            self._rgb_timer.stop()
            self._apply_mural_visuals()

    def set_layer_legends(
        self,
        legends: dict[int, str] | None,
        dirty_ids: set[int] | None = None,
        tooltips: dict[int, str] | None = None,
    ) -> None:
        """Override displayed keycap legends for the currently edited keymap layer (KEYMAP mode only)."""
        self._keymap_legends = dict(legends) if legends is not None else None
        self._keymap_dirty_ids = set(dirty_ids or ())
        self._keymap_tooltips = dict(tooltips or {})
        for key, button in self.keys:
            kid = key["id"]
            if self._mode == KeyboardViewMode.KEYMAP and self._keymap_legends is not None:
                button.label_text = self._keymap_legends.get(kid, button.base_label_text)
                button.layer_override_dirty = kid in self._keymap_dirty_ids
            else:
                button.label_text = button.base_label_text
                button.layer_override_dirty = False
            if self._mode == KeyboardViewMode.KEYMAP:
                self._refresh_button_tooltip(button)
            button.update()

    def _apply_rgb_preview_frame(self) -> None:
        if self._mode not in (KeyboardViewMode.RGB_EFFECT, KeyboardViewMode.RGB_CUSTOM):
            return
        intensity = self._rgb_brightness / float(BRIGHTNESS_MAX)
        phase = self._rgb_phase
        effect = self._rgb_effect
        is_custom_mode = self._mode == KeyboardViewMode.RGB_CUSTOM
        for key, button in self.keys:
            kid = key["id"]
            if is_custom_mode:
                is_dirty = kid in self._custom_dirty_keys
                hw_rgb = self._custom_confirmed_colors.get(kid, (0, 0, 0))
                r, g, b = self._custom_dirty_keys[kid] if is_dirty else self._custom_key_colors.get(kid, hw_rgb)
                if intensity <= 0.0 or (r, g, b) == (0, 0, 0):
                    button.rgb_preview_color = QColor(0, 0, 0, 0)
                else:
                    col = QColor(r, g, b)
                    col.setAlpha(int(max(24, min(255, round(255 * intensity)))))
                    button.rgb_preview_color = col
                button.custom_unsaved = is_dirty
                if is_dirty:
                    button.custom_confirmed_color = (
                        QColor(hw_rgb[0], hw_rgb[1], hw_rgb[2]) if hw_rgb != (0, 0, 0) else QColor(20, 20, 24)
                    )
                else:
                    button.custom_confirmed_color = None
                self._refresh_button_tooltip(button)
            elif effect == 0 or intensity <= 0.0:
                button.rgb_preview_color = QColor(0, 0, 0, 0)
                button.custom_confirmed_color = None
                button.custom_unsaved = False
                self._refresh_button_tooltip(button)
            else:
                button.custom_confirmed_color = None
                button.custom_unsaved = False
                nx = key["x"] / 16.0
                ny = key["y"] / 5.0
                if self._rgb_random or effect in (3, 6, 15, 16):
                    if effect in (15, 18):
                        angle = math.atan2(ny - 0.5, nx - 0.5)
                        hue = ((angle / math.tau) + phase * 0.25) % 1.0
                    elif effect in (5, 16):
                        hue = (ny * 0.9 - phase * 0.22 + nx * 0.2) % 1.0
                    elif effect == 2:
                        hue = (phase * 0.08) % 1.0
                    else:
                        hue = (nx * 0.85 + ny * 0.15 + phase * 0.2) % 1.0
                    col = QColor.fromHsvF(hue, 0.88, 1.0)
                else:
                    col = QColor(self._rgb_color)

                wave = 1.0
                if effect == 2:  # Breathing
                    wave = 0.25 + 0.75 * (0.5 + 0.5 * math.sin(phase * 1.4))
                elif effect in (4, 7, 11, 13):  # Ripple / Wave
                    dist = math.hypot(nx - 0.5, ny - 0.5)
                    wave = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(dist * 10.0 - phase * 2.2))
                elif effect in (8, 9, 5):  # Starry / Snow / Rain
                    wave = 0.30 + 0.70 * (0.5 + 0.5 * math.sin(nx * 19.0 + ny * 11.0 + phase * 2.4))
                elif effect in (14, 10, 12, 17):  # Scan / Flow
                    wave = 0.35 + 0.65 * (0.5 + 0.5 * math.sin((nx - 0.5) * 8.0 + phase * 2.0))
                alpha = int(max(12, min(255, 255 * intensity * wave)))
                col.setAlpha(alpha)
                button.rgb_preview_color = col
                self._refresh_button_tooltip(button)
            button.update()

    def set_key_state(
        self, key_id: int, travel: int | None = None, rapid: RapidTrigger | None = None, confirmed: bool = False
    ) -> None:
        button = self.key_by_id.get(key_id)
        if not button:
            return
        if travel is not None:
            button.state.travel = travel
        if rapid is not None:
            button.state.rapid = rapid
        if confirmed:
            button.state.confirmed = True
        if self._mode == KeyboardViewMode.PARAMETERS:
            self._refresh_button_tooltip(button)
            button.update()

    def _refresh_button_tooltip(self, button: KeycapButton) -> None:
        kid = button.key_id
        mode = self._mode
        if mode == KeyboardViewMode.PARAMETERS:
            button.setToolTip(self._build_tooltip(kid, button.base_label_text, button.state))
        elif mode == KeyboardViewMode.RGB_CUSTOM:
            is_dirty = kid in self._custom_dirty_keys
            hw_rgb = self._custom_confirmed_colors.get(kid, (0, 0, 0))
            r, g, b = self._custom_dirty_keys[kid] if is_dirty else self._custom_key_colors.get(kid, hw_rgb)
            if is_dirty:
                button.setToolTip(
                    f"{button.base_label_text} (ID {kid})\n"
                    f"Pretendida (rascunho): #{r:02X}{g:02X}{b:02X}\n"
                    f"Confirmada (0x86/00): #{hw_rgb[0]:02X}{hw_rgb[1]:02X}{hw_rgb[2]:02X}\n"
                    "Status: NÃO SALVO"
                )
            else:
                button.setToolTip(
                    f"{button.base_label_text} (ID {kid})\n"
                    f"Confirmada (0x86/00): #{r:02X}{g:02X}{b:02X}"
                )
        elif mode == KeyboardViewMode.RGB_EFFECT:
            eff_lbl = effect_name(self._rgb_effect)
            button.setToolTip(
                f"{button.base_label_text}  (ID 0x{kid:02X} / {kid})\n"
                f"Prévia RGB: {eff_lbl}"
            )
        elif mode == KeyboardViewMode.MURAL:
            if self._mural_live_colors and kid in self._mural_live_colors:
                r, g, b = self._mural_live_colors[kid]
                button.setToolTip(
                    f"{button.base_label_text}  (ID 0x{kid:02X} / {kid})\n"
                    f"Mural RGB: #{r:02X}{g:02X}{b:02X}"
                )
            else:
                button.setToolTip(f"{button.base_label_text}  (ID 0x{kid:02X} / {kid})\nPrévia Mural")
        elif mode == KeyboardViewMode.KEYMAP:
            lines = [f"{button.base_label_text}  (ID 0x{kid:02X} / {kid})"]
            summary = self._keymap_tooltips.get(kid)
            if summary:
                lines.append(summary)
            if button.layer_override_dirty:
                lines.append("Status: alteração pendente na camada")
            button.setToolTip("\n".join(lines))
        else:
            button.setToolTip(f"{button.base_label_text}  (ID 0x{kid:02X} / {kid})")

    @staticmethod
    def _build_tooltip(key_id: int, label: str, state: KeyState) -> str:
        lines = [f"{label}  (ID 0x{key_id:02X} / {key_id})"]
        if state.travel is not None:
            lines.append(f"Acionamento: {state.travel / 100:.2f} mm")
        if state.rapid is not None:
            if state.rapid.enabled:
                lines.append(
                    f"Rapid Trigger: Ligado ({state.rapid.press / 100:.2f} / {state.rapid.release / 100:.2f} mm)"
                )
            else:
                lines.append("Rapid Trigger: Desligado")
        if state.confirmed:
            lines.append("✓ Confirmado via readback HID")
        return "\n".join(lines)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_canvas_mouse_press(event.position().toPoint(), event.modifiers(), None)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._on_canvas_mouse_move(event.position().toPoint())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_canvas_mouse_release(event.position().toPoint(), event.modifiers())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _key_id_at(self, pos: QPoint) -> int | None:
        for kid, btn in self.key_by_id.items():
            if btn.geometry().contains(pos):
                return kid
        return None

    def _on_canvas_mouse_press(self, pos: QPoint, modifiers, key_id: int | None) -> None:
        if self._mode != KeyboardViewMode.RGB_CUSTOM and not self._is_selectable_mode():
            return
        self._drag_origin = pos
        self._drag_last_pos = pos
        self._drag_start_key = key_id
        self._drag_modifiers = modifiers
        self._drag_base_selection = set(self.selected_ids)
        self._trail_hit_ids.clear()
        self._drag_deselect_mode = bool(
            (modifiers & Qt.KeyboardModifier.ControlModifier)
            and key_id is not None
            and key_id in self._drag_base_selection
        )
        self._is_dragging = False
        self._painted_in_drag.clear()
        self._trail_overlay.clear_trail()
        if self._mode == KeyboardViewMode.RGB_CUSTOM and key_id is not None:
            self._painted_in_drag.add(key_id)
            self.custom_keys_painted.emit([key_id])

    def _on_canvas_mouse_move(self, pos: QPoint) -> None:
        if self._drag_origin is None:
            return
        prev_pos = self._drag_last_pos if self._drag_last_pos is not None else self._drag_origin
        self._drag_last_pos = pos
        if self._mode == KeyboardViewMode.RGB_CUSTOM:
            # Freehand paint across keys while dragging the mouse, with pointer trail feedback
            if not self._is_dragging and (pos - self._drag_origin).manhattanLength() >= 4:
                self._is_dragging = True
                self._trail_overlay.start_trail(self._drag_origin)
            if self._is_dragging:
                self._trail_overlay.add_point(pos)
            hit = [
                kid
                for kid, btn in self.key_by_id.items()
                if kid not in self._painted_in_drag and _segment_intersects_rect(prev_pos, pos, btn.geometry())
            ]
            if hit:
                self._painted_in_drag.update(hit)
                self.custom_keys_painted.emit(hit)
            return
        if not self._is_selectable_mode():
            return
        if not self._is_dragging:
            moved_enough = (pos - self._drag_origin).manhattanLength() >= 6
            current_key = self._key_id_at(pos)
            entered_other_key = current_key is not None and current_key != self._drag_start_key
            if not (moved_enough or entered_other_key):
                return
            self._is_dragging = True
            self._trail_overlay.start_trail(self._drag_origin)
            if self._drag_start_key is not None:
                self._trail_hit_ids.add(self._drag_start_key)
            seg_start = self._drag_origin
        else:
            seg_start = prev_pos

        self._trail_overlay.add_point(pos)
        for kid, btn in self.key_by_id.items():
            if kid not in self._trail_hit_ids and _segment_intersects_rect(seg_start, pos, btn.geometry()):
                self._trail_hit_ids.add(kid)

        ctrl = bool(self._drag_modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(self._drag_modifiers & Qt.KeyboardModifier.ShiftModifier)
        if self._drag_deselect_mode:
            merged = self._drag_base_selection - self._trail_hit_ids
            self.selected_ids = [kid for kid in self.key_by_id if kid in merged]
        elif ctrl or shift:
            merged = self._drag_base_selection | self._trail_hit_ids
            self.selected_ids = [kid for kid in self.key_by_id if kid in merged]
        else:
            self.selected_ids = [kid for kid in self.key_by_id if kid in self._trail_hit_ids]
        self._sync_selection_visuals()

    def _on_canvas_mouse_release(self, _pos: QPoint, modifiers) -> None:
        if self._drag_origin is None:
            return
        if self._mode == KeyboardViewMode.RGB_CUSTOM:
            had_paint = bool(self._painted_in_drag)
            self._cancel_active_drag()
            if had_paint:
                self.custom_paint_finished.emit()
            return
        was_dragging = self._is_dragging
        start_key = self._drag_start_key
        self._cancel_active_drag()
        if not self._is_selectable_mode():
            return

        if was_dragging:
            self._sync_selection_visuals()
            self.selection_changed.emit(list(self.selected_ids))
            return

        if start_key is not None:
            self._handle_key_click(start_key, modifiers)
        elif self.selected_ids:
            self.clear_selection()

    def _handle_key_click(self, key_id: int, modifiers) -> None:
        if not self._is_selectable_mode():
            return
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if ctrl:
            if key_id in self.selected_ids:
                self.selected_ids.remove(key_id)
            else:
                self.selected_ids.append(key_id)
        elif shift:
            if key_id not in self.selected_ids:
                self.selected_ids.append(key_id)
        else:
            if self.selected_ids == [key_id]:
                self.selected_ids = []
            else:
                self.selected_ids = [key_id]
        self._sync_selection_visuals()
        self.selection_changed.emit(list(self.selected_ids))

    def press_physical_key(self, key_id: int) -> None:
        """Flash & hold an unselected keycap when pressed on the physical keyboard."""
        button = self.key_by_id.get(key_id)
        if button is None or (self._is_selectable_mode() and key_id in self.selected_ids):
            return
        if key_id in self._held_keys:
            return
        now = time.monotonic()
        self._held_keys[key_id] = now
        self._fading_keys.pop(key_id, None)
        button.live_held = True
        button.live_press_level = 1.0
        button.live_pulse = 1.0
        button.update()
        if not self._live_anim_timer.isActive():
            self._live_anim_timer.start()

    def release_physical_key(self, key_id: int) -> None:
        """Release a held physical key and smoothly fade its flash animation out."""
        if key_id not in self._held_keys:
            return
        self._held_keys.pop(key_id, None)
        button = self.key_by_id.get(key_id)
        if button is None:
            return
        button.live_held = False
        self._fading_keys[key_id] = (time.monotonic(), max(0.25, button.live_press_level))
        if not self._live_anim_timer.isActive():
            self._live_anim_timer.start()

    def release_all_physical_keys(self) -> None:
        for kid in list(self._held_keys.keys()):
            self.release_physical_key(kid)

    def _tick_live_press_anim(self) -> None:
        now = time.monotonic()
        fade_duration = 0.24  # 240 ms crisp flash tail

        for kid, pressed_at in list(self._held_keys.items()):
            btn = self.key_by_id.get(kid)
            if btn is None or (self._is_selectable_mode() and kid in self.selected_ids):
                self._held_keys.pop(kid, None)
                continue
            elapsed = now - pressed_at
            btn.live_held = True
            btn.live_press_level = 1.0
            # Alive gentle breathing while key is held down
            btn.live_pulse = 0.5 + 0.5 * math.cos(elapsed * 5.2)
            btn.update()

        for kid, (released_at, start_lvl) in list(self._fading_keys.items()):
            btn = self.key_by_id.get(kid)
            if btn is None:
                self._fading_keys.pop(kid, None)
                continue
            u = (now - released_at) / fade_duration
            if u >= 1.0:
                btn.live_press_level = 0.0
                btn.live_pulse = 0.0
                btn.update()
                self._fading_keys.pop(kid, None)
            else:
                eased = (1.0 - u) ** 2.2
                btn.live_press_level = start_lvl * eased
                btn.live_pulse = 0.0
                btn.update()

        if not self._held_keys and not self._fading_keys:
            self._live_anim_timer.stop()

    def select_ids(self, ids: list[int] | set[int]) -> None:
        if not self._is_selectable_mode():
            return
        self.selected_ids = [kid for kid in self.key_by_id if kid in ids]
        self._sync_selection_visuals()
        self.selection_changed.emit(list(self.selected_ids))

    def select_all(self) -> None:
        if not self._is_selectable_mode():
            return
        self.selected_ids = list(self.key_by_id.keys())
        self._sync_selection_visuals()
        self.selection_changed.emit(list(self.selected_ids))

    def invert_selection(self) -> None:
        if not self._is_selectable_mode():
            return
        current = set(self.selected_ids)
        self.selected_ids = [kid for kid in self.key_by_id if kid not in current]
        self._sync_selection_visuals()
        self.selection_changed.emit(list(self.selected_ids))

    def clear_selection(self) -> None:
        self.selected_ids.clear()
        self._sync_selection_visuals()
        self.selection_changed.emit([])

    def _sync_selection_visuals(self) -> None:
        selected_set = set(self.selected_ids)
        selectable = self._is_selectable_mode()
        for key_id, button in self.key_by_id.items():
            button.is_selected = key_id in selected_set
            if selectable and button.is_selected:
                button.live_held = False
                button.live_press_level = 0.0
                self._held_keys.pop(key_id, None)
                self._fading_keys.pop(key_id, None)
            button.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self) -> None:
        if not self.keys:
            return
        unit = min((self.width() - 32) / 16.0, (self.height() - 28) / 5.0)
        start_x = (self.width() - 16.0 * unit) / 2.0
        start_y = (self.height() - 5.0 * unit) / 2.0
        gap = max(3, round(unit * 0.07))
        for key, button in self.keys:
            button.setGeometry(
                round(start_x + key["x"] * unit),
                round(start_y + key["y"] * unit),
                max(22, round(key["width"] * unit - gap)),
                max(22, round(key["height"] * unit - gap)),
            )


class LocalKeyTester(QPlainTextEdit):
    """Real local OS keyboard event monitor for the Advanced Key test card."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setPlaceholderText("Clique aqui e pressione qualquer tecla para testar a resposta local do teclado...")
        self.setMinimumHeight(130)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not event.isAutoRepeat():
            name = self._key_name(event)
            self.appendPlainText(f"Key down   —   {name}")
        event.accept()

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if not event.isAutoRepeat():
            name = self._key_name(event)
            self.appendPlainText(f"Key up     —   {name}")
        event.accept()

    @staticmethod
    def _key_name(event: QKeyEvent) -> str:
        key_enum = Qt.Key(event.key())
        raw_name = getattr(key_enum, "name", "")
        if raw_name.startswith("Key_"):
            return raw_name[4:]
        text = event.text().strip()
        return text.upper() if text else f"0x{event.key():X}"


class HidWorker(QObject):
    """Dedicated background HID thread with single-op arbitration, epochs, and lighting control."""

    saved_profile_done = Signal(str, object, str)
    saved_profile_progress = Signal(str, int, int)

    @Slot(str, object, list)
    def saved_profile_operation(self, operation, payload, key_ids):
        from .saved_profiles import capture, apply
        try:
            if not self.transport:
                raise ValueError("Teclado desconectado.")
            if self._connect_fx_active:
                self._stop_connect_fx(restore=True, emit_done=False)
            if operation == "capture":
                result = capture(self.transport, key_ids, progress=self.saved_profile_progress.emit)
            else:
                apply(self.transport, payload, key_ids, progress=self.saved_profile_progress.emit)
                result = None
        except (OSError, ValueError, TimeoutError, KeyError, TypeError) as exc:
            self.saved_profile_done.emit(operation, None, str(exc))
        else:
            self.saved_profile_done.emit(operation, result, "")

    report_logged = Signal(str, bytes)
    connected = Signal(int, object, object, str, object)  # (epoch, dev, model, firmware_hex, DeviceFeatures)
    connect_fx_finished = Signal(int)  # (epoch)
    connect_failed = Signal(str)
    disconnected = Signal(str)
    connection_lost = Signal(str)

    rgb_loaded = Signal(int, object)  # (epoch, MainRgb)
    rgb_saved = Signal(int, object, bool)  # (epoch, MainRgb, is_persist)
    rgb_error = Signal(int, str, str)  # (epoch, operation, message)
    custom_rgb_loaded = Signal(int, object)  # (epoch, dict[int, tuple[int,int,int]])
    custom_rgb_saved = Signal(int, object)  # (epoch, CustomRgbWriteResult)
    custom_rgb_error = Signal(int, str)  # (epoch, message)

    # Keymap signals (0x83/p, 0x03/p, 0x11/p)
    keymap_loaded = Signal(int, int, int, object)  # (epoch, layer, system, dict[int, int])
    keymap_saved = Signal(int, int, int, object)   # (epoch, layer, system, dict[int, int])
    keymap_error = Signal(int, int, int, str)      # (epoch, layer, system, message)

    # Onboard profile signals (0x90/0x00 & 0x10/0x00)
    profile_loaded = Signal(int, int)              # (epoch, profile_id)
    profile_changed = Signal(int, int, object, bool)  # (epoch, profile_id, MainRgb | None, enter_custom)
    profile_error = Signal(int, str)               # (epoch, message)

    # Mural streaming signals (0x08/0x01 & 0x08/0x02)
    mural_state_changed = Signal(bool, str)  # (active, message)
    mural_frame_sent = Signal(int, int, int)  # (gen, hid_frames, dropped_delta)

    key_state_read = Signal(int, int, object)
    bulk_progress = Signal(int, int)
    bulk_finished = Signal(int, int, str)
    keys_read_finished = Signal(list, str)
    travel_saved = Signal(list, int, int, str)
    rapid_saved = Signal(list, object, int, str)

    def __init__(self) -> None:
        super().__init__()
        self.transport: HidTransport | None = None
        self.lighting = LightingService()
        self.features: DeviceFeatures = DeviceFeatures()
        self._model_code: int = 0x110000000064
        self._poll_timer: QTimer | None = None
        # Unified lighting arbiter: Spotlight & Mural share one saved hardware baseline
        self._spotlight_active = False
        self._spotlight_saved_main: MainRgb | None = None
        self._spotlight_lit: set[int] = set()
        self._mural_active = False
        self._mural_gen = 0
        self._mural_saved_main: MainRgb | None = None
        self._mural_last_sent: dict[int, tuple[int, int, int]] | None = None
        self._mural_last_sent_ts: float = 0.0
        # Queue-of-1 coalescing for Mural frames (protected by lock)
        import threading
        self._mural_lock = threading.Lock()
        self._mural_pending_frame: tuple[int, dict[int, tuple[int, int, int]], float] | None = None
        self._mural_dropped_pending: int = 0
        self._mural_flush_scheduled: bool = False
        # Non-blocking connection handshake RGB wave (volatile RAM 0x08/0x02 & 0x08/0x01)
        self._connect_fx_timer: QTimer | None = None
        self._connect_fx_active: bool = False
        self._connect_fx_epoch: int = 0
        self._connect_fx_start_ts: float = 0.0
        self._connect_fx_saved_main: MainRgb | None = None
        self._connect_fx_distances: dict[int, float] = {}
        self._connect_fx_m_keys: frozenset[int] = frozenset()
        self._connect_fx_last_uniform: tuple[int, int, int] | None = None
        self._connect_fx_last_map: dict[int, tuple[int, int, int]] | None = None
        self._connect_fx_resuming: bool = False
        self._connect_fx_last_brightness: int | None = None

    def submit_mural_frame(
        self,
        gen: int,
        key_colors: dict[int, tuple[int, int, int]],
        keepalive_s: float = 1.5,
    ) -> None:
        """Thread-safe queue-of-1 submission from Mural sampler; overwrites any unsent stale frame."""
        should_schedule = False
        with self._mural_lock:
            if self._mural_pending_frame is not None:
                self._mural_dropped_pending += 1
            self._mural_pending_frame = (gen, key_colors, keepalive_s)
            if not self._mural_flush_scheduled:
                self._mural_flush_scheduled = True
                should_schedule = True
        if should_schedule:
            QMetaObject.invokeMethod(self, "_flush_mural_frame", Qt.ConnectionType.QueuedConnection)

    def _ensure_poll_timer(self) -> None:
        if self._poll_timer is None:
            self._poll_timer = QTimer(self)
            self._poll_timer.setInterval(65)
            self._poll_timer.timeout.connect(self._poll_incoming)

    def _emit_report(self, direction: str, report: bytes) -> None:
        self.report_logged.emit(direction, report)

    def _restore_main_rgb_best_effort(self, saved: MainRgb | None) -> None:
        if not self.transport:
            return
        target = saved
        if target is None:
            try:
                target = self.lighting.read_main_rgb()
            except (OSError, ValueError, TimeoutError):
                return
        try:
            self.lighting.resume_main_rgb(target)
        except (OSError, ValueError, TimeoutError):
            pass

    def _stop_mural_internal(self, *, restore: bool) -> None:
        was_active = self._mural_active
        saved = self._mural_saved_main
        self._mural_active = False
        self._mural_saved_main = None
        self._mural_last_sent = None
        with self._mural_lock:
            self._mural_pending_frame = None
            self._mural_dropped_pending = 0
            self._mural_flush_scheduled = False
        if was_active and restore:
            self._restore_main_rgb_best_effort(saved)
        if was_active:
            self.mural_state_changed.emit(False, "Mural parado — iluminação anterior restaurada.")

    def _stop_connect_fx(self, *, restore: bool, emit_done: bool = True) -> None:
        if self._connect_fx_timer is not None:
            self._connect_fx_timer.stop()
        was_active = self._connect_fx_active
        saved = self._connect_fx_saved_main
        epoch = self._connect_fx_epoch
        self._connect_fx_active = False
        self._connect_fx_saved_main = None
        self._connect_fx_last_uniform = None
        self._connect_fx_last_map = None
        self._connect_fx_resuming = False
        self._connect_fx_last_brightness = None
        if was_active and restore:
            self._restore_main_rgb_best_effort(saved)
        if was_active and emit_done:
            self.connect_fx_finished.emit(epoch)

    def _start_connect_fx(self, epoch: int, model: int, saved_main: MainRgb | None) -> None:
        self._stop_connect_fx(restore=False, emit_done=False)
        if not self.transport or prefers_reduced_motion():
            self.connect_fx_finished.emit(epoch)
            return
        if self._connect_fx_timer is None:
            self._connect_fx_timer = QTimer(self)
            self._connect_fx_timer.setInterval(30)
            self._connect_fx_timer.setTimerType(Qt.TimerType.PreciseTimer)
            self._connect_fx_timer.timeout.connect(self._tick_connect_fx)
        layout_items = self._layout_items_for_model(model)
        self._connect_fx_distances = compute_key_radial_distances(layout_items)
        self._connect_fx_m_keys = compute_center_m_key_ids(layout_items)
        self._connect_fx_active = True
        self._connect_fx_epoch = epoch
        self._connect_fx_saved_main = saved_main
        self._connect_fx_start_ts = time.monotonic()
        self._connect_fx_last_uniform = None
        self._connect_fx_last_map = None
        self._connect_fx_resuming = False
        self._connect_fx_last_brightness = None
        try:
            self.lighting.stream_uniform_rgb((0, 0, 0))
            self._connect_fx_last_uniform = (0, 0, 0)
        except OSError as exc:
            self._drop_transport()
            self.connection_lost.emit(str(exc))
            return
        except (ValueError, TimeoutError):
            self._stop_connect_fx(restore=True, emit_done=True)
            return
        self._connect_fx_timer.start()

    def _tick_connect_fx(self) -> None:
        if not self._connect_fx_active or not self.transport:
            self._stop_connect_fx(restore=False, emit_done=True)
            return
        elapsed = time.monotonic() - self._connect_fx_start_ts
        uniform, per_key = render_connect_wave_frame(
            self._connect_fx_distances, elapsed, self._connect_fx_m_keys
        )
        if uniform is None and per_key is None:
            saved = self._connect_fx_saved_main
            if saved is not None:
                started = time.monotonic()
                try:
                    actual = self.lighting.resume_main_rgb(saved)
                except OSError as exc:
                    self._drop_transport()
                    self.connection_lost.emit(str(exc))
                    return
                except (ValueError, TimeoutError):
                    self._stop_connect_fx(restore=True, emit_done=True)
                    return
                print(f'[connect-rgb] configuration verified in {(time.monotonic()-started)*1000:.1f} ms; '
                      f'timer lateness={max(0,elapsed-CONNECT_FX_TOTAL_S)*1000:.1f} ms; '
                      f'effect={actual.effect}; brightness={actual.brightness}; LED output not measured', flush=True)
                self._stop_connect_fx(restore=False, emit_done=True)
                return
            self._stop_connect_fx(restore=True, emit_done=True)
            return
        try:
            if uniform is not None:
                if uniform != self._connect_fx_last_uniform:
                    self.lighting.stream_uniform_rgb(uniform)
                    self._connect_fx_last_uniform = uniform
                    self._connect_fx_last_map = None
            elif per_key is not None and per_key != self._connect_fx_last_map:
                self.lighting.stream_live_rgb(per_key)
                self._connect_fx_last_map = dict(per_key)
                self._connect_fx_last_uniform = None
        except OSError as exc:
            self._drop_transport()
            self.connection_lost.emit(str(exc))
        except (ValueError, TimeoutError):
            self._stop_connect_fx(restore=True, emit_done=True)

    def _drop_transport(self) -> None:
        self._stop_connect_fx(restore=False, emit_done=False)
        self._spotlight_active = False
        self._spotlight_saved_main = None
        self._spotlight_lit.clear()
        self._stop_mural_internal(restore=False)
        if self._poll_timer is not None:
            self._poll_timer.stop()
        self.lighting.detach()
        if self.transport is not None:
            try:
                self.transport.close()
            except OSError:
                pass
            self.transport = None

    @Slot(int)
    def start_mural(self, gen: int) -> None:
        """Take exclusive lighting ownership for Mural streaming, saving previous MainRgb."""
        if not self.transport:
            self.mural_state_changed.emit(False, "Teclado desconectado.")
            return
        # Stop connect wave / spotlight first without losing saved baseline
        saved_main: MainRgb | None = None
        if self._connect_fx_active:
            saved_main = self._connect_fx_saved_main
            self._stop_connect_fx(restore=False, emit_done=True)
        if self._spotlight_active:
            if saved_main is None:
                saved_main = self._spotlight_saved_main
            self._spotlight_active = False
            self._spotlight_saved_main = None
            self._spotlight_lit.clear()
        if saved_main is None:
            try:
                saved_main = self.lighting.read_main_rgb()
            except (OSError, ValueError, TimeoutError):
                saved_main = self.lighting.state.hardware_setting
        self._mural_gen = gen
        self._mural_saved_main = saved_main
        self._mural_last_sent = None
        self._mural_last_sent_ts = 0.0
        self._mural_active = True
        self.mural_state_changed.emit(True, "Mural ativo (streaming em RAM via 0x08/0x01 · 0x08/0x02).")

    @Slot(int)
    def stop_mural(self, gen: int) -> None:
        if gen != 0 and gen != self._mural_gen and not self._mural_active:
            return
        self._stop_mural_internal(restore=True)

    @Slot()
    def _flush_mural_frame(self) -> None:
        with self._mural_lock:
            item = self._mural_pending_frame
            dropped = self._mural_dropped_pending
            self._mural_pending_frame = None
            self._mural_dropped_pending = 0
            self._mural_flush_scheduled = False
        if item is None or not self._mural_active or not self.transport:
            return
        gen, key_colors, keepalive_s = item
        if gen != self._mural_gen:
            return
        now = time.monotonic()
        if (
            self._mural_last_sent is not None
            and key_colors == self._mural_last_sent
            and (now - self._mural_last_sent_ts) < keepalive_s
        ):
            self.mural_frame_sent.emit(gen, 0, dropped)
            return
        try:
            uniform = is_uniform_color_map(key_colors)
            if uniform is not None:
                sent_frames = self.lighting.stream_uniform_rgb(uniform)
            else:
                sent_frames = self.lighting.stream_live_rgb(key_colors)
            self._mural_last_sent = dict(key_colors)
            self._mural_last_sent_ts = now
            self.mural_frame_sent.emit(gen, sent_frames, dropped)
        except OSError as exc:
            self._drop_transport()
            self.connection_lost.emit(str(exc))
        except (ValueError, TimeoutError):
            pass

    @Slot(list, list)
    def set_physical_spotlight(self, selected_ids: list[int], all_key_ids: list[int]) -> None:
        """Stream volatile RAM spotlight via 0x08/0x01 (skipped while Mural or connect wave owns lighting)."""
        if not self.transport or self._mural_active or self._connect_fx_active:
            return
        if not selected_ids:
            self.clear_physical_spotlight()
            return
        sel_set = set(selected_ids)
        try:
            if not self._spotlight_active:
                self._spotlight_saved_main = self.lighting.read_main_rgb()
                self._spotlight_active = True
            frame_map = {
                kid: (255, 255, 255) if kid in sel_set else (0, 0, 0)
                for kid in all_key_ids
            }
            self.lighting.stream_live_rgb(frame_map)
            self._spotlight_lit = set(sel_set)
        except (OSError, ValueError, TimeoutError):
            pass

    @Slot()
    def clear_physical_spotlight(self) -> None:
        """Restore the physical keyboard's original RGB effect after RAM spotlight."""
        if not self._spotlight_active:
            return
        saved_main = self._spotlight_saved_main
        self._spotlight_active = False
        self._spotlight_saved_main = None
        self._spotlight_lit.clear()
        if not self._mural_active:
            self._restore_main_rgb_best_effort(saved_main)

    @Slot(int, object, list, bool)
    def activate_custom_rgb(
        self, epoch: int, brightness: object, all_key_ids: list[int], is_persist: bool = False
    ) -> None:
        """Switch keyboard to CustomMode (ID 19) via 0x04/0x02 (+ optional brightness) and read all keys."""
        if not self.transport:
            self.rgb_error.emit(epoch, "write", "Teclado desconectado.")
            return
        if self._connect_fx_active:
            self._stop_connect_fx(restore=False, emit_done=True)
        if self._mural_active:
            self._stop_mural_internal(restore=False)
        if self._spotlight_active:
            self._spotlight_active = False
            self._spotlight_saved_main = None
            self._spotlight_lit.clear()
        try:
            br = int(brightness) if brightness is not None else None
            actual = self.lighting.activate_custom_mode(br)
            colors = self.lighting.read_custom_keys(all_key_ids) if all_key_ids else {}
        except OSError as exc:
            self._handle_io_error(epoch, "write", exc)
        except (ValueError, TimeoutError) as exc:
            self.rgb_error.emit(epoch, "write", str(exc))
        else:
            self.rgb_saved.emit(epoch, actual, is_persist)
            if colors:
                self.custom_rgb_loaded.emit(epoch, colors)

    @Slot(int, list)
    def read_custom_rgb(self, epoch: int, all_key_ids: list[int]) -> None:
        if not self.transport:
            self.custom_rgb_error.emit(epoch, "Teclado desconectado.")
            return
        try:
            colors = self.lighting.read_custom_keys(all_key_ids)
        except (OSError, ValueError, TimeoutError) as exc:
            self.custom_rgb_error.emit(epoch, str(exc))
        else:
            self.custom_rgb_loaded.emit(epoch, colors)

    @Slot(int, object)
    def write_custom_rgb(self, epoch: int, key_colors: dict[int, tuple[int, int, int]]) -> None:
        if not self.transport:
            self.custom_rgb_error.emit(epoch, "Teclado desconectado.")
            return
        if not key_colors:
            return
        if self._connect_fx_active:
            self._stop_connect_fx(restore=False, emit_done=True)
        if self._mural_active:
            self._stop_mural_internal(restore=False)
        try:
            hw = self.lighting.state.hardware_setting
            if hw is None or hw.effect != CUSTOM_EFFECT_ID:
                self.lighting.activate_custom_mode(None)
            result = self.lighting.write_custom_keys_checked(key_colors, retries=1)
        except (OSError, ValueError, TimeoutError) as exc:
            self.custom_rgb_error.emit(epoch, str(exc))
        else:
            self.custom_rgb_saved.emit(epoch, result)

    @Slot(int, int, int, list)
    def read_keymap_layer(self, epoch: int, layer: int, system: int, key_ids: list[int]) -> None:
        if not self.transport:
            self.keymap_error.emit(epoch, layer, system, "Teclado desconectado.")
            return
        try:
            codes = get_keymaps(self.transport, key_ids, layer=layer, system=system)
        except (OSError, ValueError, TimeoutError) as exc:
            self.keymap_error.emit(epoch, layer, system, str(exc))
        else:
            self.keymap_loaded.emit(epoch, layer, system, codes)

    @Slot(int, int, int, object)
    def write_keymap_entries(self, epoch: int, layer: int, system: int, key_codes: dict[int, int]) -> None:
        if not self.transport:
            self.keymap_error.emit(epoch, layer, system, "Teclado desconectado.")
            return
        if not key_codes:
            return
        try:
            confirmed = set_keymaps(self.transport, key_codes, layer=layer, system=system, verify=True)
        except (OSError, ValueError, TimeoutError) as exc:
            self.keymap_error.emit(epoch, layer, system, str(exc))
        else:
            self.keymap_saved.emit(epoch, layer, system, confirmed)

    @Slot(int, int, int, list)
    def reset_keymap(self, epoch: int, layer: int, system: int, key_ids: list[int]) -> None:
        if not self.transport:
            self.keymap_error.emit(epoch, layer, system, "Teclado desconectado.")
            return
        try:
            reset_keymap_layer(self.transport, layer=layer, system=system)
            time.sleep(0.08)
            codes = get_keymaps(self.transport, key_ids, layer=layer, system=system)
        except (OSError, ValueError, TimeoutError) as exc:
            self.keymap_error.emit(epoch, layer, system, str(exc))
        else:
            self.keymap_loaded.emit(epoch, layer, system, codes)

    def _layout_items_for_model(self, model: int | None = None) -> list[dict]:
        code = model if model in MODEL_NAMES else self._model_code
        if code not in MODEL_NAMES:
            code = 0x110000000064
        _, filename, _ = MODEL_NAMES[code]
        return json.loads(resources.files("m68he").joinpath(filename).read_text("utf-8"))

    def _layout_key_ids_for_model(self, model: int | None = None) -> list[int]:
        return [int(k["id"]) for k in self._layout_items_for_model(model)]

    @Slot(int, int, bool)
    def switch_profile(self, epoch: int, profile_id: int, enter_custom: bool = False) -> None:
        """Switch active onboard profile via 0x10/0x00 [profile_id], verify via 0x90/0x00, and read RGB."""
        if not self.transport:
            self.profile_error.emit(epoch, "Teclado desconectado.")
            return
        if self._connect_fx_active:
            self._stop_connect_fx(restore=False, emit_done=True)
        if self._mural_active:
            self._stop_mural_internal(restore=False)
        if self._spotlight_active:
            self._spotlight_active = False
            self._spotlight_saved_main = None
            self._spotlight_lit.clear()
        try:
            actual = set_active_profile(self.transport, profile_id, verify=True)
            if enter_custom:
                main_rgb = self.lighting.activate_custom_mode(None)
            else:
                main_rgb = self.lighting.read_main_rgb()
            custom_colors = (
                self.lighting.read_custom_keys(self._layout_key_ids_for_model())
                if main_rgb.effect == CUSTOM_EFFECT_ID
                else None
            )
        except (OSError, ValueError, TimeoutError) as exc:
            self.profile_error.emit(epoch, str(exc))
        else:
            self.profile_changed.emit(epoch, actual, main_rgb, enter_custom)
            if custom_colors is not None:
                self.custom_rgb_loaded.emit(epoch, custom_colors)

    @Slot(int, object)
    def connect_device(self, epoch: int, dev: DeviceInfo) -> None:
        self._ensure_poll_timer()
        self._drop_transport()
        try:
            transport = HidTransport(dev, on_report=self._emit_report)
            transport.open()
            self.transport = transport
            model = get_model_code(transport)
            self._model_code = model
            firmware = exchange(transport, 0x82, 0x02, bytes(2)).data.hex(" ").upper()
            self.lighting.attach(transport)
            try:
                self.features = self.lighting.read_device_features()
            except (OSError, ValueError, TimeoutError):
                self.features = DeviceFeatures()
        except (OSError, ValueError, TimeoutError) as exc:
            self._drop_transport()
            self.connect_failed.emit(str(exc))
            return

        if self._poll_timer is not None:
            self._poll_timer.start()
        self.connected.emit(epoch, dev, model, firmware, self.features)

        # Read active onboard profile via 0x90/0x00 (read-only) right away.
        try:
            active_profile = get_active_profile(transport)
        except (OSError, ValueError, TimeoutError):
            pass
        else:
            self.profile_loaded.emit(epoch, active_profile)

        # Read initial RGB state right after connecting (read-only 84/01, never writes).
        setting: MainRgb | None = None
        try:
            setting = self.lighting.read_main_rgb()
        except (OSError, ValueError, TimeoutError) as exc:
            self.rgb_error.emit(epoch, "read", str(exc))
        else:
            self.rgb_loaded.emit(epoch, setting)

        # If keyboard is already in CustomMode (ID 19), load all 69 key colors IMMEDIATELY
        # via 0x86/0x00 (~35ms) before bulk actuation reads queue up on this worker thread.
        if setting is not None and setting.effect == CUSTOM_EFFECT_ID:
            try:
                custom_colors = self.lighting.read_custom_keys(self._layout_key_ids_for_model(model))
            except (OSError, ValueError, TimeoutError) as exc:
                self.custom_rgb_error.emit(epoch, str(exc))
            else:
                self.custom_rgb_loaded.emit(epoch, custom_colors)

        # Play volatile RAM emerald center-out handshake wave, then restore saved lighting.
        self._start_connect_fx(epoch, model, setting)

    @Slot()
    def disconnect_device(self) -> None:
        self._stop_connect_fx(restore=True, emit_done=False)
        self._stop_mural_internal(restore=True)
        self.clear_physical_spotlight()
        self._drop_transport()
        self.disconnected.emit("Teclado desconectado.")

    @Slot()
    def shutdown(self) -> None:
        self._stop_connect_fx(restore=True, emit_done=False)
        self._stop_mural_internal(restore=True)
        self.clear_physical_spotlight()
        self._drop_transport()

    @Slot(int)
    def read_rgb(self, epoch: int) -> None:
        if not self.transport:
            self.rgb_error.emit(epoch, "read", "Teclado desconectado.")
            return
        if self._connect_fx_active:
            self._stop_connect_fx(restore=True, emit_done=True)
        if self._mural_active:
            self._stop_mural_internal(restore=False)
        if self._spotlight_active:
            self.clear_physical_spotlight()
        try:
            setting = self.lighting.read_main_rgb()
            custom_colors = (
                self.lighting.read_custom_keys(self._layout_key_ids_for_model())
                if setting.effect == CUSTOM_EFFECT_ID
                else None
            )
            try:
                active_profile = get_active_profile(self.transport)
            except (OSError, ValueError, TimeoutError):
                active_profile = None
        except OSError as exc:
            self._handle_io_error(epoch, "read", exc)
        except (ValueError, TimeoutError) as exc:
            self.rgb_error.emit(epoch, "read", str(exc))
        else:
            if active_profile is not None:
                self.profile_loaded.emit(epoch, active_profile)
            self.rgb_loaded.emit(epoch, setting)
            if custom_colors is not None:
                self.custom_rgb_loaded.emit(epoch, custom_colors)

    @Slot(int, object, bool)
    def apply_rgb(self, epoch: int, setting: MainRgb, is_persist: bool = True) -> None:
        if not self.transport:
            self.rgb_error.emit(epoch, "write", "Teclado desconectado.")
            return
        if self._connect_fx_active:
            self._stop_connect_fx(restore=False, emit_done=True)
        if self._mural_active:
            self._stop_mural_internal(restore=False)
        if self._spotlight_active:
            self._spotlight_active = False
            self._spotlight_saved_main = None
            self._spotlight_lit.clear()
        try:
            actual = self.lighting.apply_main_rgb(setting)
        except OSError as exc:
            if "readback" in str(exc).lower() or "staged" in str(exc).lower():
                self.rgb_error.emit(epoch, "write", str(exc))
                try:
                    refreshed = self.lighting.read_main_rgb()
                    self.rgb_loaded.emit(epoch, refreshed)
                except (OSError, ValueError, TimeoutError):
                    pass
            else:
                self._handle_io_error(epoch, "write", exc)
        except (ValueError, TimeoutError) as exc:
            self.rgb_error.emit(epoch, "write", str(exc))
            try:
                refreshed = self.lighting.read_main_rgb()
                self.rgb_loaded.emit(epoch, refreshed)
            except (OSError, ValueError, TimeoutError):
                pass
        else:
            self.rgb_saved.emit(epoch, actual, is_persist)

    @Slot(list)
    def read_all_keys(self, key_ids: list[int]) -> None:
        if not self.transport:
            self.bulk_finished.emit(0, len(key_ids), "Teclado desconectado.")
            return
        if self._connect_fx_active:
            self._stop_connect_fx(restore=True, emit_done=False)
        total = len(key_ids)
        read_ok = 0
        try:
            for idx, kid in enumerate(key_ids, start=1):
                if not self.transport:
                    break
                travel = get_key_travel(self.transport, kid)
                rapid = get_rapid_trigger(self.transport, kid)
                self.key_state_read.emit(kid, travel, rapid)
                read_ok += 1
                if idx % 8 == 0 or idx == total:
                    self.bulk_progress.emit(idx, total)
        except (OSError, ValueError, TimeoutError) as exc:
            self.bulk_finished.emit(read_ok, total, str(exc))
        else:
            self.bulk_finished.emit(read_ok, total, "")

    @Slot(list)
    def read_keys(self, key_ids: list[int]) -> None:
        if not self.transport:
            self.keys_read_finished.emit(key_ids, "Teclado desconectado.")
            return
        try:
            for kid in key_ids:
                travel = get_key_travel(self.transport, kid)
                rapid = get_rapid_trigger(self.transport, kid)
                self.key_state_read.emit(kid, travel, rapid)
        except (OSError, ValueError, TimeoutError) as exc:
            self.keys_read_finished.emit(key_ids, str(exc))
        else:
            self.keys_read_finished.emit(key_ids, "")

    @Slot(list, int)
    def save_travel(self, key_ids: list[int], target: int) -> None:
        if not self.transport:
            self.travel_saved.emit(key_ids, target, 0, "Teclado desconectado.")
            return
        confirmed = 0
        try:
            for kid in key_ids:
                actual = set_key_travel(self.transport, kid, target)
                self.key_state_read.emit(kid, actual, None)
                confirmed += 1
        except (OSError, ValueError, TimeoutError) as exc:
            self.travel_saved.emit(key_ids, target, confirmed, str(exc))
        else:
            self.travel_saved.emit(key_ids, target, confirmed, "")

    @Slot(list, object)
    def save_rapid(self, key_ids: list[int], setting: RapidTrigger) -> None:
        if not self.transport:
            self.rapid_saved.emit(key_ids, setting, 0, "Teclado desconectado.")
            return
        confirmed = 0
        try:
            for kid in key_ids:
                actual = set_rapid_trigger(self.transport, kid, setting)
                self.key_state_read.emit(kid, -1, actual)
                confirmed += 1
        except (OSError, ValueError, TimeoutError) as exc:
            self.rapid_saved.emit(key_ids, setting, confirmed, str(exc))
        else:
            self.rapid_saved.emit(key_ids, setting, confirmed, "")

    def _poll_incoming(self) -> None:
        if not self.transport:
            return
        try:
            for _ in range(10):
                if not self.transport.read():
                    break
        except OSError as exc:
            self._drop_transport()
            self.connection_lost.emit(str(exc))

    def _handle_io_error(self, epoch: int, op: str, exc: OSError) -> None:
        self._drop_transport()
        self.rgb_error.emit(epoch, op, str(exc))
        self.connection_lost.emit(str(exc))


class WelcomePointerForwarder(QObject):
    """Forward background clicks while leaving the Qt controls in charge."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        window = self.parent()
        if (event.type() != QEvent.Type.MouseButtonPress or not isinstance(watched, QWidget)
                or watched.window() is not window or event.button() != Qt.MouseButton.LeftButton
                or not window._is_boot_active() or window._welcome_web is None
                or window.welcome_background.currentWidget() is not window._welcome_web):
            return False
        global_pos = event.globalPosition().toPoint()
        origin = window._boot_screen.childAt(window._boot_screen.mapFromGlobal(global_pos))
        if origin is not watched:
            return False
        widget = watched
        while widget is not None and widget is not window:
            if isinstance(widget, (QAbstractButton, QLineEdit, QPlainTextEdit, AnimatedDeviceCard)):
                return False
            widget = widget.parentWidget()
        pos = window._welcome_web.mapFromGlobal(global_pos)
        if window._welcome_web.rect().contains(pos):
            from .web_background import forward_mouse_press
            forward_mouse_press(window._welcome_web, pos.x(), pos.y())
        return False


class MainWindow(QMainWindow):
    _req_saved_profile = Signal(str, object, list)
    _req_connect = Signal(int, object)
    _req_disconnect = Signal()
    _req_read_rgb = Signal(int)
    _req_apply_rgb = Signal(int, object, bool)
    _req_activate_custom_rgb = Signal(int, object, list, bool)
    _req_read_custom_rgb = Signal(int, list)
    _req_write_custom_rgb = Signal(int, object)
    _req_read_keymap = Signal(int, int, int, list)
    _req_write_keymap = Signal(int, int, int, object)
    _req_reset_keymap = Signal(int, int, int, list)
    _req_switch_profile = Signal(int, int, bool)
    _req_start_mural = Signal(int)
    _req_stop_mural = Signal(int)
    _req_set_spotlight = Signal(list, list)
    _req_clear_spotlight = Signal()
    _req_read_all_keys = Signal(list)
    _req_read_keys = Signal(list)
    _req_save_travel = Signal(list, int)
    _req_save_rapid = Signal(list, object)

    SPOTLIGHT_ROUTES = {"parameters", "basic", "advanced", "macro"}

    NAV = [
        ("Efeitos de iluminação", "ILUMINAÇÃO", [("RGB", "rgb"), ("Mural", "mural")]),
        ("Remapeamento de teclas", "REMAPEAMENTO", [("Chave básica", "basic"), ("Chave avançada", "advanced"), ("Configuração de macro", "macro")]),
        ("Eixo magnético", "EIXO MAGNÉTICO", [("Configurações de parâmetros", "parameters")]),
        ("Personalização", "PERSONALIZAÇÃO", [("Temas", "themes")]),
        ("Outros", "DISPOSITIVO", [
            ("Funções básicas", "functions"),
            ("Visão geral do dispositivo", "device_info"),
            ("Gerenciamento de configurações", "profiles"),
            ("Monitor HID", "monitor"),
        ]),
    ]

    PAGE_TITLES = {
        "rgb": "Configurações RGB",
        "mural": "Mural",
        "basic": "Botões personalizáveis — Chave básica",
        "advanced": "Chave avançada",
        "macro": "Configuração de macro",
        "parameters": "Configurações de parâmetros",
        "themes": "Temas da interface",
        "functions": "Funções básicas",
        "device_info": "Visão geral do dispositivo",
        "profiles": "Gerenciamento de configurações",
        "monitor": "Monitor HID",
    }

    def __init__(self, initial_theme_id: str | None = None) -> None:
        super().__init__()
        self._startup_pending = False
        self._input_filter_installed = False
        self._startup_screen = None
        self._preparation = None
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowSystemMenuHint
        )
        self.setWindowTitle("M68 HE Control")
        icon = load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
        self.resize(1340, 840)
        self.setMinimumSize(1100, 700)

        self._theme: ThemeSpec = get_theme(initial_theme_id or load_saved_theme_id())
        self._connected = False
        self._connecting = False
        self.devices: list[DeviceInfo] = []
        self.model: int | None = None
        self.firmware_hex: str = "—"
        self.selected_keys: list[int] = []
        self._syncing_inputs = False
        self._syncing_rgb = False
        self._tx_count = 0
        self._rx_count = 0
        self._current_route = "parameters"
        self._nav_history: list[str] = []
        self._nav_index: int = -1
        self._sidebar_collapsed = False
        self._sidebar_full_width = TOKENS.sidebar_width
        self._sidebar_anim = QVariantAnimation(self)
        self._sidebar_anim.setDuration(motion_duration(TOKENS.motion_medium))
        self._sidebar_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._page_title_labels: list[QLabel] = []
        self._drawer_chevrons: list[QLabel] = []
        self._animated_tabs: list[AnimatedTabWidget] = []
        self._connect_modal: ConnectionRequiredOverlay | None = None
        self._connect_gated_widgets: dict[QWidget, tuple[str, bool]] = {}
        self._theme_menu_actions: dict[str, QAction] = {}
        self._resize_margin = 6
        self._edge_cursor_active = False
        self._mural_current_stops: list[tuple[float, str]] = [
            (0.0, "#123b56"), (0.45, "#155e63"), (0.78, "#1d4ed8"), (1.0, "#3b1d5a"),
        ]

        # RGB state (preserved across page switches; never auto-writes on page open)
        self._rgb_hardware: MainRgb | None = None
        self._rgb_saved_baseline: MainRgb | None = None
        self._rgb_pending_live: MainRgb | None = None
        self._rgb_busy = False
        self._rgb_effect_id = 2
        self._rgb_random_flag = True
        self._rgb_color = QColor(255, 0, 0)
        self._rgb_brightness_val = 15
        self._rgb_speed_val = 1
        self._rgb_has_hardware_read = False

        self._rgb_live_timer = QTimer(self)
        self._rgb_live_timer.setSingleShot(True)
        self._rgb_live_timer.setInterval(95)
        self._rgb_live_timer.timeout.connect(self._apply_rgb_live)

        # Custom per-key RGB editor state (ID 19) — strict epoch + honest readback state machine
        self._rgb_epoch: int = 1
        self._custom_loaded_from_hw: bool = False
        self._custom_busy: bool = False
        self._custom_key_colors: dict[int, tuple[int, int, int]] = {}
        self._custom_saved_baseline: dict[int, tuple[int, int, int]] | None = None
        self._custom_dirty_keys: dict[int, tuple[int, int, int]] = {}
        self._custom_last_result: CustomRgbWriteResult | None = None
        self._custom_tool: str = "brush"  # "brush" | "eraser"
        self._custom_paint_timer = QTimer(self)
        self._custom_paint_timer.setSingleShot(True)
        self._custom_paint_timer.setInterval(180)
        self._custom_paint_timer.timeout.connect(self._flush_custom_rgb_writes)

        # Onboard profiles state (0x90/0x00 read, 0x10/0x00 switch: 0=Fn+X, 1=Fn+C, 2=Fn+V)
        self._saved_profile_pending = None
        self._profile_loading = None
        self._saved_profile_active = None
        self._saved_profile_selected = None
        self._saved_profile_selects = []
        self._layout_status_labels = []
        self._detected_input_layout = None
        self._layout_auto_attempt = None
        self._layout_connection_generation = 0
        self._profile_background_config = {"kind": "none", "reduced_motion": False}
        self._active_profile: int | None = None
        self._profile_busy: bool = False
        self._profile_cards: dict[int, tuple[QFrame, QLabel, QPushButton]] = {}

        # Keymap / Basic Key state (Priority 2: 3 visible layers x Win/Mac, isolated per layer/system)
        self._keymap_epoch: int = 1
        self._keymap_layer: int = int(KeymapLayer.NORMAL)
        self._keymap_system: int = int(KeymapSystem.WINDOWS)
        self._keymap_busy: bool = False
        self._keymap_baselines: dict[tuple[int, int], dict[int, int]] = {}
        self._keymap_drafts: dict[tuple[int, int], dict[int, int]] = {}
        self._keymap_test_active: bool = False

        # Mural engine state (Priority 3)
        self._device_features: DeviceFeatures = DeviceFeatures()
        self._mural_strategy: MuralStrategy = select_mural_strategy(self._device_features)
        self._mural_source = MediaFrameSource()
        self._mural_settings = MuralSettings()
        self._mural_crop = MuralCrop()
        self._mural_stats = MuralStats(strategy=self._mural_strategy)
        self._mural_streaming: bool = False
        self._mural_gen: int = 0
        self._mural_setups: list[MuralSetup] = load_mural_setups()
        self._mural_last_key_colors: dict[int, tuple[int, int, int]] = {}
        self._mural_key_rects: list = []
        self._mural_fps_frames: int = 0
        self._mural_fps_t0: float = time.monotonic()
        self._mural_screen_permission_denied: bool = False
        self._mural_screen_index: int = 0
        self._mural_timer = QTimer(self)
        self._mural_timer.setInterval(33)
        self._mural_timer.timeout.connect(self._tick_mural_frame)

        self.nav_buttons: dict[str, QPushButton] = {}
        self.nav_heading_labels: list[tuple[QLabel, str, str]] = []
        self.pages: dict[str, QWidget] = {}
        self._theme_cards: dict[str, tuple[QFrame, QLabel, QPushButton]] = {}
        self._setup_hid_worker()
        self._build()
        self._welcome_pointer_filter = WelcomePointerForwarder(self)
        for widget in [self._boot_screen, *self._boot_screen.findChildren(QWidget)]:
            widget.installEventFilter(self._welcome_pointer_filter)
        self.apply_theme(self._theme.theme_id, persist=False)
        self.refresh_devices()
        self._sync_profile_ui()
        self._sync_rgb_ui_state()

        # Periodic lightweight scan while disconnected for seamless reconnection
        self.scan_timer = QTimer(self)
        self.scan_timer.setInterval(2500)
        self.scan_timer.timeout.connect(self._scan_if_disconnected)
        self.scan_timer.start()
        self._welcome_restore_scheduled = False
        self._setup_background_service()

    def _setup_hid_worker(self) -> None:
        self._hid_thread = QThread(self)
        self._worker = HidWorker()
        self._worker.moveToThread(self._hid_thread)

        self._req_connect.connect(self._worker.connect_device)
        self._req_disconnect.connect(self._worker.disconnect_device)
        self._req_read_rgb.connect(self._worker.read_rgb)
        self._req_apply_rgb.connect(self._worker.apply_rgb)
        self._req_activate_custom_rgb.connect(self._worker.activate_custom_rgb)
        self._req_read_custom_rgb.connect(self._worker.read_custom_rgb)
        self._req_write_custom_rgb.connect(self._worker.write_custom_rgb)
        self._req_read_keymap.connect(self._worker.read_keymap_layer)
        self._req_write_keymap.connect(self._worker.write_keymap_entries)
        self._req_reset_keymap.connect(self._worker.reset_keymap)
        self._req_saved_profile.connect(self._worker.saved_profile_operation)
        self._worker.saved_profile_done.connect(self._saved_profile_finished)
        self._worker.saved_profile_progress.connect(self._saved_profile_progress)
        self._req_switch_profile.connect(self._worker.switch_profile)
        self._req_start_mural.connect(self._worker.start_mural)
        self._req_stop_mural.connect(self._worker.stop_mural)
        self._req_set_spotlight.connect(self._worker.set_physical_spotlight)
        self._req_clear_spotlight.connect(self._worker.clear_physical_spotlight)
        self._req_read_all_keys.connect(self._worker.read_all_keys)
        self._req_read_keys.connect(self._worker.read_keys)
        self._req_save_travel.connect(self._worker.save_travel)
        self._req_save_rapid.connect(self._worker.save_rapid)

        self._worker.report_logged.connect(self._on_report)
        self._worker.connected.connect(self._on_worker_connected)
        self._worker.connect_fx_finished.connect(self._on_connect_fx_finished)
        self._worker.connect_failed.connect(self._on_worker_connect_failed)
        self._worker.disconnected.connect(self._on_worker_disconnected)
        self._worker.connection_lost.connect(self._on_worker_connection_lost)
        self._worker.rgb_loaded.connect(self._on_rgb_loaded)
        self._worker.rgb_saved.connect(self._on_rgb_saved)
        self._worker.rgb_error.connect(self._on_rgb_error)
        self._worker.custom_rgb_loaded.connect(self._on_custom_rgb_loaded)
        self._worker.custom_rgb_saved.connect(self._on_custom_rgb_saved)
        self._worker.custom_rgb_error.connect(self._on_custom_rgb_error)
        self._worker.keymap_loaded.connect(self._on_keymap_loaded)
        self._worker.keymap_saved.connect(self._on_keymap_saved)
        self._worker.keymap_error.connect(self._on_keymap_error)
        self._worker.profile_loaded.connect(self._on_profile_loaded)
        self._worker.profile_changed.connect(self._on_profile_changed)
        self._worker.profile_error.connect(self._on_profile_error)
        self._worker.mural_state_changed.connect(self._on_mural_state_changed)
        self._worker.mural_frame_sent.connect(self._on_mural_frame_sent)
        self._worker.key_state_read.connect(self._on_key_state_read)
        self._worker.bulk_progress.connect(self._on_bulk_progress)
        self._worker.bulk_finished.connect(self._on_bulk_finished)
        self._worker.keys_read_finished.connect(self._on_keys_read_finished)
        self._worker.travel_saved.connect(self._on_travel_saved)
        self._worker.rapid_saved.connect(self._on_rapid_saved)

        self._hid_thread.start()
        self._input_layout_timer = QTimer(self)
        self._input_layout_timer.setInterval(1000)
        self._input_layout_timer.timeout.connect(self._poll_input_layout)
        self._input_layout_timer.start()
        QTimer.singleShot(0, lambda: self._poll_input_layout(force=True))

    def _setup_background_service(self):
        self._quitting = False
        from .profile_shortcuts import GlobalProfileShortcuts
        self._global_shortcuts = GlobalProfileShortcuts(self)
        self._global_shortcuts.activated.connect(self._activate_profile_shortcut)
        self._global_shortcuts.configure(self._saved_profiles.values())
        self._tray = QSystemTrayIcon(load_app_icon(), self)
        self._tray.setToolTip('M68 HE Control')
        from .tray_loading import TrayLoading
        self._tray_loading = TrayLoading(self._tray, self)
        self._tray_menu = QMenu(self)
        self._tray_menu.addAction('Open M68HE', self._open_from_tray)
        self._tray_menu.addSeparator()
        self._tray_menu.addAction('Quit', self._quit_from_tray)
        self._tray.setContextMenu(self._tray_menu)
        self._tray.activated.connect(self._tray_activated)
        self._tray.show()
        from .tray_loading import TrayLoading
        self._tray_loading = TrayLoading(self._tray, self)
        if self._global_shortcuts.errors:
            self.statusBar().showMessage('; '.join(self._global_shortcuts.errors))


    def _build(self) -> None:
        from .profile_background import ProfileBackgroundPage
        root = ProfileBackgroundPage(global_canvas=True)
        root.set_theme(self._theme)
        root.set_animation_enabled(False)
        root.setObjectName("window-shell")
        self._window_shell = root
        self.setCentralWidget(root)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ── Custom Frameless Window Title Bar (replaces OS/macOS titlebar in all themes) ──
        self.titlebar = CustomTitleBar(self)
        self.titlebar.back_btn.clicked.connect(self._navigate_back)
        self.titlebar.forward_btn.clicked.connect(self._navigate_forward)
        self.titlebar.sidebar_btn.clicked.connect(self._toggle_sidebar)
        self._populate_titlebar_menus()
        self._install_shortcuts()
        root_layout.addWidget(self.titlebar)

        # ── Root Mode Stack: Index 0 = Full-Window Boot Screen, Index 1 = Workbench ──
        self._root_mode_stack = AnimatedStackedWidget()
        self._boot_screen = self._build_boot_screen()
        self._root_mode_stack.addWidget(self._boot_screen)

        self._workbench_shell = QWidget()
        self._workbench_assembly = _WorkbenchAssemblyOverlay(self._root_mode_stack)
        self._workbench_assembly_animation = QVariantAnimation(self)
        self._workbench_assembly_animation.setDuration(750)
        self._workbench_assembly_animation.setStartValue(0.0)
        self._workbench_assembly_animation.setEndValue(1.0)
        self._workbench_assembly_animation.valueChanged.connect(self._workbench_assembly.set_progress)
        self._workbench_assembly_animation.finished.connect(self._workbench_assembly.clear)
        wb_lay = QVBoxLayout(self._workbench_shell)
        wb_lay.setContentsMargins(0, 0, 0, 0)
        wb_lay.setSpacing(0)
        self._root_mode_stack.addWidget(self._workbench_shell)
        self._root_mode_stack.currentChanged.connect(lambda index: root.set_animation_enabled(index == self._root_mode_stack.indexOf(self._workbench_shell)))
        root_layout.addWidget(self._root_mode_stack, 1)

        # ── Top Bar (Obsidian full-width topbar; hidden in iOS/Shadcn shell mode) ──
        self.topbar = QFrame()
        self.topbar.setObjectName("topbar")
        self.topbar.setFixedHeight(54)
        top_box = QHBoxLayout(self.topbar)
        top_box.setContentsMargins(18, 0, 18, 0)
        top_box.setSpacing(12)

        emblem = QLabel()
        emblem.setFixedSize(30, 30)
        icon = load_app_icon()
        if not icon.isNull():
            emblem.setPixmap(icon.pixmap(28, 28))
        top_box.addWidget(emblem)

        brand_col = QVBoxLayout()
        brand_col.setContentsMargins(0, 0, 0, 0)
        brand_col.setSpacing(0)
        brand_title = QLabel("M68 HE")
        brand_title.setProperty("role", "brand-title")
        brand_sub = QLabel("CONTROL  ·  HALL EFFECT")
        brand_sub.setProperty("role", "brand-sub")
        brand_col.addWidget(brand_title)
        brand_col.addWidget(brand_sub)
        top_box.addLayout(brand_col)

        top_box.addStretch()

        self.layout_pill = QLabel("Prévia ISO pt-BR · 69 teclas")
        self.layout_pill.setProperty("role", "layout-pill")
        top_box.addWidget(self.layout_pill)

        self.connection_badge = QLabel("● Sem teclado")
        self.connection_badge.setProperty("role", "badge-offline")
        top_box.addWidget(self.connection_badge)

        self.refresh_btn = QPushButton()
        self.refresh_btn.setProperty("role", "top-icon")
        self.refresh_btn.setIcon(make_vector_icon("refresh", self._theme.top_icon_color))
        self.refresh_btn.setToolTip("Atualizar detecção USB/HID")
        self.refresh_btn.clicked.connect(self.refresh_devices)
        top_box.addWidget(self.refresh_btn)

        self.mon_btn = QPushButton()
        self.mon_btn.setProperty("role", "top-icon")
        self.mon_btn.setIcon(make_vector_icon("monitor", self._theme.top_icon_color))
        self.mon_btn.setToolTip("Abrir Monitor HID")
        self.mon_btn.clicked.connect(lambda: self.show_page("monitor"))
        top_box.addWidget(self.mon_btn)

        wb_lay.addWidget(self.topbar)

        # ── Body (Sidebar + Right Column) ──
        body = QWidget()
        body_box = QHBoxLayout(body)
        body_box.setContentsMargins(0, 0, 0, 0)
        body_box.setSpacing(0)
        wb_lay.addWidget(body, 1)

        # ── Sidebar ──
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(self._sidebar_full_width)
        self.sidebar = sidebar
        self._sidebar_anim.valueChanged.connect(self._on_sidebar_anim_step)
        self._sidebar_anim.finished.connect(self._on_sidebar_anim_done)
        # Keep drawer content at its natural height; scroll instead of overlapping
        # the device card and selectors on shorter windows.
        sidebar_scroll = QScrollArea(sidebar)
        sidebar_scroll.setWidgetResizable(True)
        sidebar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sidebar_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        sidebar_content = QWidget()
        sidebar_scroll.setWidget(sidebar_content)
        sidebar_outer = QVBoxLayout(sidebar)
        sidebar_outer.setContentsMargins(0, 0, 0, 0)
        sidebar_outer.setSpacing(0)

        # Unified 56px brand header pinned at top of sidebar (aligns seamlessly with ios-header)
        self.shadcn_brand_header = QFrame(sidebar)
        self.shadcn_brand_header.setObjectName("sidebar-brand-header")
        self.shadcn_brand_header.setFixedHeight(TOKENS.header_height)
        brand_row = QHBoxLayout(self.shadcn_brand_header)
        brand_row.setContentsMargins(14, 0, 14, 0)
        brand_row.setSpacing(10)
        self.shadcn_logo_lbl = QLabel()
        self.shadcn_logo_lbl.setFixedSize(26, 24)
        self.shadcn_logo_lbl.setPixmap(make_m68_logo_pixmap(self._theme.logo_color, 24))
        brand_row.addWidget(self.shadcn_logo_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_txt_col = QVBoxLayout()
        brand_txt_col.setContentsMargins(0, 0, 0, 0)
        brand_txt_col.setSpacing(1)
        brand_txt_col.addStretch(1)
        sh_title = QLabel("M68 Control")
        sh_title.setProperty("role", "shadcn-brand-name")
        sh_sub = QLabel("Precisão em cada tecla.")
        sh_sub.setProperty("role", "shadcn-brand-sub")
        brand_txt_col.addWidget(sh_title)
        brand_txt_col.addWidget(sh_sub)
        brand_txt_col.addStretch(1)
        brand_row.addLayout(brand_txt_col, 1)
        sidebar_outer.addWidget(self.shadcn_brand_header)

        sidebar_outer.addWidget(sidebar_scroll, 1)
        side = QVBoxLayout(sidebar_content)
        side.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        side.setContentsMargins(12, 12, 12, 12)
        side.setSpacing(4)

        # 1) iOS Drawer Header (aligned device card + uniform 34px onboard/local selectors)
        from .profile_controls import _chevron_pixmap
        self.ios_sidebar_header = QWidget()
        ios_sh = QVBoxLayout(self.ios_sidebar_header)
        ios_sh.setContentsMargins(0, TOKENS.space_1, 0, TOKENS.space_2)
        ios_sh.setSpacing(10)

        self.ios_device_button = FluidConnectionButton(theme=self._theme)
        self.ios_device_button.setObjectName("ios-device-btn")
        self.ios_device_button.setFixedHeight(74)
        self.ios_device_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ios_device_button.setToolTip("Clique para conectar ou desconectar o M68 HE")
        self.ios_device_button.clicked.connect(self.toggle_connection)
        ios_dev_lay = QVBoxLayout(self.ios_device_button)
        ios_dev_lay.setContentsMargins(TOKENS.space_2, TOKENS.space_1, TOKENS.space_2, TOKENS.space_1)
        ios_dev_lay.setSpacing(2)
        self.ios_device_title = QLabel("M68 HE")
        self.ios_device_title.setProperty("role", "ios-device-title")
        ios_dev_lay.addWidget(self.ios_device_title)
        self.ios_device_status = QLabel("●  Sem teclado")
        self.ios_device_status.setStyleSheet("color: #8E8E93; font-size: 12px;")
        ios_dev_lay.addWidget(self.ios_device_status)
        self.ios_device_status.hide()
        self.ios_device_layout = QLabel("Disconnected")
        self.ios_device_layout.setProperty("role", "ios-device-layout")
        ios_dev_lay.addWidget(self.ios_device_layout)
        ios_sh.addWidget(self.ios_device_button)

        self.ios_profile_button = QPushButton()
        self.ios_profile_button.setObjectName("ios-profile-btn")
        self.ios_profile_button.setFixedHeight(TOKENS.control_height)
        self.ios_profile_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ios_profile_button.setToolTip("Alternar perfil a bordo gravado na memória do teclado")
        self.ios_profile_button.clicked.connect(lambda: self._open_profile_quick_menu(self.ios_profile_button))
        ios_prof_lay = QHBoxLayout(self.ios_profile_button)
        ios_prof_lay.setContentsMargins(TOKENS.space_3, 0, TOKENS.space_2 + 2, 0)
        ios_prof_lay.setSpacing(TOKENS.space_2)
        self.ios_profile_lbl = QLabel("Configuração a bordo 1")
        self.ios_profile_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.ios_profile_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        ios_prof_chev = QLabel()
        ios_prof_chev.setFixedSize(12, 12)
        ios_prof_chev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ios_prof_chev.setPixmap(_chevron_pixmap(self._theme.text_muted))
        ios_prof_chev.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._drawer_chevrons.append(ios_prof_chev)
        ios_prof_lay.addWidget(self.ios_profile_lbl, 1)
        ios_prof_lay.addWidget(ios_prof_chev, 0, Qt.AlignmentFlag.AlignVCenter)
        ios_sh.addWidget(self.ios_profile_button)
        ios_sh.addWidget(self._make_saved_profile_select())
        ios_sh.addWidget(self._make_layout_status_label())

        side.addWidget(self.ios_sidebar_header)

        # 1b) Shadcn Drawer Header (device card + uniform 34px selectors; brand bar is pinned in unified header above)
        self.shadcn_sidebar_header = QWidget()
        sh_lay = QVBoxLayout(self.shadcn_sidebar_header)
        sh_lay.setContentsMargins(0, TOKENS.space_1, 0, TOKENS.space_2)
        sh_lay.setSpacing(10)

        self.shadcn_device_button = FluidConnectionButton(theme=self._theme)
        self.shadcn_device_button.setObjectName("shadcn-device-card")
        self.shadcn_device_button.setFixedHeight(62)
        self.shadcn_device_button.setStyleSheet("padding: 0px;")
        self.shadcn_device_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shadcn_device_button.setToolTip("Clique para conectar ou desconectar o M68 HE")
        self.shadcn_device_button.clicked.connect(self.toggle_connection)
        sh_dev_lay = QVBoxLayout(self.shadcn_device_button)
        sh_dev_lay.setContentsMargins(TOKENS.space_3, TOKENS.space_2, TOKENS.space_3, TOKENS.space_2)
        sh_dev_lay.setSpacing(2)
        sh_dev_top = QHBoxLayout()
        sh_dev_top.setContentsMargins(0, 0, 0, 0)
        sh_dev_name = QLabel("M68 HE")
        sh_dev_name.setProperty("role", "shadcn-dev-name")
        sh_dev_top.addWidget(sh_dev_name)
        sh_dev_top.addStretch()
        self.shadcn_device_status = QLabel("● Sem teclado")
        self.shadcn_device_status.setStyleSheet("color: #737373; font-size: 11px; font-weight: 600;")
        sh_dev_top.addWidget(self.shadcn_device_status)
        self.shadcn_device_status.hide()
        sh_dev_lay.addLayout(sh_dev_top)
        self.shadcn_device_meta = QLabel("Disconnected")
        self.shadcn_device_meta.setProperty("role", "shadcn-dev-meta")
        sh_dev_lay.addWidget(self.shadcn_device_meta)
        sh_lay.addWidget(self.shadcn_device_button)

        self.shadcn_profile_button = QPushButton()
        self.shadcn_profile_button.setObjectName("shadcn-profile-btn")
        self.shadcn_profile_button.setFixedHeight(TOKENS.control_height)
        self.shadcn_profile_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shadcn_profile_button.setToolTip("Alternar perfil a bordo gravado na memória do teclado")
        self.shadcn_profile_button.clicked.connect(lambda: self._open_profile_quick_menu(self.shadcn_profile_button))
        sh_prof_lay = QHBoxLayout(self.shadcn_profile_button)
        sh_prof_lay.setContentsMargins(TOKENS.space_3, 0, TOKENS.space_2 + 2, 0)
        sh_prof_lay.setSpacing(TOKENS.space_2)
        self.shadcn_profile_lbl = QLabel("Configuração a bordo 1")
        self.shadcn_profile_lbl.setProperty("role", "shadcn-profile-text")
        self.shadcn_profile_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.shadcn_profile_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        sh_prof_chev = QLabel()
        sh_prof_chev.setFixedSize(12, 12)
        sh_prof_chev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sh_prof_chev.setPixmap(_chevron_pixmap(self._theme.text_muted))
        sh_prof_chev.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._drawer_chevrons.append(sh_prof_chev)
        sh_prof_lay.addWidget(self.shadcn_profile_lbl, 1)
        sh_prof_lay.addWidget(sh_prof_chev, 0, Qt.AlignmentFlag.AlignVCenter)
        sh_lay.addWidget(self.shadcn_profile_button)
        sh_lay.addWidget(self._make_saved_profile_select())
        sh_lay.addWidget(self._make_layout_status_label())

        side.addWidget(self.shadcn_sidebar_header)

        # 2) Obsidian Drawer Header (aligned device card + uniform 34px onboard/local selectors)
        self.obsidian_sidebar_header = QWidget()
        obs_sh = QVBoxLayout(self.obsidian_sidebar_header)
        obs_sh.setContentsMargins(0, 0, 0, TOKENS.space_2)
        obs_sh.setSpacing(10)

        self.device_button = FluidConnectionButton(theme=self._theme)
        self.device_button.setObjectName("device-card")
        self.device_button.setFixedHeight(60)
        self.device_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.device_button.clicked.connect(self.toggle_connection)
        dev_lay = QVBoxLayout(self.device_button)
        dev_lay.setContentsMargins(TOKENS.space_3, TOKENS.space_2, TOKENS.space_3, TOKENS.space_2)
        dev_lay.setSpacing(3)
        dev_top = QHBoxLayout()
        dev_top.setContentsMargins(0, 0, 0, 0)
        self.device_name_lbl = QLabel("M68 HE")
        self.device_name_lbl.setProperty("role", "device-name")
        dev_top.addWidget(self.device_name_lbl)
        dev_top.addStretch()
        self.device_led = QLabel("●")
        self.device_led.setStyleSheet("color: #64748b; font-size: 13px;")
        dev_top.addWidget(self.device_led)
        self.device_led.hide()
        chev = QLabel("›")
        chev.setStyleSheet("color: #64748b; font-size: 15px; font-weight: 700;")
        dev_top.addWidget(chev)
        dev_lay.addLayout(dev_top)

        dev_bot = QHBoxLayout()
        dev_bot.setContentsMargins(0, 0, 0, 0)
        dev_bot.setSpacing(6)
        usb_ico = QLabel()
        usb_ico.setPixmap(make_vector_icon("usb", "#7e8ea8", 13).pixmap(13, 13))
        dev_bot.addWidget(usb_ico)
        self.device_sub_lbl = QLabel("Disconnected")
        self.device_sub_lbl.setProperty("role", "device-sub")
        dev_bot.addWidget(self.device_sub_lbl)
        dev_bot.addStretch()
        dev_lay.addLayout(dev_bot)
        obs_sh.addWidget(self.device_button)

        self.profile_button = QPushButton()
        self.profile_button.setObjectName("profile-card")
        self.profile_button.setFixedHeight(TOKENS.control_height)
        self.profile_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.profile_button.setToolTip("Alternar perfil a bordo gravado na memória do teclado")
        self.profile_button.clicked.connect(lambda: self._open_profile_quick_menu(self.profile_button))
        obs_prof_lay = QHBoxLayout(self.profile_button)
        obs_prof_lay.setContentsMargins(TOKENS.space_3, 0, TOKENS.space_2 + 2, 0)
        obs_prof_lay.setSpacing(TOKENS.space_2)
        self.obsidian_profile_lbl = QLabel("Configuração a bordo 1")
        self.obsidian_profile_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.obsidian_profile_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        obs_prof_chev = QLabel()
        obs_prof_chev.setFixedSize(12, 12)
        obs_prof_chev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        obs_prof_chev.setPixmap(_chevron_pixmap(self._theme.text_muted))
        obs_prof_chev.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._drawer_chevrons.append(obs_prof_chev)
        obs_prof_lay.addWidget(self.obsidian_profile_lbl, 1)
        obs_prof_lay.addWidget(obs_prof_chev, 0, Qt.AlignmentFlag.AlignVCenter)
        obs_sh.addWidget(self.profile_button)
        obs_sh.addWidget(self._make_saved_profile_select())
        obs_sh.addWidget(self._make_layout_status_label())
        side.addWidget(self.obsidian_sidebar_header)

        side.addSpacing(4)
        for group_obs, group_ios, items in self.NAV:
            label = QLabel(group_obs)
            label.setProperty("role", "nav-heading")
            side.addWidget(label)
            self.nav_heading_labels.append((label, group_obs, group_ios))
            for title, route in items:
                button = QPushButton(f"  {title}")
                button.setProperty("role", "nav-item")
                button.setIcon(make_vector_icon(route, "#98a6be", 15))
                button.setIconSize(QSize(15, 15))
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(lambda _checked=False, name=route: self.show_page(name))
                side.addWidget(button)
                self.nav_buttons[route] = button

        side.addStretch()
        footer = QPushButton("Atualizar dispositivo")
        footer.setObjectName("sidebar-footer")
        footer.setCursor(Qt.CursorShape.PointingHandCursor)
        footer.clicked.connect(self.refresh_devices)
        side.addWidget(footer)

        self.ios_sidebar_caption = QLabel("M68 HE · Hall Effect")
        self.ios_sidebar_caption.setProperty("role", "ios-sidebar-caption")
        side.addWidget(self.ios_sidebar_caption)
        body_box.addWidget(sidebar)

        # ── Right Column (iOS Header Toolbar + Workspace + iOS Status Footer) ──
        right_col = QWidget()
        right_lay = QVBoxLayout(right_col)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        # iOS / Shadcn Top Toolbar Header
        self.ios_header = QFrame()
        self.ios_header.setObjectName("ios-header")
        self.ios_header.setFixedHeight(TOKENS.header_height)
        ios_h = QHBoxLayout(self.ios_header)
        ios_h.setContentsMargins(TOKENS.space_5, 0, TOKENS.space_5, 0)
        ios_h.setSpacing(TOKENS.space_3)

        self.ios_header_title = QLabel("Configurações de parâmetros")
        self.ios_header_title.setProperty("role", "ios-header-title")
        ios_h.addWidget(self.ios_header_title)
        ios_h.addStretch()

        self.ios_breadcrumb = QLabel("M68 HE   /   Configuração a bordo 1")
        self.ios_breadcrumb.setProperty("role", "ios-breadcrumb")
        ios_h.addWidget(self.ios_breadcrumb)

        self.ios_refresh_btn = QPushButton()
        self.ios_refresh_btn.setProperty("role", "top-icon")
        self.ios_refresh_btn.setIcon(make_vector_icon("refresh", "#0091FF"))
        self.ios_refresh_btn.setToolTip("Atualizar detecção USB/HID")
        self.ios_refresh_btn.clicked.connect(self.refresh_devices)
        ios_h.addWidget(self.ios_refresh_btn)

        self.ios_mon_btn = QPushButton()
        self.ios_mon_btn.setProperty("role", "top-icon")
        self.ios_mon_btn.setIcon(make_vector_icon("monitor", "#0091FF"))
        self.ios_mon_btn.setToolTip("Abrir Monitor HID")
        self.ios_mon_btn.clicked.connect(lambda: self.show_page("monitor"))
        ios_h.addWidget(self.ios_mon_btn)
        right_lay.addWidget(self.ios_header)

        # ── Workspace ──
        workspace = QWidget()
        workspace.setObjectName("workspace")
        work = QVBoxLayout(workspace)
        work.setContentsMargins(16, 14, 16, 0)
        work.setSpacing(10)

        # Persistent Keyboard Stage + Contextual Right Dock
        self.stage = QWidget()
        stage_lay = QHBoxLayout(self.stage)
        stage_lay.setContentsMargins(4, 0, 4, 0)
        stage_lay.setSpacing(12)

        self.keyboard = KeyboardView()
        self.keyboard.selection_changed.connect(self.on_keys_selected)
        self.keyboard.custom_keys_painted.connect(self._on_custom_keys_painted)
        self.keyboard.custom_paint_finished.connect(self._on_custom_paint_finished)
        self.keyboard.keycode_dropped.connect(self._on_basic_keycode_dropped)
        stage_lay.addWidget(self.keyboard, 1)

        # Contextual dock stack (Quick Select on Parameters, Layers on Keymap/Macro)
        self.dock_stack = QStackedWidget()
        self.dock_stack.setFixedWidth(164)
        self.dock_stack.setMaximumHeight(238)
        self.dock_stack.addWidget(self._build_quick_select_dock())
        self.dock_stack.addWidget(self._build_layer_dock())
        stage_lay.addWidget(self.dock_stack)

        work.addWidget(self.stage)

        self.stack = AnimatedStackedWidget()
        work.addWidget(self.stack, 1)
        right_lay.addWidget(workspace, 1)

        # iOS / Shadcn Status Footer
        self.ios_status_bar = QFrame()
        self.ios_status_bar.setObjectName("ios-status-bar")
        self.ios_status_bar.setFixedHeight(TOKENS.status_bar_height)
        ios_sb = QHBoxLayout(self.ios_status_bar)
        ios_sb.setContentsMargins(TOKENS.space_5, 0, TOKENS.space_5, 0)
        ios_sb.setSpacing(TOKENS.space_3)
        self.ios_status_left = QLabel("●  Sem teclado")
        self.ios_status_left.setStyleSheet("color: #8E8E93; font-size: 12px;")
        ios_sb.addWidget(self.ios_status_left)
        ios_sb.addStretch()
        self.ios_status_right = QLabel("Conecte o M68 HE para consultar as teclas.")
        self.ios_status_right.setProperty("role", "ios-status-right")
        ios_sb.addWidget(self.ios_status_right)
        right_lay.addWidget(self.ios_status_bar)

        body_box.addWidget(right_col, 1)

        self._build_pages()
        self.show_page("parameters", animate=False, enter_workbench=False)
        self._show_boot_screen(animate=False)
        self._set_status_message("Conecte o M68 HE (372E:10A3) clicando no dispositivo.")

    def _populate_titlebar_menus(self) -> None:
        # Arquivo
        act_conn = self.titlebar.file_menu.addAction("Conectar / Desconectar M68 HE")
        act_conn.setShortcut("Ctrl+Shift+C")
        act_conn.triggered.connect(self.toggle_connection)

        act_refresh = self.titlebar.file_menu.addAction("Atualizar dispositivos")
        act_refresh.setShortcut("F5")
        act_refresh.triggered.connect(self.refresh_devices)

        act_read_rgb = self.titlebar.file_menu.addAction("Ler RGB do teclado")
        act_read_rgb.setShortcut("Ctrl+R")
        act_read_rgb.triggered.connect(
            lambda: self._run_if_connected(
                self.load_rgb,
                "Conecte o teclado M68 HE via USB para ler a configuração RGB atual.",
            )
        )

        act_copy_hid = self.titlebar.file_menu.addAction("Copiar log do Monitor HID")
        act_copy_hid.triggered.connect(self._copy_hid_log)

        self.titlebar.file_menu.addSeparator()
        act_quit = self.titlebar.file_menu.addAction("Sair")
        act_quit.setShortcut("Ctrl+Q")
        act_quit.triggered.connect(self._quit_from_tray)

        # Editar
        act_apply_rgb = self.titlebar.edit_menu.addAction("Aplicar RGB ao teclado")
        act_apply_rgb.setShortcut("Ctrl+S")
        act_apply_rgb.triggered.connect(
            lambda: self._run_if_connected(
                self.save_rgb,
                "Conecte o teclado M68 HE via USB para gravar a iluminação RGB no hardware.",
            )
        )

        act_revert_rgb = self.titlebar.edit_menu.addAction("Restaurar RGB lido")
        act_revert_rgb.setShortcut("Ctrl+Z")
        act_revert_rgb.triggered.connect(self._revert_rgb_to_hardware)

        self.titlebar.edit_menu.addSeparator()
        act_sel_all = self.titlebar.edit_menu.addAction("Selecionar todas as teclas")
        act_sel_all.triggered.connect(lambda: self.keyboard.select_all())

        act_clear_sel = self.titlebar.edit_menu.addAction("Desmarcar seleção")
        act_clear_sel.triggered.connect(lambda: self.keyboard.clear_selection())

        act_read_all = self.titlebar.edit_menu.addAction("Ler todas as teclas (69)")
        act_read_all.triggered.connect(
            lambda: self._run_if_connected(
                self.read_all_keys,
                "Conecte o teclado M68 HE via USB para consultar o acionamento e Rapid Trigger de todas as teclas.",
            )
        )

        # Exibir
        act_sidebar = self.titlebar.view_menu.addAction("Alternar barra lateral")
        act_sidebar.setShortcut("Ctrl+B")
        act_sidebar.triggered.connect(self._toggle_sidebar)

        act_boot = self.titlebar.view_menu.addAction("Tela de boas-vindas (Boot)")
        act_boot.triggered.connect(lambda: self._show_boot_screen(animate=True))

        act_web = self.titlebar.view_menu.addAction("Configurar fundo web / HTML")
        act_web.triggered.connect(self._open_web_background)
        act_default_background = self.titlebar.view_menu.addAction("Restaurar fundo padrão")
        act_default_background.triggered.connect(self._restore_default_background)

        self.titlebar.view_menu.addSeparator()
        theme_menu = self.titlebar.view_menu.addMenu("Tema")
        theme_group = QActionGroup(self)
        theme_group.setExclusive(True)
        for spec in THEMES:
            act_t = theme_menu.addAction(spec.name)
            act_t.setCheckable(True)
            act_t.setChecked(spec.theme_id == self._theme.theme_id)
            act_t.triggered.connect(lambda _c=False, tid=spec.theme_id: self.apply_theme(tid, persist=True))
            theme_group.addAction(act_t)
            self._theme_menu_actions[spec.theme_id] = act_t

        goto_menu = self.titlebar.view_menu.addMenu("Ir para")
        for label, route, shortcut in (
            ("RGB", "rgb", "Ctrl+1"),
            ("Mural", "mural", "Ctrl+2"),
            ("Configurações de parâmetros", "parameters", "Ctrl+3"),
            ("Temas", "themes", "Ctrl+4"),
            ("Visão geral do dispositivo", "device_info", "Ctrl+5"),
            ("Monitor HID", "monitor", "Ctrl+6"),
        ):
            act_go = goto_menu.addAction(label)
            act_go.setShortcut(shortcut)
            act_go.triggered.connect(lambda _c=False, r=route: self.show_page(r))

        act_boot = self.titlebar.view_menu.addAction("Tela de boas-vindas (Boot)")
        act_boot.triggered.connect(lambda: self._show_boot_screen(animate=True))

        self.titlebar.view_menu.addSeparator()
        act_full = self.titlebar.view_menu.addAction("Tela cheia")
        act_full.setShortcut("F11")
        act_full.triggered.connect(self._toggle_fullscreen)

        # Ajuda
        act_dev = self.titlebar.help_menu.addAction("Visão geral do dispositivo")
        act_dev.triggered.connect(lambda: self.show_page("device_info"))

        act_mon = self.titlebar.help_menu.addAction("Abrir Monitor HID")
        act_mon.triggered.connect(lambda: self.show_page("monitor"))

        self.titlebar.help_menu.addSeparator()
        act_about = self.titlebar.help_menu.addAction("Sobre o M68 HE Control")
        act_about.triggered.connect(self._show_about_dialog)

    def _install_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+B"), self, activated=self._toggle_sidebar)
        QShortcut(QKeySequence("Alt+Left"), self, activated=self._navigate_back)
        QShortcut(QKeySequence("Alt+Right"), self, activated=self._navigate_forward)
        QShortcut(QKeySequence("F11"), self, activated=self._toggle_fullscreen)
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.close)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh_devices)

    def _copy_hid_log(self) -> None:
        text = self.log.toPlainText() if hasattr(self, "log") else ""
        if not text:
            self._set_status_message("Monitor HID vazio — nada para copiar.")
            return
        QApplication.clipboard().setText(text)
        self._set_status_message("Log do Monitor HID copiado para a área de transferência.")

    def _show_about_dialog(self) -> None:
        QMessageBox.information(
            self,
            "Sobre o M68 HE Control",
            "M68 HE Control v0.8.0\n\n"
            "Configurador desktop local (Linux e Windows) para o teclado magnético "
            "FURYCUBE / BY Tech M68 HE (USB 372E:10A3, interface HID FF60:0061).\n\n"
            "Temas: Obsidian Dark, iOS Dark, Shadcn Light e Shadcn Dark.",
        )

    def _toggle_sidebar(self) -> None:
        self._sidebar_collapsed = not self._sidebar_collapsed
        self._sidebar_anim.stop()
        current_w = self.sidebar.width() if self.sidebar.isVisible() else 0
        target_w = 0 if self._sidebar_collapsed else self._sidebar_full_width
        if not self._sidebar_collapsed:
            self.sidebar.setFixedWidth(max(1, current_w))
            self.sidebar.show()
        self._sidebar_anim.setStartValue(current_w)
        self._sidebar_anim.setEndValue(target_w)
        self._sidebar_anim.start()

    def _on_sidebar_anim_step(self, value: object) -> None:
        w = max(0, int(round(float(value))))
        self.sidebar.setFixedWidth(w)

    def _on_sidebar_anim_done(self) -> None:
        if self._sidebar_collapsed:
            self.sidebar.hide()
            self.sidebar.setFixedWidth(0)
        else:
            self.sidebar.show()
            self.sidebar.setFixedWidth(self._sidebar_full_width)

    def _navigate_back(self) -> None:
        if self._nav_index > 0:
            self._nav_index -= 1
            self.show_page(self._nav_history[self._nav_index], record_history=False, direction=-1)
            self._update_nav_history_buttons()

    def _navigate_forward(self) -> None:
        if self._nav_index + 1 < len(self._nav_history):
            self._nav_index += 1
            self.show_page(self._nav_history[self._nav_index], record_history=False, direction=1)
            self._update_nav_history_buttons()

    def _update_nav_history_buttons(self) -> None:
        self.titlebar.back_btn.setEnabled(self._nav_index > 0)
        self.titlebar.forward_btn.setEnabled(self._nav_index + 1 < len(self._nav_history))
        self.titlebar.refresh_icons()

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "titlebar"):
            self.titlebar.refresh_icons()
            is_max = self.isMaximized() or self.isFullScreen()
            self._window_shell.setProperty("maximized", is_max)
            repolish(self._window_shell)

    def _hit_test_edges(self, global_pos: QPoint) -> Qt.Edge:
        local = self.mapFromGlobal(global_pos)
        m = self._resize_margin
        edges = Qt.Edge(0)
        if local.x() <= m:
            edges |= Qt.Edge.LeftEdge
        elif local.x() >= self.width() - m:
            edges |= Qt.Edge.RightEdge
        if local.y() <= m:
            edges |= Qt.Edge.TopEdge
        elif local.y() >= self.height() - m:
            edges |= Qt.Edge.BottomEdge
        return edges

    def _filter_widget_subtree(self, widget: QWidget, enabled: bool) -> None:
        # Never traverse Chromium's private objects. A Python application-wide
        # filter makes Shiboken wrap those objects and can crash inside QtWebEngine.
        if widget.inherits("QWebEngineView"):
            return
        if enabled:
            widget.installEventFilter(self)
        else:
            widget.removeEventFilter(self)
        for child in widget.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            self._filter_widget_subtree(child, enabled)

    def _set_input_filters(self, enabled: bool) -> None:
        self._input_filter_installed = enabled
        if enabled:
            self.installEventFilter(self)
        else:
            self.removeEventFilter(self)
        self._filter_widget_subtree(self.titlebar, enabled)
        self._filter_widget_subtree(self._workbench_shell, enabled)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        etype = event.type()
        if (etype == QEvent.Type.ChildPolished and self._input_filter_installed
                and isinstance(watched, QWidget)
                and (watched is self._workbench_shell or self._workbench_shell.isAncestorOf(watched))):
            child = event.child()
            if isinstance(child, QWidget):
                self._filter_widget_subtree(child, True)

        if etype == QEvent.Type.WindowDeactivate and watched is self:
            if hasattr(self, "keyboard"):
                self.keyboard.release_all_physical_keys()

        elif etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and isinstance(event, QKeyEvent):
            if (
                not event.isAutoRepeat()
                and self.isVisible()
                and isinstance(watched, QWidget)
                and watched.window() is self
            ):
                focus_w = QApplication.focusWidget()
                editing_input = (
                    isinstance(focus_w, (QSpinBox, QDoubleSpinBox))
                    or isinstance(focus_w, (QLineEdit, QPlainTextEdit)) and not focus_w.isReadOnly()
                )
                key_id = map_key_event_to_id(event)
                if etype == QEvent.Type.KeyRelease:
                    if key_id is not None:
                        self.keyboard.release_physical_key(key_id)
                elif not editing_input:
                    if self._keymap_test_active and hasattr(self, "basic_test_output"):
                        qt_text = event.text().strip() or QKeySequence(event.key()).toString()
                        self.basic_test_output.setText(
                            f"Tecla física detectada: {qt_text or f'Qt 0x{event.key():X}'} "
                            f"(ID mapa={key_id if key_id is not None else '—'})"
                        )
                    if self.keyboard.isVisible() and key_id is not None:
                        self.keyboard.press_physical_key(key_id)

        if (
            not self._connected
            and etype == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
            and isinstance(watched, QWidget)
            and watched.window() is self
            and (self._connect_modal is None or not self._connect_modal.isVisible())
        ):
            gpos = event.globalPosition().toPoint()
            for gate_w, (gate_reason, show_offline) in self._connect_gated_widgets.items():
                if gate_w.isVisible() and not gate_w.isEnabled():
                    if gate_w.rect().contains(gate_w.mapFromGlobal(gpos)):
                        self._prompt_connect_modal(gate_reason, show_offline_profiles=show_offline)
                        return True

        if (
            etype in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress)
            and self.isVisible()
            and not self.isMaximized()
            and not self.isFullScreen()
            and isinstance(watched, QWidget)
            and watched.window() is self
        ):
            gpos = event.globalPosition().toPoint()
            edges = self._hit_test_edges(gpos)
            if etype == QEvent.Type.MouseMove and event.buttons() == Qt.MouseButton.NoButton:
                if edges:
                    horiz = bool(edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
                    vert = bool(edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
                    if horiz and vert:
                        diag = (
                            (bool(edges & Qt.Edge.LeftEdge) and bool(edges & Qt.Edge.TopEdge))
                            or (bool(edges & Qt.Edge.RightEdge) and bool(edges & Qt.Edge.BottomEdge))
                        )
                        cursor = Qt.CursorShape.SizeFDiagCursor if diag else Qt.CursorShape.SizeBDiagCursor
                    elif horiz:
                        cursor = Qt.CursorShape.SizeHorCursor
                    else:
                        cursor = Qt.CursorShape.SizeVerCursor
                    self.setCursor(cursor)
                    self._edge_cursor_active = True
                elif self._edge_cursor_active:
                    self.unsetCursor()
                    self._edge_cursor_active = False
            elif etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton and edges:
                handle = self.windowHandle()
                if handle is not None and handle.startSystemResize(edges):
                    return True
        return super().eventFilter(watched, event)

    def _set_status_message(self, message: str) -> None:
        self.statusBar().showMessage(message)
        self.ios_status_right.setText(message)

    def _build_quick_select_dock(self) -> QFrame:
        dock = QFrame()
        dock.setObjectName("quick-dock")
        box = QVBoxLayout(dock)
        box.setContentsMargins(10, 10, 10, 10)
        box.setSpacing(5)
        title = QLabel("Seleção rápida")
        title.setProperty("role", "dock-title")
        box.addWidget(title)

        self.quick_buttons: list[QPushButton] = []
        actions = [
            ("Selecionar tudo", self.keyboard.select_all),
            ("Seleção reversa", self.keyboard.invert_selection),
            ("Desmarcar", self.keyboard.clear_selection),
            ("WASD", lambda: self.keyboard.select_ids(WASD_IDS)),
            ("Teclas de seta", lambda: self.keyboard.select_ids(ARROW_IDS)),
        ]
        for label, handler in actions:
            btn = QPushButton(label)
            btn.setProperty("role", "quick-btn")
            btn.setEnabled(False)
            btn.clicked.connect(handler)
            box.addWidget(btn)
            self.quick_buttons.append(btn)

        div = QFrame()
        div.setProperty("role", "divider")
        box.addWidget(div)

        self.read_all_btn = QPushButton("Ler todas as teclas")
        self.read_all_btn.setProperty("role", "quick-btn")
        self.read_all_btn.setEnabled(False)
        self.read_all_btn.setToolTip("Consulta acionamento (0x93) e Rapid Trigger (0x99) de todas as teclas")
        self.read_all_btn.clicked.connect(self.read_all_keys)
        box.addWidget(self.read_all_btn)
        box.addStretch()
        return dock

    def _build_layer_dock(self) -> QFrame:
        dock = QFrame()
        dock.setObjectName("quick-dock")
        box = QVBoxLayout(dock)
        box.setContentsMargins(8, 8, 8, 8)
        box.setSpacing(5)
        title = QLabel("Camadas")
        title.setProperty("role", "dock-title")
        box.addWidget(title)

        # System selector (Windows=0, Mac=1) — isolated per system in protocol byte
        sys_row = QHBoxLayout()
        sys_row.setSpacing(4)
        self.layer_sys_buttons: dict[int, QPushButton] = {}
        for sys_enum, sys_lbl in VISIBLE_SYSTEMS:
            sbtn = QPushButton(sys_lbl)
            sbtn.setProperty("role", "quick-btn")
            sbtn.setProperty("active", int(sys_enum) == self._keymap_system)
            sbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            sbtn.setToolTip(f"Editar camadas do modo {sys_lbl} (sistema={int(sys_enum)})")
            sbtn.clicked.connect(lambda _c=False, s=int(sys_enum): self._select_keymap_system(s))
            sys_row.addWidget(sbtn, 1)
            self.layer_sys_buttons[int(sys_enum)] = sbtn
        box.addLayout(sys_row)

        # Three visible layers matching captures: Camada padrão (0), Camada Fn (1), Camada Fn1 (2)
        self.layer_buttons: dict[int, QPushButton] = {}
        for layer_enum, ui_name, internal_desc in VISIBLE_LAYERS:
            btn = QPushButton(ui_name)
            btn.setProperty("role", "quick-btn")
            btn.setProperty("active", int(layer_enum) == self._keymap_layer)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f"{ui_name} · protocolo interno {internal_desc}")
            btn.clicked.connect(lambda _c=False, ly=int(layer_enum): self._select_keymap_layer(ly))
            box.addWidget(btn)
            self.layer_buttons[int(layer_enum)] = btn

        self.layer_active_note = QLabel("Editando: Camada padrão (Win)")
        self.layer_active_note.setProperty("role", "muted")
        self.layer_active_note.setWordWrap(True)
        box.addWidget(self.layer_active_note)

        util_row = QHBoxLayout()
        util_row.setSpacing(4)
        self.layer_reset_btn = QPushButton("Redefinir")
        self.layer_reset_btn.setProperty("role", "quick-btn")
        self.layer_reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.layer_reset_btn.setToolTip("Redefine a camada selecionada via 0x11/p [01] (faz backup antes)")
        self.layer_reset_btn.clicked.connect(self._reset_current_keymap_layer)
        util_row.addWidget(self.layer_reset_btn, 1)

        self.layer_test_btn = QPushButton("Testar")
        self.layer_test_btn.setProperty("role", "quick-btn")
        self.layer_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.layer_test_btn.setToolTip("Ativa o monitor de teste de tecla para validar a tecla escolhida")
        self.layer_test_btn.clicked.connect(self._toggle_keymap_test_mode)
        util_row.addWidget(self.layer_test_btn, 1)
        box.addLayout(util_row)
        box.addStretch()
        return dock

    def _build_pages(self) -> None:
        self._parameters_page()
        self._rgb_page()
        self._mural_page()
        self._basic_page()
        self._advanced_page()
        self._macro_page()
        self._themes_page()
        self._functions_page()
        self._device_info_page()
        self._profiles_page()
        self._monitor_page()
        self._register_connection_gates()

    def _register_connection_gates(self) -> None:
        """Route clicks on disabled hardware-dependent controls to the in-app connection modal."""
        param_msg = "Conecte o teclado M68 HE via USB para ler ou gravar acionamento e Rapid Trigger."
        for btn in (
            self.read_all_btn,
            self.read_travel_button,
            self.save_travel_button,
            self.read_rapid_button,
            self.save_rapid_button,
            *self.quick_buttons,
        ):
            self._connect_gated_widgets[btn] = (param_msg, False)

        rgb_msg = "Conecte o teclado M68 HE via USB para ler ou gravar a iluminação RGB no hardware."
        for btn in (
            self.rgb_reload_btn,
            self.rgb_apply_btn,
            self.rgb_revert_btn,
            self.custom_reload_keys_btn,
            self.custom_retry_btn,
            self.custom_switch_profile_btn,
        ):
            self._connect_gated_widgets[btn] = (rgb_msg, False)

        keymap_msg = "Conecte o teclado M68 HE via USB para ler, gravar ou redefinir camadas de remapeamento."
        for btn in (
            self.basic_read_btn,
            self.basic_apply_btn,
            self.layer_reset_btn,
        ):
            self._connect_gated_widgets[btn] = (keymap_msg, False)

        onboard_msg = "Conecte o teclado M68 HE via USB para alternar entre os perfis gravados na memória interna (Fn+X / Fn+C / Fn+V)."
        for _card, _badge, btn in self._profile_cards.values():
            self._connect_gated_widgets[btn] = (onboard_msg, True)

    def begin_dependency_preparation(self, project_root, *, route=None, connect=False, preparation=None) -> None:
        from pathlib import Path
        from .startup import DependencyPreparation, StartupPage
        self._startup_pending = True
        self._startup_route = route
        self._startup_connect = connect
        self._startup_screen = StartupPage(self._root_mode_stack)
        self._root_mode_stack.addWidget(self._startup_screen)
        self._root_mode_stack.transition_to(self._startup_screen, animate=False)
        self.titlebar.set_navigation_visible(False)
        self.statusBar().hide()
        self.scan_timer.stop()
        self._input_layout_timer.stop()
        self._web_pointer_timer.stop()
        self._preparation = preparation or DependencyPreparation(Path(project_root), self)
        self._preparation.message_changed.connect(self._startup_screen.message.setText)
        self._preparation.completed.connect(self._finish_dependency_preparation)
        self._preparation.failed.connect(
            lambda message: self._startup_screen.show_error(message, self._preparation.log_path)
        )
        self._startup_screen.retry_requested.connect(self._retry_dependency_preparation)
        QTimer.singleShot(0, lambda: self._preparation.start() if self._startup_pending else None)

    def _retry_dependency_preparation(self) -> None:
        self._startup_screen.begin()
        self._preparation.start()

    def _finish_dependency_preparation(self) -> None:
        self._startup_pending = False
        self.scan_timer.start()
        self._input_layout_timer.start()
        self._show_boot_screen(animate=True)
        self._welcome_restore_scheduled = True
        QTimer.singleShot(0, self._restore_welcome_web)
        if self._startup_route in self.pages:
            self._enter_workbench(self._startup_route, animate=False)
        if self._startup_connect:
            QTimer.singleShot(120, self.toggle_connection)

    # ── Full-window boot screen with lightweight monochrome background ──
    def _is_boot_active(self) -> bool:
        return hasattr(self, "_root_mode_stack") and self._root_mode_stack.currentWidget() is self._boot_screen

    def _show_boot_screen(self, *, animate: bool = True) -> None:
        if self._startup_pending:
            return
        if hasattr(self, "_root_mode_stack"):
            self._reset_boot_dive()
            self._root_mode_stack.transition_to(self._boot_screen, direction=-1, animate=animate)
            self.titlebar.set_navigation_visible(False)
            self.statusBar().setVisible(False)
            if self._welcome_web is not None:
                self._welcome_web.page().runJavaScript('window.setWaveMeshActive?.(true);')
                if self.welcome_background.currentWidget() is self._welcome_web:
                    self._web_pointer_timer.start()

    def _enter_workbench(self, route: str | None = None, *, connect_if_available: bool = False, animate: bool = True) -> None:
        if self._startup_pending:
            return
        if hasattr(self, '_boot_dive_animation') and self._boot_dive_animation.state() == QVariantAnimation.State.Running:
            self._boot_dive_animation.stop()
        if hasattr(self, "_root_mode_stack"):
            self._root_mode_stack.transition_to(self._workbench_shell, direction=1, animate=animate)
            self.titlebar.set_navigation_visible(True)
            self.statusBar().setVisible(not self._theme.uses_sidebar_shell)
            self._web_pointer_timer.stop()
            if self._welcome_web is not None:
                self._welcome_web.page().runJavaScript('window.setWaveMeshActive?.(false);')
        if route and route in self.pages:
            self.show_page(route, animate=False, enter_workbench=False)
        if connect_if_available and not self._connected and not self._connecting:
            self.refresh_devices()
            if self.devices:
                self.toggle_connection()

    def _start_boot_dive(self) -> None:
        if not self._is_boot_active() or self._boot_dive_animation.state() == QVariantAnimation.State.Running:
            return
        self._boot_dive_overlay.begin(self._welcome_grid)
        self._boot_dive_animation.start()

    def _on_boot_dive_progress(self, value: object) -> None:
        progress = float(value)
        self._boot_dive_overlay.set_progress(progress)
        if self._welcome_web is not None and self.welcome_background.currentWidget() is self._welcome_web:
            self._welcome_web.page().runJavaScript(f'window.setWaveMeshDive?.({progress:.4f});')

    def _finish_boot_dive(self) -> None:
        if not self._is_boot_active():
            return
        self._enter_workbench(connect_if_available=True, animate=False)
        # The welcome card is an intentional entry action.  Keep its window in
        # the foreground when Chromium hands focus back during the transition.
        QTimer.singleShot(0, self._restore_window_focus)
        self._workbench_assembly.begin(
            self._workbench_shell, self.sidebar, self.stage, self.stack, self._theme.canvas_bg
        )
        self._workbench_assembly_animation.start()

    def _restore_window_focus(self) -> None:
        """Return focus to this top-level window after an intentional transition."""
        if not self.isVisible() or self.isMinimized():
            return
        self.raise_()
        self.activateWindow()
        handle = self.windowHandle()
        if handle is not None:
            handle.requestActivate()

    def _reset_boot_dive(self) -> None:
        self._boot_dive_animation.stop()
        self._workbench_assembly_animation.stop()
        self._workbench_assembly.clear()
        self._boot_dive_overlay.hide()
        self._welcome_grid.show()
        if self._welcome_web is not None:
            self._welcome_web.page().runJavaScript('window.setWaveMeshDive?.(0);')

    def _build_boot_screen(self) -> QWidget:
        for weight in ("Regular", "SemiBold", "Bold"):
            font_data = resources.files("m68he").joinpath(f"assets/Poppins-{weight}.ttf").read_bytes()
            QFontDatabase.addApplicationFontFromData(font_data)
        container = QWidget()
        grid = QGridLayout(container)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)

        self.welcome_background = QStackedWidget(container)
        grid.addWidget(self.welcome_background, 0, 0)
        self.welcome_fluid = FluidBackgroundWidget(fps=24, parent=container)
        self.welcome_fluid.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.welcome_background.addWidget(self.welcome_fluid)
        self._welcome_web = None
        self._welcome_web_ready = False
        self._web_dialog = None
        self._web_last_frame = None
        self._web_last_capture = 0.0
        self._web_pointer_position = None
        self._web_pointer_timer = QTimer(self)
        self._web_pointer_timer.setInterval(33)
        self._web_pointer_timer.timeout.connect(self._forward_welcome_mouse)

        # Reuse the welcome gradient as Mural's monochrome fluid source.
        self._mural_source.set_fluid_provider(self.welcome_fluid.export_pil_image)

        overlay = QWidget(container)
        overlay.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        ov_lay = QVBoxLayout(overlay)
        ov_lay.setContentsMargins(28, 28, 28, 28)
        ov_lay.addStretch(1)

        welcome_grid = QWidget(overlay)
        self._welcome_grid = welcome_grid
        self._boot_dive_overlay = _BootDiveOverlay(overlay)
        self._boot_dive_animation = QVariantAnimation(self)
        self._boot_dive_animation.setDuration(1250)
        self._boot_dive_animation.setStartValue(0.0)
        self._boot_dive_animation.setEndValue(1.0)
        self._boot_dive_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._boot_dive_animation.valueChanged.connect(self._on_boot_dive_progress)
        self._boot_dive_animation.finished.connect(self._finish_boot_dive)
        welcome_grid.setObjectName("welcome-grid")
        welcome_grid.setMaximumWidth(620)
        content = QGridLayout(welcome_grid)
        content.setContentsMargins(34, 28, 34, 30)
        content.setHorizontalSpacing(12)
        content.setVerticalSpacing(8)

        eyebrow = QLabel("M68 HE CONTROL")
        eyebrow.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        eyebrow.setStyleSheet(
            "color: #A3A3A3; font-family: Poppins; "
            "font-size: 11px; font-weight: 700; letter-spacing: 2px;"
        )
        content.addWidget(eyebrow, 0, 0, 1, 2)

        welcome_title = QLabel("Configure your device")
        welcome_title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        welcome_title.setStyleSheet(
            "color: #F5F5F5; font-family: Poppins; "
            "font-size: 34px; font-weight: 700; letter-spacing: -0.5px;"
        )
        content.addWidget(welcome_title, 1, 0, 1, 2)

        self.welcome_card = AnimatedDeviceCard(welcome_grid)
        self.welcome_card.hover_changed.connect(self._set_wave_card_hover)
        self.welcome_card.setMinimumSize(250, 220)
        self.welcome_card.setMaximumSize(360, 300)
        self.welcome_card.activated.connect(self._start_boot_dive)
        content.addWidget(self.welcome_card, 3, 0, 1, 2, Qt.AlignmentFlag.AlignHCenter)

        keyboard_name = QLabel("FURYCUBE / BY Tech  ·  M68 HE")
        keyboard_name.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        keyboard_name.setStyleSheet(
            "color: #FAFAFA; font-family: Poppins; "
            "font-size: 16px; font-weight: 600;"
        )
        content.addWidget(keyboard_name, 4, 0, 1, 2)

        keyboard_meta = QLabel("Teclado Hall Effect · USB 372E:10A3")
        keyboard_meta.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        keyboard_meta.setStyleSheet(
            "color: #8E8E93; font-family: Poppins; font-size: 12px;"
        )
        content.addWidget(keyboard_meta, 5, 0, 1, 2)

        welcome_grid.setStyleSheet(
            "QWidget#welcome-grid { background: transparent; border: 0; }"
        )
        ov_lay.addWidget(welcome_grid, 0, Qt.AlignmentFlag.AlignCenter)
        ov_lay.addStretch(1)

        grid.addWidget(overlay, 0, 0)
        return container

    def _register(self, route: str, widget: QWidget) -> None:
        from .profile_background import ProfileBackgroundPage
        title_lbl = getattr(widget, "_page_title_label", None)
        if type(widget) is QWidget and widget.layout() is not None:
            original = widget
            widget = ProfileBackgroundPage()
            widget.setLayout(original.layout())
            original.deleteLater()
        if isinstance(title_lbl, QLabel):
            self._page_title_labels.append(title_lbl)
        if isinstance(widget, ProfileBackgroundPage):
            widget.set_theme(self._theme)
            widget.set_background(self._profile_background_config)
            widget.set_shared_background(self._profile_background_config["kind"] != "none")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(widget)
        self.stack.addWidget(scroll)
        self.pages[route] = scroll

    # ── Page 1: Configurações de parâmetros (matches docs/reference/parameters.png) ──
    def _parameters_page(self) -> None:
        widget = QWidget()
        box = QVBoxLayout(widget)
        box.setContentsMargins(TOKENS.space_3, TOKENS.space_1, TOKENS.space_3, TOKENS.space_3)
        box.setSpacing(TOKENS.space_2)

        # Selection status banner (centered amber/green cue matching parameters.png)
        sel_row = QHBoxLayout()
        sel_row.setContentsMargins(0, 0, 0, 0)
        sel_row.addStretch()
        self.selection = QLabel("Antes de configurar, conecte o teclado e selecione uma ou mais teclas (Ctrl+clique para múltiplas).")
        self.selection.setProperty("role", "selection-prompt")
        sel_row.addWidget(self.selection)
        sel_row.addStretch()
        box.addLayout(sel_row)

        # Title + Segmented Tabs header row (hidden on iOS/Shadcn where ios_header already shows page title)
        header_row = QHBoxLayout()
        header_row.setSpacing(TOKENS.space_4)
        title = QLabel("Configurações de parâmetros")
        title.setProperty("role", "page-title")
        self._page_title_labels.append(title)
        header_row.addWidget(title)
        header_row.addStretch()
        box.addLayout(header_row)

        tabs = AnimatedTabWidget(theme=self._theme)
        self._animated_tabs.append(tabs)
        box.addWidget(tabs, 1)

        # Tab 1: Configurações de gatilho (3 equal cards matching parameters.png)
        trigger = QWidget()
        row = QHBoxLayout(trigger)
        row.setContentsMargins(0, TOKENS.space_2, 0, 0)
        row.setSpacing(TOKENS.space_3)

        # Card 1: Configurar teclas de gatilho (VERIFIED 0x93 / 0x13)
        actuation, a = panel(
            "Configurar teclas de gatilho",
            "Define a profundidade da pressão necessária para registrar a tecla.",
            badge=("0x93/0x13", "badge-verified"),
        )
        self.switch_viz = SwitchDepthWidget()
        a.addWidget(self.switch_viz)

        travel_hdr = QHBoxLayout()
        travel_lbl = QLabel("Ponto de acionamento")
        travel_lbl.setProperty("role", "section-label")
        travel_hdr.addWidget(travel_lbl)
        travel_hdr.addStretch()
        self.travel = QDoubleSpinBox()
        self.travel.setRange(0.10, 3.40)
        self.travel.setDecimals(2)
        self.travel.setSingleStep(0.01)
        self.travel.setValue(2.00)
        self.travel.setSuffix(" mm")
        self.travel.setFixedWidth(104)
        self.travel.setEnabled(False)
        self.travel.valueChanged.connect(self._on_travel_spin_changed)
        travel_hdr.addWidget(self.travel)
        a.addLayout(travel_hdr)

        self.travel_slider = QSlider(Qt.Orientation.Horizontal)
        self.travel_slider.setRange(10, 340)
        self.travel_slider.setValue(200)
        self.travel_slider.setEnabled(False)
        self.travel_slider.valueChanged.connect(self._on_travel_slider_changed)
        a.addWidget(self.travel_slider)

        scale_lbls = QHBoxLayout()
        s_min = QLabel("0.10 mm (sensível)")
        s_min.setProperty("role", "muted")
        s_max = QLabel("3.40 mm (fundo)")
        s_max.setProperty("role", "muted")
        scale_lbls.addWidget(s_min)
        scale_lbls.addStretch()
        scale_lbls.addWidget(s_max)
        a.addLayout(scale_lbls)

        a.addStretch()
        self.travel_confirm = QLabel("Aguardando leitura da tecla selecionada.")
        self.travel_confirm.setProperty("role", "confirm-idle")
        self.travel_confirm.setWordWrap(True)
        a.addWidget(self.travel_confirm)

        t_btns = QHBoxLayout()
        t_btns.setSpacing(8)
        self.read_travel_button = QPushButton("Ler")
        self.read_travel_button.setEnabled(False)
        self.read_travel_button.setToolTip("Relê o acionamento (0x93) das teclas selecionadas")
        self.read_travel_button.clicked.connect(self.read_selected_keys)
        t_btns.addWidget(self.read_travel_button)

        self.save_travel_button = QPushButton("Aplicar acionamento")
        self.save_travel_button.setProperty("role", "accent")
        self.save_travel_button.setEnabled(False)
        self.save_travel_button.clicked.connect(self.save_travel)
        t_btns.addWidget(self.save_travel_button, 1)
        a.addLayout(t_btns)
        row.addWidget(actuation, 1)

        # Card 2: Configurar gatilho rápido (VERIFIED 0x99 / 0x19)
        rapid, r = panel(
            "Configurar gatilho rápido",
            "Ativa/desativa o Rapid Trigger e define a sensibilidade de acionamento e liberação.",
            badge=("0x99/0x19", "badge-verified"),
        )
        rt_toggle_row = QHBoxLayout()
        rt_toggle_lbl = QLabel("Ativar gatilho rápido (RT)")
        rt_toggle_lbl.setProperty("role", "section-label")
        rt_toggle_row.addWidget(rt_toggle_lbl)
        rt_toggle_row.addStretch()
        self.rapid_enabled = ToggleSwitch(False)
        self.rapid_enabled.setEnabled(False)
        self.rapid_enabled.toggled.connect(self._on_rapid_toggled)
        rt_toggle_row.addWidget(self.rapid_enabled)
        r.addLayout(rt_toggle_row)

        sep_row = QHBoxLayout()
        sep_lbl = QLabel("Separar pressionar / soltar")
        sep_lbl.setProperty("role", "muted")
        sep_row.addWidget(sep_lbl)
        sep_row.addStretch()
        self.rapid_separate = ToggleSwitch(False)
        self.rapid_separate.setEnabled(False)
        self.rapid_separate.toggled.connect(self._on_rapid_separate_toggled)
        sep_row.addWidget(self.rapid_separate)
        r.addLayout(sep_row)

        div_rt = QFrame()
        div_rt.setProperty("role", "divider")
        r.addWidget(div_rt)

        # Press sensitivity
        press_hdr = QHBoxLayout()
        self.press_lbl = QLabel("Sensibilidade RT")
        self.press_lbl.setProperty("role", "section-label")
        press_hdr.addWidget(self.press_lbl)
        press_hdr.addStretch()
        self.rapid_press = self._distance_spin()
        self.rapid_press.valueChanged.connect(self._on_rapid_press_spin_changed)
        press_hdr.addWidget(self.rapid_press)
        r.addLayout(press_hdr)

        self.rapid_press_slider = QSlider(Qt.Orientation.Horizontal)
        self.rapid_press_slider.setRange(0, 340)
        self.rapid_press_slider.setEnabled(False)
        self.rapid_press_slider.valueChanged.connect(self._on_rapid_press_slider_changed)
        r.addWidget(self.rapid_press_slider)

        # Release sensitivity (shown cleanly; synced when separate=False)
        self.release_container = QWidget()
        rel_lay = QVBoxLayout(self.release_container)
        rel_lay.setContentsMargins(0, 4, 0, 0)
        rel_lay.setSpacing(6)
        rel_hdr = QHBoxLayout()
        rel_lbl = QLabel("Ao soltar (reiniciar)")
        rel_lbl.setProperty("role", "section-label")
        rel_hdr.addWidget(rel_lbl)
        rel_hdr.addStretch()
        self.rapid_release = self._distance_spin()
        self.rapid_release.valueChanged.connect(self._on_rapid_release_spin_changed)
        rel_hdr.addWidget(self.rapid_release)
        rel_lay.addLayout(rel_hdr)

        self.rapid_release_slider = QSlider(Qt.Orientation.Horizontal)
        self.rapid_release_slider.setRange(0, 340)
        self.rapid_release_slider.setEnabled(False)
        self.rapid_release_slider.valueChanged.connect(self._on_rapid_release_slider_changed)
        rel_lay.addWidget(self.rapid_release_slider)
        r.addWidget(self.release_container)

        r.addStretch()
        self.rapid_confirm = QLabel("Aguardando leitura de Rapid Trigger.")
        self.rapid_confirm.setProperty("role", "confirm-idle")
        self.rapid_confirm.setWordWrap(True)
        r.addWidget(self.rapid_confirm)

        rt_btns = QHBoxLayout()
        rt_btns.setSpacing(8)
        self.read_rapid_button = QPushButton("Ler")
        self.read_rapid_button.setEnabled(False)
        self.read_rapid_button.clicked.connect(self.read_selected_keys)
        rt_btns.addWidget(self.read_rapid_button)

        self.save_rapid_button = QPushButton("Aplicar Rapid Trigger")
        self.save_rapid_button.setProperty("role", "accent")
        self.save_rapid_button.setEnabled(False)
        self.save_rapid_button.clicked.connect(self.save_rapid)
        rt_btns.addWidget(self.save_rapid_button, 1)
        r.addLayout(rt_btns)
        row.addWidget(rapid, 1)

        # Card 3: Configurações de zona morta (HONESTLY LOCKED / PENDING PROTOCOL)
        dead_zone, d = panel(
            "Configurações de zona morta",
            "Reduz toques acidentais no topo e falhas de registro no fim do curso.",
            badge=("Pendente", "badge-pending"),
        )
        dz_toggle_row = QHBoxLayout()
        dz_lbl = QLabel("Ativar zona morta personalizada")
        dz_lbl.setProperty("role", "muted")
        dz_toggle_row.addWidget(dz_lbl)
        dz_toggle_row.addStretch()
        dz_sw = ToggleSwitch(False)
        dz_sw.setEnabled(False)
        dz_toggle_row.addWidget(dz_sw)
        d.addLayout(dz_toggle_row)

        for label_text in ("Zona morta superior", "Zona morta inferior"):
            hdr = QHBoxLayout()
            lbl = QLabel(label_text)
            lbl.setProperty("role", "muted")
            hdr.addWidget(lbl)
            hdr.addStretch()
            sp = self._distance_spin()
            sp.setValue(0.01)
            sp.setEnabled(False)
            hdr.addWidget(sp)
            d.addLayout(hdr)
            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(0, 100)
            sl.setValue(1)
            sl.setEnabled(False)
            d.addWidget(sl)

        d.addStretch()
        dz_note = QLabel("Comandos HID de zona morta ainda não foram validados neste M68 HE. Controles bloqueados para segurança.")
        dz_note.setProperty("role", "confirm-idle")
        dz_note.setWordWrap(True)
        d.addWidget(dz_note)
        row.addWidget(dead_zone, 1)

        tabs.addTab(trigger, "Configurações de gatilho")

        for tab_title, desc in [
            ("Ajuste do eixo", "Seleção do perfil magnético de switch/eixo. Bloqueado até validação dos comandos HID no M68 HE."),
            ("Calibração de botões", "Rotina de calibração de curso magnético por tecla. Bloqueada até confirmação do protocolo de calibração."),
            ("Predefinição de parâmetros", "Perfis rápidos de acionamento (FPS / Digitação). Use a seleção rápida acima (ex.: WASD) para gravar múltiplas teclas com os comandos já validados."),
        ]:
            tab = QWidget()
            inner = QVBoxLayout(tab)
            inner.setContentsMargins(0, 12, 0, 0)
            note, _ = panel(tab_title, desc, badge=("Protocolo pendente", "badge-pending"))
            inner.addWidget(note)
            inner.addStretch()
            tabs.addTab(tab, tab_title)

        self._register("parameters", widget)

    @staticmethod
    def _distance_spin() -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0.0, 3.40)
        spin.setDecimals(2)
        spin.setSingleStep(0.01)
        spin.setSuffix(" mm")
        spin.setFixedWidth(104)
        spin.setEnabled(False)
        return spin

    # ── Page 2: Configurações RGB (matches docs/reference/rgb.png, wired to 0x84/0x01 & 0x04/0x01) ──
    def _rgb_page(self) -> None:
        widget = QWidget()
        box = QVBoxLayout(widget)
        box.setContentsMargins(12, 4, 12, 10)
        box.setSpacing(6)

        container, cbox = panel(
            "Luz principal",
            "Clique em um efeito ou ajuste cor, brilho e velocidade para testar imediatamente no teclado; use Aplicar ao teclado para confirmar e fixar a configuração.",
            badge=("Prévia visual (offline)", "badge-preview"),
        )
        cbox.setContentsMargins(14, 10, 14, 10)
        cbox.setSpacing(6)
        self.rgb_mode_pill = container._badge_label  # type: ignore[attr-defined]

        split = QHBoxLayout()
        split.setSpacing(16)

        # Left area: scrollable 3-column grid of all 19 editable effects (0–18) + CustomMode (19)
        left_col = QVBoxLayout()
        left_col.setSpacing(6)
        eff_hdr = QHBoxLayout()
        eff_lbl = QLabel("Efeitos de iluminação padrão")
        eff_lbl.setProperty("role", "section-label")
        eff_hdr.addWidget(eff_lbl)
        eff_hdr.addStretch()
        eff_hint = QLabel("IDs 0–19 · arraste no mapa no Modo personalizado")
        eff_hint.setProperty("role", "muted")
        eff_hdr.addWidget(eff_hint)
        left_col.addLayout(eff_hdr)

        eff_scroll = QScrollArea()
        eff_scroll.setProperty("role", "transparent-scroll")
        eff_scroll.setWidgetResizable(True)
        eff_scroll.setFrameShape(QFrame.Shape.NoFrame)
        eff_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        eff_scroll.setMinimumHeight(196)
        eff_scroll.setMaximumHeight(228)
        self.rgb_eff_scroll = eff_scroll
        eff_inner = QWidget()
        grid = QGridLayout(eff_inner)
        grid.setContentsMargins(0, 0, 4, 0)
        grid.setSpacing(6)

        self.rgb_effect_buttons: dict[int, QPushButton] = {}
        # Order matching reference: Off (0), CustomMode (19, read-only), then Steady (1) .. SpinningStorm (18)
        ordered_specs = [
            MAIN_RGB_EFFECTS[0],
            MAIN_RGB_EFFECTS[CUSTOM_EFFECT_ID],
            *MAIN_RGB_EFFECTS[1:CUSTOM_EFFECT_ID],
        ]
        for idx, spec in enumerate(ordered_specs):
            btn = QPushButton(spec.label)
            btn.setProperty("role", "effect-tile")
            btn.setCursor(
                Qt.CursorShape.PointingHandCursor if spec.editable else Qt.CursorShape.ForbiddenCursor
            )
            if spec.editable:
                btn.setToolTip(f"{spec.label} (ID {spec.effect_id} · {spec.code})")
                btn.clicked.connect(lambda _checked=False, eid=spec.effect_id: self._on_rgb_effect_clicked(eid))
            else:
                btn.setEnabled(False)
                btn.setToolTip(
                    "Modo personalizado (ID 19): somente leitura nesta tela. "
                    "Selecione um efeito padrão (0–18) para gravar no teclado."
                )
            grid.addWidget(btn, idx // 3, idx % 3)
            self.rgb_effect_buttons[spec.effect_id] = btn
        grid.setRowStretch((len(ordered_specs) + 2) // 3, 1)
        eff_scroll.setWidget(eff_inner)
        left_col.addWidget(eff_scroll, 1)
        split.addLayout(left_col, 3)

        vdiv = QFrame()
        vdiv.setProperty("role", "vdivider")
        split.addWidget(vdiv)

        # Right area: Random color toggle, 7 preset swatches, brightness/speed sliders+spinboxes, interactive HSV picker
        right_col = QHBoxLayout()
        right_col.setSpacing(16)

        ctrl_col = QVBoxLayout()
        ctrl_col.setSpacing(6)

        rand_row = QHBoxLayout()
        rand_lbl = QLabel("Cor aleatória")
        rand_lbl.setProperty("role", "section-label")
        rand_row.addWidget(rand_lbl)
        rand_row.addStretch()
        self.rgb_random_toggle = ToggleSwitch(True)
        self.rgb_random_toggle.setToolTip("Usa índice de cor 7 (cor aleatória / mista no firmware)")
        self.rgb_random_toggle.toggled.connect(self._on_rgb_random_toggled)
        rand_row.addWidget(self.rgb_random_toggle)
        ctrl_col.addLayout(rand_row)

        sw_hdr = QHBoxLayout()
        sw_lbl = QLabel("Cores predefinidas")
        sw_lbl.setProperty("role", "section-label")
        sw_hdr.addWidget(sw_lbl)
        sw_hdr.addStretch()
        self.rgb_hex_label = QLabel("#FF0000")
        self.rgb_hex_label.setProperty("role", "layout-pill")
        sw_hdr.addWidget(self.rgb_hex_label)
        ctrl_col.addLayout(sw_hdr)

        sw_row = QHBoxLayout()
        sw_row.setSpacing(6)
        self.rgb_swatch_buttons: list[tuple[QPushButton, tuple[int, int, int]]] = []
        for color_name, rgb_tuple in PRESET_COLORS:
            hex_color = f"#{rgb_tuple[0]:02X}{rgb_tuple[1]:02X}{rgb_tuple[2]:02X}"
            sw = QPushButton()
            sw.setFixedSize(26, 26)
            sw.setCursor(Qt.CursorShape.PointingHandCursor)
            sw.setToolTip(f"{color_name} ({hex_color}) — aplica como cor fixa (índice 0)")
            sw.clicked.connect(lambda _checked=False, col=rgb_tuple: self._on_rgb_swatch_clicked(col))
            sw_row.addWidget(sw)
            self.rgb_swatch_buttons.append((sw, rgb_tuple))

        self.rgb_color_dialog_btn = QPushButton("Cor...")
        self.rgb_color_dialog_btn.setFixedHeight(26)
        self.rgb_color_dialog_btn.setToolTip("Abrir seletor completo de cor RGB fixa (índice 0)")
        self.rgb_color_dialog_btn.clicked.connect(self._choose_rgb_color_dialog)
        sw_row.addWidget(self.rgb_color_dialog_btn)
        sw_row.addStretch()
        ctrl_col.addLayout(sw_row)

        # Brightness row (0..20)
        b_hdr = QHBoxLayout()
        b_lbl = QLabel("Brilho")
        b_lbl.setProperty("role", "section-label")
        b_hdr.addWidget(b_lbl)
        b_hdr.addStretch()
        self.rgb_brightness_val_lbl = QLabel("15 / 20")
        self.rgb_brightness_val_lbl.setProperty("role", "muted")
        b_hdr.addWidget(self.rgb_brightness_val_lbl)
        self.rgb_brightness_spin = QSpinBox()
        self.rgb_brightness_spin.setRange(BRIGHTNESS_MIN, BRIGHTNESS_MAX)
        self.rgb_brightness_spin.setValue(15)
        self.rgb_brightness_spin.setFixedWidth(68)
        self.rgb_brightness_spin.valueChanged.connect(self._on_rgb_brightness_spin_changed)
        b_hdr.addWidget(self.rgb_brightness_spin)
        ctrl_col.addLayout(b_hdr)

        self.rgb_brightness_slider = QSlider(Qt.Orientation.Horizontal)
        self.rgb_brightness_slider.setRange(BRIGHTNESS_MIN, BRIGHTNESS_MAX)
        self.rgb_brightness_slider.setValue(15)
        self.rgb_brightness_slider.valueChanged.connect(self._on_rgb_brightness_slider_changed)
        ctrl_col.addWidget(self.rgb_brightness_slider)

        # Speed row (1..4)
        s_hdr = QHBoxLayout()
        s_lbl = QLabel("Velocidade")
        s_lbl.setProperty("role", "section-label")
        s_hdr.addWidget(s_lbl)
        s_hdr.addStretch()
        self.rgb_speed_val_lbl = QLabel("1 / 4")
        self.rgb_speed_val_lbl.setProperty("role", "muted")
        s_hdr.addWidget(self.rgb_speed_val_lbl)
        self.rgb_speed_spin = QSpinBox()
        self.rgb_speed_spin.setRange(SPEED_MIN, SPEED_MAX)
        self.rgb_speed_spin.setValue(1)
        self.rgb_speed_spin.setFixedWidth(68)
        self.rgb_speed_spin.valueChanged.connect(self._on_rgb_speed_spin_changed)
        s_hdr.addWidget(self.rgb_speed_spin)
        ctrl_col.addLayout(s_hdr)

        self.rgb_speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.rgb_speed_slider.setRange(SPEED_MIN, SPEED_MAX)
        self.rgb_speed_slider.setValue(1)
        self.rgb_speed_slider.valueChanged.connect(self._on_rgb_speed_slider_changed)
        ctrl_col.addWidget(self.rgb_speed_slider)

        ctrl_col.addStretch()
        right_col.addLayout(ctrl_col, 1)

        self.rgb_spectrum = ColorSpectrumPicker()
        self.rgb_spectrum.set_color(self._rgb_color)
        self.rgb_spectrum.color_changed.connect(self._on_rgb_spectrum_changed)
        right_col.addWidget(self.rgb_spectrum)
        split.addLayout(right_col, 3)

        cbox.addLayout(split)

        # Custom Mode (ID 19) per-key painting toolbar (2 clean rows so no button text ever clips)
        self.rgb_custom_bar = QFrame()
        self.rgb_custom_bar.setProperty("role", "panel")
        cb_outer = QVBoxLayout(self.rgb_custom_bar)
        cb_outer.setContentsMargins(10, 5, 10, 5)
        cb_outer.setSpacing(4)

        cb_lay = QHBoxLayout()
        cb_lay.setContentsMargins(0, 0, 0, 0)
        cb_lay.setSpacing(6)

        cb_lbl = QLabel("Pintura por tecla:")
        cb_lbl.setProperty("role", "section-label")
        cb_lay.addWidget(cb_lbl)

        self.custom_brush_btn = QPushButton("Pincel")
        self.custom_brush_btn.setProperty("role", "quick-btn")
        self.custom_brush_btn.setProperty("active", True)
        self.custom_brush_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.custom_brush_btn.setToolTip("Clique ou arraste no mapa acima para pintar teclas com a cor selecionada")
        self.custom_brush_btn.clicked.connect(lambda: self._set_custom_tool("brush"))
        cb_lay.addWidget(self.custom_brush_btn)

        self.custom_eraser_btn = QPushButton("Borracha")
        self.custom_eraser_btn.setProperty("role", "quick-btn")
        self.custom_eraser_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.custom_eraser_btn.setToolTip("Clique ou arraste no mapa acima para apagar teclas (#000000)")
        self.custom_eraser_btn.clicked.connect(lambda: self._set_custom_tool("eraser"))
        cb_lay.addWidget(self.custom_eraser_btn)

        cb_lay.addSpacing(8)
        for p_label, p_mode, p_tip in (
            ("WASD", "wasd", "Pintar apenas W, A, S, D com a cor ativa"),
            ("Setas", "arrows", "Pintar as setas direcionais com a cor ativa"),
            ("Pintar tudo", "all", "Preencher todas as 69 teclas com a cor ativa"),
            ("Apagar tudo", "clear", "Apagar todas as 69 teclas (#000000)"),
        ):
            pbtn = QPushButton(p_label)
            pbtn.setProperty("role", "quick-btn")
            pbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            pbtn.setToolTip(p_tip)
            pbtn.clicked.connect(lambda _c=False, m=p_mode: self._apply_custom_preset(m))
            cb_lay.addWidget(pbtn)

        cb_lay.addStretch()

        self.custom_reload_keys_btn = QPushButton("Ler teclas")
        self.custom_reload_keys_btn.setProperty("role", "quick-btn")
        self.custom_reload_keys_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.custom_reload_keys_btn.setToolTip("Recarrega as cores das 69 teclas do teclado via 0x86/0x00")
        self.custom_reload_keys_btn.clicked.connect(self._reload_custom_keys)
        cb_lay.addWidget(self.custom_reload_keys_btn)
        cb_outer.addLayout(cb_lay)

        # Dedicated row for unsaved draft / mismatch actions (zero truncation at any window width)
        self.custom_draft_bar = QWidget()
        draft_lay = QHBoxLayout(self.custom_draft_bar)
        draft_lay.setContentsMargins(0, 0, 0, 0)
        draft_lay.setSpacing(8)

        self.custom_draft_lbl = QLabel("Rascunho pendente (não salvo em 0x86/0x00):")
        self.custom_draft_lbl.setProperty("role", "muted")
        draft_lay.addWidget(self.custom_draft_lbl)
        draft_lay.addStretch()

        self.custom_switch_profile_btn = QPushButton("Trocar para Perfil 2 (Fn+C)")
        self.custom_switch_profile_btn.setProperty("role", "primary")
        self.custom_switch_profile_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.custom_switch_profile_btn.setToolTip(
            "Troca o teclado para a Configuração a bordo 2 (Fn+C) via 0x10/0x00, onde a gravação do Modo personalizado persiste na flash"
        )
        self.custom_switch_profile_btn.clicked.connect(
            lambda: self._switch_onboard_profile(1, enter_custom=True)
        )
        draft_lay.addWidget(self.custom_switch_profile_btn)

        self.custom_retry_btn = QPushButton("Tentar novamente")
        self.custom_retry_btn.setProperty("role", "quick-btn")
        self.custom_retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.custom_retry_btn.setToolTip("Reenvia o rascunho pendente (dirty set) via 0x06/0x00 e verifica com 0x86/0x00")
        self.custom_retry_btn.clicked.connect(self._retry_custom_rgb_writes)
        draft_lay.addWidget(self.custom_retry_btn)

        self.custom_discard_btn = QPushButton("Descartar rascunho")
        self.custom_discard_btn.setProperty("role", "quick-btn")
        self.custom_discard_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.custom_discard_btn.setToolTip("Descarta alterações locais não confirmadas e restaura a última leitura 0x86/0x00")
        self.custom_discard_btn.clicked.connect(self._discard_custom_rgb_draft)
        draft_lay.addWidget(self.custom_discard_btn)

        self.custom_diag_btn = QPushButton("Ver diagnóstico")
        self.custom_diag_btn.setProperty("role", "quick-btn")
        self.custom_diag_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.custom_diag_btn.setToolTip("Exibe divergências por ID entre TX 0x06/0x00, eco e readback 0x86/0x00")
        self.custom_diag_btn.clicked.connect(self._show_custom_rgb_diagnostics)
        draft_lay.addWidget(self.custom_diag_btn)

        self.custom_draft_bar.setVisible(False)
        cb_outer.addWidget(self.custom_draft_bar)

        self.rgb_custom_bar.setVisible(False)
        cbox.addWidget(self.rgb_custom_bar)

        div_bottom = QFrame()
        div_bottom.setProperty("role", "divider")
        cbox.addWidget(div_bottom)

        # Status confirmation banner + explicit Read / Revert / Apply actions
        self.rgb_status_banner = QLabel(
            "Modo prévia visual (sem teclado conectado) — os controles simulam o efeito no mapa acima e não gravam no hardware."
        )
        self.rgb_status_banner.setProperty("role", "confirm-idle")
        self.rgb_status_banner.setWordWrap(True)
        cbox.addWidget(self.rgb_status_banner)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)

        self.rgb_reload_btn = QPushButton("Ler do teclado")
        self.rgb_reload_btn.setEnabled(False)
        self.rgb_reload_btn.setToolTip("Consulta o estado RGB atual via 0x84/0x01 sem alterar o teclado")
        self.rgb_reload_btn.clicked.connect(self.load_rgb)
        action_row.addWidget(self.rgb_reload_btn)

        self.rgb_revert_btn = QPushButton("Restaurar lido")
        self.rgb_revert_btn.setEnabled(False)
        self.rgb_revert_btn.setToolTip("Descarta alterações locais não aplicadas e volta ao último valor lido do teclado")
        self.rgb_revert_btn.clicked.connect(self._revert_rgb_to_hardware)
        action_row.addWidget(self.rgb_revert_btn)

        action_row.addStretch()

        self.rgb_apply_btn = QPushButton("Aplicar ao teclado")
        self.rgb_apply_btn.setProperty("role", "accent")
        self.rgb_apply_btn.setEnabled(False)
        self.rgb_apply_btn.setToolTip("Grava o efeito RGB via 0x04/0x01 e confere a leitura de volta via 0x84/0x01")
        self.rgb_apply_btn.clicked.connect(self.save_rgb)
        action_row.addWidget(self.rgb_apply_btn)

        cbox.addLayout(action_row)
        box.addWidget(container)
        box.addStretch()
        self._register("rgb", widget)

    # ── Page 3: Mural (Prioridade 3 — imagem/GIF/vídeo/tela/fluido com streaming 0x08/0x01 & 0x08/0x02) ──
    def _mural_page(self) -> None:
        widget = QWidget()
        outer = QHBoxLayout(widget)
        outer.setContentsMargins(12, 8, 12, 16)
        outer.setSpacing(14)

        # Column 1: "My effects" Personal Gallery + Media Import + Screen/Fluid + Presets + Local Setups
        lib_frame, lib = panel(
            "My effects",
            "Galeria pessoal local (imagem, GIF, vídeo), captura de tela, fluido reativo e presets.",
            badge=("Local · 0x08/0x01", "badge-connected"),
        )
        lib_frame.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        lib_frame.setFixedWidth(256)

        import_row = QHBoxLayout()
        import_row.setSpacing(6)
        self.mural_import_btn = QPushButton("+ Imagem / GIF / Vídeo")
        self.mural_import_btn.setProperty("role", "accent")
        self.mural_import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mural_import_btn.setToolTip("Carrega arquivo local (PNG/JPG/GIF/WebP/MP4/WebM/MKV) sem envio para nuvem")
        self.mural_import_btn.clicked.connect(self._mural_import_media)
        import_row.addWidget(self.mural_import_btn, 1)
        lib.addLayout(import_row)

        web_button = QPushButton("Fundo web / HTML / Spline")
        web_button.setToolTip("Carregar cena web (HTML, JavaScript, Spline ou Unicorn Studio)")
        web_button.clicked.connect(self._open_web_background)
        lib.addWidget(web_button)

        live_src_row = QHBoxLayout()
        live_src_row.setSpacing(6)
        self.mural_screen_btn = QPushButton("Captura de tela")
        self.mural_screen_btn.setProperty("role", "quick-btn")
        self.mural_screen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mural_screen_btn.setToolTip("Solicita escolha de tela/monitor na UI para espelhar cores no teclado")
        self.mural_screen_btn.clicked.connect(self._mural_select_screen_capture)
        live_src_row.addWidget(self.mural_screen_btn, 1)

        self.mural_fluid_btn = QPushButton("Gradiente fluido")
        self.mural_fluid_btn.setProperty("role", "quick-btn")
        self.mural_fluid_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mural_fluid_btn.setToolTip("Alimenta o Mural com o mesmo gradiente monocromático da tela inicial")
        self.mural_fluid_btn.clicked.connect(self._mural_select_fluid)
        live_src_row.addWidget(self.mural_fluid_btn, 1)
        lib.addLayout(live_src_row)

        preset_lbl = QLabel("Efeitos luminosos & calibração")
        preset_lbl.setProperty("role", "section-label")
        lib.addWidget(preset_lbl)

        self.mural_cards: list[QPushButton] = []
        self._mural_preset_buttons: dict[str, QPushButton] = {}
        preset_css = {
            "rainbow": "qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #ef4444,stop:0.33 #22c55e,stop:0.66 #3b82f6,stop:1 #a855f7)",
            "scan": "qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #0f172a,stop:0.5 #38bdf8,stop:1 #0f172a)",
            "aurora": "qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #0ea5e9,stop:1 #a855f7)",
            "nebula": "qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #1e1b4b,stop:0.5 #be185d,stop:1 #312e81)",
            "emerald": "qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #064e3b,stop:1 #3ddc97)",
            "quadrants": "qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #ef4444,stop:0.35 #22c55e,stop:0.68 #2563eb,stop:1 #eab308)",
        }
        pg = QGridLayout()
        pg.setSpacing(6)
        for idx, (pid, pname, pdesc) in enumerate(BUILTIN_PRESETS):
            card_btn = QPushButton()
            card_btn.setProperty("role", "mural-card")
            card_btn.setProperty("active", pid == "aurora")
            card_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            card_btn.setFixedHeight(70)
            card_btn.setToolTip(pdesc)
            tlay = QVBoxLayout(card_btn)
            tlay.setContentsMargins(6, 5, 6, 5)
            tlay.setSpacing(3)
            thumb = QFrame()
            thumb.setFixedHeight(36)
            thumb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            thumb.setStyleSheet(
                f"background: {preset_css.get(pid, '#1e293b')}; border-radius: 6px; border: 1px solid #2b3854;"
            )
            tlay.addWidget(thumb)
            clbl = QLabel("Quadrantes" if pid == "quadrants" else pname)
            clbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            clbl.setProperty("role", "section-label")
            tlay.addWidget(clbl)
            card_btn.clicked.connect(lambda _c=False, p=pid, n=pname, b=card_btn: self._mural_select_preset(p, n, b))
            self.mural_cards.append(card_btn)
            self._mural_preset_buttons[pid] = card_btn
            pg.addWidget(card_btn, idx // 2, idx % 2)
        lib.addLayout(pg)

        setups_hdr = QHBoxLayout()
        slbl = QLabel("Setups salvos (local)")
        slbl.setProperty("role", "section-label")
        setups_hdr.addWidget(slbl)
        setups_hdr.addStretch()
        save_setup_btn = QPushButton("Salvar")
        save_setup_btn.setProperty("role", "quick-btn")
        save_setup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_setup_btn.setToolTip("Salva fonte, recorte, brilho e realce localmente em JSON")
        save_setup_btn.clicked.connect(self._mural_save_current_setup)
        setups_hdr.addWidget(save_setup_btn)
        lib.addLayout(setups_hdr)

        self.mural_setups_box = QVBoxLayout()
        self.mural_setups_box.setSpacing(4)
        lib.addLayout(self.mural_setups_box)
        self._refresh_mural_setups_list()

        lib.addStretch()
        outer.addWidget(lib_frame)

        # Column 2: Central Croppable Image/Video/Fluid Canvas + Controls + Diagnostics
        mid_col = QVBoxLayout()
        mid_col.setSpacing(TOKENS.space_3)

        self.mural_canvas = MuralCanvasWidget(theme=self._theme)
        self.mural_canvas.set_key_rects(
            normalize_layout_rects([k for k, _ in self.keyboard.keys])
        )
        self.mural_canvas.crop_changed.connect(self._on_mural_crop_changed)
        mid_col.addWidget(self.mural_canvas)
        self.mural_preview = self.mural_canvas

        toolbar = QFrame()
        toolbar.setProperty("role", "panel")
        toolbar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        tb_outer = QVBoxLayout(toolbar)
        tb_outer.setContentsMargins(TOKENS.space_3, TOKENS.space_2, TOKENS.space_3, TOKENS.space_2)
        tb_outer.setSpacing(TOKENS.space_2)

        tb_row1 = QHBoxLayout()
        tb_row1.setContentsMargins(0, 0, 0, 0)
        tb_row1.setSpacing(TOKENS.space_2)
        for lbl, fn, tip in (
            ("Girar 90°", self._mural_rotate_90, "Rotaciona a fonte em 90°"),
            ("Ajustar", self._mural_crop_fit, "Centraliza o overlay com margem"),
            ("Preencher", self._mural_crop_fill, "Expande o overlay para 100% da imagem"),
            ("Zoom +", lambda: self._mural_zoom(0.88), "Aproxima a área amostrada"),
            ("Zoom −", lambda: self._mural_zoom(1.14), "Afasta a área amostrada"),
        ):
            b = QPushButton(lbl)
            b.setProperty("role", "quick-btn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            tb_row1.addWidget(b)
        tb_row1.addStretch(1)
        tb_outer.addLayout(tb_row1)

        tb_row2 = QHBoxLayout()
        tb_row2.setContentsMargins(0, 0, 0, 0)
        tb_row2.setSpacing(TOKENS.space_2)
        br_lbl = QLabel("Brilho")
        br_lbl.setProperty("role", "section-label")
        tb_row2.addWidget(br_lbl)
        self.mural_brightness_slider = QSlider(Qt.Orientation.Horizontal)
        self.mural_brightness_slider.setRange(10, 100)
        self.mural_brightness_slider.setValue(100)
        self.mural_brightness_slider.setMinimumWidth(88)
        self.mural_brightness_slider.setMaximumWidth(140)
        self.mural_brightness_slider.valueChanged.connect(self._on_mural_brightness_changed)
        tb_row2.addWidget(self.mural_brightness_slider)

        tb_row2.addSpacing(TOKENS.space_2)
        re_lbl = QLabel("Realce")
        re_lbl.setProperty("role", "section-label")
        tb_row2.addWidget(re_lbl)
        self.mural_boost_toggle = ToggleSwitch(True)
        self.mural_boost_toggle.toggled.connect(self._on_mural_boost_toggled)
        tb_row2.addWidget(self.mural_boost_toggle)

        tb_row2.addStretch(1)
        self.mural_stream_btn = QPushButton("Iniciar no teclado")
        self.mural_stream_btn.setProperty("role", "accent")
        self.mural_stream_btn.setFixedHeight(TOKENS.control_height)
        self.mural_stream_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mural_stream_btn.clicked.connect(self._toggle_mural_streaming)
        tb_row2.addWidget(self.mural_stream_btn)
        tb_outer.addLayout(tb_row2)
        mid_col.addWidget(toolbar)

        diag_frame, dbox = panel(
            "Streaming em tempo real & diagnóstico",
            "Amostragem por média de área em canvas 320×180 com fila de tamanho 1 e restauração automática ao parar, desconectar ou fechar.",
        )
        self.mural_status_banner = QLabel("Pronto · prévia ao vivo ativa (conecte o teclado para iniciar streaming via 0x08/0x01).")
        self.mural_status_banner.setProperty("role", "confirm-idle")
        self.mural_status_banner.setWordWrap(True)
        dbox.addWidget(self.mural_status_banner)

        self.mural_diag_label = QLabel(
            f"Estratégia: {self._mural_strategy.value} · FPS: 0.0 · Enviados: 0 · Ignorados (iguais): 0 · Descartados: 0"
        )
        self.mural_diag_label.setProperty("role", "muted")
        self.mural_diag_label.setWordWrap(True)
        dbox.addWidget(self.mural_diag_label)
        mid_col.addWidget(diag_frame)
        mid_col.addStretch(1)
        outer.addLayout(mid_col, 2)

        # Column 3: Right Context Panel
        right_frame, rbox = panel(
            "Estado & orientação",
            "Controlador único de iluminação: iniciar o Mural salva o efeito atual; ao parar, desconectar ou fechar, o efeito anterior é restaurado.",
        )
        right_frame.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        right_frame.setFixedWidth(214)

        self.mural_ctx_device = QLabel("Dispositivo: offline")
        self.mural_ctx_device.setProperty("role", "section-label")
        self.mural_ctx_device.setWordWrap(True)
        rbox.addWidget(self.mural_ctx_device)

        self.mural_ctx_strategy = QLabel(f"Rota HID: {self._mural_strategy.value}\n(0x08/0x01 agrupado · 0x08/0x02 uniforme)")
        self.mural_ctx_strategy.setProperty("role", "muted")
        self.mural_ctx_strategy.setWordWrap(True)
        rbox.addWidget(self.mural_ctx_strategy)

        self.mural_ctx_crop = QLabel("Recorte: X=8% Y=12% · 84%×76% · 0°")
        self.mural_ctx_crop.setProperty("role", "muted")
        self.mural_ctx_crop.setWordWrap(True)
        rbox.addWidget(self.mural_ctx_crop)

        quad_btn = QPushButton("Testar quadrantes")
        quad_btn.setProperty("role", "quick-btn")
        quad_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quad_btn.setToolTip("Carrega padrão de 4 quadrantes (Vermelho/Verde/Azul/Amarelo) para conferir correspondência espacial")
        quad_btn.clicked.connect(
            lambda: self._mural_select_preset("quadrants", "Quadrantes (Calibração)", self._mural_preset_buttons.get("quadrants"))
        )
        rbox.addWidget(quad_btn)

        go_rgb = QPushButton("Abrir editor RGB")
        go_rgb.setProperty("role", "quick-btn")
        go_rgb.clicked.connect(lambda: self.show_page("rgb"))
        rbox.addWidget(go_rgb)
        rbox.addStretch()
        outer.addWidget(right_frame)

        self._register("mural", widget)

    # ── Page: Temas (dynamic theme switcher with visual mockup previews) ──
    def _themes_page(self) -> None:
        widget = QWidget()
        box = QVBoxLayout(widget)
        box.setContentsMargins(16, 8, 16, 20)
        box.setSpacing(14)

        hdr = QHBoxLayout()
        title = QLabel("Temas da interface")
        title.setProperty("role", "page-title")
        hdr.addWidget(title)
        self.themes_active_pill = QLabel(f"Ativo: {self._theme.name}")
        self.themes_active_pill.setProperty("role", "badge-verified")
        hdr.addWidget(self.themes_active_pill)
        hdr.addStretch()
        box.addLayout(hdr)

        subtitle = QLabel(
            "Alterne instantaneamente a aparência completa do aplicativo. A escolha é salva automaticamente para as próximas sessões (Linux e Windows)."
        )
        subtitle.setWordWrap(True)
        subtitle.setProperty("role", "muted")
        box.addWidget(subtitle)


        cards_grid = QGridLayout()
        cards_grid.setSpacing(16)

        for idx, spec in enumerate(THEMES):
            card = QFrame()
            card.setProperty("role", "theme-card")
            card.setProperty("active", spec.theme_id == self._theme.theme_id)
            clay = QVBoxLayout(card)
            clay.setContentsMargins(16, 16, 16, 16)
            clay.setSpacing(10)

            mockup = ThemeMockupPreview(spec)
            mockup.clicked.connect(lambda tid=spec.theme_id: self.apply_theme(tid, persist=True))
            clay.addWidget(mockup)

            top_meta = QHBoxLayout()
            name_lbl = QLabel(spec.name)
            name_lbl.setProperty("role", "panel-title")
            top_meta.addWidget(name_lbl)
            top_meta.addStretch()
            badge = QLabel("Ativo" if spec.theme_id == self._theme.theme_id else "Disponível")
            badge.setProperty(
                "role",
                "badge-verified" if spec.theme_id == self._theme.theme_id else "badge-pending",
            )
            top_meta.addWidget(badge)
            clay.addLayout(top_meta)

            tag_lbl = QLabel(spec.tagline)
            tag_lbl.setProperty("role", "section-label")
            clay.addWidget(tag_lbl)

            desc_lbl = QLabel(spec.description)
            desc_lbl.setWordWrap(True)
            desc_lbl.setProperty("role", "muted")
            clay.addWidget(desc_lbl)

            # Palette token preview dots
            dots_row = QHBoxLayout()
            dots_row.setSpacing(6)
            for dot_label, dot_hex in (
                ("Fundo", spec.canvas_bg),
                ("Superfície", spec.surface_bg),
                ("Elevado", spec.elevated_bg),
                ("Destaque", spec.accent),
                ("Status", spec.success),
            ):
                dot = QFrame()
                dot.setFixedSize(16, 16)
                dot.setToolTip(f"{dot_label}: {dot_hex}")
                dot.setStyleSheet(
                    f"background: {dot_hex}; border: 1px solid {spec.border_color}; border-radius: 8px;"
                )
                dots_row.addWidget(dot)
            dots_row.addStretch()
            clay.addLayout(dots_row)

            apply_btn = QPushButton(
                "Tema ativo" if spec.theme_id == self._theme.theme_id else f"Usar {spec.name}"
            )
            apply_btn.setProperty("role", "accent")
            apply_btn.setEnabled(spec.theme_id != self._theme.theme_id)
            apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            apply_btn.clicked.connect(lambda _checked=False, tid=spec.theme_id: self.apply_theme(tid, persist=True))
            clay.addWidget(apply_btn)

            self._theme_cards[spec.theme_id] = (card, badge, apply_btn)
            cards_grid.addWidget(card, idx // 2, idx % 2)

        box.addLayout(cards_grid)

        note_frame, _ = panel(
            "Arquitetura extensível de temas",
            "Os temas aplicam stylesheet QSS e tokens de pintura vetorial (teclas, switches, visualizador magnético e ícones) sem alterar nenhuma função HID ou estado do teclado conectado.",
            badge=("Persistência local", "badge-preview"),
        )
        box.addWidget(note_frame)
        box.addStretch()
        self._register("themes", widget)

    # ── Page 4: Botões personalizáveis — Chave básica & Camadas (Prioridade 2) ──
    def _basic_page(self) -> None:
        widget = QWidget()
        box = QVBoxLayout(widget)
        box.setContentsMargins(16, 4, 16, 12)
        box.setSpacing(10)

        insp_frame = QFrame()
        insp_frame.setProperty("role", "panel")
        ibox = QVBoxLayout(insp_frame)
        ibox.setContentsMargins(14, 10, 14, 10)
        ibox.setSpacing(6)

        top_info = QHBoxLayout()
        top_info.setSpacing(10)
        self.basic_key_id_lbl = QLabel("Tecla: nenhuma selecionada")
        self.basic_key_id_lbl.setProperty("role", "section-label")
        top_info.addWidget(self.basic_key_id_lbl)

        self.basic_key_code_lbl = QLabel("Código: —")
        self.basic_key_code_lbl.setProperty("role", "layout-pill")
        top_info.addWidget(self.basic_key_code_lbl)

        self.basic_key_func_lbl = QLabel("Função: —")
        self.basic_key_func_lbl.setProperty("role", "muted")
        top_info.addWidget(self.basic_key_func_lbl, 1)

        self.basic_layer_pill = QLabel("Editando: Camada padrão · Windows (param 0x00)")
        self.basic_layer_pill.setProperty("role", "layout-pill")
        top_info.addWidget(self.basic_layer_pill)
        ibox.addLayout(top_info)

        self.basic_status_banner = QLabel(
            "Conecte o M68 HE ou clique em 'Ler camada' para carregar os 69 códigos reais via 0x83/p. "
            "Códigos especiais (0x07, 0x08, 0x09, 0x0D, 0x11) são preservados integralmente em 32 bits."
        )
        self.basic_status_banner.setProperty("role", "confirm-idle")
        self.basic_status_banner.setWordWrap(True)
        ibox.addWidget(self.basic_status_banner)

        self.basic_test_output = QLabel("Teste de tecla: inativo (clique em 'Testar' no painel de camadas para validar).")
        self.basic_test_output.setProperty("role", "muted")
        self.basic_test_output.setVisible(False)
        ibox.addWidget(self.basic_test_output)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.basic_read_btn = QPushButton("Ler camada (0x83)")
        self.basic_read_btn.setProperty("role", "quick-btn")
        self.basic_read_btn.clicked.connect(self._load_current_keymap_layer)
        btn_row.addWidget(self.basic_read_btn)

        self.basic_restore_key_btn = QPushButton("Restaurar tecla")
        self.basic_restore_key_btn.setProperty("role", "quick-btn")
        self.basic_restore_key_btn.setToolTip("Reverte apenas a(s) tecla(s) selecionada(s) ao valor lido da camada")
        self.basic_restore_key_btn.clicked.connect(self._restore_selected_basic_keys)
        btn_row.addWidget(self.basic_restore_key_btn)

        self.basic_cancel_btn = QPushButton("Cancelar alterações")
        self.basic_cancel_btn.setProperty("role", "quick-btn")
        self.basic_cancel_btn.clicked.connect(self._cancel_basic_layer_changes)
        btn_row.addWidget(self.basic_cancel_btn)

        btn_row.addStretch()

        self.basic_apply_btn = QPushButton("Aplicar à camada (0x03)")
        self.basic_apply_btn.setProperty("role", "accent")
        self.basic_apply_btn.setEnabled(False)
        self.basic_apply_btn.clicked.connect(self._apply_basic_layer_changes)
        btn_row.addWidget(self.basic_apply_btn)
        ibox.addLayout(btn_row)
        box.addWidget(insp_frame)

        cat_frame, cbox = panel(
            "Catálogo de funções & remapeamento",
            "Busque por nome ou código hex. Selecione uma tecla física acima e clique em qualquer botão (ou arraste até a tecla desejada).",
        )

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.basic_search_input = QLineEdit()
        self.basic_search_input.setPlaceholderText("Pesquisar tecla, atalho, mídia, iluminação ou código hex (ex.: Esc, Ç, Ctrl+C, 0x29)...")
        self.basic_search_input.textChanged.connect(self._rebuild_basic_catalog_grid)
        search_row.addWidget(self.basic_search_input, 1)

        from .profile_controls import AppSelect
        self.basic_cat_combo = AppSelect()
        self.basic_cat_combo.setFixedWidth(188)
        for cat_name in KEYCODE_CATEGORIES:
            self.basic_cat_combo.addItem(cat_name, cat_name)
        self.basic_cat_combo.set_theme(self._theme)
        self.basic_cat_combo.currentIndexChanged.connect(lambda _i: self._rebuild_basic_catalog_grid())
        search_row.addWidget(self.basic_cat_combo)
        cbox.addLayout(search_row)

        pill_row = QHBoxLayout()
        pill_row.setSpacing(4)
        self.basic_cat_buttons: dict[str, QPushButton] = {}
        for cat_name in KEYCODE_CATEGORIES:
            pbtn = QPushButton(cat_name)
            pbtn.setProperty("role", "quick-btn")
            pbtn.setProperty("active", cat_name == "Chave completa")
            pbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            pbtn.clicked.connect(lambda _c=False, cn=cat_name: self._select_basic_category(cn))
            pill_row.addWidget(pbtn)
            self.basic_cat_buttons[cat_name] = pbtn
        pill_row.addStretch()
        cbox.addLayout(pill_row)

        # Visual Full Clickable Keyboard Picker (shown for "Chave completa" and "Chave básica")
        self.basic_visual_keyboard = VisualKeyboardPickerWidget(theme=self._theme)
        self.basic_visual_keyboard.keycode_selected.connect(self._on_basic_palette_clicked)
        cbox.addWidget(self.basic_visual_keyboard)

        # Tile Grid (shown for Mouse, Editar, Navegação, Windows, Eficiência, Sistema, Multimídia, Iluminação)
        self._basic_cat_scroll = QScrollArea()
        self._basic_cat_scroll.setWidgetResizable(True)
        self._basic_cat_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._basic_cat_scroll.setMinimumHeight(210)
        self._basic_cat_scroll.setMaximumHeight(290)
        self._basic_grid_host = QWidget()
        self._basic_grid = QGridLayout(self._basic_grid_host)
        self._basic_grid.setContentsMargins(2, 4, 2, 4)
        self._basic_grid.setSpacing(6)
        self._basic_cat_scroll.setWidget(self._basic_grid_host)
        cbox.addWidget(self._basic_cat_scroll)

        rf_row = QHBoxLayout()
        rf_row.setSpacing(8)
        rf_lbl = QLabel("Rapid Fire (0x10):")
        rf_lbl.setProperty("role", "section-label")
        rf_row.addWidget(rf_lbl)

        self.rf_hid_spin = QSpinBox()
        self.rf_hid_spin.setPrefix("HID 0x")
        self.rf_hid_spin.setDisplayIntegerBase(16)
        self.rf_hid_spin.setRange(0x04, 0x87)
        self.rf_hid_spin.setValue(0x04)
        rf_row.addWidget(self.rf_hid_spin)

        self.rf_count_spin = QSpinBox()
        self.rf_count_spin.setPrefix("Repetições: ")
        self.rf_count_spin.setRange(0, 255)
        self.rf_count_spin.setValue(5)
        rf_row.addWidget(self.rf_count_spin)

        self.rf_interval_spin = QSpinBox()
        self.rf_interval_spin.setPrefix("Intervalo: ")
        self.rf_interval_spin.setSuffix(" ms")
        self.rf_interval_spin.setRange(1, 255)
        self.rf_interval_spin.setValue(20)
        rf_row.addWidget(self.rf_interval_spin)

        rf_assign_btn = QPushButton("Atribuir Rapid Fire")
        rf_assign_btn.setProperty("role", "quick-btn")
        rf_assign_btn.clicked.connect(self._assign_rapid_fire_to_selected)
        rf_row.addWidget(rf_assign_btn)
        rf_row.addStretch()
        cbox.addLayout(rf_row)

        box.addWidget(cat_frame)
        box.addStretch()
        self._rebuild_basic_catalog_grid()
        self._register("basic", widget)

    # ── Page 5: Chave avançada (matches docs/reference/advanced-key.png) ──
    def _advanced_page(self) -> None:
        widget, box = page("Chave avançada")
        row = QHBoxLayout()
        row.setSpacing(14)

        # Panel 1: Adicionar chave avançada
        add_frame, add_box = panel(
            "Adicionar chave avançada",
            "Escolha uma função avançada para vincular a teclas do teclado.",
            badge=("Protocolo pendente", "badge-pending"),
        )
        adv_items = [
            ("MPT", "Disparo multiponto (MPT)", "Um único botão aciona até três funções diferentes em três profundidades."),
            ("SOCD", "Liberação Instantânea (SOCD)", "Monitora dois botões opostos e prioriza a direção conforme a regra escolhida."),
            ("DKS", "Dinâmica de tecla (DKS)", "Dispara ações distintas ao pressionar fundo e ao retornar a tecla."),
            ("MT", "Mod Tap (MT)", "Toque rápido envia uma tecla; manter pressionado ativa um modificador."),
        ]
        for code, heading, desc in adv_items:
            card = QFrame()
            card.setProperty("role", "subcard")
            clay = QHBoxLayout(card)
            clay.setContentsMargins(12, 10, 12, 10)
            clay.setSpacing(10)
            tag = QLabel(code)
            tag.setFixedSize(44, 30)
            tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tag.setProperty("role", "adv-tag")
            clay.addWidget(tag)
            tcol = QVBoxLayout()
            tcol.setSpacing(2)
            hlbl = QLabel(heading)
            hlbl.setProperty("role", "card-heading")
            dlbl = QLabel(desc)
            dlbl.setProperty("role", "muted")
            dlbl.setWordWrap(True)
            tcol.addWidget(hlbl)
            tcol.addWidget(dlbl)
            clay.addLayout(tcol, 1)
            add_box.addWidget(card)
        add_box.addStretch()
        row.addWidget(add_frame, 1)

        # Panel 2: Chave avançada ativada
        act_frame, act_box = panel(
            "Chave avançada ativada",
            "Selecione uma tecla avançada configurada para editar.",
        )
        act_box.addStretch()
        empty = QLabel("Nenhuma chave avançada configurada.\nA gravação de MPT, SOCD, DKS e MT depende de comandos HID ainda não validados.")
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.setWordWrap(True)
        empty.setProperty("role", "muted")
        act_box.addWidget(empty)
        act_box.addStretch()
        row.addWidget(act_frame, 1)

        # Panel 3: Teste de teclas avançado (REAL functional local OS keystroke tester!)
        test_frame, test_box = panel(
            "Teste de teclas avançado",
            "Teste eventos locais de pressionamento e liberação do teclado em tempo real.",
            badge=("Local ativo", "badge-verified"),
        )
        self.key_tester = LocalKeyTester()
        test_box.addWidget(self.key_tester, 1)
        clr_btn = QPushButton("Limpar histórico de teclas")
        clr_btn.clicked.connect(self.key_tester.clear)
        test_box.addWidget(clr_btn)
        row.addWidget(test_frame, 1)

        box.addLayout(row, 1)
        self._register("advanced", widget)

    # ── Page 6: Configuração de macro (matches docs/reference/macro.png) ──
    def _macro_page(self) -> None:
        widget = QWidget()
        box = QVBoxLayout(widget)
        box.setContentsMargins(16, 8, 16, 20)
        box.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Configuração de macro")
        title.setProperty("role", "page-title")
        hdr.addWidget(title)
        pill = QLabel("Protocolo pendente")
        pill.setProperty("role", "badge-pending")
        hdr.addWidget(pill)
        hdr.addStretch()
        for label in ("Criar nova macro", "Importar macros", "Modelos de macro"):
            b = QPushButton(label)
            b.setProperty("role", "primary-light")
            b.setEnabled(False)
            hdr.addWidget(b)
        box.addLayout(hdr)

        mem_row = QHBoxLayout()
        mem_lbl = QLabel("Espaço de armazenamento macro: 0 B / 4096 B (leitura não validada)")
        mem_lbl.setProperty("role", "muted")
        mem_row.addWidget(mem_lbl)
        mem_row.addStretch()
        box.addLayout(mem_row)

        bar = QProgressBar()
        bar.setRange(0, 4096)
        bar.setValue(0)
        bar.setTextVisible(False)
        box.addWidget(bar)

        table = QTableWidget(0, 4)
        table.setHorizontalHeaderLabels(["Número de série", "Nome da macro", "Número de ações", "Tamanho"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setMinimumHeight(180)
        box.addWidget(table, 1)

        empty_note = QLabel("Sem dados macro — a leitura e gravação de macros na memória do teclado permanecem bloqueadas até validação do protocolo.")
        empty_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_note.setProperty("role", "muted")
        box.addWidget(empty_note)
        self._register("macro", widget)

    # ── Page 7: Funções básicas ──
    def _functions_page(self) -> None:
        widget, box = page("Funções básicas")
        row = QHBoxLayout()
        row.setSpacing(14)

        f1, b1 = panel(
            "Taxa de sondagem (Polling Rate)",
            "Configuração de taxa USB (1000 Hz – 8000 Hz). Bloqueada até validação do comando HID.",
            badge=("Protocolo pendente", "badge-pending"),
        )
        pgrid = QHBoxLayout()
        for rate in ("1000 Hz", "2000 Hz", "4000 Hz", "8000 Hz"):
            btn = QPushButton(rate)
            btn.setEnabled(False)
            pgrid.addWidget(btn)
        b1.addLayout(pgrid)
        b1.addStretch()
        row.addWidget(f1, 1)

        f2, b2 = panel(
            "Bloqueios e modo de sistema",
            "Controles de tecla Windows, Alt+Tab e modo Windows/macOS bloqueados até validação.",
            badge=("Protocolo pendente", "badge-pending"),
        )
        for opt in ("Bloquear tecla Windows", "Bloquear Alt + Tab", "Bloquear Alt + F4"):
            orow = QHBoxLayout()
            l = QLabel(opt)
            l.setProperty("role", "muted")
            orow.addWidget(l)
            orow.addStretch()
            sw = ToggleSwitch(False)
            sw.setEnabled(False)
            orow.addWidget(sw)
            b2.addLayout(orow)
        b2.addStretch()
        row.addWidget(f2, 1)

        box.addLayout(row)
        box.addStretch()
        self._register("functions", widget)

    # ── Page 8: Visão geral do dispositivo ──
    def _device_info_page(self) -> None:
        widget, box = page("Visão geral do dispositivo")
        row = QHBoxLayout()
        row.setSpacing(14)

        frame, inside = panel(
            "Identificação do hardware",
            "Dados reais lidos da interface HID de configuração (FF60:0061, interface 2).",
            badge=("Leitura real", "badge-verified"),
        )
        self.info_labels: dict[str, QLabel] = {}
        grid = QGridLayout()
        grid.setSpacing(10)
        fields = [
            ("product", "Produto"),
            ("manufacturer", "Fabricante"),
            ("usb", "USB VID:PID"),
            ("release", "Revisão USB"),
            ("serial", "Número de série"),
            ("path", "Caminho HID"),
            ("model", "UUID / Variante"),
            ("firmware", "Firmware (bytes 0x82/0x02)"),
        ]
        for idx, (key, title) in enumerate(fields):
            k_lbl = QLabel(title)
            k_lbl.setProperty("role", "muted")
            v_lbl = QLabel("Aguardando conexão")
            v_lbl.setProperty("role", "card-value")
            v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(k_lbl, idx, 0)
            grid.addWidget(v_lbl, idx, 1)
            self.info_labels[key] = v_lbl
        grid.setColumnStretch(1, 1)
        inside.addLayout(grid)
        inside.addStretch()
        row.addWidget(frame, 3)

        proto, pbox = panel(
            "Escopo de protocolo confirmado",
            "Resumo transparente do que o aplicativo lê e grava no M68 HE.",
        )
        scope = QLabel(
            "✓ Confirmado no hardware (Windows e Linux):\n"
            "  • Descoberta segura (somente coleção FF60:0061, interface 2)\n"
            "  • Leitura de UUID/variante (0x82/0x01) e firmware (0x82/0x02)\n"
            "  • Perfis a bordo: leitura (0x90/0x00) e troca (0x10/0x00) entre Perfis 1 (Fn+X), 2 (Fn+C) e 3 (Fn+V)\n"
            "  • RGB principal (serviço legado): leitura (0x84/0x01) e escrita + readback (0x04/0x01)\n"
            "  • Modo personalizado por tecla (ID 19 / 0x86/0x06): leitura 69 teclas; gravação + persistência em flash confirmadas nos Perfis 2 (Fn+C) e 3 (Fn+V). No Perfil 1 (Fn+X), o firmware 02 01 mantém somente leitura\n"
            "  • Remapeamento básico e camadas (0x83/p, 0x03/p, 0x11/p): leitura, escrita + readback e preservação de códigos especiais em 32 bits\n"
            "  • Acionamento por tecla (0x93/0x13) e Rapid Trigger (0x99/0x19): leitura e escrita + readback\n"
            "  • Mural em RAM (0x08/0x01 agrupado e 0x08/0x02 uniforme) com restauração de MainRgb\n\n"
            "○ Bloqueado ou fora de escopo:\n"
            "  • Serviço de brilho novo (0x84/0x04) retorna eco vazio\n"
            "  • Chaves avançadas (MPT/SOCD/DKS/MT), macros a bordo, zona morta e calibração\n"
            "  • Atualização de firmware (fora de escopo por segurança)"
        )
        scope.setWordWrap(True)
        scope.setProperty("role", "muted")
        pbox.addWidget(scope)
        pbox.addStretch()
        row.addWidget(proto, 2)

        box.addLayout(row)
        box.addStretch()
        self._register("device_info", widget)

    # ── Page 9: Gerenciamento de configurações (Perfis) ──
    def _profiles_page(self) -> None:
        widget, box = page("Gerenciamento de configurações")
        from .profile_controls import AppInput, control_style
        from .profile_editor import ProfileEditor

        local = QWidget()
        local_box = QVBoxLayout(local)
        local_box.setContentsMargins(0, TOKENS.space_3, 0, TOKENS.space_2)
        local_box.setSpacing(TOKENS.space_3)

        # Unified single-row profile selector + management actions (aligned on 34px baseline)
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(TOKENS.space_2)

        self._profile_page_select = self._make_saved_profile_select(apply_on_select=False)
        self._profile_page_select.setMinimumWidth(220)
        top_bar.addWidget(self._profile_page_select, 1)

        self._profile_new_btn = QPushButton("Novo do teclado")
        self._profile_new_btn.setProperty("role", "accent")
        self._profile_new_btn.setFixedHeight(TOKENS.control_height)
        self._profile_new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._profile_new_btn.setToolTip("Capturar o estado atual do teclado conectado em um novo perfil local")
        self._profile_new_btn.clicked.connect(self._create_saved_profile)
        top_bar.addWidget(self._profile_new_btn)

        self._profile_duplicate_btn = QPushButton("Duplicar")
        self._profile_duplicate_btn.setFixedHeight(TOKENS.control_height)
        self._profile_duplicate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._profile_duplicate_btn.setToolTip("Criar uma cópia local do perfil selecionado")
        self._profile_duplicate_btn.clicked.connect(self._duplicate_saved_profile)
        top_bar.addWidget(self._profile_duplicate_btn)

        self._profile_update_btn = QPushButton("Atualizar do teclado")
        self._profile_update_btn.setFixedHeight(TOKENS.control_height)
        self._profile_update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._profile_update_btn.setToolTip("Substituir o snapshot deste perfil pela leitura atual do teclado")
        self._profile_update_btn.clicked.connect(self._update_saved_profile)
        top_bar.addWidget(self._profile_update_btn)

        self._profile_delete_btn = QPushButton("Excluir")
        self._profile_delete_btn.setProperty("role", "danger")
        self._profile_delete_btn.setFixedHeight(TOKENS.control_height)
        self._profile_delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._profile_delete_btn.setToolTip("Excluir o perfil selecionado deste computador")
        self._profile_delete_btn.clicked.connect(self._delete_saved_profile)
        top_bar.addWidget(self._profile_delete_btn)
        local_box.addLayout(top_bar)

        transfer_bar = QHBoxLayout()
        hint = QLabel('Arquivos de perfil')
        hint.setProperty('role', 'muted')
        transfer_bar.addWidget(hint)
        transfer_bar.addStretch()
        self._profile_import_btn = QPushButton('Importar')
        self._profile_import_btn.clicked.connect(lambda: self._open_profile_transfer('import'))
        transfer_bar.addWidget(self._profile_import_btn)
        self._profile_export_btn = QPushButton('Exportar')
        self._profile_export_btn.setEnabled(False)
        self._profile_export_btn.clicked.connect(lambda: self._open_profile_transfer('export'))
        transfer_bar.addWidget(self._profile_export_btn)
        local_box.addLayout(transfer_bar)
        # Inline creation bar (no native dialogs)
        self.profile_creation = QFrame()
        self.profile_creation.setObjectName("profile-inline-bar")
        creation = QHBoxLayout(self.profile_creation)
        creation.setContentsMargins(TOKENS.space_3, TOKENS.space_2, TOKENS.space_3, TOKENS.space_2)
        creation.setSpacing(TOKENS.space_2)
        self.profile_new_name = AppInput()
        self.profile_new_name.setMaxLength(80)
        self.profile_new_name.setPlaceholderText("Nome do novo perfil (ex.: Programação, FPS, Trabalho)")
        self.profile_new_name.returnPressed.connect(self._capture_new_profile)
        creation.addWidget(self.profile_new_name, 1)
        create = QPushButton("Criar e editar")
        create.setProperty("role", "accent")
        create.setFixedHeight(TOKENS.control_height)
        create.setCursor(Qt.CursorShape.PointingHandCursor)
        create.clicked.connect(self._capture_new_profile)
        creation.addWidget(create)
        cancel = QPushButton("Cancelar")
        cancel.setFixedHeight(TOKENS.control_height)
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.profile_creation.hide)
        creation.addWidget(cancel)
        self.profile_creation.hide()
        local_box.addWidget(self.profile_creation)

        # Inline delete confirmation bar (no native dialogs)
        self.profile_delete_confirmation = QFrame()
        self.profile_delete_confirmation.setObjectName("profile-inline-danger")
        deletion = QHBoxLayout(self.profile_delete_confirmation)
        deletion.setContentsMargins(TOKENS.space_3, TOKENS.space_2, TOKENS.space_3, TOKENS.space_2)
        deletion.setSpacing(TOKENS.space_2)
        self.profile_delete_label = QLabel()
        self.profile_delete_label.setWordWrap(True)
        deletion.addWidget(self.profile_delete_label, 1)
        confirm = QPushButton("Excluir definitivamente")
        confirm.setProperty("role", "danger")
        confirm.setFixedHeight(TOKENS.control_height)
        confirm.setCursor(Qt.CursorShape.PointingHandCursor)
        confirm.clicked.connect(self._confirm_delete_profile)
        deletion.addWidget(confirm)
        cancel_delete = QPushButton("Cancelar")
        cancel_delete.setFixedHeight(TOKENS.control_height)
        cancel_delete.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_delete.clicked.connect(self.profile_delete_confirmation.hide)
        deletion.addWidget(cancel_delete)
        self.profile_delete_confirmation.hide()
        local_box.addWidget(self.profile_delete_confirmation)

        self.profile_editor = ProfileEditor()
        profile_keyboard = KeyboardView(theme=self._theme)
        profile_keyboard.load(self.keyboard._current_model, connected=True)
        profile_keyboard.set_mode(KeyboardViewMode.SELECT)
        self.profile_editor.attach_keyboard(profile_keyboard)
        self.profile_editor.set_theme(self._theme)
        self.profile_creation.setStyleSheet(control_style(self._theme))
        self.profile_delete_confirmation.setStyleSheet(control_style(self._theme))
        self.profile_editor.background_changed.connect(self._sync_profile_background)
        self.profile_editor.saved.connect(self._editor_profile_saved)
        self.profile_editor.apply_requested.connect(self._apply_saved_profile)
        local_box.addWidget(self.profile_editor)

        self.saved_profile_status = QLabel("Aplicar grava as configurações no slot a bordo atualmente ativo.")
        self.saved_profile_status.setProperty("role", "muted")
        self.saved_profile_status.setWordWrap(True)
        local_box.addWidget(self.saved_profile_status)
        local_box.addStretch(1)

        tabs = AnimatedTabWidget(theme=self._theme)
        self._animated_tabs.append(tabs)
        tabs.addTab(local, "Perfis mapeados")
        box.addWidget(tabs, 1)

        onboard_tab = QWidget()
        onboard_lay = QVBoxLayout(onboard_tab)
        onboard_lay.setContentsMargins(0, TOKENS.space_3, 0, TOKENS.space_2)
        onboard_lay.setSpacing(TOKENS.space_3)
        frame, inside = panel(
            "Perfis a bordo (0x90 / 0x10)",
            "Alterne entre os 3 perfis gravados na memória interna do M68 HE (equivalente aos atalhos físicos Fn+X, Fn+C e Fn+V). "
            "No firmware 02 01, os Perfis 2 (Fn+C) e 3 (Fn+V) gravam e persistem o Modo personalizado RGB (ID 19) na flash.",
            badge=("Confirmado (0x90 / 0x10)", "badge-connected"),
        )
        self.profile_status_banner = QLabel("Conecte o M68 HE para consultar ou alternar o perfil a bordo.")
        self.profile_status_banner.setProperty("role", "confirm-idle")
        self.profile_status_banner.setWordWrap(True)
        inside.addWidget(self.profile_status_banner)

        grid = QGridLayout()
        grid.setSpacing(TOKENS.space_3)
        self._profile_cards.clear()
        for idx, (pid, title, shortcut, desc) in enumerate(ONBOARD_PROFILES):
            card = QFrame()
            card.setProperty("role", "subcard")
            clay = QVBoxLayout(card)
            clay.setContentsMargins(TOKENS.space_4, TOKENS.space_3, TOKENS.space_4, TOKENS.space_3)
            clay.setSpacing(TOKENS.space_2)

            hdr = QHBoxLayout()
            t = QLabel(f"{title} ({shortcut})")
            t.setProperty("role", "card-heading")
            hdr.addWidget(t)
            hdr.addStretch()
            badge = QLabel("Offline")
            badge.setProperty("role", "badge-offline")
            hdr.addWidget(badge)
            clay.addLayout(hdr)

            d = QLabel(desc)
            d.setProperty("role", "muted")
            d.setWordWrap(True)
            clay.addWidget(d)

            btn = QPushButton(f"Ativar {title}")
            btn.setProperty("role", "quick-btn")
            btn.setFixedHeight(TOKENS.control_height)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setEnabled(False)
            btn.clicked.connect(lambda _c=False, p=pid: self._switch_onboard_profile(p))
            clay.addWidget(btn)

            self._profile_cards[pid] = (card, badge, btn)
            grid.addWidget(card, idx // 2, idx % 2)
        inside.addLayout(grid)
        onboard_lay.addWidget(frame)
        onboard_lay.addStretch(1)
        tabs.addTab(onboard_tab, "Memória do teclado")
        self._register("profiles", widget)

    # ── Page 10: Monitor HID ──
    def _monitor_page(self) -> None:
        widget, box = page("Monitor HID")
        hdr = QHBoxLayout()
        note = QLabel("Tráfego TX/RX enviado e recebido por este processo no relatório HID 0x09 (64 bytes). Não intercepta outros aplicativos.")
        note.setWordWrap(True)
        note.setProperty("role", "muted")
        hdr.addWidget(note, 1)
        self.hid_counter = QLabel("TX: 0  ·  RX: 0")
        self.hid_counter.setProperty("role", "layout-pill")
        hdr.addWidget(self.hid_counter)
        box.addLayout(hdr)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Os quadros HID enviados e recebidos aparecerão aqui após conectar o M68 HE...")
        box.addWidget(self.log, 1)

        actions = QHBoxLayout()
        copy_btn = QPushButton("Copiar registro")
        copy_btn.clicked.connect(self._copy_log)
        actions.addWidget(copy_btn)
        clear = QPushButton("Limpar registro")
        clear.clicked.connect(self._clear_log)
        actions.addWidget(clear)
        actions.addStretch()
        box.addLayout(actions)
        self._register("monitor", widget)

    def _copy_log(self) -> None:
        QApplication.clipboard().setText(self.log.toPlainText())
        self.statusBar().showMessage("Registro HID copiado para a área de transferência.")

    def _clear_log(self) -> None:
        self.log.clear()
        self._tx_count = 0
        self._rx_count = 0
        self.hid_counter.setText("TX: 0  ·  RX: 0")

    def apply_theme(self, theme_id: str, persist: bool = True) -> None:
        theme = get_theme(theme_id)
        self._theme = theme
        self.setStyleSheet(load_theme_qss(theme))
        self._style_saved_profile_selects()
        self._sync_profile_background(self._profile_background_config)
        if hasattr(self, "profile_editor"):
            self.profile_editor.set_theme(theme)
            from .profile_controls import control_style
            ctrl_css = control_style(theme)
            self.profile_creation.setStyleSheet(ctrl_css)
            self.profile_delete_confirmation.setStyleSheet(ctrl_css)
        from .profile_controls import _chevron_pixmap
        for chev_lbl in self._drawer_chevrons:
            chev_lbl.setPixmap(_chevron_pixmap(theme.text_muted))

        # Update custom QPainter widgets & animated stack/titlebar
        self.titlebar.set_theme(theme)
        self.stack.set_theme(theme)
        self.keyboard.set_theme(theme)
        self.switch_viz.set_theme(theme)
        for conn_btn in (self.device_button, self.ios_device_button, self.shadcn_device_button):
            conn_btn.set_theme(theme)
        if hasattr(self, "basic_visual_keyboard"):
            self.basic_visual_keyboard.set_theme(theme)
        if hasattr(self, "basic_cat_combo") and hasattr(self.basic_cat_combo, "set_theme"):
            self.basic_cat_combo.set_theme(theme)
        if hasattr(self.mural_preview, "set_theme"):
            self.mural_preview.set_theme(theme)
        for tab_w in self._animated_tabs:
            tab_w.set_theme(theme)
        if self._connect_modal is not None:
            self._connect_modal.set_theme(theme)
        for toggle in self.findChildren(ToggleSwitch):
            toggle.set_theme(theme)
        for tid, act in self._theme_menu_actions.items():
            act.setChecked(tid == theme.theme_id)

        # Switch between Obsidian full-width topbar, iOS sidebar shell, and Shadcn branded sidebar shell
        use_sidebar_shell = theme.uses_sidebar_shell
        self.topbar.setVisible(not use_sidebar_shell)
        self.obsidian_sidebar_header.setVisible(theme.shell_mode == "obsidian")
        self.ios_sidebar_header.setVisible(theme.shell_mode == "ios")
        self.shadcn_sidebar_header.setVisible(theme.shell_mode == "shadcn")
        self.shadcn_brand_header.setVisible(theme.shell_mode == "shadcn")
        self.shadcn_logo_lbl.setPixmap(make_m68_logo_pixmap(theme.logo_color, 24))
        self.ios_sidebar_caption.setVisible(use_sidebar_shell)
        self.ios_header.setVisible(use_sidebar_shell)
        self.ios_status_bar.setVisible(use_sidebar_shell)
        self.statusBar().setVisible(not use_sidebar_shell and not self._is_boot_active())
        for ptitle in self._page_title_labels:
            ptitle.setVisible(not use_sidebar_shell)

        # Update sidebar section headings (uppercase in iOS & Shadcn, title-case in Obsidian)
        for lbl, text_obs, text_ios in self.nav_heading_labels:
            lbl.setText(text_ios if use_sidebar_shell else text_obs)

        # Re-tint status indicators to match active theme's success/warning colors
        if self._connected:
            self.device_led.setStyleSheet(f"color: {theme.success}; font-size: 13px;")
            self.ios_device_status.setStyleSheet(f"color: {theme.success}; font-size: 12px;")
            self.ios_status_left.setStyleSheet(f"color: {theme.success}; font-size: 12px;")
            self.shadcn_device_status.setStyleSheet(f"color: {theme.success}; font-size: 11px; font-weight: 600;")

        # Update topbar and sidebar icons
        self.refresh_btn.setIcon(make_vector_icon("refresh", theme.top_icon_color))
        self.mon_btn.setIcon(make_vector_icon("monitor", theme.top_icon_color))
        self.ios_refresh_btn.setIcon(make_vector_icon("refresh", theme.top_icon_color))
        self.ios_mon_btn.setIcon(make_vector_icon("monitor", theme.top_icon_color))
        for name, button in self.nav_buttons.items():
            active = name == self._current_route
            icon_color = theme.nav_icon_active_color if active else theme.nav_icon_color
            button.setIcon(make_vector_icon(name, icon_color, 15))
            repolish(button)

        # Update RGB swatch palette & shape (circles in iOS, rounded squares in Obsidian)
        for idx, (sw, _) in enumerate(self.rgb_swatch_buttons):
            if idx < len(theme.swatch_palette):
                cname, rgb_tuple = theme.swatch_palette[idx]
                hex_c = f"#{rgb_tuple[0]:02X}{rgb_tuple[1]:02X}{rgb_tuple[2]:02X}"
                self.rgb_swatch_buttons[idx] = (sw, rgb_tuple)
                sw.setToolTip(f"{cname} ({hex_c}) — aplica como cor fixa (índice 0)")
                try:
                    sw.clicked.disconnect()
                except RuntimeError:
                    pass
                sw.clicked.connect(lambda _checked=False, col=rgb_tuple: self._on_rgb_swatch_clicked(col))

        # Update Themes page cards & active badge
        self.themes_active_pill.setText(f"Ativo: {theme.name}")
        repolish(self.themes_active_pill)
        for tid, (card, badge, btn) in self._theme_cards.items():
            is_active = tid == theme.theme_id
            card.setProperty("active", is_active)
            repolish(card)
            badge.setText("Ativo" if is_active else "Disponível")
            badge.setProperty("role", "badge-verified" if is_active else "badge-pending")
            repolish(badge)
            spec = get_theme(tid)
            btn.setText("Tema ativo" if is_active else f"Usar {spec.name}")
            btn.setEnabled(not is_active)
            repolish(btn)

        # Refresh stage & Mural layout for active route
        self._apply_route_stage_visibility(self._current_route)
        self._sync_rgb_ui_state()

        if persist:
            try:
                save_theme_id(theme.theme_id)
            except OSError as exc:
                self.statusBar().showMessage(f"Tema aplicado ({theme.name}), mas falha ao salvar preferência: {exc}")
            else:
                self.statusBar().showMessage(f"Tema alterado para {theme.name} e salvo.")

    def _keyboard_mode_for_route(self, route: str) -> KeyboardViewMode:
        if route == "parameters":
            return KeyboardViewMode.PARAMETERS
        if route == "rgb":
            return KeyboardViewMode.RGB_CUSTOM if self._rgb_effect_id == CUSTOM_EFFECT_ID else KeyboardViewMode.RGB_EFFECT
        if route == "mural":
            return KeyboardViewMode.MURAL
        if route == "basic":
            return KeyboardViewMode.KEYMAP
        if route in ("advanced", "macro"):
            return KeyboardViewMode.SELECT
        return KeyboardViewMode.MONITOR

    def _apply_route_stage_visibility(self, route: str) -> None:
        show_mural_on_top = route == "mural" and self._theme.mural_uses_top_keyboard
        self.stage.setVisible((route not in ("welcome", "mural", "themes", "profiles")) or show_mural_on_top)
        self.mural_canvas.setVisible(True)

        if route == "parameters":
            self.dock_stack.setVisible(True)
            self.dock_stack.setCurrentIndex(0)
        elif route in ("basic", "advanced", "macro"):
            self.dock_stack.setVisible(True)
            self.dock_stack.setCurrentIndex(1)
        else:
            self.dock_stack.setVisible(False)

        # Switch KeyboardView strictly to this route's dedicated visual & interaction mode
        self.keyboard.set_mode(self._keyboard_mode_for_route(route))

        # Layer legend overlay only when on Basic Key page
        if route == "basic":
            self._sync_basic_layer_ui()
        else:
            self.keyboard.set_layer_legends(None)

        # Mural preview timer runs whenever on Mural page or actively streaming
        if route == "mural" or self._mural_streaming:
            if not self._mural_timer.isActive():
                self._mural_timer.start()
        else:
            self._mural_timer.stop()

        if route == "rgb":
            self.keyboard.set_mural_preview_stops(None)
            self._update_rgb_preview()
        elif show_mural_on_top:
            if self._mural_last_key_colors:
                self.keyboard.set_live_rgb_map(self._mural_last_key_colors)
        else:
            self.keyboard.set_mural_preview_stops(None)

        if route == "parameters":
            self._sync_parameters_for_selection()

    def show_page(
        self,
        route: str,
        *,
        record_history: bool = True,
        direction: int = 0,
        animate: bool = True,
        enter_workbench: bool = True,
    ) -> None:
        if route not in self.pages:
            return
        if enter_workbench and self._is_boot_active():
            self._root_mode_stack.transition_to(self._workbench_shell, direction=1, animate=animate)
            self.statusBar().setVisible(not self._theme.uses_sidebar_shell)
        if record_history:
            if not self._nav_history or self._nav_history[self._nav_index] != route:
                self._nav_history = self._nav_history[: self._nav_index + 1]
                self._nav_history.append(route)
                self._nav_index = len(self._nav_history) - 1
            self._update_nav_history_buttons()
        self._current_route = route
        self.ios_header_title.setText(self.PAGE_TITLES.get(route, route))
        self._apply_route_stage_visibility(route)
        self.stack.transition_to(self.pages[route], direction=direction, animate=animate)

        for name, button in self.nav_buttons.items():
            active = name == route
            button.setProperty("active", active)
            icon_color = self._theme.nav_icon_active_color if active else self._theme.nav_icon_color
            button.setIcon(make_vector_icon(name, icon_color, 15))
            repolish(button)

        if route == "basic" and self._connected:
            key = (self._keymap_layer, self._keymap_system)
            if key not in self._keymap_baselines and not self._keymap_busy:
                self._load_current_keymap_layer()

        self._sync_physical_spotlight()

    def _sync_physical_spotlight(self) -> None:
        if not self._connected or self._mural_streaming:
            return
        if self.selected_keys and self._current_route in self.SPOTLIGHT_ROUTES:
            self._req_set_spotlight.emit(
                list(self.selected_keys),
                list(self.keyboard.key_by_id.keys()),
            )
        else:
            self._req_clear_spotlight.emit()

    # ── Device discovery, non-blocking connection & reconnection ──
    def _scan_if_disconnected(self) -> None:
        if not self._connected and not self._connecting:
            self.refresh_devices()

    def refresh_devices(self) -> None:
        try:
            self.devices = find_devices()
        except OSError as exc:
            self.statusBar().showMessage(f"Falha ao localizar teclado: {exc}")
            return
        enabled_btn = (bool(self.devices) or self._connected) and not self._connecting
        self.device_button.setEnabled(enabled_btn)
        self.ios_device_button.setEnabled(enabled_btn)
        self.shadcn_device_button.setEnabled(enabled_btn)
        if not self._connected and not self._connecting:
            self.device_sub_lbl.setProperty("offline", True)
            repolish(self.device_sub_lbl)
            if self.devices:
                self.device_led.setStyleSheet(f"color: {self._theme.warning}; font-size: 13px;")
                self.device_sub_lbl.setText("Disconnected")
                self.connection_badge.setText("● Teclado disponível")
                self.connection_badge.setProperty("role", "badge-available")
                self.ios_device_status.setText("●  Disponível · conectar")
                self.ios_device_status.setStyleSheet(f"color: {self._theme.warning}; font-size: 12px;")
                self.ios_status_left.setText("●  Teclado disponível")
                self.ios_status_left.setStyleSheet(f"color: {self._theme.warning}; font-size: 12px;")
                self.shadcn_device_status.setText("● Disponível")
                self.shadcn_device_status.setStyleSheet(f"color: {self._theme.warning}; font-size: 11px; font-weight: 600;")
            else:
                self.device_led.setStyleSheet(f"color: {self._theme.text_muted}; font-size: 13px;")
                self.device_sub_lbl.setText("Disconnected")
                self.connection_badge.setText("● Sem teclado")
                self.connection_badge.setProperty("role", "badge-offline")
                self.ios_device_status.setText("●  Não encontrado")
                self.ios_device_status.setStyleSheet(f"color: {self._theme.text_muted}; font-size: 12px;")
                self.ios_status_left.setText("●  Sem teclado")
                self.ios_status_left.setStyleSheet(f"color: {self._theme.text_muted}; font-size: 12px;")
                self.shadcn_device_status.setText("● Offline")
                self.shadcn_device_status.setStyleSheet(f"color: {self._theme.text_muted}; font-size: 11px; font-weight: 600;")
            repolish(self.connection_badge)

    def toggle_connection(self) -> None:
        if self._connecting:
            return
        if self._connected:
            self._connecting = True
            self.device_button.setEnabled(False)
            self.statusBar().showMessage("Desconectando M68 HE...")
            self._req_disconnect.emit()
            return

        if not self.devices:
            self.refresh_devices()
            if not self.devices:
                return

        self._connecting = True
        self.device_button.setEnabled(False)
        self.ios_device_button.setEnabled(False)
        self.shadcn_device_button.setEnabled(False)
        self.device_sub_lbl.setText("Disconnected")
        self.ios_device_status.setText("●  Conectando...")
        self.ios_device_status.setStyleSheet(f"color: {self._theme.warning}; font-size: 12px;")
        self.shadcn_device_status.setText("● Conectando...")
        self.shadcn_device_status.setStyleSheet(f"color: {self._theme.warning}; font-size: 11px; font-weight: 600;")
        self.connection_badge.setText("● Conectando...")
        self.connection_badge.setProperty("role", "badge-available")
        repolish(self.connection_badge)
        self._rgb_epoch += 1
        self._rgb_busy = True
        self._sync_rgb_ui_state()
        self._set_status_message("Conectando ao M68 HE em segundo plano...")
        self._req_connect.emit(self._rgb_epoch, self.devices[0])

    @Slot(int, object, object, str, object)
    def _on_worker_connected(
        self, epoch: int, dev: DeviceInfo, model: int, firmware: str, features: DeviceFeatures
    ) -> None:
        if epoch != self._rgb_epoch:
            return
        self._connecting = False
        self._connected = True
        self._layout_connection_generation += 1
        self._layout_auto_attempt = None
        self.model = model
        self.firmware_hex = firmware
        self._device_features = features if isinstance(features, DeviceFeatures) else DeviceFeatures()
        self._mural_strategy = select_mural_strategy(self._device_features)
        self._mural_stats.strategy = self._mural_strategy
        self._custom_loaded_from_hw = False
        self._custom_busy = False
        self._keymap_baselines.clear()
        self._keymap_drafts.clear()
        self.keyboard.load(model, connected=True)
        if hasattr(self, "profile_editor") and self.profile_editor.physical_keyboard:
            self.profile_editor.physical_keyboard.load(model, connected=True)
            self.profile_editor.physical_keyboard.set_mode(KeyboardViewMode.SELECT)
        self._sync_custom_keyboard_colors()
        self._mural_key_rects = normalize_layout_rects([k for k, _ in self.keyboard.keys])
        self.mural_canvas.set_key_rects(self._mural_key_rects)
        self._apply_route_stage_visibility(self._current_route)

        variant_name = MODEL_NAMES.get(model, ("Desconhecido", "", {}))[0]
        key_count = len(self.keyboard.keys)
        self.layout_pill.setText(f"{variant_name} · {key_count} teclas")
        self.ios_device_layout.setText("Connected")
        self.shadcn_device_meta.setText("Connected")
        self.mural_ctx_device.setText(f"Dispositivo: M68 HE ({variant_name} · FW {firmware})")
        self.mural_ctx_strategy.setText(
            f"Rota HID: {self._mural_strategy.value}\n(0x08/0x01 agrupado · 0x08/0x02 uniforme)"
        )

        path_str = dev.path.decode("utf-8", errors="replace") if isinstance(dev.path, bytes) else str(dev.path)
        self.info_labels["product"].setText(dev.product or "M68 HE")
        self.info_labels["manufacturer"].setText(dev.manufacturer or "BY Tech")
        self.info_labels["usb"].setText("372E:10A3 (Interface 2 · FF60:0061)")
        self.info_labels["release"].setText(f"{dev.release:04X}")
        self.info_labels["serial"].setText(dev.serial or "—")
        self.info_labels["path"].setText(path_str)
        self.info_labels["model"].setText(f"0x{model:012X} ({variant_name})")
        self.info_labels["firmware"].setText(firmware or "—")

        self.device_button.setEnabled(True)
        self.ios_device_button.setEnabled(True)
        self.shadcn_device_button.setEnabled(True)
        for conn_btn in (self.device_button, self.ios_device_button, self.shadcn_device_button):
            conn_btn.set_connected(True)
        repolish(self.device_button)
        self.device_led.setStyleSheet(f"color: {self._theme.success}; font-size: 13px;")
        self.device_sub_lbl.setProperty("offline", False)
        repolish(self.device_sub_lbl)
        self.device_sub_lbl.setText("Connected")
        self.ios_device_status.setText("●  Conectado · USB HID")
        self.ios_device_status.setStyleSheet(f"color: {self._theme.success}; font-size: 12px;")
        self.shadcn_device_status.setText("● Conectado")
        self.shadcn_device_status.setStyleSheet(f"color: {self._theme.success}; font-size: 11px; font-weight: 600;")
        self.ios_status_left.setText("●  Dispositivo conectado")
        self.ios_status_left.setStyleSheet(f"color: {self._theme.success}; font-size: 12px;")
        self.connection_badge.setText("● Conectado")
        self.connection_badge.setProperty("role", "badge-connected")
        repolish(self.connection_badge)
        self._set_quick_dock_enabled(True)
        self._refresh_saved_profiles()
        self.selection.setText("Antes de configurar, selecione uma ou mais teclas no mapa acima.")
        self._set_status_message(f"M68 HE conectado (UUID 0x{model:012X}). Lendo RGB e parâmetros das teclas...")
        self._sync_rgb_ui_state()

    @Slot(int)
    def _on_connect_fx_finished(self, epoch: int) -> None:
        if epoch == self._rgb_epoch and self._connected:
            self.read_all_keys()

    @Slot(str)
    def _on_worker_connect_failed(self, error_msg: str) -> None:
        self._connecting = False
        self._connected = False
        self._rgb_busy = False
        self.refresh_devices()
        self._sync_profile_ui()
        self._sync_rgb_ui_state()
        self.statusBar().showMessage(f"Falha de conexão: {error_msg}")
        QMessageBox.critical(self, "Falha de conexão", error_msg)

    @Slot(str)
    def _on_worker_disconnected(self, message: str) -> None:
        self._reset_disconnected_ui(message)

    @Slot(str)
    def _on_worker_connection_lost(self, error_msg: str) -> None:
        self._reset_disconnected_ui(f"Conexão perdida ({error_msg}). Reconecte o teclado para continuar.")

    def _reset_disconnected_ui(self, status_msg: str) -> None:
        self._connecting = False
        self._connected = False
        self.model = None
        self.selected_keys.clear()
        self._rgb_hardware = None
        self._rgb_saved_baseline = None
        self._rgb_pending_live = None
        self._rgb_live_timer.stop()
        self._custom_paint_timer.stop()
        self._rgb_epoch += 1
        self._rgb_has_hardware_read = False
        self._rgb_busy = False
        self._custom_loaded_from_hw = False
        self._custom_busy = False
        self._active_profile = None
        self._profile_busy = False
        self._mural_streaming = False
        self.mural_stream_btn.setText("Iniciar no teclado")
        self.mural_ctx_device.setText("Dispositivo: offline")
        self.keyboard.set_connected(False)
        self._enable_controls(False)
        self._set_quick_dock_enabled(False)
        for conn_btn in (self.device_button, self.ios_device_button, self.shadcn_device_button):
            conn_btn.set_connected(False)
        repolish(self.device_button)
        self._refresh_saved_profiles()
        self.layout_pill.setText("Prévia ISO pt-BR · 69 teclas")
        self.ios_device_layout.setText("Disconnected")
        self.shadcn_device_meta.setText("Disconnected")
        self.selection.setText("Antes de configurar, conecte o teclado e selecione uma ou mais teclas.")
        self.selection.setProperty("role", "selection-prompt")
        repolish(self.selection)
        self.refresh_devices()
        self._sync_profile_ui()
        self._sync_rgb_ui_state()
        self._set_status_message(status_msg)

    def _set_quick_dock_enabled(self, enabled: bool) -> None:
        for btn in self.quick_buttons:
            btn.setEnabled(enabled)
        self.read_all_btn.setEnabled(enabled)

    # ── RGB Lighting UI & Non-Blocking Service Integration (live apply on click/drag + persist on Apply) ──
    def _build_current_rgb_target(self) -> MainRgb | None:
        if not 0 <= self._rgb_effect_id <= MAX_EDITABLE_EFFECT_ID:
            return None
        return self._worker.lighting.build_target(
            effect=self._rgb_effect_id,
            random_color=self._rgb_random_flag,
            color=(self._rgb_color.red(), self._rgb_color.green(), self._rgb_color.blue()),
            brightness=self._rgb_brightness_val,
            speed=self._rgb_speed_val,
        )

    def load_rgb(self) -> None:
        if not self._connected or self._rgb_busy or self._custom_busy:
            return
        self._rgb_live_timer.stop()
        self._custom_paint_timer.stop()
        self._rgb_pending_live = None
        self._rgb_epoch += 1
        self._rgb_busy = True
        self._set_rgb_banner("Lendo configuração RGB atual do M68 HE...", "confirm-idle")
        self._sync_rgb_ui_state()
        self._req_read_rgb.emit(self._rgb_epoch)

    def _apply_rgb_live(self) -> None:
        if not self._connected or not self._rgb_has_hardware_read:
            return
        if self._mural_streaming:
            self._stop_mural_streaming()
        if self._rgb_effect_id == CUSTOM_EFFECT_ID:
            if self._rgb_busy or self._custom_busy:
                return
            self._rgb_epoch += 1
            self._rgb_busy = True
            self._custom_busy = True
            self._custom_loaded_from_hw = False
            self._req_activate_custom_rgb.emit(
                self._rgb_epoch,
                self._rgb_brightness_val,
                list(self.keyboard.key_by_id.keys()),
                False,
            )
            self._sync_rgb_ui_state()
            return
        try:
            target = self._build_current_rgb_target()
        except ValueError:
            return
        if target is None or target == self._rgb_hardware:
            return
        if self._rgb_busy or self._custom_busy:
            self._rgb_pending_live = target
            return
        self._rgb_epoch += 1
        self._rgb_busy = True
        self._req_apply_rgb.emit(self._rgb_epoch, target, False)
        self._sync_rgb_ui_state()

    def save_rgb(self) -> None:
        if not self._connected or self._rgb_busy or self._custom_busy or not self._rgb_has_hardware_read:
            return
        self._rgb_live_timer.stop()
        self._rgb_pending_live = None
        if self._mural_streaming:
            self._stop_mural_streaming()
        if self._rgb_effect_id == CUSTOM_EFFECT_ID:
            self._custom_paint_timer.stop()
            if not self._custom_loaded_from_hw:
                self._rgb_epoch += 1
                self._rgb_busy = True
                self._custom_busy = True
                self._set_rgb_banner("Ativando ID 19 e concluindo leitura inicial 0x86/0x00 antes de gravar...", "confirm-idle")
                self._sync_rgb_ui_state()
                self._req_activate_custom_rgb.emit(
                    self._rgb_epoch,
                    self._rgb_brightness_val,
                    list(self.keyboard.key_by_id.keys()),
                    True,
                )
                return
            if self._custom_dirty_keys:
                self._flush_custom_rgb_writes()
                return
            self._rgb_epoch += 1
            self._rgb_busy = True
            self._set_rgb_banner("Confirmando brilho/modo personalizado (ID 19) no M68 HE...", "confirm-idle")
            self._sync_rgb_ui_state()
            self._req_activate_custom_rgb.emit(
                self._rgb_epoch,
                self._rgb_brightness_val,
                [],
                True,
            )
            return
        try:
            target = self._build_current_rgb_target()
        except ValueError as exc:
            QMessageBox.warning(self, "Validação RGB", str(exc))
            return
        if target is None:
            return

        self._rgb_epoch += 1
        self._rgb_busy = True
        self._set_rgb_banner("Confirmando e persistindo iluminação no M68 HE...", "confirm-idle")
        self._sync_rgb_ui_state()
        self._req_apply_rgb.emit(self._rgb_epoch, target, True)

    def _revert_rgb_to_hardware(self) -> None:
        baseline = self._rgb_saved_baseline or self._rgb_hardware
        if baseline is None:
            return
        self._rgb_live_timer.stop()
        self._custom_paint_timer.stop()
        self._custom_dirty_keys.clear()
        self._custom_last_result = None
        self._rgb_pending_live = None
        self._apply_setting_to_rgb_widgets(baseline)
        if baseline.effect == CUSTOM_EFFECT_ID:
            if self._custom_saved_baseline is not None:
                self._custom_key_colors = dict(self._custom_saved_baseline)
            self._sync_custom_keyboard_colors()
            if self._connected:
                self._rgb_epoch += 1
                self._rgb_busy = True
                self._custom_busy = True
                self._req_activate_custom_rgb.emit(
                    self._rgb_epoch,
                    baseline.brightness,
                    list(self.keyboard.key_by_id.keys()),
                    True,
                )
                return
        elif self._connected and 0 <= baseline.effect <= MAX_EDITABLE_EFFECT_ID and baseline != self._rgb_hardware:
            self._rgb_epoch += 1
            self._rgb_busy = True
            self._set_rgb_banner("Restaurando iluminação anterior no teclado...", "confirm-idle")
            self._sync_rgb_ui_state()
            self._req_apply_rgb.emit(self._rgb_epoch, baseline, True)
            return
        self._set_rgb_banner(
            f"Valores restaurados: {format_rgb_summary(baseline)}.",
            "confirm-idle",
        )
        self._sync_rgb_ui_state()

    def _set_custom_tool(self, tool: str) -> None:
        self._custom_tool = tool
        self.custom_brush_btn.setProperty("active", tool == "brush")
        self.custom_eraser_btn.setProperty("active", tool == "eraser")
        repolish(self.custom_brush_btn)
        repolish(self.custom_eraser_btn)

    def _reload_custom_keys(self) -> None:
        if not self._connected:
            self._prompt_connect_modal(
                "Conecte o teclado M68 HE via USB para ler as cores personalizadas por tecla."
            )
            return
        if self._rgb_busy or self._custom_busy:
            return
        if self._custom_dirty_keys:
            reply = QMessageBox.question(
                self,
                "Rascunho não salvo",
                f"Existem {len(self._custom_dirty_keys)} tecla(s) com alterações não confirmadas no teclado. "
                "Deseja descartar o rascunho e reler o mapa via 0x86/0x00?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        self._rgb_epoch += 1
        self._custom_busy = True
        self._set_rgb_banner("Lendo cores das 69 teclas via 0x86/0x00...", "confirm-idle")
        self._sync_rgb_ui_state()
        self._req_read_custom_rgb.emit(self._rgb_epoch, list(self.keyboard.key_by_id.keys()))

    def _sync_custom_keyboard_colors(self) -> None:
        confirmed = dict(self._custom_saved_baseline or {})
        merged = dict(confirmed)
        merged.update(self._custom_dirty_keys)
        self._custom_key_colors = merged
        self.keyboard.set_custom_key_states(confirmed, self._custom_dirty_keys)

    def _on_custom_keys_painted(self, key_ids: list[int]) -> None:
        if self._rgb_effect_id != CUSTOM_EFFECT_ID or not key_ids:
            return
        if self._connected and not self._custom_loaded_from_hw:
            self._set_rgb_banner(
                "Aguarde a conclusão da leitura inicial 0x86/0x00 antes de gravar cores personalizadas.",
                "confirm-warn",
            )
            return
        rgb = (0, 0, 0) if self._custom_tool == "eraser" else (
            self._rgb_color.red(), self._rgb_color.green(), self._rgb_color.blue()
        )
        for kid in key_ids:
            self._custom_key_colors[kid] = rgb
            self._custom_dirty_keys[kid] = rgb
        self._sync_custom_keyboard_colors()
        if self._connected:
            self._set_rgb_banner(
                f"Rascunho local (não salvo): {len(self._custom_dirty_keys)} tecla(s) pendente(s) — enviando via 0x06/0x00...",
                "confirm-idle",
            )
            if not self._custom_paint_timer.isActive():
                self._custom_paint_timer.start(90)
        else:
            self._set_rgb_banner(
                f"Prévia local (Modo personalizado): {len(key_ids)} tecla(s) pintada(s) em "
                f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}.",
                "confirm-idle",
            )
        self._sync_rgb_ui_state()

    def _on_custom_paint_finished(self) -> None:
        if not self._connected or not self._custom_dirty_keys:
            return
        if self._custom_loaded_from_hw and not self._rgb_busy and not self._custom_busy:
            self._custom_paint_timer.stop()
            self._flush_custom_rgb_writes()

    def _apply_custom_preset(self, mode: str) -> None:
        if self._rgb_effect_id != CUSTOM_EFFECT_ID:
            return
        if self._connected and not self._custom_loaded_from_hw:
            self._set_rgb_banner(
                "Aguarde a conclusão da leitura inicial 0x86/0x00 antes de aplicar presets.",
                "confirm-warn",
            )
            return
        all_ids = list(self.keyboard.key_by_id.keys())
        brush = (self._rgb_color.red(), self._rgb_color.green(), self._rgb_color.blue())
        if mode == "wasd":
            target_ids = [30, 43, 44, 45]
            updates = {kid: brush for kid in target_ids if kid in self.keyboard.key_by_id}
        elif mode == "arrows":
            target_ids = [74, 75, 76, 77]
            updates = {kid: brush for kid in target_ids if kid in self.keyboard.key_by_id}
        elif mode == "all":
            updates = {kid: brush for kid in all_ids}
        else:  # clear
            updates = {kid: (0, 0, 0) for kid in all_ids}
        self._custom_key_colors.update(updates)
        self._custom_dirty_keys.update(updates)
        self._sync_custom_keyboard_colors()
        if self._connected:
            self._custom_paint_timer.stop()
            self._flush_custom_rgb_writes()
        else:
            self._set_rgb_banner(
                f"Prévia local (Modo personalizado): preset '{mode}' aplicado em {len(updates)} tecla(s).",
                "confirm-idle",
            )
        self._sync_rgb_ui_state()

    def _flush_custom_rgb_writes(self) -> None:
        if not self._connected or not self._custom_dirty_keys:
            return
        if not self._custom_loaded_from_hw or self._rgb_busy or self._custom_busy:
            # Keep dirty set intact until transport is free & initial read completed
            return
        batch = dict(self._custom_dirty_keys)
        self._rgb_epoch += 1
        self._custom_busy = True
        self._set_rgb_banner(
            f"Enviando {len(batch)} tecla(s) em lotes de até 11 via 0x06/0x00 e conferindo 0x86/0x00...",
            "confirm-idle",
        )
        self._sync_rgb_ui_state()
        self._req_write_custom_rgb.emit(self._rgb_epoch, batch)

    def _retry_custom_rgb_writes(self) -> None:
        if not self._connected or not self._custom_dirty_keys or self._rgb_busy or self._custom_busy:
            return
        self._flush_custom_rgb_writes()

    def _discard_custom_rgb_draft(self) -> None:
        self._custom_paint_timer.stop()
        self._custom_dirty_keys.clear()
        self._custom_last_result = None
        if self._custom_saved_baseline is not None:
            self._custom_key_colors = dict(self._custom_saved_baseline)
        self._sync_custom_keyboard_colors()
        self._set_rgb_banner(
            "Rascunho local descartado; mapa restaurado para a última leitura 0x86/0x00.",
            "confirm-idle",
        )
        self._sync_rgb_ui_state()

    def _show_custom_rgb_diagnostics(self) -> None:
        res = self._custom_last_result
        if res is None:
            QMessageBox.information(self, "Diagnóstico RGB Personalizado", "Nenhum envio 0x06/0x00 registrado nesta sessão.")
            return
        lines = [
            f"Frames enviados (0x06/00): {res.frames_sent}",
            f"Teclas solicitadas: {len(res.requested)} · Eco recebido: {len(res.echoed)} · Divergências 0x86/00: {len(res.mismatches)}",
            "",
        ]
        if res.diagnostic_note:
            lines.append(res.diagnostic_note)
            lines.append("")
        for kid, (exp, act) in list(res.mismatches.items())[:25]:
            lbl = self.keyboard.key_by_id[kid].base_label_text if kid in self.keyboard.key_by_id else str(kid)
            echo_rgb = res.echoed.get(kid)
            lines.append(f"• ID {kid:3d} ({lbl}): TX={exp} | Eco={echo_rgb} | Readback 86/00={act}")
        if len(res.mismatches) > 25:
            lines.append(f"... e mais {len(res.mismatches) - 25} tecla(s).")
        QMessageBox.warning(self, "Diagnóstico RGB Personalizado (0x06/00 vs 0x86/00)", "\n".join(lines))

    @Slot(int, object)
    def _on_custom_rgb_loaded(self, epoch: int, colors: dict[int, tuple[int, int, int]]) -> None:
        if epoch != self._rgb_epoch:
            return
        self._custom_busy = False
        self._custom_loaded_from_hw = True
        self._custom_saved_baseline = dict(colors)
        # Preserve any local unsaved dirty edits on top of freshly read baseline instead of silently wiping them
        self._sync_custom_keyboard_colors()
        if self._current_route == "rgb" and self._rgb_effect_id == CUSTOM_EFFECT_ID:
            if self.keyboard.mode != KeyboardViewMode.RGB_CUSTOM:
                self.keyboard.set_mode(KeyboardViewMode.RGB_CUSTOM)
            self._update_rgb_preview()
        lit_count = sum(1 for rgb in colors.values() if rgb != (0, 0, 0))
        now = datetime.now().strftime("%H:%M:%S")
        if self._custom_dirty_keys:
            self._set_rgb_banner(
                f"Leitura 0x86/0x00 concluída às {now} ({len(colors)} teclas); "
                f"{len(self._custom_dirty_keys)} tecla(s) mantida(s) como rascunho não salvo.",
                "confirm-warn",
            )
        else:
            self._set_rgb_banner(
                f"Modo personalizado carregado às {now}: {len(colors)} teclas lidas via 0x86/0x00 ({lit_count} acesas). "
                "Clique ou arraste nas teclas acima para pintar.",
                "confirm-idle",
            )
        self._sync_rgb_ui_state()

    @Slot(int, object)
    def _on_custom_rgb_saved(self, epoch: int, result: CustomRgbWriteResult) -> None:
        if epoch != self._rgb_epoch:
            return
        self._custom_busy = False
        self._custom_last_result = result
        now = datetime.now().strftime("%H:%M:%S")

        # Update hardware baseline with what 0x86/0x00 actually reported
        if self._custom_saved_baseline is None:
            self._custom_saved_baseline = {}
        self._custom_saved_baseline.update(result.readback)

        # Remove from dirty set ONLY keys whose independent 0x86/0x00 readback matches the current draft
        for kid, actual_rgb in result.readback.items():
            if self._custom_dirty_keys.get(kid) == actual_rgb:
                self._custom_dirty_keys.pop(kid, None)

        self._sync_custom_keyboard_colors()
        if result.matched and not self._custom_dirty_keys:
            self._set_rgb_banner(
                f"✓ Salvo e confirmado por readback 0x86/0x00 às {now}: {len(result.requested)} tecla(s).",
                "confirm-banner",
            )
        elif result.matched and self._custom_dirty_keys:
            self._set_rgb_banner(
                f"Enviando {len(self._custom_dirty_keys)} tecla(s) restante(s) via 0x06/0x00...",
                "confirm-idle",
            )
            self._sync_rgb_ui_state()
            self._flush_custom_rgb_writes()
            return
        else:
            # Keep local painted colors visible as an honest UNSAVED draft (never mark echoed TX as saved!)
            sample_ids = ", ".join(str(k) for k in list(result.mismatches.keys())[:6])
            more = f" (+{len(result.mismatches) - 6})" if len(result.mismatches) > 6 else ""
            self._set_rgb_banner(
                f"⚠ NÃO SALVO às {now}: 0x06/0x00 ecoou {len(result.echoed)} tecla(s), mas readback 0x86/0x00 divergiu "
                f"em {len(result.mismatches)} tecla(s) (IDs: {sample_ids}{more}).",
                "confirm-warn",
            )
        self._sync_rgb_ui_state()

    @Slot(int, str)
    def _on_custom_rgb_error(self, epoch: int, message: str) -> None:
        if epoch != self._rgb_epoch:
            return
        self._custom_busy = False
        self._set_rgb_banner(
            f"Falha no Modo personalizado (0x86/0x06): {message}. Rascunho local preservado ({len(self._custom_dirty_keys)} tecla(s)).",
            "confirm-error",
        )
        self._sync_rgb_ui_state()

    @Slot(int, object)
    def _on_rgb_loaded(self, epoch: int, setting: MainRgb) -> None:
        if epoch != self._rgb_epoch:
            return
        self._rgb_busy = False
        self._rgb_pending_live = None
        self._rgb_hardware = setting
        self._rgb_saved_baseline = setting
        self._rgb_has_hardware_read = True
        self._apply_setting_to_rgb_widgets(setting)
        now = datetime.now().strftime("%H:%M:%S")
        summary = format_rgb_summary(setting)
        self._set_rgb_banner(f"Lido do teclado às {now}: {summary}.", "confirm-idle")
        self.ios_status_right.setText(f"RGB · {summary}")
        if setting.effect == CUSTOM_EFFECT_ID and self._connected:
            # connect_device() already queues an immediate 0x86/0x00 read; only request one
            # here if triggered by an explicit manual load_rgb() and not already loaded/busy.
            if not self._custom_loaded_from_hw and not self._custom_busy:
                self._custom_busy = True
                self._req_read_custom_rgb.emit(self._rgb_epoch, list(self.keyboard.key_by_id.keys()))
        self._sync_rgb_ui_state()

    @Slot(int, object, bool)
    def _on_rgb_saved(self, epoch: int, actual: MainRgb, is_persist: bool) -> None:
        if epoch != self._rgb_epoch:
            return
        self._rgb_busy = False
        self._rgb_hardware = actual
        self._rgb_has_hardware_read = True

        if self._rgb_pending_live is not None:
            next_target = self._rgb_pending_live
            self._rgb_pending_live = None
            if next_target != actual and self._connected:
                self._rgb_epoch += 1
                self._rgb_busy = True
                self._req_apply_rgb.emit(self._rgb_epoch, next_target, False)
                self._sync_rgb_ui_state()
                return

        summary = format_rgb_summary(actual)
        now = datetime.now().strftime("%H:%M:%S")
        if is_persist:
            self._rgb_saved_baseline = actual
            self._apply_setting_to_rgb_widgets(actual)
            if actual.effect == CUSTOM_EFFECT_ID and self._custom_dirty_keys:
                self._set_rgb_banner(
                    f"Modo personalizado ativo ({summary}), mas há {len(self._custom_dirty_keys)} tecla(s) não salvas em 0x86/0x00.",
                    "confirm-warn",
                )
            else:
                self._set_rgb_banner(
                    f"✓ Persistido e confirmado no teclado às {now}: {summary}.",
                    "confirm-banner",
                )
            self._set_status_message(f"RGB confirmado · {summary}")
        else:
            self._set_rgb_banner(
                f"Aplicado em tempo real no teclado: {summary}. Clique em 'Aplicar ao teclado' para confirmar ou 'Restaurar lido' para desfazer.",
                "confirm-idle",
            )
            self._set_status_message(f"RGB ao vivo · {summary}")
        self._sync_rgb_ui_state()

    @Slot(int, str, str)
    def _on_rgb_error(self, epoch: int, op: str, message: str) -> None:
        if epoch != self._rgb_epoch:
            return
        self._rgb_busy = False
        self._custom_busy = False
        self._rgb_pending_live = None
        action = "leitura" if op == "read" else "gravação"
        self._set_rgb_banner(f"Falha na {action} RGB: {message}", "confirm-error")
        self.statusBar().showMessage(f"Erro RGB ({action}): {message}")
        self._sync_rgb_ui_state()
        if op == "write" and self._connected:
            QMessageBox.warning(self, "Aplicar RGB", message)

    def _apply_setting_to_rgb_widgets(self, setting: MainRgb) -> None:
        self._syncing_rgb = True
        try:
            self._rgb_effect_id = setting.effect
            self._rgb_random_flag = setting.color_index == COLOR_INDEX_RANDOM
            if setting.effect == CUSTOM_EFFECT_ID and setting.color == (0, 0, 0):
                # Firmware 84/01 often reports (0, 0, 0) in CustomMode; keep a visible brush color.
                if (self._rgb_color.red(), self._rgb_color.green(), self._rgb_color.blue()) == (0, 0, 0):
                    self._rgb_color = QColor(*PRESET_COLORS[0][1])
            else:
                self._rgb_color = QColor(*setting.color)
            self._rgb_brightness_val = max(BRIGHTNESS_MIN, min(BRIGHTNESS_MAX, setting.brightness))
            self._rgb_speed_val = max(SPEED_MIN, min(SPEED_MAX, setting.speed))

            self.rgb_random_toggle.setChecked(self._rgb_random_flag)
            self.rgb_brightness_spin.setValue(self._rgb_brightness_val)
            self.rgb_brightness_slider.setValue(self._rgb_brightness_val)
            self.rgb_brightness_val_lbl.setText(f"{self._rgb_brightness_val} / {BRIGHTNESS_MAX}")
            self.rgb_speed_spin.setValue(self._rgb_speed_val)
            self.rgb_speed_slider.setValue(self._rgb_speed_val)
            self.rgb_speed_val_lbl.setText(f"{self._rgb_speed_val} / {SPEED_MAX}")
            self.rgb_spectrum.set_color(self._rgb_color)
            self._refresh_rgb_hex_label()
        finally:
            self._syncing_rgb = False
        self._update_rgb_preview()

    def _on_rgb_effect_clicked(self, effect_id: int) -> None:
        if (
            self._rgb_effect_id == CUSTOM_EFFECT_ID
            and effect_id != CUSTOM_EFFECT_ID
            and self._custom_dirty_keys
        ):
            reply = QMessageBox.question(
                self,
                "Rascunho personalizado não salvo",
                f"Existem {len(self._custom_dirty_keys)} tecla(s) pintadas ainda não confirmadas no teclado. "
                "Trocar para outro efeito agora manterá o rascunho guardado, mas mudará o modo ativo do teclado. Continuar?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        self._rgb_effect_id = effect_id
        if effect_id == CUSTOM_EFFECT_ID:
            self._syncing_rgb = True
            try:
                self._rgb_random_flag = False
                self.rgb_random_toggle.setChecked(False)
                if (self._rgb_color.red(), self._rgb_color.green(), self._rgb_color.blue()) == (0, 0, 0):
                    self._rgb_color = QColor(*PRESET_COLORS[0][1])
                    self.rgb_spectrum.set_color(self._rgb_color)
                    self._refresh_rgb_hex_label()
            finally:
                self._syncing_rgb = False
        if self._current_route == "rgb":
            target_mode = self._keyboard_mode_for_route("rgb")
            if self.keyboard.mode != target_mode:
                self.keyboard.set_mode(target_mode)
        self._mark_rgb_draft_changed(immediate=True)

    def _on_rgb_random_toggled(self, checked: bool) -> None:
        if self._syncing_rgb:
            return
        self._rgb_random_flag = checked
        self._mark_rgb_draft_changed(immediate=True)

    def _on_rgb_swatch_clicked(self, rgb_tuple: tuple[int, int, int]) -> None:
        self._syncing_rgb = True
        try:
            self._rgb_random_flag = False
            self.rgb_random_toggle.setChecked(False)
            self._rgb_color = QColor(*rgb_tuple)
            self.rgb_spectrum.set_color(self._rgb_color)
            self._refresh_rgb_hex_label()
        finally:
            self._syncing_rgb = False
        if self._rgb_effect_id == CUSTOM_EFFECT_ID:
            self._set_custom_tool("brush")
            self._sync_rgb_ui_state()
            return
        self._mark_rgb_draft_changed(immediate=True)

    def _choose_rgb_color_dialog(self) -> None:
        chosen = QColorDialog.getColor(self._rgb_color, self, "Escolher cor fixa do teclado")
        if chosen.isValid():
            self._on_rgb_swatch_clicked((chosen.red(), chosen.green(), chosen.blue()))

    def _on_rgb_spectrum_changed(self, color: QColor) -> None:
        if self._syncing_rgb:
            return
        self._syncing_rgb = True
        try:
            self._rgb_random_flag = False
            self.rgb_random_toggle.setChecked(False)
            self._rgb_color = QColor(color)
            self._refresh_rgb_hex_label()
        finally:
            self._syncing_rgb = False
        if self._rgb_effect_id == CUSTOM_EFFECT_ID:
            self._set_custom_tool("brush")
            self._sync_rgb_ui_state()
            return
        self._mark_rgb_draft_changed(immediate=False)

    def _on_rgb_brightness_spin_changed(self, value: int) -> None:
        if self._syncing_rgb:
            return
        self._syncing_rgb = True
        self._rgb_brightness_val = value
        self.rgb_brightness_slider.setValue(value)
        self.rgb_brightness_val_lbl.setText(f"{value} / {BRIGHTNESS_MAX}")
        self._syncing_rgb = False
        self._mark_rgb_draft_changed(immediate=False)

    def _on_rgb_brightness_slider_changed(self, value: int) -> None:
        if self._syncing_rgb:
            return
        self._syncing_rgb = True
        self._rgb_brightness_val = value
        self.rgb_brightness_spin.setValue(value)
        self.rgb_brightness_val_lbl.setText(f"{value} / {BRIGHTNESS_MAX}")
        self._syncing_rgb = False
        self._mark_rgb_draft_changed(immediate=False)

    def _on_rgb_speed_spin_changed(self, value: int) -> None:
        if self._syncing_rgb:
            return
        self._syncing_rgb = True
        self._rgb_speed_val = value
        self.rgb_speed_slider.setValue(value)
        self.rgb_speed_val_lbl.setText(f"{value} / {SPEED_MAX}")
        self._syncing_rgb = False
        self._mark_rgb_draft_changed(immediate=False)

    def _on_rgb_speed_slider_changed(self, value: int) -> None:
        if self._syncing_rgb:
            return
        self._syncing_rgb = True
        self._rgb_speed_val = value
        self.rgb_speed_spin.setValue(value)
        self.rgb_speed_val_lbl.setText(f"{value} / {SPEED_MAX}")
        self._syncing_rgb = False
        self._mark_rgb_draft_changed(immediate=False)

    def _refresh_rgb_hex_label(self) -> None:
        if self._rgb_effect_id == CUSTOM_EFFECT_ID and self._custom_tool == "eraser":
            self.rgb_hex_label.setText("Borracha (#000000)")
        elif self._rgb_random_flag and self._rgb_effect_id != CUSTOM_EFFECT_ID:
            self.rgb_hex_label.setText("Aleatória (idx 7)")
        else:
            self.rgb_hex_label.setText(self._rgb_color.name().upper())

    def _is_rgb_dirty(self) -> bool:
        ref = self._rgb_saved_baseline or self._rgb_hardware
        if ref is None:
            return False
        if self._rgb_effect_id != ref.effect:
            return True
        if self._rgb_effect_id == CUSTOM_EFFECT_ID:
            if self._rgb_brightness_val != ref.brightness:
                return True
            if self._custom_dirty_keys:
                return True
            if self._custom_saved_baseline is not None and self._custom_key_colors != self._custom_saved_baseline:
                return True
            return False
        if self._rgb_brightness_val != ref.brightness or self._rgb_speed_val != ref.speed:
            return True
        if self._rgb_random_flag != (ref.color_index == COLOR_INDEX_RANDOM):
            return True
        if not self._rgb_random_flag:
            cur = (self._rgb_color.red(), self._rgb_color.green(), self._rgb_color.blue())
            if cur != ref.color:
                return True
        return False

    def _mark_rgb_draft_changed(self, *, immediate: bool = False) -> None:
        self._refresh_rgb_hex_label()
        self._update_rgb_preview()
        if self._connected and self._rgb_has_hardware_read:
            if immediate:
                self._rgb_live_timer.stop()
                self._apply_rgb_live()
            else:
                self._rgb_live_timer.start()
        elif not self._connected:
            self._set_rgb_banner(
                "Modo prévia visual (sem teclado conectado) — os controles simulam o efeito no mapa acima e não gravam no hardware.",
                "confirm-idle",
            )
        self._sync_rgb_ui_state()

    def _update_rgb_preview(self) -> None:
        self.keyboard.set_rgb_preview_params(
            effect=self._rgb_effect_id,
            random_color=self._rgb_random_flag,
            color=self._rgb_color,
            brightness=self._rgb_brightness_val,
            speed=self._rgb_speed_val,
        )

    def _set_rgb_banner(self, text: str, role: str) -> None:
        self.rgb_status_banner.setText(text)
        self.rgb_status_banner.setProperty("role", role)
        repolish(self.rgb_status_banner)

    def _sync_rgb_ui_state(self) -> None:
        self._refresh_rgb_hex_label()
        spec = get_effect_spec(self._rgb_effect_id)
        editable_selected = spec is not None and spec.editable

        # Effect tiles: 0..18 stay responsive during live writes so dragging/clicking never stutters
        for eid, btn in self.rgb_effect_buttons.items():
            tile_spec = get_effect_spec(eid)
            if tile_spec and tile_spec.editable:
                btn.setEnabled(True)
                btn.setProperty("active", eid == self._rgb_effect_id)
                btn.setProperty("readonly_active", False)
            else:
                btn.setEnabled(False)
                btn.setProperty("active", False)
                btn.setProperty("readonly_active", eid == self._rgb_effect_id)
            repolish(btn)

        supports_random = bool(spec and spec.supports_random)
        supports_color = bool(spec and spec.supports_color)
        supports_brightness = bool(spec and spec.supports_brightness)
        supports_speed = bool(spec and spec.supports_speed)

        self.rgb_random_toggle.setEnabled(supports_random)
        fixed_color_enabled = supports_color and not self._rgb_random_flag
        self.rgb_spectrum.setEnabled(fixed_color_enabled)
        self.rgb_color_dialog_btn.setEnabled(supports_color)

        current_rgb = (self._rgb_color.red(), self._rgb_color.green(), self._rgb_color.blue())
        sw_radius = self._theme.swatch_radius
        for sw, rgb_tuple in self.rgb_swatch_buttons:
            sw.setEnabled(supports_color)
            hex_c = f"#{rgb_tuple[0]:02X}{rgb_tuple[1]:02X}{rgb_tuple[2]:02X}"
            selected_sw = (not self._rgb_random_flag) and supports_color and (current_rgb == rgb_tuple)
            border_css = "2px solid #ffffff" if selected_sw else f"1px solid {self._theme.border_color}"
            sw.setStyleSheet(
                f"background: {hex_c}; border: {border_css}; border-radius: {sw_radius}px; padding: 0px;"
            )

        is_custom = self._rgb_effect_id == CUSTOM_EFFECT_ID
        has_custom_dirty = bool(self._custom_dirty_keys)
        has_custom_mismatch = self._custom_last_result is not None and not self._custom_last_result.matched
        profile_0_locked = self._connected and self._active_profile == 0
        busy_any = self._rgb_busy or self._custom_busy or self._profile_busy
        self.rgb_custom_bar.setVisible(is_custom)
        if is_custom:
            self.rgb_eff_scroll.setMinimumHeight(148)
            self.rgb_eff_scroll.setMaximumHeight(164)
            self.rgb_spectrum.setMaximumHeight(172)
        else:
            self.rgb_eff_scroll.setMinimumHeight(196)
            self.rgb_eff_scroll.setMaximumHeight(228)
            self.rgb_spectrum.setMaximumHeight(228)
        self.custom_reload_keys_btn.setEnabled(self._connected and not busy_any)
        show_draft_bar = is_custom and (has_custom_dirty or has_custom_mismatch or profile_0_locked)
        self.custom_draft_bar.setVisible(show_draft_bar)
        if show_draft_bar:
            if profile_0_locked:
                pending_part = f" ({len(self._custom_dirty_keys)} tecla(s) no rascunho)" if has_custom_dirty else ""
                self.custom_draft_lbl.setText(
                    f"Perfil 1 (Fn+X) bloqueia gravação do Modo personalizado no firmware 02 01{pending_part}."
                )
            else:
                self.custom_draft_lbl.setText(
                    f"Rascunho não salvo: {len(self._custom_dirty_keys)} tecla(s) aguardando confirmação em 0x86/0x00"
                )
        self.custom_switch_profile_btn.setVisible(profile_0_locked)
        self.custom_switch_profile_btn.setEnabled(profile_0_locked and not busy_any)
        self.custom_retry_btn.setVisible(self._connected and has_custom_dirty)
        self.custom_retry_btn.setEnabled(self._connected and not busy_any and has_custom_dirty)
        self.custom_discard_btn.setVisible(has_custom_dirty)
        self.custom_discard_btn.setEnabled(not busy_any and has_custom_dirty)
        self.custom_diag_btn.setVisible(has_custom_mismatch)
        if self._current_route == "rgb":
            target_mode = self._keyboard_mode_for_route("rgb")
            if self.keyboard.mode != target_mode:
                self.keyboard.set_mode(target_mode)

        self.rgb_brightness_slider.setEnabled(supports_brightness)
        self.rgb_brightness_spin.setEnabled(supports_brightness)
        self.rgb_speed_slider.setEnabled(supports_speed)
        self.rgb_speed_spin.setEnabled(supports_speed)

        self.rgb_reload_btn.setEnabled(self._connected and not busy_any)
        self.rgb_revert_btn.setEnabled(
            self._connected and not busy_any and self._rgb_saved_baseline is not None and self._is_rgb_dirty()
        )
        self.rgb_apply_btn.setEnabled(
            self._connected and not busy_any and self._rgb_has_hardware_read and editable_selected
        )

        # Honest status pill (explicitly shows "Não salvo" when custom dirty set is unconfirmed!)
        if not self._connected:
            self.rgb_mode_pill.setVisible(True)
            self.rgb_mode_pill.setText("Prévia offline")
            self.rgb_mode_pill.setProperty("role", "badge-preview")
        elif not self._rgb_has_hardware_read and not busy_any:
            self.rgb_mode_pill.setVisible(True)
            self.rgb_mode_pill.setText("Erro na leitura RGB")
            self.rgb_mode_pill.setProperty("role", "badge-error")
        elif is_custom and has_custom_dirty:
            self.rgb_mode_pill.setVisible(True)
            self.rgb_mode_pill.setText(f"Não salvo ({len(self._custom_dirty_keys)} tecla(s))")
            self.rgb_mode_pill.setProperty("role", "badge-warn")
        elif not editable_selected:
            self.rgb_mode_pill.setVisible(True)
            self.rgb_mode_pill.setText("Modo personalizado (somente leitura)")
            self.rgb_mode_pill.setProperty("role", "badge-warn")
        else:
            self.rgb_mode_pill.setVisible(False)
        repolish(self.rgb_mode_pill)

    # ── Onboard Profiles (0x90/0x00 read & 0x10/0x00 switch) ──
    def _make_layout_status_label(self):
        label = QLabel("Layout: detectando…")
        label.setProperty("role", "muted")
        label.setWordWrap(True)
        self._layout_status_labels.append(label)
        return label

    def _poll_input_layout(self, *, force=False):
        from .layout_detection import detect_active_layout, layout_key, layout_label, automatic_matches
        detected = detect_active_layout()
        changed = layout_key(detected) != layout_key(self._detected_input_layout)
        if changed:
            self._layout_auto_attempt = None
        self._detected_input_layout = detected
        text = "Layout: " + (layout_label(detected) if detected else "detecção indisponível")
        for label in self._layout_status_labels:
            if label.text() != text:
                label.setText(text)
        if changed or force:
            self.profile_editor.set_detected_layout(detected)
        if not detected or not self._connected:
            return
        candidates = automatic_matches(self._saved_profiles.values(), detected)
        if len(candidates) != 1:
            if len(candidates) > 1:
                for label in self._layout_status_labels:
                    label.setText("Layout: " + layout_label(detected) + " · mais de um perfil automático; selecione um")
            return
        profile = candidates[0]
        attempt = (layout_key(detected), profile["id"], self._layout_connection_generation)
        if self._saved_profile_active == profile["id"] or self._layout_auto_attempt == attempt:
            return
        if self._saved_profile_pending is not None or self._profile_busy or self._keymap_busy or self.profile_editor.dirty or self._mural_streaming:
            return
        if any(draft != self._keymap_baselines.get(key, {}) for key, draft in self._keymap_drafts.items()):
            return
        self._layout_auto_attempt = attempt
        self._apply_saved_profile(profile["id"])

    def _make_saved_profile_select(self, apply_on_select=True):
        from .profile_editor import ProfileSelect
        combo = ProfileSelect()
        combo.setProperty("applyOnSelect", apply_on_select)
        combo.setToolTip("Perfis locais • selecione para aplicar ou abra a configuração")
        self._saved_profile_selects.append(combo)
        def select(index):
            identity = combo.itemData(index)
            if identity == "__manage__":
                self._refresh_saved_profiles()
                self.show_page("profiles")
            elif identity == "__create__":
                self._refresh_saved_profiles()
                self.show_page("profiles")
                self._create_saved_profile()
            elif identity:
                if apply_on_select:
                    self._apply_saved_profile(identity)
                else:
                    self._select_editor_profile(identity)
        combo.activated.connect(select)
        if apply_on_select:
            combo.disabled_clicked.connect(
                lambda: self._prompt_connect_modal(
                    "Conecte o teclado M68 HE via USB para selecionar e aplicar um perfil diretamente ao dispositivo.",
                    show_offline_profiles=True,
                )
            )
        self._refresh_saved_profiles()
        self._style_saved_profile_selects()
        return combo

    def _run_if_connected(self, action, reason: str, *, show_offline_profiles: bool = False) -> None:
        if not self._connected:
            self._prompt_connect_modal(reason, show_offline_profiles=show_offline_profiles)
            return
        action()

    def _prompt_connect_modal(self, reason: str | None = None, *, show_offline_profiles: bool = False) -> None:
        if self._connect_modal is None:
            self._connect_modal = ConnectionRequiredOverlay(self._window_shell, theme=self._theme)
            self._connect_modal.connect_requested.connect(self._on_connect_modal_action)
            self._connect_modal.manage_offline_requested.connect(lambda: self.show_page("profiles"))
        self._connect_modal.set_theme(self._theme)
        self._connect_modal.open_prompt(
            device_available=bool(self.devices),
            reason=reason,
            show_offline_profiles=show_offline_profiles and self._current_route != "profiles",
        )

    def _on_connect_modal_action(self) -> None:
        if self.devices:
            self.toggle_connection()
        else:
            self.refresh_devices()
            if self.devices:
                self.toggle_connection()
            else:
                self._set_status_message("Nenhum M68 HE encontrado (USB 372E:10A3). Verifique o cabo e tente novamente.")

    def _style_saved_profile_selects(self):
        t = self._theme
        for combo in self._saved_profile_selects:
            combo.set_theme(t)

    def _refresh_saved_profiles(self):
        from .saved_profiles import load_profiles
        self._saved_profiles = {p["id"]: p for p in load_profiles()}
        if hasattr(self, '_global_shortcuts'):
            self._global_shortcuts.configure(self._saved_profiles.values())
            if self._global_shortcuts.errors:
                self.statusBar().showMessage('; '.join(self._global_shortcuts.errors))
        for combo in self._saved_profile_selects:
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("Selecionar perfil…" if self._saved_profiles else "Nenhum perfil salvo", None)
            from .layout_detection import layout_label, normalize_layout_binding
            for p in self._saved_profiles.values():
                binding = normalize_layout_binding(p.get("layout_binding"))
                label = p["name"] + (" · " + layout_label(binding) if binding["layout"] else "")
                combo.addItem(label, p["id"])
            combo.insertSeparator(combo.count())
            combo.addItem("＋ Novo perfil do teclado…", "__create__")
            combo.addItem("Configurar perfis…", "__manage__")
            identity = self._saved_profile_active if combo.property("applyOnSelect") else self._saved_profile_selected
            combo.setCurrentIndex(max(0, combo.findData(identity)))
            combo.blockSignals(False)
            if combo.property("applyOnSelect"):
                combo.set_locked(
                    not self._connected,
                    tooltip=(
                        "Conecte o M68 HE para aplicar perfis ao teclado"
                        if not self._connected
                        else "Perfis locais · selecione para aplicar ao teclado"
                    ),
                )
        has_selection = self._saved_profile_selected in self._saved_profiles
        if hasattr(self, "_profile_export_btn"):
            self._profile_export_btn.setEnabled(has_selection)
        if hasattr(self, "_profile_duplicate_btn"):
            self._profile_duplicate_btn.setEnabled(has_selection)
            self._profile_update_btn.setEnabled(has_selection)
            self._profile_delete_btn.setEnabled(has_selection)
        if hasattr(self, "profile_editor"):
            is_applied = (
                self._saved_profile_selected is not None
                and self._saved_profile_active == self._saved_profile_selected
            )
            self.profile_editor.set_applied_state(is_applied)

    def _selected_saved_profile(self):
        return self._saved_profiles.get(self._saved_profile_selected)

    def _sync_shared_page_backgrounds(self):
        from .profile_background import ProfileBackgroundPage
        global_canvas = getattr(self, "_window_shell", None)
        shared = self._profile_background_config.get("kind", "none") != "none" or (
            isinstance(global_canvas, ProfileBackgroundPage) and global_canvas.is_fading()
        )
        for scroll in getattr(self, "pages", {}).values():
            widget = scroll.widget()
            if isinstance(widget, ProfileBackgroundPage):
                widget.set_shared_background(shared)

    def _sync_profile_background(self, configuration):
        from .profile_background import ProfileBackgroundPage, normalize_background
        self._profile_background_config = normalize_background(configuration)
        effective = dict(self._profile_background_config)
        if hasattr(self, "welcome_fluid") and self.welcome_fluid.is_reduced_motion():
            effective["reduced_motion"] = True
        global_canvas = getattr(self, "_window_shell", None)
        if isinstance(global_canvas, ProfileBackgroundPage):
            if not getattr(self, "_bg_fade_connected", False):
                global_canvas.fade_finished.connect(self._sync_shared_page_backgrounds)
                self._bg_fade_connected = True
            global_canvas.set_theme(self._theme)
            global_canvas.set_background(effective)
        shared = effective['kind'] != 'none' or (
            isinstance(global_canvas, ProfileBackgroundPage) and global_canvas.is_fading()
        )
        for scroll in getattr(self, "pages", {}).values():
            widget = scroll.widget()
            if isinstance(widget, ProfileBackgroundPage):
                widget.set_shared_background(shared)
                widget.set_theme(self._theme)
                widget.set_background(effective)

    def _select_editor_profile(self, identity):
        if not self.profile_editor.can_leave():
            self._refresh_saved_profiles()
            return
        self.profile_delete_confirmation.hide()
        self.profile_creation.hide()
        self._saved_profile_selected = identity
        is_applied = identity is not None and identity == self._saved_profile_active
        self.profile_editor.load(self._saved_profiles.get(identity), self.keyboard.keys, applied=is_applied)
        self._refresh_saved_profiles()

    def _editor_profile_saved(self, profile):
        self._layout_auto_attempt = None
        self._saved_profile_selected = profile["id"]
        # Local edits no longer describe the state last applied to hardware.
        previous = self._saved_profiles.get(profile["id"], {})
        if self._saved_profile_active == profile["id"] and previous.get("snapshot") != profile["snapshot"]:
            self._saved_profile_active = None
        self._sync_profile_background(profile.get("background"))
        self._refresh_saved_profiles()

    def _open_profile_transfer(self, mode):
        import re
        from pathlib import Path
        from PySide6.QtCore import QStandardPaths
        from .profile_transfer import import_profile, export_profile
        if not self.profile_editor.can_leave():
            return
        profile = self._selected_saved_profile()
        if mode == 'export' and profile is None:
            self.saved_profile_status.setText('Selecione um perfil para exportar.')
            return
        start = getattr(self, '_profile_transfer_directory', '') or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
        if mode == 'import':
            path, _ = QFileDialog.getOpenFileName(self, 'Importar perfil', start, 'Perfis JSON (*.json)')
            if not path:
                return
        else:
            name = re.sub(r'[^A-Za-z0-9_-]+', '-', profile['name']).strip('-')[:64] or 'perfil'
            dialog = QFileDialog(self, 'Exportar perfil', start)
            dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
            dialog.setFileMode(QFileDialog.FileMode.AnyFile)
            dialog.setNameFilter('Perfis JSON (*.json)')
            dialog.setDefaultSuffix('json')
            dialog.selectFile(name + '.m68profile.json')
            if not dialog.exec():
                return
            path = dialog.selectedFiles()[0]
        self._profile_transfer_directory = str(Path(path).parent)
        try:
            if mode == 'import':
                imported, notes = import_profile(path, [key['id'] for key, _ in self.keyboard.keys])
                self._layout_auto_attempt = None
                self._refresh_saved_profiles()
                self._select_editor_profile(imported['id'])
                message = f'Perfil “{imported["name"]}” importado no computador. Nenhuma configuração foi aplicada ao teclado.'
                if notes:
                    message += ' ' + ' '.join(notes)
            else:
                # The native save dialog confirms replacing the final filename.
                export_profile(profile, path, overwrite=Path(path).exists())
                message = f'Perfil exportado para {path}'
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
            message = f'Não foi possível {"importar" if mode == "import" else "exportar"} o perfil: {exc}'
        self.saved_profile_status.setText(message)
        self.statusBar().showMessage(message, 15000)

    def _duplicate_saved_profile(self):
        from .saved_profiles import save_profile
        if not self.profile_editor.can_leave():
            return
        profile = self._selected_saved_profile()
        if not profile:
            self.saved_profile_status.setText("Selecione um perfil para duplicar.")
            return
        try:
            duplicate = save_profile(profile["name"] + " — cópia", profile["snapshot"], background=profile.get("background"), layout_binding=profile.get("layout_binding"), defaults=profile.get("defaults"))
            self._refresh_saved_profiles()
            self._select_editor_profile(duplicate["id"])
        except OSError as exc:
            self.saved_profile_status.setText(str(exc))

    def _create_saved_profile(self):
        if not self.profile_editor.can_leave():
            return
        if not self._connected:
            self._prompt_connect_modal(
                "Conecte o teclado M68 HE via USB para capturar as configurações atuais em um novo perfil.",
                show_offline_profiles=True,
            )
            return
        self.show_page("profiles")
        self.profile_delete_confirmation.hide()
        self.profile_creation.show()
        self.profile_new_name.setFocus()
        self.saved_profile_status.setText("Dê um nome ao perfil. Conecte o teclado para capturar os mapeamentos atuais.")

    def _capture_new_profile(self):
        name = self.profile_new_name.text().strip()
        if not name:
            self.saved_profile_status.setText("Informe um nome para o perfil.")
            return
        from .layout_detection import detect_active_layout
        self._run_saved_profile("capture", {"name": name, "id": None, "layout_binding": detect_active_layout()})
        if self._saved_profile_pending is not None:
            self.profile_creation.hide()
            self.profile_new_name.clear()

    def _update_saved_profile(self):
        if not self.profile_editor.can_leave():
            return
        profile = self._selected_saved_profile()
        if profile:
            self._run_saved_profile("capture", profile)
        else:
            self.saved_profile_status.setText("Selecione e aplique um perfil antes de atualizar.")

    def _delete_saved_profile(self):
        profile = self._selected_saved_profile()
        if not profile:
            self.saved_profile_status.setText("Selecione um perfil para excluir.")
            return
        self._profile_delete_id = profile["id"]
        self.profile_delete_label.setText(f'Excluir o perfil “{profile["name"]}” deste computador?')
        self.profile_delete_confirmation.show()

    def _confirm_delete_profile(self):
        from .saved_profiles import profile_directory
        profile = self._saved_profiles.get(getattr(self, "_profile_delete_id", None))
        if not profile:
            self.profile_delete_confirmation.hide()
            return
        try:
            (profile_directory() / (profile["id"] + ".json")).unlink()
            if self._saved_profile_active == profile["id"]:
                self._saved_profile_active = None
            self._saved_profile_selected = None
            self.profile_editor.load(None, self.keyboard.keys)
            self.profile_delete_confirmation.hide()
            self._refresh_saved_profiles()
        except OSError as exc:
            self.saved_profile_status.setText(str(exc))

    def _apply_saved_profile(self, identity):
        profile = self._saved_profiles.get(identity)
        if profile:
            if not self.profile_editor.can_leave():
                self._refresh_saved_profiles()
                return
            profile = self._saved_profiles.get(identity, profile)
            self._run_saved_profile("apply", profile)

    def _run_saved_profile(self, operation, profile):
        if not self._connected:
            self._refresh_saved_profiles()
            self.saved_profile_status.setText("Conecte o teclado para continuar.")
            self._prompt_connect_modal(
                "Conecte o teclado M68 HE via USB para ler ou gravar perfis no hardware."
            )
            return
        if self._saved_profile_pending is not None or self._profile_busy:
            self._refresh_saved_profiles()
            self.saved_profile_status.setText("Aguarde as operações em andamento.")
            return
        if any(draft != self._keymap_baselines.get(key, {}) for key, draft in self._keymap_drafts.items()):
            self._refresh_saved_profiles()
            self.saved_profile_status.setText("Há mapeamentos pendentes. Aplique-os ao teclado ou descarte os rascunhos antes de salvar ou aplicar um perfil.")
            return
        if getattr(self, "_mural_streaming", False):
            self._refresh_saved_profiles()
            self.saved_profile_status.setText("Pare o Mural antes de gerenciar os perfis.")
            return
        self._saved_profile_pending = profile
        self._tray_loading.start(profile['name'])
        self._req_clear_spotlight.emit()
        self._workbench_shell.setEnabled(False)
        self.titlebar.setEnabled(False)
        # Background activation only updates the tray: no screenshot, WebEngine
        # repaint or window activation is needed while the app is hidden.
        if self.isVisible() and not self.isMinimized():
            if self._profile_loading is None:
                from .profile_loading import ProfileLoadingOverlay
                self._profile_loading = ProfileLoadingOverlay(self._window_shell)
            self._profile_loading.set_theme(self._theme)
            self._profile_loading.spinner.set_reduced_motion(self.welcome_fluid.is_reduced_motion() or self._profile_background_config.get('reduced_motion', False))
            self._profile_loading.begin(operation, profile["name"])
        self.saved_profile_status.setText("Lendo teclado…" if operation == "capture" else "Aplicando perfil e verificando gravações…")
        self.statusBar().showMessage(self.saved_profile_status.text())
        self._req_saved_profile.emit(operation, profile.get("snapshot"), [key["id"] for key, _ in self.keyboard.keys])

    def _saved_profile_progress(self, message, current, total):
        if self._saved_profile_pending is not None and self._profile_loading:
            self._profile_loading.set_progress(message, current, total)

    def _saved_profile_finished(self, operation, snapshot, error):
        from .saved_profiles import save_profile
        profile = self._saved_profile_pending
        self._saved_profile_pending = None
        self._tray_loading.stop()
        self._workbench_shell.setEnabled(True)
        self.titlebar.setEnabled(True)
        if profile is None:
            return
        if not error:
            try:
                if operation == "capture":
                    profile = save_profile(profile["name"], snapshot, profile["id"], layout_binding=profile.get("layout_binding"))
                self._saved_profile_active = profile["id"]
                self._saved_profile_selected = profile["id"]
                self.profile_editor.load(profile, self.keyboard.keys, applied=True)
            except OSError as exc:
                error = str(exc)
        self._refresh_saved_profiles()
        if self._profile_loading and self._profile_loading.busy:
            self._profile_loading.finish(error)
        message = error or f'Perfil "{profile["name"]}" ' + ("salvo." if operation == "capture" else "aplicado e confirmado no teclado.")
        self.saved_profile_status.setText(message)
        self.statusBar().showMessage(message, 10000)
        if hasattr(self, '_tray'):
            self._tray.setToolTip('M68 HE Control · ' + ('Falha ao aplicar perfil' if error else profile['name']))
            if not self.isVisible():
                self._tray.showMessage('M68 HE Control', message)
        if error:
            self.saved_profile_status.setText(message)
            self._set_status_message(message)
        elif operation == "apply":
            self._keymap_epoch += 1
            self._keymap_baselines.clear()
            self._keymap_drafts.clear()
            self._load_current_keymap_layer()
            self.read_all_keys()

    def _profile_display_label(self, profile_id: int | None) -> str:
        if profile_id is None:
            return "Configuração a bordo 1"
        for pid, title, shortcut, _desc in ONBOARD_PROFILES:
            if pid == profile_id:
                return f"{title} ({shortcut})"
        return f"Configuração a bordo {profile_id + 1}"

    def _open_profile_quick_menu(self, anchor: QPushButton) -> None:
        if not self._connected:
            self._prompt_connect_modal(
                "Conecte o teclado M68 HE via USB para consultar ou alternar os perfis a bordo (Fn+X / Fn+C / Fn+V).",
                show_offline_profiles=True,
            )
            return
        menu = QMenu(self)
        for pid, title, shortcut, _desc in ONBOARD_PROFILES:
            mark = "● " if self._active_profile == pid else "   "
            note = " (somente leitura ID 19)" if pid == 0 else " (RGB ID 19 editável)"
            act = menu.addAction(f"{mark}{title} ({shortcut}){note}")
            act.setEnabled(self._connected and not self._profile_busy and self._active_profile != pid)
            act.triggered.connect(lambda _c=False, p=pid: self._switch_onboard_profile(p))
        menu.addSeparator()
        manage = menu.addAction("Gerenciar perfis a bordo…")
        manage.triggered.connect(lambda: self.show_page("profiles"))
        menu.exec(anchor.mapToGlobal(QPoint(0, anchor.height())))

    def _switch_onboard_profile(self, profile_id: int, *, enter_custom: bool = False) -> None:
        if not self._connected or self._profile_busy:
            return
        if not 0 <= profile_id < ONBOARD_PROFILE_COUNT:
            return
        self._rgb_live_timer.stop()
        self._custom_paint_timer.stop()
        self._rgb_pending_live = None
        if self._mural_streaming:
            self._stop_mural_streaming()
        self._rgb_epoch += 1
        self._profile_busy = True
        self._rgb_busy = True
        self._custom_busy = False
        self._custom_loaded_from_hw = False
        lbl = self._profile_display_label(profile_id)
        if hasattr(self, "profile_status_banner"):
            self.profile_status_banner.setText(f"Alternando para {lbl} via 0x10/0x00...")
            self.profile_status_banner.setProperty("role", "confirm-idle")
            repolish(self.profile_status_banner)
        self._set_rgb_banner(f"Alternando para {lbl}...", "confirm-idle")
        self._set_status_message(f"Alternando perfil a bordo para {lbl}...")
        self._sync_profile_ui()
        self._sync_rgb_ui_state()
        self._req_switch_profile.emit(self._rgb_epoch, profile_id, enter_custom)

    @Slot(int, int)
    def _on_profile_loaded(self, epoch: int, profile_id: int) -> None:
        if epoch != self._rgb_epoch:
            return
        self._active_profile = profile_id
        self._profile_busy = False
        self._sync_profile_ui()
        self._sync_rgb_ui_state()

    @Slot(int, int, object, bool)
    def _on_profile_changed(
        self, epoch: int, profile_id: int, main_rgb: MainRgb | None, enter_custom: bool
    ) -> None:
        if epoch != self._rgb_epoch:
            return
        self._profile_busy = False
        self._rgb_busy = False
        self._active_profile = profile_id
        self._saved_profile_active = None
        self._refresh_saved_profiles()
        # Clear cached keymaps/baselines from the previous profile so fresh values load cleanly
        self._keymap_baselines.clear()
        self._keymap_drafts.clear()
        self._custom_last_result = None
        lbl = self._profile_display_label(profile_id)
        now = datetime.now().strftime("%H:%M:%S")
        if hasattr(self, "profile_status_banner"):
            self.profile_status_banner.setText(
                f"✓ Perfil ativo confirmado via 0x90/0x00 às {now}: {lbl}."
            )
            self.profile_status_banner.setProperty("role", "confirm-banner")
            repolish(self.profile_status_banner)
        self._set_status_message(f"Perfil ativo · {lbl}")
        if main_rgb is not None:
            self._rgb_hardware = main_rgb
            self._rgb_saved_baseline = main_rgb
            self._rgb_has_hardware_read = True
            self._apply_setting_to_rgb_widgets(main_rgb)
            summary = format_rgb_summary(main_rgb)
            if main_rgb.effect == CUSTOM_EFFECT_ID:
                self._custom_busy = True
                self._custom_loaded_from_hw = False
                self._set_rgb_banner(
                    f"✓ {lbl} ativo ({summary}). Lendo mapa de 69 teclas via 0x86/0x00...",
                    "confirm-idle",
                )
            else:
                self._set_rgb_banner(f"✓ {lbl} ativo às {now}: {summary}.", "confirm-banner")
            self.ios_status_right.setText(f"RGB · {summary}")
        if self._current_route == "basic":
            self._load_current_keymap_layer()
        self._sync_profile_ui()
        self._sync_rgb_ui_state()

    @Slot(int, str)
    def _on_profile_error(self, epoch: int, message: str) -> None:
        if epoch != self._rgb_epoch:
            return
        self._profile_busy = False
        self._rgb_busy = False
        if hasattr(self, "profile_status_banner"):
            self.profile_status_banner.setText(f"Falha ao alternar perfil (0x10/0x90): {message}")
            self.profile_status_banner.setProperty("role", "confirm-error")
            repolish(self.profile_status_banner)
        self._set_rgb_banner(f"Falha ao alternar perfil: {message}", "confirm-error")
        self._sync_profile_ui()
        self._sync_rgb_ui_state()

    def _sync_profile_ui(self) -> None:
        lbl = self._profile_display_label(self._active_profile)
        self.ios_profile_lbl.setText(lbl)
        self.shadcn_profile_lbl.setText(lbl)
        self.obsidian_profile_lbl.setText(lbl)
        self.ios_profile_button.setToolTip(f"{lbl} · clique para alternar slot a bordo")
        self.shadcn_profile_button.setToolTip(f"{lbl} · clique para alternar slot a bordo")
        self.profile_button.setToolTip(f"{lbl} · clique para alternar slot a bordo")
        if hasattr(self, "ios_breadcrumb"):
            self.ios_breadcrumb.setText(f"M68 HE   /   {lbl}")
        if hasattr(self, "profile_status_banner") and not self._connected:
            self.profile_status_banner.setText("Conecte o M68 HE para consultar ou alternar o perfil a bordo.")
            self.profile_status_banner.setProperty("role", "confirm-idle")
            repolish(self.profile_status_banner)
        for pid, (card, badge, btn) in self._profile_cards.items():
            is_active = self._connected and self._active_profile == pid
            if not self._connected:
                badge.setText("Offline")
                badge.setProperty("role", "badge-offline")
                btn.setText(f"Ativar Configuração a bordo {pid + 1}")
                btn.setEnabled(False)
            elif is_active:
                badge.setText("● Ativo")
                badge.setProperty("role", "badge-connected")
                btn.setText("Perfil ativo no teclado")
                btn.setEnabled(False)
            else:
                badge.setText("Disponível" if pid > 0 else "Padrão")
                badge.setProperty("role", "badge-preview")
                btn.setText(f"Ativar Configuração a bordo {pid + 1}")
                btn.setEnabled(not self._profile_busy)
            card.setProperty("active", is_active)
            repolish(badge)
            repolish(card)

    # ── Reading & Writing Verified Parameters (Non-Blocking) ──
    def read_all_keys(self) -> None:
        if not self._connected:
            return
        self.read_all_btn.setEnabled(False)
        key_ids = [key["id"] for key, _ in self.keyboard.keys]
        self.statusBar().showMessage(f"Lendo teclas do M68 HE em segundo plano (0/{len(key_ids)})...")
        self._req_read_all_keys.emit(key_ids)

    @Slot(int, int, object)
    def _on_key_state_read(self, kid: int, travel: int, rapid: object) -> None:
        self.keyboard.set_key_state(
            kid,
            travel=None if travel < 0 else travel,
            rapid=rapid if isinstance(rapid, RapidTrigger) else None,
        )

    @Slot(int, int)
    def _on_bulk_progress(self, idx: int, total: int) -> None:
        self.statusBar().showMessage(f"Lendo teclas do M68 HE... ({idx}/{total})")

    @Slot(int, int, str)
    def _on_bulk_finished(self, read_ok: int, total: int, err: str) -> None:
        if self._connected:
            self.read_all_btn.setEnabled(True)
        if err:
            self._set_status_message(f"Leitura parcial ({read_ok}/{total}): {err}")
        else:
            self.statusBar().showMessage(f"Leitura concluída: {read_ok} teclas carregadas do M68 HE.")
            if self._rgb_hardware is not None:
                self.ios_status_right.setText(f"RGB confirmado · {format_rgb_summary(self._rgb_hardware)}")
            else:
                self.ios_status_right.setText(f"{read_ok} teclas carregadas do M68 HE")
        if self.selected_keys:
            self._populate_controls_from_cache()

    def _sync_parameters_for_selection(self) -> None:
        if not self._connected or not self.selected_keys:
            self._enable_controls(False)
            if not self._connected:
                self.selection.setText("Antes de configurar, conecte o teclado e selecione uma ou mais teclas.")
            else:
                self.selection.setText("Antes de configurar, selecione alguns botões no mapa acima.")
            self.selection.setProperty("role", "selection-prompt")
            repolish(self.selection)
            self.switch_viz.set_depth(self.travel.value(), active=False)
            return

        need_read = len(self.selected_keys) == 1 or any(
            self.keyboard.key_by_id[kid].state.travel is None
            for kid in self.selected_keys
            if kid in self.keyboard.key_by_id
        )
        if need_read:
            self.read_selected_keys()
        else:
            self._populate_controls_from_cache()

    def on_keys_selected(self, key_ids: list[int]) -> None:
        self.selected_keys = list(key_ids)
        self._refresh_basic_key_inspector()
        self._sync_physical_spotlight()
        if self._current_route == "parameters" or not self._connected or not self.selected_keys:
            self._sync_parameters_for_selection()

    def read_selected_keys(self) -> None:
        if not self._connected or not self.selected_keys:
            return
        self._enable_controls(False)
        self._req_read_keys.emit(list(self.selected_keys))

    @Slot(list, str)
    def _on_keys_read_finished(self, _key_ids: list[int], err: str) -> None:
        if err:
            QMessageBox.warning(self, "Leitura da tecla", err)
            if self._connected and self.selected_keys:
                self._enable_controls(True)
            return
        if self.selected_keys:
            self._populate_controls_from_cache()

    def _populate_controls_from_cache(self) -> None:
        if not self.selected_keys:
            return
        states = [self.keyboard.key_by_id[kid].state for kid in self.selected_keys if kid in self.keyboard.key_by_id]
        travels = {st.travel for st in states if st.travel is not None}
        rapids = {st.rapid for st in states if st.rapid is not None}

        if len(self.selected_keys) == 1:
            kid = self.selected_keys[0]
            btn = self.keyboard.key_by_id[kid]
            self.selection.setText(
                f"Tecla selecionada: {btn.base_label_text}  ·  ID 0x{kid:02X} ({kid})"
            )
        else:
            names = [self.keyboard.key_by_id[kid].base_label_text for kid in self.selected_keys[:8]]
            suffix = f" +{len(self.selected_keys) - 8}" if len(self.selected_keys) > 8 else ""
            mixed_note = "  ·  valores mistos" if len(travels) > 1 or len(rapids) > 1 else ""
            self.selection.setText(
                f"{len(self.selected_keys)} teclas selecionadas ({', '.join(names)}{suffix}){mixed_note}"
            )
        self.selection.setProperty("role", "selection-active")
        repolish(self.selection)

        first = states[0]
        self._syncing_inputs = True
        try:
            t_val = first.travel if first.travel is not None else 200
            self.travel.setValue(t_val / 100.0)
            self.travel_slider.setValue(t_val)
            self.switch_viz.set_depth(t_val / 100.0, active=True)

            rt = first.rapid or RapidTrigger(False, 0, 0)
            self.rapid_enabled.setChecked(rt.enabled)
            separate = rt.enabled and rt.press != rt.release
            self.rapid_separate.setChecked(separate)
            self.release_container.setVisible(separate)
            self.press_lbl.setText("Ao pressionar (acionar)" if separate else "Sensibilidade RT")
            self.rapid_press.setValue(rt.press / 100.0)
            self.rapid_press_slider.setValue(rt.press)
            self.rapid_release.setValue(rt.release / 100.0)
            self.rapid_release_slider.setValue(rt.release)
        finally:
            self._syncing_inputs = False

        self._enable_controls(True)
        self._update_rapid_inputs_enabled()

        if len(travels) == 1:
            only_t = next(iter(travels))
            self.travel_confirm.setText(f"Valor lido do teclado: {only_t / 100:.2f} mm ({len(self.selected_keys)} tecla(s)).")
        else:
            self.travel_confirm.setText("Valores mistos entre as teclas selecionadas; aplicar gravará o mesmo valor em todas.")
        self.travel_confirm.setProperty("role", "confirm-idle")
        repolish(self.travel_confirm)

        if len(rapids) == 1:
            only_rt = next(iter(rapids))
            state_txt = (
                f"Ligado ({only_rt.press / 100:.2f} / {only_rt.release / 100:.2f} mm)"
                if only_rt.enabled else "Desligado"
            )
            self.rapid_confirm.setText(f"Rapid Trigger lido: {state_txt}.")
        else:
            self.rapid_confirm.setText("Rapid Trigger misto entre as teclas selecionadas.")
        self.rapid_confirm.setProperty("role", "confirm-idle")
        repolish(self.rapid_confirm)

    def _enable_controls(self, enabled: bool) -> None:
        for control in (
            self.travel, self.travel_slider, self.read_travel_button, self.save_travel_button,
            self.rapid_enabled, self.rapid_separate, self.read_rapid_button, self.save_rapid_button,
        ):
            control.setEnabled(enabled)
        if not enabled:
            for c in (self.rapid_press, self.rapid_press_slider, self.rapid_release, self.rapid_release_slider):
                c.setEnabled(False)

    def _update_rapid_inputs_enabled(self) -> None:
        rt_on = self.rapid_enabled.isEnabled() and self.rapid_enabled.isChecked()
        self.rapid_separate.setEnabled(rt_on)
        self.rapid_press.setEnabled(rt_on)
        self.rapid_press_slider.setEnabled(rt_on)
        self.rapid_release.setEnabled(rt_on and self.rapid_separate.isChecked())
        self.rapid_release_slider.setEnabled(rt_on and self.rapid_separate.isChecked())

    # ── Synchronized sliders & spinboxes ──
    def _on_travel_spin_changed(self, value: float) -> None:
        if self._syncing_inputs:
            return
        self._syncing_inputs = True
        self.travel_slider.setValue(round(value * 100))
        self.switch_viz.set_depth(value, active=bool(self.selected_keys and self._connected))
        self._syncing_inputs = False

    def _on_travel_slider_changed(self, raw: int) -> None:
        if self._syncing_inputs:
            return
        self._syncing_inputs = True
        self.travel.setValue(raw / 100.0)
        self.switch_viz.set_depth(raw / 100.0, active=bool(self.selected_keys and self._connected))
        self._syncing_inputs = False

    def _on_rapid_toggled(self, checked: bool) -> None:
        if not self._syncing_inputs and checked:
            self._syncing_inputs = True
            if round(self.rapid_press.value() * 100) == 0:
                self.rapid_press.setValue(0.10)
                self.rapid_press_slider.setValue(10)
            if round(self.rapid_release.value() * 100) == 0:
                self.rapid_release.setValue(self.rapid_press.value())
                self.rapid_release_slider.setValue(round(self.rapid_press.value() * 100))
            self._syncing_inputs = False
        self._update_rapid_inputs_enabled()

    def _on_rapid_separate_toggled(self, separate: bool) -> None:
        self.release_container.setVisible(separate)
        self.press_lbl.setText("Ao pressionar (acionar)" if separate else "Sensibilidade RT")
        if not separate and not self._syncing_inputs:
            self._syncing_inputs = True
            self.rapid_release.setValue(self.rapid_press.value())
            self.rapid_release_slider.setValue(self.rapid_press_slider.value())
            self._syncing_inputs = False
        self._update_rapid_inputs_enabled()

    def _on_rapid_press_spin_changed(self, value: float) -> None:
        if self._syncing_inputs:
            return
        self._syncing_inputs = True
        raw = round(value * 100)
        self.rapid_press_slider.setValue(raw)
        if not self.rapid_separate.isChecked():
            self.rapid_release.setValue(value)
            self.rapid_release_slider.setValue(raw)
        self._syncing_inputs = False

    def _on_rapid_press_slider_changed(self, raw: int) -> None:
        if self._syncing_inputs:
            return
        self._syncing_inputs = True
        self.rapid_press.setValue(raw / 100.0)
        if not self.rapid_separate.isChecked():
            self.rapid_release.setValue(raw / 100.0)
            self.rapid_release_slider.setValue(raw)
        self._syncing_inputs = False

    def _on_rapid_release_spin_changed(self, value: float) -> None:
        if self._syncing_inputs:
            return
        self._syncing_inputs = True
        self.rapid_release_slider.setValue(round(value * 100))
        self._syncing_inputs = False

    def _on_rapid_release_slider_changed(self, raw: int) -> None:
        if self._syncing_inputs:
            return
        self._syncing_inputs = True
        self.rapid_release.setValue(raw / 100.0)
        self._syncing_inputs = False

    def save_travel(self) -> None:
        if not self._connected or not self.selected_keys:
            return
        target = round(self.travel.value() * 100)
        self._enable_controls(False)
        self.statusBar().showMessage("Gravando acionamento no M68 HE...")
        self._req_save_travel.emit(list(self.selected_keys), target)

    @Slot(list, int, int, str)
    def _on_travel_saved(self, key_ids: list[int], target: int, confirmed_count: int, err: str) -> None:
        if self._connected and self.selected_keys:
            self._enable_controls(True)
            self._update_rapid_inputs_enabled()
        for kid in key_ids[:confirmed_count]:
            self.keyboard.set_key_state(kid, confirmed=True)
        if err:
            QMessageBox.warning(self, "Aplicar acionamento", err)
            return
        now = datetime.now().strftime("%H:%M:%S")
        self.travel_confirm.setText(
            f"✓ Gravado e confirmado por readback (0x13/0x93): {target / 100:.2f} mm em {confirmed_count} tecla(s) às {now}."
        )
        self.travel_confirm.setProperty("role", "confirm-banner")
        repolish(self.travel_confirm)
        self.statusBar().showMessage(f"Acionamento confirmado: {target / 100:.2f} mm ({confirmed_count} tecla(s)).")

    def save_rapid(self) -> None:
        if not self._connected or not self.selected_keys:
            return
        enabled = self.rapid_enabled.isChecked()
        press = round(self.rapid_press.value() * 100) if enabled else 0
        release = round(self.rapid_release.value() * 100) if (enabled and self.rapid_separate.isChecked()) else press
        setting = RapidTrigger(enabled, press, release)
        self._enable_controls(False)
        self.statusBar().showMessage("Gravando Rapid Trigger no M68 HE...")
        self._req_save_rapid.emit(list(self.selected_keys), setting)

    @Slot(list, object, int, str)
    def _on_rapid_saved(self, key_ids: list[int], setting: RapidTrigger, confirmed_count: int, err: str) -> None:
        if self._connected and self.selected_keys:
            self._enable_controls(True)
            self._update_rapid_inputs_enabled()
        for kid in key_ids[:confirmed_count]:
            self.keyboard.set_key_state(kid, confirmed=True)
        if err:
            QMessageBox.warning(self, "Aplicar Rapid Trigger", err)
            return
        now = datetime.now().strftime("%H:%M:%S")
        desc = f"Ligado ({setting.press / 100:.2f} / {setting.release / 100:.2f} mm)" if setting.enabled else "Desligado"
        self.rapid_confirm.setText(
            f"✓ Gravado e confirmado por readback (0x19/0x99): {desc} em {confirmed_count} tecla(s) às {now}."
        )
        self.rapid_confirm.setProperty("role", "confirm-banner")
        repolish(self.rapid_confirm)
        self.statusBar().showMessage(f"Rapid Trigger confirmado: {desc} ({confirmed_count} tecla(s)).")

    @Slot(str, bytes)
    def _on_report(self, direction: str, report: bytes) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        if direction == "TX":
            self._tx_count += 1
        else:
            self._rx_count += 1
        self.hid_counter.setText(f"TX: {self._tx_count}  ·  RX: {self._rx_count}")
        self.log.appendPlainText(f"{timestamp}  {direction}  {report.hex(' ')}")

    # ── Priority 2: Keymap & Layers Controller (0x83/p, 0x03/p, 0x11/p) ──
    def _current_layer_key(self) -> tuple[int, int]:
        return (self._keymap_layer, self._keymap_system)

    def _current_layer_baseline(self) -> dict[int, int]:
        return self._keymap_baselines.get(self._current_layer_key(), {})

    def _current_layer_draft(self) -> dict[int, int]:
        key = self._current_layer_key()
        if key not in self._keymap_drafts:
            self._keymap_drafts[key] = dict(self._keymap_baselines.get(key, {}))
        return self._keymap_drafts[key]

    def _current_layer_diffs(self) -> dict[int, tuple[int, int]]:
        key = self._current_layer_key()
        base = self._keymap_baselines.get(key)
        draft = self._keymap_drafts.get(key)
        if base is None or draft is None:
            return {}
        return summarize_layer_diff(base, draft)

    def _select_keymap_layer(self, layer: int) -> None:
        if layer == self._keymap_layer:
            return
        self._keymap_layer = layer
        self._sync_basic_layer_ui()
        if self._connected and self._current_layer_key() not in self._keymap_baselines and not self._keymap_busy:
            self._load_current_keymap_layer()

    def _select_keymap_system(self, system: int) -> None:
        if system == self._keymap_system:
            return
        self._keymap_system = system
        self._sync_basic_layer_ui()
        if self._connected and self._current_layer_key() not in self._keymap_baselines and not self._keymap_busy:
            self._load_current_keymap_layer()

    def _load_current_keymap_layer(self) -> None:
        if not self._connected:
            self._prompt_connect_modal(
                "Conecte o teclado M68 HE via USB para ler os mapeamentos reais da camada selecionada."
            )
            return
        if self._keymap_busy:
            return
        key = self._current_layer_key()
        diffs = self._current_layer_diffs()
        if diffs:
            reply = QMessageBox.question(
                self,
                "Alterações não salvas na camada",
                f"Há {len(diffs)} tecla(s) alterada(s) em {layer_ui_label(self._keymap_layer)} "
                f"({system_ui_label(self._keymap_system)}). Deseja descartar e reler do teclado?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            self._keymap_drafts.pop(key, None)
        self._keymap_epoch += 1
        self._keymap_busy = True
        param = layer_protocol_param(self._keymap_layer, self._keymap_system)
        self._set_basic_banner(
            f"Lendo 69 teclas de {layer_ui_label(self._keymap_layer)} ({system_ui_label(self._keymap_system)}, 0x83/{param:02X})...",
            "confirm-idle",
        )
        self._sync_basic_layer_ui()
        self._req_read_keymap.emit(
            self._keymap_epoch,
            self._keymap_layer,
            self._keymap_system,
            list(self.keyboard.key_by_id.keys()),
        )

    @Slot(int, int, int, object)
    def _on_keymap_loaded(self, epoch: int, layer: int, system: int, codes: dict[int, int]) -> None:
        if epoch != self._keymap_epoch:
            return
        self._keymap_busy = False
        key = (layer, system)
        self._keymap_baselines[key] = dict(codes)
        if key not in self._keymap_drafts:
            self._keymap_drafts[key] = dict(codes)
        now = datetime.now().strftime("%H:%M:%S")
        param = layer_protocol_param(layer, system)
        special_count = sum(1 for c in codes.values() if decode_keycode(c).raw_only)
        self._set_basic_banner(
            f"✓ Camada {layer_ui_label(layer)} ({system_ui_label(system)}, 0x83/{param:02X}) lida às {now}: "
            f"{len(codes)} teclas ({special_count} comando(s) especial(is) bruto(s) preservado(s)).",
            "confirm-banner",
        )
        self._sync_basic_layer_ui()

    @Slot(int, int, int, object)
    def _on_keymap_saved(self, epoch: int, layer: int, system: int, confirmed: dict[int, int]) -> None:
        if epoch != self._keymap_epoch:
            return
        self._keymap_busy = False
        key = (layer, system)
        base = self._keymap_baselines.setdefault(key, {})
        draft = self._keymap_drafts.setdefault(key, {})
        base.update(confirmed)
        draft.update(confirmed)
        now = datetime.now().strftime("%H:%M:%S")
        param = layer_protocol_param(layer, system)
        self._set_basic_banner(
            f"✓ Confirmado por readback (0x03/{param:02X} → 0x83/{param:02X}) às {now}: "
            f"{len(confirmed)} tecla(s) persistida(s) em {layer_ui_label(layer)} ({system_ui_label(system)}).",
            "confirm-banner",
        )
        self._sync_basic_layer_ui()

    @Slot(int, int, int, str)
    def _on_keymap_error(self, epoch: int, layer: int, system: int, message: str) -> None:
        if epoch != self._keymap_epoch:
            return
        self._keymap_busy = False
        self._set_basic_banner(
            f"Erro na camada {layer_ui_label(layer)} ({system_ui_label(system)}): {message}",
            "confirm-error",
        )
        self._sync_basic_layer_ui()

    def _set_basic_banner(self, text: str, role: str) -> None:
        self.basic_status_banner.setText(text)
        self.basic_status_banner.setProperty("role", role)
        repolish(self.basic_status_banner)

    def _select_basic_category(self, category: str) -> None:
        self.basic_cat_combo.setCurrentText(category)
        for name, btn in self.basic_cat_buttons.items():
            btn.setProperty("active", name == category)
            repolish(btn)

    def _rebuild_basic_catalog_grid(self) -> None:
        cat = self.basic_cat_combo.currentText() if hasattr(self, "basic_cat_combo") else "Chave completa"
        for name, btn in getattr(self, "basic_cat_buttons", {}).items():
            btn.setProperty("active", name == cat)
            repolish(btn)
        query = self.basic_search_input.text() if hasattr(self, "basic_search_input") else ""

        use_visual_kb = cat in ("Chave completa", "Chave básica")
        if hasattr(self, "basic_visual_keyboard"):
            self.basic_visual_keyboard.setVisible(use_visual_kb)
            self._basic_cat_scroll.setVisible(not use_visual_kb)
            if use_visual_kb:
                self.basic_visual_keyboard.set_search_filter(query)
                return

        items = catalog_for_category(cat, query)
        while self._basic_grid.count():
            child = self._basic_grid.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
        cols = 6
        for idx, entry in enumerate(items[:140]):
            tile = KeycapPaletteTile(
                entry.keycode,
                entry.label,
                entry.short_label,
                tooltip=f"{entry.label}\nCódigo: 0x{entry.keycode:08X} · {entry.category}\n{entry.description}\nClique ou arraste até uma tecla física.",
            )
            tile.keycode_activated.connect(self._on_basic_palette_clicked)
            self._basic_grid.addWidget(tile, idx // cols, idx % cols)
        if not items:
            empty = QLabel("Nenhuma função encontrada para o filtro informado.")
            empty.setProperty("role", "muted")
            self._basic_grid.addWidget(empty, 0, 0)

    def _on_basic_palette_clicked(self, keycode: int) -> None:
        if not self.selected_keys:
            self._set_basic_banner(
                "Selecione primeiro uma ou mais teclas no mapa superior (ou arraste o botão diretamente sobre uma tecla).",
                "confirm-warn",
            )
            return
        self._assign_keycode_to_keys(self.selected_keys, keycode)

    def _on_basic_keycode_dropped(self, key_id: int, keycode: int) -> None:
        if self._current_route != "basic":
            self.show_page("basic", animate=False)
        self.selected_keys = [key_id]
        self._assign_keycode_to_keys([key_id], keycode)

    def _assign_rapid_fire_to_selected(self) -> None:
        if not self.selected_keys:
            self._set_basic_banner("Selecione primeiro uma tecla física para atribuir Rapid Fire (0x10).", "confirm-warn")
            return
        code = encode_rapid_fire_keycode(
            self.rf_hid_spin.value(),
            self.rf_count_spin.value(),
            self.rf_interval_spin.value(),
        )
        self._assign_keycode_to_keys(self.selected_keys, code)

    def _assign_keycode_to_keys(self, key_ids: list[int], keycode: int) -> None:
        draft = self._current_layer_draft()
        for kid in key_ids:
            draft[kid] = int(keycode) & 0xFFFFFFFF
        decoded = decode_keycode(keycode)
        diffs = self._current_layer_diffs()
        self._set_basic_banner(
            f"Rascunho atualizado: {len(key_ids)} tecla(s) → {decoded.label} ({decoded.hex_code}). "
            f"{len(diffs)} alteração(ões) pendente(s) em {layer_ui_label(self._keymap_layer)} — clique em 'Aplicar à camada (0x03)'.",
            "confirm-idle",
        )
        self._sync_basic_layer_ui()

    def _restore_selected_basic_keys(self) -> None:
        base = self._current_layer_baseline()
        draft = self._current_layer_draft()
        if not self.selected_keys or not base:
            return
        for kid in self.selected_keys:
            if kid in base:
                draft[kid] = base[kid]
        self._set_basic_banner("Tecla(s) selecionada(s) restaurada(s) para o último valor lido do teclado.", "confirm-idle")
        self._sync_basic_layer_ui()

    def _cancel_basic_layer_changes(self) -> None:
        key = self._current_layer_key()
        if key in self._keymap_baselines:
            self._keymap_drafts[key] = dict(self._keymap_baselines[key])
        else:
            self._keymap_drafts.pop(key, None)
        self._set_basic_banner("Alterações locais descartadas nesta camada.", "confirm-idle")
        self._sync_basic_layer_ui()

    def _apply_basic_layer_changes(self) -> None:
        if not self._connected:
            self._prompt_connect_modal(
                "Conecte o teclado M68 HE via USB para gravar as alterações da camada no dispositivo."
            )
            return
        if self._keymap_busy:
            return
        diffs = self._current_layer_diffs()
        if not diffs:
            return
        to_write = {kid: new_code for kid, (_old, new_code) in diffs.items()}
        self._keymap_epoch += 1
        self._keymap_busy = True
        param = layer_protocol_param(self._keymap_layer, self._keymap_system)
        self._set_basic_banner(
            f"Gravando {len(to_write)} tecla(s) via 0x03/{param:02X} e verificando readback 0x83/{param:02X}...",
            "confirm-idle",
        )
        self._sync_basic_layer_ui()
        self._req_write_keymap.emit(self._keymap_epoch, self._keymap_layer, self._keymap_system, to_write)

    def _reset_current_keymap_layer(self) -> None:
        if not self._connected:
            self._prompt_connect_modal(
                "Conecte o teclado M68 HE via USB para redefinir a camada selecionada no hardware."
            )
            return
        if self._keymap_busy:
            return
        layer_lbl = layer_ui_label(self._keymap_layer)
        sys_lbl = system_ui_label(self._keymap_system)
        param = layer_protocol_param(self._keymap_layer, self._keymap_system)
        reply = QMessageBox.warning(
            self,
            f"Redefinir {layer_lbl} ({sys_lbl})",
            f"Isso enviará o comando 0x11/{param:02X} [01] para redefinir TODOS os mapeamentos de "
            f"{layer_lbl} ({sys_lbl}) no M68 HE.\n\n"
            "Um backup JSON local será salvo automaticamente antes da operação. Continuar?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        # Save automatic local JSON backup before calling 0x11/p [01]
        base = self._current_layer_baseline()
        if base:
            from pathlib import Path
            import os
            cfg_dir = (
                Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "M68HE-Control"
                if sys.platform == "win32"
                else Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "m68he-control"
            )
            cfg_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d-%H%M%S")
            bkp = cfg_dir / f"keymap-backup-layer{self._keymap_layer}-sys{self._keymap_system}-{ts}.json"
            bkp.write_text(
                json.dumps({str(k): f"{v:08X}" for k, v in base.items()}, indent=2),
                encoding="utf-8",
            )
        self._keymap_epoch += 1
        self._keymap_busy = True
        self._keymap_drafts.pop(self._current_layer_key(), None)
        self._set_basic_banner(f"Redefinindo {layer_lbl} ({sys_lbl}) via 0x11/{param:02X} [01]...", "confirm-idle")
        self._sync_basic_layer_ui()
        self._req_reset_keymap.emit(
            self._keymap_epoch,
            self._keymap_layer,
            self._keymap_system,
            list(self.keyboard.key_by_id.keys()),
        )

    def _toggle_keymap_test_mode(self) -> None:
        self._keymap_test_active = not self._keymap_test_active
        self.layer_test_btn.setProperty("active", self._keymap_test_active)
        repolish(self.layer_test_btn)
        self.basic_test_output.setVisible(self._keymap_test_active)
        if self._keymap_test_active:
            self.basic_test_output.setText("Teste de tecla ATIVO: pressione qualquer tecla no teclado físico para confirmar a saída.")

    def _refresh_basic_key_inspector(self) -> None:
        if not hasattr(self, "basic_key_id_lbl"):
            return
        if not self.selected_keys:
            self.basic_key_id_lbl.setText("Tecla: nenhuma selecionada")
            self.basic_key_code_lbl.setText("Código: —")
            self.basic_key_func_lbl.setText("Função: selecione uma tecla no mapa acima")
            if hasattr(self, "basic_visual_keyboard"):
                self.basic_visual_keyboard.set_active_keycode(None)
            return
        kid = self.selected_keys[0]
        base_lbl = self.keyboard.key_by_id[kid].base_label_text if kid in self.keyboard.key_by_id else f"ID {kid}"
        extra = f" (+{len(self.selected_keys) - 1})" if len(self.selected_keys) > 1 else ""
        self.basic_key_id_lbl.setText(f"Tecla física: {base_lbl} (ID {kid}){extra}")
        draft = self._current_layer_draft()
        if kid in draft:
            code = draft[kid]
            dec = decode_keycode(code)
            self.basic_key_code_lbl.setText(dec.hex_code)
            raw_tag = " [bruto preservado]" if dec.raw_only else ""
            self.basic_key_func_lbl.setText(f"Função: {dec.label} · {dec.category}{raw_tag}")
            if hasattr(self, "basic_visual_keyboard"):
                self.basic_visual_keyboard.set_active_keycode(code)
        else:
            self.basic_key_code_lbl.setText("Não lido")
            self.basic_key_func_lbl.setText("Clique em 'Ler camada (0x83)' para consultar o código atual.")
            if hasattr(self, "basic_visual_keyboard"):
                self.basic_visual_keyboard.set_active_keycode(None)

    def _sync_basic_layer_ui(self) -> None:
        for ly, btn in self.layer_buttons.items():
            btn.setProperty("active", ly == self._keymap_layer)
            repolish(btn)
        for sys_id, sbtn in self.layer_sys_buttons.items():
            sbtn.setProperty("active", sys_id == self._keymap_system)
            repolish(sbtn)

        param = layer_protocol_param(self._keymap_layer, self._keymap_system)
        ly_lbl = layer_ui_label(self._keymap_layer)
        sys_lbl = system_ui_label(self._keymap_system)
        diffs = self._current_layer_diffs()
        dirty_tag = f" · {len(diffs)} pend." if diffs else ""
        self.layer_active_note.setText(f"Editando: {ly_lbl} ({sys_lbl}){dirty_tag}")
        self.basic_layer_pill.setText(f"Editando: {ly_lbl} · {sys_lbl} (0x{param:02X}){dirty_tag}")
        self.layer_reset_btn.setEnabled(self._connected and not self._keymap_busy)
        self.basic_read_btn.setEnabled(self._connected and not self._keymap_busy)
        self.basic_apply_btn.setEnabled(self._connected and not self._keymap_busy and bool(diffs))
        self.basic_cancel_btn.setEnabled(bool(diffs))
        self.basic_restore_key_btn.setEnabled(bool(self.selected_keys) and bool(self._current_layer_baseline()))

        if self._current_route == "basic":
            draft = self._current_layer_draft()
            if draft:
                legends: dict[int, str] = {}
                tooltips: dict[int, str] = {}
                for kid, code in draft.items():
                    dec = decode_keycode(code)
                    legends[kid] = dec.short_label
                    tooltips[kid] = f"Camada {ly_lbl} ({sys_lbl}): {dec.label} ({dec.hex_code})"
                self.keyboard.set_layer_legends(legends, dirty_ids=set(diffs.keys()), tooltips=tooltips)
            else:
                self.keyboard.set_layer_legends(None)
        self._refresh_basic_key_inspector()

    # ── Priority 3: Mural Real-Time Streaming & Media Controller ──
    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._input_filter_installed:
            self._set_input_filters(True)
        if not self._startup_pending and not self._welcome_restore_scheduled:
            self._welcome_restore_scheduled = True
            QTimer.singleShot(0, self._restore_welcome_web)

    def _restore_welcome_web(self) -> None:
        if self._startup_pending or QApplication.platformName().lower() in {"minimal", "offscreen"}:
            return
        from .web_background import default_welcome_scene, read_welcome_scene
        scene = read_welcome_scene() or default_welcome_scene()
        try:
            self._apply_web_background('welcome', scene['kind'], scene['value'], scene.get('base', ''), persist=False)
        except (ImportError, ValueError):
            pass  # The original background remains available when WebEngine is missing.

    def _restore_default_background(self) -> None:
        from .web_background import default_welcome_scene, scene_config_path
        try:
            scene_config_path().unlink(missing_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, 'Fundo web', f'Não foi possível salvar a preferência: {exc}')
            return
        scene = default_welcome_scene()
        self._apply_web_background('welcome', scene['kind'], scene['value'], scene['base'], persist=False)

    def _open_web_background(self) -> None:
        try:
            from .web_background import WebBackgroundDialog, read_welcome_scene
            if self._web_dialog is None:
                self._web_dialog = WebBackgroundDialog(self)
                self._web_dialog.applied.connect(self._apply_web_background)
                self._web_dialog.closed.connect(self._web_preview_closed)
                scene = read_welcome_scene()
                if scene:
                    self._web_dialog.kind.setCurrentIndex(self._web_dialog.kind.findData(scene['kind']))
                    self._web_dialog.editor.setPlainText(scene['value'])
                    self._web_dialog.base = scene.get('base', '')
            self._web_dialog.show()
            self._web_dialog.raise_()
            self._web_dialog.activateWindow()
        except ImportError:
            QMessageBox.warning(self, 'Fundo web', 'Qt WebEngine não está instalado. Instale a opção web do projeto: pip install ".[web]".')

    def _apply_web_background(self, target: str, kind: str, value: str, base: str, *, persist: bool = True) -> None:
        from .web_background import create_view, load_scene, save_welcome_scene
        if target == 'welcome':
            if persist:
                try:
                    save_welcome_scene(kind, value, base)
                except (OSError, ValueError) as exc:
                    QMessageBox.warning(self, 'Fundo web', f'Não foi possível salvar o fundo: {exc}')
                    return
            if self._welcome_web is None:
                self._welcome_web = create_view(self.welcome_background)
                self._welcome_web.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                self.welcome_background.addWidget(self._welcome_web)
                self._welcome_web.loadFinished.connect(self._welcome_web_loaded)
                self._welcome_web.page().renderProcessTerminated.connect(self._welcome_renderer_terminated)
            self._welcome_web_ready = False
            load_scene(self._welcome_web, kind, value, base)
        elif target == 'mural':
            self._web_last_frame = None
            self._web_last_capture = 0.0
            self._mural_source.set_screen_provider(self._grab_web_pil)
            self._mural_source.load_web()
            self._mural_mark_active_card(None)
            self._mural_source_title = 'Prévia web'
            self.mural_status_banner.setText('Fonte web selecionada. Mantenha a janela de prévia aberta.')
            self._enter_workbench('mural', animate=False)

    def _welcome_web_loaded(self, ok: bool) -> None:
        if ok:
            self._welcome_web_ready = True
            self.welcome_background.setCurrentWidget(self._welcome_web)
            self._set_wave_card_hover(self.welcome_card.underMouse())
            self._web_pointer_position = None
            if self._is_boot_active():
                self._web_pointer_timer.start()
            else:
                self._welcome_web.page().runJavaScript('window.setWaveMeshActive?.(false);')
        else:
            self.welcome_background.setCurrentWidget(self.welcome_fluid)
            QMessageBox.warning(self, 'Fundo web', 'Não foi possível carregar o fundo. O fundo padrão foi restaurado.')

    def _welcome_renderer_terminated(self, status: object, exit_code: int) -> None:
        self._welcome_web_ready = False
        self._web_pointer_timer.stop()
        self.welcome_background.setCurrentWidget(self.welcome_fluid)
        print(f"Fundo web interrompido ({status}, código {exit_code}); usando fundo nativo.", file=sys.stderr)

    def _set_wave_card_hover(self, hovered: bool) -> None:
        if self._welcome_web is not None:
            self._welcome_web.page().runJavaScript(
                'window.setWaveMeshHover?.(' + ('true' if hovered else 'false') + ');'
            )

    def _forward_welcome_mouse(self) -> None:
        if (self._welcome_web is None or not self._is_boot_active()
                or self.welcome_background.currentWidget() is not self._welcome_web
                or not self.isActiveWindow()):
            self._web_pointer_position = None
            return
        pos = self._welcome_web.mapFromGlobal(QCursor.pos())
        if not self._welcome_web.rect().contains(pos):
            self._web_pointer_position = None
            return
        xy = (pos.x(), pos.y())
        if xy != self._web_pointer_position:
            from .web_background import forward_mouse_position
            self._web_pointer_position = xy
            forward_mouse_position(self._welcome_web, *xy)

    def _grab_web_pil(self):
        from PIL import Image as PilImage
        if self._web_dialog is None or not self._web_dialog.isVisible():
            return None
        now = time.monotonic()
        if now - self._web_last_capture < 1.0 / self._web_dialog.capture_fps.value():
            return self._web_last_frame
        self._web_last_capture = now
        pixmap = self._web_dialog.preview.grab()
        if pixmap.isNull():
            return None
        image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB888)
        raw = bytes(image.constBits())
        self._web_last_frame = PilImage.frombytes('RGB', (image.width(), image.height()), raw, 'raw', 'RGB', image.bytesPerLine())
        return self._web_last_frame

    def _web_preview_closed(self) -> None:
        if self._mural_source.kind == 'web':
            self._mural_source.load_preset('aurora')
            self._mural_source_title = 'Aurora'
            self.mural_status_banner.setText('Prévia web fechada; Mural voltou ao efeito Aurora.')

    def _mural_mark_active_card(self, selected: QPushButton | None) -> None:
        for btn in self.mural_cards:
            btn.setProperty("active", btn is selected)
            repolish(btn)

    def _mural_select_preset(self, preset_id: str, label: str, btn: QPushButton | None) -> None:
        self._mural_source.load_preset(preset_id)
        self._mural_mark_active_card(btn)
        self._mural_source_title = label
        self._tick_mural_frame()

    def _mural_import_media(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Escolher imagem, GIF ou vídeo local para o Mural",
            "",
            "Mídia suportada (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.mp4 *.webm *.mkv *.mov *.avi);;Todos (*)",
        )
        if not path:
            return
        try:
            kind = self._mural_source.load_file(path)
        except Exception as exc:
            QMessageBox.warning(self, "Importar mídia Mural", str(exc))
            return
        from pathlib import Path
        self._mural_mark_active_card(None)
        self._mural_source_title = f"{Path(path).name} ({kind.upper()})"
        self.mural_status_banner.setText(f"Fonte local carregada: {Path(path).name} ({kind.upper()}). Nenhuma mídia foi enviada para nuvem.")
        self._tick_mural_frame()

    def _grab_screen_pil(self):
        from PIL import Image as PilImage
        screens = QApplication.screens()
        if not screens:
            return None
        idx = min(self._mural_screen_index, len(screens) - 1)
        pm = screens[idx].grabWindow(0)
        if pm.isNull():
            return None
        qimg = pm.toImage().convertToFormat(QImage.Format.Format_RGB888)
        w, h = qimg.width(), qimg.height()
        bpl = qimg.bytesPerLine()
        raw = bytes(qimg.constBits())
        if bpl == w * 3:
            return PilImage.frombytes("RGB", (w, h), raw)
        # Strip row stride padding
        rows = b"".join(raw[y * bpl : y * bpl + w * 3] for y in range(h))
        return PilImage.frombytes("RGB", (w, h), rows)

    def _mural_select_screen_capture(self) -> None:
        screens = QApplication.screens()
        names = [f"Tela {i + 1}: {s.name()} ({s.size().width()}×{s.size().height()})" for i, s in enumerate(screens)]
        if not names:
            QMessageBox.warning(self, "Captura de tela", "Nenhuma tela disponível para captura.")
            return
        extra_note = ""
        if sys.platform.startswith("linux") and check_wayland_portal_available():
            extra_note = "\n(Sessão Wayland detectada: portal xdg-desktop-portal ScreenCast disponível.)"
        choice, ok = QInputDialog.getItem(
            self,
            "Permissão de captura de tela — Mural",
            f"Escolha a tela para amostrar cores em tempo real:{extra_note}",
            names,
            0,
            False,
        )
        if not ok:
            self._mural_screen_permission_denied = True
            self.mural_status_banner.setText(
                "Captura de tela cancelada pelo usuário. Galeria local, presets e arquivos continuam disponíveis."
            )
            return
        self._mural_screen_index = names.index(choice)
        self._mural_source.set_screen_provider(self._grab_screen_pil)
        self._mural_source.load_screen()
        self._mural_mark_active_card(None)
        self._mural_source_title = f"Tela {self._mural_screen_index + 1}"
        test_frame = self._grab_screen_pil()
        if test_frame is None:
            self.mural_status_banner.setText(
                "Captura de tela bloqueada pela permissão do compositor/Wayland; galeria local e arquivos permanecem utilizáveis."
            )
            self._mural_source.load_preset("aurora")
            return
        self.mural_status_banner.setText(f"Captura de tela ativa ({choice}).")
        self._tick_mural_frame()

    def _mural_select_fluid(self) -> None:
        self._mural_source.load_fluid()
        self._mural_mark_active_card(None)
        self._mural_source_title = "Gradiente fluido (preto e cinza)"
        self.mural_status_banner.setText(
            "Fonte 'Gradiente fluido' ativa: o mesmo fundo preto e cinza alimenta tela inicial e teclado."
        )
        self._tick_mural_frame()

    def _open_mural_with_fluid_source(self) -> None:
        self._mural_select_fluid()
        self._enter_workbench("mural", connect_if_available=True)

    def _on_mural_crop_changed(self, crop: MuralCrop) -> None:
        self._mural_crop = crop.clamped()
        self.mural_ctx_crop.setText(
            f"Recorte: X={int(crop.x * 100)}% Y={int(crop.y * 100)}% · "
            f"{int(crop.w * 100)}%×{int(crop.h * 100)}% · {crop.rotation_deg}°"
        )

    def _mural_rotate_90(self) -> None:
        c = self._mural_crop
        self.mural_canvas.set_crop(
            MuralCrop(c.x, c.y, c.w, c.h, (c.rotation_deg + 90) % 360),
            emit=True,
        )

    def _mural_crop_fit(self) -> None:
        self.mural_canvas.set_crop(MuralCrop(0.08, 0.12, 0.84, 0.76, self._mural_crop.rotation_deg), emit=True)

    def _mural_crop_fill(self) -> None:
        self.mural_canvas.set_crop(MuralCrop(0.0, 0.0, 1.0, 1.0, self._mural_crop.rotation_deg), emit=True)

    def _mural_zoom(self, factor: float) -> None:
        c = self._mural_crop
        cx, cy = c.x + c.w * 0.5, c.y + c.h * 0.5
        nw = max(0.18, min(1.0, c.w * factor))
        nh = max(0.18, min(1.0, c.h * factor))
        self.mural_canvas.set_crop(
            MuralCrop(max(0.0, min(1.0 - nw, cx - nw * 0.5)), max(0.0, min(1.0 - nh, cy - nh * 0.5)), nw, nh, c.rotation_deg),
            emit=True,
        )

    def _on_mural_brightness_changed(self, value: int) -> None:
        self._mural_settings.brightness = max(0.1, min(1.0, value / 100.0))

    def _on_mural_boost_toggled(self, checked: bool) -> None:
        self._mural_settings.color_boost = bool(checked)

    def _mural_save_current_setup(self) -> None:
        if self._mural_source.kind == 'web':
            QMessageBox.information(self, 'Salvar setup', 'O conteúdo web não é salvo no setup. Salve o HTML ou JavaScript em um arquivo para reutilizá-lo.')
            return
        name, ok = QInputDialog.getText(self, "Salvar setup local do Mural", "Nome do setup:")
        if not ok or not name.strip():
            return
        setup = MuralSetup(
            name=name.strip(),
            source_kind=self._mural_source.kind,
            source_value=self._mural_source.value,
            crop=self._mural_crop.clamped(),
            brightness=self._mural_settings.brightness,
            color_boost=self._mural_settings.color_boost,
        )
        self._mural_setups = [s for s in self._mural_setups if s.name != setup.name]
        self._mural_setups.insert(0, setup)
        save_mural_setups(self._mural_setups)
        self._refresh_mural_setups_list()

    def _mural_load_setup(self, setup: MuralSetup) -> None:
        if setup.source_kind == "preset":
            self._mural_source.load_preset(setup.source_value)
        elif setup.source_kind == "fluid":
            self._mural_source.load_fluid()
        elif setup.source_kind == "screen":
            self._mural_select_screen_capture()
        else:
            try:
                self._mural_source.load_file(setup.source_value)
            except Exception as exc:
                QMessageBox.warning(self, "Abrir setup", str(exc))
                return
        self._mural_settings.brightness = setup.brightness
        self._mural_settings.color_boost = setup.color_boost
        self.mural_brightness_slider.setValue(int(round(setup.brightness * 100)))
        self.mural_boost_toggle.setChecked(setup.color_boost)
        self.mural_canvas.set_crop(setup.crop, emit=True)
        self._mural_source_title = setup.name
        self._tick_mural_frame()

    def _refresh_mural_setups_list(self) -> None:
        while self.mural_setups_box.count():
            ch = self.mural_setups_box.takeAt(0)
            if ch.widget() is not None:
                ch.widget().deleteLater()
        if not self._mural_setups:
            lbl = QLabel("Nenhum setup salvo ainda.")
            lbl.setProperty("role", "muted")
            self.mural_setups_box.addWidget(lbl)
            return
        for setup in self._mural_setups[:6]:
            btn = QPushButton(f"{setup.name} ({setup.source_kind})")
            btn.setProperty("role", "quick-btn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, st=setup: self._mural_load_setup(st))
            self.mural_setups_box.addWidget(btn)

    def _toggle_mural_streaming(self) -> None:
        if self._mural_streaming:
            self._stop_mural_streaming()
            return
        if not self._connected:
            self._prompt_connect_modal(
                "Conecte o teclado M68 HE via USB para iniciar o streaming de LEDs do Mural em tempo real."
            )
            return
        self._mural_gen += 1
        self._mural_stats = MuralStats(strategy=self._mural_strategy)
        self._mural_fps_frames = 0
        self._mural_fps_t0 = time.monotonic()
        self._mural_streaming = True
        self.mural_stream_btn.setText("Parar streaming")
        if not self._mural_timer.isActive():
            self._mural_timer.start()
        self._req_start_mural.emit(self._mural_gen)

    def _stop_mural_streaming(self) -> None:
        if not self._mural_streaming:
            return
        gen = self._mural_gen
        self._mural_streaming = False
        self.mural_stream_btn.setText("Iniciar no teclado")
        self._req_stop_mural.emit(gen)
        if self._current_route != "mural":
            self._mural_timer.stop()

    @Slot(bool, str)
    def _on_mural_state_changed(self, active: bool, message: str) -> None:
        self._mural_streaming = active
        self.mural_stream_btn.setText("Parar streaming" if active else "Iniciar no teclado")
        self.mural_status_banner.setText(message)
        self.mural_status_banner.setProperty("role", "confirm-banner" if active else "confirm-idle")
        repolish(self.mural_status_banner)

    @Slot(int, int, int)
    def _on_mural_frame_sent(self, gen: int, hid_frames: int, dropped_delta: int) -> None:
        if gen != self._mural_gen:
            return
        self._mural_stats.frames_dropped += dropped_delta
        if hid_frames > 0:
            self._mural_stats.frames_sent += 1
            self._mural_stats.last_hid_frames = hid_frames
        else:
            self._mural_stats.frames_skipped_unchanged += 1

    def _tick_mural_frame(self) -> None:
        frame = self._mural_source.current_frame()
        if frame is None:
            return
        if not self._mural_key_rects or len(self._mural_key_rects) != len(self.keyboard.keys):
            self._mural_key_rects = normalize_layout_rects([k for k, _ in self.keyboard.keys])
        key_colors = sample_image_for_keys(frame, self._mural_key_rects, self._mural_crop, self._mural_settings)
        self._mural_last_key_colors = key_colors
        self._mural_stats.frames_sampled += 1
        self._mural_fps_frames += 1
        now = time.monotonic()
        elapsed = now - self._mural_fps_t0
        if elapsed >= 0.5:
            self._mural_stats.fps = self._mural_fps_frames / elapsed
            self._mural_fps_frames = 0
            self._mural_fps_t0 = now

        title = getattr(self, "_mural_source_title", self._mural_source.value)
        if self._current_route == "mural":
            self.mural_canvas.set_frame_and_colors(frame, key_colors, source_label=title)
            if self._theme.mural_uses_top_keyboard:
                self.keyboard.set_live_rgb_map(key_colors)
            self.mural_diag_label.setText(
                f"Estratégia: {self._mural_stats.strategy.value} · "
                f"FPS: {self._mural_stats.fps:.1f} · "
                f"Enviados: {self._mural_stats.frames_sent} ({self._mural_stats.last_hid_frames} pkt/frame) · "
                f"Ignorados: {self._mural_stats.frames_skipped_unchanged} · "
                f"Descartados: {self._mural_stats.frames_dropped}"
            )

        if self._mural_streaming and self._connected:
            self._worker.submit_mural_frame(
                self._mural_gen,
                key_colors,
                keepalive_s=self._mural_settings.keepalive_seconds,
            )

    # ── Welcome background controls ──
    def _toggle_fluid_reduced_motion(self) -> None:
        nxt = not self.welcome_fluid.is_reduced_motion()
        self.welcome_fluid.set_reduced_motion(nxt)
        self.profile_editor.set_reduced_motion(nxt)
        for conn_btn in (self.device_button, self.ios_device_button, self.shadcn_device_button):
            conn_btn.set_reduced_motion(nxt)
        self._sync_profile_background(self._profile_background_config)

    def _toggle_fluid_enabled(self) -> None:
        nxt = not self.welcome_fluid.is_fluid_enabled()
        self.welcome_fluid.set_enabled(nxt)

    def _open_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._tray_menu.popup(QCursor.pos())
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._open_from_tray()

    def _quit_from_tray(self):
        self._quitting = True
        if self.close():
            QApplication.instance().quit()
        else:
            self._quitting = False
            self._open_from_tray()

    def _activate_profile_shortcut(self, identity):
        if self._saved_profile_pending is not None or self._profile_busy:
            return
        if not self._connected:
            self._tray.showMessage('M68 HE Control', 'Conecte o teclado para ativar o perfil.')
            return
        if not self.profile_editor.can_leave():
            self._tray.showMessage('M68 HE Control', 'Salve ou descarte as alterações do perfil antes de usar o atalho.')
            return
        self._apply_saved_profile(identity)

    def closeEvent(self, event) -> None:
        if not getattr(self, '_quitting', False) and hasattr(self, '_tray') and QSystemTrayIcon.isSystemTrayAvailable():
            self.hide()
            event.ignore()
            return
        if self._saved_profile_pending is not None:
            event.ignore()
            return
        if hasattr(self, "profile_editor") and not self.profile_editor.can_leave():
            self.show_page("profiles")
            event.ignore()
            return
        if self._input_filter_installed:
            self._set_input_filters(False)
        self.keyboard.release_all_physical_keys()
        self._startup_pending = False
        if self._preparation is not None:
            self._preparation.cancel()
        if hasattr(self, '_global_shortcuts'):
            self._global_shortcuts.close()
            self._tray_loading.stop()
            self._tray.hide()
        self.scan_timer.stop()
        self._input_layout_timer.stop()
        self._web_pointer_timer.stop()
        self._mural_timer.stop()
        self._mural_source.close_video()
        self.keyboard.set_rgb_preview_mode(False)
        if self._hid_thread.isRunning():
            QMetaObject.invokeMethod(
                self._worker,
                "shutdown",
                Qt.ConnectionType.BlockingQueuedConnection,
            )
            self._hid_thread.quit()
            self._hid_thread.wait(2000)
        super().closeEvent(event)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--connect", action="store_true")
    parser.add_argument("--page", default=None)
    parser.add_argument("--theme", default=None)
    parser.add_argument("--prepare-dependencies", metavar="PROJECT_ROOT", default=None)
    known, qt_args = parser.parse_known_args(sys.argv[1:] if argv is None else argv)

    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("M68 HE Control")
    app.setDesktopFileName("m68he-control")
    icon = load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    window = MainWindow(initial_theme_id=known.theme)
    if known.prepare_dependencies:
        window.begin_dependency_preparation(known.prepare_dependencies, route=known.page, connect=known.connect)
    elif known.page and known.page in window.pages:
        window._enter_workbench(known.page, animate=False)
    from .startup import StartupTransition
    window._startup_transition = StartupTransition(window)
    window._startup_transition.start()
    if known.connect and not known.prepare_dependencies:
        QTimer.singleShot(120, window.toggle_connection)
    raise SystemExit(app.exec())


if __name__ == "__main__":
    main()
