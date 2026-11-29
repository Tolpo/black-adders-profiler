"""Show the active mode and profile on the three-line X52 Pro MFD."""

import ctypes as c
import errno
import os
from pathlib import Path
import struct
import sys
from threading import Condition, Event, Thread
from time import monotonic
import unicodedata
from uuid import UUID

from . import APP_NAME
from .i18n import tr


_LINE_WIDTH = 16
_DIRECTOUTPUT_X52_PRO = UUID('29dad506-f93b-4f20-85fa-1e02c04fac17').bytes_le
_PAGE_NOT_ACTIVE = 0xFF040001
_USB_LINES = (0xD1, 0xD2, 0xD4)
_USB_CONTROL = struct.Struct('@BBHHHIP')
_SHIFT_INDICATOR = 0xFD
_SHIFT_OFF = 0x50
_SHIFT_ON = 0x51
_X52_DISPLAY_IOCTL = 0x223008
_DISPLAY_RETRY_INTERVAL = 2
_DISPLAY_SYMBOLS = str.maketrans({
    '−': '-', '↑': 'UP', '↗': 'UP-RIGHT', '→': 'RIGHT', '↘': 'DOWN-RIGHT',
    '↓': 'DOWN', '↙': 'DOWN-LEFT', '←': 'LEFT', '↖': 'UP-LEFT',
})


def _display_text(value):
    clean = ' '.join(value.translate(_DISPLAY_SYMBOLS).split())
    clean = unicodedata.normalize('NFKD', clean)
    clean = ''.join(ch for ch in clean if not unicodedata.combining(ch)).upper()
    return clean.encode('ascii', errors='replace').decode('ascii')


def _profile_lines(name, mode, control):
    return tuple(_display_text(value)[:_LINE_WIDTH] for value in (mode, control, name))


def _directoutput():
    folders = (os.environ.get('ProgramW6432'), os.environ.get('ProgramFiles'), os.environ.get('ProgramFiles(x86)'))
    error = None
    for folder in dict.fromkeys(folders):
        if not folder or not Path(folder).is_absolute():
            continue
        for vendor in ('Logitech', 'Saitek'):
            path = Path(folder) / vendor / 'DirectOutput' / 'DirectOutput.dll'
            if not path.is_file():
                continue
            try:
                return c.WinDLL(str(path))
            except OSError as exc:
                error = exc
    raise OSError(tr('MFD vyžaduje dostupnou knihovnu DirectOutput ovladače Logitech / Saitek.',
                     'The MFD requires the DirectOutput library from the Logitech / Saitek driver.')) from error


def _bind(library, name, *args):
    try:
        call = getattr(library, 'DirectOutput_' + name)
    except AttributeError as exc:
        raise OSError(tr(f'Rozhraní DirectOutput postrádá funkci {name}.',
                         f'The DirectOutput interface is missing the {name} function.')) from exc
    call.argtypes = args
    call.restype = c.c_int32
    return call


def _check(result, action):
    code = result & 0xFFFFFFFF
    if code & 0x80000000:
        raise OSError(tr(f'MFD: {action} selhalo (0x{code:08X}).', f'MFD: {action} failed (0x{code:08X}).'))


class _WindowsShift:
    def __init__(self, path):
        from ctypes import wintypes as w

        from .windows import _api

        kernel = c.WinDLL('kernel32', use_last_error=True)
        open_device = _api(kernel, 'CreateFileW', w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD,
                           c.c_void_p, w.DWORD, w.DWORD, w.HANDLE)
        self._control = _api(kernel, 'DeviceIoControl', w.BOOL, w.HANDLE, w.DWORD, c.c_void_p,
                             w.DWORD, c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p)
        self._close = _api(kernel, 'CloseHandle', w.BOOL, w.HANDLE)
        # GENERIC_READ | GENERIC_WRITE, shared read/write, OPEN_EXISTING.
        self._handle = open_device(path, 0xC0000000, 3, None, 3, 0, None)
        if self._handle == c.c_void_p(-1).value:
            raise c.WinError(c.get_last_error())
        self._bytes_returned = w.DWORD()

    def write(self, shifted):
        # The vendor's HID driver exposes this flag separately from the DirectOutput page API.
        command = bytes((_SHIFT_INDICATOR, 0, 0, _SHIFT_ON if shifted else _SHIFT_OFF))
        if not self._control(self._handle, _X52_DISPLAY_IOCTL, command, len(command),
                             None, 0, c.byref(self._bytes_returned), None):
            raise c.WinError(c.get_last_error())

    def close(self):
        self._close(self._handle)


class _WindowsDisplay:
    _PAGE = 0

    def __init__(self, library, hid_path):
        callback = getattr(c, 'WINFUNCTYPE', c.CFUNCTYPE)
        on_device = callback(None, c.c_void_p, c.c_void_p)
        on_page = callback(None, c.c_void_p, c.c_uint32, c.c_bool, c.c_void_p)
        initialize = _bind(library, 'Initialize', c.c_wchar_p)
        self._deinitialize = _bind(library, 'Deinitialize')
        enumerate_devices = _bind(library, 'Enumerate', on_device, c.c_void_p)
        device_type = _bind(library, 'GetDeviceType', c.c_void_p, c.c_void_p)
        listen = _bind(library, 'RegisterPageCallback', c.c_void_p, on_page, c.c_void_p)
        self._add = _bind(library, 'AddPage', c.c_void_p, c.c_uint32, c.c_uint32)
        self._remove = _bind(library, 'RemovePage', c.c_void_p, c.c_uint32)
        self._write = _bind(library, 'SetString', c.c_void_p, c.c_uint32, c.c_uint32, c.c_uint32, c.c_wchar_p)
        self._device = None
        self._lines = None
        self._written_lines = None
        self._hid_path = hid_path
        self._shift = None
        self._shifted = None
        self.shift_warning = None
        self._restore_page = Event()
        self._active = Event()
        self._initialized = False
        self._has_page = False
        devices = []

        @on_device
        def found(handle, _context):
            identifier = (c.c_ubyte * 16)()
            if device_type(handle, identifier) == 0 and bytes(identifier) == _DIRECTOUTPUT_X52_PRO:
                devices.append(handle)

        @on_page
        def page_changed(_handle, page, active, _context):
            # DirectOutput calls from its own thread. The display worker writes.
            if page == self._PAGE:
                if active:
                    self._restore_page.set()
                    self._active.set()
                else:
                    self._active.clear()

        self._page_callback = page_changed
        _check(initialize(APP_NAME), tr('připojení k DirectOutput', 'connection to DirectOutput'))
        self._initialized = True
        try:
            _check(enumerate_devices(found, None), tr('vyhledání displeje', 'display detection'))
            if len(devices) != 1:
                raise OSError(tr('DirectOutput musí pro zápis na MFD najít právě jeden X52 Pro.',
                                 'DirectOutput must find exactly one X52 Pro to write to the MFD.'))
            self._device = devices[0]
            _check(listen(self._device, self._page_callback, None),
                   tr('registrace stránky displeje', 'display page registration'))
        except BaseException:
            self.close()
            raise

    def set_profile(self, name, mode='', shifted=False, *, control=''):
        if not self._initialized:
            return
        if name is None:
            self._lines = None
            self._written_lines = None
            if self._shift is not None and self._shifted:
                self._apply_shift(False)
            self._shifted = None
            self._active.clear()
            if self._has_page:
                _check(self._remove(self._device, self._PAGE), tr('odebrání stránky displeje', 'display page removal'))
                self._has_page = False
            return
        self._lines = _profile_lines(name, mode, control)
        if not self._has_page:
            _check(self._add(self._device, self._PAGE, 1), tr('vytvoření stránky displeje', 'display page creation'))
            self._has_page = True
            self._active.set()
        if shifted != self._shifted:
            # SHIFT is a device indicator, independent of the text page and its refreshes.
            self._shifted = shifted
            self._apply_shift(shifted)
        self.refresh()

    def refresh(self):
        if not self._lines or not self._has_page or not self._active.is_set():
            return False
        if self._restore_page.is_set():
            self._restore_page.clear()
            self._written_lines = None
        for index, line in enumerate(self._lines):
            if self._written_lines is not None and line == self._written_lines[index]:
                continue
            # The service may reject a write when another plugin's page is active.
            line = line.ljust(_LINE_WIDTH)
            result = self._write(self._device, self._PAGE, index, len(line), line)
            if result & 0xFFFFFFFF == _PAGE_NOT_ACTIVE:
                self._active.clear()
                self._written_lines = None
                return False
            _check(result, tr('zápis textu displeje', 'writing to the display'))
        self._written_lines = self._lines
        return self._active.is_set()

    def _apply_shift(self, shifted):
        try:
            if self._shift is None:
                if not self._hid_path:
                    raise OSError(tr('DirectInput neposkytl cestu k zařízení.',
                                     'DirectInput did not provide a device path.'))
                self._shift = _WindowsShift(self._hid_path)
            self._shift.write(shifted)
        except OSError as error:
            self.shift_warning = tr(f'Indikace SHIFT není dostupná. {error}', f'The SHIFT indicator is unavailable. {error}')
            if self._shift is not None:
                self._shift.close()
                self._shift = None
        else:
            self.shift_warning = None

    def close(self):
        if not self._initialized:
            return
        try:
            self.set_profile(None)
        except OSError:
            # An unplugged device has already lost its page.
            pass
        finally:
            if self._shift is not None:
                self._shift.close()
                self._shift = None
            self._initialized = False
            self._deinitialize()


def _usb_path():
    matches = []
    for entry in Path('/sys/bus/usb/devices').glob('*'):
        try:
            vendor = (entry / 'idVendor').read_text(encoding='ascii').strip()
            product = (entry / 'idProduct').read_text(encoding='ascii').strip()
            if (vendor, product) == ('06a3', '0762'):
                bus = int((entry / 'busnum').read_text(encoding='ascii'))
                number = int((entry / 'devnum').read_text(encoding='ascii'))
                matches.append(Path(f'/dev/bus/usb/{bus:03d}/{number:03d}'))
        except FileNotFoundError:
            continue
    if len(matches) != 1:
        raise OSError(tr('Pro zápis na MFD musí být připojený právě jeden X52 Pro.',
                         'Connect exactly one X52 Pro to write to the MFD.'))
    return matches[0]


class _LinuxDisplay:
    shift_warning = None

    def __init__(self, path):
        try:
            self._fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
        except PermissionError as exc:
            raise PermissionError(
                exc.errno,
                tr('MFD vyžaduje přístup k USB zařízení. Aktualizuj pravidla udev a znovu připoj X52 Pro.',
                   'The MFD requires USB device access. Update the udev rules and reconnect the X52 Pro.'),
            ) from exc
        try:
            # Recheck the descriptor in case the USB address was reused.
            descriptor = os.read(self._fd, 18)
            if descriptor[:2] != b'\x12\x01' or descriptor[8:12] != b'\xa3\x06\x62\x07':
                raise OSError(tr('USB zařízení displeje už neodpovídá X52 Pro.',
                                 'The display USB device no longer matches the X52 Pro.'))
        except BaseException:
            os.close(self._fd)
            raise
        self._lines = None
        self._shifted = None
        self._written = False

    def _control(self, index, value):
        import fcntl

        from .linux import IOC_READ, IOC_WRITE, _ioctl_number

        ioctl = _ioctl_number(IOC_READ | IOC_WRITE, 'U', 0, _USB_CONTROL.size)
        request = _USB_CONTROL.pack(0x40, 0x91, value, index, 0, 250, 0)
        fcntl.ioctl(self._fd, ioctl, bytearray(request))

    def set_profile(self, name, mode='', shifted=False, *, control=''):
        if self._fd is None or (name is None and not self._written):
            return
        lines = _profile_lines(name, mode, control) if name is not None else ('', '', '')
        if lines == self._lines and shifted == self._shifted:
            return
        self._written = True
        try:
            previous = self._lines or (None, None, None)
            for index, text, old_text in zip(_USB_LINES, lines, previous):
                if text == old_text:
                    continue
                self._control(index + 8, 0)
                encoded = text.encode('ascii')
                for pos in range(0, len(encoded), 2):
                    word = int.from_bytes(encoded[pos:pos + 2].ljust(2, b' '), 'little')
                    self._control(index, word)
            if shifted != self._shifted:
                self._control(_SHIFT_INDICATOR, _SHIFT_ON if shifted else _SHIFT_OFF)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EBUSY, errno.ENODEV, errno.EPERM):
                raise
            raise OSError(exc.errno, tr('Displej X52 Pro přes USB není dostupný.',
                                        'The X52 Pro display is unavailable over USB.')) from exc
        self._lines = lines
        self._shifted = shifted
        self._written = name is not None

    def refresh(self):
        # This transport writes directly to the hardware without pages.
        return self._written

    def close(self):
        if self._fd is None:
            return
        try:
            self.set_profile(None)
        except OSError:
            pass
        finally:
            fd, self._fd = self._fd, None
            os.close(fd)


def _open_transport(hid_path):
    if sys.platform == 'win32':
        return _WindowsDisplay(_directoutput(), hid_path)
    if sys.platform.startswith('linux'):
        return _LinuxDisplay(_usb_path())
    raise OSError(tr('Ovládání displeje X52 Pro na tomto systému není k dispozici.',
                     'X52 Pro display control is unavailable on this system.'))


class _ProfileDisplay:
    def __init__(self):
        self._condition = Condition()
        self._page = (None, '', '', False, None)
        self._changed = False
        self._error = None
        self._shown_name = None
        self._shift_warning = None
        self._closed = False
        self._worker = None

    def set_profile(self, name, mode='', shifted=False, *, control='', hid_path=None):
        with self._condition:
            page = (name, mode, control, shifted, hid_path)
            if self._closed or self._page == page:
                return False
            self._page = page
            self._changed = True
            self._error = None
            self._shown_name = None
            self._shift_warning = None
            if self._worker is None:
                self._worker = Thread(target=self._run, name='X52 Pro MFD', daemon=True)
                self._worker.start()
            self._condition.notify()
            return True

    def refresh(self):
        with self._condition:
            error, self._error = self._error, None
            warning = self._shift_warning
        if error is not None:
            raise error
        return warning

    @property
    def shown_profile(self):
        """Return the last profile acknowledged by the display transport."""
        with self._condition:
            return self._shown_name

    def close(self):
        with self._condition:
            self._closed = True
            self._shown_name = None
            self._condition.notify()
            worker = self._worker
        if worker is not None:
            # A driver service can take much longer to return than closing Tk.
            worker.join(timeout=0.3)

    def _run(self):
        transport = None
        transport_path = None
        retry_at = 0.0
        try:
            while True:
                with self._condition:
                    timeout = 0.25 if transport is not None else None
                    if transport is None and self._page[0] is not None:
                        timeout = max(0, retry_at - monotonic())
                    self._condition.wait_for(lambda: self._closed or self._changed, timeout=timeout)
                    if self._closed:
                        break
                    page, changed = self._page, self._changed
                    name, mode, control, shifted, hid_path = page
                    self._changed = False
                try:
                    if changed or transport is None:
                        if transport is not None and (name is None or transport_path != hid_path):
                            detached, transport = transport, None
                            detached.close()
                        if name is None:
                            continue
                        if transport is None:
                            if monotonic() < retry_at:
                                continue
                            transport = _open_transport(hid_path)
                            transport_path = hid_path
                        with self._condition:
                            if self._closed or self._changed:
                                continue
                        transport.set_profile(name, mode, shifted, control=control)
                    if transport is not None:
                        applied = transport.refresh()
                        with self._condition:
                            if not self._changed and not self._closed:
                                self._shown_name = name if applied else None
                                self._shift_warning = transport.shift_warning
                except OSError as error:
                    if transport is not None:
                        detached, transport = transport, None
                        try:
                            detached.close()
                        except OSError:
                            pass
                    retry_at = monotonic() + _DISPLAY_RETRY_INTERVAL
                    with self._condition:
                        if not self._changed and not self._closed:
                            self._error = error
                            self._shown_name = None
        finally:
            if transport is not None:
                try:
                    transport.close()
                except OSError:
                    pass


def open_display():
    """Create a display controller with nonblocking updates and deferred opening."""
    return _ProfileDisplay()
