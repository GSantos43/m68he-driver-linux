"""Dedicated Qt widgets for Stable Fluids boot background, Mural overlay, and Visual Full Keyboard picker."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import time

from PIL import Image
from PySide6.QtCore import QMimeData, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QDrag,
    QFont,
    QCursor,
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
from PySide6.QtWidgets import QFrame, QPushButton, QSizePolicy, QWidget

from .fluid import FluidConfig, StableFluidSim
from .mural import KeyRect, MuralCrop
from .themes import OBSIDIAN_THEME, ThemeSpec

MIME_KEYCODE = "application/x-m68he-keycode"


class GlassCursorOverlay(QWidget):
    """Mouse-following frosted-glass magnifier for the application's own interface."""

    DIAMETER = 148
    ZOOM = 1.34

    def __init__(self, source: QWidget, parent: QWidget) -> None:
        super().__init__(parent)
        self._source = source
        self._center: QPointF | None = None
        self._capture = QPixmap()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._tracker = QTimer(self)
        self._tracker.setInterval(16)
        self._tracker.timeout.connect(self._track_cursor)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._tracker.start()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._tracker.stop()
        super().hideEvent(event)

    def _track_cursor(self) -> None:
        if not self._source.isVisible():
            self._center = None
            self._capture = QPixmap()
            self.update()
            return
        self.setGeometry(self._source.geometry())
        point = self._source.mapFromGlobal(QCursor.pos())
        if not self._source.rect().contains(point):
            self._center = None
            self._capture = QPixmap()
            self.update()
            return
        center = QPointF(point)
        if self._center is not None and (center - self._center).manhattanLength() < 1.0:
            return
        self._center = center
        sample = max(1, round(self.DIAMETER / self.ZOOM))
        sample_rect = QRect(
            round(center.x() - sample / 2),
            round(center.y() - sample / 2),
            sample,
            sample,
        )
        if not self._source.rect().contains(sample_rect):
            self._center = None
            self._capture = QPixmap()
            self.update()
            return
        self._capture = self._source.grab(sample_rect)
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        if self._center is None or self._capture.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        radius = self.DIAMETER / 2
        lens = QRectF(self._center.x() - radius, self._center.y() - radius, self.DIAMETER, self.DIAMETER)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 52))
        painter.drawEllipse(lens.translated(0, 5))

        clip = QPainterPath()
        clip.addEllipse(lens)
        painter.save()
        painter.setClipPath(clip)
        blurred = self._capture.scaled(36, 36, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        blurred = blurred.scaled(self.DIAMETER, self.DIAMETER, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        painter.drawPixmap(lens.toRect(), blurred)
        painter.setOpacity(0.54)
        painter.drawPixmap(lens.toRect(), self._capture)
        painter.setOpacity(1.0)
        sheen = QRadialGradient(lens.left() + radius * 0.34, lens.top() + radius * 0.28, radius * 1.15)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 85))
        sheen.setColorAt(0.38, QColor(226, 241, 255, 25))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(lens, sheen)
        painter.restore()

        painter.setPen(QPen(QColor(255, 255, 255, 170), 1.25))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(lens.adjusted(0.625, 0.625, -0.625, -0.625))
        painter.end()


class FluidBackgroundWidget(QWidget):
    """High-contrast 2D Stable Fluids background with additive bloom, continuous pointer trails & auto-pause."""

    frame_updated = Signal()

    def __init__(
        self,
        sim: StableFluidSim | None = None,
        *,
        fps: int = 28,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.sim = sim or StableFluidSim(FluidConfig(width=72, height=42))
        self._fps = max(8, min(30, int(fps)))
        self._enabled = True
        self._reduced_motion = False
        self._last_norm: tuple[float, float] | None = None
        self._last_tick = time.monotonic()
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
        self.sim.set_paused(not self._enabled)
        if self._enabled and self.isVisible():
            self._last_tick = time.monotonic()
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def set_reduced_motion(self, reduced: bool) -> None:
        self._reduced_motion = bool(reduced)
        self.sim.set_reduced_motion(self._reduced_motion)
        self._timer.setInterval(240 if self._reduced_motion else int(1000 / self._fps))
        self.update()

    def is_fluid_enabled(self) -> bool:
        return self._enabled

    def is_reduced_motion(self) -> bool:
        return self._reduced_motion

    def inject_pointer(self, pos: QPointF, *, click: bool = False) -> None:
        if not self._enabled or self.width() <= 0 or self.height() <= 0:
            return
        nx = max(0.02, min(0.98, pos.x() / float(self.width())))
        ny = max(0.02, min(0.98, pos.y() / float(self.height())))
        if click:
            self.sim.inject_burst(nx, ny)
            self._last_norm = (nx, ny)
            return
        if self._last_norm is not None:
            px, py = self._last_norm
            dx = nx - px
            dy = ny - py
            if abs(dx) + abs(dy) > 0.002:
                vx = max(-3.2, min(3.2, dx * 32.0))
                vy = max(-3.2, min(3.2, dy * 32.0))
                self.sim.inject_trail(px, py, nx, ny, vx, vy, blue=0.95, cyan=1.18, radius=0.062)
        self._last_norm = (nx, ny)

    def inject_keypress(self, norm_x: float = 0.5, norm_y: float = 0.55) -> None:
        if self._enabled:
            self.sim.inject_keypress(norm_x, norm_y)

    def export_pil_image(self) -> Image.Image:
        """Return current Stable Fluids frame as a PIL RGB image (unified Mural source)."""
        if self._enabled and not self._timer.isActive():
            self.sim.step(0.032)
        w, h = self.sim.frame_size
        return Image.frombytes("RGB", (w, h), self.sim.rgb_bytes())

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if self._enabled:
            self._last_tick = time.monotonic()
            self._timer.start()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        super().hideEvent(event)
        self._timer.stop()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        self.inject_pointer(event.position(), click=False)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        self.inject_pointer(event.position(), click=True)
        super().mousePressEvent(event)

    @property
    def measured_fps(self) -> float:
        return self._measured_fps

    def _on_tick(self) -> None:
        now = time.monotonic()
        dt = min(0.05, max(0.01, now - self._last_tick))
        self._last_tick = now
        self.sim.step(dt)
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
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = self.rect()
        if not self._enabled:
            painter.fillRect(rect, QColor("#03050B"))
            g1 = QRadialGradient(rect.width() * 0.85, rect.height() * 0.16, rect.width() * 0.48)
            g1.setColorAt(0.0, QColor(0, 145, 255, 68))
            g1.setColorAt(0.45, QColor(0, 90, 210, 24))
            g1.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.fillRect(rect, g1)
            g2 = QRadialGradient(rect.width() * 0.12, rect.height() * 0.86, rect.width() * 0.40)
            g2.setColorAt(0.0, QColor(0, 225, 255, 48))
            g2.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.fillRect(rect, g2)
            painter.end()
            return

        w, h = self.sim.frame_size
        raw = self.sim.rgb_bytes()
        base_img = QImage(raw, w, h, w * 3, QImage.Format.Format_RGB888)
        painter.drawImage(rect, base_img)

        # Additive bloom pass over high-energy electric-blue/cyan plasma veins
        bloom_raw = self.sim.bloom_bytes()
        bloom_img = QImage(bloom_raw, w, h, w * 3, QImage.Format.Format_RGB888)
        painter.save()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        painter.setOpacity(0.55)
        painter.drawImage(rect.adjusted(-14, -10, 14, 10), bloom_img)
        painter.setOpacity(0.30)
        painter.drawImage(rect.adjusted(-28, -20, 28, 20), bloom_img)
        painter.restore()

        # Subtle center-readability vignette keeping upper-right & lower-left veins radiant
        vignette = QRadialGradient(
            rect.width() * 0.5, rect.height() * 0.48, max(rect.width(), rect.height()) * 0.62
        )
        vignette.setColorAt(0.0, QColor(3, 6, 14, 132))
        vignette.setColorAt(0.52, QColor(3, 6, 14, 72))
        vignette.setColorAt(1.0, QColor(2, 4, 10, 32))
        painter.fillRect(rect, vignette)
        painter.end()


class MuralCanvasWidget(QWidget):
    """Interactive Mural stage showing image/GIF/video/fluid + 4-handle croppable keyboard overlay."""

    crop_changed = Signal(object)  # MuralCrop
    HANDLE_RADIUS = 7.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._frame_qimg: QImage | None = None
        self._key_rects: list[KeyRect] = []
        self._key_colors: dict[int, tuple[int, int, int]] = {}
        self._crop = MuralCrop()
        self._source_label = "Aurora"
        self._drag_mode: str | None = None
        self._drag_start_pt = QPointF()
        self._drag_start_crop = MuralCrop()
        self.setMinimumHeight(250)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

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

        painter.fillRect(self.rect(), QColor("#0B0F1A"))
        canvas = self._canvas_rect()

        if self._frame_qimg is not None and not self._frame_qimg.isNull():
            painter.drawImage(canvas, self._frame_qimg)
        else:
            grad = QLinearGradient(canvas.topLeft(), canvas.bottomRight())
            grad.setColorAt(0.0, QColor("#0D1C34"))
            grad.setColorAt(1.0, QColor("#1D1036"))
            painter.fillRect(canvas, grad)

        painter.setPen(QPen(QColor("#334155"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(canvas, 8, 8)

        ov = self._overlay_rect(canvas)
        painter.setPen(QPen(QColor("#38BDF8"), 2.0))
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

        painter.setPen(QPen(QColor("#0F172A"), 1.5))
        painter.setBrush(QColor("#FFFFFF"))
        r = self.HANDLE_RADIUS * 0.75
        for hp in self._handle_points(ov).values():
            painter.drawRect(QRectF(hp.x() - r, hp.y() - r, r * 2, r * 2))

        if self._source_label:
            badge_rect = QRectF(canvas.x() + 10, canvas.y() + 8, 220, 22)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(8, 12, 22, 185))
            painter.drawRoundedRect(badge_rect, 6, 6)
            painter.setPen(QColor("#E2E8F0"))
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
        self.label_text = label
        self._theme = theme
        self.is_active = False
        self.is_search_match = False
        self.is_search_dimmed = False
        self._hovered = False
        self._press_pos: QPoint | None = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(f"{label} (0x{self.keycode:08X})\nClique para atribuir à tecla selecionada acima, ou arraste até ela.")
        self.clicked.connect(lambda _=False: self.keycode_clicked.emit(self.keycode))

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
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        t = self._theme
        is_light = QColor(t.canvas_bg).lightness() > 160

        if self.is_active:
            bg_top = QColor(t.accent)
            bg_bot = QColor(t.accent).darker(118)
            border = QColor("#FFFFFF") if not is_light else QColor("#0A0A0A")
            fg = QColor("#04120B") if bg_top.lightness() > 155 else QColor("#FFFFFF")
            pen_w = 1.6
        elif self.is_search_match:
            bg_top = QColor(t.key_hover_top)
            bg_bot = QColor(t.key_hover_bot)
            border = QColor(t.accent)
            fg = QColor(t.text_primary)
            pen_w = 1.5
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
            fg = QColor(t.text_secondary if self.is_search_dimmed else t.text_primary)
            pen_w = 1.0

        if self.is_search_dimmed and not self.is_active:
            p.setOpacity(0.32)

        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0.0, bg_top)
        grad.setColorAt(1.0, bg_bot)
        p.setBrush(grad)
        p.setPen(QPen(border, pen_w))
        p.drawRoundedRect(r, 6.0, 6.0)

        p.setPen(fg)
        font = QFont(self.font())
        max_by_width = max(5.6, (self.width() - 5.0) / max(2.2, len(self.label_text) * 0.88))
        fsize = min(8.2, max_by_width)
        font.setPointSizeF(fsize)
        font.setWeight(QFont.Weight.DemiBold if self.is_active else QFont.Weight.Medium)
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

    def set_active_keycode(self, keycode: int | None) -> None:
        for _, _, _, _, btn in self._buttons:
            active = keycode is not None and btn.keycode == keycode
            if btn.is_active != active:
                btn.is_active = active
                btn.update()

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
