import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from desktop_ui import DesktopApp
from desktop_workspace import heading, station_grid
from ft8 import Message
from propagation import locator


class DigitalWorkspace(unittest.TestCase):
    def test_bearing_uses_grid_centers_and_rejects_missing_home(self):
        self.assertEqual(heading(locator("FN42AB"), locator("EM79")), 260)
        self.assertIsNone(heading(None, locator("EM79")))
        self.assertIsNone(heading(locator("EM79"), locator("EM79")))

    def test_rr73_is_not_a_grid(self):
        message = Message(10, 1300, "K1ABC W8LR RR73", -9)
        earlier = Message(8, 1300, "CQ POTA W8LR EM79", -4)
        self.assertEqual(station_grid(message, [message]), "")
        self.assertEqual(station_grid(message, [earlier, message]), "EM79")

    def test_filters_preserve_original_objects_and_exclude_local_tx(self):
        ui = DesktopApp.__new__(DesktopApp)
        ui.operator = {"callsign": "K1ABC"}
        ui.query = Mock()
        ui.query.get.return_value = ""
        rows = [
            Message(10, 1300, "K1ABC W8LR R-18", -9),
            Message(11, 1295, "CQ K1ABC FN42", 0, True),
            Message(12, 1500, "CQ POTA W8LR EM79", -4),
        ]
        ui.scope_filter = "To me"
        self.assertEqual(ui.filtered_rows(rows), rows[:1])
        ui.scope_filter = "CQ"
        self.assertEqual(ui.filtered_rows(rows), rows[2:])
        ui.scope_filter = "All"
        ui.query.get.return_value = "pota"
        self.assertIs(ui.filtered_rows(rows)[0], rows[-1])

    def test_offset_steps_do_not_change_frequency_when_locked(self):
        ui = DesktopApp.__new__(DesktopApp)
        station = Mock(offset_locked=True)
        rx = Mock(native=True, sending=True)
        ui.sessions = SimpleNamespace(
            ready=True, switching=True, station=station, rx=rx
        )
        ui.step_offset(10)
        station.select_offset.assert_not_called()
        rx.set_offset.assert_not_called()
        ui.sessions.switching = False
        if ui.remote:
            ui.step_offset(-10)
            rx.set_offset.assert_not_called()
        else:
            ui.step_offset(-10)
            station.select_offset.assert_not_called()

    def test_arrival_scrolls_without_retargeting_call(self):
        ui = DesktopApp.__new__(DesktopApp)
        tree = ui.decode_tree = Mock()
        tree.selection.return_value = ("a",)
        ui.decode_rows = {"a": object(), "b": object()}
        new = {**ui.decode_rows, "c": object()}
        ui.finish_decode_update(list(new), new, ("a",), 0.2)
        tree.see.assert_called_once_with("c")
        tree.yview_moveto.assert_called_once_with(1.0)
        tree.selection_set.assert_not_called()
        tree.selection_remove.assert_not_called()
        tree.reset_mock()
        ui.finish_decode_update(list(new), new, ("a",), 0.3)
        tree.see.assert_not_called()
        tree.yview_moveto.assert_called_once_with(0.3)

    def test_station_follows_active_partner_and_restores_selection(self):
        ui = DesktopApp.__new__(DesktopApp)
        selected = Message(1, 1500, "CQ W1AW FN31", -5)
        active = Message(2, 1400, "K1ABC W8LR R-10", -4)
        ui.selected_decode = Mock(return_value=selected)
        ui.sessions = SimpleNamespace(
            station=SimpleNamespace(current_partner="W8LR"),
            history=SimpleNamespace(messages=[selected, active]),
        )
        self.assertEqual(ui.station_target(), (active, "W8LR"))
        ui.sessions.station.current_partner = "N0VTY"
        self.assertEqual(ui.station_target(), (None, "N0VTY"))
        ui.sessions.station.current_partner = ""
        self.assertEqual(ui.station_target(), (selected, ""))
