import ctypes
from ctypes import wintypes
import sys
import unittest
from unittest.mock import Mock, call, patch

from black_adders.virtual_windows import WindowsVirtualAxes


class WindowsVirtualAxesTests(unittest.TestCase):
    def driver(self):
        driver = Mock()
        driver.vJoyEnabled.return_value = 1
        driver.GetVJDStatus.return_value = 1  # VJD_STAT_FREE
        driver.AcquireVJD.return_value = 1
        driver.GetVJDAxisExist.return_value = 1
        driver.GetVJDButtonNumber.return_value = 32
        driver.SetAxis.return_value = 1
        driver.SetBtn.return_value = 1

        def limit(value):
            def read_limit(_device, _usage, result):
                ctypes.cast(result, ctypes.POINTER(wintypes.LONG)).contents.value = value
                return 1

            return read_limit

        driver.GetVJDAxisMin.side_effect = limit(1)
        driver.GetVJDAxisMax.side_effect = limit(32767)
        return driver

    def test_slider_and_dial_use_separate_usages(self):
        driver = self.driver()
        with patch("black_adders.virtual_windows._load_library", return_value=driver):
            output = WindowsVirtualAxes(axis_names={"Slider1", "Slider2"})
        self.assertEqual(driver.SetAxis.call_args_list, [call(16384, 1, 0x36), call(16384, 1, 0x37)])
        driver.SetAxis.reset_mock()

        output.update({"Slider1": 1.0, "Slider2": -1.0})

        self.assertEqual(driver.SetAxis.call_args_list, [call(32767, 1, 0x36), call(1, 1, 0x37)])
        output.close()
        driver.RelinquishVJD.assert_called_once_with(1)

    def test_missing_slider_error_uses_the_driver_label(self):
        driver = self.driver()
        driver.GetVJDAxisExist.side_effect = lambda _device, usage: -1 if usage == 0x37 else 1
        with patch("black_adders.virtual_windows._load_library", return_value=driver):
            with self.assertRaisesRegex(OSError, r"Dial \(Slider2\)"):
                WindowsVirtualAxes(axis_names={"Slider2"})
        driver.AcquireVJD.assert_not_called()

    def test_button_only_output_releases_buttons_on_close_even_if_a_write_failed(self):
        driver = self.driver()
        with patch("black_adders.virtual_windows._load_library", return_value=driver):
            output = WindowsVirtualAxes(axis_names=set(), button_count=31)
        driver.SetAxis.assert_not_called()
        self.assertEqual(driver.SetBtn.call_count, 31)
        driver.SetBtn.reset_mock()
        driver.SetBtn.side_effect = lambda pressed, _device, button: not (pressed and button == 31)

        with self.assertRaisesRegex(OSError, "B31"):
            output.update_buttons({17, 31})
        output.close()

        self.assertEqual(driver.SetBtn.call_args_list, [call(True, 1, 17), call(True, 1, 31),
                                                        call(False, 1, 17), call(False, 1, 31)])
        driver.RelinquishVJD.assert_called_once_with(1)

    def test_button_count_requires_enough_configured_slots(self):
        driver = self.driver()
        with patch("black_adders.virtual_windows._load_library", return_value=driver):
            with self.assertRaises(OSError) as failure:
                WindowsVirtualAxes(axis_names=set(), button_count=39)
        self.assertIn("39", str(failure.exception))
        self.assertIn("Configure vJoy", str(failure.exception))
        driver.AcquireVJD.assert_not_called()


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux uinput")
class LinuxVirtualAxesTests(unittest.TestCase):
    def test_default_device_matches_the_vjoy_product_and_declares_all_eight_axes(self):
        from black_adders import virtual_linux as linux

        with patch.object(linux.os, "open", return_value=7), patch.object(linux.fcntl, "ioctl") as ioctl:
            linux.LinuxVirtualAxes(axis_names={"Slider2"})

        (setup,) = (entry.args[2] for entry in ioctl.call_args_list if entry.args[1] == linux.UI_DEV_SETUP)
        bus, vendor, product, _version, name, _effects = linux.UINPUT_SETUP.unpack(setup)
        self.assertEqual((bus, vendor, product), (linux.BUS_VIRTUAL, 0x1234, 0xBEAD))
        self.assertEqual(name.rstrip(b"\0"), b"X52 Professional H.O.T.A.S")
        axis_codes = [linux.ABS_SETUP.unpack(entry.args[2])[0] for entry in ioctl.call_args_list
                      if entry.args[1] == linux.UI_ABS_SETUP]
        self.assertEqual(axis_codes, list(range(8)))
        button_codes = [entry.args[2] for entry in ioctl.call_args_list if entry.args[1] == linux.UI_SET_KEYBIT]
        self.assertEqual(button_codes, [*range(0x120, 0x130), *range(0x2C0, 0x2D7)])

    def test_parked_device_sends_ordered_button_changes_and_resets_them_on_close(self):
        from black_adders import virtual_linux as linux

        with patch.object(linux.os, "open", return_value=7), patch.object(linux.fcntl, "ioctl"):
            output = linux.LinuxVirtualAxes()
            with patch.object(linux.os, "write", side_effect=lambda _fd, data: len(data)) as write, patch.object(
                linux.os, "close"
            ):
                output.update_buttons({39, 16})
                output.update_buttons({39, 16})
                output.update_buttons({1, 39})
                output.close()

        frames = [[event[2:] for event in linux.EVENT.iter_unpack(entry.args[1])] for entry in write.call_args_list]
        sync = (linux.EV_SYN, linux.SYN_REPORT, 0)
        self.assertEqual(frames[:-1], [
            [(linux.EV_KEY, 0x12F, 1), (linux.EV_KEY, 0x2D6, 1), sync],
            [(linux.EV_KEY, 0x120, 1), (linux.EV_KEY, 0x12F, 0), sync],
            [(linux.EV_KEY, 0x120, 0), (linux.EV_KEY, 0x2D6, 0), sync],
        ])
