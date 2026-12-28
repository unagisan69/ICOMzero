import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ft8tx import Pacer, Job
from ft8station import Station
from ft8qso import Sequencer
from ft8log import DEFAULTS
from models import DEFAULT_PROFILE
from telemetry_recovery import Recovery, ptt_confirmation_lost


class LateOffReply(unittest.TestCase):
    def test_published_off_failure_stays_failed_after_late_rx_ack(self):
        rx = [False]
        commands = []
        p = Pacer(
            lambda: None,
            commands.append,
            lambda _: None,
            lambda _: True,
            lambda: True,
            lambda _: None,
            off_confirmed=lambda: rx[0],
        )
        job = Job(b"pcm", 100.5, 7074000)
        job.started.set()
        p.job = job
        p.end(True, wall=113.5, mono=63.5)
        p.tick(115.51, 65.51)
        self.assertTrue(job.done.is_set())
        self.assertFalse(job.success)
        self.assertEqual(job.error, "PTT-off not confirmed")
        rx[0] = True
        p.tick(116, 66)
        self.assertFalse(job.success)
        self.assertEqual(job.error, "PTT-off not confirmed")
        self.assertIsNone(p.finishing)
        self.assertTrue(commands)
        self.assertFalse(any(commands))

    def test_close_cannot_overwrite_published_failure(self):
        p = Pacer(
            lambda: None,
            lambda _: None,
            lambda _: None,
            lambda _: True,
            lambda: True,
            lambda _: None,
            off_confirmed=lambda: False,
        )
        job = Job(b"pcm", 100.5, 7074000)
        p.job = job
        p.end(True, wall=113.5, mono=63.5)
        p.tick(115.51, 65.51)
        p.close()
        self.assertFalse(job.success)
        self.assertEqual(job.error, "PTT-off not confirmed")


class AckRecovery(unittest.TestCase):
    def setup_station(self, error="PTT-off not confirmed"):
        saved = []
        with patch("time.time", return_value=1500):
            seq = Sequencer(
                {**DEFAULTS, "callsign": "K1ABC", "grid": "FN42"}, saved.append
            )
            seq.cq(7074000)
        seq.partner = "W1AW"
        seq.sent = -10
        seq.received = -12
        seq.set_message("rrr", "RR73")
        seq.next(1500.05)
        rx = SimpleNamespace(
            radio_state={"profile": DEFAULT_PROFILE},
            stop=threading.Event(),
            busy=lambda: True,
            frequency=7074000,
            stop_tx=Mock(),
            command=Mock(),
            tx_current=None,
        )
        station = Station.__new__(Station)
        station.receiver = rx
        station.sequence = seq
        station.clock_ok = True
        station.tuning = False
        station.recovery = Recovery(rx, seq)
        job = Job(b"pcm", 1500.5, 7074000)
        job.error = error
        job.done.set()
        job.started.set()
        return station, job, saved

    def recover(self, station, job):
        with patch("ft8station.record_fault"), patch(
            "time.monotonic", return_value=100
        ):
            self.assertTrue(station.recover_ptt_confirmation(job))
        self.assertTrue(station.sequence.enabled)
        self.assertIsNone(station.sequence.pending)
        self.assertEqual(station.recovery.tick(True, 100), "waiting")

    def test_ack_failure_pauses_then_retries_only_after_fresh_confirmed_rx(self):
        for error in ("PTT not confirmed", "PTT-off not confirmed"):
            station, job, saved = self.setup_station(error)
            self.recover(station, job)
            state = station.receiver.radio_state
            state.update(
                ptt=False,
                ptt_pending=True,
                tuner=1,
                ptt_readback_at=101,
                tuner_at=101,
                swr=1.1,
                swr_at=101,
                alc=0,
                alc_at=101,
                tx_ready=True,
            )
            self.assertEqual(station.recovery.tick(True, 101), "waiting")
            self.assertFalse(saved)
            state.update(
                ptt_pending=False,
                ptt_readback_at=102,
                tuner_at=102,
                swr_at=102,
                alc_at=102,
            )
            self.assertEqual(station.recovery.tick(True, 102), "recovered")
            self.assertFalse(saved)
            pending = station.sequence.next(1530.05)
            self.assertIsNotNone(pending)
            station.sequence.transmitted(pending, True)
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0]["call"], "W1AW")
            self.assertFalse(
                any(
                    c.args[0] in ("tuner", "ptt")
                    for c in station.receiver.command.call_args_list
                )
            )

    def test_actual_rf_trip_unhealthy_clock_stop_or_disconnect_cannot_resume(self):
        for failure in ("rf", "clock", "stop", "disconnect"):
            station, job, saved = self.setup_station()
            if failure == "rf":
                station.receiver.radio_state["tx_fault"] = "SWR 2.50 > 2.0 — TX stopped"
            elif failure == "clock":
                station.clock_ok = False
            elif failure == "stop":
                station.receiver.stop.set()
            else:
                station.receiver.busy = lambda: False
            with patch("ft8station.record_fault"):
                self.assertFalse(station.recover_ptt_confirmation(job))
            self.assertFalse(station.recovery.paused)
            self.assertFalse(saved)

    def test_unrelated_failure_does_not_get_automatic_ptt_retry(self):
        for error in (
            "Audio pacing stalled",
            "Radio returned to RX during TX",
            "Transmit cancelled",
            "SWR telemetry lost — TX stopped",
        ):
            station, job, saved = self.setup_station(error)
            self.assertFalse(ptt_confirmation_lost(job))
            self.assertFalse(station.recover_ptt_confirmation(job))
            self.assertFalse(saved)
