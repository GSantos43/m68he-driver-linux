"""Shared actuation visualization and profile editing controls."""
from PySide6.QtCore import Qt, QPointF, QRectF, QVariantAnimation, QEasingCurve, Signal
from PySide6.QtGui import QPainter, QPen, QColor, QFont
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QSizePolicy
from .themes import OBSIDIAN_THEME, TOKENS, ThemeSpec, motion_duration, prefers_reduced_motion
from .profile_controls import AppHeight, control_style


class SwitchDepthWidget(QWidget):
    """Interactive vector illustration of Hall-effect switch actuation depth."""

    def __init__(self, parent: QWidget | None = None, theme: ThemeSpec = OBSIDIAN_THEME) -> None:
        super().__init__(parent)
        self._theme = theme
        self._mm = 2.00
        self._target_mm = 2.00
        self._active = False
        self._reduced_motion = False
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(motion_duration(TOKENS.motion_fast))
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_depth_step)
        self.setFixedHeight(74)
        self.setMinimumWidth(140)

    def _on_depth_step(self, val: object) -> None:
        self._mm = float(val)
        self.update()

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        self.update()

    def set_reduced_motion(self, reduced):
        self._reduced_motion = bool(reduced)
        if reduced:
            self._anim.stop()
            self._mm = self._target_mm
            self.update()

    def set_depth(self, mm: float, active: bool = True) -> None:
        target = max(0.10, min(3.40, mm))
        self._active = active
        if not self.isVisible() or self._reduced_motion or prefers_reduced_motion() or abs(self._mm - target) < 0.02:
            self._anim.stop()
            self._mm = target
            self._target_mm = target
            self.update()
            return
        if abs(self._target_mm - target) < 0.001 and self._anim.state() == QVariantAnimation.State.Running:
            return
        self._target_mm = target
        self._anim.stop()
        self._anim.setStartValue(self._mm)
        self._anim.setEndValue(target)
        self._anim.start()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        t = self._theme

        p.setPen(QPen(QColor(t.viz_border), 1.0))
        p.setBrush(QColor(t.viz_bg))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 10.0, 10.0)

        ratio = (self._mm - 0.10) / 3.30
        travel_top = 15.0
        travel_bottom = h - 15.0
        actuation_y = travel_top + ratio * (travel_bottom - travel_top)

        # Left side: stylized magnetic switch cross-section
        cx = max(46.0, w * 0.28)
        p.setPen(QPen(QColor(t.viz_housing_border), 1.2))
        p.setBrush(QColor(t.viz_housing_bg))
        p.drawRoundedRect(QRectF(cx - 24, 28, 48, h - 38), 6.0, 6.0)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.viz_ruler_bg))
        p.drawRoundedRect(QRectF(cx - 15, h - 17, 30, 6), 2.5, 2.5)

        stem_offset = ratio * 15.0
        p.setPen(QPen(QColor(t.viz_stem_border if self._active else t.border_color), 1.1))
        p.setBrush(QColor(t.viz_stem_active_bg if self._active else t.viz_stem_idle_bg))
        p.drawRoundedRect(QRectF(cx - 19, 8 + stem_offset, 38, 13), 4.0, 4.0)
        p.drawRect(QRectF(cx - 6, 21 + stem_offset, 12, 20))

        accent_col = QColor(t.accent if self._active else t.text_muted)
        p.setBrush(accent_col)
        p.drawRoundedRect(QRectF(cx - 4.5, 37 + stem_offset, 9, 5), 2.0, 2.0)

        # Vertical depth ruler on right side
        rx = w - 50.0
        p.setPen(QPen(accent_col, 1.6, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(cx + 30, actuation_y), QPointF(rx - 5, actuation_y))

        p.setPen(QPen(QColor(t.viz_ruler_bg), 2.0))
        p.drawLine(QPointF(rx, travel_top), QPointF(rx, travel_bottom))
        p.setPen(QPen(accent_col, 2.4))
        p.drawLine(QPointF(rx, travel_top), QPointF(rx, actuation_y))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.text_primary if self._active else t.text_muted))
        p.drawEllipse(QPointF(rx, actuation_y), 4.0, 4.0)

        font = QFont(self.font())
        font.setPointSize(8)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(t.text_muted))
        p.drawText(QRectF(rx + 8, travel_top - 7, 38, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "0.10")
        p.drawText(QRectF(rx + 8, travel_bottom - 7, 38, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "3.40")

        font.setPointSize(10)
        p.setFont(font)
        p.setPen(accent_col)
        lbl_y = max(4.0, min(h - 20.0, actuation_y + (5.0 if ratio < 0.3 else -19.0)))
        p.drawText(
            QRectF(cx + 30, lbl_y, max(40.0, rx - cx - 38), 16),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"{self._mm:.2f} mm",
        )
        p.end()



class ActuationEditor(QWidget):
    """The existing switch-depth drawing with custom input and parameter slider."""
    valueChanged = Signal(float)

    def __init__(self, parent=None, *, theme=OBSIDIAN_THEME):
        super().__init__(parent)
        self._value = 2.0
        self._syncing = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 8)
        layout.setSpacing(TOKENS.space_4)
        self.visual = SwitchDepthWidget(theme=theme)
        self.visual.setMinimumWidth(250)
        self.visual.setMaximumWidth(360)
        layout.addWidget(self.visual, 1)
        controls = QVBoxLayout()
        controls.setSpacing(TOKENS.space_2)
        row = QHBoxLayout()
        title = QLabel("Ponto de acionamento")
        title.setProperty("role", "section-label")
        row.addWidget(title)
        row.addStretch()
        self.input = AppHeight()
        self.input.valueChanged.connect(self.setValue)
        row.addWidget(self.input)
        controls.addLayout(row)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(10, 340)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(10)
        self.slider.setAccessibleName("Altura de ativação da tecla selecionada")
        self.slider.valueChanged.connect(lambda raw: self.setValue(raw/100))
        controls.addWidget(self.slider)
        scale = QHBoxLayout()
        for text in ("0.10 mm · sensível", "3.40 mm · fundo"):
            label = QLabel(text)
            label.setProperty("role", "muted")
            scale.addWidget(label)
            if scale.count() == 1:
                scale.addStretch()
        controls.addLayout(scale)
        layout.addLayout(controls, 2)
        self.set_theme(theme)
        self.setValue(2.0)

    def set_theme(self, theme):
        self.visual.set_theme(theme)
        self.setStyleSheet(control_style(theme))

    def set_reduced_motion(self, reduced):
        self.visual.set_reduced_motion(reduced)

    def value(self):
        return self._value

    def setValue(self, value):
        if self._syncing:
            return
        value = round(max(.10, min(3.40, float(value))), 2)
        changed = value != self._value
        self._value = value
        self._syncing = True
        self.input.setValue(value)
        self.slider.setValue(round(value*100))
        self.visual.set_depth(value, active=True)
        self._syncing = False
        if changed:
            self.valueChanged.emit(value)
