from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from PIL import ImageDraw, ImageFont

from desktop_ui import DesktopApp
from log_ui import log_frame


def contact(call="JA1ABC", key="fixture"):
    return dict(
        id=key,
        number=999,
        call=call,
        own_call="K4TTL",
        start=1700000000,
        band="20m",
        mode="FT8",
        dial=14074000,
        sent=-12,
        received=-10,
    )


class LogPresentation(unittest.TestCase):
    def test_desktop_positions_restart_at_one_and_continue_across_pages(self):
        for offset in (0, 100):
            with self.subTest(offset=offset):
                ui = DesktopApp.__new__(DesktopApp)
                ui.book = Mock()
                rows = [
                    contact(),
                    contact("EA8/K4TTL", "portable"),
                    contact("0QQQQ", "unknown"),
                ]
                ui.book.page.return_value = (rows, 203)
                ui.log_offset = offset
                ui.search = Mock()
                ui.search.get.return_value = ""
                ui.log_tree = Mock()
                ui.log_tree.selection.return_value = ()
                ui.log_tree.get_children.return_value = ()
                ui.log_count = Mock()
                ui.refresh_log(force=True)
                values = [
                    call.kwargs["values"] for call in ui.log_tree.insert.call_args_list
                ]
                self.assertEqual(
                    [v[0] for v in values], [offset + 1, offset + 2, offset + 3]
                )
                self.assertEqual(
                    [v[3] for v in values], ["Japan", "Canary Islands", "Unknown"]
                )
                self.assertEqual(rows[0]["number"], 999)
                ui.book.add.assert_not_called()

    def test_compact_country_column_and_newest_first_position(self):
        display = SimpleNamespace(
            fonts={
                name: ImageFont.truetype(
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size
                )
                for name, size in (("title", 22), ("small", 12))
            }
        )
        seen = []
        original = ImageDraw.ImageDraw.text

        def record(draw, xy, text, *args, **kwargs):
            seen.append(str(text))
            return original(draw, xy, text, *args, **kwargs)

        with patch.object(ImageDraw.ImageDraw, "text", record):
            image = log_frame(display, [contact()], 203, selected=100, offset=100)
        self.assertEqual(image.size, (320, 170))
        self.assertIn("#101 JA1ABC", seen)
        self.assertIn("Country", seen)
        self.assertIn("Japan", seen)
        self.assertFalse(any("#999" in value for value in seen))
