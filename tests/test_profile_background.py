import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from m68he.profile_background import ProfileBackgroundPage, normalize_background
from m68he.saved_profiles import save_profile, load_profiles
from m68he.keymap import VISIBLE_SYSTEMS, VISIBLE_LAYERS
from m68he.themes import THEMES


class ProfileBackgroundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def snapshot(self):
        return {'travel': {'1': 120}, 'maps': {f'{int(s)}:{int(l)}': {'1': 4} for s, _ in VISIBLE_SYSTEMS for l, _, _ in VISIBLE_LAYERS}}

    def test_metadata_roundtrip_and_hardware_refresh_preserve_background(self):
        with tempfile.TemporaryDirectory() as directory, patch('m68he.saved_profiles.profile_directory', return_value=Path(directory)):
            background = {'kind': 'matrix', 'reduced_motion': True}
            profile = save_profile('Coding', self.snapshot(), background=background)
            save_profile('Coding atualizado', self.snapshot(), profile['id'])
            self.assertEqual(load_profiles()[0]['background'], background)

    def test_legacy_profile_loads_without_background(self):
        with tempfile.TemporaryDirectory() as directory, patch('m68he.saved_profiles.profile_directory', return_value=Path(directory)):
            profile = save_profile('Antigo', self.snapshot())
            del profile['background']
            (Path(directory)/(profile['id']+'.json')).write_text(json.dumps(profile))
            self.assertEqual(load_profiles()[0]['background']['kind'], 'none')

    def test_unknown_background_falls_back_safely(self):
        self.assertEqual(normalize_background({'kind': 'external-url', 'reduced_motion': 'false'}), {'kind': 'none', 'reduced_motion': False})

    def test_timer_only_runs_for_visible_animated_matrix(self):
        page = ProfileBackgroundPage()
        try:
            page.set_background({'kind': 'matrix'})
            self.assertFalse(page._timer.isActive())
            page.show()
            self.app.processEvents()
            self.assertTrue(page._timer.isActive())
            page.hide()
            self.assertFalse(page._timer.isActive())
            page.show()
            page.set_background({'kind': 'matrix', 'reduced_motion': True})
            phase = page._phase
            self.assertFalse(page._timer.isActive())
            self.app.processEvents()
            self.assertEqual(page._phase, phase)
            page.set_background({'kind': 'focus'})
            self.assertFalse(page._timer.isActive())
        finally:
            page.close()

    def test_every_theme_renders_all_options(self):
        page = ProfileBackgroundPage()
        try:
            page.resize(600, 400)
            for theme in THEMES:
                page.set_theme(theme)
                for kind in ('none','matrix','focus'):
                    page.set_background({'kind': kind, 'reduced_motion': True})
                    self.assertFalse(page.grab().isNull())
        finally:
            page.close()

    def test_shared_pages_do_not_run_independent_animations(self):
        page = ProfileBackgroundPage()
        try:
            page.set_background({'kind': 'matrix'})
            page.set_shared_background(True)
            page.show()
            self.app.processEvents()
            self.assertFalse(page._timer.isActive())
            self.assertFalse(page.testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent))
        finally:
            page.close()

    def test_global_animation_does_not_reset_on_resize(self):
        page = ProfileBackgroundPage(global_canvas=True)
        try:
            page.set_background({'kind': 'matrix'})
            page._phase = 123.25
            page.resize(1200, 800)
            page.grab()
            self.assertEqual(page._phase, 123.25)
            page.resize(1400, 900)
            page.grab()
            self.assertEqual(page._phase, 123.25)
        finally:
            page.close()

    def test_background_fades_in_when_visible_and_respects_reduced_motion(self):
        from PySide6.QtTest import QTest
        page = ProfileBackgroundPage(global_canvas=True)
        try:
            page.resize(600, 400)
            page.show()
            self.app.processEvents()
            page.set_background({'kind': 'matrix', 'reduced_motion': False})
            self.assertTrue(page.is_fading())
            self.assertLess(page._bg_opacity, 1.0)
            QTest.qWait(430)
            self.assertFalse(page.is_fading())
            self.assertEqual(page._bg_opacity, 1.0)

            page.set_background({'kind': 'focus', 'reduced_motion': True})
            self.assertFalse(page.is_fading())
            self.assertEqual(page._bg_opacity, 1.0)
        finally:
            page.close()
