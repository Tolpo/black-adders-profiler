"""Expose remapped analog axes as a Linux uinput joystick."""

import errno
import fcntl
import math
import os
import struct

from .i18n import tr
from .linux import (
    ABS_RUDDER, ABS_THROTTLE, BTN_JOYSTICK, BUS_VIRTUAL, EVENT, EV_ABS, EV_KEY, EV_SYN,
    IOC_WRITE, STANDARD_AXES, SYN_REPORT, UINPUT_SETUP, _ioctl_number,
)


AXIS_CODES = {name: code for code, name in STANDARD_AXES.items()}
AXIS_CODES.update(Slider1=ABS_THROTTLE, Slider2=ABS_RUDDER)
AXIS_MAX = 32767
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
    def __init__(self, device_id=1, axis_names=None):
        if type(device_id) is not int or not 1 <= device_id <= 16:
            raise ValueError(tr('Číslo virtuálního joysticku musí být od 1 do 16.',
                                'The virtual joystick number must be between 1 and 16.'))
        selected = set(AXIS_CODES if axis_names is None else axis_names)
        if not selected or selected - AXIS_CODES.keys():
            raise ValueError(tr('Vyberte alespoň jednu platnou výstupní osu virtuálního joysticku.',
                                'Select at least one valid virtual joystick output axis.'))
        self._codes = {name: code for name, code in AXIS_CODES.items() if name in selected}
        self._values = dict.fromkeys(self._codes.values(), 0)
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
            # A joystick button capability distinguishes the axes from an
            # absolute pointer or accelerometer. The button stays released.
            fcntl.ioctl(self._fd, UI_SET_EVBIT, EV_KEY)
            fcntl.ioctl(self._fd, UI_SET_KEYBIT, BTN_JOYSTICK)
            setup = UINPUT_SETUP.pack(BUS_VIRTUAL, 0, device_id, 1, b'Black Adders Profiler Virtual Joystick', 0)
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

    @staticmethod
    def _write(fd, values):
        packet = b''.join(EVENT.pack(0, 0, EV_ABS, code, value) for code, value in values.items())
        packet += EVENT.pack(0, 0, EV_SYN, SYN_REPORT, 0)
        if os.write(fd, packet) != len(packet):
            raise OSError(errno.EIO, tr('Zápis os do virtuálního joysticku selhal.',
                                        'Could not send axis values to the virtual joystick.'))

    def close(self):
        if self._fd is not None:
            fd, self._fd = self._fd, None
            try:
                self._write(fd, dict.fromkeys(self._codes.values(), 0))
            finally:
                try:
                    fcntl.ioctl(fd, UI_DEV_DESTROY)
                finally:
                    os.close(fd)
