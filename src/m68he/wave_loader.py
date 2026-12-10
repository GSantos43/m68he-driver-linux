# From Uiverse.io by marcelodolza - https://uiverse.io/marcelodolza/calm-swan-80
# MIT License, Copyright (c) Smit-Prajapati (Smit Prajapati), marcelodolza (Marcelo Dolza)
"""Qt Wave Loader: source styling and hover, with real-progress-driven growth."""
from functools import lru_cache
from importlib import resources
import math
import time
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter
from PySide6.QtCore import Qt, QTimer, QEvent, QPointF, QRectF
from PySide6.QtGui import QImage, QPainter, QColor
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget


INSETS = (.44,.40,.36,.32,.28,.24,.20,.16)


def _qt_image(image):
    pixels = image.tobytes('raw','RGBA')
    result = QImage(pixels,image.width,image.height,image.width*4,QImage.Format.Format_RGBA8888).copy()
    result.setDevicePixelRatio(2)
    return result


@lru_cache(maxsize=8)
def _disc_assets(index):
    """Cache CSS-equivalent gradients, drop/inset shadows and hover blur at 2x."""
    diameter = round(400*(1-2*INSETS[index]))
    pad = 90 if index == 7 else 30
    size = (diameter+2*pad)*2
    edge, d = pad*2, diameter*2
    mask = Image.new('L',(size,size),0)
    ImageDraw.Draw(mask).ellipse((edge,edge,edge+d-1,edge+d-1),fill=255)
    gradient = Image.new('RGBA',(size,size))
    lines = ImageDraw.Draw(gradient)
    for y in range(d):
        amount = y/max(1,d-1)
        color = tuple(round(a+(b-a)*amount) for a,b in zip((137,76,161),(30,27,109)))+(51,)
        lines.line((edge,edge+y,edge+d-1,edge+y),fill=color)
    gradient.putalpha(ImageChops.multiply(gradient.getchannel('A'),mask))
    flat = gradient
    shadow_mask = ImageChops.offset(mask,0,20).filter(ImageFilter.GaussianBlur(10))
    shadow_mask = ImageChops.multiply(shadow_mask,ImageChops.invert(mask)).point(lambda a:round(a*.5))
    normal = Image.new('RGBA',(size,size),(0,0,0,0))
    normal.putalpha(shadow_mask)
    normal = Image.alpha_composite(normal,gradient)
    hole = Image.new('L',(size,size),0)
    ImageDraw.Draw(hole).ellipse((edge-14,edge-4,edge+d+13,edge+d+23),fill=255)
    inset = ImageChops.multiply(ImageChops.invert(hole.filter(ImageFilter.GaussianBlur(10))),mask).point(lambda a:round(a*.5))
    gloss = Image.new('RGBA',(size,size),(205,155,255,0))
    gloss.putalpha(inset)
    normal = Image.alpha_composite(normal,gloss)
    if index == 7:
        normal = normal.filter(ImageFilter.GaussianBlur(60))
        flat = flat.filter(ImageFilter.GaussianBlur(60))
        return normal,flat,normal,flat
    return normal,flat,ImageEnhance.Brightness(normal).enhance(2.5).filter(ImageFilter.GaussianBlur(10)),ImageEnhance.Brightness(flat).enhance(2.5).filter(ImageFilter.GaussianBlur(10))


@lru_cache(maxsize=1)
def _logo_assets():
    source = resources.files('m68he').joinpath('assets/uiverse-wave-loader.svg').read_bytes()
    result = []
    for color in ('#808080','#ffffff'):
        image = QImage(128,128,QImage.Format.Format_RGBA8888)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        renderer = QSvgRenderer(source.replace(b'fill="currentColor"',f'fill="{color}"'.encode()))
        renderer.render(painter,QRectF(44.8,44.8,38.4,38.4))
        painter.end()
        result.append(Image.frombytes('RGBA',(128,128),bytes(image.constBits()),'raw','RGBA',image.bytesPerLine()))
    return result[0],result[1],ImageEnhance.Brightness(result[0]).enhance(2.5).filter(ImageFilter.GaussianBlur(10)),ImageEnhance.Brightness(result[1]).enhance(2.5).filter(ImageFilter.GaussianBlur(10))


class WaveLoader(QWidget):
    """Eight layered discs. No autonomous scale loop or simulated progress."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setFixedSize(480,480)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._progress = self._target_progress = 0.0
        self._hovered = None
        self._hover = [0.0]*8
        self._reduced_motion = False
        self._started = self._last_tick = time.monotonic()
        self._observed_window = None
        self._exit_opacity = 1.0
        self._rendered = {}
        self._logo_rendered = None
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)

    def reset(self):
        self._progress = self._target_progress = 0.0
        self._hovered = None
        self._hover = [0.0]*8
        self._exit_opacity = 1.0
        self._started = self._last_tick = time.monotonic()
        self.setAccessibleName('Carregamento do perfil')
        self.update()

    def _motion_reduced(self):
        from .themes import prefers_reduced_motion
        return self._reduced_motion or prefers_reduced_motion()

    def set_reduced_motion(self,reduced):
        self._reduced_motion = bool(reduced)
        if self._motion_reduced():
            self._progress = self._target_progress
        self._sync_timer()
        self.update()

    def set_progress(self,fraction):
        self._target_progress = max(0.0,min(1.0,float(fraction)))
        if self._motion_reduced():
            self._progress = self._target_progress
        self._sync_timer()
        self.update()

    def _advance_progress(self,elapsed):
        distance = self._target_progress-self._progress
        step = max(0.0,elapsed)/.35
        self._progress += max(-step,min(step,distance))

    def ring_scale(self,index):
        delay = index*.025
        progress = max(0.0,min(1.0,(self._progress-delay)/(1-delay)))
        eased = progress*progress*(3-2*progress)
        return 1+.4*eased

    def ring_radius(self,index):
        return 200*(1-2*INSETS[index])*self.ring_scale(index)

    def _tick(self):
        now = time.monotonic()
        dt = min(.1,now-self._last_tick)
        old = self._progress
        if now-self._started >= .24:
            self._advance_progress(dt)
        changed = abs(old-self._progress)>1e-6
        for index in range(7):
            target = 1.0 if self._hovered == index else 0.0
            previous = self._hover[index]
            self._hover[index] += max(-dt/.3,min(dt/.3,target-previous))
            changed |= abs(previous-self._hover[index])>1e-6
        if changed or now-self._started < .3:
            self.update()
            if self.parentWidget():
                self.parentWidget().update()
        self._last_tick = now

    def _sync_timer(self):
        if self.isVisible() and not self.window().isMinimized() and not self._motion_reduced():
            if not self.timer.isActive():
                self._last_tick = time.monotonic()
                self.timer.start()
        else:
            self.timer.stop()

    def showEvent(self,event):
        if self._observed_window is not self.window():
            if self._observed_window:
                self._observed_window.removeEventFilter(self)
            self._observed_window = self.window()
            self._observed_window.installEventFilter(self)
        self._started = time.monotonic()
        self._sync_timer()
        super().showEvent(event)

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)

    def eventFilter(self,watched,event):
        if watched is self._observed_window and event.type() in (QEvent.Type.WindowStateChange,QEvent.Type.Show,QEvent.Type.Hide):
            self._sync_timer()
        return False

    def entrance_opacity(self):
        if self._motion_reduced():
            return self._exit_opacity
        amount = min(1.0,max(0.0,time.monotonic()-self._started)/.24)
        return (1-(1-amount)**3)*self._exit_opacity

    def _set_hover(self,index):
        self._hovered = index
        if self._motion_reduced():
            self._hover = [1.0 if i == index else 0.0 for i in range(8)]
        self.update()

    def mouseMoveEvent(self,event):
        point = event.position()-QPointF(self.width()/2,self.height()/2)
        distance = math.hypot(point.x(),point.y())
        self._set_hover(next((i for i in range(7) if distance <= self.ring_radius(i)),None))
        super().mouseMoveEvent(event)

    def leaveEvent(self,event):
        self._set_hover(None)
        super().leaveEvent(event)

    def _disc_image(self,index):
        progress,hover = round(self._progress*48),round(self._hover[index]*24)
        key = (progress,hover)
        previous = self._rendered.get(index)
        if previous and previous[0] == key:
            return previous[1]
        normal,flat,bright,bright_flat = _disc_assets(index)
        image = Image.blend(normal,flat,progress/48)
        if hover:
            image = Image.blend(image,Image.blend(bright,bright_flat,progress/48),hover/24)
        result = _qt_image(image)
        self._rendered[index] = (key,result)
        return result

    def paintEvent(self,event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setOpacity(self.entrance_opacity())
        painter.translate(self.width()/2,self.height()/2)
        for index in reversed(range(8)):
            image = self._disc_image(index)
            painter.save()
            painter.scale(self.ring_scale(index),self.ring_scale(index))
            size = image.width()/image.devicePixelRatio()
            painter.drawImage(QPointF(-size/2,-size/2),image)
            painter.restore()
        grey,white,bright_grey,bright_white = _logo_assets()
        key = (round(self._progress*48),round(self._hover[0]*24))
        if not self._logo_rendered or self._logo_rendered[0] != key:
            image = Image.blend(grey,white,key[0]/48)
            if key[1]:
                image = Image.blend(image,Image.blend(bright_grey,bright_white,key[0]/48),key[1]/24)
            self._logo_rendered = (key,_qt_image(image))
        painter.scale(self.ring_scale(0),self.ring_scale(0))
        painter.drawImage(QPointF(-32,-32),self._logo_rendered[1])
