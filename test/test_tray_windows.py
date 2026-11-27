import sys
import unittest
from unittest.mock import Mock

if sys.platform == "win32":
    from black_adders import tray_windows


@unittest.skipUnless(sys.platform == "win32", "Windows tray uses Win32 messages")
class WindowsTrayTests(unittest.TestCase):
    def test_context_menu_waits_for_tk_to_dispatch(self):
        tray = tray_windows.WindowsTray.__new__(tray_windows.WindowsTray)
        tray.root = Mock()
        tray._closed = False
        tray._taskbar_created = 0
        tray._taskbar_pending = False
        tray._show_pending = False
        tray._menu_pending = False
        tray._version = 4
        tray._anchors = None
        tray._popup = Mock()

        packed_coordinates = (300 << 16) | ((-50) & 0xFFFF)
        tray._window_message(None, tray_windows._TRAY_MESSAGE,
                             packed_coordinates, tray_windows._WM_CONTEXTMENU)

        self.assertEqual(tray._anchors, (-50, 300))
        self.assertEqual(tray.root.mock_calls, [])
        tray._popup.assert_not_called()

        tray._dispatch_events()

        tray._popup.assert_called_once_with()
        tray.root.after.assert_called_once_with(tray_windows._DISPATCH_INTERVAL_MS, tray._dispatch_events)
