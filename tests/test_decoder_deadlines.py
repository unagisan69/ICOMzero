import queue
import subprocess
import threading
import unittest
from unittest.mock import Mock, patch

from ft8 import Decoder, decode
from ft8qso import waveform
from digital import protocol


class DecoderDeadlines(unittest.TestCase):
    def run_jobs(self, mode, jobs, wall, answers):
        with patch.object(threading.Thread, "start"):
            decoder = Decoder(rate=12000, mode=mode)
        decoder.activate()
        decoder.jobs = queue.Queue(maxsize=10)
        for slot, data in jobs:
            decoder.jobs.put((decoder.generation, slot, data))
        decoder.closed = Mock()
        decoder.closed.is_set.side_effect = [False] * len(jobs) + [True]
        with patch("ft8.time.time", return_value=wall), patch(
            "ft8.decode", side_effect=answers
        ) as worker:
            decoder.decode_work("unused-private-test-cache")
        return decoder, worker.call_args_list

    def test_reply_critical_capture_uses_fast_pass_and_full_capture_uses_cancellation(
        self,
    ):
        spec = protocol("FT8")
        early = bytes(round(spec.early_decode * 24000))
        full = bytes(round(spec.period * 24000))
        first = (0.5, 1500, "CQ W1AW FN31", -10)
        extra = (0.5, 1700, "CQ W2XYZ FN32", -20)
        decoder, calls = self.run_jobs(
            "FT8", [(100, early), (100, full)], 1515.02, [[first], [first, extra]]
        )
        self.assertEqual([call.kwargs["passes"] for call in calls], [1, 2])
        self.assertEqual(len(decoder.snapshot()[0]), 2)
        self.assertEqual(decoder.last_decoded_slot, 100)
        self.assertLessEqual(calls[1].kwargs["timeout"], 12)

    def test_ft4_background_timeout_preserves_early_readiness_and_messages(self):
        spec = protocol("FT4")
        early = bytes(round(spec.early_decode * 24000))
        full = bytes(round(spec.period * 24000))
        first = (0.5, 1500, "CQ W1AW FN31", -10)
        decoder, calls = self.run_jobs(
            "FT4",
            [(200, early), (200, full)],
            1507.55,
            [[first], subprocess.TimeoutExpired("decoder", 5.65)],
        )
        self.assertAlmostEqual(calls[1].kwargs["timeout"], 5.65)
        self.assertEqual(decoder.last_decoded_slot, 200)
        self.assertEqual([row.text for row in decoder.snapshot()[0]], ["CQ W1AW FN31"])
        self.assertEqual(decoder.decode_timeouts, 1)

    def test_expired_full_capture_cannot_delay_the_next_early_capture(self):
        spec = protocol("FT4")
        early = bytes(round(spec.early_decode * 24000))
        full = bytes(round(spec.period * 24000))
        decoder, calls = self.run_jobs("FT4", [(200, full), (201, early)], 1513.5, [[]])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].kwargs["passes"], 1)
        self.assertEqual(decoder.deadline_skips, 1)
        self.assertEqual(decoder.last_decoded_slot, 201)

    def test_early_capture_contains_a_complete_signal_with_positive_dt_and_rx_delay(
        self,
    ):
        for mode in ("FT8", "FT4"):
            spec = protocol(mode)
            pcm = waveform("CQ K1ABC FN42", 1500, 12000, 20, mode)
            offset = round(0.9 * 24000)  # 0.5s nominal + 0.25s DT + 0.15s RX latency
            size = round(spec.early_decode * 24000)
            self.assertLessEqual(offset + len(pcm), size)
            capture = bytes(offset) + pcm + bytes(size - offset - len(pcm))
            self.assertIn(
                "CQ K1ABC FN42",
                {row[2] for row in decode(capture, mode=mode, passes=1)},
            )
