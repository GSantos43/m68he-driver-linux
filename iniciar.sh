#!/usr/bin/env bash
# Prepara as dependências no diretório do projeto e inicia a interface.
set -euo pipefail
cd "$(dirname "$0")"

if [[ "$(uname -s)" != Linux ]]; then
  echo 'Este inicializador é para Linux; consulte o README para Windows.' >&2
  exit 1
fi
if ! command -v python3 >/dev/null; then
  echo 'Python 3.10 ou superior é necessário para iniciar o aplicativo.' >&2
  exit 1
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || {
  echo 'Python 3.10 ou superior é necessário para iniciar o aplicativo.' >&2
  exit 1
}

# The loader uses only Python's standard library and the system dialog, so it
# can show progress even when PySide6 has not been downloaded yet.
if [[ "${M68HE_LOADING_ACTIVE:-}" != 1 ]]; then
  exec python3 scripts/startup.py "$@"
fi

if [[ ! -x .venv/bin/python ]]; then
  echo '[M68 HE] Preparando a primeira inicialização...'
  if ! python3 -m venv .venv; then
    echo '[M68 HE] Preparando ambiente local alternativo...'
    python3 -m venv --without-pip .venv
  fi
fi
if ! .venv/bin/python -m pip --version >/dev/null 2>&1; then
  echo '[M68 HE] Preparando o instalador de bibliotecas...'
  bootstrap="$(mktemp)"
  trap 'rm -f "$bootstrap"' EXIT
  .venv/bin/python -c 'import sys, urllib.request; urllib.request.urlretrieve("https://bootstrap.pypa.io/get-pip.py", sys.argv[1])' "$bootstrap"
  .venv/bin/python "$bootstrap"
  rm -f "$bootstrap"
  trap - EXIT
fi

echo '[M68 HE] Verificando bibliotecas do aplicativo...'
signature="$(.venv/bin/python -c 'import hashlib; print("editable-v1:" + hashlib.sha256(open("pyproject.toml", "rb").read()).hexdigest())')"
if [[ ! -f .venv/.m68he-deps ]] || [[ "$(cat .venv/.m68he-deps)" != "$signature" ]]; then
  echo '[M68 HE] Baixando e instalando bibliotecas...'
  .venv/bin/python -m pip install -e '.[web]'
  printf '%s\n' "$signature" > .venv/.m68he-deps
fi

# Qt's X11 plugin needs libxcb-cursor. Debian/Ubuntu can supply it without
# changing the system by extracting the distribution package into this project.
echo '[M68 HE] Verificando bibliotecas gráficas...'
qt_plugin="$(.venv/bin/python -c 'import pathlib, PySide6; print(pathlib.Path(PySide6.__file__).parent / "Qt/plugins/platforms/libqxcb.so")')"
lib_dir="$(find .local-libs/extracted -name libxcb-cursor.so.0 -print -quit 2>/dev/null || true)"
if [[ -n "$lib_dir" ]]; then
  lib_dir="$(cd "$(dirname "$lib_dir")" && pwd)"
  export LD_LIBRARY_PATH="$lib_dir${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
if [[ -f "$qt_plugin" ]] && ldd "$qt_plugin" | grep -q 'libxcb-cursor.so.0 => not found'; then
  if ! command -v apt-get >/dev/null || ! command -v dpkg-deb >/dev/null; then
    echo 'Qt precisa de libxcb-cursor. Instale a biblioteca pelo gerenciador de pacotes da sua distribuição.' >&2
    exit 1
  fi
  echo '[M68 HE] Baixando biblioteca da interface gráfica...'
  mkdir -p .local-libs/extracted
  (cd .local-libs && apt-get download libxcb-cursor0)
  package="$(find .local-libs -maxdepth 1 -name 'libxcb-cursor0_*.deb' -print -quit)"
  if [[ -z "$package" ]]; then
    echo 'Não foi possível baixar libxcb-cursor0. Verifique os repositórios APT.' >&2
    exit 1
  fi
  dpkg-deb -x "$package" .local-libs/extracted
  library="$(find .local-libs/extracted -name libxcb-cursor.so.0 -print -quit)"
  if [[ -z "$library" ]]; then
    echo 'O pacote baixado não contém libxcb-cursor.so.0.' >&2
    exit 1
  fi
  lib_dir="$(cd "$(dirname "$library")" && pwd)"
  export LD_LIBRARY_PATH="$lib_dir${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
if [[ -f "$qt_plugin" ]] && ldd "$qt_plugin" | grep -q 'not found'; then
  echo 'Ainda faltam bibliotecas gráficas do sistema:' >&2
  ldd "$qt_plugin" | grep 'not found' >&2
  exit 1
fi

echo '[M68 HE] Concluindo verificação das bibliotecas...'
.venv/bin/python -c 'from PySide6 import QtWidgets, QtWebEngineWidgets; from PIL import Image; import m68he.transport'

if [[ "${1:-}" == "--dev" ]]; then
  shift
  echo '[M68 HE] Iniciando modo de desenvolvimento...'
  exec .venv/bin/python scripts/dev.py "$@"
fi
echo '[M68 HE] Iniciando...'
exec .venv/bin/m68he-gui "$@"
