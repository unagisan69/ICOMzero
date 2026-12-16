"""Manual highlighted calls start CQ responses and preserve exchange stages."""

import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from desktop_ui import DesktopApp
from digital import protocol
from ft8 import Message
from ft8log import DEFAULTS
from ft8qso import Sequencer
from ft8station import Station
from models import DEFAULT_PROFILE

SETTINGS = {**DEFAULTS, "callsign": "K1ABC", "grid": "FN42AB", "hide_worked": True}


class CallSelected(unittest.TestCase):
    def test_cq_response_uses_own_grid_opposite_slot_and_selected_audio(self):
        for mode in ("FT8", "FT4"):
            spec = protocol(mode)
            slot = 99
            for text in ("CQ W1AW FN31", "CQ POTA W1AW FN31", "CQ DX W1AW FN31"):
                with self.subTest(mode=mode, text=text), patch(
                    "time.time", return_value=(slot + 1) * spec.period + 0.1
                ):
                    seq = Sequencer({**SETTINGS, "digital_mode": mode}, Mock())
                    seq.reply(Message(slot, 1734, text, -10), spec.bands[0][1])
                    self.assertEqual(seq.message, "W1AW K1ABC FN42")
                    self.assertEqual(seq.stage, "grid")
                    self.assertEqual(seq.hz, 1734)
                    self.assertEqual(seq.parity, 1 - slot % 2)

    def test_desktop_sends_selection_and_follows_newest(self):
        app = DesktopApp.__new__(DesktopApp)
        selected = Message(99, 1734, "CQ W1AW FN31", -10)
        app.selected_decode = Mock(return_value=selected)
        app.sessions = SimpleNamespace(action=Mock(), station=None)
        app.follow_decodes = Mock()
        app.ft8_action("call_selected")
        app.sessions.action.assert_called_once_with("call_selected", selected)
        app.follow_decodes.assert_called_once()
        app.selected_decode.return_value = None
        with self.assertRaisesRegex(ValueError, "Select a received"):
            app.ft8_action("call_selected")

    def test_controller_manual_choice_ignores_worked_filter_without_keying(self):
        cq = Message(99, 1734, "CQ W1AW FN31", -10)
        rx = Mock(frequency=7074000)
        rx.stop = threading.Event()
        rx.busy.return_value = True
        rx.radio_state = {"profile": DEFAULT_PROFILE, "ptt": False, "tx_ready": False}
        decoder = Mock(rate=12000)
        decoder.snapshot.return_value = ([cq], "", 0)
        decoder.last_decoded_slot = 99
        with patch("ft8station.load_settings", return_value=SETTINGS), patch(
            "ft8station.clock_health", return_value=(True, "Synced")
        ), patch("time.time", return_value=1500.1):
            station = Station(rx, decoder, Mock())
            try:
                station.previously_worked = Mock(return_value=True)
                station.action("call_selected", cq, 7074000)
                until = time.monotonic() + 1
                while station.sequence.stage != "grid" and time.monotonic() < until:
                    time.sleep(0.01)
                self.assertEqual(station.sequence.message, "W1AW K1ABC FN42")
                station.previously_worked.assert_not_called()
                rx.queue_tx.assert_not_called()  # readiness remains unconfirmed
            finally:
                station.close()
