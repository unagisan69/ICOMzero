# Changelog

## 0.30.5 — 2026-12-29

- On macOS and Linux, FT8 and FT4 now have a shorter waterfall, separate RX and TX markers, searchable band activity and hover tips. New decodes scroll into view without changing your manual selection.
- Selected Station follows the live exchange and shows grid, distance and bearing when available. Call CQ and Auto CQ sit side by side. Use Stop Auto CQ to end automatic calling.
- Use the ••• menu for POTA Hunt, Auto CQ POTA, Record selected QSO and Clear warning.

## 0.30.4 — 2026-12-29

- Add a rolling 24-hour worked-station filter for the current FT8 or FT4 band and mode. Preserve the previous Off and All time options. Refresh old provider history with Sync Log to include timestamps.

## 0.30.3 — 2026-12-28

- Add the FT8 and FT4 receive waterfall to macOS and Linux desktops. Click to set the session TX audio frequency or choose Auto Hz. Keep the chosen frequency across Auto CQ, replies and late acknowledgments. The marker locks during queued and active transmissions. Cardputer keeps its existing layout.
- Keep a highlighted decode until the station accepts Call Selected or Reply. Display the next message and frequency on acceptance or the reason a call could not start.

- Avoid duplicate branch/PR regression runs and skip Markdown-only changes. Use native Apple Silicon macOS 15 for routine tests, retaining explicit macOS 26 validation through workflow dispatch. Bound jobs and retry transient APT downloads; real test/package failures remain failures.

## 0.30.2 — 2026-12-27

- Comply with Cardputer store install paths: place the optional Wi-Fi helper under `/usr/lib/icomzero` and ship its privilege rule as a documentation template. An administrator explicitly validates/installs that rule once; packages never install sudo policy automatically. Keep startup verification and visible failure warnings.

## 0.30.1 — 2026-12-27

- Recover missing PTT-on/off acknowledgements through the bounded receive-only control-link refresh instead of immediately ending automation. Require fresh confirmed RX, safe meters and TX readiness before retrying the preserved exchange on a later period; failed transmissions never log. Keep published failures immutable when delayed replies arrive.

- Disable and verify Wi-Fi power saving before opening either Linux frontend. A root-owned, no-argument helper has narrowly scoped passwordless permission for this operation; persist the active NetworkManager Wi-Fi profile preference without reconnecting. Show a startup warning if permission/driver support prevents the change. macOS and wired-only systems are unchanged.

- Run a fast single-pass decode on the reply-critical FT8/FT4 capture, then run two-pass cancellation on the full capture only within the time remaining before the next early capture. Preserve early decodes when background work times out or expires.
- Bring early capture to 13.8 s for FT8 and 6.2 s for FT4, retaining complete nominal frames plus timing/receive-latency allowance. Keep the completed-decode, clock and RF transmit guards intact.
- Include decode pass durations, readiness slot, timeouts, deadline skips and capture drops in private Auto CQ status journals.
- Prevent the observed Mac quit hang in PortAudio finalization by playing notification beeps through a separate, cancellable afplay process. Cancel and reap beep playback during orderly shutdown; keep radio/socket cleanup intact.

## 0.30.0 — 2026-12-16

- Accept AM, RTTY and RTTY-R mode commands on Icom, alongside the existing modes.
- Send RR73 after an R-report and record the contact after successful, confirmed TX completion without requiring a final 73. Failed/interrupted TX does not log. Keep late 73 acknowledgments and duplicate protection.
- Keep the upload worker alive through locked/failed database reads, including failures while recording another upload error. Regenerate ADI from the current payload before sending.
- Export ASCII-safe ADI and Unicode-preserving ADX; retain original notes in SQLite/CSV/ADX and regenerate legacy stored ADI during export.
- Add local log editing/deletion and bounded, transactional ADIF file import on desktop and Cardputer. Preserve IDs/numbers on edit, refresh local worked history, keep remote logs unchanged and pause unsent edited uploads for review.
- Subtract CRC-valid FT8/FT4 signals for one extra decoding pass; retain a bounded session-private callsign hash cache across helper processes, with expiry and collision/full-table guards.
- Add push/PR regression workflows for native Linux AMD64/ARM64 and macOS, shareable diagnostics and a hardware tester checklist. Extract desktop log widgets/dialogs and shared colors into separate modules.
- Remove the macOS Preview suffix from the window title.
- Stage all application Python modules in Debian packages so extracted screens/logging modules cannot be omitted; validate staged imports before publication.

## 0.29.4 — 2026-12-15

- Support both Debian 12’s Paho MQTT 1.x and newer Paho 2.x callback APIs for live reception maps.

- Add Call Selected to desktop FT8/FT4 and the Cardputer decode menu. Enter invokes the highlighted call: CQ responses send the operator’s callsign/grid on the opposite period and follow the selected audio offset; addressed exchanges retain sequence-aware continuation. Explicit manual calls/replies are no longer rejected by the previously-worked discovery filter. Clear the highlight and follow newest after invoking the action.

## 0.29.3 — development changes included in 0.29.4

- Verify Mac time against three independent sources in parallel and require two precise agreeing measurements inside the existing 250 ms error budget. Ignore an isolated noisy source when two agree; retain clock-jump, expiry and genuine disagreement stops. Refresh in the background about every 45 seconds so a slow time server cannot block station control.
- Load up to 24 hours of PSK Reporter history when Map opens, alongside the live MQTT feed. Fetch in a separate worker no more than once per five minutes per callsign, persist attempt limits and reports, deduplicate history/live data, and use the native private config location on macOS. Clarify that the displayed count represents stations after band/mode/time filtering.

## 0.29.2 — 2026-12-15 — Apple Silicon macOS preview

- Publish the first Apple Silicon macOS 26+ preview DMG on GitHub. Mac updates select published Mac assets, including previews, while Linux/Cardputer keep their stable release channel. The Mac preview is ad-hoc signed and not notarized.
- Add a layered receiver icon source with an automatic tinted appearance and an Xcode asset-compiler build step. Package Assets.car and its icon metadata when compiled. Compile and render the icon with Apple’s tools in default, dark, clear and tinted variants, with a matching generated ICNS fallback. Verify the installed app adopts the Mac’s current blue tint in Finder.

## 0.29.1 — macOS preview (unreleased)

- Keep a recent verified Mac clock sample through transient SNTP failures for up to two minutes, with a conservative drift allowance inside the 250 ms timing budget. Invalidate holdover after a clock jump, invalid/unsafe measurement or expiry. Prevent a single missing time-server reply from interrupting the final 73 before contact logging.

## 0.29.0 — macOS preview (unreleased)

- Begin an Apple Silicon macOS port on the shared desktop codebase: native fonts/Command shortcuts, Core Audio receive output and bounded microphone streams, hardware input selection, local notifications, private Application Support paths, and read-only SNTP timing verification with the existing 250 ms bound. Keep Linux/Cardputer adapters intact.
- Bundle Python/Tk, TLS roots, radio catalog, offline maps/countries and native FT8/FT4 helpers in an ad-hoc-signed local .app/DMG. Check Mac updates without recursively launching the frozen app; verified DMGs open for manual replacement. Initial builds target macOS 26+. Live RF, sleep behavior and public signing/notarization remain unvalidated.

## 0.28.2 — 2026-12-15

- Follow up on [@askachao2026’s IC-705 report](https://github.com/CardputerZero/cardputerzero.github.io/discussions/51#discussioncomment-20413592). Pause Cardputer playback before opening the ES8389 input through PipeWire, then resume reception after voice. Pace Icom voice in 20 ms frames with bounded buffering and tail drain. Expand the Chinese remote-access guide.

## 0.28.1 — 2026-12-15

- Retry a failed or empty clock query once before interrupting FT8 or FT4. Persistent verification errors identify the failing check. The 250 ms limit and immediate stops for reported clock faults are unchanged.

## 0.28.0 — 2026-12-15

- Scale desktop navigation and table rows using font metrics. Wait for radio logout and playback cleanup before reporting the receive-only audio test result.
- Build native desktop Debian packages for AMD64 (Intel/AMD) and ARM64, including the uConsole, with architecture-specific FT8/FT4 helpers and release assets. Validate ELF architecture and derive native library version dependencies. Reject mismatched installer architectures and retain the separate ARM64 Cardputer package. Desktop playback supports PipeWire-Pulse or PulseAudio.
- Add a desktop Audio settings tab for choosing an actual internal or USB capture device. Automatic selection prefers USB. A disconnected explicitly selected microphone, missing capture hardware, or a monitor/loopback device never falls back to PTT. Cardputer retains its built-in capture selection.

## 0.27.2 — 2026-12-14

- Avoid false clock-reference expiry from chrony’s historical update interval. Allow bounded holdover up to 15 minutes, or up to one hour for slower update intervals, only while synchronized to an external source and the conservative correction/delay/dispersion/drift bound stays within 250 ms. Retain clock-jump, invalid-source, uncertainty, future-reference and hard-age guards. Show holdover age/error in status and record periodic clock blocks in private diagnostics.

## 0.27.1 — 2026-12-14

- Prefer the shared Cardputer keyboard by stable by-path symlink, falling back to the original internal keyboard if unavailable. Avoid hard-coded event numbers and input grabs; keep key events and held-PTT checks on the same selected descriptor. Addresses the community-reported conflict with cardputer-remote.
- Add Chinese voice PTT/IC-705 instructions, microphone and WLAN modulation checks, and a TX-versus-no-TX troubleshooting split. IC-705 voice silence remains unconfirmed; do not claim the input fix resolves it.

## 0.27.0 — 2026-12-13

- Add a dedicated FT8/FT4 preferences page with keyboard-operable toggle switches on uConsole and compact switches on Cardputer. Toggle hiding worked contacts on the current band/mode, showing all decodes versus CQ/own conversations, and indefinite Auto CQ. Keep direct callers, local TX and retained just-completed exchanges visible under worked filtering.
- Configure CQ calls per round, fallback target count (zero for CQ-only), calls per target, exchange-stage attempts and POTA Hunt attempts. Snapshot automation preferences at start, preserve existing defaults, validate input bounds, and include the chosen policy in private session journals. Indefinite Auto CQ repeats rounds and retries eligible fresh targets until stopped; POTA Hunt continues monitoring activators, Auto CQ POTA remains callers-only, and RF/clock protections remain active.

## 0.26.1 — 2026-12-13

- Place POTA Hunt beside Auto CQ. Keep Hunt monitoring POTA/SOTA CQs only, without falling back to unsolicited ordinary CQ targets. Still answer direct callers, including non-activators and hidden worked stations, and queue callers during an exchange. Preserve monitoring after a contact or bounded unsuccessful attempts, for FT8 and FT4 on both platforms.

## 0.26.0 — 2026-12-13

- Highlight the running Auto CQ, Auto CQ POTA or POTA Hunt control on uConsole and the FT8/FT4 menu button on Cardputer. Use amber while telemetry recovery is pending; retain the selected mode while viewing other tabs. Clicking another automation mode now switches to it.
- Allow digital-mode meter reply gaps up to five seconds, with a pending indication after two seconds and less polling pressure during delays. Preserve immediate fresh high-SWR/high-ALC protection, the three-second tuner deadline and two-second voice deadline.
- Pause interrupted digital transmissions without discarding the exchange or caller queue. Refresh the serial bridge, then retry the full connection if necessary; automatically clear only missing-meter faults after fresh confirmed RX and safe meter replies. Resume originally armed sessions only after TX settings, frequency, radio and clock checks, on the next eligible full transmit period. Stop after bounded recovery attempts; operator stop/close and actual RF faults prevent resumption. Record recovery steps in private diagnostics and automation journals.

## 0.25.1 — 2026-12-13

- Number the newest-first on-screen log from 1 on both devices, continuing across pages and restarting within searches. Preserve saved contact IDs and permanent export serials. Add an offline callsign-derived Country column and country details to both log interfaces, with horizontal scrolling for narrow desktop windows.

## 0.25.0 — 2026-12-13

- Add a Map sidebar tab on uConsole, a Cardputer launcher activity, and an FT8/FT4 menu Map panel that leaves reception and automation running. Plot reported reception paths on an offline Natural Earth world map, with station selection, band/mode/time filters, distance and SNR details. View stations hearing you, local/reported reception, or recent onboard QSOs.
- Use one callsign-filtered TLS PSK Reporter MQTT connection in a background worker, with bounded caches, deduplication and reconnect backoff. Map access never tunes, keys, or uploads reception reports; cached/local data remain available offline. Include service attribution and approximate-location/coverage context.

## 0.24.3 — 2026-12-13

- Decode confirmed strong CW carriers with a short coherent envelope instead of repeatedly gating their marks against broad FFT concentration/noise bins. Preserve faded coherent marks, correct filter edge bias for closely spaced hand-keying, and retain the selected transcript during reacquisition. This recovers repeated CQ/callsign sequences in a private receive capture consistent with an independent offline decoder. Add generated nearby-carrier regression cases; keep existing weak-signal and noise-tail checks.

## 0.24.2 — 2026-12-12

- Preserve CW dot/gap edges on sustained clearer carriers with a 20 ms matched-tone path, aligned to the existing 80 ms detector delay. Keep longer averaging for weaker signals and require eight seconds of carrier evidence before widening detection. Compare private live captures against an independent offline decoder; add generated improving-channel and receiver-noise-tail coverage. Live accuracy remains under evaluation.

## 0.24.1 — 2026-12-12

- Add an adaptive narrow matched-tone envelope for confirmed weaker CW carriers while retaining the existing fast detector for strong signals. Keep noise/contrast checks, recover acquisition lookback, and preserve the displayed weak-signal transcript across packet-gap resynchronization. Validate against two private live receive captures and deterministic filtered-noise fixtures without language or callsign substitutions.

## 0.24.0 — 2026-12-12

- Add a dedicated CW sidebar tab on uConsole and CW activity on Cardputer. Radio CW selection opens the workspace; share the existing radio session without reconnecting between Radio/CW. Keep decoder history and audible reception, with CW-segment waterfall cropping without a spectrum trace and closer default zoom.
- Add single-shot CQ and typed-text transmission through the IC-7300MK2 internal CI-V keyer, with 10–40 WPM and 1–100 W controls. Require fresh native CW/RX, speed, power, break-in and split/RIT/XIT readbacks before sending. Use short bounded text chunks excluded from packet replay; stop on faults, tuning, mode changes and disconnect. Other radio models remain CW receive-only until their text-keyer mapping is validated.

## 0.23.7 — 2026-12-12

- Number onboard log entries persistently, including imported contacts, and add complete-log ADIF/CSV exports on both platforms. Desktop offers a save dialog; Cardputer saves private files under the app config exports directory. Export uses a consistent snapshot and atomic writes.
- Retry lost session-token removal during a two-second disconnect linger and continue receive-only reconnection for a bounded 90-second recovery window instead of stopping after three attempts. Show actual stream-refusal codes rather than labeling every refusal as radio busy. Reduce stable FT8 receive setup polling from 500 ms to two seconds; keep fast preparation and RF telemetry polling/protection unchanged.

## 0.23.6 — 2026-12-12

- Require confirmed completion and fresh RX/PTT readback from the same Icom tuner cycle before reporting success or failure. Clear prior-cycle activity/completion markers when starting a tuner cycle. Keep receive-only band changes available with latched RF warnings, skipping automatic tuning until the warning is cleared.

## 0.23.5 — 2026-12-12

- Snap spectrum/waterfall click tuning to the selected 100/500/1000 Hz step on uConsole. Activating CW decoding enables receive audio and clears mute on both platforms while preserving the selected volume.

## 0.23.4 — 2026-12-12

- Retain timed-out exchanges with successfully transmitted R-reports/RRR for a bounded two-minute late-acknowledgment window. An addressed late RRR/RR73 can receive 73 and complete the old QSO while preserving and resuming the current peer. Log only after successful 73, never duplicate an existing QSO, and reject expired, other-band or unrelated acknowledgments. Operator/RF stops still stop all automatic TX.

## 0.23.3 — 2026-12-12

- Let POTA Hunt answer ordinary CQs as well as POTA/SOTA activators in FT8 and FT4. Prioritize tagged activators; use the standard grid/report exchange for ordinary CQs and retain the direct R-report for POTA/SOTA. Keep retry limits, worked filtering, continued monitoring and fault stops.

## 0.23.2 — 2026-12-12

- Use ICOMzero and the app version as the comment on automatically logged FT8/FT4 QSOs, including POTA Hunt. Remove the direct R-report explanation from the exported comment; unknown reports remain blank. Existing records and user-entered manual comments are preserved.

## 0.23.1 — 2026-12-12

- Send two unanswered own CQs in Auto CQ before hunting other CQs or ending on an empty band, in both FT8 and FT4. Answer a caller immediately if one replies earlier.
- Give FT8 and FT4 separate uConsole sidebar tabs, with an armed/TX dot on the active protocol. Use Ctrl+1–5 and Ctrl+Tab for navigation. Protocol changes stop the previous digital session; Log and Settings remain non-interrupting.

## 0.23.0 — 2026-12-12

- Keep POTA Hunt armed and resume monitoring immediately after a successful QSO. Retain the rest/cooldown after unanswered attempts; never restart after an RF or clock fault.
- Add FT4 reception and transmission on both platforms, with 7.5-second UTC periods, 5.04-second 4-GFSK audio, FT4 band defaults, manual exchanges, Auto CQ, Auto CQ POTA, POTA Hunt, caller queues and the same TX protection.
- Add a dedicated FT4 Cardputer menu entry and an FT8/FT4 selector on uConsole. Switching protocols stops TX and rebuilds capture/sequence state. Log FT4 as MFSK/FT4 ADIF and separate worked contacts by band and mode.

## 0.22.0 — 2026-12-12

- Fix POTA Hunt ignoring an addressed RR73/RRR after its direct R-report. Send 73 in the next opposite period and save the QSO only after successful final transmission. Preserve an unknown received report as blank in ADIF and note the abbreviated exchange. Repeated acknowledgments get another 73 without duplicate logging.
- Add Auto CQ POTA on Cardputer and uConsole: repeatedly send CQ POTA until stopped, work and queue addressed callers, then resume CQ POTA. Never hunt other stations’ CQs. Keep existing TX safety checks and private session journals.

## 0.21.0 — 2026-12-09

- Add Radio-only microphone PTT: hold P on Cardputer or uConsole, or hold the native desktop Talk button. Cardputer uses its built-in capture device; uConsole requires a USB microphone and never falls back to a speaker monitor. Mic level is adjustable and saved.
- Wait for live mic frames, confirmed LAN audio settings and PTT readback before sending voice. Keep normal Radio mode and waterfall, and restore previous input/DATA/offset settings after confirmed RX. Use paced 10 ms PCM packets and drain normal-release audio; emergency stop, focus loss and faults unkey immediately.
- Stop on mic loss, audio stalls, expired UI/key leases, excessive SWR/ALC or the three-minute TX limit. Voice allows normal speech ALC below the redline; FT8 protection remains unchanged.
- Move uConsole icon navigation to an unlabeled vertical left sidebar. Improve dropdown selection contrast, darken decode-table borders and remove the duplicate FT8 Stop TX button; keep the global Stop TX control, Ctrl+1–4/Ctrl+Tab navigation and the FT8 armed/TX indicator.
- Validate missing-mic behavior on uConsole and built-in capture on Cardputer. Live USB microphone/RF voice testing remains pending.
- Open the uConsole desktop window maximized on every launch.

## 0.20.4 — 2026-12-09

- Retry a missing Icom PTT-on confirmation only within a bounded initial key-up window. Stop retries on confirmation, PTT-off/cancel, faults, tuning or expiry; never replay key-up from repair history or reset RF protection on retry. Prioritize PTT and meter readbacks over background polling while confirmation is pending. Include attempt counts in private fault diagnostics.
- Show desktop launch update-check results beside the app version, including unavailable checks and available downloads. Open Logging & updates directly from that status without interrupting the radio session.
- Include the DATA-mode setup repair from 0.20.3 in both platform packages.

## 0.20.3 — 2026-12-08

- Repair FT8 TX setup from current radio readbacks while receiving. Band/mode changes or lost setup writes no longer leave DATA mode disabled permanently after an earlier successful setup.
- Set USB before DATA, request readbacks, and retry only mismatched settings at a bounded interval. Do not change these settings during TX, pending PTT, antenna tuning or a latched RF fault. Keep readback requirements and RF safety limits unchanged.
- Add regressions for DATA clearing after setup, dropped writes, retry limits, mode/data ordering and TX/tuner exclusion.

## 0.20.2 — 2026-12-04

- Wake a standby Icom receiver after authenticated LAN/CI-V setup if normal frequency and mode queries receive no answer. Send power-on only once per connection and pause CI-V commands for three seconds while the receiver boots.
- Skip power-on when the receiver already answers; reconnect recovery does not repeatedly power it on. Closing the app does not power the receiver off.
- Add standby startup, quiet boot interval, already-running receiver and channel readiness regressions, including a simulated UDP radio.

## 0.20.1 — 2026-11-29

- Accept the native Icom 21-byte keepalive format with a zero declared header length. Previously these real-radio pings and replies were discarded, so radio keepalive requests went unanswered and client ping sequences did not advance.
- Preserve strict lengths for other packets and peer/session validation. Keep RF thresholds and telemetry-loss deadlines unchanged.
- Add zero-length keepalive request/reply, conventional-format and malformed/foreign-peer regressions.

## 0.20.0 — 2026-11-29

- Reduce Radio redraw overhead on uConsole by reusing the Tk waterfall image and spectrum objects, caching unchanged tab drawings and band options, and avoiding hidden-widget painting. Limit curve points to source resolution.
- Reduce shared CW detector overhead for small-window noise statistics while preserving the existing linear quantile calculation.
- Replace full CW-text rewrites with incremental append/correction/trim updates. Add a larger, resizable CW pane with a scrollbar, Expand CW/Split view and Close CW controls; W/CW decode shows or hides it.
- Add Region 2 band-edge guides: green lower edges and red upper edges on spectrum/waterfall, plus desktop band-range labels. Use the published IARU Region 2 plan as receive-navigation guidance.
- Set rounded central HF Radio presets, including 7.100 MHz on 40m and 14.200 MHz on 20m. A decoder-only toggle no longer substitutes CW-specific band presets; explicitly selecting CW mode retains its CW presets.

## 0.19.5 — 2026-11-25

- Distinguish incoming replies containing our callsign from our own FT8 transmissions on both platforms: yellowish reply backgrounds with dark blue text, and quieter dark blue TX rows with subdued blue-gray text.
- Give local-TX styling priority even when its text contains our callsign; keep normal CQ and POTA/SOTA styling distinct. Preserve readable native selection colors.
- Update renderer regressions; Cardputer hardware testing remains deferred while offline.

## 0.19.4 — 2026-11-24

- Fix repeated uConsole interface KeyError warnings while native combo-box popdowns have focus. Query the Tcl focus path without converting internal windows into Python widgets; retain normal focus-loss key cleanup.
- Darken the uConsole background, panels, controls and alternating decode rows while retaining readable foreground contrast.
- Use bright yellow for all decode messages containing our callsign on both platforms, including local TX rows, against a dark yellow background.
- Cover native focus-path handling and callsign color rendering in regressions. Cardputer hardware validation is deferred while the device is offline.

## 0.19.3 — 2026-11-24

- Keep completed FT8 exchanges in the current decode history on both platforms. Hide future worked-station CQs while retaining messages addressed to our station, including late acknowledgments.
- Add asynchronous uConsole desktop notifications for saved QSOs and errors, with duplicate-error suppression and a nonfatal fallback when desktop alerts are unavailable.
- Preserve and align uConsole waterfall history by absolute frequency while tuning, retain it across brief scope gaps, and allow clicking the spectrum/waterfall to tune. Ignore clicks in labels or during TX/tuning.

## 0.19.2 — 2026-11-24

- Support chrony clock monitoring for FT8. Check the current remaining system-clock correction and uncertainty instead of treating historical NTP sample offsets as current clock error.
- Keep TX blocked for unsynchronized/local-only sources, stale references, excessive correction or uncertainty, and invalid tracking data. Preserve the systemd-timesyncd fallback.
- Document recommended uConsole time synchronization and add regressions for current/legacy chrony CSV reports and clock safety checks.

## 0.19.1 — 2026-11-23

- Refresh uConsole navigation with rounded icon tabs and a persistent red FT8 armed/transmitting dot.
- Fix the desktop interface TypeError when TX resets meter timestamps to missing values; hide unavailable or stale SWR/power readings until fresh telemetry arrives.
- Share orderly shutdown across Cardputer and uConsole: cancel queued/current TX, stop tuning, request receive state, and wait for transport PTT-off/logout before exiting. Preserve cleanup even when settings or tuning restoration fail; ignore repeated close signals during cleanup.
- Add meter-reset and shutdown-order regressions.

## 0.19.0 — 2026-11-23

- Replace the scaled uConsole interface with native desktop fonts, controls, full-width spectrum/waterfall and resizable FT8/log tables. Keep the Cardputer interface unchanged.
- Add persistent Radio, FT8, Log and Settings tabs. Reception, decoding and FT8 sequencing continue while viewing or syncing logs and browsing settings. Only switching Radio/FT8 hands off the radio session.
- Add native profile, station, logging and update forms; searchable contact history and manual entry. Protect connection/station edits during active sessions and expose global TX status and Stop TX.
- Add Ctrl+1–4 tab shortcuts, Ctrl+Tab cycling, standard keyboard focus/editing and Ctrl+Space emergency stop. Preserve arrow tuning, CW scrollback, zoom and volume controls.
- Cover hidden-session continuity, safe handoff, reconnect behavior, native rendering dimensions and keyboard focus with regression tests.

## 0.18.0 — 2026-11-23

- Add a keyboard-first uConsole/Linux ARM64 desktop frontend with a resizable/fullscreen window and optional pointer navigation, sharing the existing Radio, CW, FT8, Log and settings workflows.
- Use arrow keys for navigation/history and tuning, Ctrl+arrows for zoom/volume, Ctrl+M for mute, Ctrl+Enter for fullscreen and Ctrl+Q for clean shutdown. Preserve held keys through desktop repeat and release them on focus loss. Add native text/punctuation/paste support and cursor movement in shared settings forms.
- Route desktop playback and notifications through the system audio output; retain the Cardputer speaker routing.
- Add a normal Debian desktop package, launcher/icon and separate updater asset/platform verification. Keep the Cardputer package and hardware frontend available.
- Add desktop input, audio and updater regressions, plus uConsole installation/migration documentation.

## 0.17.0 — 2026-11-23

- Add a fourth icon card, Log, to the main menu with a compact onboard contact browser, callsign search and details including upload state.
- Add manual contact entry with UTC date/time, frequency, mode, grid, reports and notes; support FT8/FT4, SSB, CW, AM, FM, RTTY and PSK31 without a radio connection.
- Add full-contact Wavelog/QRZ sync with account-scoped paging, duplicate matching, preserved existing records, visible skipped counts and durable queues for missing local uploads. Keep the older worked-index sync separate.
- Share station identity and provider credentials through main Settings → Station & logging. Mask keys, make connection checks cancellable and bind pending uploads to their configured account.
- Preserve non-FT8 modes/reports in ADIF and keep them out of the FT8 hide-worked index. Browse contacts by contact time rather than import order.


- Add a Simplified Chinese setup tutorial covering installation, native-network radio profiles, listening/CW, FT8, logging, remote access and troubleshooting. Link it from the README and English user guide.

## 0.16.7 — 2026-11-23

- Put Auto CQ first in the FT8 menu, above Bands. Keep selected-decode replies and active automation stop labels attached to the correct actions.
- Keep RR73 and other acknowledgment tokens in the bright message text instead of treating RR73 as a Maidenhead grid locator. Actual grid locators and the smaller signal report remain subdued.
- Add acknowledgment-styling regressions and update menu-routing checks.

## 0.16.6 — 2026-11-23

- Add Fn+F/Fn+X Radio spectrum/waterfall zoom at 1×, 2×, 4× and 8×, centered on the tuned frequency and bounded by the received scope span. The original view remains the widest setting.
- Rescale both displays together, reset differently scaled waterfall history and show the active zoom beside the mode. No radio tuning or scope commands are sent. Plain F/X retains CW scrollback; FT8 controls are unchanged.
- Update keyboard help and operating instructions; cover zoom limits, driver-translated keys, edge clamping, retuning and narrow-bin rendering.

## 0.16.5 — 2026-11-23

- Simplify the FT8 footer with compact rounded controls; show TX and SWR only while armed or transmitting. Preserve its height and red transmit progress.
- Put decode signal strength directly after the Maidenhead grid locator in a smaller font; dim the locator and signal details so the message remains prominent. Keep country/state separately on the right.
- Give the RRR acknowledgment stage four unanswered attempts, including hunted stations, before moving on. Continue immediately when the other station sends 73.
- Re-send a final 73 when a recently completed station repeats RRR/RR73, then resume the interrupted exchange without resetting its attempt count or creating another QSO log. Bound acknowledgment history and queued replies; normal TX safety checks still apply.


- Recover initial radio setup across transient discovery/login failures within a 90-second startup budget, with capped backoff, cancellation and visible retry progress. Disarm the startup deadline once audio and control are ready; retain the existing established-session reconnect and TX-stop behavior.
- Retry a lost Icom capability request without a new login. Distinguish discovery, control handshake, login and capability response timeouts.
- Show unexpected connection-worker failures on screen instead of leaving the previous setup label frozen, while excluding exception input details from private diagnostics.

## 0.16.4 — 2026-11-22

- Refresh the README feature overview, navigation and screenshots; move detailed operating instructions into a linked user guide and update the App Store listing.

- Preserve CW timing through late but contiguous audio. Icom and Kenwood RX sequence gaps now explicitly resynchronize CW; remove the wall-clock delay reset and enlarge the bounded worker queue to absorb packet bursts.
- Learn letter and word gap groups separately from character speed, including stretched/Farnsworth spacing. Keep early spacing decisions provisional and cache the timing model to reduce repeated work.
- Add F/X and Fn+F/Fn+X CW scrollback, including hold repeat. Stay on the reading position while new text arrives; scrolling to the newest line resumes automatic following.
- Keep up to 16,384 characters during a Radio session. Retunes, reconnects, tone changes and audio resynchronization separate segments with a line break instead of clearing the visible history. Use a monospaced CW font, a history-position header and scrollbar while browsing.
- Add regressions for delayed delivery versus actual loss, sequence wraparound, burst handling, stretched spacing, keyboard routing, bounded scrollback and returning to live follow.

## 0.16.3 — 2026-11-22

- Stabilize CW tone acquisition with a bounded spectral history, keyed-energy selection, sub-bin pitch tracking and a short confirmation/lookback. Avoid latching onto a nearby steady carrier; reacquiring a tone resets its speed estimate.
- Measure keying every 5 ms using a local noise floor and narrow tone checks. Remove the fixed peak-level gate that erased fading marks; retain receiver-noise rejection.
- Repair invalid Morse groups using measured gaps across the word, while preserving already-valid letter boundaries; do not use an English dictionary or callsign guesses. Adapt word spacing and avoid premature boundaries while a rising edge is still being confirmed. In-progress words can revise as more Morse arrives.
- Add receive-only regressions for weighted/compressed hand timing, fading, nearby interference, manual off-bin selection, tone/speed changes and receiver noise after a station stops.

## 0.16.2 — 2026-11-22

- Make W toggle CW decoding without changing the radio’s demodulation mode, dial frequency or receive filter. Add an independent CW decoder toggle to Radio settings; native CW/CW-R remain explicit radio mode choices.
- Extend audio-tone search to 200–2800 Hz for CW heard in SSB, and evaluate local tone concentration so another signal elsewhere in the passband does not mask it. Add manual CW tone selection for crowded passbands.
- Add regressions for preserving LSB/frequency on W, higher-pitched CW with another tone, and manual tone selection with a louder interfering carrier.

## 0.16.1 — 2026-11-22

- Tighten CW tone concentration thresholds to reject 250/500 Hz filtered receiver noise without losing the generated noisy 8–35 WPM test messages. Add a filtered-noise regression.

## 0.16.0 — 2026-11-22

- Add receive-only CW/CW-R Morse decoding to Radio. W enters/leaves CW, and S → Mode selects LSB/USB/CW/CW-R. Start decoding only after the radio confirms CW mode; pause on disconnect, tuning or PTT.
- Display live decoded text, automatic tone and estimated speed beneath the waterfall. Use raw audio before volume/mute, a bounded background worker, adaptive spectral/envelope detection and Morse timing. Reset partial symbols across tuning, audio gaps and overruns.
- Add CW receive band presets while preserving CW/CW-R on band changes. Icom CW modes request filter 2 and immediate mode readback; existing voice/FT8 controls remain unchanged.

## 0.15.0 — 2026-11-22

- Redesign the startup menu with Radio, FT8 and Settings icon cards, the active radio name and app version.
- Move connection setup to Settings → Radios. Add named radio profiles with selection, editing, cloning and deletion; migrate the legacy connection privately without discarding volume/mute or logging preferences. Pin each live connection to its selected profile.
- Make Radio → S a radio-only menu for Band and 1000/500/100 Hz tuning steps. Persist the step per profile and apply it to tap/hold tuning.
- Add bounded background GitHub checks at launch, an optional startup-check preference, manual updates, download/installation progress, checksum and package validation, administrator-password entry and explicit restart. Adapt the MIT-licensed MeshCore Zero updater and retain its license.
- Consume nested-menu input events individually so keystrokes are not lost across screen transitions. Preserve radio/FT8 RF protections.

## 0.14.2 — 2026-11-22

- Fix #1: handle the stock Cardputer symbol-layer keycodes in radio setup and FT8 text fields. SYM+B enters a period; punctuation in radio credentials and logging URLs follows the shipped keymap.
- Allow S to open radio settings while receiving, from the band chooser or from Help. Close the receive stream before editing connection settings; retain Fn+S volume control. Add an S - Settings footer hint.

## 0.14.1 — 2026-11-22

- Detect a changed local route address and reopen the radio transport instead of keeping sockets from the previous address. Cancel ongoing transmission through the existing disconnect path.
- Wait up to 90 seconds for a refused Icom stream to become available, using fresh requests on one authenticated session and a capped eight-second retry interval instead of four rapid failures and repeated logins.
- Preserve explicit restart requirements and PTT/RF guards; recovery does not automatically restart Auto CQ or tuning.

## 0.14.0 — 2026-11-22

- Add Settings / Logging → Sync Log for private, incremental Wavelog or QRZ worked-history downloads. Keep imported history separate from contact upload queues.
- Add Hide previous contacts, limited to FT8 on the current band. Filter the decode view and unsolicited automated CQ targets while preserving active exchanges and own transmitted messages. Auto CQ still answers or queues previously worked stations that call you. New local QSOs update the index immediately.
- Use paged background sync with resumable cursors, account-scoped indexes and cached local lookups. Publish the operator-validated log-sync update to the App Store.

## 0.13.0 — 2026-11-22

- Publish the validated FT8 reliability fixes to the App Store: continuous 12 kHz audio without empty tracked audio packets, 300 ms TX buffering with matching PTT drain, complete retransmission-range repair, and bounded CI-V recovery.
- Recognize fast confirmed tuner completion and use continuous readiness deadlines after successful transmissions; preserve RF safeguards and private diagnostics.
- Remove AUTO and POTA text labels from the FT8 status bar. Keep the armed dot, TX/SWR/power indicators and menu controls.
- Verify continued operation and QSO logging on the IC-7300MK2; other radio profiles remain pending physical validation.

## 0.12.5 — 2026-11-22

- Repair every packet in inclusive Icom retransmission ranges, including sequence wrap, rather than only their endpoints. Deduplicate overlapping ranges, bound repair bursts, and preserve idle placeholders for commands deliberately removed from replay history.
- Measure readiness timeouts from the last confirmed ready state, allowing brief CI-V recovery after successful transmissions without reusing an expired startup deadline. Keep an eight-second continuous readiness limit and log readiness failures privately with source/mode/control state.
- Retain 300 ms TX buffering, matching PTT drain, CI-V recovery and all RF guards.

## 0.12.4 — 2026-11-22

- Negotiate a 300 ms Icom FT8 transmit buffer and hold PTT for its matching drain plus a 50 ms margin after the final samples. Preserve UTC packet scheduling and existing transmit watchdog limits.
- Reopen a stalled CI-V bridge after two seconds rather than immediately replacing the whole session at five seconds. Require fresh frequency and mode readbacks before permitting new TX; retain the original five-second failure deadline and RF safeguards.
- Keep audio-channel idle packets disabled. Add buffered-drain and real-UDP control-recovery regressions. On-air validation remains pending.

## 0.12.3 — 2026-11-22

- Do not inject tracked empty idle packets into the audio channel. Retain audio-channel discovery and ping keepalives; the tracked stream contains audio payloads during TX.
- Restart control/CAT idle deadlines after real tracked payloads, matching reference-client idle semantics.
- Advance ping sequence numbers on matching replies instead of repeatedly sending sequence zero.
- Retain RF safeguards and the fast-tuner completion correction. Experimental on-air validation is still required.

## 0.12.2 — 2026-11-22

- End tuner telemetry protection on a confirmed completed cycle even when it finishes within 600 ms. Require fresh tuner and PTT/RX readbacks, support either reply order, and keep the guard active when RX is only cached.
- Start tracked UDP sequence numbers at one, matching wfview and FT8TW discovery/session conventions.
- Keep the experimental 12 kHz audio and staggered polling configuration. On-air audio reliability remains unresolved; local waveform decoding does not establish successful radio modulation.

## 0.12.1 — 2026-11-21

- Use native 12 kHz mono PCM for Icom FT8 receive/transmit and 20 ms TX packets; preserve 48 kHz radio listening. Decode incoming 12 kHz audio directly and encode TX at the negotiated rate.
- Stagger TX meter/state queries at 100 ms intervals (500 ms per meter), reduce pending PTT queries to 100 ms, and allow four polling rounds before a missing FT8 meter stops TX. Keep high SWR, excessive ALC, PTT, clock and connection protection.
- Pace TX sample delivery against a monotonic deadline while retaining UTC clock-jump detection and stall shutdown.
- Experimental reliability update: hardware RF output and sustained contact performance still require operator validation.

## 0.12.0 — 2026-11-21

- Preserve an existing designated FT8 dial on entry; otherwise require band selection before setup/tuning/TX. Show the active band beside power and in the menu. Revalidate after reconnection without automatically resuming RF.
- Use IC-7300MK2 USB-D/FIL1 and DATA MOD/LAN with explicit mode/filter/source readback. Disable split/RIT/XIT during receive setup and preserve original settings for restoration.
- Reconnect after DHCP/address-change socket errors, request RX on recovery, retain latched RF faults, and preserve underlying network/channel-close reasons. Add channel/CIV reply-age diagnostics.
- Add offline USA-XX registered-state labels from a minimized FCC callsign/state database; keep unknown states explicit and preserve foreign operating entities. Include source provenance and a reproducible extraction tool.

## 0.11.0 — 2026-11-21

- Change Auto CQ to one own CQ, then up to five distinct strong recent CQ targets with two calls each before no-response stop.
- Add POTA Hunt: monitor tagged POTA/SOTA CQs, send a direct R-report at the opposite UTC period/audio offset, allow three unanswered attempts per stage, then rest and continue monitoring. Require actual exchanged reports for logging.
- Clear latched RF warnings with Enter after confirmed receive state; remove the Tab menu clearance step and prevent the same key from starting a reply.
- Move receive filtering/capture off the network pacing thread, bound packet-drain work, and reset capture alignment on queue overruns. Cache unchanged decode rows while refreshing live TX/meters.
- Add private transport-loop gap diagnostics. Retain all existing SWR/ALC/telemetry, clock, PTT and pacing safety limits.

## 0.10.0 — 2026-11-21

- Queue fresh callers who address the station during another exchange; refresh/deduplicate entries, expire stale callers, and prioritize queued contacts after completion or abandonment.
- Replace four own CQs with two CQs, then up to two distinct strong recent CQ targets with two initial calls each. Keep opposite-slot timing, Auto audio frequency, per-stage exchange retries and existing RF/clock safety stops.
- Avoid completed stations, unsupported compound/hashed targets and stale/busy CQ candidates; prepare target transitions before encoding, and journal queue/ranking/expiry decisions.
- Center and wrap notifications and RF warning cards; highlight tagged POTA/SOTA CQ rows in green.
- Bundle licensed offline BIG CTY country/territory lookup with exact exceptions, portable prefixes, compact decode labels, selected-decode entity display and optional local CTY.DAT import.

## 0.9.0 — 2026-11-21

- Add explicitly started Auto CQ: four unanswered CQs, four unanswered attempts per contact stage, then resume CQ after a completed contact or an abandoned attempt. Wait for the final receive opportunity before stopping.
- Show AUTO while running; Stop Auto CQ, Stop Transmit, exit, band/settings changes and RF/clock/connection faults cancel the session.
- Keep private per-session JSONL journals of received decodes, transmitted messages, timing, frequencies, reports, state decisions, meters, logging status and stop reasons.
- Play a short completion beep for newly saved QSOs, with a saved QSO beep setting, and a distinct sound when Auto CQ stops after four unanswered calls. FT8 receive audio remains muted.

## 0.8.0 — 2026-11-21

- Reveal local TX rows after the complete 15-second period, show a red armed dot, and animate the UTC progress bar in red while transmitting.
- Continue highlighted contacts from their latest grid/report/acknowledgment stage, including R-report → RRR, with retained known reports and opposite-slot timing.
- Default TX audio frequency to Auto: follow the selected station’s offset, or use 1500 Hz for an unanswered own CQ. Numeric manual settings remain supported.
- Add selected-decode Record QSO review/save with required exchanged reports and duplicate protection; reuse the existing Wavelog/QRZ outboxes.
- Show a green QSO-saved popup after a new local save.
- Smooth and round the watt readout while retaining raw safety meters and private steady-power diagnostics.

## 0.7.5 — 2026-11-21

- End RF telemetry assessment when RX is confirmed, keeping any real fault latched. Begin a new episode only when the next PTT-on is sent.
- Fix false SWR telemetry-loss faults between CQ cycles when command pacing briefly delays the next PTT request.
- Apply matching RX confirmation to Kenwood as well, so an early RX readback cannot end a newly requested TX episode.
- Add a deterministic regression reproducing a 30-second CQ gap and deferred PTT dispatch; retain all active-RF SWR/ALC and telemetry-loss limits.

## 0.7.4 — 2026-11-21

- Prepare FT8 waveforms before the transmit slot and queue frames within its first 200 ms. Request PTT up to 500 ms before the unchanged UTC slot +0.5-second audio start.
- Require PTT readback to match the requested TX/RX state and poll pending confirmation every 50 ms. Keep tuner-stop commands ahead of confirmation polls.
- Retain confirmed-TX gating and late/stalled-frame cancellation; distinguish a return to RX during a frame from initial PTT confirmation failure.
- Include PTT timing and audio-start state in private failure diagnostics.

## 0.7.3 — 2026-11-21

- Allow a bounded three-second meter pause during internal antenna tuning; retain the 1.2-second missing-telemetry deadline for FT8 frames.
- Keep immediate shutdown for fresh SWR above 2.0 during both tuning and FT8 transmission.
- Disable unused network spectrum output in FT8 and restore its prior state on exit, without changing the radio’s front-panel scope display.

## 0.7.2 — 2026-11-21

- Retry temporarily refused or zero-port Icom stream requests as fresh transactions within the authenticated session, with bounded backoff.
- Give login and secondary UDP stream startup independent eight-second budgets; start CI-V readback timing when the command channel opens.
- Preserve the underlying connection failure reason on screen and in bounded, private connection diagnostics.
- Add UDP radio-emulator regressions for busy replies, explicit refusals and first audio arriving after the old three-second limit.

## 0.7.1 — 2026-11-21

- Preserve a successfully tuned antenna when opening Settings, stopping FT8, or clearing a warning; stop/bypass only an active tuner.
- Keep RX/tuner confirmation polling alive after a fault. Clear warning now waits for fresh receive readback instead of dropping a request against stale TX state.
- Stop PTT-off retries once receive is confirmed, so they cannot interrupt a subsequent tuner cycle.
- Judge tuner completion from the actual command-send timestamp and observed tuning state; do not declare failure from an early bypass readback.
- Reduce configuration polling during RF to leave bandwidth for safety meters. Keep the existing SWR/ALC and telemetry-loss cutoffs.
- Record private, bounded fault diagnostics with meter ages, without credentials or decoded messages.

## 0.7.0 — 2026-11-21

- Clear decode selection after replying or scrolling to the newest row; resume following new decodes.
- Distinguish TX armed from active RF, show fresh calibrated SWR/output watts, and add blue local TX records to history.
- Add private nominal RF power settings (10 W default), confirmed application and prior-power restoration.
- Start the antenna tuner on FT8 entry/band changes after frequency and power confirmation; add Tune antenna and Clear warning menu actions.
- Stop and latch a warning for SWR above 2.0, excessive/sustained ALC, or missing telemetry. Internal tuner carriers use SWR protection, with no external-audio ALC test.
- Prevent stale tuner-start replay and prevent transmission while a fault or tuning operation is active.
- Remove the home tagline.

## 0.6.0 — 2026-11-21

- Show eleven smaller FT8 rows with spectral SNR estimates, CQ/own-call filtering, own-call highlighting and stable line selection.
- Support F/X, Fn+F/Fn+X and arrow aliases for scrolling, including held keys; Enter answers the selected decode.
- Replace the FT8 footer with Tab - Menu and add Bands, Call CQ, Settings, Stop Transmit, Logging and Help.
- Add private callsign/grid settings, timed GFSK transmission and standard contact sequencing using RRR.
- Add direct Icom and TS-890S transmit audio, paced/read-back PTT, cancellation, watchdogs, confirmed split/RIT/XIT-off setup and restoration.
- Recover automatically if receive audio is present but initial CAT state never becomes ready.
- Decode near 14 seconds for timely replies, then merge a full-period pass without duplicate rows.
- Require NTP synchronization for TX, show clock status, check reported offset and cancel on clock jumps.
- Save completed QSOs locally as ADIF-backed records and upload independently to Wavelog/QRZ with durable retry queues.
- Fix a control-startup race where unsolicited scope data could suppress the required Icom CI-V open handshake.
- Pass 48 regression tests, including 48 kHz waveform round trips, SNR calibration, both contact roles, incomplete contacts, navigation, clocks, PTT and logging retries.
- Verify live IC-7300MK2 transmission and PTT-off, clock synchronization, and read-only Wavelog/QRZ access. Live contact attempts received no completed exchange; successful-QSO/logging paths are validated in simulation.

## 0.5.1 — 2026-11-21

- Show nine FT8 decodes per page with alternating row and text colors.
- Remove the FT8 heading, timestamps, audio frequencies and last-cycle status row.
- Keep FT8 reception silent without opening the speaker or changing saved Radio volume/mute settings.

## 0.5.0 — 2026-11-21

- Add a Radio / FT8 startup menu and receive-only FT8 message screen.
- Decode locally from UTC-aligned audio cycles before speaker volume/mute, using ft8_lib.
- Start FT8 on 40m (7.074 MHz USB), with B band selection and scrollable UTC/message history.
- Disable receiver NR for FT8 and restore prior frequency, mode and NR on return to the menu.
- Add M to switch USB/LSB in Radio view and update its shortcut guide.
- Package the native decoder and third-party licenses for ARM64.
- Pass 25 tests covering recorded signals, silent input, capture alignment, stale band results, mute and mode controls.
- Decode 75 live messages over five 40m cycles on IC-7300MK2; verify band changes and M mode readback through the device UI.

## 0.4.1 — 2026-11-20

- Recover transient connection failures automatically and retry lost Icom setup requests.
- Request missing control/CAT packets, drain incoming bursts, and repeat disconnects while releasing the radio session.
- Prioritize and pace tuning commands, coalesce held-key targets, retry missing readback, and show the requested frequency immediately.
- Replace Python pixel and audio scaling loops with vectorized operations and allow display updates up to 30 fps.
- Add regressions for lost packets, sequence wraparound, audio sequence resets, automatic reconnect and tuning feedback.


## 0.4.0 — 2026-11-20

- Added direct network profiles for IC-705, IC-7610, IC-7760, IC-7850/7851, IC-905, IC-9700, and IC-R8600 alongside IC-7300MK2.
- Added native TS-890S KNS TCP control and 16 kHz LPCM RTP audio playback.
- Added a scrollable radio selector, Kenwood audio-port and login-type settings, and capability-aware band presets and controls.
- Added 475/689-bin and multipart Icom scopes, including IC-905 six-byte microwave frequencies.
- Added protocol regression tests for all direct-network profiles and an emulated Kenwood session.


## 2026-11-19

- App Store submission #480 was approved and merged. Updated installation instructions to prioritize the App Store and share code ICMZ.

## 0.3.1 — 2026-11-18

- Added Tab - Help to the receiver footer and a modal shortcut guide.
- Pause held-key tuning while help is open and close help with Tab or Esc.

- Prepared the App Store listing with native screenshots, a 256 px icon, permission declarations, and localized summaries.
- Submitted version 0.3.0 to CardputerZero/packages PR #480 with the device demo. Automated package validation passed; approved and merged on 2026-11-19.

## 0.3.0 — 2026-11-18

- Selected LSB for the 160/80/40 m band presets and USB for the remaining presets.
- Added live mode, noise reduction, and tuner state readback.
- Added N to toggle noise reduction and T to start the antenna tuner.
- Used PipeWire speaker playback to fix silent first connections through the direct ALSA mixer.
- Changed playback controls to Ent - ▶ and Ent - ■.

## 0.2.1 — 2026-11-18

- Kept the stock Cardputer Fn modifier active across repeated volume key presses.
- Added held-key repeat for Z/C receive tuning.
- Saved volume and mute settings across app restarts, with Fn+A toggling mute.
- Shared the ALSA speaker output and retried temporary audio startup failures automatically.

## 0.2.0 — 2026-11-18

- Displayed the IC-7300MK2's live spectrum and scrolling waterfall with a tuned-frequency marker.
- Added 1 kHz receive tuning with Z and C and an amateur-band preset menu on B.
- Moved sound adjustment to Fn+S and Fn+D and show the volume only while adjusting.

## 0.1.0 — 2026-11-18

- Added receive-only LAN streaming for the Icom IC-7300MK2 with 48 kHz, 16-bit mono PCM.
- Added an APPLaunch screen for radio setup, connection status, an audio level meter, and playback volume.
- Buffered playback to absorb short Wi-Fi delivery gaps.
- Added CardputerZero AppBuilder packaging and an on-device playback diagnostic.
