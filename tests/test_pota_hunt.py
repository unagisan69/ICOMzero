import unittest
from unittest.mock import patch
from ft8 import Message
from ft8auto import AutoCQ
from ft8qso import Sequencer
from ft8log import DEFAULTS


class HuntTests(unittest.TestCase):
    def setUp(self):
        self.clock = patch("time.time", return_value=1500.0)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.saved = []
        self.events = []
        self.seq = Sequencer(
            {**DEFAULTS, "callsign": "K1ABC", "grid": "FN42AB"}, self.saved.append
        )
        self.auto = AutoCQ(self.seq, lambda e, **kw: self.events.append((e, kw)))
        self.auto.start(7074000, mode="pota")

    def rx(self, slot, text, snr=-12):
        self.now.return_value = (slot + 1) * 15 - 0.4
        self.auto.receive(Message(slot, 1650, text, snr))

    def tx(self, slot):
        self.now.return_value = slot * 15 + 0.05
        self.auto.prepare()
        p = self.auto.next()
        self.assertIsNotNone(p)
        self.auto.transmitted(p, True)
        return p

    def test_direct_non_activator_caller_gets_standard_exchange(self):
        self.rx(101, "K1ABC W1AW FN31")
        self.assertEqual(self.tx(102)[2], "W1AW K1ABC -12")
        self.assertFalse(self.seq.allow_unprompted_report)
        self.rx(103, "K1ABC W1AW -10")
        self.assertEqual(self.tx(104)[2], "W1AW K1ABC R-12")
        self.rx(105, "K1ABC W1AW RR73")
        self.assertEqual(self.tx(106)[2], "W1AW K1ABC 73")
        self.assertEqual(len(self.saved), 1)
        self.assertTrue(self.auto.active)
        self.assertEqual(self.seq.stage, "monitor")
        self.assertFalse(
            any(
                e == "tx_scheduled" and kw["text"].startswith("CQ ")
                for e, kw in self.events
            )
        )

    def test_ordinary_cqs_never_start_unsolicited_hunt_calls(self):
        for slot in range(101, 121, 2):
            self.rx(slot, "CQ W1AW FN31", 20)
            self.auto.prepare()
            self.assertEqual(self.seq.stage, "monitor")
            self.assertIsNone(self.auto.next())
        self.assertTrue(self.auto.active)

    def test_non_activator_direct_caller_queues_during_exchange(self):
        self.setUp_exchange()
        self.rx(103, "K1ABC W2XYZ FN32")
        self.assertIn("W2XYZ", self.auto.queue)
        self.rx(103, "K1ABC W1AW RR73")
        self.tx(104)
        self.assertEqual(self.seq.stage, "monitor")
        self.now.return_value = 106 * 15 + 0.05
        self.auto.prepare()
        self.assertEqual(self.seq.partner, "W2XYZ")
        self.assertNotIn("W2XYZ", self.auto.queue)

    def test_worked_direct_caller_is_not_hidden_from_hunt(self):
        self.auto.worked = lambda _: True
        self.rx(101, "K1ABC W1AW FN31")
        self.auto.prepare()
        self.assertEqual(self.seq.partner, "W1AW")

    def test_tagged_activator_has_priority_over_ordinary_cq(self):
        self.rx(101, "CQ W1AW FN31", 10)
        self.rx(101, "CQ POTA W2XYZ FN32", -20)
        self.auto.prepare()
        self.assertEqual(self.seq.partner, "W2XYZ")
        self.assertEqual(self.seq.stage, "rreport")

    def test_worked_activator_does_not_trigger_ordinary_cq_fallback(self):
        self.auto.worked = lambda call: call == "W2XYZ"
        self.rx(101, "CQ POTA W2XYZ FN32")
        self.rx(101, "CQ W1AW FN31")
        self.auto.prepare()
        self.assertEqual(self.seq.partner, "")
        self.assertEqual(self.seq.stage, "monitor")
        self.assertIsNone(self.auto.next())

    def test_activation_starts_direct_rreport_at_opposite_period(self):
        for tag in ("POTA", "SOTA"):
            with self.subTest(tag=tag):
                self.auto.start(7074000, mode="pota")
                self.rx(101, f"CQ {tag} W1AW FN31")
                self.auto.prepare()
                self.assertEqual(self.seq.message, "W1AW K1ABC R-12")
                self.assertEqual(self.seq.hz, 1650)
                self.assertEqual(self.seq.parity, 0)
                self.assertIsNone(self.seq.received)
                self.assertFalse(any(e == "tx_scheduled" for e, _ in self.events))

    def test_three_unanswered_sends_rest_then_monitor_without_own_cq(self):
        self.rx(101, "CQ POTA W1AW FN31")
        for slot in (102, 104, 106):
            self.tx(slot)
        self.now.return_value = 108 * 15 + 0.05
        self.auto.prepare()
        self.assertEqual(self.seq.stage, "monitor")
        self.assertTrue(self.auto.active)
        self.assertIsNone(self.auto.next())
        self.rx(108, "CQ SOTA W2XYZ FN32")
        self.assertFalse(self.auto.prepare())
        self.now.return_value = 110 * 15 + 0.05
        self.assertTrue(self.auto.prepare())
        self.assertEqual(self.seq.partner, "W2XYZ")
        self.assertFalse(
            any(
                e == "tx_scheduled" and kw["text"].startswith("CQ ")
                for e, kw in self.events
            )
        )

    def test_direct_ack_sends_73_then_logs_without_inventing_report(self):
        from ft8log import adif

        for ack in ("RR73", "RRR"):
            with self.subTest(ack=ack):
                self.setUp_exchange()
                self.rx(103, f"K1ABC W1AW {ack}")
                self.assertEqual(self.seq.stage, "73")
                self.assertIsNone(self.seq.received)
                self.assertFalse(self.saved)
                self.assertEqual(self.tx(104)[2], "W1AW K1ABC 73")
                self.assertEqual(len(self.saved), 1)
                self.assertIsNone(self.saved[0]["received"])
                self.assertNotIn("RST_RCVD", adif(self.saved[0]))
                from version import VERSION

                self.assertEqual(self.saved[0]["comment"], f"ICOMzero {VERSION}")
                self.assertEqual(self.seq.stage, "monitor")

    def setUp_exchange(self):
        self.now.return_value = 1500.0
        self.saved.clear()
        self.seq.completed_contacts.clear()
        self.auto.start(7074000, mode="pota")
        self.rx(101, "CQ POTA W1AW FN31")
        self.tx(102)

    def test_abbreviated_qso_is_durable_and_queued_for_both_log_services(self):
        import json
        import os
        import tempfile
        from ft8log import Logbook, save_settings

        self.setUp_exchange()
        self.rx(103, "K1ABC W1AW RR73")
        self.tx(104)
        qso = self.saved[0]
        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ, {"XDG_CONFIG_HOME": root}
        ):
            save_settings(
                {**self.seq.settings, "wavelog_enabled": True, "qrz_enabled": True}
            )
            with patch("ft8log.threading.Thread"):
                book = Logbook()
                try:
                    self.assertTrue(book.add(qso))
                    self.assertFalse(book.add(qso))
                    with book.db() as db:
                        payload, text = db.execute(
                            "SELECT payload,adif FROM qsos"
                        ).fetchone()
                        states = dict(
                            db.execute("SELECT service,state FROM deliveries")
                        )
                    self.assertIsNone(json.loads(payload)["received"])
                    self.assertNotIn("RST_RCVD", text)
                    self.assertEqual(states, {"wavelog": "pending", "qrz": "pending"})
                finally:
                    book.close()

    def test_ack_for_another_station_does_not_complete(self):
        self.setUp_exchange()
        self.rx(103, "W2XYZ W1AW RR73")
        self.assertEqual(self.seq.stage, "rreport")
        self.assertFalse(self.saved)

    def test_failed_final_73_does_not_log(self):
        self.setUp_exchange()
        self.rx(103, "K1ABC W1AW RR73")
        self.now.return_value = 104 * 15 + 0.05
        pending = self.auto.next()
        self.auto.transmitted(pending, False, "test failure")
        self.assertFalse(self.saved)
        self.assertFalse(self.auto.active)

    def test_repeat_rr73_after_completed_hunt_gets_73_without_second_log(self):
        self.setUp_exchange()
        self.rx(103, "K1ABC W1AW RR73")
        self.tx(104)
        self.rx(105, "K1ABC W1AW RR73")
        self.assertTrue(self.seq.prepare_ack())
        self.assertEqual(self.tx(106)[2], "W1AW K1ABC 73")
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.seq.stage, "monitor")

    def test_actual_report_and_ack_complete_contact_then_monitor(self):
        self.rx(101, "CQ POTA W1AW FN31")
        self.tx(102)
        self.rx(103, "K1ABC W1AW -10")
        self.tx(104)
        self.rx(105, "K1ABC W1AW RRR")
        self.assertEqual(self.seq.stage, "73")
        self.tx(106)
        self.assertEqual(len(self.saved), 1)
        self.assertEqual((self.saved[0]["sent"], self.saved[0]["received"]), (-12, -10))
        self.assertEqual(self.seq.stage, "monitor")
        self.assertTrue(self.auto.active)

    def test_successful_qso_keeps_hunting_and_answers_next_activator(self):
        self.setUp_exchange()
        self.rx(103, "K1ABC W1AW RR73")
        self.tx(104)
        self.assertTrue(self.auto.active)
        self.assertTrue(self.seq.enabled)
        self.assertEqual(self.seq.stage, "monitor")
        self.rx(105, "CQ POTA W2XYZ FN32")
        self.assertEqual(self.tx(106)[2], "W2XYZ K1ABC R-12")
        self.rx(107, "K1ABC W2XYZ RR73")
        self.tx(108)
        self.assertEqual(len(self.saved), 2)
        self.assertTrue(self.auto.active)
        self.assertEqual(self.seq.stage, "monitor")

    def test_fault_stops_monitoring_permanently_until_explicit_start(self):
        self.seq.stop("SWR telemetry lost — TX stopped")
        self.auto.synchronize()
        self.assertFalse(self.auto.active)
        self.rx(101, "CQ POTA W1AW FN31")
        self.assertIsNone(self.auto.next(1530.05))


class AutoPolicy(unittest.TestCase):
    def test_two_own_cqs_then_five_distinct_targets_twice_each(self):
        now = [1500.0]
        events = []
        seq = Sequencer(
            {**DEFAULTS, "callsign": "K1ABC", "grid": "FN42AB"}, lambda q: None
        )
        auto = AutoCQ(seq, lambda e, **kw: events.append((e, kw)))
        with patch("time.time", side_effect=lambda: now[0]):
            auto.start(7074000)
            p = auto.next(1500.05)
            auto.transmitted(p, True)
            calls = ["W1AAA", "W2BBB", "W3CCC", "W4DDD", "W5EEE"]
            for slot in range(101, 125):
                now[0] = slot * 15 + 0.05
                if slot % 2:
                    for i, call in enumerate(calls):
                        auto.receive(
                            Message(slot, 1000 + i * 200, f"CQ {call} FN31", 10 - i)
                        )
                else:
                    auto.prepare()
                    p = auto.next()
                    if p:
                        auto.transmitted(p, True)
            now[0] = 126 * 15 + 0.05
            auto.prepare()
            self.assertFalse(auto.active)
        texts = [kw["text"] for e, kw in events if e == "tx_scheduled"]
        self.assertEqual(sum(t.startswith("CQ ") for t in texts), 2)
        self.assertEqual(len(texts), 12)
        for call in calls:
            self.assertEqual(sum(t.startswith(call + " ") for t in texts), 2)


class PotaCQTests(unittest.TestCase):
    def setUp(self):
        self.clock = patch("time.time", return_value=1500.0)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.saved, self.events = [], []
        self.seq = Sequencer(
            {**DEFAULTS, "callsign": "K1ABC", "grid": "FN42AB"}, self.saved.append
        )
        self.auto = AutoCQ(self.seq, lambda e, **kw: self.events.append((e, kw)))
        self.auto.start(7074000, mode="pota_cq")

    def rx(self, slot, text):
        self.now.return_value = (slot + 1) * 15 - 0.4
        self.auto.receive(Message(slot, 1650, text, -12))

    def tx(self, slot):
        self.now.return_value = slot * 15 + 0.05
        self.auto.prepare()
        pending = self.auto.next()
        self.assertIsNotNone(pending)
        self.auto.transmitted(pending, True)
        return pending

    def test_keeps_calling_tagged_cq_without_hunting_other_cqs(self):
        for slot in (100, 102, 104, 106):
            self.assertEqual(self.tx(slot)[2], "CQ POTA K1ABC FN42")
            self.rx(slot + 1, "CQ POTA W1AW FN31")
            self.rx(slot + 1, "CQ W2XYZ FN32")
        self.assertTrue(self.auto.active)
        self.assertFalse(self.auto.cqs)
        self.assertFalse(any(e == "target_selected" for e, _ in self.events))
        self.auto.stop("manual stop")
        self.assertIsNone(self.auto.next(1620.05))

    def test_caller_completes_and_next_queued_caller_is_answered(self):
        self.tx(100)
        self.rx(101, "K1ABC W1AW FN31")
        self.rx(101, "K1ABC W2XYZ FN32")
        self.assertIn("W2XYZ", self.auto.queue)
        self.assertEqual(self.tx(102)[2], "W1AW K1ABC -12")
        self.rx(103, "K1ABC W1AW R-10")
        self.assertEqual(self.tx(104)[2], "W1AW K1ABC RR73")
        self.assertEqual(len(self.saved), 1)
        self.rx(105, "K1ABC W1AW RR73")
        self.assertTrue(self.seq.prepare_ack())
        self.assertEqual(self.tx(106)[2], "W1AW K1ABC 73")
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.seq.partner, "W2XYZ")

    def test_contact_timeout_returns_to_tagged_cq(self):
        self.tx(100)
        self.rx(101, "K1ABC W1AW FN31")
        for slot in (102, 104, 106, 108):
            self.tx(slot)
        self.assertEqual(self.tx(110)[2], "CQ POTA K1ABC FN42")
        self.assertTrue(self.auto.active)

    def test_worked_station_addressing_us_is_still_answered(self):
        self.auto.worked = lambda call: True
        self.tx(100)
        self.rx(101, "K1ABC W1AW FN31")
        self.assertEqual(self.seq.partner, "W1AW")
        self.assertEqual(self.seq.stage, "report")

    def test_successful_contact_resumes_pota_cq_and_repeated_ack_is_deduped(self):
        self.tx(100)
        self.rx(101, "K1ABC W1AW FN31")
        self.tx(102)
        self.rx(103, "K1ABC W1AW R-10")
        self.tx(104)
        self.rx(105, "K1ABC W1AW RR73")
        self.tx(106)
        self.assertEqual(self.seq.message, "CQ POTA K1ABC FN42")
        self.rx(107, "K1ABC W1AW RR73")
        self.assertTrue(self.seq.prepare_ack())
        self.assertEqual(self.tx(108)[2], "W1AW K1ABC 73")
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.seq.message, "CQ POTA K1ABC FN42")


class LateHuntAcknowledgments(unittest.TestCase):
    setUp = HuntTests.setUp
    rx = HuntTests.rx
    tx = HuntTests.tx

    # Reproduce an activator replying after we timed out and called a new peer.
    def pending_late(self):
        self.rx(101, "CQ POTA W1AW FN31")
        for slot in (102, 104, 106):
            self.tx(slot)
        self.now.return_value = 108 * 15 + 0.05
        self.auto.prepare()
        self.assertIn("W1AW", self.seq.late_contacts)
        self.rx(109, "CQ POTA W2XYZ FN32")
        self.tx(110)
        self.assertEqual(self.seq.partner, "W2XYZ")

    def test_late_rr73_finishes_old_contact_and_resumes_new_peer(self):
        self.pending_late()
        prior = (
            self.seq.partner,
            self.seq.message,
            self.seq.sent,
            self.seq.received,
            self.seq.start,
            self.auto.contact_count,
        )
        self.seq.settings["tx_hz"] = "1790"
        self.seq.hz = 1790
        self.rx(111, "K1ABC W1AW RR73")
        self.assertTrue(self.seq.prepare_ack())
        self.assertEqual(self.seq.hz, 1790)
        self.assertEqual(self.tx(112)[2], "W1AW K1ABC 73")
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.saved[0]["call"], "W1AW")
        self.assertEqual(self.saved[0]["start"], 102 * 15 + 0.5)
        self.assertIsNone(self.saved[0]["received"])
        self.assertEqual(
            (
                self.seq.partner,
                self.seq.message,
                self.seq.sent,
                self.seq.received,
                self.seq.start,
                self.auto.contact_count,
            ),
            prior,
        )
        self.rx(113, "K1ABC W1AW RR73")
        self.assertTrue(self.seq.prepare_ack())
        self.assertEqual(self.tx(114)[2], "W1AW K1ABC 73")
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.seq.partner, "W2XYZ")
        self.rx(115, "K1ABC W2XYZ RR73")
        self.tx(116)
        self.assertEqual([q["call"] for q in self.saved], ["W1AW", "W2XYZ"])
        self.assertTrue(self.auto.active)

    def test_expired_or_unrelated_ack_does_not_interrupt_peer(self):
        self.pending_late()
        self.rx(111, "K1ABC W3ABC RR73")
        self.assertFalse(self.seq.prepare_ack())
        self.seq.late_contacts["W1AW"]["expires"] = 112 * 15
        self.rx(113, "K1ABC W1AW RR73")
        self.assertFalse(self.seq.prepare_ack())
        self.assertEqual(self.seq.partner, "W2XYZ")
        self.assertFalse(self.saved)

    def test_other_band_or_identity_cannot_recover_old_exchange(self):
        self.pending_late()
        self.seq.dial += 1000
        self.rx(111, "K1ABC W1AW RR73")
        self.assertFalse(self.seq.prepare_ack())
        self.seq.dial -= 1000
        self.seq.settings = dict(self.seq.settings, callsign="K2ABC")
        self.rx(113, "K2ABC W1AW RR73")
        self.assertFalse(self.seq.prepare_ack())
        self.assertFalse(self.saved)

    def test_failed_late_73_does_not_log_or_restart(self):
        self.pending_late()
        self.rx(111, "K1ABC W1AW RR73")
        self.seq.prepare_ack()
        self.now.return_value = 112 * 15 + 0.05
        p = self.auto.next()
        self.auto.transmitted(p, False, "TX failed")
        self.assertFalse(self.saved)
        self.assertFalse(self.auto.active)

    def test_stop_prevents_recovery_from_transmitting(self):
        self.pending_late()
        self.rx(111, "K1ABC W1AW RR73")
        self.auto.stop("operator stop")
        self.assertFalse(self.seq.prepare_ack())
        self.assertIsNone(self.auto.next(112 * 15 + 0.05))
        self.assertFalse(self.saved)

    def test_late_log_failure_stops_and_preserves_new_peer_context(self):
        self.pending_late()
        self.rx(111, "K1ABC W1AW RR73")
        self.seq.prepare_ack()
        self.now.return_value = 112 * 15 + 0.05
        p = self.auto.next()
        self.seq.complete = lambda _: (_ for _ in ()).throw(
            ValueError("test log failure")
        )
        with self.assertRaises(OSError):
            self.auto.transmitted(p, True)
        self.auto.synchronize()
        self.assertFalse(self.auto.active)
        self.assertEqual(self.seq.partner, "W2XYZ")
