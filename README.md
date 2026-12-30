<div align="center">

<img src="docs/images/icon.png" alt="ICOMzero icon" width="88">

# ICOMzero

**Your radio on a Mac, Linux PC, laptop, uConsole or Cardputer Zero.**

Direct network listening · Live waterfall · CW receive & text keyer · FT8 / FT4 contacts & logging · Live reception map

[![Latest release](https://img.shields.io/github/v/release/unagisan69/ICOMzero?style=flat-square)](https://github.com/unagisan69/ICOMzero/releases/latest)
[![macOS preview](https://img.shields.io/badge/macOS_preview-Apple_Silicon-173c49?style=flat-square)](docs/MACOS.md)
[![Linux desktop](https://img.shields.io/badge/Linux_desktop-AMD64_%7C_ARM64-173c49?style=flat-square)](#on-linux-desktops-including-uconsole)
[![Cardputer Zero](https://img.shields.io/badge/Cardputer_Zero-App_Store-70edbb?style=flat-square)](#install)
[![Share code ICMZ](https://img.shields.io/badge/share_code-ICMZ-173c49?style=flat-square)](#install)
[![GPL v3](https://img.shields.io/badge/license-GPL--3.0-blue?style=flat-square)](LICENSE)

[macOS preview](docs/MACOS.md) · [Linux desktop & uConsole guide](docs/UCONSOLE.md) · [简体中文设置教程](docs/SETUP.zh-CN.md) · [Install](#install) · [Features](#features) · [Controls](#controls) · [Supported radios](#supported-radios) · [User guide](docs/USER_GUIDE.md) · [Changelog](CHANGELOG.md) · [Donate](#support-icomzero)

</div>

**ICOMzero now runs on standard Linux desktops and laptops.** Connect directly to a supported Icom or Kenwood network radio to listen, tune, decode CW and work FT8 or FT4. You can use your PC on its own, without a handheld or a separate radio bridge.

The [Linux desktop app](#on-linux-desktops-including-uconsole) supports **Intel and AMD PCs (AMD64)** and **64-bit ARM computers (ARM64)**, including the uConsole. The same codebase also supports the **Cardputer Zero** running the stock M5Stack Debian image.

| Radio & waterfall | FT8 contacts |
| :---: | :---: |
| ![Radio spectrum and waterfall](docs/images/waterfall.png) | ![FT8 messages with signal reports, station labels and TX status](docs/images/ft8.png) |
| **CW decoding & scrollback** | **Radio, FT8, Log & Settings** |
| ![CW scrollback with reading position and scrollbar](docs/images/cw-history.png) | ![Main menu with Radio, FT8 and Settings](docs/images/home.png) |

*Interface examples use demonstration data.*

## Install

### From the Cardputer App Store

1. Connect your Cardputer Zero to Wi-Fi and open **App Store**.
2. Search for **ICOMzero**, or use share code **`ICMZ`**.
3. Install, then open **ICOMzero** from APPLaunch.

### On Linux desktops, including uConsole

On Debian, Ubuntu and Kubuntu, run `dpkg --print-architecture` to choose the right desktop package.

| Computer | Architecture | Package filename |
| --- | --- | --- |
| 64-bit Intel or AMD desktop or laptop | `amd64` | `icomzero-desktop_<version>-1_amd64.deb` |
| 64-bit ARM computer, including uConsole | `arm64` | `icomzero-desktop_<version>-1_arm64.deb` |

Download the matching desktop package and `SHA256SUMS` from [GitHub Releases](https://github.com/unagisan69/ICOMzero/releases/latest). If your architecture is missing or the package requires a newer glibc, [build from source on your machine](docs/UCONSOLE.md#build-on-debian-or-ubuntu).

Run these commands in the download directory, replacing the example version with the one you downloaded.

```sh
version=0.28.2
package="icomzero-desktop_${version}-1_$(dpkg --print-architecture).deb"
awk -v file="$package" '$2 == file || $2 == "*" file' SHA256SUMS | sha256sum --check - &&
    sudo apt install "./$package"
```

Open **ICOMzero** from the desktop menu or run `icomzero --desktop`. The window opens maximized and can be resized. The top navigation bar gives you access to Radio, CW, FT8, FT4, Map, Log and Settings.

- In Radio, click the waterfall to tune, or use **←/→** to tune and **Ctrl+↑/↓** to zoom.
- Select an internal or USB microphone in **Settings → Audio**. In Radio, hold **P** or **Talk** for voice PTT. **Ctrl+Space** stops transmission from any tab.
- Use **Ctrl+1–7** to switch tabs, **Ctrl+Enter** for fullscreen and **Ctrl+Q** to quit. You can browse the log and settings while reception continues.

On macOS and Linux desktops, the **FT8** and **FT4** waterfall shows receive audio from 0 to 3000 Hz. Click between 200 and 2800 Hz to set the amber TX marker for this session. The marker stays fixed through replies, Auto CQ and late acknowledgments. The dial stays put. **Auto** returns to 1500 Hz for CQ and follows the caller when answering. The waterfall stays visible while transmitting and the marker locks when TX is queued. Reconnecting restores the saved TX audio setting.

Select a recent CQ and press **Call** next to the displayed callsign or press Enter. The app shows the outgoing message and audio offset after the station accepts the call. If the call is rejected, the reason appears and the decode stays selected.

On macOS and Linux, use **Find** to search band activity and **Worked** to hide previous contacts on this band and mode. New decodes scroll into view. **Selected Station** follows the active exchange. The **Call** button names the station selected for a manual call. **Auto CQ** changes to **Stop Auto CQ** while active. The **•••** menu includes Record selected QSO and Clear warning. It also includes POTA Hunt and Auto CQ POTA.

Desktop testing on Kubuntu with KDE Plasma included HiDPI scaling, internal microphone capture and live receive audio from an IC-7300MK2. Profiles and logs use the same format as on Cardputer Zero.

[Installation, full controls and migration →](docs/UCONSOLE.md)

### On macOS (Apple Silicon preview)

Download the [macOS 0.30.5 DMG](https://github.com/unagisan69/ICOMzero/releases/tag/v0.30.5),
open it and drag **ICOMzero.app** to Applications. Requires **Apple Silicon and
macOS 26 or later**. The preview includes native audio, Mac keyboard shortcuts,
Liquid Glass/tinted icons, and the shared Radio, CW, FT8, FT4, Map, Log and Settings views.

This preview is ad-hoc signed and **not Apple-notarized**, so Gatekeeper may block
opening it. See the [Mac guide](docs/MACOS.md) for verification, permissions,
updates and testing limits. Linux/Cardputer stable downloads remain unchanged.

### Updates

Use **Settings → Check for updates** for the latest stable GitHub release. The app shows download progress, verifies the package checksum, and preserves settings and QSO history. Startup update checks are optional and run in the background.

For manual installation, download the ARM64 package from [GitHub Releases](https://github.com/unagisan69/ICOMzero/releases/latest). Close ICOMzero before installing:

```sh
sudo apt install ./icomzero_0.30.5-1_arm64.deb
```

After an update, fully close and reopen the app to load the new version. [Update details →](docs/USER_GUIDE.md#app-settings-and-updates)

## Quick start

1. **Add your radio.** Open **Settings → Radios**, add or edit a named profile, then choose **Use this radio**. Enter its host, ports and network account. Your Cardputer must be able to reach the radio's control and audio ports.
2. **Start listening.** Choose **Radio**, press **Enter**, and use **Z/C** to tune. **B** chooses a band; **S** opens radio-specific settings.
3. **Choose your activity.** Press **W** for receive-only CW decoding, or return to the main menu and choose **FT8**. Set your callsign, grid and logging preferences in the FT8 menu before transmitting.

**FT8 can automatically run the antenna tuner after band selection, briefly transmitting a carrier.** Opening CW does not transmit; it selects native CW and moves to the band’s CW preset when outside its CW segment. Sending CQ or text transmits only after an explicit send action.

[Connection setup and port defaults →](docs/USER_GUIDE.md#listen) · [FT8 setup and operation →](docs/USER_GUIDE.md#ft8-contacts)

## Features

### 📻 Radio listening & tuning

- **Direct network audio** through the Cardputer speaker, with saved volume and mute.
- **Live spectrum and waterfall**, with **1× / 2× / 4× / 8× zoom** centered on the tuned frequency. Use **Fn+F / Fn+X** to zoom in/out; 1× keeps the original full view.
- **Hold-to-tune controls**, band presets and per-radio **1000 / 500 / 100 Hz** steps.
- **USB, LSB, CW and CW-R** mode selection; band presets preserve native CW modes.
- **Noise reduction** toggle and **antenna-tuner control** on models that support them.
- Bounded reconnection and clear connection diagnostics when a stream is interrupted.

[Radio controls and connection guide →](docs/USER_GUIDE.md#listen)

### 〰️ CW receive decoder

- Turn decoding on with **W** while keeping the radio's mode, frequency and filter unchanged.
- **Automatic or manual tone selection**, detected pitch and estimated character speed.
- Timing that adapts to **uneven sending and stretched letter spacing**.
- **F/X scrollback** with hold repeat, a reading-position indicator and a scrollbar.
- New decodes stay in view when following live; browsing stays put until you scroll back to the bottom.
- **16,384 characters of in-memory history per Radio session**. Retuning, reconnecting and resynchronizing start a new line instead of wiping the window.
- Decoder audio is independent of speaker volume and mute. Late audio bursts do not reset Morse timing merely because delivery was delayed.

The IC-7300MK2 supports native text-keyer transmission: **Call CQ**, typed lines, **10–40 WPM**, **1–100 W**, and **Stop TX**. Other models currently retain receive-only CW. Crowded signals, fading, digital modes and irregular sending can still produce errors; tune a clear signal and choose its audio tone when needed.

[CW setup, scrollback and limitations →](docs/USER_GUIDE.md#cw-receive-decoder)

### 📡 FT8 reception & contacts

- **Silent FT8 reception** with compact, alternating-color decode rows and signal reports.
- Focused display of **CQ calls, conversations involving you and your own completed TX frames**.
- Callsign highlighting, **green POTA/SOTA CQ rows**, and scrollable message selection.
- **Enter to reply or continue an exchange** from the selected station's latest relevant message.
- Automatic transmit audio offset and **opposite-period replies**; manual offset and CQ-period settings are also available.
- Standard grid/report exchanges, **RR73 acknowledgment**, logged after its successful transmission; received RRR/RR73 gets a final 73. Interrupted transmissions never complete the contact.
- Configurable nominal TX power and audio level; live **TX, SWR and measured power** indicators, armed dot and a red TX progress bar.
- Band selection before setup when the radio is not already on a designated FT8 frequency.
- Synchronized-clock checks and stop conditions for RF, telemetry, PTT, connection or timing faults.

Measured RF output can differ from the power setting. Network-polled SWR/ALC protection supplements the radio's own protection; it cannot guarantee instantaneous cutoff during a disconnect. IC-7300MK2 is the physically validated FT8 platform.

[FT8 operation →](docs/USER_GUIDE.md#ft8-contacts) · [Clock and RF protection →](docs/USER_GUIDE.md#clock-and-rf-protection)

### 🌍 Signal reach map

- **Heard me** plots PSK Reporter reports for your callsign, with SNR, distance and report age.
- **I heard** includes local FT8/FT4 decodes and reports received by your callsign. **QSOs** shows recent onboard contacts with known grids.
- Filter by band, mode and 15 minutes to 24 hours. Select stations with the keyboard or, on Linux desktops, click map markers.
- **Linux desktop and uConsole:** open the Map tab. **Cardputer:** choose Map in the launcher, or **M / Tab → Map** inside FT8/FT4. Digital reception and automation continue while viewing Map. On Cardputer, Tab/Esc returns to decodes and Space stops digital TX; the desktop app keeps Ctrl+Space / Stop TX available.
- Offline world background and cached spots; internet is needed for live reports. Locations are approximate grid centers and reports show observed reception, not complete coverage. No map API key is needed and ICOMzero does not upload spots.

[Map controls and data sources →](docs/USER_GUIDE.md#reception-map)

| uConsole Map | Cardputer Map |
| :---: | :---: |
| ![Native Map with synthetic reception reports](docs/images/uconsole-map.png) | ![Compact Map with synthetic reception reports](docs/images/map.png) |

*Map previews use synthetic demonstration reports.*

### 📖 Onboard logbook

Newest QSO is **#1**, with a **Country** column from the offline callsign database on both devices.

- Open **Log** from the main menu to browse all onboard contacts, newest first, and search by callsign.
- View each contact’s UTC time, band/mode, frequency, reports and Wavelog/QRZ upload status.
- **New entry** records a contact without connecting to a radio. Choose FT8, FT4, SSB, CW, AM, FM, RTTY or PSK31; enter its date/time, frequency, reports and optional grid/notes.
- **Sync logs** downloads full contacts from Wavelog or QRZ, matches existing contacts and queues missing onboard entries for upload to the selected service. Sync is incremental and preserves existing records.
- Configure shared identity and API accounts in **Settings → Station & logging**, or from the Log menu. Credentials remain on your device.

![Onboard logbook with synthetic sample contacts](docs/images/log.png)

[Logbook and synchronization details →](docs/USER_GUIDE.md#onboard-logbook)

### 🔁 Auto CQ & POTA Hunt (FT8 / FT4)

**Auto CQ is the first item in the FT8 menu**, above Bands.

| Mode | Behavior |
| --- | --- |
| **Auto CQ** | Send two own CQs, then try up to five eligible strong recent CQ stations twice each if unanswered. Advancing exchanges allow four unanswered attempts per stage. |
| **Caller queue** | Queue stations answering during another exchange, then give fresh queued callers priority after the current contact. |
| **Auto CQ POTA** | Repeatedly call CQ POTA and work inbound callers without CQ hunting, until stopped. |
| **POTA Hunt** | Monitor only POTA/SOTA CQs with a direct R-report; answer and queue stations calling you directly using the standard exchange, allow three unanswered attempts per stage, then rest and resume monitoring. |
| **Session journals** | Keep private timestamped decodes, frequencies, decisions, queue events, TX outcomes and stop reasons for later review. |

**Digital preferences:** use the FT8 / FT4 settings tab on the Linux desktop or Settings in the Cardputer digital menu. Toggle worked-contact visibility, all decodes, and indefinite Auto CQ; choose CQ rounds, targets and attempt limits. Visibility applies immediately; automation preferences apply at its next start.

Choose **FT4** on the Cardputer main menu, or choose the separate **FT4** tab on the Linux desktop. Both protocols offer the same manual CQ/reply, Auto CQ, Auto CQ POTA, POTA Hunt and caller-queue controls. FT4 uses 7.5-second UTC periods and its own band frequencies; logged and hidden worked stations are separated by mode. POTA Hunt keeps monitoring immediately after a successful QSO.

Automation starts only when you explicitly select it. Stop Transmit, exit, relevant setting/band changes and faults stop it; a fault does not automatically restart a session.

[Auto CQ and queue rules →](docs/USER_GUIDE.md#auto-cq) · [POTA Hunt →](docs/USER_GUIDE.md#pota-hunt)

### 📒 Logging, worked history & station labels

- **Local SQLite log with ADIF data**, saved before remote uploads.
- Independent **Wavelog and QRZ** uploads, with pending-upload retries and connection tests.
- **Record QSO** for a manually reviewed contact when a terminal acknowledgment was missed.
- **Sync Log** imports worked history from either service.
- Choose the worked-station window in digital settings.
- Offline country/territory estimates and **USA-XX state labels** from registered callsign data. These describe callsign entities or registered addresses, not live portable locations.
- A green saved-QSO notification and optional QSO beep; a separate beep signals Auto CQ ending without responses.

### Worked-station filter

In **Settings → FT8 / FT4**, choose **Last 24 hours** under **Hide worked stations on this band and mode**. On Cardputer, open digital Settings and press Enter on **Hide worked band/mode** to cycle through **Off**, **Last 24 hours** and **All time**. Existing preferences carry over.

The rolling window matches the transmitting callsign, band and mode. A 20 m FT8 contact leaves that station visible on 40 m FT8 and 20 m FT4. Calls reappear 24 hours after the latest logged QSO, including across midnight. Direct calls to you, local TX and retained exchanges stay visible. Auto CQ skips filtered CQ targets while still answering direct callers.

Local logs are indexed automatically. Use **Sync Log** once to refresh older Wavelog or QRZ history with timestamps. Undated entries count only for **All time**.

QRZ API access may require a subscription. A local save notification does not mean that remote uploads have finished.

[Logging and synchronization →](docs/USER_GUIDE.md#logging) · [Country/state data →](docs/USER_GUIDE.md#countries-and-us-states)

### ⚙️ Profiles, updates & privacy

- **Name, edit, clone and select multiple radios** from the main Settings menu.
- Connection details and tuning step per profile; volume/mute and logging preferences shared across the app.
- Optional background version checks, manual updates, download progress and **SHA-256 verification**.
- On-screen shortcut guides, centered notices, and **Enter to request RF-warning clearance**.
- Credentials and diagnostic/session logs are stored privately on the device. Contacts upload only to logging services you enable; no personal station defaults or API keys are bundled in the public app.

[Settings and updates →](docs/USER_GUIDE.md#app-settings-and-updates)

## Controls

### Radio & CW

| Key | Action |
| --- | --- |
| **Enter** | Start / stop listening; clear a TX warning |
| **Hold P** | Microphone PTT in Radio (built-in mic on Cardputer; internal or USB mic on Linux desktops) |
| **Z / C** | Tune down / up; hold to repeat |
| **B** | Choose band |
| **S** | Radio settings: band, step, mode, CW decoder and tone |
| **M** | Toggle USB / LSB |
| **W** | Toggle CW decoding |
| **F / X** | Scroll CW history up / down; bottom resumes live following |
| **Fn+F / Fn+X** | Zoom spectrum/waterfall in / out (1×–8×) |
| **Fn+S / Fn+D** | Volume down / up |
| **Fn+A** | Mute / unmute |
| **N** | Toggle noise reduction, where supported |
| **T** | Start antenna tuner, where supported; **briefly transmits** |
| **Tab** | Shortcut guide |
| **Esc** | Return to main menu |

### FT8

| Key | Action |
| --- | --- |
| **F / X** or **Fn+F / Fn+X** | Select/scroll decodes; bottom clears selection and follows newest |
| **Enter** | Reply / continue selected contact, or request clearance of a displayed warning |
| **Tab** | Bands, CQ/automation, station settings, logging, tuner and help |
| **Esc** | Stop transmission and return to main menu |

In text fields, **Enter** edits/saves, **Esc** cancels/returns, **Backspace** erases and **Del** clears. On the stock keyboard, **SYM+B** enters a period.

## Supported radios

| Manufacturer | Direct network profiles |
| --- | --- |
| **Icom** | IC-705 · **IC-7300MK2** · IC-7610 · IC-7760 · IC-7850 / IC-7851 · IC-905 · IC-9700 · IC-R8600 |
| **Kenwood** | TS-890S using native KNS |

**IC-7300MK2 is tested on physical hardware. Other profiles have protocol/emulator coverage and await physical-radio validation.** IC-R8600 is receive-only; other controls depend on each radio's capabilities.

The original IC-7300 and USB/serial-only wfview radios need a computer bridge and are outside this direct-network release. IC-7850/7851 use the shared IC-785x profile.

## Support ICOMzero

Enjoying ICOMzero? Bitcoin donations help support continued development and testing.

**Bitcoin (BTC)**

```text
bc1qfza9fgyrp7pe8kule4g690mhz7gavat8chqdu5
```

Thank you for supporting the project!

Voice PTT is available only in **Radio**. Hold **P**, wait for TX, then speak; release to receive. The desktop has a hold-to-talk button and vertical icon navigation. Select internal or USB capture in Settings → Audio; uConsole requires a USB microphone. Live desktop microphone/RF validation remains pending.

## Guides & project

- [Complete user guide](docs/USER_GUIDE.md) — setup, operating details, automation, logging, protection and diagnostics.
- [Build and test](docs/USER_GUIDE.md#build-and-test) — source builds, AppBuilder packaging and SSH diagnostics.
- [Changelog](CHANGELOG.md) — release history and fixes.
- [Releases](https://github.com/unagisan69/ICOMzero/releases) — architecture-specific packages and checksums.
- [Report an issue](https://github.com/unagisan69/ICOMzero/issues) — include app version, radio model and error text; remove credentials from attachments.

Built with reference to [wfview](https://github.com/wf-group/wfview), [ft8_lib](https://github.com/kgoba/ft8_lib) and [CardputerZero AppBuilder](https://github.com/CardputerZero/AppBuilder). The updater is adapted from [MeshCore Zero](https://github.com/unagisan69/meshcore-zero). See the [guide credits](docs/USER_GUIDE.md#credits) and bundled notices for attribution.

**License:** [GNU GPL v3](LICENSE).

Telemetry delays in FT8/FT4 show a pending indicator before a bounded receive-only connection recovery. Active automation stays highlighted. Confirmed high SWR/ALC remains a latched stop; user stop or close always cancels recovery.

### Log maintenance and diagnostics

The Log screen supports local editing/deletion and ADIF file import on desktop and Cardputer (Tab menu). Edits keep the contact ID and number, refresh the worked-contact filter, and leave remote logs unchanged. Unsent uploads of edited entries pause for review. Imports stay local until you explicitly sync; duplicates are matched and malformed files do not partially import. A later provider sync can restore a locally deleted remote contact.

Export ADI for ASCII-compatible interchange, CSV for spreadsheets, or ADX to preserve international notes. ADI transliterates accents and replaces unsupported characters; the original notes remain intact onboard, in CSV and in ADX. Existing saved ADIF strings are regenerated when exporting or uploading.

FT8/FT4 decoding includes a bounded second pass after subtracting CRC-valid signals, with a session-private callsign hash cache across cycles. It improves some overlapping-signal cases; it does not guarantee recovery of every weak or co-channel station.

See the [radio tester checklist](docs/RADIO_TESTING.md) for compatibility reports and **Copy diagnostics / Export diagnostics**. [Regression CI](https://github.com/unagisan69/ICOMzero/actions/workflows/tests.yml) runs on pushes and pull requests for Linux AMD64/ARM64 and macOS.

On Linux, startup disables and verifies Wi-Fi power saving before the interface opens. The installed helper also saves the active NetworkManager Wi-Fi profile preference, without reconnecting or resetting the adapter. That preference remains disabled after exit. If permissions or driver support prevent verification, the app shows a warning. macOS and wired-only systems are unaffected.


### Linux Wi-Fi startup setup

To allow automatic Wi-Fi power-save disabling, an administrator must enable the
fixed, root-owned helper once after installing ICOMzero 0.30.2 or later:

```sh
sudo visudo -cf /usr/share/doc/icomzero/icomzero-wifi-power.sudoers
sudo install -o root -g root -m 440 /usr/share/doc/icomzero/icomzero-wifi-power.sudoers /etc/sudoers.d/icomzero-wifi-power
sudo -k -n -- /usr/lib/icomzero/wifi-power
```

This authorizes only the no-argument Wi-Fi helper; it does not authorize arbitrary
commands. The package does not install this sudo rule automatically. Without this
setup, the app still opens and displays a warning if power saving cannot be disabled.
macOS and wired-only computers do not need this setup.
