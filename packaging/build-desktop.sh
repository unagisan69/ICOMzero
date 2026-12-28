#!/usr/bin/env bash
# Build natively on Debian/Ubuntu ARM64 or AMD64. Cardputer output is unchanged.
set -euo pipefail
umask 022
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
ARCH=$(dpkg --print-architecture)
case "$ARCH" in
    arm64) ELF_MACHINE=183 ;;
    amd64) ELF_MACHINE=62 ;;
    *) echo "Desktop packages support native arm64 and amd64 Linux." >&2; exit 1 ;;
esac
# Never accidentally reuse native helpers from a different architecture.
make -B decoder
python3 - "$ELF_MACHINE" build/icomzero-ft8-decode build/icomzero-ft8-encode <<'PY'
import sys
from pathlib import Path

expected = int(sys.argv[1])
for name in sys.argv[2:]:
    with Path(name).open("rb") as helper:
        header = helper.read(20)
    if (len(header) != 20 or header[:6] != b"\x7fELF\x02\x01"
            or int.from_bytes(header[18:20], "little") != expected):
        raise SystemExit(f"Wrong architecture for native helper: {name}")
PY
VERSION=$(python3 -c 'import sys; sys.path.insert(0,"app"); from version import VERSION; print(VERSION)')
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
STAGE="$WORK/debian/icomzero"
mkdir -p "$STAGE/DEBIAN"
export STAGE APP_INSTALL_DIR=/usr/lib/icomzero INSTALL_PREFIX=/usr
# Shared sources, helpers, datasets and notices; use the standard desktop prefix.
bash packaging/stage.sh
rm "$STAGE/usr/bin/icomzero"
install -m 755 packaging/desktop/icomzero "$STAGE/usr/bin/icomzero"
install -D -m 644 packaging/desktop/icomzero.desktop "$STAGE/usr/share/applications/icomzero.desktop"
install -D -m 644 packaging/icon.png "$STAGE/usr/share/icons/hicolor/48x48/apps/icomzero.png"
printf 'desktop\n' > "$STAGE/usr/lib/icomzero/desktop-platform"
# Derive the native library version dependencies from the exact staged ELFs.
# Ubuntu releases can introduce new symbol versions even in standard C maths.
cat > "$WORK/debian/control" <<'CONTROL'
Source: icomzero
Section: hamradio
Priority: optional
Maintainer: unagisan69

Package: icomzero
Architecture: any
Description: ICOMzero desktop
CONTROL
SHLIBS=$(cd "$WORK" && dpkg-shlibdeps -O \
    -e"debian/icomzero$APP_INSTALL_DIR/icomzero-ft8-decode" \
    -e"debian/icomzero$APP_INSTALL_DIR/icomzero-ft8-encode")
NATIVE_DEPENDS=$(printf '%s\n' "$SHLIBS" | sed -n 's/^shlibs:Depends=//p')
if [ -z "$NATIVE_DEPENDS" ]; then
    echo "Could not determine native library dependencies." >&2
    exit 1
fi
cat > "$STAGE/DEBIAN/control" <<CONTROL
Package: icomzero
Version: $VERSION
Architecture: $ARCH
Maintainer: unagisan69
Section: hamradio
Priority: optional
X-ICOMzero-Platform: desktop
Depends: $NATIVE_DEPENDS, python3, python3-tk, python3-pil, python3-pil.imagetk, python3-numpy, python3-paho-mqtt, fonts-dejavu-core, iw, sudo, alsa-utils, libasound2-plugins, pipewire-pulse | pulseaudio, libnotify-bin
Homepage: https://github.com/unagisan69/ICOMzero
Description: Network radio, CW, FT8/FT4 and logbook for Linux desktops
 Native tabbed desktop interface using the direct radio protocols.
CONTROL
chmod 755 "$STAGE" "$STAGE/DEBIAN"
umask 022
OUTPUT="$ROOT/build/icomzero-desktop_${VERSION}-1_${ARCH}.deb"
dpkg-deb --root-owner-group --build "$STAGE" "$OUTPUT"
printf 'Built %s\n' "$OUTPUT"
