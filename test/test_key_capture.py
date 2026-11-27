import unittest
from unittest.mock import patch

from black_adders.key_capture import _ChordCapture, _key_name


class KeyCaptureTests(unittest.TestCase):
    def test_plain_key_and_multiple_modifiers_have_stable_order(self):
        capture = _ChordCapture(single=False)
        capture.press("F", 70, 0, "win32")
        self.assertTrue(capture.release("F", 70))
        self.assertEqual(capture.keys, ("F",))

        capture.reset()
        capture.press("Shift", 16, 0, "win32")
        capture.press("Ctrl", 17, 1, "win32")
        capture.press("F", 70, 5, "win32")
        capture.press("F", 70, 5, "win32")  # Native auto-repeat is still one physical key.
        self.assertFalse(capture.release("F", 70))
        self.assertFalse(capture.release("Shift", 16))
        self.assertTrue(capture.release("Ctrl", 17))
        self.assertEqual(capture.keys, ("Ctrl", "Shift", "F"))

    def test_already_held_modifier_and_right_shift_release(self):
        capture = _ChordCapture(single=False)
        capture.press("RightShift", 16, 0, "win32")
        capture.press("F", 70, 5, "win32")
        self.assertFalse(capture.release("F", 70))
        self.assertTrue(capture.release("Shift", 16))
        self.assertEqual(capture.keys, ("Ctrl", "RightShift", "F"))

    def test_single_capture_accepts_each_normal_key_including_escape_and_enter(self):
        for keysym, canonical in (("Escape", "Esc"), ("Return", "Enter"), ("Control_R", "RightCtrl")):
            with self.subTest(keysym=keysym):
                capture = _ChordCapture(single=True)
                key = _key_name(keysym, 0, 0, "x11")
                capture.press(key, 0, 4, "x11")
                self.assertTrue(capture.release(key, 0))
                self.assertEqual(capture.keys, (canonical,))

    def test_platform_mappings_preserve_physical_keys_and_distinguish_keypad(self):
        self.assertEqual(_key_name("z", 29, 0, "x11"), "Y")
        self.assertEqual(_key_name("KP_Left", 83, 0, "x11"), "Num4")
        self.assertEqual(_key_name("ISO_Level3_Shift", 108, 0, "x11"), "RightAlt")
        self.assertEqual(_key_name("plus", 21, 1, "x11"), "Equals")
        with patch("black_adders.key_capture._map_virtual_key", return_value=0x15):
            self.assertEqual(_key_name("z", 0x5A, 0, "win32"), "Y")
            self.assertEqual(_key_name("Return", 0x0D, 0x40000, "win32"), "NumEnter")
            self.assertEqual(_key_name("Home", 0x24, 0, "win32"), "Num7")
