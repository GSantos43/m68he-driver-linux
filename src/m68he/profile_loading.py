# From Uiverse.io by PhilibertGentien - https://uiverse.io/PhilibertGentien/smart-pug-99
# MIT License, Copyright (c) 2026 PhilibertGentien
"""Application-owned loading overlay for serialized keyboard profile operations."""
import time
from PySide6.QtCore import Qt, QTimer, QEvent, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QPainter, QColor, QImage
from PySide6.QtWidgets import QWidget, QVBoxLayout
from .themes import OBSIDIAN_THEME


from .path_loader import PathLoader

# Compatibility for existing integrations; only one loader instance is created.
LoadingSpinner = PathLoader


class ProfileLoadingOverlay(QWidget):
    """One animated path loader over blur; both enter and leave together."""
    def __init__(self, parent):
        super().__init__(parent)
        self.busy = False
        self.progress_value = 0
        self.last_message = ''
        self.last_error = ''
        self._theme = OBSIDIAN_THEME
        self._backdrop = QImage()
        self._resume_background = None
        self.setObjectName('profile-loading-overlay')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spinner = LoadingSpinner(self)
        layout.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignCenter)
        self._completion_timer = QTimer(self)
        self._completion_timer.setSingleShot(True)
        self._completion_timer.timeout.connect(self._start_fade_out)
        self._fade_out = QVariantAnimation(self)
        self._fade_out.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._fade_out.setStartValue(1.0)
        self._fade_out.setEndValue(0.0)
        self._fade_out.valueChanged.connect(self._set_exit_opacity)
        self._fade_out.finished.connect(self._complete)
        self.hide()

    def set_theme(self, theme):
        self._theme = theme
        self.spinner.set_theme(theme)
        self.update()

    def _capture_backdrop(self):
        from PIL import Image, ImageFilter
        image = self.parentWidget().grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        if image.isNull():
            self._backdrop = QImage()
            return
        if max(image.width(), image.height()) > 1024:
            image = image.scaled(1024,1024,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
        pixels = Image.frombytes('RGBA',(image.width(),image.height()),bytes(image.constBits()),'raw','RGBA',image.bytesPerLine())
        radius = max(2.0,10*image.width()/max(1,self.parentWidget().width()))
        pixels = pixels.filter(ImageFilter.GaussianBlur(radius))
        data = pixels.tobytes('raw','RGBA')
        self._backdrop = QImage(data,image.width(),image.height(),image.width()*4,QImage.Format.Format_RGBA8888).copy()

    def begin(self, operation, name):
        self._completion_timer.stop()
        self._fade_out.stop()
        self.hide()
        self.busy = True
        self.progress_value = 0
        self.last_error = ''
        self.spinner.reset()
        self.setGeometry(self.parentWidget().rect())
        self._capture_backdrop()
        parent = self.parentWidget()
        if hasattr(parent, 'set_animation_enabled'):
            self._resume_background = parent._animation_enabled
            parent.set_animation_enabled(False)
        self.set_progress('Preparando comunicação com o teclado',0,1)
        self.spinner.show()
        self.show()
        self.raise_()
        self.setFocus()

    def set_progress(self, message, current, total):
        self.last_message = message
        self.progress_value = max(0,min(100,round(100*current/max(1,total))))
        self.spinner.set_progress(self.progress_value/100)
        self.setAccessibleName(f'Carregamento do perfil. {message}. {self.progress_value}%')

    def finish(self, error=''):
        self._completion_timer.stop()
        self.last_error = error
        if error:
            self._start_fade_out()
            return
        self.spinner.set_progress(1.0)
        self.progress_value = 100
        if self.spinner._motion_reduced():
            delay = 100
        else:
            remaining_intro = max(0.0,.24-(time.monotonic()-self.spinner._started))
            delay = 450+round(remaining_intro*1000)
        self._completion_timer.start(delay)

    def _set_exit_opacity(self,value):
        self.spinner._exit_opacity = float(value)
        self.spinner.update()
        self.update()

    def _start_fade_out(self):
        if self.spinner._motion_reduced():
            self._set_exit_opacity(0.0)
            self._complete()
            return
        self._fade_out.setDuration(220)
        self._fade_out.start()

    def _complete(self):
        self.busy = False
        self.hide()

    def hideEvent(self, event):
        self._completion_timer.stop()
        self._fade_out.stop()
        parent = self.parentWidget()
        if self._resume_background is not None and hasattr(parent, 'set_animation_enabled'):
            parent.set_animation_enabled(self._resume_background)
            self._resume_background = None
        self._backdrop = QImage()
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())
        return False

    def event(self, event):
        if self.busy and event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setOpacity(self.spinner.entrance_opacity())
        if not self._backdrop.isNull():
            painter.drawImage(self.rect(),self._backdrop)
        else:
            painter.fillRect(self.rect(),QColor(self._theme.canvas_bg))
        painter.fillRect(self.rect(),QColor(255,255,255,35) if self._theme.is_light else QColor(0,0,0,65))
