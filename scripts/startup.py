#!/usr/bin/env python3
"""Show bootstrap progress using system tools, before Qt is installed."""
from __future__ import annotations

from collections import deque
import html
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "[M68 HE] "


class Loading:
    def __init__(self) -> None:
        self.message = "Preparando o aplicativo…"
        self.dialog: subprocess.Popen[str] | None = None
        self.stopped = threading.Event()
        self.spinner: threading.Thread | None = None
        if shutil.which("zenity") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            try:
                self.dialog = subprocess.Popen(
                    ["zenity", "--progress", "--pulsate", "--auto-close", "--no-cancel",
                     "--title=M68 HE Control", "--width=430",
                     "--text=Preparando o aplicativo…\nAguarde enquanto as bibliotecas são verificadas e baixadas."],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, text=True,
                )
            except OSError:
                pass
        if sys.stderr.isatty():
            self.spinner = threading.Thread(target=self._spin, daemon=True)
            self.spinner.start()

    def _spin(self) -> None:
        frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        i = 0
        while not self.stopped.wait(.1):
            if self.dialog is None or self.dialog.poll() is not None:
                print(f"\r\033[K{frames[i % len(frames)]} {self.message}", end="", file=sys.stderr, flush=True)
                i += 1

    def update(self, message: str) -> None:
        self.message = message
        if self.dialog is not None and self.dialog.poll() is None and self.dialog.stdin:
            try:
                self.dialog.stdin.write(f"# {html.escape(message)}\n")
                self.dialog.stdin.flush()
            except (BrokenPipeError, OSError):
                pass

    def close(self) -> None:
        self.stopped.set()
        if self.spinner:
            self.spinner.join(timeout=1)
            print("\r\033[K", end="", file=sys.stderr, flush=True)
            self.spinner = None
        if self.dialog is not None:
            if self.dialog.stdin:
                try:
                    self.dialog.stdin.write("100\n")
                    self.dialog.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
            try:
                self.dialog.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.dialog.terminate()
                self.dialog.wait(timeout=2)
            self.dialog = None

    def error(self, log_path: Path) -> None:
        if shutil.which("zenity") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            subprocess.run(
                ["zenity", "--error", "--title=M68 HE Control", "--width=440",
                 "--text=Não foi possível preparar o aplicativo.\n"
                 "Confira a conexão com a internet e tente novamente.\n\n"
                 f"Detalhes: {html.escape(str(log_path))}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            )


def run(command: list[str], env: dict[str, str], loading: Loading, log_path: Path) -> int:
    """Keep the app gated by bootstrap success; retain diagnostic output."""
    tail: deque[str] = deque(maxlen=18)
    launched = False
    proc: subprocess.Popen[str] | None = None
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("w", encoding="utf-8") as log:
            proc = subprocess.Popen(
                command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, errors="replace",
                bufsize=1, start_new_session=True,
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                log.write(line)
                log.flush()
                tail.append(line)
                if line.startswith(PREFIX):
                    message = line.removeprefix(PREFIX).strip()
                    if message.startswith("Iniciando"):
                        launched = True
                        loading.close()
                    else:
                        loading.update(message)
                    print(line, end="", flush=True)
                elif launched:
                    print(line, end="", flush=True)
            code = proc.wait()
    except (KeyboardInterrupt, OSError) as exc:
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
        print(f"Inicialização interrompida: {exc}", file=sys.stderr)
        return 130 if isinstance(exc, KeyboardInterrupt) else 1
    finally:
        if proc is not None and proc.stdout is not None:
            proc.stdout.close()
        loading.close()
    if code and not launched:
        print("".join(tail), file=sys.stderr, end="")
        print(f"Log da preparação: {log_path}", file=sys.stderr)
        loading.error(log_path)
    return code


def main() -> int:
    env = os.environ.copy()
    env["M68HE_LOADING_ACTIVE"] = "1"
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    loading = Loading()
    def interrupted(_signum, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    return run(["bash", str(ROOT / "iniciar.sh"), *sys.argv[1:]], env, loading,
               cache / "m68he-control" / "startup.log")


if __name__ == "__main__":
    raise SystemExit(main())
