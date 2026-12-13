"""Simulated keyer only. These tests never access a real radio."""

from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock
import unittest
from cwtx import Keyer, text_line, seconds, chunks, cq
from models import DEFAULT_PROFILE


class KeyerTests(unittest.TestCase):
    def radio(self):
        r = SimpleNamespace(
            profile=DEFAULT_PROFILE,
            tx_enabled=True,
            mode=3,
            frequency=7025000,
            recovering=False,
            ptt_state=False,
            ptt_pending=False,
            ptt_at=10,
            tuning_requested=False,
            tuner_state=1,
            tx_controls={"split": b"\x0f", "rit": b"\x21\x01", "xit": b"\x21\x02"},
            protection=Mock(fault=None),
            send=Mock(),
            schedule=Mock(),
            ptt=Mock(),
            on_state=Mock(),
            pending=deque(),
        )
        return r, Keyer(r)

    def prepared(self):
        r, k = self.radio()
        k.start(dict(text="CQ CQ DE K1ABC K", wpm=20, power=10), 10)
        for name, value in dict(
            speed=60,
            breakin=0,
            power=255,
            frequency=r.frequency,
            mode=3,
            ptt=0,
            split=0,
            rit=0,
            xit=0,
        ).items():
            k.observe(name, value, 10.1)
        k.tick(10.2)
        self.assertEqual(k.phase, "prepare")
        r.send.assert_not_called()
        for name, value in k.expected.items():
            k.observe(name, value, 10.3)
        k.tick(10.4)
        return r, k

    def test_validation_and_pacing(self):
        self.assertEqual(text_line(" cq\n test "), "CQ TEST")
        self.assertEqual(cq("k4ttl"), "CQ CQ DE K4TTL K4TTL K")
        for invalid in ("", "bad 😀", "hi;TX", "a" * 241, "^SK"):
            with self.assertRaises(ValueError):
                text_line(invalid)
        for wpm in (10, 20, 40):
            text = "CQ CQ DE K4TTL K4TTL TEST 0123456789 ?"
            parts = chunks(text, wpm)
            self.assertEqual("".join(parts), text)
            self.assertTrue(all(len(p) <= 30 and seconds(p, wpm) <= 3 for p in parts))

    def test_requires_readbacks_before_any_text_and_restores_after_rx(self):
        r, k = self.prepared()
        self.assertTrue(r.send.call_args.args[0].startswith(b"\x17CQ"))
        prior = r.send.call_count
        k.tick(10.5)
        self.assertEqual(r.send.call_count, prior)
        now = 11
        while k.active:
            now = max(now + 0.1, k.chunk_until + 0.4)
            r.ptt_at = now
            k.tick(now)
            self.assertLess(now, 100)
        r.protection.end.assert_called()
        self.assertIn((b"\x16\x47\x00",), [c.args for c in r.schedule.call_args_list])

    def test_fault_mode_and_frequency_changes_stop_and_empty_queue(self):
        for name, value in (("frequency", 7030000), ("mode", 1), ("recovering", True)):
            r, k = self.prepared()
            setattr(r, name, value)
            k.tick(10.7)
            self.assertEqual(k.phase, "stop")
            self.assertEqual(r.send.call_args.args, (b"\x17\xff",))
            self.assertFalse(k.parts)
        r, k = self.prepared()
        r.protection.fault = "SWR too high"
        k.tick(10.8)
        self.assertEqual(k.phase, "stop")

    def test_stop_discards_pending_enabling_writes_and_waits_for_rx(self):
        r, k = self.prepared()
        r.pending.extend((b"\x16\x47\x01", b"\x14\x0c\x00\x85", b"\x03"))
        r.ptt_state = True
        k.abort(11)
        k.tick(11)
        self.assertEqual(list(r.pending), [b"\x03"])
        self.assertTrue(k.active)
        r.ptt_state = False
        r.ptt_pending = True
        k.tick(20)
        self.assertTrue(k.active)
        r.ptt_pending = False
        r.ptt_at = 21
        k.tick(21)
        self.assertFalse(k.active)

    def test_refills_before_empty_to_preserve_morse_spacing(self):
        r, k = self.prepared()
        end = k.chunk_until
        prior = r.send.call_count
        k.tick(end - 0.19)
        self.assertEqual(r.send.call_count, prior + 1)
        self.assertGreater(k.chunk_until, end)
        self.assertLessEqual(k.chunk_until - (end - 0.19), 3)

    def test_new_split_readback_cancels_queued_text(self):
        r, k = self.prepared()
        k.observe("split", 1, 11)
        k.tick(11)
        self.assertEqual(k.phase, "stop")
        self.assertFalse(k.parts)

    def test_invalid_state_and_unsupported_radio_never_send(self):
        for change in (
            dict(mode=1),
            dict(ptt_state=True),
            dict(ptt_pending=True),
            dict(recovering=True),
            dict(profile={**DEFAULT_PROFILE, "model": "IC-705"}),
        ):
            r, k = self.radio()
            for name, value in change.items():
                setattr(r, name, value)
            with self.assertRaises(ValueError):
                k.start(dict(text="CQ", wpm=20, power=10), 10)
            r.send.assert_not_called()

    def test_stale_readbacks_do_not_enable_keyer(self):
        r, k = self.radio()
        k.start(dict(text="CQ", wpm=20, power=10), 10)
        k.observe("speed", 85, 9)
        k.tick(11)
        self.assertEqual(k.phase, "read")
        r.send.assert_not_called()
        k.tick(19)
        self.assertEqual(k.phase, "stop")


class TextRepairSafety(unittest.TestCase):
    def test_keyer_text_and_abort_are_never_replayed(self):
        from test_rf_protection import TransportSafety

        civ, channel, _, _ = TransportSafety().make()
        for command in (b"\x17CQ DE K1ABC", b"\x17\xff"):
            civ.send(command)
            self.assertNotIn(channel.seq - 1, channel.history)
