from types import SimpleNamespace
import threading
import unittest
from unittest.mock import Mock, patch
from desktop_ui import Spectrum, DesktopApp, radio_plot_layout
from desktop_notifications import DesktopAlerts
from ft8 import History, Message


class RetainedExchange(unittest.TestCase):
    def test_logged_exchange_stays_but_future_cq_is_hidden(self):
        h = History()
        rows = [
            Message(1, 1500, "CQ W1AW FN31", -10),
            Message(2, 1500, "K4TTL W1AW R-10", -10),
            Message(3, 1500, "W1AW K4TTL RRR", 0, True),
        ]
        h.update(rows, "K4TTL", partner="W1AW")
        h.retain_contact("W1AW")
        future = Message(4, 1500, "CQ W1AW FN31", -10)
        h.update(rows + [future], "K4TTL", frozenset({"W1AW"}))
        self.assertEqual(h.messages, rows)
        late = Message(5, 1500, "K4TTL W1AW RR73", -10)
        h.update(rows + [future, late], "K4TTL", frozenset({"W1AW"}))
        self.assertEqual(h.messages, rows + [late])
        h.update([future], "K4TTL", frozenset({"W1AW"}))
        self.assertFalse(h.messages)
        self.assertFalse(h.retained)


class DesktopSpectrum(unittest.TestCase):
    def test_retune_reprojects_history_in_absolute_frequency(self):
        plot = Spectrum()
        bins = bytes([80] * 100)
        plot.update((1, 7000000, 7100000, bins), 7050000, 100, 40, 1)
        color = plot.image.getpixel((50, 0))
        plot.update((2, 7010000, 7110000, bytes([1] * 100)), 7060000, 100, 40, 1)
        self.assertEqual(plot.image.getpixel((40, 1)), color)
        self.assertEqual(plot.image.getpixel((99, 1)), (8, 15, 32))

    def test_cw_activation_restores_receive_audio_without_changing_volume(self):
        ui = DesktopApp.__new__(DesktopApp)
        rx = SimpleNamespace(play_audio=False, muted=True, volume=42)
        ui.sessions = SimpleNamespace(rx=rx, mode="radio")
        ui.cw_on = SimpleNamespace(get=lambda: True)
        ui.cw_tone = SimpleNamespace(get=lambda: "Auto")
        ui.muted = Mock()
        ui.cw_frame = "cw"
        ui.radio_panes = Mock()
        ui.radio_panes.panes.return_value = ("cw",)
        ui.cw_changed()
        self.assertTrue(rx.play_audio)
        self.assertFalse(rx.muted)
        self.assertEqual(rx.volume, 42)
        ui.muted.set.assert_called_once_with(False)

    def test_cw_uses_spectrum_space_for_waterfall_and_keeps_axis_margin(self):
        width, radio_height, radio_top = radio_plot_layout(1032, 400)
        _, cw_height, cw_top = radio_plot_layout(1032, 400, True)
        self.assertEqual(width, 1000)
        self.assertEqual(cw_height - radio_height, 92)
        self.assertEqual((radio_top, cw_top), (100, 8))
        self.assertEqual(radio_top + radio_height, cw_top + cw_height)

    def test_cw_scope_clips_to_band_segment_and_still_maps_absolute_frequency(self):
        plot = Spectrum()
        plot.update(
            (1, 6990000, 7090000, bytes([80] * 1000)),
            7025000,
            100,
            40,
            10,
            bounds=(7000000, 7040000),
        )
        self.assertEqual(plot.edges, (7020000, 7030000))
        plot.update(
            (2, 6990000, 7090000, bytes([80] * 1000)),
            7001000,
            100,
            40,
            10,
            bounds=(7000000, 7040000),
        )
        self.assertEqual(plot.edges, (7000000, 7010000))

    def test_enabling_cw_in_radio_opens_dedicated_tab(self):
        ui = DesktopApp.__new__(DesktopApp)
        ui.cw_on = SimpleNamespace(get=lambda: True)
        ui.current = lambda: "radio"
        ui.tabs = Mock()
        ui.frames = {"cw": object()}
        ui.cw_changed()
        ui.tabs.select.assert_called_once_with(ui.frames["cw"])

    def test_click_uses_visible_absolute_edges_and_ignores_labels_and_tx(self):
        ui = DesktopApp.__new__(DesktopApp)
        rx = SimpleNamespace(busy=lambda: True, tune=Mock(), radio_state={}, step=1000)
        ui.sessions = SimpleNamespace(rx=rx, mode="radio", switching=False)
        ui.current = lambda: "radio"
        ui.radio_canvas = Mock()
        ui.radio_canvas.winfo_width.return_value = 1032
        ui.radio_canvas.winfo_height.return_value = 400
        ui.spectrum = SimpleNamespace(edges=(7000000, 7100000))
        ui.safe = lambda fn: fn()
        ui.click_spectrum(SimpleNamespace(x=516, y=180))
        rx.tune.assert_called_once_with(7050000)
        for step in (100, 500, 1000):
            rx.step = step
            ui.click_spectrum(SimpleNamespace(x=523, y=180))
            expected = {100: 7050800, 500: 7051000, 1000: 7051000}[step]
            rx.tune.assert_called_with(expected)
        rx.tune.reset_mock()
        ui.click_spectrum(SimpleNamespace(x=516, y=399))
        rx.radio_state["ptt"] = True
        ui.click_spectrum(SimpleNamespace(x=516, y=180))
        rx.tune.assert_not_called()


class DesktopNotificationTests(unittest.TestCase):
    def test_update_status_is_visible_without_switching_or_stopping_radio(self):
        ui = DesktopApp.__new__(DesktopApp)
        ui.app = {"VERSION": "0.20.4"}
        ui.version_button = Mock()
        ui.update = SimpleNamespace(
            state="available", updater=SimpleNamespace(release=("0.20.5",))
        )
        ui.sessions = Mock()
        ui.tabs, ui.settings_tabs = Mock(), Mock()
        ui.frames = {"settings": object()}
        ui.refresh_update_status()
        self.assertIn("0.20.5", ui.version_button.configure.call_args.kwargs["text"])
        ui.tabs.select.assert_not_called()
        ui.sessions.stop_tx.assert_not_called()
        ui.show_updates()
        ui.tabs.select.assert_called_once_with(ui.frames["settings"])
        ui.settings_tabs.select.assert_called_once_with(2)
        ui.sessions.stop_tx.assert_not_called()
        ui.update.state = "offline"
        ui.refresh_update_status()
        self.assertIn(
            "unavailable", ui.version_button.configure.call_args.kwargs["text"]
        )

    def test_notifications_run_off_thread_and_deduplicate_errors(self):
        called = threading.Event()

        def notify(*args, **kwargs):
            called.set()

        with patch("desktop_notifications.subprocess.run", side_effect=notify) as run:
            alerts = DesktopAlerts()
            try:
                alerts.send("ICOMzero error", "Radio disconnected", error=True)
                alerts.send("ICOMzero error", "Radio disconnected", error=True)
                self.assertTrue(called.wait(1))
            finally:
                alerts.close()
            self.assertEqual(run.call_count, 1)
            self.assertIn("--urgency=critical", run.call_args.args[0])

    def test_missing_desktop_notification_service_cannot_break_app(self):
        with patch(
            "desktop_notifications.subprocess.run", side_effect=FileNotFoundError
        ):
            alerts = DesktopAlerts()
            alerts.send("QSO logged", "W1AW")
            alerts.close()
