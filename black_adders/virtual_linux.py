"""Expose remapped axes and buttons as a Linux uinput joystick."""

import errno
import fcntl
import math
import os
import struct

from .controls import LINUX_VIRTUAL_DEVICE_NAME
from .i18n import tr
from .linux import (
    ABS_RUDDER, ABS_THROTTLE, BTN_JOYSTICK, BTN_TRIGGER_HAPPY, BUS_VIRTUAL, EVENT, EV_ABS, EV_KEY, EV_SYN,
    IOC_WRITE, STANDARD_AXES, SYN_REPORT, UINPUT_SETUP, _ioctl_number,
)


AXIS_CODES = {name: code for code, name in STANDARD_AXES.items()}
AXIS_CODES.update(Slider1=ABS_THROTTLE, Slider2=ABS_RUDDER)
AXIS_MAX = 32767
# SDL enumerates joystick button capabilities by evdev code.
_BUTTON_CODES = (*range(BTN_JOYSTICK, BTN_JOYSTICK + 16), *range(BTN_TRIGGER_HAPPY, BTN_TRIGGER_HAPPY + 23))
_PRIVATE_VENDOR = 0x4241
_VJOY_VENDOR, _VJOY_PRODUCT = 0x1234, 0xBEAD
ABS_SETUP = struct.Struct('=H2xiiiiii')
UI_DEV_CREATE = _ioctl_number(0, 'U', 1)
UI_DEV_DESTROY = _ioctl_number(0, 'U', 2)
UI_DEV_SETUP = _ioctl_number(IOC_WRITE, 'U', 3, UINPUT_SETUP.size)
UI_ABS_SETUP = _ioctl_number(IOC_WRITE, 'U', 4, ABS_SETUP.size)
UI_SET_EVBIT = _ioctl_number(IOC_WRITE, 'U', 100, 4)
UI_SET_KEYBIT = _ioctl_number(IOC_WRITE, 'U', 101, 4)


def _axis_value(value):
    if not math.isfinite(value):
        return 0
    return round(max(-1.0, min(1.0, value)) * AXIS_MAX)


class LinuxVirtualAxes:
    def __init__(self, device_id=1, axis_names=None, *, button_count=0):
        if type(device_id) is not int or not 1 <= device_id <= 16:
            raise ValueError(tr('Číslo virtuálního joysticku musí být od 1 do 16.',
                                'The virtual joystick number must be between 1 and 16.'))
        if type(button_count) is not int or not 0 <= button_count <= len(_BUTTON_CODES):
            raise ValueError(tr('Počet virtuálních tlačítek musí být od 0 do 39.',
                                'The virtual button count must be between 0 and 39.'))
        selected = set(AXIS_CODES if axis_names is None else axis_names)
        if (not selected and not button_count) or selected - AXIS_CODES.keys():
            raise ValueError(tr('Vyberte alespoň jednu platnou výstupní osu virtuálního joysticku.',
                                'Select at least one valid virtual joystick output axis.'))
        self._codes = {name: code for name, code in AXIS_CODES.items() if name in selected}
        self._values = dict.fromkeys(self._codes.values(), 0)
        self._pressed_buttons = set()
        self._uncertain_buttons = set()
        try:
            self._fd = os.open('/dev/uinput', os.O_WRONLY | os.O_NONBLOCK)
        except PermissionError as error:
            raise PermissionError(
                error.errno,
                tr('Chybí přístup k virtuálnímu joysticku. Zkontrolujte pravidla udev a aktivní relaci.',
                   'Access to the virtual joystick is denied. Check the udev rules and the active session.'),
                error.filename,
            ) from error
        except FileNotFoundError as error:
            raise FileNotFoundError(
                error.errno,
                tr('Virtuální joystick vyžaduje modul uinput. Příkaz pro načtení je sudo modprobe uinput.',
                   'The virtual joystick requires the uinput module. Load it with sudo modprobe uinput.'),
                error.filename,
            ) from error

        try:
            fcntl.ioctl(self._fd, UI_SET_EVBIT, EV_ABS)
            fcntl.ioctl(self._fd, UI_SET_EVBIT, EV_KEY)
            # Advertise the full button range so profile changes keep the same device.
            for code in _BUTTON_CODES:
                fcntl.ioctl(self._fd, UI_SET_KEYBIT, code)
            # Keep the Windows vJoy product GUID for portable BMS bindings.
            # Other device IDs stay distinct, including from each other.
            if device_id == 1:
                vendor, product, name = _VJOY_VENDOR, _VJOY_PRODUCT, LINUX_VIRTUAL_DEVICE_NAME.encode('ascii')
            else:
                vendor, product, name = _PRIVATE_VENDOR, device_id, b'Black Adders Profiler Virtual Joystick'
            setup = UINPUT_SETUP.pack(BUS_VIRTUAL, vendor, product, 1, name, 0)
            fcntl.ioctl(self._fd, UI_DEV_SETUP, setup)
            # Expose the same axis layout across profiles so games keep their
            # bindings when the set of mapped outputs changes.
            for code in AXIS_CODES.values():
                limits = ABS_SETUP.pack(code, 0, -AXIS_MAX, AXIS_MAX, 0, 0, 0)
                fcntl.ioctl(self._fd, UI_ABS_SETUP, limits)
            fcntl.ioctl(self._fd, UI_DEV_CREATE)
        except BaseException:
            os.close(self._fd)
            self._fd = None
            raise

    def update(self, axes):
        if self._fd is None:
            raise OSError(errno.EBADF, tr('Virtuální joystick je zavřený.', 'The virtual joystick is closed.'))
        values = {code: _axis_value(axes.get(name, 0.0)) for name, code in self._codes.items()}
        changed = {code: value for code, value in values.items() if self._values[code] != value}
        if changed:
            self._write(self._fd, changed)
            self._values = values

    def update_buttons(self, buttons):
        if self._fd is None:
            raise OSError(errno.EBADF, tr('Virtuální joystick je zavřený.', 'The virtual joystick is closed.'))
        pressed = {_BUTTON_CODES[number - 1] for number in buttons if 1 <= number <= len(_BUTTON_CODES)}
        pending = (pressed ^ self._pressed_buttons) | self._uncertain_buttons
        changed = {code: int(code in pressed) for code in sorted(pending)}
        if changed:
            self._uncertain_buttons = pending
            self._write(self._fd, changed, EV_KEY)
            self._uncertain_buttons.clear()
            self._pressed_buttons = pressed

    @staticmethod
    def _write(fd, values, event_type=EV_ABS):
        packet = b''.join(EVENT.pack(0, 0, event_type, code, value) for code, value in values.items())
        packet += EVENT.pack(0, 0, EV_SYN, SYN_REPORT, 0)
        if os.write(fd, packet) != len(packet):
            raise OSError(errno.EIO, tr('Zápis do virtuálního joysticku selhal.',
                                        'Could not send input to the virtual joystick.'))

    def close(self):
        if self._fd is not None:
            fd, self._fd = self._fd, None
            try:
                try:
                    held = self._pressed_buttons | self._uncertain_buttons
                    if held:
                        self._write(fd, dict.fromkeys(sorted(held), 0), EV_KEY)
                finally:
                    self._write(fd, dict.fromkeys(self._codes.values(), 0))
            finally:
                try:
                    fcntl.ioctl(fd, UI_DEV_DESTROY)
                finally:
                    os.close(fd)
