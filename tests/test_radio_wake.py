"""Standby startup must wake once without interrupting a working receiver."""

import unittest
from unittest.mock import patch
import test_rf_protection as fixtures


class StandbyWake(unittest.TestCase):
    def make(self):
        civ, channel, _, state = fixtures.TransportSafety.make(self)
        civ.wake_on_connect = True
        civ.started = True
        civ.started_at = 10
        civ.frequency = civ.mode = None
        return civ, channel, state

    def tick(self, civ, now):
        with patch("time.monotonic", return_value=now):
            civ.tick(now)

    def test_standby_wakes_once_then_keeps_boot_interval_quiet(self):
        civ, channel, state = self.make()
        self.tick(civ, 10.49)
        self.assertNotIn(b"\x18\x01", channel.sent)
        self.tick(civ, 10.5)
        self.assertEqual(channel.sent.count(b"\x18\x01"), 1)
        self.assertTrue(state["radio_waking"])
        sent = channel.sent[:]
        for now in (10.6, 11, 12, 13.49):
            self.tick(civ, now)
        self.assertEqual(channel.sent, sent)
        self.tick(civ, 13.5)
        self.assertFalse(state["radio_waking"])
        self.assertEqual(civ.started_at, 13.5)
        self.tick(civ, 20)
        self.assertEqual(channel.sent.count(b"\x18\x01"), 1)
        self.assertNotIn(b"\x1c\x00\x01", channel.sent)

    def test_working_receiver_never_receives_power_on_even_after_recovery(self):
        civ, channel, _ = self.make()
        civ.frequency, civ.mode = 7074000, 1
        self.tick(civ, 10.1)
        civ.frequency = civ.mode = None
        self.tick(civ, 11)
        self.assertNotIn(b"\x18\x01", channel.sent)

    def test_no_wake_before_authenticated_channel_is_ready(self):
        civ, channel, _ = self.make()
        channel.ready = False
        self.tick(civ, 11)
        self.assertEqual(channel.sent, [])
