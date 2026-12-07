#!/usr/bin/env python3
"""Dev-mode runner for M68 HE Control with live auto-reload on file changes.

Runs directly against ``src/m68he`` (via PYTHONPATH) without reinstalling the
package or rebuilding the .deb bundle. Watches ``.py``, ``.qss``, ``.json``,
``.svg``, and ``.png`` files under ``src/m68he`` and restarts the GUI window
whenever a change is saved.
"""

from __future__ import annotations

import os
from pathlib import Path
import py_compile
import signal
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
WATCH_DIR = SRC_DIR / "m68he"
WATCH_EXTS = {".py", ".qss", ".json", ".svg", ".png"}
POLL_INTERVAL = 0.30
DEBOUNCE_SECONDS = 0.25


def snapshot_files() -> dict[Path, tuple[int, int]]:
    state: dict[Path, tuple[int, int]] = {}
    if not WATCH_DIR.exists():
        return state
    for path in WATCH_DIR.rglob("*"):
        if "__pycache__" in path.parts:
            continue
        if not path.is_file():
            continue
        if path.suffix.lower() not in WATCH_EXTS:
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        state[path] = (st.st_mtime_ns, st.st_size)
    return state


def diff_snapshots(
    old: dict[Path, tuple[int, int]],
    new: dict[Path, tuple[int, int]],
) -> list[Path]:
    changed: list[Path] = []
    for path, meta in new.items():
        if old.get(path) != meta:
            changed.append(path)
    for path in old:
        if path not in new:
            changed.append(path)
    return sorted(changed)


def check_syntax(paths: list[Path]) -> str | None:
    for path in paths:
        if path.suffix.lower() != ".py" or not path.exists():
            continue
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            return str(exc)
    return None


def start_app(extra_args: list[str]) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{SRC_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(SRC_DIR)
    )
    env["PYTHONUNBUFFERED"] = "1"
    cmd = [sys.executable, "-m", "m68he.qt_gui", *extra_args]
    print(f"[dev] Iniciando M68 HE Control ({SRC_DIR})...", flush=True)
    return subprocess.Popen(cmd, cwd=str(ROOT), env=env)


def stop_app(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=2.5)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            pass


def main() -> int:
    extra_args = sys.argv[1:]
    running = True

    def _handle_signal(_signum: int, _frame: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    prev_state = snapshot_files()
    proc: subprocess.Popen[bytes] | None = start_app(extra_args)
    exit_reported = False

    print(
        f"[dev] Monitorando {WATCH_DIR} ({', '.join(sorted(WATCH_EXTS))}). "
        "Salve qualquer arquivo para recarregar automaticamente.",
        flush=True,
    )

    try:
        while running:
            time.sleep(POLL_INTERVAL)

            if proc is not None and proc.poll() is not None and not exit_reported:
                code = proc.returncode
                print(
                    f"[dev] App encerrado (exit={code}). "
                    "Aguardando alterações para reabrir...",
                    flush=True,
                )
                exit_reported = True

            cur_state = snapshot_files()
            changed = diff_snapshots(prev_state, cur_state)
            if not changed:
                continue

            # Debounce multi-file or atomic editor saves
            time.sleep(DEBOUNCE_SECONDS)
            cur_state = snapshot_files()
            changed = diff_snapshots(prev_state, cur_state)
            prev_state = cur_state
            if not changed:
                continue

            rel_names = ", ".join(str(p.relative_to(ROOT)) for p in changed[:5])
            if len(changed) > 5:
                rel_names += f" (+{len(changed) - 5})"
            print(f"[dev] Alteração detectada: {rel_names}", flush=True)

            syntax_err = check_syntax(changed)
            if syntax_err is not None:
                print(
                    f"[dev] Erro de sintaxe (mantendo janela atual):\n{syntax_err}",
                    flush=True,
                )
                continue

            stop_app(proc)
            proc = start_app(extra_args)
            exit_reported = False
    finally:
        print("[dev] Encerrando modo dev...", flush=True)
        stop_app(proc)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
