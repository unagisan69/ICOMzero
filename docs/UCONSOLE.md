# ICOMzero on Linux desktops and uConsole

[Project overview](../README.md) · [Full user guide](USER_GUIDE.md) · [Releases](https://github.com/unagisan69/ICOMzero/releases/latest)

ICOMzero's native desktop frontend supports **64-bit Debian/Ubuntu on ARM64 or AMD64**, including ClockworkPi uConsole, alongside the original Cardputer Zero build. The desktop frontend shares the same radio protocols, CW decoder, FT8 engine, logbook and settings. The native desktop frontend uses crisp system fonts, resizable tables and a full-width spectrum/waterfall. It does not require the Cardputer LCD or keypad devices.

Seven persistent icon tabs in the left sidebar—**Radio, CW, FT8, FT4, Map, Log and Settings**—replace the compact launcher. Map, Log and Settings leave the active radio/digital session running. Map shows live PSK Reporter reception paths, local decodes or recent QSOs with band/mode/time filters. Use **↑/↓** on the map to select stations, **B** for the next map band filter, **V** to change map source, or Tab through the filter controls. Map filters never change radio tuning. The global **Stop TX** button and **Ctrl+Space** remain available. Switching Radio/CW ↔ FT8/FT4 or switching digital protocols hands off the radio connection. Closing the application stops RF work and logs out of the radio.

The port is **keyboard-first**. Trackball clicks and the on-screen navigation buttons are optional. The desktop window works through X11/XWayland; the tested device runs Debian 13, labwc/Wayland and a 1280×720 screen.

![Native uConsole FT8 desktop interface](images/uconsole-ft8.png)

*Native uConsole interface shown with synthetic demonstration contacts.*

## Install

Check your architecture with `dpkg --print-architecture`. Download the matching **desktop** package and **SHA256SUMS** from [GitHub Releases](https://github.com/unagisan69/ICOMzero/releases/latest): `arm64` for uConsole and 64-bit ARM, or `amd64` for Intel/AMD desktops. If the matching asset has not been released yet, use the source build below. Verify the package before installing:

```sh
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install "./icomzero-desktop_0.28.1-1_$(dpkg --print-architecture).deb"
```

Use the **desktop** package on graphical Linux systems. `icomzero_VERSION-1_arm64.deb` is the Cardputer build; the variants have the same Debian package name and are alternatives, not separate apps installed together.

Open **ICOMzero** from the desktop application menu, or run:

```sh
icomzero
```

For a fullscreen launch:

```sh
icomzero --desktop --fullscreen
```

The package installs its own launcher, icon, Python modules and native FT8 helpers. APT installs the Tk/Pillow/NumPy and ALSA/PipeWire dependencies. Run the app as your normal desktop user, not root. Launch it within the graphical session; a plain SSH shell without access to the desktop display cannot create the window.

## Desktop layout and keyboard controls

| Key | Action |
| --- | --- |
| **Ctrl+1 / 2 / 3 / 4 / 5 / 6 / 7** | Radio / CW / FT8 / FT4 / Map / Log / Settings |
| **Ctrl+Tab** | Cycle tabs |
| **Tab / Shift+Tab** | Move keyboard focus between controls |
| **↑ / ↓** | Browse tables and lists, select FT8 decodes, or scroll CW history |
| **← / →** | Tune Radio down/up (hold to repeat), except inside text fields |
| **Enter** | Activate the focused button; reply to a selected FT8 decode; clear a visible FT8 warning |
| **Ctrl+Space** | Stop FT8 transmission/automation from any tab |
| **Ctrl+↑ / Ctrl+↓** | Zoom Radio spectrum/waterfall in/out, 1×–8× |
| **Ctrl+← / Ctrl+→** | Radio volume down/up |
| **Ctrl+M** | Mute/unmute Radio audio |
| **Ctrl+Enter** or **F11** | Toggle fullscreen |
| **Ctrl+Q** | Quit with normal receiver/transmitter cleanup |
| **S** | Open Settings from Radio |
| **B** | Focus the band selector in Radio, FT8 or FT4 |
| **M** | Cycle mode in Radio |
| **W** | CW decoder toggle in Radio |
| **N** | Noise reduction, if supported |
| **T** | Antenna tuner, if supported; **briefly transmits** |

Text fields support normal desktop editing, selection and clipboard paste. Keyboard focus stays in fields while editing, so arrow keys do not accidentally tune the radio. The native window also supports optional trackball clicks and scrolling.

## Settings and existing data

Use **Settings → Radio profiles** to add/select a radio. Use **Settings → Station & FT8** for station identity and **Logging & updates** for Wavelog/QRZ credentials. These are the same settings used by FT8 and Log; all features described in the [user guide](USER_GUIDE.md) remain available.

Data lives in **`~/.config/icomzero/`** (or under `$XDG_CONFIG_HOME`), matching the Cardputer format:

- `radio.json`: named radio connections and app preferences.
- `ft8.json`: station identity, FT8 preferences and provider credentials.
- `qsos.sqlite3`: onboard contacts and durable upload queues.
- `worked.sqlite3`: cached worked-station history.

To migrate from another device, close the app on both devices before copying these files, or use SQLite’s backup API for a consistent database copy. Copy databases rather than only their main file while a live WAL transaction may exist. Preserve mode **0600** on files and **0700** on the private directory. Do not put credentials or private logs in the GitHub repository.

After copying profiles, select the desired connection with **Use this radio**. The log copies then evolve independently; use the configured provider sync to bring later contacts across devices.

## Audio

The desktop build uses the desktop’s default PulseAudio/PipeWire output rather than forcing the Cardputer speaker sink. Select speakers/headphones through the uConsole’s system audio controls. FT8 reception remains intentionally silent; Radio and optional QSO notifications use system playback.

For an explicit ALSA output override:

```sh
icomzero --audio-device pulse
```

`ICOMZERO_AUDIO_DEVICE` is also supported. If you explicitly set `PULSE_SINK`, the desktop build respects it. The default `pulse` device needs `libasound2-plugins`, included in the package dependencies.

## Radio, CW and band navigation

The Radio plot reuses its display objects rather than rebuilding them every frame. CW decode opens a resizable pane with larger text and a scrollbar; drag the divider to allocate space. **Expand CW** fills the working area with the decode history, **Split view** restores the plot, and **Close CW** or **W** disables decoding and hides the pane. The history remains bounded and updates incrementally.

Green **start** markers and red **end** markers show amateur-band boundaries when visible. The center label shows the containing band and its Region 2 range even when its edges are outside the current zoom. These are receive-navigation guides from the [IARU Region 2 band plan](https://www.iaru-r2.org/en/reference/band-plans/); national allocations and operating privileges can differ.

HF Radio band choices use rounded receive presets, including **40m → 7.100 MHz** and **20m → 14.200 MHz**. The 40m value follows the requested navigation target rather than the exact mathematical midpoint of 7.000–7.300 MHz. Explicit CW mode retains CW-specific presets. Merely enabling the decoder does not select a different band preset.

![Resizable Radio and CW view](images/uconsole-radio.png)

![Expanded CW view](images/uconsole-cw.png)

*CW text in these screenshots is synthetic demonstration data.*

## Waterfall and desktop alerts

Click the spectrum or waterfall to tune to that absolute frequency. Retuning shifts existing waterfall rows to keep their frequency alignment; brief scope gaps retain the visible history. Changing zoom or window dimensions starts a new scaled history. Clicks during transmission/tuning or in frequency labels are ignored.

Saved QSOs and errors also appear through the desktop notification service, including when another app is focused. Repeated identical errors are suppressed for one minute. In-app status remains available if desktop notifications are unavailable. The desktop package includes `notify-send`; the graphical session must provide a notification daemon.

Completed FT8 exchanges remain in the bounded decode history until they naturally age out. Hide Previous Contacts filters future worked-station CQs rather than making a just-completed conversation disappear; messages addressed to your station remain visible.

## FT8 clock synchronization

Use an active NTP service before transmitting. **Chrony is recommended on uConsole** (`sudo apt install chrony`); it replaces systemd-timesyncd and monitors multiple time sources. Check `chronyc tracking` and `chronyc sources` after startup or a network change. Allow initial synchronization to settle before arming FT8.

ICOMzero checks chrony's current **System time** correction, reference age and error estimate. A historical **Last offset** is not the remaining correction. TX remains blocked if synchronization is unavailable, correction or uncertainty exceeds 250 ms, or the accepted reference is stale. The original systemd-timesyncd check is retained for systems without chrony. Changing time services does not re-arm stopped automation.

If a clock command fails or returns an empty response, ICOMzero retries it once within the same two-second budget. **Clock sync could not be verified** means the app could not obtain a usable report. The text in parentheses identifies the check. For `timedatectl show`, run `timedatectl show -p NTPSynchronized --value`. For chrony, run `chronyc -n -c tracking`. On systems using systemd-timesyncd, run `timedatectl timesync-status`. An explicit report of lost synchronization stops transmission immediately.

## Voice PTT

In **Radio** only, hold **P** or hold the **Talk** button. In **Settings → Audio**, refresh the microphone list and select a physical internal or USB capture device, or leave Automatic selected (USB preferred). Disconnect before saving changes. The uConsole has no built-in microphone and still needs a USB microphone. A missing explicitly selected device prevents PTT rather than switching to another microphone. Wait for the red TX indicator before speaking, then release to return to receive. The Mic slider controls the saved input level. Voice PTT is available in LSB, USB, AM and FM on transmit-capable profiles; FT8 keeps its existing controls.

No microphone means no key-up. Switching views, losing focus, stopping TX or closing the app releases voice PTT. Normal release finishes the short buffered audio tail; emergency stop skips that tail. SWR above 2.0, ALC redline, stale telemetry, mic loss, stalled audio and a three-minute TX limit stop voice. Press Enter in Radio to request TX-warning clearance. The radio’s previous input/DATA/offset settings are restored after receive is confirmed. Live USB-mic/RF testing is pending.

## Updates

ICOMzero checks GitHub Releases when opened, unless **Check for updates at launch** is disabled. The status beside the app version shows checking, up-to-date, available-update or unavailable-check results. Click it to open **Logging & updates** without stopping the current radio session. Download progress and installation controls are shown there; disconnect before installing.

Use **Settings → Logging & updates → Check for updates**. The desktop updater selects the **icomzero-desktop** asset for its native CPU architecture and verifies SHA-256; the Cardputer updater continues to select its own ARM64 asset. The desktop installer checks both architecture and the platform marker. Settings and logs are preserved. Fully close/reopen the app after an update. If running from source outside a Debian/Ubuntu package installation, update the source checkout and rebuild manually rather than installing through the Debian package updater.

## Build on Debian or Ubuntu

```sh
sudo apt install build-essential python3-tk python3-pil python3-pil.imagetk python3-numpy python3-paho-mqtt fonts-dejavu-core alsa-utils libasound2-plugins libnotify-bin
make check
make test
make package-desktop
sudo apt install "./build/icomzero-desktop_$(python3 -c 'from app.version import VERSION; print(VERSION)')-1_$(dpkg --print-architecture).deb"
```

The build recompiles both FT8/FT4 helpers, checks that their ELF architecture matches the package, and derives the minimum native library versions with `dpkg-shlibdeps`. Build on the target architecture; for distributable release packages, build on the oldest supported distribution (rather than a newer distribution whose glibc symbols may not exist on older machines). Desktop audio requires a working PulseAudio or PipeWire-Pulse session.

To try the source without installing a package, run `make decoder`, then `python3 app/icomzero --desktop` from a graphical session. Other Linux distributions can use this path with equivalent compiler, Python/Tk/Pillow/NumPy/Paho MQTT, ALSA, desktop audio and notification utilities installed. The Debian package updater is not a general distribution installer.

The existing `make package APPBUILDER=/path/to/AppBuilder` target still builds the Cardputer package. Desktop packaging does not require AppBuilder or install APPLaunch files.

## Validation and limits

The uConsole port has been checked with native keyboard-driven menu/log navigation and text entry, live Icom receive audio, frequency/scope telemetry, spectrum zoom and disconnect cleanup. DSP/protocol and FT8 waveform checks run in the automated suite. No over-the-air test transmission was needed for the port; entering FT8 normally can start its existing automatic tuner sequence, so use the same antenna/clock/RF precautions as on Cardputer.

The desktop build targets ARM64 and AMD64 Linux; systems other than the uConsole have not yet received the same physical radio/audio validation. The native frontend uses the available display area for additional decode/log rows and native controls.

**Auto CQ POTA** in FT8 repeatedly calls `CQ POTA` and handles inbound callers and queued replies without hunting other CQs. Stop it with Stop TX. POTA Hunt now acknowledges direct RR73/RRR exchanges with 73 and logs after successful TX, leaving undecoded received reports blank.

Use the separate **FT4** sidebar tab to choose FT4. Switching stops TX and rebuilds the digital session. All existing CQ, Auto CQ, Auto CQ POTA, POTA Hunt and logging actions use the selected protocol. POTA Hunt stays armed and immediately resumes monitoring after a successful QSO.

Chrony clock checks permit bounded holdover through delayed NTP updates while the conservative error estimate remains within 250 ms. The reference age limit is at least 15 minutes and at most one hour for slow update intervals; unsynchronized/invalid sources, excessive uncertainty and clock jumps still stop TX. A real clock stop requires operator restart.
