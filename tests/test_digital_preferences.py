import tempfile
import os
import unittest
from unittest.mock import patch

from ft8 import History, Message
from ft8auto import AutoCQ
from ft8log import (
    DEFAULTS,
    DIGITAL_LIMITS,
    validate_digital,
    save_settings,
    load_settings,
)
from ft8qso import Sequencer


class DecodePreferences(unittest.TestCase):
    def test_show_all_is_live_and_still_respects_worked_filter(self):
        rows = [
            Message(100, 900, "CQ W1AW FN31", -10),
            Message(101, 1100, "W2XYZ W3ABC -10", -8),
            Message(102, 1200, "K1ABC W4XYZ FN32", -9),
            Message(103, 1200, "W4XYZ K1ABC -09", 0, True),
        ]
        h = History()
        h.update(rows, "K1ABC")
        self.assertNotIn(rows[1], h.messages)
        h.update(rows, "K1ABC", show_all=True)
        self.assertEqual(len(h.messages), 4)
        h.update(rows, "K1ABC", frozenset({"W1AW", "W3ABC", "W4XYZ"}), show_all=True)
        self.assertEqual(h.messages, rows[2:])
        h.update(rows, "K1ABC", show_all=False)
        self.assertEqual(h.messages, [rows[0], *rows[2:]])

    def test_settings_round_trip_and_old_file_defaults(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ, {"XDG_CONFIG_HOME": root}
        ):
            save_settings({"callsign": "K1ABC", "hide_worked": True})
            settings = load_settings()
            self.assertTrue(settings["hide_worked"])
            self.assertFalse(settings["auto_indefinite"])
            self.assertEqual(settings["auto_cq_count"], "2")
            settings.update(
                show_all_decodes=True, auto_indefinite=True, auto_cq_count="3"
            )
            save_settings(settings)
            self.assertEqual(load_settings(), settings)

    def test_invalid_attempt_limits_and_switch_types_rejected(self):
        for key, (_, low, high) in DIGITAL_LIMITS.items():
            for value in (str(low - 1), str(high + 1), "", True, "2.5"):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    validate_digital({**DEFAULTS, key: value})
        with self.assertRaises(ValueError):
            validate_digital({**DEFAULTS, "auto_indefinite": "false"})


class ConfigurableAutomation(unittest.TestCase):
    def setUp(self):
        self.clock = patch("time.time", return_value=1500)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.events = []

    def start(self, mode="auto", **prefs):
        self.seq = Sequencer(
            {**DEFAULTS, "callsign": "K1ABC", "grid": "FN42", **prefs}, lambda _: None
        )
        self.auto = AutoCQ(self.seq, lambda e, **kw: self.events.append((e, kw)))
        self.auto.start(
            7047500 if prefs.get("digital_mode") == "FT4" else 7074000, mode=mode
        )

    def send(self, slot):
        self.now.return_value = slot * self.seq.protocol.period + 0.05
        self.auto.prepare()
        pending = self.auto.next()
        self.assertIsNotNone(pending)
        self.auto.transmitted(pending, True)
        return pending

    def test_custom_cq_count_and_finite_stop(self):
        self.start(auto_cq_count="3", auto_target_count="0")
        for slot in (100, 102, 104):
            self.send(slot)
        self.now.return_value = 106 * 15 + 0.05
        self.auto.prepare()
        self.assertFalse(self.auto.active)

    def test_indefinite_repeats_empty_band_rounds_for_both_protocols(self):
        for mode, start in (("FT8", 100), ("FT4", 200)):
            with self.subTest(mode=mode):
                self.start(
                    auto_indefinite=True,
                    auto_cq_count="2",
                    auto_target_count="0",
                    digital_mode=mode,
                )
                for slot in range(start, start + 12, 2):
                    self.assertTrue(self.send(slot)[2].startswith("CQ "))
                self.assertTrue(self.auto.active)
                self.assertFalse(self.auto.finished_no_response)
                self.assertTrue(any(e == "round_restarted" for e, _ in self.events))
                self.seq.stop("SWR high")
                self.auto.synchronize()
                self.assertFalse(self.auto.active)
                self.assertIsNone(self.auto.next())

    def test_target_attempt_limit_and_new_round_retries_fresh_target(self):
        self.start(
            auto_indefinite=True,
            auto_cq_count="1",
            auto_target_count="1",
            auto_target_attempts="3",
        )
        self.send(100)
        self.now.return_value = 102 * 15 - 0.4
        self.auto.receive(Message(101, 1400, "CQ W1AW FN31", -10))
        for slot in (102, 104, 106):
            self.assertIn("W1AW", self.send(slot)[2])
        self.assertTrue(self.send(108)[2].startswith("CQ "))
        self.now.return_value = 110 * 15 - 0.4
        self.auto.receive(Message(109, 1400, "CQ W1AW FN31", -10))
        self.assertIn("W1AW", self.send(110)[2])
        self.assertTrue(self.auto.active)

    def test_exchange_stage_attempt_limit_and_hunt_monitor_unchanged(self):
        self.start(auto_exchange_attempts="2")
        self.send(100)
        self.now.return_value = 102 * 15 - 0.4
        self.auto.receive(Message(101, 1400, "K1ABC W1AW FN31", -10))
        self.send(102)
        self.send(104)
        self.assertTrue(self.send(106)[2].startswith("CQ "))
        self.start("pota", auto_indefinite=True, hunt_attempts="1")
        self.auto.prepare()
        self.assertEqual(self.seq.stage, "monitor")
        self.assertIsNone(self.auto.next())
        self.now.return_value = 108 * 15 - 0.4
        self.auto.receive(Message(107, 1400, "CQ POTA W1AW FN31", -10))
        self.send(108)
        self.now.return_value = 110 * 15 + 0.05
        self.auto.prepare()
        self.assertEqual(self.seq.stage, "monitor")
        self.assertTrue(self.auto.active)
