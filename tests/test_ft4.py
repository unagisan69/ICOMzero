"""FT4 audio, half-second UTC periods and shared automation regressions."""

import os
from pathlib import Path
import queue
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import numpy as np
from digital import FT4
from ft8 import Decoder, Message, decode
from ft8qso import Sequencer, waveform, contact_draft
from ft8auto import AutoCQ
from ft8log import DEFAULTS, adif
from ft8history import WorkedHistory

SETTINGS = {**DEFAULTS, "callsign": "K1ABC", "grid": "FN42AB", "digital_mode": "FT4"}


class FT4Audio(unittest.TestCase):
    def test_standard_exchange_and_pota_waveforms_round_trip(self):
        for text in (
            "CQ K1ABC FN42",
            "CQ POTA K1ABC FN42",
            "W1AW K1ABC -12",
            "W1AW K1ABC R-12",
            "W1AW K1ABC RRR",
            "W1AW K1ABC 73",
        ):
            for rate in (12000, 48000):
                with self.subTest(text=text, rate=rate):
                    pcm = waveform(text, 1650, rate, mode="FT4")
                    self.assertEqual(len(pcm), round(rate * 5.04) * 2)
                    samples = np.frombuffer(pcm, dtype="<i2")[:: rate // 12000]
                    captured = np.zeros(90000, dtype="<i2")
                    captured[6000 : 6000 + len(samples)] = samples
                    result = decode(captured.tobytes(), mode="FT4", details=True)
                    self.assertIn(text, {r[2] for r in result})
                    self.assertLess(
                        abs(next(r[1] for r in result if r[2] == text) - 1650), 5
                    )

    def test_noise_is_not_decoded_and_snr_is_calibrated(self):
        rng = np.random.default_rng(14)
        raw = (
            np.frombuffer(
                waveform("CQ K1ABC FN42", 1500, 12000, mode="FT4"), dtype="<i2"
            )
            / 32768
        )
        for snr in (-10, 0):
            sigma = np.sqrt(np.mean(raw**2) / 10 ** (snr / 10) * 6000 / 2500)
            capture = rng.normal(0, sigma, 90000)
            capture[6000 : 6000 + len(raw)] += raw
            capture *= 0.9 / np.max(np.abs(capture))
            found = decode(
                (capture * 32767).astype("<i2").tobytes(), mode="FT4", details=True
            )
            report = next(r[3] for r in found if r[2] == "CQ K1ABC FN42")
            self.assertAlmostEqual(report, snr, delta=4)
        self.assertEqual(decode(bytes(180000), mode="FT4"), [])

    def test_capture_uses_seven_point_five_second_slots_and_skips_partial(self):
        with patch.object(threading.Thread, "start"):
            d = Decoder(rate=12000, mode="FT4")
        d.activate()
        d.jobs = queue.Queue(maxsize=10)
        for i in range(1550):
            d.feed(bytes(240), now=1501.23 + i * 0.01)
        items = []
        while not d.jobs.empty():
            items.append(d.jobs.get_nowait())
        self.assertTrue(items)
        self.assertTrue(all(slot >= 201 for _, slot, _ in items))
        self.assertEqual(items[0][1], 201)
        self.assertEqual(len(items[0][2]), round(FT4.early_decode * 24000))
        self.assertTrue(any(len(pcm) >= 179800 for _, _, pcm in items))


class FT4Sequence(unittest.TestCase):
    def setUp(self):
        self.clock = patch("time.time", return_value=1500.0)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.saved = []
        self.seq = Sequencer(SETTINGS, self.saved.append)
        self.auto = AutoCQ(self.seq)

    def rx(self, slot, text):
        self.now.return_value = (slot + 1) * 7.5 - 0.25
        self.auto.receive(Message(slot, 1650, text, -12))

    def tx(self, slot):
        self.now.return_value = slot * 7.5 + 0.05
        self.auto.prepare()
        p = self.auto.next()
        self.assertIsNotNone(p)
        self.auto.transmitted(p, True)
        return p

    def test_cq_reply_rr73_and_log_use_ft4_timestamps_and_mode(self):
        self.auto.start(7047500)
        self.tx(200)
        self.rx(201, "K1ABC W1AW FN31")
        self.tx(202)
        self.rx(203, "K1ABC W1AW R-10")
        self.tx(204)
        self.assertEqual(len(self.saved), 1)
        self.rx(205, "K1ABC W1AW RR73")
        self.assertTrue(self.seq.prepare_ack())
        self.assertEqual(self.tx(206)[2], "W1AW K1ABC 73")
        self.assertEqual(len(self.saved), 1)
        q = self.saved[0]
        self.assertEqual(q["mode"], "FT4")
        from version import VERSION

        self.assertEqual(q["comment"], f"ICOMzero {VERSION}")
        self.assertEqual(q["band"], "40m")
        self.assertEqual(q["start"], 1500.5)
        self.assertIn("<MODE:4>MFSK", adif(q))
        self.assertIn("<SUBMODE:3>FT4", adif(q))

    def test_manual_reply_uses_opposite_fractional_period_and_draft_mode(self):
        for slot in (200, 201):
            self.now.return_value = (slot + 1) * 7.5 - 0.2
            m = Message(slot, 1700, "CQ W1AW FN31", -12)
            self.seq.reply(m, 7047500)
            self.assertEqual(self.seq.parity, 1 - slot % 2)
            p = self.seq.next((slot + 1) * 7.5 + 0.05)
            self.assertEqual(p[3], slot + 1)
            q = contact_draft(SETTINGS, [m], m, 7047500)
            self.assertEqual(q["mode"], "FT4")
            self.assertEqual(q["start"], slot * 7.5 + 0.5)

    def test_pota_hunt_stays_active_and_completes_two_successive_contacts(self):
        self.auto.start(7047500, mode="pota")
        for start, call in ((201, "W1AW"), (207, "W2XYZ")):
            self.rx(start, f"CQ POTA {call} FN31")
            self.tx(start + 1)
            self.rx(start + 2, f"K1ABC {call} RR73")
            self.tx(start + 3)
            self.assertTrue(self.auto.active)
            self.assertTrue(self.seq.enabled)
            self.assertEqual(self.seq.stage, "monitor")
            self.assertLessEqual(self.auto.rest_until, self.now.return_value)
        self.assertEqual(len(self.saved), 2)

    def test_hunt_ignores_ordinary_ft4_cq(self):
        self.auto.start(7047500, mode="pota")
        self.rx(201, "CQ W1AW FN31")
        self.auto.prepare()
        self.assertEqual(self.seq.stage, "monitor")
        self.assertIsNone(self.auto.next())

    def test_hunt_answers_direct_caller_with_standard_ft4_exchange(self):
        self.auto.start(7047500, mode="pota")
        self.rx(201, "K1ABC W1AW FN31")
        self.assertEqual(self.tx(202)[2], "W1AW K1ABC -12")
        self.rx(203, "K1ABC W1AW -10")
        self.tx(204)
        self.assertEqual(len(self.saved), 0)
        self.rx(205, "K1ABC W1AW RR73")
        self.assertEqual(self.tx(206)[2], "W1AW K1ABC 73")
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.saved[0]["mode"], "FT4")
        self.assertTrue(self.auto.active)

    def test_late_hunt_rr73_completes_previous_ft4_peer(self):
        self.auto.start(7047500, mode="pota")
        self.rx(201, "CQ POTA W1AW FN31")
        for slot in (202, 204, 206):
            self.tx(slot)
        self.now.return_value = 208 * 7.5 + 0.05
        self.auto.prepare()
        self.rx(209, "CQ POTA W2XYZ FN32")
        self.tx(210)
        self.seq.settings["tx_hz"] = "1790"
        self.seq.hz = 1790
        self.rx(211, "K1ABC W1AW RR73")
        self.assertTrue(self.seq.prepare_ack())
        self.assertEqual(self.seq.hz, 1790)
        self.assertEqual(self.tx(212)[2], "W1AW K1ABC 73")
        self.assertEqual(self.saved[0]["call"], "W1AW")
        self.assertEqual(self.saved[0]["mode"], "FT4")
        self.assertEqual(self.seq.partner, "W2XYZ")

    def test_auto_cq_pota_never_hunts_other_cqs(self):
        self.auto.start(7047500, mode="pota_cq")
        for slot in (200, 202, 204, 206):
            self.assertEqual(self.tx(slot)[2], "CQ POTA K1ABC FN42")
            self.rx(slot + 1, "CQ POTA W1AW FN31")
        self.assertEqual(self.seq.stage, "cq")
        self.assertTrue(self.auto.active)
        self.rx(207, "K1ABC W2XYZ FN32")
        self.assertEqual(self.seq.partner, "W2XYZ")

    def test_regular_auto_cq_fallback_uses_ft4_periods(self):
        self.auto.start(7047500)
        self.tx(200)
        self.rx(201, "CQ W1AW FN31")
        self.assertEqual(self.tx(202)[2], "CQ K1ABC FN42")
        self.rx(203, "CQ W1AW FN31")
        self.assertEqual(self.tx(204)[2], "W1AW K1ABC FN42")

    def test_worked_filters_keep_ft8_and_ft4_separate(self):
        with tempfile.TemporaryDirectory() as root:
            h = WorkedHistory(path=Path(root) / "worked.sqlite3", start=False)
            h.apply(
                "local:K1ABC",
                [
                    {"CALL": "W1AW", "BAND": "40m", "MODE": "FT8"},
                    {"CALL": "W2XYZ", "BAND": "40m", "MODE": "MFSK", "SUBMODE": "FT4"},
                ],
            )
            self.assertEqual(h.calls(SETTINGS, "40m"), frozenset({"W2XYZ"}))
            self.assertEqual(
                h.calls({**SETTINGS, "digital_mode": "FT8"}, "40m"), frozenset({"W1AW"})
            )
            # Reloading preserves both mode partitions without touching old FT8 rows.
            h = WorkedHistory(path=Path(root) / "worked.sqlite3", start=False)
            self.assertEqual(h.calls(SETTINGS, "40m"), frozenset({"W2XYZ"}))


class ProtocolSwitch(unittest.TestCase):
    def test_switch_stops_old_sequence_and_rebuilds_without_arming(self):
        from desktop_session import Sessions

        s = Sessions.__new__(Sessions)
        s.switching = False
        s.digital_mode = "FT8"
        s.mode = "ft8"
        s.station = Mock()
        s.switch = Mock()
        s.set_digital_mode("FT4")
        s.station.action.assert_called_once_with("stop")
        s.switch.assert_called_once_with("ft8")
        self.assertEqual(s.digital_mode, "FT4")

    def test_existing_worked_index_is_preserved_and_gets_one_history_rescan(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / "worked.sqlite3"
            with sqlite3.connect(p) as db:
                db.execute(
                    "CREATE TABLE worked(account TEXT, call TEXT, band TEXT, PRIMARY KEY(account,call,band))"
                )
                db.execute("INSERT INTO worked VALUES ('local:K1ABC','W1AW','40m')")
                db.execute(
                    "CREATE TABLE sync_state(account TEXT PRIMARY KEY,cursor INTEGER NOT NULL,synced_at REAL)"
                )
                db.execute("INSERT INTO sync_state VALUES ('provider',42,1000)")
            db.close()
            h = WorkedHistory(path=p, start=False)
            self.assertEqual(h.cursor("provider"), 0)
            self.assertEqual(
                h.calls({**SETTINGS, "digital_mode": "FT8"}, "40m"), frozenset({"W1AW"})
            )
            h.apply("provider", [], cursor=99)
            reloaded = WorkedHistory(path=p, start=False)
            self.assertEqual(reloaded.cursor("provider"), 99)


class FT4Transport(unittest.TestCase):
    def test_pcm_is_paced_and_unkeyed_before_receive_period(self):
        from ft8tx import Job, Pacer

        pcm = waveform("CQ K1ABC FN42", 1500, 12000, mode="FT4")
        job = Job(pcm, 1500.5, 7047500)
        state = {"keyed": False, "taken": False}
        packets = []

        def take():
            if state["taken"]:
                return None
            state["taken"] = True
            return job

        def ptt(value):
            state["keyed"] = value

        p = Pacer(
            take,
            ptt,
            packets.append,
            lambda _: True,
            lambda: state["keyed"],
            lambda _: None,
            rate=12000,
        )
        for i in range(740):
            p.tick(1500 + i * 0.01, 10 + i * 0.01)
        self.assertTrue(job.done.is_set())
        self.assertTrue(job.success)
        self.assertFalse(state["keyed"])
        self.assertEqual(b"".join(packets), pcm)


class AutoCQMinimum(unittest.TestCase):
    def test_empty_band_gets_two_cqs_before_stopping_in_both_protocols(self):
        for name, period, dial in (("FT8", 15, 7074000), ("FT4", 7.5, 7047500)):
            with self.subTest(mode=name), patch(
                "time.time", return_value=1500.0
            ) as now:
                seq = Sequencer({**SETTINGS, "digital_mode": name}, lambda _: None)
                events = []
                auto = AutoCQ(seq, lambda e, **kw: events.append((e, kw)))
                auto.start(dial)
                slot = int(1500 // period)
                for i in range(2):
                    now.return_value = (slot + i * 2) * period + 0.05
                    auto.prepare()
                    p = auto.next()
                    self.assertIsNotNone(p)
                    self.assertTrue(p[2].startswith("CQ "))
                    auto.transmitted(p, True)
                    self.assertTrue(auto.active)
                now.return_value = (slot + 4) * period + 0.05
                auto.prepare()
                self.assertFalse(auto.active)
                self.assertEqual(sum(e == "tx_end" for e, _ in events), 2)


class SeparateDigitalTabs(unittest.TestCase):
    def manager(self):
        from desktop_session import Sessions
        from types import SimpleNamespace

        s = Sessions({"Receiver": Mock()}, Mock())
        s.mode = "ft8"
        s.rx = Mock()
        s.station = Mock()
        s.switch = Mock()
        return s

    def test_ft4_tab_switches_protocol_and_log_settings_do_not_interrupt(self):
        s = self.manager()
        s.select_view("ft4")
        self.assertEqual(s.digital_mode, "FT4")
        s.switch.assert_called_once_with("ft8")
        s.station.action.assert_called_once_with("stop")
        s.switch.reset_mock()
        s.station.action.reset_mock()
        for view in ("log", "settings", "ft4"):
            s.select_view(view)
        s.switch.assert_not_called()
        s.station.action.assert_not_called()
        s.select_view("ft8")
        self.assertEqual(s.digital_mode, "FT8")
        s.switch.assert_called_once_with("ft8")

    def test_protocol_choice_during_handoff_is_applied_after_completion(self):
        s = self.manager()
        s.switching = True
        s.select_view("ft4")
        self.assertEqual(s.digital_mode, "FT8")
        self.assertEqual(s.desired_protocol, "FT4")
        s.switching = False
        s.tick()
        self.assertEqual(s.digital_mode, "FT4")
        s.switch.assert_called_once_with("ft8")
