import ctypes
import threading
import unittest
from unittest.mock import Mock, call, patch

from black_adders import mfd
from black_adders.app import Profiler
from black_adders.engine import Engine
from black_adders.profile import Binding, KeyMacro, KeyStep, Profile


class DisplayTests(unittest.TestCase):
    def test_mode_control_and_profile_use_one_line_each(self):
        actual = mfd._profile_lines('  Vzlet Červený\n  12345', 'Režim 2 + Pinkie pro zkoušku', 'POV 1 ↗')
        self.assertEqual(actual, ('REZIM 2 + PINKIE', 'POV 1 UP-RIGHT', 'VZLET CERVENY 12'))

    def test_windows_writes_only_its_x52_page_and_refreshes_it_on_selection(self):
        api = Mock()
        api.DirectOutput_Initialize.return_value = 0
        api.DirectOutput_AddPage.return_value = 0
        api.DirectOutput_RemovePage.return_value = 0
        api.DirectOutput_SetString.return_value = 0
        api.DirectOutput_RegisterPageCallback.return_value = 0

        def enumerate_devices(callback, parameter):
            callback(100, parameter)
            callback(101, parameter)
            return 0

        def device_type(handle, data):
            if handle == 101:
                ctypes.memmove(data, mfd._DIRECTOUTPUT_X52_PRO, 16)
            return 0

        api.DirectOutput_Enumerate.side_effect = enumerate_devices
        api.DirectOutput_GetDeviceType.side_effect = device_type

        display = mfd._WindowsDisplay(api, 'test-path')
        shift = Mock()
        with patch('black_adders.mfd._WindowsShift', return_value=shift) as open_shift:
            display.set_profile('ZMRD-BMS_FULL', 'Primary')
        open_shift.assert_called_once_with('test-path')
        api.DirectOutput_AddPage.assert_called_once_with(101, 0, 1)
        api.DirectOutput_SetString.assert_any_call(101, 0, 0, 16, 'PRIMARY         ')
        api.DirectOutput_SetString.assert_any_call(101, 0, 1, 16, ' ' * 16)
        api.DirectOutput_SetString.assert_any_call(101, 0, 2, 16, 'ZMRD-BMS_FULL   ')
        self.assertTrue(display.refresh())
        self.assertEqual(api.DirectOutput_SetString.call_count, 3)
        shift.write.assert_called_once_with(False)

        display.set_profile('ZMRD-BMS_FULL', 'Primary')
        display.refresh()
        self.assertEqual(api.DirectOutput_SetString.call_count, 3)

        # Press and release change just the control label, without touching the indicator.
        display.set_profile('ZMRD-BMS_FULL', 'Primary', control='Manual trim')
        display.set_profile('ZMRD-BMS_FULL', 'Primary')
        self.assertEqual(api.DirectOutput_SetString.call_args_list[3:], [
            call(101, 0, 1, 16, 'MANUAL TRIM     '),
            call(101, 0, 1, 16, ' ' * 16),
        ])
        shift.write.assert_called_once_with(False)

        callback = api.DirectOutput_RegisterPageCallback.call_args.args[1]
        callback(101, 0, False, None)
        display.set_profile('ZMRD-BMS_FULL', 'Dogfight Shift', True, control='Manual trim')
        self.assertFalse(display.refresh())
        self.assertEqual(shift.write.call_args_list, [call(False), call(True)])
        self.assertEqual(api.DirectOutput_SetString.call_count, 5)
        callback(101, 0, True, None)
        self.assertTrue(display.refresh())
        self.assertEqual(api.DirectOutput_SetString.call_count, 8)
        api.DirectOutput_SetString.assert_any_call(101, 0, 0, 16, 'DOGFIGHT SHIFT  ')
        api.DirectOutput_SetString.assert_any_call(101, 0, 1, 16, 'MANUAL TRIM     ')
        self.assertEqual(shift.write.call_args_list, [call(False), call(True)])
        display.set_profile('ZMRD-BMS_FULL', 'Dogfight')
        self.assertEqual(shift.write.call_args_list, [call(False), call(True), call(False)])
        self.assertEqual(api.DirectOutput_SetString.call_count, 10)

        display.set_profile('ZMRD-BMS_FULL', 'Dogfight', True)
        self.assertEqual(api.DirectOutput_SetString.call_count, 10)

        display.close()
        display.close()
        self.assertEqual(shift.write.call_args_list, [call(False), call(True), call(False), call(True), call(False)])
        shift.close.assert_called_once()
        api.DirectOutput_RemovePage.assert_called_once_with(101, 0)
        api.DirectOutput_Deinitialize.assert_called_once()

    def test_windows_shift_sends_the_logitech_hid_reports(self):
        shift = mfd._WindowsShift.__new__(mfd._WindowsShift)
        shift._handle = 100
        shift._control = Mock(return_value=1)
        shift._bytes_returned = ctypes.c_uint32()
        shift.write(False)
        shift.write(True)
        self.assertEqual([invocation.args[:4] for invocation in shift._control.call_args_list], [
            (100, 0x223008, b'\xfd\x00\x00\x50', 4),
            (100, 0x223008, b'\xfd\x00\x00\x51', 4),
        ])

    def test_linux_sends_clear_then_little_endian_character_pairs(self):
        display = mfd._LinuxDisplay.__new__(mfd._LinuxDisplay)
        display._fd = 15
        display._lines = None
        display._shifted = None
        display._written = False
        writes = []
        display._control = lambda index, value: writes.append((index, value))
        display.set_profile('ABC', 'Mode 1')
        self.assertEqual(writes[-5:], [(0xDA, 0), (0xDC, 0), (0xD4, 0x4241), (0xD4, 0x2043), (0xFD, 0x50)])
        before = writes.copy()
        display.set_profile('ABC', 'Mode 1')
        self.assertEqual(writes, before)
        display.set_profile('ABC', 'Mode 2', True, control='UP')
        self.assertEqual(writes[len(before):], [(0xD9, 0), (0xD1, 0x4F4D), (0xD1, 0x4544),
                                                (0xD1, 0x3220), (0xDA, 0), (0xD2, 0x5055), (0xFD, 0x51)])
        before = writes.copy()
        with patch('black_adders.mfd.os.close') as close:
            display.close()
            display.close()
        close.assert_called_once_with(15)
        self.assertEqual(writes[len(before):], [(0xD9, 0), (0xDA, 0), (0xDC, 0), (0xFD, 0x50)])

    def test_profiler_displays_live_layer_without_using_the_editor_selection(self):
        app = Profiler.__new__(Profiler)
        app.profile = Profile(name='BMS', names={'2': 'Dogfight', '2+': 'Dogfight Shift'}, pinkie=True)
        app.engine = Engine()
        app.manual_mode = app.layer = '1'
        app.joystick = Mock(hid_path='test-path')
        app.display = None
        app.display_controls = []
        app.display_open = Mock()
        app.display_open.return_value.refresh.return_value = None
        for buttons in ({29}, {29, 6}, {29}):
            app.engine.update(app.profile, buttons, {}, (), app.manual_mode, True, False)
            app.update_display()
        self.assertEqual(app.display.set_profile.call_args_list, [
            call('BMS', 'Dogfight', False, control='', hid_path='test-path'),
            call('BMS', 'Dogfight Shift', True, control='', hid_path='test-path'),
            call('BMS', 'Dogfight', False, control='', hid_path='test-path'),
        ])

    def test_control_line_uses_effective_description_and_follows_held_controls(self):
        app = Profiler.__new__(Profiler)
        app.profile = Profile(pinkie=True)
        app.profile.bindings['2']['b3'] = Binding((), 'Zaměřit', KeyMacro(press=(KeyStep(0, 'a', True),)))
        app.profile.bindings['2+']['b3'] = Binding(('b',), 'Přiblížit')
        app.profile.bindings['2']['aY+'] = Binding(('c',), 'Kývnout')
        app.engine = Engine()
        app.display_controls = []

        def show(buttons, axes=None, hats=()):
            previous = app.engine.active
            app.engine.update(app.profile, buttons | {29}, {'Z': 1.0} | (axes or {}), hats, '1', True, False)
            return app.display_control_label(app.engine.layer, previous)

        self.assertEqual(show(set()), '')
        self.assertEqual(show({1, 3}), 'Zaměřit')
        self.assertEqual(show({1, 3, 6}), 'Přiblížit')
        self.assertEqual(show({1}), 'Trigger')
        self.assertEqual(show({15}), 'Second Trigger')
        self.assertEqual(show({1}, {'Y': 1.0}), 'Kývnout')
        self.assertEqual(show({1}, hats=('up-right',)), 'POV 1   ↗')
        self.assertEqual(show(set()), '')

    def test_deactivation_during_driver_open_cancels_profile_write(self):
        opening = threading.Event()
        may_open = threading.Event()
        closed = threading.Event()
        backend = Mock()
        backend.close.side_effect = closed.set

        def slow_open(_hid_path):
            opening.set()
            if not may_open.wait(1):
                raise OSError('mock driver timeout')
            return backend

        with patch('black_adders.mfd._open_transport', side_effect=slow_open):
            display = mfd.open_display()
            try:
                display.set_profile('Primary')
                self.assertTrue(opening.wait(1))
                display.set_profile(None)
                may_open.set()
                self.assertTrue(closed.wait(1))
                backend.set_profile.assert_not_called()
            finally:
                may_open.set()
                display.close()

    def test_reopens_display_after_write_failure_without_a_new_button_press(self):
        recovered = threading.Event()
        failed = Mock()
        failed.set_profile.side_effect = OSError('display connection lost')
        replacement = Mock()
        replacement.set_profile.side_effect = lambda *args, **kwargs: recovered.set()

        with patch('black_adders.mfd._DISPLAY_RETRY_INTERVAL', 0.01), patch(
            'black_adders.mfd._open_transport', side_effect=(failed, replacement)
        ):
            display = mfd.open_display()
            try:
                display.set_profile('Primary', 'Mode 1', True, control='Fire C')
                self.assertTrue(recovered.wait(1))
                failed.close.assert_called_once()
                replacement.set_profile.assert_called_once_with('Primary', 'Mode 1', True, control='Fire C')
            finally:
                display.close()
