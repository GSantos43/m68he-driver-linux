"""OS key events must reach the map without changing the editing selection."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stderr
import io

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit

from m68he.qt_gui import MainWindow


class KeyboardFeedbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"XDG_CONFIG_HOME": str(Path(self.temp.name) / "config")})
        self.environment.start()
        self.win = MainWindow()
        self.win.show()
        self.win._enter_workbench("parameters", animate=False)
        self.win.keyboard.setFocus()
        self.app.processEvents()

    def tearDown(self):
        self.win.close()
        self.app.processEvents()
        self.environment.stop()
        self.temp.cleanup()

    def test_press_hold_and_release_on_reactive_routes(self):
        for route in ("parameters", "basic", "advanced", "macro", "rgb"):
            with self.subTest(route=route):
                self.win.show_page(route, animate=False)
                self.win.keyboard.setFocus()
                self.app.processEvents()
                QTest.keyPress(self.win.keyboard, Qt.Key.Key_A)
                self.assertTrue(self.win.keyboard.key_by_id[43].live_held)
                self.assertEqual(self.win.keyboard.key_by_id[43].live_press_level, 1.0)
                self.assertEqual(self.win.selected_keys, [])
                QTest.qWait(80)
                self.assertTrue(self.win.keyboard.key_by_id[43].live_held)
                QTest.keyRelease(self.win.keyboard, Qt.Key.Key_A)
                self.assertFalse(self.win.keyboard.key_by_id[43].live_held)
                QTest.qWait(280)
                self.assertEqual(self.win.keyboard.key_by_id[43].live_press_level, 0.0)

    def test_typing_in_inputs_does_not_flash_or_change_selection(self):
        for field in (QLineEdit(self.win.keyboard), QPlainTextEdit(self.win.keyboard)):
            field.show()
            field.setFocus()
            self.app.processEvents()
            QTest.keyClicks(field, "a")
            self.assertNotIn(43, self.win.keyboard._held_keys)
            self.assertEqual(self.win.keyboard.key_by_id[43].live_press_level, 0.0)
            self.assertEqual(self.win.selected_keys, [])
            text = field.text() if isinstance(field, QLineEdit) else field.toPlainText()
            self.assertEqual(text, "a")
            field.hide()

    def test_release_after_focus_moves_to_input_clears_held_state(self):
        QTest.keyPress(self.win.keyboard, Qt.Key.Key_A)
        field = QLineEdit(self.win.keyboard)
        field.show()
        field.setFocus()
        self.app.processEvents()
        QTest.keyRelease(field, Qt.Key.Key_A)
        self.assertNotIn(43, self.win.keyboard._held_keys)
        QTest.qWait(280)
        self.assertEqual(self.win.keyboard.key_by_id[43].live_press_level, 0.0)

    def test_read_only_key_tester_keeps_physical_feedback(self):
        field = QPlainTextEdit(self.win.keyboard)
        field.setReadOnly(True)
        field.show()
        field.setFocus()
        self.app.processEvents()
        QTest.keyPress(field, Qt.Key.Key_A)
        self.assertIn(43, self.win.keyboard._held_keys)
        QTest.keyRelease(field, Qt.Key.Key_A)

    def test_deactivation_releases_keys_and_reopening_restores_capture(self):
        QTest.keyPress(self.win.keyboard, Qt.Key.Key_A)
        self.app.sendEvent(self.win, QEvent(QEvent.Type.WindowDeactivate))
        self.assertNotIn(43, self.win.keyboard._held_keys)
        self.win.close()
        self.win.show()
        self.app.processEvents()
        self.win.keyboard.setFocus()
        QTest.keyPress(self.win.keyboard, Qt.Key.Key_S)
        self.assertIn(44, self.win.keyboard._held_keys)
        QTest.keyRelease(self.win.keyboard, Qt.Key.Key_S)

    def test_reopening_uses_widget_filters_without_a_global_application_filter(self):
        self.win.close()
        with patch.object(self.app, "installEventFilter", side_effect=AssertionError("Global filter touches Chromium objects")):
            self.win.show()
            self.app.processEvents()
            QTest.keyPress(self.win.keyboard, Qt.Key.Key_A)
            self.assertIn(43, self.win.keyboard._held_keys)
            QTest.keyRelease(self.win.keyboard, Qt.Key.Key_A)

    def test_new_key_widgets_after_device_load_receive_events(self):
        self.win.keyboard.load(0x110000000064, connected=True)
        self.app.processEvents()
        QTest.keyPress(self.win.keyboard.key_by_id[43], Qt.Key.Key_A)
        self.assertIn(43, self.win.keyboard._held_keys)
        QTest.keyRelease(self.win.keyboard.key_by_id[43], Qt.Key.Key_A)

    def test_web_renderer_failure_restores_native_background(self):
        from PySide6.QtWidgets import QWidget
        placeholder = QWidget()
        self.win.welcome_background.addWidget(placeholder)
        self.win.welcome_background.setCurrentWidget(placeholder)
        self.win._web_pointer_timer.start()
        with redirect_stderr(io.StringIO()):
            self.win._welcome_renderer_terminated("Crashed", 11)
        self.assertIs(self.win.welcome_background.currentWidget(), self.win.welcome_fluid)
        self.assertFalse(self.win._web_pointer_timer.isActive())

    def test_events_from_another_window_do_not_activate_this_keyboard(self):
        other = QLineEdit()
        other.show()
        try:
            self.app.sendEvent(other, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier))
            self.assertNotIn(43, self.win.keyboard._held_keys)
        finally:
            other.close()


if __name__ == "__main__":
    unittest.main()
