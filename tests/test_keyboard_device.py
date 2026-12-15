import unittest
from unittest.mock import Mock, call, patch
from runtime import KEYBOARD_PATHS, open_keyboard


class KeyboardDevice(unittest.TestCase):
    def test_shared_keyboard_preferred_without_opening_grabbed_physical_node(self):
        shared = Mock()
        with patch("builtins.open", return_value=shared) as opener:
            self.assertIs(open_keyboard(), shared)
        opener.assert_called_once_with(KEYBOARD_PATHS[0], "rb", buffering=0)

    def test_missing_or_inaccessible_shared_keyboard_falls_back(self):
        for error in (FileNotFoundError(), PermissionError(), OSError("unavailable")):
            with self.subTest(error=type(error).__name__):
                legacy = Mock()
                with patch("builtins.open", side_effect=[error, legacy]) as opener:
                    self.assertIs(open_keyboard(), legacy)
                self.assertEqual(
                    opener.call_args_list,
                    [call(p, "rb", buffering=0) for p in KEYBOARD_PATHS],
                )

    def test_both_unavailable_produce_clear_error(self):
        with patch(
            "builtins.open", side_effect=FileNotFoundError()
        ), self.assertRaisesRegex(OSError, "Unable to open Cardputer keyboard"):
            open_keyboard()
