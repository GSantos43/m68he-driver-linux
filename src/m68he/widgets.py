"""Qt widgets for the welcome gradient, Mural overlay, and keyboard picker."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import math
import time

from PIL import Image
from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QMimeData,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDrag,
    QFont,
    QImage,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTabBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .mural import KeyRect, MuralCrop
from .themes import OBSIDIAN_THEME, TOKENS, ThemeSpec, motion_duration, prefers_reduced_motion, rgba_css

MIME_KEYCODE = "application/x-m68he-keycode"


class FluidBackgroundWidget(QWidget):
    """Low-cost, monochrome fluid-style background for the welcome screen.

    The previous Stable Fluids solver was attractive but expensive: every frame
    performed several CPU simulation passes before painting the screen.  This
    widget keeps the same public API for the Mural source, but renders only a
    few slowly moving black/grey gradients.
    """

    frame_updated = Signal()

    def __init__(
        self,
        *,
        fps: int = 24,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._fps = max(8, min(24, int(fps)))
        self._enabled = True
        self._reduced_motion = False
        self._last_tick = time.monotonic()
        self._phase = 0.0
        self._fps_frames = 0
        self._fps_t0 = time.monotonic()
        self._measured_fps = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(int(1000 / self._fps))
        self._timer.timeout.connect(self._on_tick)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if self._enabled and self.isVisible():
            self._last_tick = time.monotonic()
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def set_reduced_motion(self, reduced: bool) -> None:
        self._reduced_motion = bool(reduced)
        self._timer.setInterval(240 if self._reduced_motion else int(1000 / self._fps))
        self.update()

    def is_fluid_enabled(self) -> bool:
        return self._enabled


    def is_reduced_motion(self) -> bool:
        return self._reduced_motion

    def export_pil_image(self) -> Image.Image:
        """Return the same animated monochrome gradient for Mural's fluid source."""
        width, height = 72, 42
        phase = self._phase if self._enabled else 0.0
        data = bytearray(width * height * 3)
        for y in range(height):
            for x in range(width):
                nx = x / (width - 1)
                ny = y / (height - 1)
                glow_a = math.exp(-(((nx - (0.22 + math.sin(phase) * 0.10)) / 0.48) ** 2
                                    + ((ny - (0.72 + math.cos(phase * 0.7) * 0.08)) / 0.42) ** 2))
                glow_b = math.exp(-(((nx - (0.80 + math.cos(phase * 0.8) * 0.09)) / 0.44) ** 2
                                    + ((ny - (0.22 + math.sin(phase * 0.6) * 0.07)) / 0.36) ** 2))
                shade = min(58, round(7 + 28 * glow_a + 23 * glow_b))
                offset = (y * width + x) * 3
                data[offset:offset + 3] = bytes((shade, shade, shade))
        return Image.frombytes("RGB", (width, height), bytes(data))

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if self._enabled:
            self._last_tick = time.monotonic()
            self._timer.start()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        super().hideEvent(event)
        self._timer.stop()

    @property
    def measured_fps(self) -> float:
        return self._measured_fps

    def _on_tick(self) -> None:
        now = time.monotonic()
        dt = min(0.05, max(0.01, now - self._last_tick))
        self._last_tick = now
        if not self._reduced_motion:
            self._phase = (self._phase + dt * 0.32) % math.tau
        self._fps_frames += 1
        elapsed = now - self._fps_t0
        if elapsed >= 0.5:
            self._measured_fps = self._fps_frames / elapsed
            self._fps_frames = 0
            self._fps_t0 = now
        self.update()
        self.frame_updated.emit()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        rect = self.rect()
        painter.fillRect(rect, QColor("#050505"))
        if self._enabled and not rect.isEmpty():
            phase = self._phase
            fields = (
                (0.22 + math.sin(phase) * 0.10, 0.72 + math.cos(phase * 0.7) * 0.08, 0.58, QColor(76, 76, 76, 112)),
                (0.80 + math.cos(phase * 0.8) * 0.09, 0.22 + math.sin(phase * 0.6) * 0.07, 0.50, QColor(58, 58, 58, 96)),
                (0.55 + math.sin(phase * 0.45) * 0.08, 0.48, 0.40, QColor(38, 38, 38, 70)),
            )
            for x, y, radius, color in fields:
                gradient = QRadialGradient(x * rect.width(), y * rect.height(), radius * max(rect.width(), rect.height()))
                gradient.setColorAt(0.0, color)
                gradient.setColorAt(0.58, QColor(color.red(), color.green(), color.blue(), color.alpha() // 3))
                gradient.setColorAt(1.0, QColor(0, 0, 0, 0))
                painter.fillRect(rect, gradient)

        vignette = QRadialGradient(rect.center(), max(rect.width(), rect.height()) * 0.68)
        vignette.setColorAt(0.0, QColor(0, 0, 0, 0))
        vignette.setColorAt(1.0, QColor(0, 0, 0, 130))
        painter.fillRect(rect, vignette)
        painter.end()


class FluidConnectionButton(QPushButton):
    """Connection status card button with a blurred fluid backdrop.

    - Disconnected: slow, calm drift in a neutral grey palette.
    - Connected: shifts smoothly to a luminous emerald/green palette with livelier flow.
    - Stops its timer automatically when hidden, minimized, or when reduced motion is enabled.
    """

    _GRID_W = 64
    _GRID_H = 22

    def __init__(self, parent: QWidget | None = None, *, theme: ThemeSpec = OBSIDIAN_THEME) -> None:
        super().__init__(parent)
        self._theme = theme
        self._connected = False
        self._connect_mix = 0.0
        self._target_mix = 0.0
        self._phase = 0.8
        self._hovered = False
        self._pressed = False
        self._keyboard_focus = False
        self._reduced_motion = prefers_reduced_motion()
        self._last_tick = time.monotonic()
        self._observed_window: QWidget | None = None
        self._buf = bytearray(self._GRID_W * self._GRID_H * 3)

        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._on_tick)

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.update()

    def set_connected(self, connected: bool) -> None:
        self._connected = bool(connected)
        self._target_mix = 1.0 if self._connected else 0.0
        if self._reduced_motion or not self.isVisible():
            self._connect_mix = self._target_mix
        self.setProperty("connected", self._connected)
        self.update()

    def is_connected(self) -> bool:
        return self._connected

    def set_reduced_motion(self, reduced: bool) -> None:
        self._reduced_motion = bool(reduced)
        if self._reduced_motion:
            self._connect_mix = self._target_mix
        self._sync_timer()
        self.update()

    def _sync_timer(self) -> None:
        win = self.window()
        minimized = bool(win and win.isMinimized())
        should_run = self.isVisible() and not minimized and not self._reduced_motion
        if should_run:
            if not self._timer.isActive():
                self._last_tick = time.monotonic()
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        win = self.window()
        if self._observed_window is not win:
            if self._observed_window is not None:
                self._observed_window.removeEventFilter(self)
            self._observed_window = win
            if win is not None:
                win.installEventFilter(self)
        self._sync_timer()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._timer.stop()
        super().hideEvent(event)

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if watched is self._observed_window and event.type() in (
            QEvent.Type.WindowStateChange,
            QEvent.Type.Show,
            QEvent.Type.Hide,
        ):
            self._sync_timer()
        return super().eventFilter(watched, event)

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def focusInEvent(self, event) -> None:  # type: ignore[override]
        self._keyboard_focus = event.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        )
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # type: ignore[override]
        if self._keyboard_focus:
            self._keyboard_focus = False
            self.update()
        super().focusOutEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if self._pressed:
            self._pressed = False
            self.update()
        super().mouseReleaseEvent(event)

    def _on_tick(self) -> None:
        now = time.monotonic()
        dt = min(0.06, max(0.008, now - self._last_tick))
        self._last_tick = now

        # Smoothly ease between disconnected (0.0) and connected (1.0)
        if abs(self._connect_mix - self._target_mix) > 0.002:
            # A calmer color handoff: roughly two seconds to settle into the new palette.
            step = 1.0 - math.exp(-dt * 1.35)
            self._connect_mix += (self._target_mix - self._connect_mix) * step
        else:
            self._connect_mix = self._target_mix

        # Slow calm drift while disconnected (~0.36 rad/s); livelier flow when connected (~1.75 rad/s)
        speed = 0.36 + 1.39 * self._connect_mix
        self._phase = (self._phase + dt * speed) % (math.tau * 100.0)
        self.update()

    def _render_fluid_image(self) -> QImage:
        """Synthesize fine, silky blurred fluid ribbons; bilinear upscaling gives smooth optical blur."""
        w, h = self._GRID_W, self._GRID_H
        buf = self._buf
        t = self._phase
        m = self._connect_mix
        is_light = self._theme.is_light

        # Palette interpolation: refined grey wisps (m=0) -> delicate emerald/mint filaments (m=1)
        if is_light:
            base_r, base_g, base_b = (250.0 - 6.0 * m, 250.0 + 2.0 * m, 251.0 - 4.0 * m)
            c1 = (196.0 - 92.0 * m, 202.0 + 18.0 * m, 210.0 - 46.0 * m)
            c2 = (176.0 - 110.0 * m, 184.0 + 24.0 * m, 194.0 - 54.0 * m)
            c3 = (218.0 - 70.0 * m, 222.0 + 16.0 * m, 228.0 - 34.0 * m)
        else:
            bg = QColor(self._theme.surface_bg)
            br, bg_c, bb = float(bg.red()), float(bg.green()), float(bg.blue())
            base_r = br * (1.0 - 0.35 * m) + 6.0 * m
            base_g = bg_c * (1.0 - 0.25 * m) + 15.0 * m
            base_b = bb * (1.0 - 0.35 * m) + 11.0 * m
            # Fine grey smoke ribbons -> fine luminous emerald/teal silk filaments
            c1 = (86.0 - 60.0 * m, 92.0 + 88.0 * m, 102.0 + 16.0 * m)
            c2 = (112.0 - 52.0 * m, 118.0 + 108.0 * m, 128.0 + 36.0 * m)
            c3 = (64.0 - 44.0 * m, 70.0 + 62.0 * m, 80.0 + 32.0 * m)

        # Fine flowing silk ribbon parameters (narrow cross-section, gentle wave travel)
        amp1 = 0.14 + 0.08 * m
        amp2 = 0.12 + 0.09 * m
        amp3 = 0.10 + 0.07 * m
        # Tight Gaussian widths -> noticeably finer, sleeker ribbons with soft optical blur
        inv_w1 = 1.0 / (0.016 + 0.005 * m)
        inv_w2 = 1.0 / (0.012 + 0.004 * m)
        inv_w3 = 1.0 / (0.022 + 0.006 * m)
        hover_boost = 1.16 if self._hovered else 1.0
        strength = (0.46 + 0.24 * m) * hover_boost

        exp = math.exp
        sin = math.sin
        cos = math.cos
        inv_w = 1.0 / (w - 1)
        inv_h = 1.0 / (h - 1)

        # Precompute horizontal wave centerlines & longitudinal shimmer envelopes per column
        col_data: list[tuple[float, float, float, float, float, float]] = []
        for px in range(w):
            nx = px * inv_w
            y1 = 0.34 + amp1 * sin(nx * 4.4 - t * 0.85) + 0.05 * cos(nx * 7.8 + t * 0.55)
            y2 = 0.64 + amp2 * cos(nx * 5.2 + t * 1.05 + 1.2) + 0.045 * sin(nx * 9.0 - t * 0.72)
            y3 = 0.50 + amp3 * sin(nx * 3.6 - t * 0.62 + 2.5)
            # Soft horizontal fading pulses so ribbons breathe and taper organically
            e1 = 0.55 + 0.45 * sin(nx * 3.1 - t * 0.70 + 0.4)
            e2 = 0.52 + 0.48 * cos(nx * 3.8 + t * 0.92 + 1.9)
            e3 = 0.45 + 0.55 * sin(nx * 2.6 + t * 0.48 + 3.7)
            col_data.append((y1, y2, y3, e1, e2, e3))

        off = 0
        for py in range(h):
            ny = py * inv_h
            for px in range(w):
                y1, y2, y3, e1, e2, e3 = col_data[px]
                d1 = ny - y1
                d2 = ny - y2
                d3 = ny - y3
                w1 = exp(-(d1 * d1) * inv_w1) * e1
                w2 = exp(-(d2 * d2) * inv_w2) * e2
                w3 = exp(-(d3 * d3) * inv_w3) * e3 * 0.72

                total = w1 + w2 + w3
                blend = min(0.84, total * strength)
                norm = 1.0 / (total + 1e-4)
                lr = (w1 * c1[0] + w2 * c2[0] + w3 * c3[0]) * norm
                lg = (w1 * c1[1] + w2 * c2[1] + w3 * c3[1]) * norm
                lb = (w1 * c1[2] + w2 * c2[2] + w3 * c3[2]) * norm

                r = base_r + (lr - base_r) * blend
                g = base_g + (lg - base_g) * blend
                b = base_b + (lb - base_b) * blend
                buf[off] = 255 if r >= 255.0 else (0 if r <= 0.0 else int(r))
                buf[off + 1] = 255 if g >= 255.0 else (0 if g <= 0.0 else int(g))
                buf[off + 2] = 255 if b >= 255.0 else (0 if b <= 0.0 else int(b))
                off += 3

        return QImage(bytes(buf), w, h, w * 3, QImage.Format.Format_RGB888).copy()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)
        radius = float(self._theme.card_radius - 2)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        p.save()
        p.setClipPath(path)

        # 1) Low-res fluid field upscaled with smooth bilinear filtering = creamy optical blur
        fluid_img = self._render_fluid_image()
        p.drawImage(rect, fluid_img)

        # 2) Subtle frosted glass scrim for crisp text legibility in every theme
        m = self._connect_mix
        if self._theme.is_light:
            scrim = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            scrim.setColorAt(0.0, QColor(255, 255, 255, 118 if not self._hovered else 92))
            scrim.setColorAt(1.0, QColor(255, 255, 255, 76 if not self._hovered else 56))
            p.fillRect(rect, scrim)
            if self._pressed:
                p.fillRect(rect, QColor(0, 0, 0, 16))
        else:
            scrim = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            scrim.setColorAt(0.0, QColor(0, 0, 0, 26 if self._hovered else 38))
            scrim.setColorAt(0.5, QColor(0, 0, 0, 32 if self._hovered else 44))
            scrim.setColorAt(1.0, QColor(0, 0, 0, 44 if self._hovered else 56))
            p.fillRect(rect, scrim)
            if self._pressed:
                p.fillRect(rect, QColor(0, 0, 0, 34))

        p.restore()

        # 3) Crisp rounded border shifting smoothly from neutral to green when connected
        idle_border = QColor(self._theme.border_color)
        if self._hovered and self.isEnabled():
            idle_border = QColor(self._theme.text_muted)
        conn_border = QColor(self._theme.success)
        if not self._theme.is_light:
            conn_border.setAlpha(150 if self._hovered else 115)
        else:
            conn_border.setAlpha(190 if self._hovered else 145)

        border = QColor(
            round(idle_border.red() + (conn_border.red() - idle_border.red()) * m),
            round(idle_border.green() + (conn_border.green() - idle_border.green()) * m),
            round(idle_border.blue() + (conn_border.blue() - idle_border.blue()) * m),
            round(idle_border.alpha() + (conn_border.alpha() - idle_border.alpha()) * m),
        )
        pen_w = 1.25 if m > 0.5 else 1.0
        if self._keyboard_focus and self.hasFocus() and self.isEnabled():
            border = QColor(self._theme.accent)
            pen_w = 1.6

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(border, pen_w))
        p.drawRoundedRect(rect, radius, radius)
        p.end()


class AnimatedTabBar(QTabBar):
    """Segmented tab bar with a smoothly gliding active-pill indicator."""

    def __init__(self, parent: QWidget | None = None, *, theme: ThemeSpec = OBSIDIAN_THEME) -> None:
        super().__init__(parent)
        self._theme = theme
        self._pill_rect = QRectF()
        self._start_rect = QRectF()
        self._end_rect = QRectF()
        self._hovered_index = -1

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(motion_duration(180))
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_step)
        self.currentChanged.connect(self._on_current_changed)

        self.setDrawBase(False)
        self.setExpanding(False)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.update()

    def _target_rect(self, index: int) -> QRectF:
        if 0 <= index < self.count():
            return QRectF(self.tabRect(index)).adjusted(3.0, 3.0, -3.0, -3.0)
        return QRectF()

    def _on_current_changed(self, index: int) -> None:
        target = self._target_rect(index)
        if target.isEmpty():
            return
        if (
            self._pill_rect.isEmpty()
            or not self.isVisible()
            or prefers_reduced_motion()
        ):
            self._anim.stop()
            self._pill_rect = target
            self.update()
            return
        self._start_rect = QRectF(self._pill_rect)
        self._end_rect = target
        self._anim.stop()
        self._anim.setDuration(motion_duration(180))
        self._anim.start()

    def _on_anim_step(self, value: object) -> None:
        t = float(value)
        s, e = self._start_rect, self._end_rect
        self._pill_rect = QRectF(
            s.x() + (e.x() - s.x()) * t,
            s.y() + (e.y() - s.y()) * t,
            s.width() + (e.width() - s.width()) * t,
            s.height() + (e.height() - s.height()) * t,
        )
        self.update()

    def tabLayoutChange(self) -> None:  # type: ignore[override]
        super().tabLayoutChange()
        if self._anim.state() != QVariantAnimation.State.Running:
            self._pill_rect = self._target_rect(self.currentIndex())
            self.update()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        if self._anim.state() != QVariantAnimation.State.Running:
            self._pill_rect = self._target_rect(self.currentIndex())

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if self._pill_rect.isEmpty():
            self._pill_rect = self._target_rect(self.currentIndex())
            self.update()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._anim.stop()
        super().hideEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        idx = self.tabAt(event.position().toPoint())
        if idx != self._hovered_index:
            self._hovered_index = idx
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        if self._hovered_index != -1:
            self._hovered_index = -1
            self.update()
        super().leaveEvent(event)

    def tabSizeHint(self, index: int) -> QSize:  # type: ignore[override]
        fm = self.fontMetrics()
        text_w = fm.horizontalAdvance(self.tabText(index))
        return QSize(max(92, text_w + 34 + (22 if not self.tabIcon(index).isNull() else 0)), TOKENS.control_height + 2)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = self._theme

        # Outer segmented track
        track_r = float(t.control_radius + 1)
        pill_r = float(max(6, t.control_radius - 1))
        outer = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        track_bg = QColor(t.elevated_bg if t.is_light else t.surface_bg)
        p.setBrush(track_bg)
        p.setPen(QPen(QColor(t.border_color), 1.0))
        p.drawRoundedRect(outer, track_r, track_r)

        # Hover highlight on inactive tab
        if 0 <= self._hovered_index < self.count() and self._hovered_index != self.currentIndex():
            hrect = self._target_rect(self._hovered_index)
            hover_c = QColor(t.text_primary)
            hover_c.setAlpha(14 if not t.is_light else 12)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(hover_c)
            p.drawRoundedRect(hrect, pill_r, pill_r)

        # Gliding active pill
        if self._pill_rect.isEmpty() and self.count() > 0:
            self._pill_rect = self._target_rect(self.currentIndex())
        if not self._pill_rect.isEmpty():
            pill_bg = QColor("#FFFFFF") if t.is_light else QColor(t.elevated_bg)
            pill_border = QColor(t.border_color) if t.is_light else QColor(t.border_color).lighter(128)
            p.setBrush(pill_bg)
            p.setPen(QPen(pill_border, 1.0))
            p.drawRoundedRect(self._pill_rect, pill_r, pill_r)

        # Tab labels
        base_font = QFont(self.font())
        base_font.setPixelSize(TOKENS.font_control)
        active_idx = self.currentIndex()
        for i in range(self.count()):
            rect = QRectF(self.tabRect(i))
            is_active = i == active_idx
            is_hovered = i == self._hovered_index
            font = QFont(base_font)
            font.setWeight(QFont.Weight.DemiBold if is_active else QFont.Weight.Medium)
            p.setFont(font)
            fg = QColor(t.text_primary) if (is_active or is_hovered) else QColor(t.text_muted)
            p.setPen(fg)
            icon = self.tabIcon(i)
            if not icon.isNull():
                text_width = p.fontMetrics().horizontalAdvance(self.tabText(i))
                start = rect.center().x()-(text_width+22)/2
                p.save()
                p.setOpacity(1.0 if is_active or is_hovered else .65)
                icon.paint(p, QRect(round(start), round(rect.center().y()-8),16,16))
                p.restore()
                p.drawText(QRectF(start+22,rect.top(),text_width,rect.height()),Qt.AlignmentFlag.AlignCenter,self.tabText(i))
            else:
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.tabText(i))
        p.end()


class AnimatedTabWidget(QTabWidget):
    """QTabWidget with a gliding segmented pill and transparent opacity fade-in.

    Never paints an opaque transition backdrop, so live profile backgrounds
    (Matrix / Focus) remain seamlessly visible behind tab changes.
    """

    def __init__(self, parent: QWidget | None = None, *, theme: ThemeSpec = OBSIDIAN_THEME) -> None:
        super().__init__(parent)
        self._theme = theme
        self._last_index = -1
        self._fading_widget: QWidget | None = None
        self._bar = AnimatedTabBar(self, theme=theme)
        self.setTabBar(self._bar)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(motion_duration(160))
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_fade_step)
        self._anim.finished.connect(self._clear_fade)
        self.currentChanged.connect(self._on_tab_changed)

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self._bar.set_theme(theme)

    def _clear_fade(self) -> None:
        if self._fading_widget is not None:
            self._fading_widget.setGraphicsEffect(None)
            self._fading_widget = None

    def _on_fade_step(self, value: object) -> None:
        if self._fading_widget is not None:
            eff = self._fading_widget.graphicsEffect()
            if isinstance(eff, QGraphicsOpacityEffect):
                eff.setOpacity(max(0.0, min(1.0, float(value))))

    def _on_tab_changed(self, index: int) -> None:
        prev = self._last_index
        self._last_index = index
        self._anim.stop()
        self._clear_fade()
        if prev < 0 or prev == index or not self.isVisible() or prefers_reduced_motion():
            return
        cur = self.currentWidget()
        if cur is None:
            return
        effect = QGraphicsOpacityEffect(cur)
        effect.setOpacity(0.18)
        cur.setGraphicsEffect(effect)
        self._fading_widget = cur
        self._anim.setDuration(motion_duration(160))
        self._anim.setStartValue(0.18)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._anim.stop()
        self._clear_fade()
        super().hideEvent(event)


class ConnectionRequiredOverlay(QWidget):
    """In-app themed modal prompting the user to connect the M68 HE keyboard."""

    connect_requested = Signal()
    manage_offline_requested = Signal()

    def __init__(self, parent: QWidget, *, theme: ThemeSpec = OBSIDIAN_THEME) -> None:
        super().__init__(parent)
        self._theme = theme
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())

        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.setContentsMargins(24, 24, 24, 24)

        self.card = QFrame(self)
        self.card.setObjectName("connect-modal-card")
        self.card.setFixedWidth(min(420, max(300, parent.width() - 48)))

        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)

        self.badge = QLabel("●  Teclado desconectado")
        self.badge.setObjectName("connect-modal-badge")
        self.badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        lay.addWidget(self.badge)

        self.title = QLabel("Conecte o M68 HE para continuar")
        self.title.setObjectName("connect-modal-title")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)

        self.message = QLabel(
            "Para aplicar um perfil salvo diretamente ao teclado, primeiro estabeleça a conexão USB com o M68 HE."
        )
        self.message.setObjectName("connect-modal-body")
        self.message.setWordWrap(True)
        lay.addWidget(self.message)

        lay.addSpacing(4)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)

        self.offline_btn = QPushButton("Editar perfis offline")
        self.offline_btn.setObjectName("connect-modal-secondary")
        self.offline_btn.setFixedHeight(TOKENS.control_height)
        self.offline_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.offline_btn.clicked.connect(self._on_manage_offline)
        actions.addWidget(self.offline_btn)

        actions.addStretch(1)

        self.cancel_btn = QPushButton("Agora não")
        self.cancel_btn.setObjectName("connect-modal-secondary")
        self.cancel_btn.setFixedHeight(TOKENS.control_height)
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.hide)
        actions.addWidget(self.cancel_btn)

        self.connect_btn = QPushButton("Conectar agora")
        self.connect_btn.setObjectName("connect-modal-primary")
        self.connect_btn.setFixedHeight(TOKENS.control_height)
        self.connect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.connect_btn.clicked.connect(self._on_connect)
        actions.addWidget(self.connect_btn)

        lay.addLayout(actions)
        outer.addWidget(self.card)

        self.set_theme(theme)
        self.hide()

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        r_card = theme.card_radius
        r_ctrl = theme.control_radius
        warn_bg = rgba_css(theme.warning, 0.14)
        warn_bd = rgba_css(theme.warning, 0.34)
        hover_bg = rgba_css(theme.text_primary, 0.08) if not theme.is_light else theme.elevated_bg
        self.setStyleSheet(f"""
            QFrame#connect-modal-card {{
                background: {theme.surface_bg};
                border: 1px solid {theme.border_color};
                border-radius: {r_card}px;
            }}
            QLabel#connect-modal-badge {{
                background: {warn_bg};
                color: {theme.warning};
                border: 1px solid {warn_bd};
                border-radius: 8px;
                padding: 3px 10px;
                font-size: 11px;
                font-weight: 600;
            }}
            QLabel#connect-modal-title {{
                color: {theme.text_primary};
                font-size: 16px;
                font-weight: 700;
                background: transparent;
                border: none;
            }}
            QLabel#connect-modal-body {{
                color: {theme.text_muted};
                font-size: 12px;
                background: transparent;
                border: none;
            }}
            QPushButton#connect-modal-primary {{
                background: {theme.accent};
                color: {theme.accent_text};
                border: 1px solid {theme.accent};
                border-radius: {r_ctrl}px;
                padding: 0 14px;
                font-size: 12px;
                font-weight: 600;
            }}
            QPushButton#connect-modal-primary:hover {{
                background: {theme.accent_hover};
                border-color: {theme.accent_hover};
            }}
            QPushButton#connect-modal-secondary {{
                background: {theme.elevated_bg if not theme.is_light else theme.canvas_bg};
                color: {theme.text_primary};
                border: 1px solid {theme.border_color};
                border-radius: {r_ctrl}px;
                padding: 0 12px;
                font-size: 12px;
                font-weight: 500;
            }}
            QPushButton#connect-modal-secondary:hover {{
                background: {hover_bg};
                border-color: {theme.text_muted};
            }}
        """)

    def open_prompt(
        self,
        *,
        device_available: bool,
        reason: str | None = None,
        show_offline_profiles: bool = False,
    ) -> None:
        if device_available:
            self.badge.setText("●  Teclado disponível")
            self.connect_btn.setText("Conectar agora")
        else:
            self.badge.setText("●  Teclado desconectado")
            self.connect_btn.setText("Buscar teclado")
        if reason:
            self.message.setText(reason)
        else:
            self.message.setText(
                "Para usar este recurso no teclado físico, conecte o M68 HE via USB."
            )
        self.offline_btn.setVisible(bool(show_offline_profiles))
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
            self.card.setFixedWidth(min(440, max(300, parent.width() - 48)))
        self.show()
        self.raise_()
        self.connect_btn.setFocus()

    def _on_connect(self) -> None:
        self.hide()
        self.connect_requested.emit()

    def _on_manage_offline(self) -> None:
        self.hide()
        self.manage_offline_requested.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if not self.card.geometry().contains(event.position().toPoint()):
            self.hide()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())
        return False

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 145))
        p.end()


class MuralCanvasWidget(QWidget):
    """Interactive Mural stage showing image/GIF/video/fluid + 4-handle croppable keyboard overlay."""

    crop_changed = Signal(object)  # MuralCrop
    HANDLE_RADIUS = 7.0

    def __init__(self, parent: QWidget | None = None, theme: ThemeSpec = OBSIDIAN_THEME) -> None:
        super().__init__(parent)
        self._theme = theme
        self._frame_qimg: QImage | None = None
        self._key_rects: list[KeyRect] = []
        self._key_colors: dict[int, tuple[int, int, int]] = {}
        self._crop = MuralCrop()
        self._source_label = "Aurora"
        self._drag_mode: str | None = None
        self._drag_start_pt = QPointF()
        self._drag_start_crop = MuralCrop()
        self.setMinimumHeight(236)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.update()

    def set_key_rects(self, rects: Sequence[KeyRect]) -> None:
        self._key_rects = list(rects)
        self.update()

    def set_crop(self, crop: MuralCrop, *, emit: bool = False) -> None:
        self._crop = crop.clamped()
        self.update()
        if emit:
            self.crop_changed.emit(self._crop)

    def crop(self) -> MuralCrop:
        return self._crop

    def set_frame_and_colors(
        self,
        pil_image: Image.Image | None,
        key_colors: Mapping[int, tuple[int, int, int]],
        source_label: str = "",
    ) -> None:
        if source_label:
            self._source_label = source_label
        if pil_image is not None:
            rgb = pil_image.convert("RGB")
            if self._crop.rotation_deg:
                rgb = rgb.rotate(-self._crop.rotation_deg, expand=True)
            data = rgb.tobytes()
            w, h = rgb.size
            self._frame_qimg = QImage(data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
        self._key_colors = dict(key_colors)
        self.update()

    def _canvas_rect(self) -> QRectF:
        m = 8.0
        avail_w = max(40.0, self.width() - 2 * m)
        avail_h = max(40.0, self.height() - 2 * m)
        target_ratio = 16.0 / 9.0
        if avail_w / avail_h > target_ratio:
            ch = avail_h
            cw = ch * target_ratio
        else:
            cw = avail_w
            ch = cw / target_ratio
        cx = (self.width() - cw) * 0.5
        cy = (self.height() - ch) * 0.5
        return QRectF(cx, cy, cw, ch)

    def _overlay_rect(self, canvas: QRectF) -> QRectF:
        c = self._crop
        return QRectF(
            canvas.x() + c.x * canvas.width(),
            canvas.y() + c.y * canvas.height(),
            c.w * canvas.width(),
            c.h * canvas.height(),
        )

    def _handle_points(self, ov: QRectF) -> dict[str, QPointF]:
        return {
            "tl": ov.topLeft(),
            "tr": ov.topRight(),
            "bl": ov.bottomLeft(),
            "br": ov.bottomRight(),
        }

    def _hit_test(self, pt: QPointF) -> str | None:
        canvas = self._canvas_rect()
        ov = self._overlay_rect(canvas)
        for name, hp in self._handle_points(ov).items():
            if (pt - hp).manhattanLength() <= self.HANDLE_RADIUS * 2.2:
                return name
        if ov.contains(pt):
            return "move"
        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            mode = self._hit_test(event.position())
            if mode is not None:
                self._drag_mode = mode
                self._drag_start_pt = event.position()
                self._drag_start_crop = MuralCrop(
                    self._crop.x,
                    self._crop.y,
                    self._crop.w,
                    self._crop.h,
                    self._crop.rotation_deg,
                )
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        pos = event.position()
        if self._drag_mode is None:
            hit = self._hit_test(pos)
            if hit in ("tl", "br"):
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
            elif hit in ("tr", "bl"):
                self.setCursor(Qt.CursorShape.SizeBDiagCursor)
            elif hit == "move":
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            return

        canvas = self._canvas_rect()
        dx = (pos.x() - self._drag_start_pt.x()) / max(1.0, canvas.width())
        dy = (pos.y() - self._drag_start_pt.y()) / max(1.0, canvas.height())
        sc = self._drag_start_crop
        x, y, w, h = sc.x, sc.y, sc.w, sc.h

        if self._drag_mode == "move":
            x = max(0.0, min(1.0 - w, sc.x + dx))
            y = max(0.0, min(1.0 - h, sc.y + dy))
        else:
            x0, y0, x1, y1 = sc.x, sc.y, sc.x + sc.w, sc.y + sc.h
            if "l" in self._drag_mode:
                x0 = max(0.0, min(x1 - 0.15, x0 + dx))
            if "r" in self._drag_mode:
                x1 = min(1.0, max(x0 + 0.15, x1 + dx))
            if "t" in self._drag_mode:
                y0 = max(0.0, min(y1 - 0.15, y0 + dy))
            if "b" in self._drag_mode:
                y1 = min(1.0, max(y0 + 0.15, y1 + dy))
            x, y, w, h = x0, y0, x1 - x0, y1 - y0

        self._crop = MuralCrop(x, y, w, h, sc.rotation_deg).clamped()
        self.update()
        self.crop_changed.emit(self._crop)
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if self._drag_mode is not None:
            self._drag_mode = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:  # type: ignore[override]
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 0.92 if delta > 0 else 1.08
        cx = self._crop.x + self._crop.w * 0.5
        cy = self._crop.y + self._crop.h * 0.5
        nw = max(0.18, min(1.0, self._crop.w * factor))
        nh = max(0.18, min(1.0, self._crop.h * factor))
        nx = max(0.0, min(1.0 - nw, cx - nw * 0.5))
        ny = max(0.0, min(1.0 - nh, cy - nh * 0.5))
        self.set_crop(MuralCrop(nx, ny, nw, nh, self._crop.rotation_deg), emit=True)
        event.accept()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        t = self._theme
        painter.fillRect(self.rect(), QColor(t.surface_bg))
        canvas = self._canvas_rect()

        clip_path = QPainterPath()
        clip_path.addRoundedRect(canvas, 8, 8)
        painter.save()
        painter.setClipPath(clip_path)
        if self._frame_qimg is not None and not self._frame_qimg.isNull():
            painter.drawImage(canvas, self._frame_qimg)
        else:
            grad = QLinearGradient(canvas.topLeft(), canvas.bottomRight())
            grad.setColorAt(0.0, QColor(t.canvas_bg))
            grad.setColorAt(1.0, QColor(t.elevated_bg))
            painter.fillRect(canvas, grad)
        painter.restore()

        painter.setPen(QPen(QColor(t.border_color), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(canvas, 8, 8)

        ov = self._overlay_rect(canvas)
        accent_c = QColor(t.accent)
        painter.setPen(QPen(accent_c, 2.0))
        painter.setBrush(QColor(8, 12, 22, 130))
        painter.drawRoundedRect(ov, 6, 6)

        for kr in self._key_rects:
            kx = ov.x() + kr.x * ov.width()
            ky = ov.y() + kr.y * ov.height()
            kw = max(3.0, kr.w * ov.width() - 1.5)
            kh = max(3.0, kr.h * ov.height() - 1.5)
            rgb = self._key_colors.get(kr.key_id, (20, 26, 40))
            fill = QColor(rgb[0], rgb[1], rgb[2], 215)
            painter.setBrush(fill)
            painter.setPen(QPen(QColor(255, 255, 255, 70), 0.7))
            painter.drawRoundedRect(QRectF(kx, ky, kw, kh), 2.5, 2.5)

        painter.setPen(QPen(QColor(t.canvas_bg), 1.5))
        painter.setBrush(QColor("#FFFFFF"))
        r = self.HANDLE_RADIUS * 0.75
        for hp in self._handle_points(ov).values():
            painter.drawRect(QRectF(hp.x() - r, hp.y() - r, r * 2, r * 2))

        if self._source_label:
            badge_rect = QRectF(canvas.x() + 10, canvas.y() + 8, min(220.0, canvas.width() - 20.0), 22)
            painter.setPen(Qt.PenStyle.NoPen)
            badge_bg = QColor(t.canvas_bg)
            badge_bg.setAlpha(205)
            painter.setBrush(badge_bg)
            painter.drawRoundedRect(badge_rect, 6, 6)
            painter.setPen(QColor(t.text_primary))
            painter.drawText(
                badge_rect.adjusted(8, 0, -6, 0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self._source_label,
            )
        painter.end()


class KeycapPaletteTile(QPushButton):
    """Draggable & keyboard-accessible keycode tile for non-keyboard categories."""

    keycode_activated = Signal(int)

    def __init__(self, keycode: int, label: str, short_label: str, tooltip: str = "", parent: QWidget | None = None) -> None:
        super().__init__(short_label or label, parent)
        self.keycode = int(keycode)
        self.full_label = label
        self._press_pos: QPoint | None = None
        self.setProperty("role", "effect-tile")
        self.setToolTip(tooltip or f"{label} (0x{self.keycode:08X})\nClique ou arraste até uma tecla física.")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.clicked.connect(lambda _=False: self.keycode_activated.emit(self.keycode))

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if (
            self._press_pos is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position().toPoint() - self._press_pos).manhattanLength() >= 10
        ):
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME_KEYCODE, f"{self.keycode:08X}".encode("ascii"))
            mime.setText(self.full_label)
            drag.setMimeData(mime)
            self._press_pos = None
            drag.exec(Qt.DropAction.CopyAction)
            return
        super().mouseMoveEvent(event)


# ── Complete 106-key ISO pt-BR + Navigation + Numpad Visual Keyboard Picker ──
# Tuple: (keycode_u32, label, x, y, width, height) in standard key units (1u)
FULL_KEYBOARD_PICKER_LAYOUT: tuple[tuple[int, str, float, float, float, float], ...] = (
    # Row 0: Function row + Nav utilities + Quick extras
    (0x00000029, "Esc", 0.0, 0.0, 1.0, 1.0),
    (0x0000003A, "F1", 1.5, 0.0, 1.0, 1.0),
    (0x0000003B, "F2", 2.5, 0.0, 1.0, 1.0),
    (0x0000003C, "F3", 3.5, 0.0, 1.0, 1.0),
    (0x0000003D, "F4", 4.5, 0.0, 1.0, 1.0),
    (0x0000003E, "F5", 6.0, 0.0, 1.0, 1.0),
    (0x0000003F, "F6", 7.0, 0.0, 1.0, 1.0),
    (0x00000040, "F7", 8.0, 0.0, 1.0, 1.0),
    (0x00000041, "F8", 9.0, 0.0, 1.0, 1.0),
    (0x00000042, "F9", 10.5, 0.0, 1.0, 1.0),
    (0x00000043, "F10", 11.5, 0.0, 1.0, 1.0),
    (0x00000044, "F11", 12.5, 0.0, 1.0, 1.0),
    (0x00000045, "F12", 13.5, 0.0, 1.0, 1.0),
    (0x00000046, "PrtSc", 15.0, 0.0, 1.0, 1.0),
    (0x00000047, "ScrLk", 16.0, 0.0, 1.0, 1.0),
    (0x00000048, "Pause", 17.0, 0.0, 1.0, 1.0),
    (0x00000000, "Desab.", 18.5, 0.0, 1.5, 1.0),
    (0x0D000000, "Fn", 20.0, 0.0, 1.25, 1.0),
    (0x0D010000, "Fn1", 21.25, 0.0, 1.25, 1.0),

    # Row 1: Number row + Insert/Home/PgUp + Numpad top
    (0x00000035, "' \"", 0.0, 1.2, 1.0, 1.0),
    (0x0000001E, "1", 1.0, 1.2, 1.0, 1.0),
    (0x0000001F, "2", 2.0, 1.2, 1.0, 1.0),
    (0x00000020, "3", 3.0, 1.2, 1.0, 1.0),
    (0x00000021, "4", 4.0, 1.2, 1.0, 1.0),
    (0x00000022, "5", 5.0, 1.2, 1.0, 1.0),
    (0x00000023, "6", 6.0, 1.2, 1.0, 1.0),
    (0x00000024, "7", 7.0, 1.2, 1.0, 1.0),
    (0x00000025, "8", 8.0, 1.2, 1.0, 1.0),
    (0x00000026, "9", 9.0, 1.2, 1.0, 1.0),
    (0x00000027, "0", 10.0, 1.2, 1.0, 1.0),
    (0x0000002D, "- _", 11.0, 1.2, 1.0, 1.0),
    (0x0000002E, "= +", 12.0, 1.2, 1.0, 1.0),
    (0x0000002A, "Bksp", 13.0, 1.2, 1.5, 1.0),
    (0x00000049, "Ins", 15.0, 1.2, 1.0, 1.0),
    (0x0000004A, "Home", 16.0, 1.2, 1.0, 1.0),
    (0x0000004B, "PgUp", 17.0, 1.2, 1.0, 1.0),
    (0x00000053, "Num", 18.5, 1.2, 1.0, 1.0),
    (0x00000054, "/", 19.5, 1.2, 1.0, 1.0),
    (0x00000055, "*", 20.5, 1.2, 1.0, 1.0),
    (0x00000056, "-", 21.5, 1.2, 1.0, 1.0),

    # Row 2: QWERTY + Del/End/PgDn + Numpad 7-9/+
    (0x0000002B, "Tab", 0.0, 2.2, 1.4, 1.0),
    (0x00000014, "Q", 1.4, 2.2, 1.0, 1.0),
    (0x0000001A, "W", 2.4, 2.2, 1.0, 1.0),
    (0x00000008, "E", 3.4, 2.2, 1.0, 1.0),
    (0x00000015, "R", 4.4, 2.2, 1.0, 1.0),
    (0x00000017, "T", 5.4, 2.2, 1.0, 1.0),
    (0x0000001C, "Y", 6.4, 2.2, 1.0, 1.0),
    (0x00000018, "U", 7.4, 2.2, 1.0, 1.0),
    (0x0000000C, "I", 8.4, 2.2, 1.0, 1.0),
    (0x00000012, "O", 9.4, 2.2, 1.0, 1.0),
    (0x00000013, "P", 10.4, 2.2, 1.0, 1.0),
    (0x0000002F, "´ `", 11.4, 2.2, 1.0, 1.0),
    (0x00000030, "[ {", 12.4, 2.2, 1.0, 1.0),
    (0x00000028, "Enter", 13.4, 2.2, 1.1, 2.0),  # Tall ISO Enter
    (0x0000004C, "Del", 15.0, 2.2, 1.0, 1.0),
    (0x0000004D, "End", 16.0, 2.2, 1.0, 1.0),
    (0x0000004E, "PgDn", 17.0, 2.2, 1.0, 1.0),
    (0x0000005F, "7", 18.5, 2.2, 1.0, 1.0),
    (0x00000060, "8", 19.5, 2.2, 1.0, 1.0),
    (0x00000061, "9", 20.5, 2.2, 1.0, 1.0),
    (0x00000057, "+", 21.5, 2.2, 1.0, 2.0),

    # Row 3: ASDF + Ç + ~^ + ]} + Numpad 4-6
    (0x00000039, "Caps", 0.0, 3.2, 1.65, 1.0),
    (0x00000004, "A", 1.65, 3.2, 1.0, 1.0),
    (0x00000016, "S", 2.65, 3.2, 1.0, 1.0),
    (0x00000007, "D", 3.65, 3.2, 1.0, 1.0),
    (0x00000009, "F", 4.65, 3.2, 1.0, 1.0),
    (0x0000000A, "G", 5.65, 3.2, 1.0, 1.0),
    (0x0000000B, "H", 6.65, 3.2, 1.0, 1.0),
    (0x0000000D, "J", 7.65, 3.2, 1.0, 1.0),
    (0x0000000E, "K", 8.65, 3.2, 1.0, 1.0),
    (0x0000000F, "L", 9.65, 3.2, 1.0, 1.0),
    (0x00000033, "Ç", 10.65, 3.2, 0.92, 1.0),
    (0x00000034, "~ ^", 11.57, 3.2, 0.92, 1.0),
    (0x00000032, "] }", 12.49, 3.2, 0.91, 1.0),
    (0x0000005C, "4", 18.5, 3.2, 1.0, 1.0),
    (0x0000005D, "5", 19.5, 3.2, 1.0, 1.0),
    (0x0000005E, "6", 20.5, 3.2, 1.0, 1.0),

    # Row 4: Shift + ISO \| + ZXCV + /? + R-Shift + Up + Numpad 1-3/Enter
    (0x00020000, "L-Shift", 0.0, 4.2, 1.25, 1.0),
    (0x00000064, "\\ |", 1.25, 4.2, 0.95, 1.0),
    (0x0000001D, "Z", 2.2, 4.2, 0.96, 1.0),
    (0x0000001B, "X", 3.16, 4.2, 0.96, 1.0),
    (0x00000006, "C", 4.12, 4.2, 0.96, 1.0),
    (0x00000019, "V", 5.08, 4.2, 0.96, 1.0),
    (0x00000005, "B", 6.04, 4.2, 0.96, 1.0),
    (0x00000011, "N", 7.0, 4.2, 0.96, 1.0),
    (0x00000010, "M", 7.96, 4.2, 0.96, 1.0),
    (0x00000036, ", <", 8.92, 4.2, 0.96, 1.0),
    (0x00000037, ". >", 9.88, 4.2, 0.96, 1.0),
    (0x00000038, "; :", 10.84, 4.2, 0.96, 1.0),
    (0x00000087, "/ ?", 11.8, 4.2, 0.95, 1.0),
    (0x00200000, "R-Shift", 12.75, 4.2, 1.75, 1.0),
    (0x00000052, "↑", 16.0, 4.2, 1.0, 1.0),
    (0x00000059, "1", 18.5, 4.2, 1.0, 1.0),
    (0x0000005A, "2", 19.5, 4.2, 1.0, 1.0),
    (0x0000005B, "3", 20.5, 4.2, 1.0, 1.0),
    (0x00000058, "↵", 21.5, 4.2, 1.0, 2.0),

    # Row 5: Modifiers + Space + Arrows + Numpad 0/.
    (0x00010000, "L-Ctrl", 0.0, 5.2, 1.25, 1.0),
    (0x00080000, "L-Win", 1.25, 5.2, 1.25, 1.0),
    (0x00040000, "L-Alt", 2.5, 5.2, 1.25, 1.0),
    (0x0000002C, "Space", 3.75, 5.2, 5.5, 1.0),
    (0x00400000, "AltGr", 9.25, 5.2, 1.25, 1.0),
    (0x00800000, "R-Win", 10.5, 5.2, 1.0, 1.0),
    (0x00000065, "App", 11.5, 5.2, 1.25, 1.0),
    (0x00100000, "R-Ctrl", 12.75, 5.2, 1.75, 1.0),
    (0x00000050, "←", 15.0, 5.2, 1.0, 1.0),
    (0x00000051, "↓", 16.0, 5.2, 1.0, 1.0),
    (0x0000004F, "→", 17.0, 5.2, 1.0, 1.0),
    (0x00000062, "0", 18.5, 5.2, 2.0, 1.0),
    (0x00000063, ".", 20.5, 5.2, 1.0, 1.0),
)


class _VisualKeyButton(QPushButton):
    """Individual keycap inside VisualKeyboardPickerWidget matching KeyboardView styling."""

    keycode_clicked = Signal(int)

    def __init__(self, keycode: int, label: str, parent: QWidget, theme: ThemeSpec) -> None:
        super().__init__(label, parent)
        self.keycode = int(keycode)
        self._activation_code = self.keycode
        self.label_text = label
        self._theme = theme
        self.is_active = False
        self.is_default = False
        self.is_search_match = False
        self.is_search_dimmed = False
        self._hovered = False
        self._press_pos: QPoint | None = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(f"{label} (0x{self.keycode:08X})\nClique para atribuir à tecla selecionada acima, ou arraste até ela.")
        self.clicked.connect(lambda _=False: self.keycode_clicked.emit(self._activation_code))

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.update()

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if (
            self._press_pos is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position().toPoint() - self._press_pos).manhattanLength() >= 10
        ):
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME_KEYCODE, f"{self.keycode:08X}".encode("ascii"))
            mime.setText(self.label_text)
            drag.setMimeData(mime)
            self._press_pos = None
            drag.exec(Qt.DropAction.CopyAction)
            return
        super().mouseMoveEvent(event)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        t = self._theme
        is_light = QColor(t.canvas_bg).lightness() > 160

        if self.is_default:
            from .themes import PROFILE_DEFAULT_BG, PROFILE_DEFAULT_FG
            bg_top = QColor(PROFILE_DEFAULT_BG)
            bg_bot = QColor(PROFILE_DEFAULT_BG).darker(104)
            border = QColor(PROFILE_DEFAULT_FG).lighter(145)
            fg = QColor(PROFILE_DEFAULT_FG)
            pen_w = 1.5
        elif self.is_active:
            bg_top = QColor(t.accent)
            bg_bot = QColor("#F0F0F0") if bg_top.lightness() > 240 else QColor(t.accent).darker(114)
            border = QColor("#0A0A0A") if is_light else QColor("#FFFFFF")
            fg = QColor("#0A0A0A") if bg_top.lightness() > 155 else QColor("#FFFFFF")
            pen_w = 2.0 if is_light else 1.8
        elif self.is_search_match:
            bg_top = QColor(t.key_hover_top)
            bg_bot = QColor(t.key_hover_bot)
            border = QColor(t.text_primary if is_light else t.accent)
            fg = QColor(t.text_primary)
            pen_w = 1.6
        elif self._hovered:
            bg_top = QColor(t.key_hover_top)
            bg_bot = QColor(t.key_hover_bot)
            border = QColor(t.key_hover_border)
            fg = QColor(t.text_primary)
            pen_w = 1.3
        else:
            bg_top = QColor(t.key_bg_top)
            bg_bot = QColor(t.key_bg_bot)
            border = QColor(t.key_border)
            fg = QColor(t.text_muted if self.is_search_dimmed else t.text_primary)
            pen_w = 1.0

        if self.hasFocus() and not self.is_active:
            border = QColor(t.text_primary if is_light else t.accent)
            pen_w = 1.8

        if self.is_search_dimmed and not self.is_active and not self.is_default:
            p.setOpacity(0.30)

        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0.0, bg_top)
        grad.setColorAt(1.0, bg_bot)
        p.setBrush(grad)
        p.setPen(QPen(border, pen_w))
        p.drawRoundedRect(r, 6.0, 6.0)

        if self.is_default and self.is_active:
            p.setBrush(QColor('#FFFFFF'))
            p.setPen(QPen(QColor('#514000'), .6))
            p.drawEllipse(QPointF(r.right()-4, r.top()+4), 2.1, 2.1)
        p.setPen(fg)
        font = QFont(self.font())
        max_by_width = max(5.6, (self.width() - 5.0) / max(2.2, len(self.label_text) * 0.88))
        fsize = min(8.2, max_by_width)
        font.setPointSizeF(fsize)
        font.setWeight(QFont.Weight.Bold if self.is_active else QFont.Weight.Medium)
        p.setFont(font)
        p.drawText(r.adjusted(2, 1, -2, -1), Qt.AlignmentFlag.AlignCenter, self.label_text)
        p.end()


class VisualKeyboardPickerWidget(QFrame):
    """Full 106-key visual clickable keyboard matching KeyboardView for instant key remapping."""

    keycode_selected = Signal(int)

    def __init__(self, theme: ThemeSpec = OBSIDIAN_THEME, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self.setObjectName("keyboard-chassis")
        self.setMinimumHeight(216)
        self.setMaximumHeight(248)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._buttons: list[tuple[float, float, float, float, _VisualKeyButton]] = []
        self._max_x = max(x + w for _, _, x, _, w, _ in FULL_KEYBOARD_PICKER_LAYOUT)
        self._max_y = max(y + h for _, _, _, y, _, h in FULL_KEYBOARD_PICKER_LAYOUT)

        for keycode, label, x, y, w, h in FULL_KEYBOARD_PICKER_LAYOUT:
            btn = _VisualKeyButton(keycode, label, self, theme=self._theme)
            btn.keycode_clicked.connect(self.keycode_selected.emit)
            self._buttons.append((x, y, w, h, btn))
            btn.show()
        self._arrange()

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        for _, _, _, _, btn in self._buttons:
            btn.set_theme(theme)
        self.update()

    def _visible_function(self, keycode):
        # HID Backslash (0x31) and Non-US Hash (0x32) share this position
        # in the existing ISO picker. Keep the exact requested restoration code.
        return 0x32 if keycode == 0x31 else keycode

    def set_active_keycode(self, keycode: int | None) -> None:
        visible = self._visible_function(keycode)
        for _, _, _, _, btn in self._buttons:
            active = keycode is not None and btn.keycode == visible
            if btn.is_active != active:
                btn.is_active = active
                btn.update()

    def set_default_keycode(self, keycode: int | None) -> None:
        visible = self._visible_function(keycode)
        for *_, button in self._buttons:
            button.is_default = keycode is not None and button.keycode == visible
            button._activation_code = keycode if button.is_default else button.keycode
            if button.is_default:
                button.setToolTip(f"{button.label_text} · 0x{keycode:08X}\nFunção padrão inicial desta tecla no perfil. Clique para restaurar.")
            button.update()

    def set_search_filter(self, query: str) -> None:
        q = query.strip().lower()
        for _, _, _, _, btn in self._buttons:
            if not q:
                btn.is_search_match = False
                btn.is_search_dimmed = False
            else:
                hit = (
                    q in btn.label_text.lower()
                    or q in f"0x{btn.keycode:08x}"
                    or q in f"{btn.keycode:x}"
                )
                btn.is_search_match = hit
                btn.is_search_dimmed = not hit
            btn.update()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self) -> None:
        pad_x, pad_y = 14.0, 12.0
        avail_w = max(120.0, self.width() - 2 * pad_x)
        avail_h = max(120.0, self.height() - 2 * pad_y)
        unit = min(avail_w / self._max_x, avail_h / self._max_y)
        total_w = self._max_x * unit
        total_h = self._max_y * unit
        ox = (self.width() - total_w) * 0.5
        oy = (self.height() - total_h) * 0.5
        gap = max(2.0, unit * 0.085)
        for x, y, w, h, btn in self._buttons:
            bx = round(ox + x * unit + gap * 0.5)
            by = round(oy + y * unit + gap * 0.5)
            bw = max(14, round(w * unit - gap))
            bh = max(14, round(h * unit - gap))
            btn.setGeometry(bx, by, bw, bh)
