"""Read the X52 Pro through evdev and emit keys through uinput."""

import errno
import fcntl
import os
from pathlib import Path
import struct
import time

from .keys import KEYS


USB_VENDOR = 0x06A3
USB_PRODUCT = 0x0762
BUS_USB = 0x03
BUS_VIRTUAL = 0x06
EV_SYN = 0x00
EV_KEY = 0x01
EV_ABS = 0x03
SYN_REPORT = 0x00
SYN_DROPPED = 0x03
BTN_JOYSTICK = 0x120
BTN_TRIGGER_HAPPY = 0x2C0
KEY_BITMAP_SIZE = 96
ABS_BITMAP_SIZE = 8
EVENT = struct.Struct('@llHHi')
INPUT_ID = struct.Struct('=HHHH')
ABS_INFO = struct.Struct('=iiiiii')
UINPUT_SETUP = struct.Struct('=HHHH80sI')

# asm-generic ioctl layout for x86 and ARM Linux.
IOC_WRITE = 1
IOC_READ = 2

STANDARD_AXES = {0x00: 'X', 0x01: 'Y', 0x02: 'Z', 0x03: 'Rx', 0x04: 'Ry', 0x05: 'Rz'}
HAT_NAMES = {
    (0, 0): 'neutral', (0, -1): 'up', (1, -1): 'up-right',
    (1, 0): 'right', (1, 1): 'down-right', (0, 1): 'down',
    (-1, 1): 'down-left', (-1, 0): 'left', (-1, -1): 'up-left',
}


def _ioctl_number(direction, device, number, size=0):
    return (direction << 30) | (size << 16) | (ord(device) << 8) | number


def _query(fd, number, size):
    result = bytearray(size)
    fcntl.ioctl(fd, _ioctl_number(IOC_READ, 'E', number, size), result, True)
    return result


def _bit(bitmap, code):
    return bool(bitmap[code // 8] & (1 << (code % 8)))


def _sign(value):
    return int(value > 0) - int(value < 0)


def _button_map(capabilities):
    codes = (*range(BTN_JOYSTICK, BTN_JOYSTICK + 16),
             *range(BTN_TRIGGER_HAPPY, BTN_TRIGGER_HAPPY + 23))
    if not _bit(capabilities, BTN_JOYSTICK) and _bit(capabilities, BTN_TRIGGER_HAPPY + 38):
        # The optional libx52 driver exposes only Trigger Happy codes and repacks
        # the buttons so that its X52 and X52 Pro use the same Linux key codes.
        trigger_happy_order = (
            1, 3, 4, 5, 6, 9, 7, 8, 10, 11, 12, 13, 14, 15, 2,
            17, 19, 20, 18, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30,
            31, 16, 32, 33, 34, 35, 36, 37, 38, 39,
        )
        codes = tuple(BTN_TRIGGER_HAPPY + code - 1 for code in trigger_happy_order)
    return {code: button for button, code in enumerate(codes, 1) if _bit(capabilities, code)}


class LinuxJoystick:
    def __init__(self, fd, axes, buttons):
        self._fd = fd
        self._buttons = buttons
        self._axis_names = {code: name for code, name in STANDARD_AXES.items() if _bit(axes, code)}
        # The generic HID driver maps the flight slider to ABS_THROTTLE (0x06).
        # The optional libx52 driver uses ABS_MISC (0x28) for the same control.
        if _bit(axes, 0x06):
            self._axis_names[0x06] = 'Slider1'
        elif _bit(axes, 0x28):
            self._axis_names[0x28] = 'Slider1'
        if _bit(axes, 0x07):
            self._axis_names[0x07] = 'Slider2'
        self._hats = tuple((code, code + 1) for code in range(0x10, 0x18, 2)
                           if _bit(axes, code) and _bit(axes, code + 1))
        self._tracked_axes = (*self._axis_names, *(code for hat in self._hats for code in hat))
        self._axis_values = {}
        self._axis_limits = {}
        self._pressed = set()
        self._resyncing = False
        raw_name = _query(fd, 0x06, 128).split(b'\0', 1)[0]
        self.name = raw_name.decode('utf-8', errors='replace') or 'X52 Pro'
        self._refresh_state()

    @classmethod
    def open(cls):
        denied = None
        for entry in sorted(Path('/sys/class/input').glob('event*')):
            identity = entry / 'device' / 'id'
            try:
                vendor = int((identity / 'vendor').read_text(encoding='ascii').strip(), 16)
                product = int((identity / 'product').read_text(encoding='ascii').strip(), 16)
            except FileNotFoundError:
                continue
            if (vendor, product) != (USB_VENDOR, USB_PRODUCT):
                continue

            path = Path('/dev/input') / entry.name
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except PermissionError as exc:
                denied = exc
                continue
            except FileNotFoundError:
                continue

            joystick = None
            try:
                bus, vendor, product, _version = INPUT_ID.unpack(_query(fd, 0x02, INPUT_ID.size))
                if (bus, vendor, product) != (BUS_USB, USB_VENDOR, USB_PRODUCT):
                    continue
                axes = _query(fd, 0x20 + EV_ABS, ABS_BITMAP_SIZE)
                if _bit(axes, 0x00) and _bit(axes, 0x01):
                    buttons = _button_map(_query(fd, 0x20 + EV_KEY, KEY_BITMAP_SIZE))
                    if buttons:
                        joystick = cls(fd, axes, buttons)
                        return joystick
            except OSError as exc:
                if exc.errno not in (errno.ENODEV, errno.ENXIO):
                    raise
            finally:
                if joystick is None:
                    os.close(fd)

        if denied is not None:
            raise PermissionError(
                denied.errno, 'Chybí přístup k X52 Pro. Nainstalujte pravidla udev a znovu připojte X52 Pro.',
                denied.filename,
            ) from denied
        return None

    def _refresh_state(self):
        pressed = _query(self._fd, 0x18, KEY_BITMAP_SIZE)
        self._pressed = {button for code, button in self._buttons.items() if _bit(pressed, code)}
        for code in self._tracked_axes:
            value, minimum, maximum, *_ = ABS_INFO.unpack(_query(self._fd, 0x40 + code, ABS_INFO.size))
            self._axis_values[code] = value
            self._axis_limits[code] = minimum, maximum

    def read(self):
        while True:
            try:
                data = os.read(self._fd, EVENT.size * 64)
            except BlockingIOError:
                break
            if not data:
                raise OSError(errno.ENODEV, 'X52 Pro byl odpojen.')

            for _seconds, _micros, event_type, code, value in EVENT.iter_unpack(data):
                if self._resyncing:
                    if event_type == EV_SYN and code == SYN_REPORT:
                        self._refresh_state()
                        self._resyncing = False
                elif event_type == EV_SYN and code == SYN_DROPPED:
                    self._resyncing = True
                elif event_type == EV_KEY and code in self._buttons:
                    button = self._buttons[code]
                    if value:
                        self._pressed.add(button)
                    else:
                        self._pressed.discard(button)
                elif event_type == EV_ABS and code in self._axis_values:
                    self._axis_values[code] = value

        axes = {}
        for code, name in self._axis_names.items():
            minimum, maximum = self._axis_limits[code]
            if maximum > minimum:
                position = 2 * (self._axis_values[code] - minimum) / (maximum - minimum) - 1
                axes[name] = max(-1.0, min(1.0, position))
        hats = tuple(HAT_NAMES[_sign(self._axis_values[x]), _sign(self._axis_values[y])]
                     for x, y in self._hats)
        return frozenset(self._pressed), axes, hats

    def close(self):
        if self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)


class LinuxKeyboard:
    def __init__(self):
        try:
            self._fd = os.open('/dev/uinput', os.O_WRONLY | os.O_NONBLOCK)
        except PermissionError as exc:
            raise PermissionError(
                exc.errno, 'Chybí přístup k virtuální klávesnici. Zkontrolujte pravidla udev a aktivní relaci.',
                exc.filename,
            ) from exc
        except FileNotFoundError as exc:
            raise FileNotFoundError(
                exc.errno, 'Virtuální klávesnice vyžaduje modul uinput. Příkaz pro načtení je sudo modprobe uinput.',
                exc.filename,
            ) from exc

        try:
            fcntl.ioctl(self._fd, _ioctl_number(IOC_WRITE, 'U', 100, 4), EV_KEY)
            for code in sorted({code for _scan, code in KEYS.values()}):
                fcntl.ioctl(self._fd, _ioctl_number(IOC_WRITE, 'U', 101, 4), code)
            setup = UINPUT_SETUP.pack(BUS_VIRTUAL, 0, 0, 1, b'Black Adders Profiler Keyboard', 0)
            fcntl.ioctl(self._fd, _ioctl_number(IOC_WRITE, 'U', 3, UINPUT_SETUP.size), setup)
            fcntl.ioctl(self._fd, _ioctl_number(0, 'U', 1))
            # Let the desktop pick up the device before the first mapped key.
            time.sleep(0.25)
        except BaseException:
            os.close(self._fd)
            self._fd = None
            raise

    def send(self, key, pressed):
        code = KEYS[key][1]
        packet = EVENT.pack(0, 0, EV_KEY, code, int(pressed)) + EVENT.pack(0, 0, EV_SYN, SYN_REPORT, 0)
        if os.write(self._fd, packet) != len(packet):
            raise OSError(errno.EIO, 'Zápis klávesy do virtuální klávesnice selhal.')

    def close(self):
        if self._fd is not None:
            fd, self._fd = self._fd, None
            try:
                fcntl.ioctl(fd, _ioctl_number(0, 'U', 2))
            finally:
                os.close(fd)
