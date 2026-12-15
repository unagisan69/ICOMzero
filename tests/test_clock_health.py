import subprocess
import unittest
from unittest.mock import patch
from ft8station import chrony_health, clock_health


def report(**changes):
    values = dict(
        reference="A29FC801",
        stratum="3",
        stamp="1000",
        correction="0.001",
        last="-0.885",
        rms="0.327",
        freq="2",
        residual="0",
        skew="1",
        delay="0.03",
        dispersion="0.002",
        interval="32",
        leap="Normal",
    )
    values.update(changes)
    return ",".join(values.values())


class ChronyClock(unittest.TestCase):
    def test_historical_large_offset_does_not_override_current_correction(self):
        ok, status = chrony_health(report(), now=1010)
        self.assertTrue(ok, status)

    def test_current_csv_with_reference_name(self):
        fields = report().split(",")
        fields.insert(1, "162.159.200.1")
        self.assertTrue(chrony_health(",".join(fields), now=1010)[0])

    def test_large_remaining_correction_still_blocks(self):
        self.assertFalse(chrony_health(report(correction=".3"), now=1010)[0])

    def test_no_external_source_stale_reference_and_uncertainty_block(self):
        for change in (
            {"leap": "Not synchronised"},
            {"reference": "7F7F0101"},
            {"stamp": "0"},
            {"delay": "1.8"},
            {"dispersion": ".3"},
            {"skew": "100000"},
            {"stratum": "0"},
        ):
            self.assertFalse(chrony_health(report(**change), now=1010)[0], change)

    def test_delayed_reference_is_allowed_only_with_bounded_error(self):
        # A 64 s last update interval must not expire a disciplined clock at 192 s.
        ok, status = chrony_health(report(interval="64"), now=1300)
        self.assertTrue(ok, status)
        self.assertIn("holdover", status)
        self.assertFalse(chrony_health(report(interval="64", skew="1000"), now=1300)[0])
        self.assertFalse(
            chrony_health(report(interval="64", dispersion=".3"), now=1300)[0]
        )

    def test_slow_normal_poll_does_not_hit_old_fifteen_minute_cap(self):
        self.assertTrue(chrony_health(report(interval="1024"), now=2100)[0])
        self.assertFalse(chrony_health(report(interval="1024"), now=4601)[0])

    def test_holdover_has_a_hard_deadline_even_with_small_reported_error(self):
        self.assertTrue(chrony_health(report(interval="32", skew="0"), now=1899)[0])
        self.assertFalse(chrony_health(report(interval="32", skew="0"), now=1901)[0])
        self.assertFalse(chrony_health(report(stamp="1100"), now=1000)[0])

    def test_invalid_tracking_is_rejected(self):
        for data in ("", "bad", report(correction="nan"), report(stamp="inf")):
            with self.assertRaises(ValueError):
                chrony_health(data, now=1010)

    def test_health_prefers_current_chrony_tracking(self):
        responses = [
            subprocess.CompletedProcess([], 0, b"yes\n"),
            subprocess.CompletedProcess([], 0, report().encode()),
        ]
        with patch("ft8station.shutil.which", return_value="/usr/bin/chronyc"), patch(
            "ft8station.subprocess.run", side_effect=responses
        ) as run, patch("ft8station.time.time", return_value=1010):
            self.assertTrue(clock_health()[0])
            self.assertEqual(run.call_args.args[0], ["chronyc", "-n", "-c", "tracking"])

    def test_unavailable_or_malformed_report_does_not_bypass_guard(self):
        for output in ("bad", report(correction=".3"), report(leap="Not synchronised")):
            responses = [
                subprocess.CompletedProcess([], 0, b"yes\n"),
                subprocess.CompletedProcess([], 0, output.encode()),
            ]
            with patch("ft8station.shutil.which", return_value="chronyc"), patch(
                "ft8station.subprocess.run", side_effect=responses
            ), patch("ft8station.time.time", return_value=1010):
                self.assertFalse(clock_health()[0])

    def test_transient_failure_retries_only_the_missing_query(self):
        yes = subprocess.CompletedProcess([], 0, b"yes")
        good = subprocess.CompletedProcess([], 0, report().encode())
        for failure in (
            subprocess.TimeoutExpired("clock", 1),
            OSError("temporarily unavailable"),
            subprocess.CompletedProcess([], 1, b"failed"),
            subprocess.CompletedProcess([], 0, b""),
        ):
            for index in (0, 1):
                replies = [yes, good]
                replies.insert(index, failure)
                with self.subTest(failure=failure, index=index), patch(
                    "ft8station.shutil.which", return_value="chronyc"
                ), patch("ft8station.subprocess.run", side_effect=replies) as run, patch(
                    "ft8station.time.time", return_value=1010
                ), patch("ft8station.time.sleep") as sleep:
                    self.assertTrue(clock_health()[0])
                    commands = [call.args[0] for call in run.call_args_list]
                    self.assertEqual(commands[index], commands[index + 1])
                    self.assertEqual(len(commands), 3)
                    sleep.assert_called_once()

    def test_explicit_unsynchronized_result_is_final(self):
        with patch(
            "ft8station.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, b"no"),
        ) as run:
            self.assertEqual(clock_health(), (False, "Clock not synchronized"))
            run.assert_called_once()

    def test_timedatectl_stays_unavailable(self):
        with patch("ft8station.subprocess.run", side_effect=OSError) as run, patch(
            "ft8station.time.sleep"
        ):
            ok, status = clock_health()
            self.assertFalse(ok)
            self.assertIn("timedatectl show", status)
            self.assertEqual(run.call_count, 2)

    def test_timesyncd_retry_still_checks_offset(self):
        for offset, expected in ((b"+2ms", True), (b"-300ms", False)):
            replies = [
                subprocess.CompletedProcess([], 0, b"yes"),
                subprocess.CompletedProcess([], 1, b""),
                subprocess.CompletedProcess([], 0, b"Offset: " + offset),
            ]
            with patch("ft8station.shutil.which", return_value=None), patch(
                "ft8station.subprocess.run", side_effect=replies
            ), patch("ft8station.time.sleep"):
                self.assertEqual(clock_health()[0], expected)

    def test_no_monitoring_backend_does_not_report_healthy(self):
        responses = [
            subprocess.CompletedProcess([], 0, b"yes\n"),
            subprocess.CompletedProcess([], 1, b""),
            subprocess.CompletedProcess([], 1, b""),
        ]
        with patch("ft8station.shutil.which", return_value=None), patch(
            "ft8station.subprocess.run", side_effect=responses
        ):
            self.assertFalse(clock_health()[0])
