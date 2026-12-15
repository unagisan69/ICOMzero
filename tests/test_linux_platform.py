"""Architecture-aware desktop packages and Linux hardware microphone selection."""

import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from profiles import ProfileStore
from runtime import package_architecture, release_asset
from update_install import install
from updater import Updater, REPO
from voice import capture_device, capture_devices


class LinuxPackages(unittest.TestCase):
    def test_native_assets_and_cardputer_unchanged(self):
        for machine, arch in (("x86_64", "amd64"), ("amd64", "amd64"),
                              ("aarch64", "arm64"), ("arm64", "arm64")):
            with self.subTest(machine=machine), patch(
                "runtime.host_platform.machine", return_value=machine
            ):
                self.assertEqual(package_architecture("desktop"), arch)
                self.assertEqual(
                    release_asset("1.2.3", "desktop"),
                    f"icomzero-desktop_1.2.3-1_{arch}.deb",
                )
                self.assertEqual(
                    release_asset("1.2.3", "cardputer"),
                    "icomzero_1.2.3-1_arm64.deb",
                )

    def test_unsupported_and_32_bit_desktop_fail_closed(self):
        with patch("runtime.host_platform.machine", return_value="riscv64"):
            with self.assertRaisesRegex(ValueError, "architecture"):
                package_architecture("desktop")
        with patch("runtime.host_platform.machine", return_value="x86_64"), patch(
            "runtime.struct.calcsize", return_value=4
        ):
            with self.assertRaisesRegex(ValueError, "architecture"):
                package_architecture("desktop")

    def test_amd64_desktop_update_selects_only_amd64_desktop_asset(self):
        tag = "v1.2.3"
        def release(names):
            return json.dumps({
                "tag_name": tag,
                "assets": [{"name": n, "browser_download_url":
                    f"{REPO}/releases/download/{tag}/{n}"} for n in names],
            }).encode()
        amd64 = "icomzero-desktop_1.2.3-1_amd64.deb"
        arm64 = "icomzero-desktop_1.2.3-1_arm64.deb"
        with tempfile.TemporaryDirectory() as root, patch(
            "runtime.target", return_value="desktop"
        ), patch("runtime.host_platform.machine", return_value="x86_64"):
            updater = Updater("1.2.2", log_path=Path(root) / "timing.jsonl")
            with patch("updater.fetch", return_value=release([arm64, amd64, "SHA256SUMS"])):
                self.assertTrue(updater.check())
                self.assertEqual(updater.release[1], amd64)
            with patch("updater.fetch", return_value=release([arm64, "SHA256SUMS"])):
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    updater.check()

    def test_installer_rejects_foreign_architecture_before_apt(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "fixture.deb"
            path.write_bytes(b"fixture")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            fields = {"Package": "icomzero", "Architecture": "arm64",
                      "Version": "1.2.3", "X-ICOMzero-Platform": "desktop"}
            with patch("update_install.os.geteuid", return_value=0), patch(
                "runtime.target", return_value="desktop"
            ), patch("runtime.host_platform.machine", return_value="x86_64"), patch(
                "update_install.subprocess.check_output",
                side_effect=lambda argv, **_: fields[argv[-1]],
            ), patch("update_install.run_apt") as apt:
                with self.assertRaisesRegex(ValueError, "Wrong package metadata"):
                    install(path, digest, "1.2.3", cache_dir=root)
                fields["Architecture"] = "amd64"
                fields["X-ICOMzero-Platform"] = ""
                with self.assertRaisesRegex(ValueError, "Wrong platform package"):
                    install(path, digest, "1.2.3", cache_dir=root)
                apt.assert_not_called()


class LinuxMicrophones(unittest.TestCase):
    def test_only_hardware_and_explicit_selection_does_not_fall_back(self):
        result = SimpleNamespace(returncode=0, stdout=(
            "card 0: Internal [Internal Audio], device 0: Capture\n"
            "card 1: Loopback [Loopback], device 0: Loopback PCM\n"
            "card 2: USB [USB Audio], device 1: Capture\n"
            "card 3: Monitor [Monitor], device 0: Monitor\n"
        ))
        with patch("voice.subprocess.run", return_value=result), patch(
            "voice.Path.exists", return_value=False
        ):
            self.assertEqual(len(capture_devices()), 2)
            self.assertEqual(capture_device("desktop", ""), "plughw:CARD=USB,DEV=1")
            self.assertEqual(
                capture_device("desktop", "plughw:CARD=Internal,DEV=0"),
                "plughw:CARD=Internal,DEV=0",
            )
            with self.assertRaisesRegex(ValueError, "Selected microphone unavailable"):
                capture_device("desktop", "plughw:CARD=Missing,DEV=0")
            result.stdout = "card 1: Loopback [Loopback], device 0: Loopback PCM\n"
            with self.assertRaisesRegex(ValueError, "microphone"):
                capture_device("desktop", "")

    def test_persisted_capture_selection_is_optional_and_validated(self):
        with tempfile.TemporaryDirectory() as root:
            store = ProfileStore(Path(root) / "radio.json")
            self.assertNotIn("voice_device", store.read())
            store.preference("voice_device", "plughw:CARD=Internal,DEV=0")
            self.assertEqual(store.read()["voice_device"], "plughw:CARD=Internal,DEV=0")
            with self.assertRaises(ValueError):
                store.preference("voice_device", "pulse")
            store.preference("voice_device", "")
            self.assertEqual(store.read()["voice_device"], "")

    def test_saved_device_is_used_on_ptt_and_card_number_can_change(self):
        with patch("voice.ProfileStore") as store, patch(
            "voice.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=(
                "card 7: Internal [Internal Audio], device 0: Capture\n"
            ))
        ), patch("voice.Path.exists", return_value=False):
            store.return_value.read.return_value = {
                "voice_device": "plughw:CARD=Internal,DEV=0",
            }
            self.assertEqual(capture_device("desktop"), "plughw:CARD=Internal,DEV=0")
