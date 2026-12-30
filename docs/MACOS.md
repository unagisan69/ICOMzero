# Apple Silicon macOS preview

The macOS port is part of the main ICOMzero repository. It reuses the desktop
interface and radio/CW/FT8/FT4/map/log engines. The current build is the
[0.30.5 Apple Silicon preview](https://github.com/unagisan69/ICOMzero/releases/tag/v0.30.5).
It is distributed through GitHub, not the Mac App Store.

## Run the preview

The current build targets **Apple Silicon and macOS 26 or later**, matching
the Python/Tk framework used on the test Mac. Intel and earlier macOS versions
have not been packaged or validated. A wider deployment target requires a
compatible Python/Tk build, not just changing the bundle's minimum-version text.

- Download `ICOMzero_0.30.5_macos_arm64.dmg` and `SHA256SUMS` from the release.
  Run `shasum -a 256 --ignore-missing -c SHA256SUMS` in the download folder to verify the DMG.
  Open the DMG, drag **ICOMzero.app** to Applications, and launch that installed copy.
- The public preview is **ad-hoc signed, not Developer ID signed or notarized**.
  Gatekeeper may block it on another Mac; any decision to allow it belongs to
  the user in macOS Privacy & Security. Xcode/build tools are not bundled or
  required to run the app. Intel Macs are not supported by this preview.
- Use the existing Radio, CW, FT8, FT4, Map, Log and Settings navigation bar. The window
  opens maximized with native fonts. Command or Control + 1–7 changes tabs;
  Command-Q quits, Command-Return toggles fullscreen. **Command-period** and
  Stop TX provide an emergency stop; existing Control shortcuts also remain.
- Audio settings select hardware microphones by Core Audio name. Automatic
  prefers USB, then another hardware input. Missing selected microphones and
  monitor/loopback sources do not fall back to another input for PTT.
- Holding P/Talk requests microphone access. Allow the app in macOS
  **Privacy & Security → Microphone** if prompted. The preview has microphone
  and local-network usage descriptions and an audio-input entitlement.
- Receive playback uses Core Audio through `sounddevice`. Short local notification beeps use the macOS player in a cancellable child process so audio finalization cannot hold the application open.
  Actual playback was tested with silence and radio reception. Voice microphone
  permission failures are handled before PTT. Live voice/FT8/FT4 RF validation
  remains pending; offline encoder/decoder tests do not establish RF performance.

## Clock and update behavior

FT8/FT4 timing uses bounded, read-only `/usr/bin/sntp` queries to Apple, Cloudflare
and Google time servers. Two precise measurements must agree inside the 250 ms
error budget. Queries run in parallel in a background worker about every 45 seconds;
a single slow/noisy server cannot block station control or override two agreeing sources.
The app does not set or slew the Mac clock. It requires a finite offset plus
reported uncertainty within **250 ms**; unavailable or invalid time verification
blocks TX unless a verified sample is at most two minutes old and its error,
clock continuity and conservative 100 ppm drift allowance remain inside the
same 250 ms bound. Invalid or unsafe measurements clear this holdover immediately. Clock jumps and the existing RF guards remain active. Enable automatic
Date & Time in macOS settings when needed. This preview requires internet for
its Mac timing check; an offline Mac time source has not been implemented.

GitHub checks run in a worker without relaunching a frozen app. Mac assets are
named `ICOMzero_VERSION_macos_arm64.dmg`, with basename-only SHA256SUMS entries.
A downloaded, verified DMG opens for manual replacement after quitting the app;
Linux sudo/APT installation is never used on the Mac. Mac checks select the
newest published release containing a native Mac DMG, including preview releases;
draft releases and Linux-only releases are ignored. Linux and Cardputer keep
their stable Latest release channel.

## Private data

Defaults are `~/Library/Application Support/ICOMzero` for profiles, station
settings, logs and diagnostics, and `~/Library/Caches/ICOMzero` for update data.
Existing XDG overrides are honored for tests/migration. Private settings remain
outside the repository, `.app` and DMG. This preview does not automatically import
or alter settings on a Cardputer or uConsole.

## Build locally

Install Python with working Tk, Xcode command-line tools, and the dependencies
in `packaging/macos/requirements.txt` inside a virtual environment. On the test
Mac, Homebrew `python-tk@3.14` provides Tk 9.1. Use an explicit interpreter path
when several Python installations are present.

```sh
/opt/homebrew/bin/python3.14 -m venv /tmp/icomzero-mac-env
/tmp/icomzero-mac-env/bin/python -m pip install -r packaging/macos/requirements.txt
MACOS_PYTHON=/tmp/icomzero-mac-env/bin/python bash packaging/build-macos.sh
```

Outputs are `build/macos/ICOMzero_VERSION_macos_arm64.dmg` and SHA256SUMS.
`build/macos/dist` links to the generated `.app` in a temporary build directory;
install from the DMG for a persistent copy. Assembly/signing uses a temporary
folder to avoid Finder metadata added by file-provider-managed Documents folders.
The build rebuilds native helpers and verifies ARM64 architecture and bundle
signatures. Without `MACOS_CODESIGN_IDENTITY` it uses an **ad-hoc local signature**.
Developer ID signing and Apple notarization remain future distribution steps;
local signature verification is not notarization.

```sh
make decoder
PYTHONPATH=app /tmp/icomzero-mac-env/bin/python tests/run_macos.py
```

The runner selects Linux adapters for existing Linux/device fixtures and runs
native Mac backend tests separately. It uses temporary settings and Mac fonts
for legacy render fixtures. Tests never open a physical radio/microphone.
`ICOMzero.app/Contents/MacOS/ICOMzero --macos-check` verifies bundled helper/catalog
presence and enumerates capture hardware without recording or connecting.

## Validation so far

The regression checks passed: 488 shared/platform tests and 16 native Mac
backend tests. On the user's Apple Silicon Mac (macOS 26.7.3): source UI launch, all seven tabs,
microphone enumeration, orderly close, Core Audio playback, native FT8 and FT4
encode/decode round-trips, read-only clock verification, and standalone bundle
architecture/signature checks passed. A receive-only standalone-app test against
the user's IC-7300MK2 received 1,196 packets / 1,148,160 PCM bytes with zero queue
drops and clean logout. No RF transmission or automatic tuner was initiated.

Still to validate: real microphone capture/permission interaction, live voice
and digital TX, sleep/lid-close behavior during sessions, long-running stability,
manual DMG upgrade, and distribution on another Mac without build tools.

## Liquid Glass app icon

`packaging/macos/AppIcon.icon` separates the receiver glyph from the background;
the system supplies enclosure, glass lighting and tint treatment. The tinted
appearance uses automatic color rather than baking the green brand color into
that rendition. The SVG source has no baked shadows, enclosure or text.

The standard Mac build requires **Xcode 26+**, and compiles this source with
Apple's `actool` into `Assets.car`. It also merges the compiler's icon metadata
into Info.plist, including `CFBundleIconName=AppIcon`. The matching Apple-generated ICNS is packaged as a fallback when available;
otherwise the earlier static ICNS remains as a fallback. Set `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer`
if command-line tools are selected globally; changing the global selection
is unnecessary. `MACOS_LEGACY_ICON=1` permits the earlier static development
build, and explicitly does not establish Liquid Glass/tint compatibility.

Validated on the test Mac with Xcode 27.3: Apple `actool` compiled the source
into `Assets.car` plus a matching ICNS, and `ictool` rendered all six macOS 26
variants (Default, Dark, ClearLight, ClearDark, TintedLight, TintedDark). The blue
tint supplied to the renderer replaces the green brand color in tinted modes.
The build checks the final bundle's catalog and `CFBundleIconName` before signing.
The installed 0.29.2 app was also inspected in Finder: its icon adopts the
Mac’s existing blue tint, and Get Info reports the correct Apple Silicon build
and version. Global OS icon/color preferences were not changed. Preview PNGs
are review artifacts, not a substitute for the runtime catalog.
