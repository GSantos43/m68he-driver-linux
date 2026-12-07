"""Bootstrap progress must finish before launch and survive setup failure."""
from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest

from scripts.startup import run


class LoadingProbe:
    def __init__(self):
        self.events = []

    def update(self, message):
        self.events.append(("update", message))

    def close(self):
        self.events.append(("close", None))

    def error(self, log_path):
        self.events.append(("error", log_path))


class StartupTests(unittest.TestCase):
    def run_fixture(self, code, loading):
        with tempfile.TemporaryDirectory() as temp:
            log_path = Path(temp) / "cache" / "startup.log"
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                result = run([sys.executable, "-u", "-c", code], os.environ.copy(), loading, log_path)
            return result, log_path.read_text()

    def test_loading_tracks_setup_until_launch_and_keeps_log(self):
        loading = LoadingProbe()
        result, log = self.run_fixture(
            'print("[M68 HE] Baixando bibliotecas..."); '
            'print("download concluído"); print("[M68 HE] Iniciando..."); print("janela aberta")',
            loading,
        )
        self.assertEqual(result, 0)
        self.assertEqual(loading.events[:2], [("update", "Baixando bibliotecas..."), ("close", None)])
        self.assertNotIn("error", [event[0] for event in loading.events])
        self.assertIn("download concluído", log)
        self.assertIn("janela aberta", log)

    def test_failed_download_closes_loading_and_reports_error(self):
        loading = LoadingProbe()
        result, log = self.run_fixture(
            'import sys; print("[M68 HE] Baixando bibliotecas..."); '
            'print("falha de conexão", file=sys.stderr); sys.exit(7)', loading,
        )
        self.assertEqual(result, 7)
        self.assertEqual([event[0] for event in loading.events], ["update", "close", "error"])
        self.assertIn("falha de conexão", log)

    def test_interrupt_terminates_setup_process(self):
        class InterruptingLoading(LoadingProbe):
            def update(self, message):
                raise KeyboardInterrupt
        loading = InterruptingLoading()
        result, _log = self.run_fixture(
            'import time; print("[M68 HE] Preparando..."); time.sleep(60)', loading,
        )
        self.assertEqual(result, 130)
        self.assertIn(("close", None), loading.events)


if __name__ == "__main__":
    unittest.main()
