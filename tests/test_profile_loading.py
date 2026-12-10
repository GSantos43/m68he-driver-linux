import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtTest import QTest
from m68he.profile_loading import ProfileLoadingOverlay
from m68he.themes import THEMES


class ProfileLoadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QWidget()
        self.window.resize(800, 600)
        self.window.show()
        self.overlay = ProfileLoadingOverlay(self.window)

    def tearDown(self):
        self.window.close()

    def test_progress_success_and_timer_lifecycle(self):
        self.overlay.begin('apply', 'Coding')
        self.app.processEvents()
        self.assertTrue(self.overlay.isVisible())
        self.assertTrue(self.overlay.spinner.timer.isActive())
        self.overlay.set_progress('Verificando gravações', 3, 4)
        self.assertEqual(self.overlay.progress_value, 75)
        self.overlay.finish()
        self.assertEqual(self.overlay.progress_value, 100)
        QTest.qWait(1100)
        self.assertFalse(self.overlay.isVisible())
        self.assertFalse(self.overlay.spinner.timer.isActive())

    def test_failure_stops_loading_without_showing_a_card(self):
        self.overlay.begin('apply', 'Coding')
        self.overlay.finish('Teclado desconectado. Backup preservado.')
        QTest.qWait(280)
        self.assertFalse(self.overlay.isVisible())
        self.assertFalse(self.overlay.busy)
        self.assertIn('Backup preservado', self.overlay.last_error)
        self.assertFalse(self.overlay.spinner.timer.isActive())

    def test_overlay_follows_resize_and_renders_in_every_theme(self):
        self.overlay.begin('capture', 'Trabalho')
        for theme in THEMES:
            self.overlay.set_theme(theme)
            self.window.resize(900, 650)
            self.app.processEvents()
            self.assertEqual(self.overlay.size(), self.window.size())
            self.assertFalse(self.overlay.grab().isNull())

    def test_progress_controls_growth_without_autonomous_breathing(self):
        spinner = self.overlay.spinner
        spinner.set_reduced_motion(True)
        self.overlay.begin('apply', 'Coding')
        self.assertEqual(spinner.ring_scale(0), 1)
        self.overlay.set_progress('Verificando', 1, 2)
        scales = [spinner.ring_scale(i) for i in range(8)]
        self.assertTrue(all(1 < scale < 1.4 for scale in scales))
        QTest.qWait(100)
        self.assertEqual(scales, [spinner.ring_scale(i) for i in range(8)])
        self.overlay.set_progress('Concluído', 1, 1)
        self.assertTrue(all(abs(spinner.ring_scale(i)-1.4) < 1e-8 for i in range(8)))
        self.assertFalse(spinner.timer.isActive())

    def test_progress_is_smoothed_and_new_operation_cancels_completion(self):
        spinner = self.overlay.spinner
        self.overlay.begin('apply', 'Coding')
        spinner.set_progress(.8)
        self.assertEqual(spinner._progress, 0)
        spinner._advance_progress(.1)
        self.assertTrue(0 < spinner._progress < .8)
        spinner._advance_progress(1)
        self.assertEqual(spinner._progress, .8)
        self.overlay.finish()
        self.overlay.begin('apply', 'Outro')
        QTest.qWait(1000)
        self.assertTrue(self.overlay.busy)
        self.assertTrue(self.overlay.isVisible())
        self.assertEqual(spinner._progress, 0)

    def test_only_one_orb_is_visible_and_background_is_captured(self):
        from PySide6.QtWidgets import QLabel, QProgressBar, QPushButton
        from m68he.profile_loading import LoadingSpinner
        self.overlay.begin('apply', 'Coding')
        self.app.processEvents()
        self.assertEqual(len(self.overlay.findChildren(LoadingSpinner)),1)
        self.assertFalse(self.overlay.findChildren(QLabel))
        self.assertFalse(self.overlay.findChildren(QProgressBar))
        self.assertFalse(self.overlay.findChildren(QPushButton))
        self.assertFalse(hasattr(self.overlay,'card'))
        self.assertFalse(self.overlay._backdrop.isNull())
        self.overlay.hide()
        self.assertTrue(self.overlay._backdrop.isNull())

    def test_path_animation_matches_four_second_cycle(self):
        from m68he.path_loader import worm_offset
        self.assertAlmostEqual(worm_offset(0), 10, places=2)
        self.assertAlmostEqual(worm_offset(.25), 295, places=2)
        self.assertAlmostEqual(worm_offset(1), 1165, places=2)
        self.overlay.begin('apply', 'Coding')
        QTest.qWait(50)
        self.assertGreater(self.overlay.spinner._phase, 0)

    def test_blur_and_loader_share_fade_out(self):
        self.overlay.begin('apply', 'Coding')
        self.overlay.spinner.grab()  # Warm raster assets before measuring the animation.
        self.overlay._start_fade_out()
        QTest.qWait(100)
        self.assertTrue(self.overlay.isVisible())
        self.assertFalse(self.overlay._backdrop.isNull())
        self.assertTrue(0 < self.overlay.spinner._exit_opacity < 1)
        QTest.qWait(180)
        self.assertFalse(self.overlay.isVisible())
        self.assertTrue(self.overlay._backdrop.isNull())

    def test_loading_fades_in_before_growth_advances(self):
        import time
        self.overlay.begin('apply', 'Coding')
        spinner = self.overlay.spinner
        spinner._started = time.monotonic()
        self.assertLess(spinner.entrance_opacity(), .1)
        spinner.set_progress(1)
        spinner._tick()
        self.assertEqual(spinner._progress, 0)
        spinner._started = time.monotonic()-.3
        self.assertEqual(spinner.entrance_opacity(), 1)
