import sys
import unittest
from unittest.mock import Mock, patch

from black_adders.app import Profiler
from black_adders.engine import Engine
from black_adders.profile import Profile


class VirtualOutputTests(unittest.TestCase):
    def profiler(self, keep_device):
        app = Profiler.__new__(Profiler)
        app.profile = Profile()
        app.profile.axis_routes["1"] = {"MicroX": "X", "MicroY": "Y"}
        app.joystick = object()
        app.latest_axes = {"MicroX": 0.0, "MicroY": 0.0}
        app.engine = Engine()
        app.virtual_axes_type = Mock()
        app.keyboard_type = Mock()
        app.virtual_axes = None
        app.idle_virtual_axes = None
        app.keep_virtual_axes = keep_device
        app.native_active = False
        app.closing = False
        app.activate = Mock()
        app.report = Mock()
        app.refresh_tray = Mock()
        app.remember_active_profile = Mock()
        app.clear_display = Mock()
        return app

    def test_linux_keeps_and_neutralizes_the_same_device_between_activations(self):
        app = self.profiler(keep_device=True)
        device = app.idle_virtual_axes = Mock()
        self.assertFalse(app.output_active())

        app.start_output()
        self.assertIs(app.virtual_axes, device)
        app.stop_output()
        device.update.assert_called_once_with({})
        device.close.assert_not_called()
        self.assertFalse(app.output_active())

        app.profile.axis_routes["1"] = {"MicroX": "Z"}
        app.start_output()
        self.assertIs(app.virtual_axes, device)
        app.virtual_axes_type.assert_not_called()
        app.closing = True
        app.stop_output()
        device.close.assert_called_once_with()

    def test_windows_opens_only_the_routed_axes_and_releases_the_device(self):
        app = self.profiler(keep_device=False)
        app.start_output()
        app.virtual_axes_type.assert_called_once_with(axis_names={"X", "Y"})
        device = app.virtual_axes

        app.stop_output()

        device.close.assert_called_once_with()
        self.assertFalse(app.output_active())

    def test_linux_neutralizes_virtual_buttons_when_parking_device(self):
        app = self.profiler(keep_device=True)
        app.profile.virtual_buttons = (5, 31)
        device = app.idle_virtual_axes = Mock()
        app.start_output()
        self.assertTrue(app.virtual_buttons_active)
        app.update_virtual_buttons(frozenset({5}))

        app.stop_output()

        self.assertIs(app.idle_virtual_axes, device)
        self.assertFalse(app.virtual_buttons_active)
        device.update_buttons.assert_called_with(())

    def test_windows_can_keep_virtual_axes_when_vjoy_has_too_few_buttons(self):
        app = self.profiler(keep_device=False)
        app.profile.virtual_buttons = (5, 31)
        device = Mock()
        app.virtual_axes_type.side_effect = [OSError("vJoy needs 31 buttons"), device]

        app.start_output()

        self.assertIs(app.virtual_axes, device)
        self.assertFalse(app.virtual_buttons_active)
        app.virtual_axes_type.assert_called_with(axis_names={"X", "Y"})

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux uinput")
    def test_linux_joystick_has_an_identity_sdl_can_use_without_gamepad_fallback(self):
        from black_adders.virtual_linux import (
            BUS_VIRTUAL, LinuxVirtualAxes, UI_DEV_SETUP, UINPUT_SETUP,
        )

        with patch("black_adders.virtual_linux.os.open", return_value=123), patch(
            "black_adders.virtual_linux.fcntl.ioctl"
        ) as ioctl:
            LinuxVirtualAxes(device_id=2)

        setup, = (call.args[2] for call in ioctl.call_args_list if call.args[1] == UI_DEV_SETUP)
        bus, vendor, product, _version, _name, _effects = UINPUT_SETUP.unpack(setup)
        self.assertEqual(bus, BUS_VIRTUAL)
        self.assertNotEqual(vendor, 0)
        self.assertEqual(product, 2)
