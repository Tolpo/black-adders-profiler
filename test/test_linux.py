import sys
import unittest
from itertools import chain, repeat
from unittest.mock import patch

if sys.platform.startswith('linux'):
    from black_adders import linux


@unittest.skipUnless(sys.platform.startswith('linux'), 'Requires Linux input constants')
class LinuxJoystickTests(unittest.TestCase):
    def setUp(self):
        self.wheel = linux.BTN_TRIGGER_HAPPY
        self.report = (linux.EV_SYN, linux.SYN_REPORT, 0)
        self.buttons = bytearray(linux.KEY_BITMAP_SIZE)
        self.axes = bytearray(linux.ABS_BITMAP_SIZE)
        self.axes[0] = 0b00000011  # X and Y
        self.axes[2] = 0b00000011  # Hat X and Y

        def query(_fd, number, _size):
            if number == 0x06:
                return b'X52 Pro\0'
            if number == 0x18:
                return self.buttons
            if number in (0x40, 0x41):
                return linux.ABS_INFO.pack(50, 0, 100, 0, 0, 0)
            return linux.ABS_INFO.pack(0, -1, 1, 0, 0, 0)

        query_patch = patch.object(linux, '_query', side_effect=query)
        self.query = query_patch.start()
        self.addCleanup(query_patch.stop)
        self.joystick = linux.LinuxJoystick(7, self.axes, {self.wheel: 17})

    def feed(self, *events):
        data = b''.join(linux.EVENT.pack(0, 0, *event) for event in events)
        read_patch = patch.object(linux.os, 'read', side_effect=chain((data,), repeat(BlockingIOError)))
        read_patch.start()
        self.addCleanup(read_patch.stop)

    def test_preserves_short_wheel_press_and_release(self):
        data = ((linux.EV_KEY, self.wheel, 1), self.report,
                (linux.EV_KEY, self.wheel, 0), self.report)
        self.feed(*data)
        self.assertEqual(self.joystick.read()[0], {17})
        self.assertTrue(self.joystick.has_pending_reports)
        self.assertEqual(self.joystick.read()[0], set())
        self.assertFalse(self.joystick.has_pending_reports)

    def test_preserves_hat_transitions_and_coalesces_axis_motion(self):
        self.feed((linux.EV_ABS, 0, 75), self.report,
                  (linux.EV_ABS, 0x10, 1), (linux.EV_ABS, 0x11, -1), self.report,
                  (linux.EV_ABS, 0, 100), self.report,
                  (linux.EV_ABS, 0x10, 0), (linux.EV_ABS, 0x11, 0), self.report)
        first, second = self.joystick.read(), self.joystick.read()
        self.assertEqual((first[1]['X'], first[2]), (0.5, ('up-right',)))
        self.assertEqual((second[1]['X'], second[2]), (1.0, ('neutral',)))
        self.assertFalse(self.joystick.has_pending_reports)

    def test_discards_buffered_edges_when_resynchronizing(self):
        self.feed((linux.EV_KEY, self.wheel, 1), self.report,
                  (linux.EV_SYN, linux.SYN_DROPPED, 0), self.report,
                  (linux.EV_KEY, self.wheel, 1), self.report)
        self.query.reset_mock()
        self.assertEqual(self.joystick.read()[0], set())
        self.assertFalse(self.joystick.has_pending_reports)
        self.query.assert_any_call(7, 0x18, linux.KEY_BITMAP_SIZE)


@unittest.skipUnless(sys.platform.startswith('linux'), 'Requires Linux input constants')
class LinuxKeyboardTests(unittest.TestCase):
    def test_scroll_sends_high_resolution_and_legacy_detents_in_one_report(self):
        keyboard = linux.LinuxKeyboard.__new__(linux.LinuxKeyboard)
        keyboard._pointer = 7
        with patch.object(linux.os, 'write', side_effect=lambda _fd, data: len(data)) as write:
            keyboard.scroll(-2)
        events = [event[2:] for event in linux.EVENT.iter_unpack(write.call_args.args[1])]
        self.assertEqual(events, [(linux.EV_REL, linux.REL_WHEEL_HI_RES, -240),
                                  (linux.EV_REL, linux.REL_WHEEL, -2),
                                  (linux.EV_SYN, linux.SYN_REPORT, 0)])

    def test_repeat_releases_and_presses_the_key(self):
        keyboard = linux.LinuxKeyboard.__new__(linux.LinuxKeyboard)
        keyboard._fd = 7
        with patch.object(linux.os, 'write', side_effect=lambda _fd, data: len(data)) as write:
            keyboard.repeat('A')
        events = [event[2:] for call in write.call_args_list for event in linux.EVENT.iter_unpack(call.args[1])]
        key = linux.KEYS['A'][1]
        sync = (linux.EV_SYN, linux.SYN_REPORT, 0)
        self.assertEqual(events, [(linux.EV_KEY, key, 0), sync, (linux.EV_KEY, key, 1), sync])
