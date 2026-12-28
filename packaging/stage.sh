#!/bin/sh
set -eu
chmod 755 "$STAGE"
install -D -m 755 app/icomzero "$STAGE$APP_INSTALL_DIR/icomzero"
install -m 644 vendor/natural-earth/land.json "$STAGE$APP_INSTALL_DIR/land.json"
install -D -m 644 vendor/natural-earth/README.md "$STAGE/usr/share/doc/icomzero/natural-earth-README.md"
install -m 644 app/*.py app/radios.json "$STAGE$APP_INSTALL_DIR/"
install -m 644 vendor/us-states/states.sqlite3 "$STAGE$APP_INSTALL_DIR/states.sqlite3"
install -D -m 644 vendor/us-states/README.md "$STAGE/usr/share/doc/icomzero/us-states-README.md"
install -m 644 vendor/country-files/cty.dat "$STAGE$APP_INSTALL_DIR/cty.dat"
install -D -m 644 vendor/country-files/LICENSE "$STAGE/usr/share/doc/icomzero/country-files-LICENSE"
install -m 644 vendor/country-files/README.md "$STAGE/usr/share/doc/icomzero/country-files-README.md"
install -m 755 build/icomzero-ft8-decode build/icomzero-ft8-encode "$STAGE$APP_INSTALL_DIR/"
install -D -m 644 vendor/ft8_lib/LICENSE "$STAGE/usr/share/doc/icomzero/ft8_lib-LICENSE"
install -D -m 644 vendor/ft8_lib/fft/COPYING "$STAGE/usr/share/doc/icomzero/kissfft-COPYING"
install -D -m 644 vendor/ft8_lib/fft/LICENSES/BSD-3-Clause "$STAGE/usr/share/doc/icomzero/kissfft-LICENSE"
install -D -m 644 docs/meshcore-updater-LICENSE "$STAGE/usr/share/doc/icomzero/meshcore-updater-LICENSE"
install -D -m 644 LICENSE "$STAGE/usr/share/doc/icomzero/copyright"
install -D -m 644 CHANGELOG.md "$STAGE/usr/share/doc/icomzero/CHANGELOG.md"
install -d "$STAGE/usr/bin"
ln -s "$APP_INSTALL_DIR/icomzero" "$STAGE$INSTALL_PREFIX/bin/icomzero"
if [ "$INSTALL_PREFIX" != /usr ]; then
    ln -s "$APP_INSTALL_DIR/icomzero" "$STAGE/usr/bin/icomzero"
fi

# Optional administrator-approved Wi-Fi helper. No privilege rule is installed.
install -D -m 755 app/wifi_power.py "$STAGE/usr/lib/icomzero/wifi-power"
install -D -m 644 packaging/linux/icomzero-wifi-power.sudoers "$STAGE/usr/share/doc/icomzero/icomzero-wifi-power.sudoers"
