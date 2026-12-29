import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ft8 import History, Message
from ft8history import WorkedHistory, account_id, adif_records
from ft8log import DEFAULTS, WORKED_WINDOWS, set_worked_window, worked_window


class WorkedWindow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "worked.sqlite3"
        self.index = WorkedHistory(path=self.path, start=False)
        self.addCleanup(self.index.close)
        self.cfg = dict(DEFAULTS, callsign="K1ABC", qrz_key="test")
        set_worked_window(self.cfg, "Last 24 hours")
        self.clock = patch("ft8history.time.time", return_value=1735689600)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)

    def add(self, call, age, band="40m", mode="FT8", own="K1ABC"):
        self.index.add_local(
            dict(
                call=call,
                own_call=own,
                band=band,
                mode=mode,
                end=self.now.return_value - age,
            )
        )

    def test_legacy_switch_and_three_choices(self):
        self.assertEqual(worked_window({}), "Off")
        self.assertEqual(worked_window({"hide_worked": True}), "All time")
        for option in WORKED_WINDOWS:
            set_worked_window(self.cfg, option)
            self.assertEqual(worked_window(self.cfg), option)
            self.assertEqual(self.cfg["hide_worked"], option != "Off")

    def test_rolling_expiry_changes_display_without_new_decodes(self):
        self.add("W1AW", 86399)
        self.add("W2AW", 86400)
        self.add("W3AW", 4, "20m")
        self.add("W4AW", 5, mode="FT4")
        self.add("W5AW", 100, own="K2XYZ")
        self.add("W6AW", -3600)
        self.assertEqual(
            self.index.calls(dict(self.cfg, digital_mode="FT4"), "40m"), {"W4AW"}
        )
        self.assertEqual(self.index.calls(self.cfg, "20m"), {"W3AW"})
        rows = [
            Message(1, 750, "CQ W1AW FN31", -8),
            Message(2, 770, "K1ABC W1AW -06", -10),
        ]
        h = History()
        calls = self.index.calls(self.cfg, "40m")
        self.assertEqual(calls, {"W1AW"})
        h.update(rows, "K1ABC", calls)
        self.assertEqual(h.messages, rows[1:])
        self.now.return_value += 1
        h.update(rows, "K1ABC", self.index.calls(self.cfg, "40m"))
        self.assertEqual(h.messages, rows)

    def test_repeat_contact_and_reopen(self):
        self.add("W1AW", 90000)
        self.assertFalse(self.index.calls(self.cfg, "40m"))
        self.add("W1AW", 30)
        self.add("W1AW", 99000)
        self.assertEqual(self.index.calls(self.cfg, "40m"), {"W1AW"})
        other = WorkedHistory(path=self.path, start=False)
        self.addCleanup(other.close)
        self.assertEqual(other.calls(self.cfg, "40m"), {"W1AW"})

    def test_imported_utc_across_midnight_and_unknown_dates(self):
        rows = adif_records(
            "<CALL:4>W1AW<BAND:3>40m<MODE:3>FT8<QSO_DATE:8>20241231<TIME_ON:4>2359<EOR>"
            "<CALL:4>W2AW<BAND:3>40m<MODE:3>FT8<EOR>"
        )
        self.index.apply(account_id("qrz", self.cfg), rows)
        self.assertEqual(self.index.calls(self.cfg, "40m"), {"W1AW"})
        set_worked_window(self.cfg, "All time")
        self.assertEqual(self.index.calls(self.cfg, "40m"), {"W1AW", "W2AW"})
