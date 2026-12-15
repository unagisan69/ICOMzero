# ICOMzero project context

Read [docs/DEVELOPMENT_NOTES.md](docs/DEVELOPMENT_NOTES.md) and the current
CHANGELOG.md before changing platform, audio, clock or release behavior.
The notes summarize the user's upstream additions reviewed on 2026-12-15;
check current code and Git history when they differ from that snapshot.

ICOMzero supports Cardputer Zero plus generic 64-bit Linux desktops on AMD64
and ARM64, including uConsole. Desktop microphone support includes internal
and USB hardware; the uConsole itself needs an external microphone.

The main repository includes an Apple Silicon macOS preview. Read docs/MACOS.md
for platform boundaries, private-data paths and validation limits. Mac tests use
tests/run_macos.py; avoid assuming ALSA, timedatectl or Debian updates on macOS.
