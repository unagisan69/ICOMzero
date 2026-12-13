import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from telemetry_recovery import Recovery
from ft8qso import Sequencer
from ft8log import DEFAULTS


class TelemetryRecovery(unittest.TestCase):
    def setUp(self):
        self.rx = SimpleNamespace(
            radio_state={
                "profile": {"model": "test"},
                "tx_fault": "SWR telemetry lost — TX stopped",
            },
            stop=threading.Event(),
            busy=lambda: True,
            frequency=7074000,
            stop_tx=Mock(),
            command=Mock(),
            tx_current=None,
        )
        self.saved = []
        self.seq = Sequencer(
            {**DEFAULTS, "callsign": "K1ABC", "grid": "FN42"}, self.saved.append
        )
        self.seq.cq(7074000)
        self.seq.stage = "rrr"
        self.seq.partner = "W1AW"
        self.seq.message = "W1AW K1ABC RRR"
        self.seq.parity = 1
        self.seq.repeats = 2
        self.seq.pending = (1, "rrr", self.seq.message, 11)
        self.events = []
        self.recovery = Recovery(
            self.rx, self.seq, lambda event, **kw: self.events.append((event, kw))
        )
        self.recovery.start(self.rx.radio_state["tx_fault"], 100)
        self.recovery.tick(True, 100)

    def fresh(self, at=101, **changes):
        self.rx.radio_state.update(
            ptt=False,
            ptt_pending=False,
            tuner=0,
            ptt_readback_at=at,
            tuner_at=at,
            swr=1.1,
            swr_at=at,
            alc=0,
            alc_at=at,
            tx_ready=False,
        )
        self.rx.radio_state.update(changes)

    def test_refresh_and_resume_keeps_exchange_and_waits_for_verified_setup(self):
        self.assertEqual(self.rx.command.call_args_list[1].args, ("refresh_control",))
        self.assertIsNone(self.seq.pending)
        self.assertEqual(self.seq.repeats, 1)
        self.assertTrue(self.seq.enabled)
        self.assertEqual(self.recovery.tick(True, 100.1), "waiting")
        self.assertNotIn(
            ("clear_telemetry_fault",), [c.args for c in self.rx.command.call_args_list]
        )
        self.fresh()
        self.recovery.tick(True, 101)
        self.rx.command.assert_called_with("clear_telemetry_fault")
        self.fresh(102, tx_fault=None)
        self.assertEqual(self.recovery.tick(True, 102), "waiting")
        self.rx.command.assert_called_with("ft8_prepare")
        self.fresh(103, tx_fault=None, tx_ready=True)
        self.assertEqual(self.recovery.tick(True, 103), "recovered")
        self.assertEqual(
            (self.seq.stage, self.seq.partner, self.seq.parity), ("rrr", "W1AW", 1)
        )
        self.assertFalse(self.saved)
        self.assertFalse(
            any(c.args[0] in ("tune", "ptt") for c in self.rx.command.call_args_list)
        )

    def test_actual_rf_fault_is_never_cleared(self):
        self.fresh(tx_fault="SWR 2.50 > 2.0 — TX stopped")
        self.assertEqual(self.recovery.tick(True, 101), "failed")
        self.assertFalse(self.seq.enabled)
        self.assertNotIn(
            ("clear_telemetry_fault",), [c.args for c in self.rx.command.call_args_list]
        )

    def test_high_meter_during_pause_is_hard_stop(self):
        self.fresh(swr=2.5)
        self.assertEqual(self.recovery.tick(True, 101), "failed")
        self.assertFalse(self.seq.enabled)
        self.assertEqual(self.rx.command.call_args_list[-2].args[0], "tx_fault")

    def test_retries_are_bounded_and_no_fresh_meter_cannot_resume(self):
        self.recovery.tick(True, 109)
        self.recovery.tick(True, 110)
        self.recovery.tick(True, 120)
        self.assertEqual(self.recovery.attempts, 3)
        self.assertEqual(self.recovery.tick(True, 130.1), "failed")
        self.assertTrue(self.recovery.blocked)
        self.assertFalse(self.seq.enabled)
        self.assertEqual(
            sum(
                c.args == ("reconnect_control",) for c in self.rx.command.call_args_list
            ),
            2,
        )

    def test_stop_close_clock_and_retune_prevent_resume(self):
        for kind in ("cancel", "close", "clock", "retune", "model"):
            with self.subTest(kind=kind):
                self.setUp()
                if kind == "cancel":
                    self.seq.stop()
                    self.recovery.cancel()
                elif kind == "close":
                    self.rx.stop.set()
                elif kind == "retune":
                    self.rx.frequency = 14074000
                elif kind == "model":
                    self.rx.radio_state["profile"]["model"] = "other"
                self.fresh(tx_fault=None, tx_ready=True)
                result = self.recovery.tick(kind != "clock", 101)
                self.assertNotEqual(result, "recovered")
                self.assertFalse(self.seq.enabled)

    def test_meter_staleness_and_unfinished_audio_prevent_resume(self):
        self.fresh(99, tx_fault=None, tx_ready=True)
        self.assertEqual(self.recovery.tick(True, 101), "waiting")
        self.fresh(101, tx_fault=None, tx_ready=True)
        self.rx.tx_current = SimpleNamespace(done=threading.Event())
        self.assertEqual(self.recovery.tick(True, 101), "waiting")
        self.rx.tx_current.done.set()
        self.assertEqual(self.recovery.tick(True, 101.1), "recovered")
