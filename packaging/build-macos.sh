#!/bin/bash
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
    echo 'Build this preview natively on an Apple Silicon Mac.' >&2
    exit 1
fi
MACOS_PYTHON=${MACOS_PYTHON:-python3}
"$MACOS_PYTHON" -c 'import tkinter, numpy, PIL, sounddevice, certifi, PyInstaller'
# A flattened fallback cannot promise Liquid Glass/OS tint support.
if [ "${MACOS_LEGACY_ICON:-0}" = 1 ]; then
    echo 'Legacy development icon selected: OS glass/tint is not validated.' >&2
    unset MACOS_ICON_RESOURCES
else
    MACOS_ICON_RESOURCES=$(mktemp -d "${TMPDIR:-/tmp}/icomzero-icon.XXXXXX")
    export MACOS_ICON_RESOURCES
    "$MACOS_PYTHON" packaging/macos/compile_icon.py "$MACOS_ICON_RESOURCES"
fi
make -B decoder
for helper in build/icomzero-ft8-decode build/icomzero-ft8-encode; do
    lipo "$helper" -verify_arch arm64
done
MACOS_WORK=$(mktemp -d "${TMPDIR:-/tmp}/icomzero-macos.XXXXXX")
"$MACOS_PYTHON" -m PyInstaller --noconfirm --clean --distpath "$MACOS_WORK/dist" --workpath "$MACOS_WORK/pyinstaller" packaging/macos/ICOMzero.spec
if [ -n "${MACOS_ICON_RESOURCES:-}" ]; then
    "$MACOS_PYTHON" - "$MACOS_WORK/dist/ICOMzero.app" <<'PYICON'
import plistlib,sys
from pathlib import Path
app=Path(sys.argv[1])
with (app/'Contents/Info.plist').open('rb') as stream:
    info=plistlib.load(stream)
assert info.get('CFBundleIconName')=='AppIcon', 'Layered icon metadata missing'
assert (app/'Contents/Resources/Assets.car').is_file(), 'Layered icon catalog missing'
PYICON
fi
# File-provider folders can attach Finder metadata to copied resources.
# Strip it from this generated bundle before signing; never touch source files.
xattr -cr "$MACOS_WORK/dist/ICOMzero.app"
codesign --force --deep --sign "${MACOS_CODESIGN_IDENTITY:--}" --entitlements packaging/macos/entitlements.plist "$MACOS_WORK/dist/ICOMzero.app"
codesign --verify --deep --strict "$MACOS_WORK/dist/ICOMzero.app"
VERSION=$("$MACOS_PYTHON" -c 'import sys; sys.path.insert(0,"app"); from version import VERSION; print(VERSION)')
mkdir -p build/macos "$MACOS_WORK/dmg-root"
# ditto replaces only this build's app, never a user's installed application.
ditto --norsrc --noextattr "$MACOS_WORK/dist/ICOMzero.app" "$MACOS_WORK/dmg-root/ICOMzero.app"
ln -sfn /Applications "$MACOS_WORK/dmg-root/Applications"
hdiutil create -ov -volname ICOMzero -srcfolder "$MACOS_WORK/dmg-root" -format UDZO "build/macos/ICOMzero_${VERSION}_macos_arm64.dmg"
(cd build/macos && shasum -a 256 "ICOMzero_${VERSION}_macos_arm64.dmg" > SHA256SUMS)
"$MACOS_PYTHON" - "$MACOS_WORK/dist" <<'PYREF'
import sys,shutil
from pathlib import Path
link=Path('build/macos/dist')
if link.is_symlink():link.unlink()
elif link.exists():shutil.rmtree(link)
link.symlink_to(sys.argv[1],target_is_directory=True)
PYREF
printf 'Built %s\n' "build/macos/ICOMzero_${VERSION}_macos_arm64.dmg"
