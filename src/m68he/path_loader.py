# From Uiverse.io by PhilibertGentien - https://uiverse.io/PhilibertGentien/smart-pug-99
# MIT License, Copyright (c) 2026 PhilibertGentien
"""Native Qt adaptation of the four-second SVG worm and bump animations."""
import time
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QImage
from PySide6.QtSvg import QSvgRenderer
from .wave_loader import WaveLoader
from .themes import OBSIDIAN_THEME

PATH = 'M92,15.492S78.194,4.967,66.743,16.887c-17.231,17.938-28.26,96.974-28.26,96.974L119.85,59.892l-99-31.588,57.528,89.832L97.8,19.349,13.636,88.51l89.012,16.015S81.908,38.332,66.1,22.337C50.114,6.156,36,15.492,36,15.492a56,56,0,1,0,56,0Z'
BUMPS = [(0,0,0),(.42,0,0),(.44,1.33,6.75),(.46,0,0),(.51,0,0),(.53,-16.67,-.54),(.55,0,0),(.59,0,0),(.61,3.66,-2.46),(.63,0,0),(.67,0,0),(.69,-.59,15.27),(.71,0,0),(.74,0,0),(.76,-1.92,-4.68),(.78,0,0),(.81,0,0),(.83,9.38,.96),(.85,0,0),(.88,0,0),(.90,-4.55,1.98),(.92,0,0),(1,0,0)]


def worm_offset(phase):
    # CSS cubic-bezier(.42,.17,.75,.83), applied per keyframe interval.
    start,end,a,b = (0,.25,10,295) if phase < .25 else (.25,1,295,1165)
    x = (phase-start)/(end-start)
    low,high = 0.,1.
    for _ in range(18):
        t = (low+high)/2
        value = 3*(1-t)**2*t*.42+3*(1-t)*t*t*.75+t**3
        if value < x: low = t
        else: high = t
    y = 3*(1-t)**2*t*.17+3*(1-t)*t*t*.83+t**3
    return a+(b-a)*y


def loader_svg(phase):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
    <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop stop-color="{OBSIDIAN_THEME.accent_hover}"/><stop offset="1" stop-color="{OBSIDIAN_THEME.accent}"/></linearGradient></defs>
    <path d="{PATH}" fill="none" stroke="url(#g)" stroke-width="16" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="44 1111" stroke-dashoffset="{worm_offset(phase):.3f}"/></svg>'''


class PathLoader(WaveLoader):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setFixedSize(160,160)
        self._theme = OBSIDIAN_THEME
        self._phase = 0.
        self._renderer = QSvgRenderer(self)

    def set_theme(self,theme):
        self._theme = theme
        self.update()

    def reset(self):
        super().reset()
        self._phase = 0.

    def _tick(self):
        super()._tick()
        self._phase = ((time.monotonic()-self._started)/4)%1
        self.update()

    def mouseMoveEvent(self,event):
        event.accept()

    def paintEvent(self,event):
        phase = 0 if self._motion_reduced() else self._phase
        dx = dy = 0.
        for left,right in zip(BUMPS,BUMPS[1:]):
            if left[0] <= phase <= right[0]:
                t = (phase-left[0])/(right[0]-left[0])
                dx = left[1]+(right[1]-left[1])*t
                dy = left[2]+(right[2]-left[2])*t
                break
        self._renderer.load(loader_svg(phase).encode())
        # Supersample the vector stroke at the screen's actual pixel density.
        # Transparent pixels retain the application's blurred backdrop underneath.
        scale = 3 * self.devicePixelRatioF()
        frame = QImage(round(self.width()*scale), round(self.height()*scale),
                       QImage.Format.Format_ARGB32_Premultiplied)
        frame.fill(Qt.GlobalColor.transparent)
        vector_painter = QPainter(frame)
        vector_painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        vector_painter.scale(scale, scale)
        self._renderer.render(vector_painter, QRectF(40+dx*.8,40+dy*.8,80,80))
        vector_painter.end()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self.entrance_opacity())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(QRectF(self.rect()), frame)
