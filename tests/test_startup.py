"""Runtime setup must stay in the main window until verified or retried."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QProcess
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from m68he.qt_gui import MainWindow
from m68he.startup import DependencyPreparation, dependency_signature


class StartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "pyproject.toml").write_text('[project]\nname="fixture"\nversion="1"\n')
        self.environment = patch.dict(os.environ, {
            "XDG_CONFIG_HOME": str(self.root / "config"), "XDG_CACHE_HOME": str(self.root / "cache"),
        })
        self.environment.start()
        self.win = MainWindow()

    def tearDown(self):
        self.win.close()
        self.app.processEvents()
        self.environment.stop()
        self.temp.cleanup()

    def preparation(self, install='print("download concluído")', verify='print("pronto")'):
        return DependencyPreparation(
            self.root, self.win,
            install_command=[sys.executable, "-u", "-c", install],
            verify_command=[sys.executable, "-u", "-c", verify],
        )

    def wait_until(self, condition, timeout=3500):
        for _ in range(timeout // 10):
            if condition():
                return
            QTest.qWait(10)
        self.fail("A condição de inicialização não foi alcançada no prazo")

    def begin(self, preparation):
        self.win.begin_dependency_preparation(self.root, preparation=preparation)
        self.win.show()
        self.app.processEvents()

    def test_loading_becomes_welcome_in_the_same_native_window(self):
        preparation = self.preparation('import time; time.sleep(.15); print("download concluído")')
        self.begin(preparation)
        window_id = self.win.winId()
        self.assertIs(self.win._root_mode_stack.currentWidget(), self.win._startup_screen)
        self.win._enter_workbench(animate=False)
        self.win._show_boot_screen(animate=False)
        self.assertIs(self.win._root_mode_stack.currentWidget(), self.win._startup_screen)
        self.wait_until(lambda: not self.win._startup_pending)
        self.assertTrue(self.win._is_boot_active())
        self.assertEqual(self.win.winId(), window_id)
        self.assertEqual(preparation.marker.read_text().strip(), dependency_signature(self.root))
        self.assertIn("download concluído", preparation.log_path.read_text())

    def test_failed_download_remains_in_loading_and_retry_recovers(self):
        preparation = self.preparation(
            'from pathlib import Path; import sys; p=Path("attempt"); '
            'first=not p.exists(); p.touch(); sys.exit(7 if first else 0)'
        )
        self.begin(preparation)
        self.wait_until(lambda: self.win._startup_screen.retry.isVisible())
        self.assertTrue(self.win._startup_pending)
        self.assertFalse(preparation.marker.exists())
        self.assertFalse(self.win._is_boot_active())
        self.win._startup_screen.retry.click()
        self.wait_until(lambda: not self.win._startup_pending)
        self.assertTrue(self.win._is_boot_active())

    def test_valid_cache_is_verified_without_downloading_again(self):
        preparation = self.preparation('raise RuntimeError("não deve instalar")')
        preparation.marker.parent.mkdir(parents=True)
        preparation.marker.write_text(dependency_signature(self.root))
        self.begin(preparation)
        self.wait_until(lambda: not self.win._startup_pending)
        self.assertNotIn("[install]", preparation.log_path.read_text())

    def test_missing_cached_dependency_is_reinstalled_before_welcome(self):
        preparation = self.preparation(
            'from pathlib import Path; Path("fixed").touch()',
            'from pathlib import Path; import sys; sys.exit(0 if Path("fixed").exists() else 1)',
        )
        preparation.marker.parent.mkdir(parents=True)
        preparation.marker.write_text(dependency_signature(self.root))
        self.begin(preparation)
        self.wait_until(lambda: not self.win._startup_pending)
        self.assertTrue((self.root / "fixed").exists())
        self.assertEqual(preparation.log_path.read_text().count("[verify]"), 2)

    def test_closing_window_cancels_active_download_and_does_not_launch(self):
        preparation = self.preparation('import time; print("baixando"); time.sleep(60)')
        completed = QSignalSpy(preparation.completed)
        self.begin(preparation)
        self.wait_until(lambda: preparation.process.state() == QProcess.ProcessState.Running)
        self.win.close()
        self.app.processEvents()
        self.assertEqual(preparation.process.state(), QProcess.ProcessState.NotRunning)
        self.assertEqual(completed.count(), 0)
        self.assertFalse(preparation.marker.exists())

    def test_close_before_first_event_does_not_start_download_later(self):
        preparation = self.preparation('from pathlib import Path; Path("unexpected-download").touch()')
        self.win.begin_dependency_preparation(self.root, preparation=preparation)
        self.win.close()
        QTest.qWait(100)
        self.assertEqual(preparation.process.state(), QProcess.ProcessState.NotRunning)
        self.assertFalse((self.root / "unexpected-download").exists())

    def test_missing_installer_executable_exposes_retry_in_main_window(self):
        preparation = self.preparation()
        preparation.install_command = [str(self.root / "missing-python")]
        self.begin(preparation)
        self.wait_until(lambda: self.win._startup_screen.retry.isVisible())
        self.assertTrue(self.win._startup_pending)
        self.assertFalse(self.win._is_boot_active())


if __name__ == "__main__":
    unittest.main()
