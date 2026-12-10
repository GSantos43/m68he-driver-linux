import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
from PySide6.QtCore import QPoint,Qt
from PySide6.QtGui import QImage,QPainter
from PySide6.QtWidgets import QApplication,QMainWindow,QWidget,QGraphicsOpacityEffect
from m68he.startup import LogoSplash,StartupTransition


class SplashTransitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.window=QMainWindow();self.window.resize(800,600)
        self.window.setCentralWidget(QWidget())
        self.window._welcome_web=None
        self.transition=StartupTransition(self.window)

    def tearDown(self):
        self.transition._ready_timer.stop()
        self.transition._fade.stop()
        self.transition.splash._sequence.stop()
        self.window.close()

    def test_first_card_is_small_and_same_window_expands(self):
        t=self.transition;t.start();t.splash._sequence.stop()
        t.splash._intro=1;t._clip_card()
        native=self.window.winId()
        self.assertEqual(self.window.mask().boundingRect().width(),120)
        self.assertTrue(t.content.isHidden())
        self.assertFalse(t.splash.isWindow())
        t.splash._expansion=.5;t._clip_card()
        self.assertTrue(120 < self.window.mask().boundingRect().width() < 800)
        t.splash._expansion=1;t._expanded()
        self.assertTrue(self.window.mask().isEmpty())
        self.assertFalse(t.content.isHidden())
        self.assertEqual(native,self.window.winId())
        self.assertFalse(self.window.findChildren(QGraphicsOpacityEffect))

    def test_splash_does_not_paint_full_card_before_expansion(self):
        splash=self.transition.splash;splash._intro=1
        image=QImage(splash.size(),QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter=QPainter(image)
        try: splash.render(painter,QPoint(),renderFlags=QWidget.RenderFlag.DrawChildren)
        finally: painter.end()
        self.assertEqual(image.pixelColor(10,10).alpha(),0)
        self.assertGreater(image.pixelColor(400,300).alpha(),0)
        image.save('/tmp/m68-splash-small.png')

    def test_logo_fades_first_then_background_and_reveal_runs_once(self):
        t=self.transition
        t._fade_frame(.35)
        self.assertEqual(t.splash._logo_opacity,0)
        self.assertGreater(t.splash._surface_opacity,0)
        t._fade_frame(1)
        self.assertEqual(t.splash._surface_opacity,0)
        t.reveal();t._fade.stop();t._finish()
        t.reveal()
        self.assertTrue(t._done)
        self.assertTrue(t.splash.isHidden())
        self.assertEqual(self.window.windowOpacity(),1)
