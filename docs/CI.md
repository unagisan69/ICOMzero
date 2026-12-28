# Continuous integration

Regression tests run on code changes pushed to `main` and pull requests targeting
`main`. Feature branches with an open PR therefore produce one run per update,
instead of separate push and PR runs. Unopened branches can be tested manually.
Markdown-only updates are skipped. Other files, including workflow YAML, native
sources, datasets, packaging, icons and application code, still trigger tests.
Newer commits cancel superseded runs for the same branch or PR.

Routine checks retain native Linux AMD64, Linux ARM64 and Apple Silicon coverage.
The Mac check uses `macos-15`; `macos-26` previously suffered repeated runner
allocation failures before executing any test. This test-host choice does not
change the distributed application's Apple Silicon/macOS 26+ support boundary.
Before Mac publication, explicitly validate on macOS 26 through Actions →
Regression tests → Run workflow → macos_runner: macos-26, or run
`python tests/run_macos.py` on the supported test Mac. Neither check establishes
live RF correctness.

Both workflows can be run manually. The Linux release workflow remains manual,
runs the complete suite on both architectures, and prechecks Cardputer install
paths with the official store policy before artifact upload. Release builds do
not cancel each other. Regression jobs have a 20-minute execution timeout;
release jobs have 25 minutes. APT retries transient download failures three times.
Test assertions are not retried or ignored. Homebrew auto-update/cleanup is
suppressed to avoid unrelated CI work; dependency installation failures still fail.

Keep GitHub failure notifications enabled. No account-wide email preference,
`continue-on-error`, success conversion, or failure suppression is used. Genuine
code, dependency, workflow and packaging failures still alert. GitHub runner
outages can still cause an infrastructure failure email; workflow YAML cannot
guarantee capacity or selectively suppress GitHub's built-in emails by cause.
