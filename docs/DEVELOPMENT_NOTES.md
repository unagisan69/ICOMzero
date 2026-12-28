# Development reference

Reviewed 2026-12-15 after syncing local main from `536b9e7` (0.27.2) to
`424b849` (0.28.2). These notes describe that snapshot, not a claim that it
will always be the latest version. The changelog and current source remain
the authority for later changes.

## Upstream additions

| Version / commits | Features and behavior |
| --- | --- |
| 0.28.0 — `30c31c9`, `dfcccd8` | General Linux desktop support on AMD64 and ARM64; hardware microphone selection; font-metric-based desktop scaling; architecture-aware builds and updates; receive-test cleanup improvements. |
| 0.28.1 — `1a94a85` | One bounded retry for transient/empty clock-command replies before stopping FT8/FT4. Explicit unhealthy reports still stop immediately. |
| 0.28.2 — `424b849` | Cardputer ES8389/PipeWire capture and playback handoff; 20 ms Icom voice framing/pacing and buffered tail drain; expanded Chinese remote-access instructions. |

## Platforms and release packaging

- The desktop app is now for ordinary Linux PCs/laptops as well as uConsole.
  Supported Debian architectures are `amd64` and `arm64`; 32-bit and unknown
  desktop architectures are rejected. Cardputer remains a separate ARM64 build.
- Release assets for 0.28.2 are:
  - `icomzero-desktop_0.28.2-1_amd64.deb`
  - `icomzero-desktop_0.28.2-1_arm64.deb`
  - `icomzero_0.28.2-1_arm64.deb`
  - `SHA256SUMS`, covering all three packages.
- `app/runtime.py`: `package_architecture()` maps the native machine and word
  size; `release_asset()` selects both the platform prefix and architecture.
  Do not restore the old assumption that every desktop asset is ARM64.
- `app/update_install.py` validates native architecture and the desktop marker
  before invoking APT. It must not accept the Cardputer package as a desktop
  update merely because both are ARM64.
- `packaging/build-desktop.sh` builds natively on AMD64/ARM64, forces a rebuild
  of the FT8/FT4 helpers, validates their ELF machine IDs, and derives library
  version dependencies with `dpkg-shlibdeps`. Desktop audio permits
  `pipewire-pulse | pulseaudio`. A package built on a newer distribution can
  require newer glibc; build locally when the release binary is incompatible.
- The vendored FT8 parser now uses C99 `PRIx64` format macros for portable
  `uint64_t` logging; preserve this change on both ABIs.

## Desktop audio and interface

- **Settings → Audio** selects real internal or USB capture hardware.
  Automatic selection prefers USB, then another real hardware microphone.
  The user's uConsole has no onboard mic, but a Linux laptop can have one.
- `app/voice.py`: `CaptureDevice` / `capture_devices()` enumerate ALSA hardware,
  excluding monitor, dummy and loopback devices. Stable selections use
  `plughw:CARD=<card-id>,DEV=<device>` rather than a changeable card index.
- `voice_device` is an app preference in `ProfileStore`, not a per-radio field.
  A missing explicitly selected microphone blocks PTT instead of silently
  selecting another device. Saving microphone selection requires disconnecting.
- Navigation artwork, minimum window dimensions and table row heights follow
  actual font metrics, including KDE/XWayland HiDPI cases. Preserve native
  font rendering rather than scaling the old Cardputer framebuffer.
- Settings now has Radio profiles, Station, FT8 / FT4, Logging & updates, and
  Audio sub-tabs. `show_updates()` selects Logging & updates at index 3.
- The `--test-audio` path waits for radio logout and playback shutdown before
  reporting its result; it no longer assumes two seconds is enough cleanup.

## Cardputer voice and Icom pacing

- When ES8389 capture hardware is present, Cardputer microphone capture uses
  ALSA's `pulse` device with explicit PipeWire source
  `alsa_input.platform-sound.stereo-fallback`. This avoids capturing a speaker
  monitor or preferring an attached USB dongle over the built-in codec.
- `Receiver` supplies a Cardputer-only `pause_playback` callback. Voice enters
  a pausing phase before opening the microphone, polls playback shutdown
  without blocking CI-V, and has a bounded busy timeout. Playback can resume
  after voice; the callback is reset during receiver cleanup.
- Icom voice uses 20 ms frames (48 kHz mono S16 = 1,920 bytes), split by
  `send_voice_frame()` into tracked packets of at most 1,364 bytes. The current
  radio TX buffer is 150 ms, with a 20 ms allowance for voice tail draining.
- `Pacer.advance_audio()` avoids bursting a backlog after a late tick.
  `Microphone` accepts a frame duration. Preserve the distinction between
  20 ms Icom sessions and the default 10 ms pacing used by other callers.
- These changes follow the IC-705 silent-voice report. Code changes and tests
  are not proof that the reporter's IC-705 RF/audio problem is resolved.

## Clock verification

- `_clock_query()` retries failed, empty, unavailable or timed-out command
  replies once, within a two-second budget **per command**, with a short gap.
- A valid negative health report is not retried or replaced by an old cached
  success. Malformed chrony data still fails verification. Persistent errors
  identify which query/check could not be verified.
- The existing 250 ms error/correction limit, bounded chrony holdover, source
  checks and clock-jump stops remain in force. Do not bypass them to address
  transient command failures.

## Documentation and validation limits

- README and `docs/UCONSOLE.md` now describe Linux desktops generally, the
  three package choices, local native builds, microphone selection and scaling.
- `docs/SETUP.zh-CN.md` expands same-LAN, routed remote access and troubleshooting
  guidance; consult it before answering Chinese IC-705/PTT support questions.
- The README reports Kubuntu/KDE HiDPI, internal microphone capture and live
  IC-7300MK2 receive testing. It separately leaves live desktop microphone/RF
  validation pending. Do not turn capture/receive validation into a TX claim.
- A remaining documentation discrepancy: the Chinese Auto CQ paragraph says
  one initial CQ, while `DEFAULTS['auto_cq_count']` is 2 and configurable.
  Prefer current settings/source when describing the default; this sync task
  records the discrepancy without modifying the user's upstream behavior.

## Local sync verification

The checkout was fast-forwarded without overwriting local changes. Reviewed
all four incoming commits and verified the published 0.28.2 release has the
three architecture/platform packages plus checksums. Focused verification passed: **90 existing tests** — 15 clock-health,
7 Linux platform/update, 24 voice, and 44 desktop/receiver-responsiveness
checks. This was focused validation, not a rerun of the entire suite.
No device installation, radio connection, transmission or new release is
part of this source-sync operation.


## Clock/map reliability follow-up (0.29.3 development)

- macOS timing now requires two precise agreeing SNTP sources from Apple,
  Cloudflare and Google. Network queries run in a daemon worker about every
  45 seconds; station checks return immediately. Keep the 250 ms error budget,
  two-minute bounded holdover and continuity guards. One noisy source can be
  rejected only when two safe sources agree; genuine disagreement blocks TX.
- Shared Map code loads recent PSK Reporter XML history in its own worker and
  retains live MQTT. History refresh attempts are limited to one per five minutes
  per callsign, including failures/restarts, with private persistent cache data.
  The XML parser shares spot validation/dedup with MQTT and bounds response size.
  Map cache paths now use runtime.config_directory(), including native Mac paths.
- Validation passed 488 shared/platform plus 16 Mac tests. The installed Mac map
  displayed 231 stations after history loading, with no radio session. Actual
  background time verification agreed around +81 ms; cached checks took 0.03 ms.
- The Mac development app is installed in /Applications. The Cardputer's older
  0.27.2 install received only propagation.py, map_view.py and runtime.py as a
  reversible map hotfix, with originals in /var/backups/icomzero-map-0.29.3.
  Do not describe that device as a full 0.29.3 package installation. uConsole
  was unreachable at its hostname and saved IP during this validation.


## Explicit highlighted calls (0.29.4 development)

- Call Selected is a distinct desktop FT8/FT4 footer button and compact Tab menu
  action. Enter invokes it for the highlighted decode. CQ responses start with
  the operator callsign/grid; recent addressed messages still use sequence-aware
  continuation, opposite-period timing and Auto audio offset selection.
- Manual calls/replies no longer consult the previously-worked discovery filter.
  Automatic hunting retains its eligibility checks; normal RF/clock/readiness
  and recent-decode checks still apply to the explicit selection.
- Passed 492 shared/platform plus 16 Mac tests, including controller/menu CQ
  routing. Two targeted tests passed against the Cardputer's installed modules
  using mock radio I/O. Its native menu/entrypoint and station dispatcher received
  a reversible hotfix; backups are in /var/backups/icomzero-call-selected-0.29.4.
- The Mac app was armed in Auto CQ, so the signed/verified 0.29.4 development
  bundle was staged in the private Application Support/ICOMzero/staged folder.
  After the operator stopped TX, 0.29.4 was installed in /Applications and
  bundle/helper checks passed. No RF was initiated.

## Audit follow-up (0.30.0, 2026-12-16)

- Icom mode dispatch accepts 0/1/2/3/4/5/7/8, adding AM/RTTY/RTTY-R. This fixes the transport whitelist; profile/RF hardware validation remains separate.
- The internal `rrr` stage now sends RR73. Only successful completion (including the existing confirmed return-to-RX requirement) records this terminal message. An incoming final 73 is no longer required. Received RRR/RR73 still gets 73; repeated acknowledgments do not duplicate the log. Keep the legacy internal stage name for session journals/state compatibility.
- Upload-worker database snapshot and error-reporting writes are guarded. Retry stays bounded by the existing minute interval or explicit Retry uploads. Re-read each pending payload before sending and regenerate ADI so old malformed serialized records do not survive the fix. Serialize edit/delete against individual uploads, without holding SQLite transactions over HTTP or blocking normal contact inserts behind network requests.
- `log_management.py` contains local editing/deletion/import. Keep IDs/log numbers stable on edit, rebuild only the local worked index, and leave provider history/copies intact. Unsent edited outbox rows become `review`; explicit Sync Log is the reconciliation action. File imports are bounded to 16 MiB/50,000 records, parsed before one transaction, deduplicated and never automatically uploaded. Provider sync may re-import a locally deleted remote contact; remote deletion/update is not implemented.
- ADI is an ASCII format, not a UTF-8 byte-count format. Normalize accents, replace unsupported characters, and regenerate ADI on export/upload. Preserve source notes in payload/CSV and add ADX with COMMENT_INTL for full Unicode. See https://www.adif.org/317/ADIF_317.htm. Existing character-count Unicode ADI can still be read by the legacy parser; arbitrary nonstandard UTF-8 byte-count files are not claimed supported.
- Native receive decoding does at most two passes. Subtract only first-pass CRC-valid re-encoded GFSK, fitting local quadratures and a refined start, then decode the residual. Retain first-pass messages, deduplicate payloads, and estimate SNR against the original waterfall. Synthetic overlap tests recover weak FT8/FT4 messages missed by one pass. Same-carrier/very close interference and all crowded-band conditions are not solved.
- `gfsk.h` shares the unchanged encoder synthesis with subtraction. A private temporary hash cache spans decode subprocesses within one receiver session (including early/full passes), is bounded to 512 calls, ages over 180 helper runs and is deleted on worker exit. Hash lookup has bounded full-table scans and avoids equal-age ambiguous collisions. This improves receive hash resolution, not automatic TX to arbitrary nonstandard calls.
- Desktop log widgets/dialogs are extracted into `desktop_log.py` and colors into `desktop_theme.py`; compact log already lives in `log_ui.py`. Remaining desktop radio/digital screens and `app/icomzero` still need incremental extraction rather than a large unrelated rewrite.
- Push/PR CI covers native Linux AMD64/ARM64 and Mac regressions without radio hardware. `diagnostics.py` uses an allow-list; never add raw profiles, error bodies, logs, credentials, addresses or station identity. See `docs/RADIO_TESTING.md` for the hardware checklist. Cardputer export identifies the configured model; it is not an active-session capture.
- Mac title is simply `ICOMzero · VERSION`. Removing the title suffix does not change signing/notarization or platform support. Native Tk smoke validation used isolated disposable settings and no radio connection.

- Release validation: 523 regressions passed locally and on native Linux AMD64/ARM64 and macOS CI. Native Tk log/edit/title/diagnostics smoke passed with disposable settings, without radio I/O.
- Final Debian package verification caught an omitted explicit module list before publication/installation. `packaging/stage.sh` now installs `app/*.py` plus explicitly selected datasets. A Linux integration test runs the real staging script, compares every source module and imports the newly extracted screens/log backend from the staged tree. Mac bundling already discovers all Python modules and was unaffected.

## 0.30.0 installation and publication (2026-12-16)

- PR #36 merged; GitHub release v0.30.0 includes Cardputer ARM64, desktop ARM64/AMD64, Apple Silicon DMG and a combined SHA256SUMS. Release commit includes the complete Debian module-staging fix. All uploaded asset digests were compared with the local artifacts.
- Release source passed 524 tests on Linux, including the real staged-package integration; Mac runs the same suite with only that GNU-install-specific test skipped. The earlier 523-regression suite also passed fully on all three CI platforms.
- /Applications/ICOMzero.app is now 0.30.0. The previous bundle was backed up privately under Application Support/ICOMzero/app-backups; settings and logs were preserved. Signature, bundle/helper and DMG checks passed.
- mesh.local received the complete 0.30.0 Cardputer package, replacing dpkg's old 0.27.2 plus hotfix installation. No active app was interrupted. Offline native decoding recovered both overlapping synthetic stations in about 0.634 s (FT8) and 0.585 s (FT4), without radio/network I/O. These measurements are not live crowded-band/RF validation.
- uConsole was unreachable at clockworkpi.local and 192.168.1.87, so its installation remains pending. The native desktop ARM64 release asset is available for its updater.
- Official AppBuilder publication created CardputerZero/packages PR #1681, which passed validation and merged automatically. The global and China app-store catalogs and APT index all verified 0.30.0 with the exact package checksum; deployment completed successfully.

## Cardputer Auto CQ deadline stall (2026-12-27)

- Passive inspection of the active zero.local 0.30.0 session showed synchronized time, PTT false, TX-ready true and no RF fault, but Auto CQ remained at “Telemetry recovered · waiting for next transmit period.” It had completed one CQ. Native process timing showed an early decoder launch at UTC slot phase 14.129 s and completion at phase 4.124 s of the next slot (~10 s), followed by another full two-pass job. Received messages were arriving several seconds after each boundary.
- Root cause: both early and full captures ran two-pass cancellation, and the serial decode queue could not complete the preceding RX slot inside Sequencer.next's existing 0–200 ms scheduling window. The station correctly refused to queue late transmissions; telemetry recovery wording was stale rather than the current blocker.
- Run one pass on early captures (13.8 s FT8 / 6.2 s FT4). Full-capture cancellation is opportunistic: cap its subprocess timeout at the time remaining before the next early capture minus 0.5 s, skip expired work and preserve early messages/readiness on timeout. Do not bypass phase_ready, clock, RF or PTT checks. Discard stale generations before spawning helpers.
- New private station-status fields expose last decoded slot, successful decode duration/pass count, deadline skips, timeouts and capture drops. They exclude traffic and credentials. Tests cover pass selection, FT4's shorter deadline, early-result preservation, expired background work, and complete waveforms with +250 ms timing and 150 ms receive-latency allowance.
- The operator is running separate NC and Florida radios with the same callsign. Own CQs are ignored, but third-party FT8 replies contain no originating-device identity. Independent stations on the same band can both accept a reply to the shared callsign; there is no cross-device session coordination. This is separate from the observed CPU/decode deadline failure.

- After the operator closed ICOMzero, installed a reversible three-module hotfix (`ft8.py`, `digital.py`, `ft8station.py`) on zero.local. Originals are under `/var/backups/icomzero-decoder-deadline-20261227`. The dpkg package/version remains 0.30.0; this is not a new store package. The staged four-test suite passed on the device before installation. An offline 24-signal benchmark decoded all 24 in 0.379 s with the fast early pass versus 5.610 s for full cancellation; no RF was initiated. Live post-restart verification still depends on the operator reopening/rearming the app.

## Wi-Fi power saving on startup (2026-12-27)

- Both Linux frontends call wifi_power.ensure_disabled before constructing the UI. Only physical Wi-Fi interfaces identified through sysfs phy80211 are touched; macOS and wired-only systems return immediately. Read back `iw get power_save` instead of treating a set command's exit status as proof.
- The installed `/usr/libexec/icomzero-wifi-power` is a root-owned isolated-Python copy of wifi_power.py. Its CLI accepts no arguments and only disables Wi-Fi power saving, then saves `802-11-wireless.powersave=2` for active NetworkManager profiles identified by UUID. No connection down/up/reapply, NetworkManager restart, interface reset or radio command is issued. Profile preference persists after app exit.
- Packaging includes a mode-0440 sudoers entry permitting exactly this no-argument helper, not generic iw/nmcli/Python/root shells. The app invokes sudo noninteractively; helper ownership/writeability is checked and a startup warning is shown if setup/driver support is unavailable. The helper uses trusted absolute system-tool paths and bounded subprocesses, and returns only interface/result metadata. Linux packages require iw and sudo; NetworkManager persistence is optional for unmanaged adapters.
- Startup support can be copied onto the running Cardputer without restarting its active Auto CQ session; current Wi-Fi power saving was already disabled. A non-root helper check after installation verifies headless/passwordless startup works independently of sudo credential caching. Never deliberately re-enable power saving during an armed session just to test the transition.

- Installed the helper, narrow sudoers entry, wifi_power.py and startup entrypoint on zero.local without restarting the app. Both staged and installed sudoers syntax checks passed. `sudo -k -n -- /usr/libexec/icomzero-wifi-power` succeeded without a cached credential and returned disabled/profile_saved wlan0 with no failures. Eight policy tests passed on the device; the normal non-root ensure_disabled call returned no warning. Originals are under `/var/backups/icomzero-wifi-startup-20261227`.


## Cardputer PTT acknowledgement recovery (2026-12-27)

- Passive diagnostics captured a PTT-off failure with control/CAT/audio UDP packets only ~0.2 seconds old while CI-V replies and PTT readback were ~4.4–4.7 seconds old. Wi-Fi power saving was already disabled. This distinguishes an unresponsive CI-V/control bridge from complete network silence; packet freshness alone cannot establish RX.
- Route completed PTT-on/off acknowledgement failures through existing bounded receive-only Recovery when automation/sequence and clock are healthy, the receiver is connected and no RF fault is present. Preserve partner/stage/parity/queue, remove pending frame credit, and require post-refresh RX/tuner/meter/readiness checks before the next normal slot. Existing 30-second / three-refresh / repeated-recovery limits remain. Never assume PTT off, transmit late, clear actual RF trips or log a failed terminal frame.
- A delayed RX reply or Pacer.close must not mutate a failure already published through Job.done into success or replace its error. Late acknowledgement only completes cleanup.
- Validation: 526 shared/platform regressions (one GNU-staging test skipped on Mac) plus 16 Mac tests passed. Five targeted regressions passed against staged source on the Cardputer without RF. This is staged source, not a released package; installation/restart and live operator verification are separate.

- With operator authorization, closed the Cardputer app through SIGTERM/normal cleanup, then installed and byte-verified the three tested modules. Originals are under `/var/backups/icomzero-ptt-ack-20261227`; installed files compile. Left the app closed and automation stopped. Device remains dpkg 0.30.0 plus reversible source hotfixes; live post-restart recovery is not yet verified.
## Mac quit hang (0.30.1 development, 2026-12-16)

- The frozen installed 0.30.0 process had already reached Python finalization and closed all network sockets. A native sample showed the main thread in sounddevice's atexit → Pa_Terminate → AudioOutputUnitStop mutex wait, while a notification worker and Core Audio callback were also waiting in stream-stop locks. The process was force-closed only after checking its executable identity and confirming no network sockets remained.
- Replace only local notification-beep playback with a private temporary WAV played by `/usr/bin/afplay`, bounded to two seconds and cancellable through the Sounds shutdown event. Terminate/reap the child with a bounded kill fallback and remove the temporary file. Receive playback and microphone transport remain unchanged.
- Sounds.close now waits for the bounded notification worker to cancel/exit rather than leaving a short-lived PortAudio stream running into Python's atexit cleanup. Reject new beeps once closing starts. Preserve existing RX/PTT-off/socket shutdown ordering.
- Four focused regressions cover WAV contents/privacy, no in-process PortAudio stream for beeps, cancellation/kill fallback and worker shutdown. A real Mac subprocess initialized PortAudio, ran 15 silent notification/quit cycles in about 1.3 seconds and finalized/exited normally; no radio I/O or system-volume changes were used.


## Combined 0.30.1 release preparation (2026-12-27)

- Merge decoder/PTT/Wi-Fi changes with the previously tested Mac notification/quit fix. Resolve only documentation conflicts, preserving both histories. The release includes the complete Wi-Fi helper/sudoers packaging, not just the device's Python hotfixes.
- Build Apple Silicon DMG locally with layered icon, ad-hoc signature and the existing macOS boundary; native Linux AMD64/ARM64 packages are generated by a manually dispatched GitHub workflow after the full native test suite. The ARM64 job also builds the Cardputer package with official AppBuilder tooling. No radio or transmission is required for packaging.


## Store path policy correction (0.30.2, 2026-12-27)

- The 0.30.1 store submission (#2034) failed the official install-path policy: `/usr/libexec` and `/etc/sudoers.d` are not accepted package locations. Closed that submission; mark interim GitHub 0.30.1 as a prerelease. Do not bypass this restriction in maintainer scripts.
- 0.30.2 ships the fixed helper at `/usr/lib/icomzero/wifi-power`, and the no-argument sudo rule only as `/usr/share/doc/icomzero/icomzero-wifi-power.sudoers` (0644). The package installs no sudoers entry. An administrator explicitly validates and installs the template once, as documented in README; application startup still verifies the root-owned helper and reports missing permission/driver support.
- This changes the helper path from the earlier manually installed Cardputer hotfix; migrate the operator's approved sudo rule when installing 0.30.2. Do not treat the old `/usr/libexec` rule as authorizing the new path. The operator previously authorized Wi-Fi power saving to be disabled on every launch.
- All 18 focused Wi-Fi/PTT/Mac-quit regressions pass after the path change. Native release jobs run the full suite again, and the official path-policy script is fetched for an explicit binary-package precheck before resubmission.


## 0.30.2 installation and publication (2026-12-27)

- Native AMD64/ARM64 release jobs passed all 546 tests before building. All three Debian artifacts were extracted and compared with every current Python module; both helper ELF architectures were checked. The Cardputer artifact passed the official install-path policy locally and in store validation. Apple Silicon DMG built with the layered icon and passed disk-image checksum verification. All five GitHub asset SHA-256 digests matched their local artifacts.
- Published GitHub v0.30.2 with Cardputer ARM64, Linux desktop ARM64/AMD64, Apple Silicon DMG and SHA256SUMS. Interim v0.30.1 is a prerelease, superseded by 0.30.2. Store PR #2036 passed validation and automatically merged; both global and China public catalogs advertise 0.30.2 with the exact Cardputer package checksum. The original HTTPS uploader completed; an attempted alternate API transport was unnecessary and created no additional PR.
- Installed the complete 0.30.2 package on the closed Cardputer (replacing dpkg 0.30.0 plus hotfixes). Explicitly validated/migrated this operator's previously authorized Wi-Fi rule to `/usr/lib/icomzero/wifi-power`. Both visudo checks passed; ordinary unprivileged startup returned no warning, and a fresh sudo -k -n invocation disabled/verified wlan0 and saved its profile preference. Left the app closed and Auto CQ stopped; no RF was initiated. Live post-restart recovery still awaits operator observation.
- The Mac and uConsole were not installed/restarted during this publication. Native desktop/Mac assets are available through the updater/releases. Future Cardputer release builds now fetch and execute the store's authoritative path policy before artifact upload.


## CI notification cleanup (2026-12-27)

- Main push + main-target PR triggers replace all-branch push + all-PR triggers; Markdown-only changes skip regression tests, and workflow dispatch remains available. This removes duplicate push/PR notifications and the full three-platform checks triggered by release notes alone.
- Routine Mac tests use supported native Apple Silicon macos-15. The macos-26 pool remains selectable manually for supported-OS validation; the distributed Mac deployment target is unchanged. Do not claim macOS 15 test success alone validates the shipped macOS 26 bundle.
- Add bounded job runtimes, transient APT download retries and avoid unrelated Homebrew auto-update/cleanup. Keep test failures strict and failure emails enabled; no personal notification settings or external store workflows are changed. See docs/CI.md for retained release validation and infrastructure limits.

- Validation: both workflow files pass actionlint. The first live run after cleanup (#52205095605, commit 083f17e) passed Linux AMD64, Linux ARM64 and macOS 15; the Mac runner acquired promptly and executed the full suite. This documentation-only follow-up should be excluded by the new trigger filter. The application and published packages are unchanged.
