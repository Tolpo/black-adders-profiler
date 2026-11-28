import unittest
from unittest.mock import Mock, patch

from black_adders import tray_linux


class LinuxTrayTests(unittest.TestCase):
    def test_late_registration_and_disconnect(self):
        root, menu, choose, show, quit = (Mock() for _ in range(5))
        menu.return_value = []
        gtk, glib, gobject, api = (Mock() for _ in range(4))
        indicator = api.Indicator.new.return_value
        indicator.__gtype__ = object()
        indicator.connect.side_effect = (1, 2)
        gobject.signal_lookup.return_value = 1

        with patch.object(tray_linux, "_appindicator", return_value=(gtk, glib, gobject, api)):
            tray = tray_linux.LinuxTray(root, menu, choose, show, quit)

        registration = indicator.connect.call_args_list[0].args[1]
        activation = indicator.connect.call_args_list[1].args[1]
        self.assertFalse(tray.available)
        registration(indicator, True)
        self.assertTrue(tray.available)
        activation(indicator, 0, 0)
        root.after_idle.assert_called_once_with(show)

        root.after_idle.reset_mock()
        registration(indicator, False)
        self.assertFalse(tray.available)
        root.after_idle.assert_called_once_with(show)
        registration(indicator, True)
        self.assertTrue(tray.available)

        tray.close()
        self.assertFalse(tray.available)
        self.assertEqual([call.args for call in indicator.disconnect.call_args_list], [(1,), (2,)])


if __name__ == "__main__":
    unittest.main()
