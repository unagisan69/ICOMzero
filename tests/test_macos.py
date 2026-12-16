import os
import asyncio
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from macos_clock import health
from macos_audio import Playback, Microphone, capture_devices, device_index
from runtime import config_directory, release_asset
from update_session import UpdateSession


def devices():
    return [
        dict(name="Built-in Microphone", max_input_channels=1, max_output_channels=0),
        dict(name="BlackHole Monitor", max_input_channels=2, max_output_channels=2),
        dict(name="USB Mic", max_input_channels=1, max_output_channels=0),
        dict(name="Speakers", max_input_channels=0, max_output_channels=2),
    ]


class MacClock(unittest.TestCase):
    def setUp(self):
        self.sample_patch = patch("macos_clock._sample", None)
        self.sample_patch.start()
        self.addCleanup(self.sample_patch.stop)

    def test_transient_failure_uses_bounded_verified_holdover(self):
        with patch("macos_clock.time.time", return_value=1000) as wall, patch(
            "macos_clock.time.monotonic", return_value=500
        ) as mono, patch("macos_clock.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess(
                [], 0, b"+0.070 +/- 0.030 server"
            )
            self.assertTrue(health()[0])
            run.side_effect = subprocess.TimeoutExpired("sntp", 3)
            wall.return_value = 1090
            mono.return_value = 590
            self.assertIn("holdover", health()[1])
            wall.return_value = 1121
            mono.return_value = 621
            self.assertFalse(health()[0])

    def test_holdover_cannot_mask_clock_jump_or_unsafe_measurement(self):
        for report in (b"+0.260 +/- 0.001 server", b"invalid"):
            with patch("macos_clock._sample", (1000, 500, 0.1)), patch(
                "macos_clock.time.time", return_value=1010
            ), patch("macos_clock.time.monotonic", return_value=510), patch(
                "macos_clock.subprocess.run",
                return_value=subprocess.CompletedProcess([], 0, report),
            ):
                self.assertFalse(health()[0])
                with patch("macos_clock.subprocess.run", side_effect=OSError):
                    self.assertFalse(health()[0])
        with patch("macos_clock._sample", (1000, 500, 0.1)), patch(
            "macos_clock.time.time", return_value=1011
        ), patch("macos_clock.time.monotonic", return_value=510):
            self.assertFalse(health()[0])

    def test_holdover_drift_cannot_exceed_error_budget(self):
        with patch("macos_clock._sample", (1000, 500, 0.245)), patch(
            "macos_clock.time.time", return_value=1090
        ), patch("macos_clock.time.monotonic", return_value=590), patch(
            "macos_clock.subprocess.run", side_effect=OSError
        ):
            self.assertFalse(health()[0])

    def test_read_only_query_checks_offset_and_uncertainty(self):
        for text, expected in [
            ("+0.071637 +/- 0.034020 time.apple.com 1.2.3.4", True),
            ("-0.240 +/- 0.020 time.apple.com 1.2.3.4", False),
            ("+0.260 +/- 0.001 time.apple.com 1.2.3.4", False),
            ("not a valid sample", False),
        ]:
            with self.subTest(text=text), patch(
                "macos_clock.subprocess.run",
                return_value=subprocess.CompletedProcess([], 0, text.encode()),
            ) as run:
                self.assertEqual(health()[0], expected)
                command = run.call_args.args[0]
                self.assertNotIn("-S", command)
                self.assertNotIn("-s", command)
                self.assertLessEqual(run.call_args.kwargs["timeout"], 3)

    def test_two_precise_sources_reject_one_noisy_outlier(self):
        from macos_clock import SERVERS

        def query(command, **kwargs):
            value = (
                b"+0.070 +/- 0.600 source"
                if command[-1] == SERVERS[0]
                else b"+0.076 +/- 0.018 source"
            )
            return subprocess.CompletedProcess([], 0, value)

        with patch("macos_clock.subprocess.run", side_effect=query):
            self.assertTrue(health()[0])

    def test_disagreeing_or_genuinely_bad_sources_block(self):
        from macos_clock import SERVERS

        for offsets in ((0.3, 0.31, 0.32), (0.1, -0.1, 0.4)):

            def query(command, **kwargs):
                value = f"{offsets[SERVERS.index(command[-1])]:+.3f} +/- 0.001 source".encode()
                return subprocess.CompletedProcess([], 0, value)

            with patch("macos_clock.subprocess.run", side_effect=query):
                self.assertFalse(health()[0])

    def test_clock_monitor_does_not_block_control_or_repeat_network_queries(self):
        import threading, time
        from macos_clock import ClockMonitor

        entered, release = threading.Event(), threading.Event()

        def query():
            entered.set()
            release.wait(2)
            import macos_clock

            macos_clock._sample = (time.time(), time.monotonic(), 0.1)
            return True, "Clock verified"

        with patch("macos_clock.health", side_effect=query) as run:
            monitor = ClockMonitor()
            started = time.monotonic()
            self.assertFalse(monitor.check()[0])
            self.assertLess(time.monotonic() - started, 0.1)
            self.assertTrue(entered.wait(1))
            monitor.check()
            run.assert_called_once()
            release.set()
            monitor.worker.join(1)
            self.assertTrue(monitor.check()[0])
            run.assert_called_once()

    def test_unavailable_time_does_not_claim_synchronized(self):
        with patch(
            "macos_clock.subprocess.run",
            side_effect=subprocess.TimeoutExpired("sntp", 3),
        ):
            self.assertFalse(health()[0])


class MacAudio(unittest.TestCase):
    def setUp(self):
        self.audio = Mock()
        self.audio.query_devices.return_value = devices()
        self.mock_audio = patch("macos_audio._audio", return_value=self.audio)
        self.mock_audio.start()
        self.addCleanup(self.mock_audio.stop)

    def test_real_microphones_only_and_no_fallback_for_missing_selection(self):
        self.assertEqual(
            [d.device for d in capture_devices()],
            ["coreaudio:Built-in Microphone", "coreaudio:USB Mic"],
        )
        self.assertEqual(device_index("coreaudio:USB Mic"), 2)
        for name in ("coreaudio:Missing", "coreaudio:BlackHole Monitor", "plughw:1,0"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                device_index(name)

    def test_playback_is_bounded_and_zero_fills_without_network_data(self):
        output = Playback(rate=100)
        self.assertEqual(output.write(bytes([1]) * 40), 40)
        self.assertEqual(output.write(bytes(40)), 0)
        target = bytearray(50)
        output.callback(target, 25, None, None)
        self.assertEqual(target, bytes([1]) * 40 + bytes(10))
        self.assertFalse(output.pending)
        self.audio.RawOutputStream.return_value.active = False
        with self.assertRaises(OSError):
            output.write(bytes(2))
        output.close()
        self.audio.RawOutputStream.return_value.close.assert_called_once()

    def test_mic_permission_failure_never_provides_ready_audio(self):
        with patch("macos_audio.threading.Thread.start"), patch(
            "profiles.ProfileStore"
        ) as store:
            store.return_value.read.return_value = {"voice_device": "coreaudio:USB Mic"}
            mic = Microphone(48000, 20)
            self.audio.RawInputStream.side_effect = RuntimeError("denied")
            mic.open()
            self.assertFalse(mic.ready())
            self.assertIn("Privacy", mic.error)
            mic.stop()

    def test_mic_drains_bounded_frames_and_detects_disconnect(self):
        with patch("macos_audio.threading.Thread.start"), patch(
            "profiles.ProfileStore"
        ) as store:
            store.return_value.read.return_value = {"voice_device": "coreaudio:USB Mic"}
            mic = Microphone(48000, 20)
            mic.open()
            mic.settled_at = 0
            for _ in range(100):
                mic.callback(
                    bytes(1920), 960, None, SimpleNamespace(input_overflow=False)
                )
            self.assertEqual(len(mic.frames), 24)
            self.assertTrue(mic.ready())
            mic.stream.active = False
            mic.take(0)
            self.assertTrue(mic.error)
            mic.stop()


class MacPlatform(unittest.TestCase):
    def test_mac_updates_find_published_dmg_without_linux_latest(self):
        import json
        from updater import Updater, REPO

        def release(tag, names, **extra):
            return dict(
                tag_name=tag,
                assets=[
                    dict(
                        name=n,
                        browser_download_url=f"{REPO}/releases/download/{tag}/{n}",
                    )
                    for n in names
                ],
                **extra,
            )

        name = "ICOMzero_0.29.2_macos_arm64.dmg"
        releases = [
            release("v0.30.0", ["icomzero_0.30.0-1_arm64.deb", "SHA256SUMS"]),
            release(
                "v0.29.3", ["ICOMzero_0.29.3_macos_arm64.dmg", "SHA256SUMS"], draft=True
            ),
            release("v0.29.2", [name, "SHA256SUMS"], prerelease=True),
        ]
        with tempfile.TemporaryDirectory() as root, patch(
            "updater.is_macos", return_value=True
        ), patch("runtime.is_macos", return_value=True), patch(
            "runtime.host_platform.machine", return_value="arm64"
        ), patch(
            "updater.fetch", return_value=json.dumps(releases).encode()
        ) as fetch:
            update = Updater("0.29.1", log_path=Path(root) / "timing.jsonl")
            self.assertTrue(update.check())
            self.assertEqual(update.release[1], name)
            self.assertIn("?per_page=100", fetch.call_args.args[0])
            update.current = "0.29.2"
            self.assertFalse(update.check())
            self.assertIsNone(update.release)
            update.current = "0.29.1"
            releases[-1]["assets"].pop()
            fetch.return_value = json.dumps(releases).encode()
            with self.assertRaisesRegex(ValueError, "incomplete"):
                update.check()

    def test_native_asset_and_application_support(self):
        with patch("runtime.is_macos", return_value=True), patch(
            "runtime.host_platform.machine", return_value="arm64"
        ), patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                release_asset("1.2.3", "desktop"), "ICOMzero_1.2.3_macos_arm64.dmg"
            )
            self.assertTrue(
                str(config_directory()).endswith("Library/Application Support/ICOMzero")
            )

    def test_mac_cannot_invoke_linux_privileged_installer(self):
        from updater import Updater

        with patch("runtime.is_macos", return_value=True), patch(
            "updater.asyncio.create_subprocess_exec"
        ) as spawn:
            with self.assertRaisesRegex(ValueError, "macOS DMG"):
                asyncio.run(Updater().install())
            spawn.assert_not_called()

    def test_frozen_update_check_does_not_launch_another_app(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ, {"XDG_CONFIG_HOME": root}
        ), patch("update_session.is_macos", return_value=True), patch(
            "update_session.subprocess.run"
        ) as run:
            update = UpdateSession()
            update.updater.check = Mock(return_value=False)
            update.check()
            update.thread.join(2)
            self.assertEqual(update.state, "current")
            run.assert_not_called()
            update.updater.check.assert_called_once_with(timeout=5)
