# Radio compatibility testing

IC-7300MK2 is the physically tested reference radio. A listed profile is not a claim of hardware validation. Owners can use this checklist to report which functions work on another supported direct-network model.

1. Record the radio model/firmware, ICOMzero version, device/OS version and whether the connection is local or routed. Do not share passwords, API keys, public addresses or private log files.
2. Start receive-only. Check discovery/standby wake, connect, reconnect after closing, clear audio for several minutes and responsive tuning within one band.
3. Select each mode the radio supports: LSB, USB, AM, CW, RTTY, FM, CW-R and RTTY-R. Confirm the radio's display changes. Unsupported modes need not be tested.
4. Check band selection, step tuning, scope/waterfall, noise reduction and CW reception where supported. On receive-only radios, PTT/tuner must stay unavailable.
5. Check FT8/FT4 receive decodes and clock status. Test manual logging, local editing, export/import and provider synchronization with a disposable entry before relying on automation.
6. Only if you normally operate the transmitter, separately validate microphone/PTT, tuner and a low-power manual digital contact into a suitable antenna/load. Confirm PTT releases on key release, Stop TX and application close. Compare the radio's meters/audio with ICOMzero; software tests do not validate RF performance.
7. In desktop Settings → Logging & updates choose **Copy diagnostics**. On Cardputer choose Settings → **Export diagnostics**, then retrieve the displayed JSON file. Diagnostics include version/OS, identified model and numeric session/meter fields; they exclude profile names, addresses, account details, callsigns and raw error bodies. Review before sharing.
8. Report exact steps, expected/actual behavior, the checklist items you completed, and diagnostics in a GitHub issue. Clearly distinguish RX, microphone capture, PTT, audio modulation and successful on-air contacts.

Copying/exporting diagnostics never keys the radio or probes a new connection. Cardputer settings exports identify the configured model but do not sample an active session.
