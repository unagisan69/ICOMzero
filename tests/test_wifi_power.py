import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import wifi_power

UUID = "11111111-2222-4333-8444-555555555555"


class WifiPolicy(unittest.TestCase):
    def test_only_wireless_interfaces_are_detected(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("wlan0", "wlp2s0", "-invalid"):
                (Path(root) / name / "phy80211").mkdir(parents=True)
            (Path(root) / "eth0").mkdir()
            with patch("wifi_power.NET", Path(root)):
                self.assertEqual(wifi_power.interfaces(), ["wlan0", "wlp2s0"])

    def test_live_disable_is_verified_and_active_profile_is_persisted_without_reconnect(
        self,
    ):
        calls = []

        def run(args):
            calls.append(args)
            output = ""
            if args[-2:] == ["get", "power_save"]:
                output = "Power save: off\n"
            if "GENERAL.CON-UUID" in args:
                output = UUID + "\n"
            return subprocess.CompletedProcess(args, 0, output)

        with patch("wifi_power.interfaces", return_value=["wlan0"]), patch(
            "wifi_power.tool", side_effect=lambda n: "/usr/sbin/" + n
        ), patch("wifi_power.run", side_effect=run):
            result = wifi_power.apply_policy()
        self.assertTrue(result["ok"])
        self.assertEqual(result["disabled"], ["wlan0"])
        self.assertEqual(result["profile_saved"], ["wlan0"])
        self.assertIn(
            ["/usr/sbin/iw", "dev", "wlan0", "set", "power_save", "off"], calls
        )
        self.assertIn(
            [
                "/usr/sbin/nmcli",
                "connection",
                "modify",
                "uuid",
                UUID,
                "802-11-wireless.powersave",
                "2",
            ],
            calls,
        )
        self.assertFalse(
            any(
                v in ("up", "down", "disconnect", "reapply", "restart")
                for call in calls
                for v in call
            )
        )

    def test_failed_driver_readback_is_not_reported_as_success(self):
        with patch("wifi_power.interfaces", return_value=["wlan0"]), patch(
            "wifi_power.tool", return_value="/usr/sbin/iw"
        ), patch(
            "wifi_power.run",
            return_value=subprocess.CompletedProcess([], 0, "Power save: on"),
        ):
            result = wifi_power.apply_policy()
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed"], ["wlan0"])

    def test_unmanaged_wifi_can_still_be_disabled_live(self):
        def run(args):
            return subprocess.CompletedProcess(
                args,
                0,
                (
                    "Power save: off"
                    if args[-2:] == ["get", "power_save"]
                    else "not a UUID"
                ),
            )

        with patch("wifi_power.interfaces", return_value=["wlan0"]), patch(
            "wifi_power.tool", return_value="/usr/sbin/iw"
        ), patch("wifi_power.run", side_effect=run):
            result = wifi_power.apply_policy()
        self.assertTrue(result["ok"])
        self.assertEqual(result["profile_saved"], [])

    def test_mac_and_wired_only_hosts_never_request_privilege(self):
        with patch("wifi_power.sys.platform", "darwin"), patch(
            "wifi_power.run_helper"
        ) as helper, patch("wifi_power.interfaces") as interfaces:
            self.assertIsNone(wifi_power.ensure_disabled())
            helper.assert_not_called()
            interfaces.assert_not_called()
        with patch("wifi_power.sys.platform", "linux"), patch(
            "wifi_power.run_helper"
        ) as helper, patch("wifi_power.interfaces", return_value=[]):
            self.assertIsNone(wifi_power.ensure_disabled())
            helper.assert_not_called()

    def test_normal_user_uses_fixed_no_argument_helper_and_reports_denial(self):
        helper = Mock()
        helper.lstat.return_value = SimpleNamespace(st_uid=0, st_mode=0o100755)
        helper.parent.stat.return_value = SimpleNamespace(st_uid=0, st_mode=0o40755)
        helper.is_symlink.return_value = False
        with patch("wifi_power.sys.platform", "linux"), patch(
            "wifi_power.os.geteuid", return_value=1000
        ), patch("wifi_power.interfaces", return_value=["wlan0"]), patch(
            "wifi_power.HELPER", helper
        ), patch(
            "wifi_power.run_helper"
        ) as call:
            call.return_value = subprocess.CompletedProcess(
                [], 0, json.dumps({"ok": True, "disabled": ["wlan0"]})
            )
            self.assertIsNone(wifi_power.ensure_disabled())
            call.return_value = subprocess.CompletedProcess([], 1, "")
            self.assertEqual(wifi_power.ensure_disabled(), wifi_power.WARNING)
            helper.lstat.return_value = SimpleNamespace(st_uid=1000, st_mode=0o100755)
            call.reset_mock()
            self.assertEqual(wifi_power.ensure_disabled(), wifi_power.WARNING)
            call.assert_not_called()

    def test_sudo_is_noninteractive_and_can_only_invoke_the_fixed_helper(self):
        with patch("wifi_power.subprocess.run") as run:
            wifi_power.run_helper()
        self.assertEqual(
            run.call_args.args[0],
            ["/usr/bin/sudo", "-n", "--", "/usr/libexec/icomzero-wifi-power"],
        )
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertLessEqual(run.call_args.kwargs["timeout"], 8)

    def test_privileged_cli_rejects_all_arguments_before_any_operation(self):
        with patch("wifi_power.sys.argv", ["helper", "wlan0"]), patch(
            "wifi_power.apply_policy"
        ) as apply:
            self.assertEqual(wifi_power.main(), 2)
            apply.assert_not_called()
        with patch("wifi_power.sys.argv", ["helper"]), patch(
            "wifi_power.sys.platform", "linux"
        ), patch("wifi_power.os.geteuid", return_value=1000), patch(
            "wifi_power.apply_policy"
        ) as apply:
            self.assertEqual(wifi_power.main(), 2)
            apply.assert_not_called()


class WifiStartup(unittest.TestCase):
    def test_both_frontends_run_policy_before_ui_without_opening_a_radio(self):
        import runpy
        from unittest.mock import MagicMock

        for frontend in ("--desktop", "--cardputer"):
            app = runpy.run_path(
                str(Path(__file__).resolve().parents[1] / "app/icomzero")
            )
            main = app["main"]
            home = Mock()
            with patch.dict(
                main.__globals__, {"home": home, "open_keyboard": MagicMock()}
            ), patch("sys.argv", ["icomzero", frontend]), patch(
                "wifi_power.ensure_disabled", return_value="test warning"
            ) as policy, patch(
                "desktop.run"
            ) as desktop, patch(
                "signal.signal"
            ), patch(
                "builtins.open", MagicMock()
            ):
                self.assertEqual(main(), 0)
                policy.assert_called_once()
                self.assertEqual(main.__globals__["WIFI_POWER_WARNING"], "test warning")
                if frontend == "--desktop":
                    desktop.assert_called_once()
                    home.assert_not_called()
                else:
                    home.assert_called_once()
                    desktop.assert_not_called()
