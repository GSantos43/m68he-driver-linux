"""Subtle, local profile backgrounds rendered by Qt, without a web renderer."""
import time
import math
from PySide6.QtCore import Qt, QTimer, QEvent, QPointF, QVariantAnimation, QEasingCurve, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QRadialGradient, QStaticText, QTransform
from PySide6.QtWidgets import QFrame
from .themes import OBSIDIAN_THEME, motion_duration, prefers_reduced_motion

BACKGROUND_OPTIONS = (("Sem fundo", "none"), ("Coding / Matrix", "matrix"), ("Foco / Gradiente suave", "focus"))


def normalize_background(value=None):
    value = value if isinstance(value, dict) else {}
    kind = value.get('kind', 'none')
    if kind not in {key for _, key in BACKGROUND_OPTIONS}:
        kind = 'none'
    return {'kind': kind, 'reduced_motion': value.get('reduced_motion') is True}


class ProfileBackgroundPage(QFrame):
    """Draw rain behind page controls; hidden pages never keep ticking."""

    fade_finished = Signal()

    def __init__(self, parent=None, *, global_canvas=False):
        super().__init__(parent)
        self.setObjectName("profile-content-page")
        self._theme = OBSIDIAN_THEME
        self._background = normalize_background()
        self._phase = 0.0
        self._global_canvas = global_canvas
        self._shared_background = False
        self._animation_enabled = True
        self._glyph_cache = {}
        self._font = QFont('monospace', 11)
        self._font.setStyleHint(QFont.StyleHint.Monospace)
        self._last_tick = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._observed_window = None
        self._bg_opacity = 1.0
        self._prev_kind = 'none'
        self._prev_opacity = 0.0
        self._prev_start_opacity = 0.0
        self._fade_anim = QVariantAnimation(self)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.valueChanged.connect(self._on_fade_step)
        self._fade_anim.finished.connect(self._on_fade_finished)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def is_fading(self):
        return self._fade_anim.state() == QVariantAnimation.State.Running

    def set_theme(self, theme):
        self._theme = theme
        self._style_surfaces()
        self.update()

    def set_background(self, value):
        new_bg = normalize_background(value)
        old_kind = self._background['kind']
        new_kind = new_bg['kind']
        self._background = new_bg

        if new_kind != old_kind:
            duration = 0 if (self._shared_background or new_bg['reduced_motion'] or prefers_reduced_motion()) else motion_duration(360)
            if duration > 0 and self.isVisible():
                self._fade_anim.stop()
                self._prev_kind = old_kind
                self._prev_start_opacity = self._bg_opacity if old_kind != 'none' else 0.0
                self._prev_opacity = self._prev_start_opacity
                self._bg_opacity = 0.0 if new_kind != 'none' else 1.0
                self._fade_anim.setDuration(duration)
                self._style_surfaces()
                self._sync_timer()
                self._fade_anim.start()
                self.update()
                return
            self._finish_fade(emit=False)
        elif new_bg['reduced_motion'] or prefers_reduced_motion():
            self._finish_fade(emit=False)

        self._style_surfaces()
        self._sync_timer()
        self.update()

    def _on_fade_step(self, value):
        p = max(0.0, min(1.0, float(value)))
        self._bg_opacity = p if self._background['kind'] != 'none' else 1.0
        self._prev_opacity = self._prev_start_opacity * (1.0 - p)
        self.update()

    def _on_fade_finished(self):
        self._finish_fade(emit=True)

    def _finish_fade(self, *, emit=False):
        if self._fade_anim.state() == QVariantAnimation.State.Running:
            self._fade_anim.stop()
        self._prev_kind = 'none'
        self._prev_opacity = 0.0
        self._prev_start_opacity = 0.0
        self._bg_opacity = 1.0
        self._style_surfaces()
        self.update()
        if emit:
            self.fade_finished.emit()

    def set_shared_background(self, shared):
        self._shared_background = shared
        if shared:
            self._finish_fade(emit=False)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, not shared)
        self.setAutoFillBackground(False)
        self._style_surfaces()
        self._sync_timer()
        self.update()

    def set_animation_enabled(self, enabled):
        self._animation_enabled = enabled
        self._sync_timer()

    def _style_surfaces(self):
        if self._shared_background:
            self.setStyleSheet('QWidget#profile-content-page { background: transparent; }')
            return
        active_visual = self._background['kind'] != 'none' or (self._prev_kind != 'none' and self._prev_opacity > 0.002)
        if not active_visual:
            self.setStyleSheet('')
            return
        color = QColor(self._theme.surface_bg)
        surface = f'rgba({color.red()}, {color.green()}, {color.blue()}, 190)'
        panel_style = f'QFrame[role="panel"] {{ background-color: {surface}; }}'
        if self._global_canvas:
            self.setStyleSheet(panel_style + f"""
                QWidget#workspace, QScrollArea, QScrollArea > QWidget > QWidget,
                QStackedWidget {{ background: transparent; }}
                QFrame#sidebar, QFrame#window-titlebar, QFrame#topbar,
                QFrame#ios-header, QFrame#ios-status-bar, QStatusBar {{ background-color: {surface}; }}
            """)
        else:
            self.setStyleSheet(panel_style)

    def _sync_timer(self):
        animate = not self._shared_background and self._animation_enabled and self._background['kind'] == 'matrix' and not self._background['reduced_motion'] and self.isVisible() and not self.window().isMinimized()
        if animate:
            if not self._timer.isActive():
                self._last_tick = time.monotonic()
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        if self._observed_window is not self.window():
            if self._observed_window:
                self._observed_window.removeEventFilter(self)
            self._observed_window = self.window()
            self._observed_window.installEventFilter(self)
        self._sync_timer()

    def hideEvent(self, event):
        self._timer.stop()
        self._finish_fade(emit=False)
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.WindowStateChange, QEvent.Type.Show, QEvent.Type.Hide):
            self._sync_timer()
        return False

    def _tick(self):
        now = time.monotonic()
        self._phase += min(.05, now-self._last_tick)
        self._last_tick = now
        self.update()

    def _draw_kind(self, painter, rect, kind, opacity):
        if kind == 'none' or opacity <= 0.002:
            return
        light = QColor(self._theme.canvas_bg).lightness() > 160
        if kind == 'focus':
            gradient = QRadialGradient(QPointF(self.width()*.75, self.height()*.25), max(self.width(), self.height())*.8)
            color = QColor(self._theme.accent)
            color.setAlpha(max(0, min(255, round((15 if light else 22) * opacity))))
            gradient.setColorAt(0, color)
            color.setAlpha(0)
            gradient.setColorAt(1, color)
            painter.fillRect(self.rect(), gradient)
            return
        green = QColor('#136e46' if light else '#7ddba3')
        painter.setFont(self._font)
        glyphs = '01{}[]<>/|:;+=アイウエオカキクケコ'
        if not self._glyph_cache:
            for glyph in glyphs:
                cached = QStaticText(glyph)
                cached.prepare(QTransform(), self._font)
                self._glyph_cache[glyph] = cached
        # Infinite trains with fixed spatial periods: resizing or navigating never
        # restarts a stream. A train's glyph sequence remains stable as it falls.
        spacing, step, trail, period = 30, 19, 22, 470
        clip = rect.adjusted(0, -step, 0, step)
        for column, x in enumerate(range(12, self.width(), spacing)):
            speed = 24 + (column*17 % 31)
            position = self._phase*speed + (column*137 % period)
            cycle = math.floor(position/period)
            head = position-cycle*period
            for repeat in range(-1, math.ceil(self.height()/period)+2):
                generation = cycle-repeat
                for offset in range(trail):
                    y = head+repeat*period-offset*step
                    if y < clip.top() or y > clip.bottom():
                        continue
                    base_alpha = (48 if light else 70) if offset == 0 else ((36 if light else 50) * (1-offset/trail)**1.8)
                    alpha = round(base_alpha * opacity)
                    if alpha <= 0:
                        continue
                    green.setAlpha(alpha)
                    painter.setPen(green)
                    index = (column*13 + offset*7 + generation*11) % len(glyphs)
                    painter.drawStaticText(QPointF(x, y), self._glyph_cache[glyphs[index]])

    def paintEvent(self, event):
        if self._shared_background:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.fillRect(event.rect(), QColor(self._theme.canvas_bg))
        if self._prev_kind != 'none' and self._prev_opacity > 0.002:
            self._draw_kind(painter, event.rect(), self._prev_kind, self._prev_opacity)
        if self._background['kind'] != 'none' and self._bg_opacity > 0.002:
            self._draw_kind(painter, event.rect(), self._background['kind'], self._bg_opacity)
        if self._global_canvas and not self.property('maximized'):
            painter.setPen(QColor(self._theme.border_color))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
