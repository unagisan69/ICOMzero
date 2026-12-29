import threading
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np

from desktop_session import Sessions
from desktop_ui import DesktopApp, Spectrum
from desktop_waterfall import AudioSpectrum, offset_at
from digital import protocol
from ft8 import Message
from ft8log import DEFAULTS
from ft8station import Station
from ft8tx import Job
from models import DEFAULT_PROFILE


class DigitalDesktop(unittest.TestCase):
    def test_audio_and_marker_share_scale(self):
        for rate in (12000, 48000):
            decoder = Mock()
            audio = AudioSpectrum(rate, decoder)
            samples = 6000 * np.sin(2 * np.pi * 1125 * np.arange(rate // 4) / rate)
            block = samples.astype("<i2").tobytes()
            audio.feed(block)
            decoder.assert_called_once_with(block)
            plot = Spectrum()
            self.assertTrue(plot.update(audio.scope(), None, 801, 44, 1))
            self.assertAlmostEqual(
                offset_at(int(np.argmax(plot.levels)), 801), 1125, delta=6
            )
            self.assertIsNone(audio.scope())
        self.assertIsNone(offset_at(0, 801))
        self.assertIsNone(offset_at(800, 801))
        self.assertEqual(offset_at(400, 801), 1500)

    def start(self, mode, text="CQ W1AW FN31", slot=99):
        spec = protocol(mode)
        dial = dict(spec.bands)["40m"]
        rx = Mock(frequency=dial)
        rx.stop = threading.Event()
        rx.busy.return_value = True
        rx.radio_state = {"profile": DEFAULT_PROFILE, "ptt": False, "tx_ready": True}
        rx.queue_tx.side_effect = lambda *a, **k: Job(*a, **k)
        decoder = Mock(rate=12000, protocol=spec)
        selected = Message(slot, 1342, text, -9)
        decoder.snapshot.return_value = ([selected], "", 0)
        decoder.last_decoded_slot = slot
        settings = dict(DEFAULTS, callsign="K1ABC", grid="FN42", hide_worked=True)
        for stub in (
            patch("ft8station.clock_health", return_value=(True, "Synced")),
            patch("ft8station.load_settings", return_value=settings),
            patch("time.time", return_value=100 * spec.period + 0.02),
        ):
            stub.start()
            self.addCleanup(stub.stop)
        s = Sessions({"Receiver": Mock()}, Mock())
        s.configured = s.ready = True
        s.dial = dial
        s.rx = rx
        s.station = Station(rx, decoder, s.book)
        self.addCleanup(s.station.close)
        ui = DesktopApp.__new__(DesktopApp)
        ui.sessions = s
        ui.pending_selection = None
        ui.selected_decode = Mock(return_value=selected)
        ui.follow_decodes = Mock()
        ui.notify = Mock()
        return ui

    def wait_for(self, check):
        until = time.monotonic() + 2
        while not check() and time.monotonic() < until:
            time.sleep(0.01)
        self.assertTrue(check())

    def check_call(self, mode, hz=None):
        ui = self.start(mode)
        s = ui.sessions
        if hz:
            self.assertTrue(s.station.select_offset(hz))
        ui.ft8_action("call_selected")
        ui.follow_decodes.assert_not_called()
        self.wait_for(lambda: s.station.tx_job is not None)
        ui.check_selection()
        ui.follow_decodes.assert_called_once()
        job = s.station.tx_job
        self.assertEqual(job.message, "W1AW K1ABC FN42")
        self.assertEqual(
            job.start, 100 * protocol(mode).period + protocol(mode).tx_offset
        )
        self.assertEqual(job.dial, s.dial)
        pcm = np.frombuffer(job.pcm, dtype="<i2")
        tone = np.argmax(np.abs(np.fft.rfft(pcm))) * 12000 / len(pcm)
        self.assertTrue((hz or 1342) - 5 <= tone <= (hz or 1342) + 100, tone)
        self.assertFalse(s.station.select_offset(1900))
        self.assertEqual(s.station.sequence.hz, hz or 1342)

    def test_call_selected_ft8_with_waterfall(self):
        self.check_call("FT8", 1775)

    def test_call_selected_ft4_with_waterfall(self):
        self.check_call("FT4", 1920)

    def test_call_selected_ft4_auto(self):
        self.check_call("FT4")

    def test_call_selected_addressed_report_continues_exchange(self):
        ui = self.start("FT8", "K1ABC W1AW -07")
        ui.ft8_action("call_selected")
        self.wait_for(lambda: ui.sessions.station.tx_job is not None)
        self.assertRegex(ui.sessions.station.tx_job.message, r"^W1AW K1ABC R-09$")

    def test_unrelated_decode_cannot_key(self):
        ui = self.start("FT4", "N0ABC W1AW -07")
        ui.ft8_action("call_selected")
        self.wait_for(lambda: ui.sessions.station.selection_result)
        ui.check_selection()
        ui.notify.assert_called_with("Decode is not addressed to you", error=True)
        ui.follow_decodes.assert_not_called()
        ui.sessions.rx.queue_tx.assert_not_called()

    def test_tuner_rejection_never_drops_selection(self):
        ui = self.start("FT8")
        ui.sessions.station.tuning = True
        with self.assertRaisesRegex(ValueError, "automatic tuning"):
            ui.ft8_action("call_selected")
        ui.follow_decodes.assert_not_called()
        ui.sessions.rx.queue_tx.assert_not_called()

    def test_rejected_selection_keeps_highlight_and_reports_reason(self):
        ui = self.start("FT8", slot=80)
        ui.ft8_action("call_selected")
        self.wait_for(lambda: ui.sessions.station.selection_result)
        ui.check_selection()
        ui.notify.assert_called_with("Choose a recent decode", error=True)
        ui.follow_decodes.assert_not_called()
        ui.sessions.rx.queue_tx.assert_not_called()

    def test_selector_does_not_key_or_interrupt(self):
        ui = self.start("FT8")
        s = ui.sessions
        self.assertTrue(s.station.select_offset(900))
        self.wait_for(lambda: s.station.sequence.hz == 900)
        self.assertTrue(s.station.select_offset("Auto"))
        self.wait_for(lambda: s.station.sequence.hz == 1500)
        for flag in ("ptt", "ptt_pending", "tx_fault"):
            s.rx.radio_state[flag] = True
            self.assertFalse(s.station.select_offset(1100))
            s.rx.radio_state[flag] = False
        s.rx.queue_tx.assert_not_called()
        s.rx.stop_tx.assert_not_called()
