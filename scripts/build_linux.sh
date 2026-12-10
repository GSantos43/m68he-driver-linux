#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="0.9.5"

if [[ -z "${M68_BUILD_PYTHON:-}" && ! -x .venv/bin/python ]]; then
  if ! python3 -m venv .venv 2>/dev/null; then
    rm -rf .venv
    python3 -m venv --without-pip .venv
    python3 -m pip --python .venv/bin/python install --upgrade pip setuptools wheel
  fi
fi

BUILD_PYTHON="${M68_BUILD_PYTHON:-.venv/bin/python}"
"$BUILD_PYTHON" -m pip install --no-build-isolation .
"$BUILD_PYTHON" -m PyInstaller \
  --noconfirm \
  --clean \
  --onedir \
  --windowed \
  --paths src \
  --collect-data m68he \
  --hidden-import hidraw \
  --hidden-import PIL.ImageSequence \
  --hidden-import PySide6.QtWebEngineCore \
  --hidden-import PySide6.QtWebEngineWidgets \
  --collect-all PySide6.QtWebEngineCore \
  --collect-all PySide6.QtWebEngineWidgets \
  --name M68HE-Control \
  launcher.py

if ! command -v dpkg-deb >/dev/null; then
  echo "dpkg-deb is required to create the .deb installer" >&2
  exit 1
fi

arch="$(dpkg --print-architecture)"
stage="build/deb/m68he-control"
rm -rf "$stage"
mkdir -p \
  "$stage/opt/m68he-control" \
  "$stage/usr/bin" \
  "$stage/usr/share/applications" \
  "$stage/usr/share/icons/hicolor/256x256/apps" \
  "$stage/usr/share/icons/hicolor/scalable/apps" \
  "$stage/lib/udev/rules.d" \
  "$stage/DEBIAN"

cp -a dist/M68HE-Control/. "$stage/opt/m68he-control/"
ln -s /opt/m68he-control/M68HE-Control "$stage/usr/bin/m68he-control"
cp packaging/70-m68he.rules "$stage/lib/udev/rules.d/"
cp packaging/m68he-control.desktop "$stage/usr/share/applications/"
cp src/m68he/assets/m68he-control.png "$stage/usr/share/icons/hicolor/256x256/apps/m68he-control.png"
cp src/m68he/assets/m68he-control.svg "$stage/usr/share/icons/hicolor/scalable/apps/m68he-control.svg"

cat > "$stage/DEBIAN/control" <<EOF
Package: m68he-control
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${arch}
Maintainer: M68 HE Control <local@localhost>
Depends: libc6, libx11-6, libxkbcommon-x11-0, libgl1, libegl1, libdbus-1-3, libfontconfig1, libxcb-cursor0
Recommends: udev
Description: Desktop control and diagnostics for FURYCUBE M68 HE
 Local Qt/HID application for main RGB lighting, per-key actuation, and
 Rapid Trigger on the BY Tech / FURYCUBE M68 HE (USB 372E:10A3).
EOF

cat > "$stage/DEBIAN/postinst" <<'EOF'
#!/usr/bin/env bash
set -e
if command -v udevadm >/dev/null 2>&1; then
  udevadm control --reload-rules >/dev/null 2>&1 || true
  udevadm trigger --subsystem-match=hidraw >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
exit 0
EOF

cat > "$stage/DEBIAN/postrm" <<'EOF'
#!/usr/bin/env bash
set -e
if command -v udevadm >/dev/null 2>&1; then
  udevadm control --reload-rules >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
exit 0
EOF

chmod 0755 "$stage/DEBIAN/postinst" "$stage/DEBIAN/postrm"
chmod 0644 "$stage/lib/udev/rules.d/70-m68he.rules" "$stage/usr/share/applications/m68he-control.desktop"

deb_out="dist/m68he-control_${VERSION}_${arch}.deb"
dpkg-deb --threads-max=2 -Zgzip -z6 --root-owner-group --build "$stage" "$deb_out"
echo "Pacote Linux gerado: $deb_out"
