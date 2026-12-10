"""Animated tray feedback that keeps running when the main window is hidden."""
import time
from PySide6.QtCore import QObject, QTimer, QRectF, Qt
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer
from .path_loader import loader_svg


class TrayLoading(QObject):
    def __init__(self, tray, parent=None):
        super().__init__(parent)
        self.tray = tray
        self.normal_icon = QIcon(tray.icon())
        self.started = 0.
        self.timer = QTimer(self)
        self.timer.setInterval(66)
        self.timer.timeout.connect(self.render_frame)
        self.renderer = QSvgRenderer(self)

    def start(self, name):
        self.started = time.monotonic()
        self.tray.setToolTip('M68 HE Control · Aplicando ' + name)
        self.render_frame()
        self.timer.start()

    def render_frame(self):
        phase = ((time.monotonic()-self.started)/4)%1
        self.renderer.load(loader_svg(phase).encode())
        pixmap = QPixmap(128,128)
        pixmap.setDevicePixelRatio(2)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.renderer.render(painter,QRectF(4,4,56,56))
        painter.end()
        self.tray.setIcon(QIcon(pixmap))

    def stop(self):
        self.timer.stop()
        self.tray.setIcon(self.normal_icon)
