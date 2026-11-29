"""Windows HOTAS input and scan-code keyboard output."""

from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from uuid import UUID

from .i18n import tr
from .keys import KEYS


_AXIS_NAMES = ("X", "Y", "Z", "Rx", "Ry", "Rz", "Slider1", "Slider2", "MicroX", "MicroY")


class _Guid(c.Structure):
    _fields_ = [("data1", w.DWORD), ("data2", w.WORD), ("data3", w.WORD), ("data4", w.BYTE * 8)]


class _DeviceInstance(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("instance", _Guid), ("product", _Guid), ("type", w.DWORD),
        ("instance_name", w.WCHAR * 260), ("product_name", w.WCHAR * 260),
        ("ff_driver", _Guid), ("usage_page", w.WORD), ("usage", w.WORD),
    ]


class _ObjectInstance(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("object_guid", _Guid), ("offset", w.DWORD),
        ("type", w.DWORD), ("flags", w.DWORD), ("name", w.WCHAR * 260),
        ("ff_max_force", w.DWORD), ("ff_resolution", w.DWORD),
        ("collection", w.WORD), ("designator", w.WORD), ("usage_page", w.WORD), ("usage", w.WORD),
        ("dimension", w.DWORD), ("exponent", w.WORD), ("report_id", w.WORD),
    ]


class _ObjectFormat(c.Structure):
    _fields_ = [("guid", c.POINTER(_Guid)), ("offset", w.DWORD), ("type", w.DWORD), ("flags", w.DWORD)]


class _DataFormat(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("object_size", w.DWORD), ("flags", w.DWORD),
        ("data_size", w.DWORD), ("object_count", w.DWORD), ("objects", c.POINTER(_ObjectFormat)),
    ]


class _PropertyHeader(c.Structure):
    _fields_ = [("size", w.DWORD), ("header_size", w.DWORD), ("object", w.DWORD), ("how", w.DWORD)]


class _Range(c.Structure):
    _fields_ = [("header", _PropertyHeader), ("minimum", w.LONG), ("maximum", w.LONG)]


class _GuidAndPath(c.Structure):
    _fields_ = [("header", _PropertyHeader), ("guid", _Guid), ("path", w.WCHAR * w.MAX_PATH)]


class _JoystickState(c.Structure):
    _fields_ = [("axes", w.LONG * len(_AXIS_NAMES)), ("hats", w.DWORD * 4), ("buttons", w.BYTE * 128)]


_DI_VERSION = 0x0800
_DI_GAME_CONTROLLERS = 4
_DI_ATTACHED_ONLY = 1
_DI_NONEXCLUSIVE_BACKGROUND = 0x02 | 0x08
_DI_ABSOLUTE_AXIS = 0x02
_DI_BUTTON = 0x0C
_DI_POV = 0x10
_DI_AXIS_ASPECT = 0x0F00
_DI_POSITION = 0x0100
_DI_RANGE_PROPERTY = 4
_DI_GUID_AND_PATH_PROPERTY = 12
_DI_BY_DEVICE = 0
_DI_BY_OFFSET = 1
_X52_PRO_PRODUCT_GUIDS = {0x076206A3}
_X52_START_CONTROL_PANEL_MODE = 0x22282C
_X52_STOP_CONTROL_PANEL_MODE = 0x222830

_AXIS_GUIDS = {
    0xA36D02E0: 0, 0xA36D02E1: 1, 0xA36D02E2: 2,
    0xA36D02F4: 3, 0xA36D02F5: 4, 0xA36D02E3: 5, 0xA36D02E4: 6,
}
# The throttle microstick uses Game Controls HID usages. Some DirectInput
# implementations give those objects the same type GUIDs as other axes.
_MICRO_AXIS_USAGES = {(0x05, 0x24): 8, (0x05, 0x26): 9}
_HAT_DIRECTIONS = ("up", "up-right", "right", "down-right", "down", "down-left", "left", "up-left")


def _api(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


def _method(pointer, index, *arguments, result=w.LONG):
    """Bind a DirectInput COM vtable slot with its implicit interface argument."""
    table = c.cast(pointer, c.POINTER(c.POINTER(c.c_void_p))).contents
    native = c.WINFUNCTYPE(result, c.c_void_p, *arguments)(table[index])
    return lambda *args: native(pointer, *args)


def _check(result, operation):
    if result < 0:
        raise OSError(f"DirectInput: {operation} (0x{result & 0xFFFFFFFF:08X}).")


def _release(pointer):
    _method(pointer, 2, result=w.ULONG)()  # IUnknown::Release


class _UnfilteredButtons:
    """Request the Logitech driver input used by the controller properties panel."""

    def __init__(self, path):
        kernel = c.WinDLL("kernel32", use_last_error=True)
        create = _api(kernel, "CreateFileW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD,
                      c.c_void_p, w.DWORD, w.DWORD, w.HANDLE)
        self._ioctl = _api(kernel, "DeviceIoControl", w.BOOL, w.HANDLE, w.DWORD, c.c_void_p,
                           w.DWORD, c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p)
        self._close = _api(kernel, "CloseHandle", w.BOOL, w.HANDLE)
        self._handle = create(path, 0xC0000000, 3, None, 3, 0, None)  # shared read/write, OPEN_EXISTING
        if self._handle == c.c_void_p(-1).value:
            raise c.WinError(c.get_last_error())
        if not self._request(_X52_START_CONTROL_PANEL_MODE):
            error = c.WinError(c.get_last_error())
            self._close(self._handle)
            raise error

    def _request(self, command):
        size = w.DWORD()
        return self._ioctl(self._handle, command, None, 0, None, 0, c.byref(size), None)

    def close(self):
        try:
            self._request(_X52_STOP_CONTROL_PANEL_MODE)
        finally:
            self._close(self._handle)


def _device_format(device):
    objects = []
    callback_type = c.WINFUNCTYPE(w.BOOL, c.POINTER(_ObjectInstance), c.c_void_p)

    @callback_type
    def collect(pointer, _):
        obj = pointer.contents
        objects.append((obj.type, obj.flags, obj.object_guid.data1, obj.usage_page, obj.usage))
        return 1

    enum_objects = _method(device, 4, callback_type, c.c_void_p, w.DWORD)
    _check(enum_objects(collect, None, 0), tr("Nelze načíst ovládací prvky", "Could not read the controls"))

    entries = []
    axes = set()
    hats = set()
    buttons = set()
    ordered = sorted(objects, key=lambda obj: (not (obj[3] == 9 and obj[4]), (obj[0] >> 8) & 0xFFFF))
    for obj_type, flags, guid, usage_page, usage in ordered:
        instance = (obj_type >> 8) & 0xFFFF
        kind = obj_type & 0xFF
        type_match = obj_type & 0xFFFFFF
        if kind == _DI_ABSOLUTE_AXIS and flags & _DI_AXIS_ASPECT in (0, _DI_POSITION):
            index = _MICRO_AXIS_USAGES.get((usage_page, usage))
            if index is None:
                index = _AXIS_GUIDS.get(guid)
            if index is None and usage_page == 1 and 0x30 <= usage <= 0x37:
                index = usage - 0x30
            # DirectInput uses one GUID for both slider positions.
            if index == 6 and index in axes:
                index = 7
            if index is None or index in axes:
                continue
            axes.add(index)
            offset = _JoystickState.axes.offset + index * c.sizeof(w.LONG)
            entries.append(_ObjectFormat(None, offset, type_match, flags & _DI_AXIS_ASPECT))
        elif kind & _DI_BUTTON:
            # HID button usages are one-based. Preserve gaps, including the mode selector.
            index = usage - 1 if usage_page == 9 and usage else instance
            if index >= 128 or index in buttons:
                continue
            buttons.add(index)
            entries.append(_ObjectFormat(None, _JoystickState.buttons.offset + index, type_match, 0))
        elif kind == _DI_POV and instance < 4:
            hats.add(instance)
            offset = _JoystickState.hats.offset + instance * c.sizeof(w.DWORD)
            entries.append(_ObjectFormat(None, offset, type_match, 0))

    if not entries:
        raise OSError(tr("DirectInput zpřístupnil zařízení X52 Pro bez ovládacích prvků.",
                         "DirectInput detected an X52 Pro with no controls."))
    native_entries = (_ObjectFormat * len(entries))(*entries)
    data_format = _DataFormat(
        c.sizeof(_DataFormat), c.sizeof(_ObjectFormat), 1,  # DIDF_ABSAXIS
        c.sizeof(_JoystickState), len(entries), native_entries,
    )
    set_format = _method(device, 11, c.POINTER(_DataFormat))
    _check(set_format(c.byref(data_format)), tr("Nelze nastavit formát vstupu", "Could not set the input format"))

    read_property = _method(device, 5, c.c_void_p, c.POINTER(_PropertyHeader))
    ranges = {}
    for index in sorted(axes):
        offset = _JoystickState.axes.offset + index * c.sizeof(w.LONG)
        limits = _Range(_PropertyHeader(c.sizeof(_Range), c.sizeof(_PropertyHeader), offset, _DI_BY_OFFSET))
        result = read_property(_DI_RANGE_PROPERTY, c.byref(limits.header))
        if result >= 0 and -(2 ** 31) < limits.minimum < limits.maximum < 2 ** 31 - 1:
            ranges[index] = (limits.minimum, limits.maximum)
        else:
            ranges[index] = (0, 65535)

    return data_format, ranges, tuple(sorted(hats)), tuple(sorted(buttons))


class WindowsJoystick:
    """Read the X52 Pro through DirectInput while leaving it available to games."""

    @classmethod
    def open(cls, *, unfiltered_buttons=True) -> WindowsJoystick | None:
        kernel = c.WinDLL("kernel32", use_last_error=True)
        get_module = _api(kernel, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)
        module = get_module(None)
        if not module:
            raise c.WinError(c.get_last_error())

        dinput = c.WinDLL("dinput8", use_last_error=True)
        create_direct_input = _api(
            dinput, "DirectInput8Create", w.LONG,
            w.HINSTANCE, w.DWORD, c.POINTER(_Guid), c.POINTER(c.c_void_p), c.c_void_p,
        )
        iid = _Guid.from_buffer_copy(UUID("bf798031-483a-4da2-aa99-5d64ed369700").bytes_le)
        interface = c.c_void_p()
        _check(create_direct_input(module, _DI_VERSION, c.byref(iid), c.byref(interface), None),
               tr("Inicializace DirectInput selhala", "DirectInput initialization failed"))

        devices = []
        callback_type = c.WINFUNCTYPE(w.BOOL, c.POINTER(_DeviceInstance), c.c_void_p)

        @callback_type
        def find_device(pointer, _):
            item = pointer.contents
            if item.product.data1 not in _X52_PRO_PRODUCT_GUIDS:
                return 1
            guid = _Guid.from_buffer_copy(item.instance)
            devices.append((guid, item.product_name.strip() or "X52 Pro"))
            return 0

        device = c.c_void_p()
        try:
            enum_devices = _method(interface, 4, w.DWORD, callback_type, c.c_void_p, w.DWORD)
            _check(enum_devices(_DI_GAME_CONTROLLERS, find_device, None, _DI_ATTACHED_ONLY),
                   tr("Vyhledávání herních ovladačů selhalo", "Game controller detection failed"))
            if not devices:
                return None
            guid, name = devices[0]
            create_device = _method(interface, 3, c.POINTER(_Guid), c.POINTER(c.c_void_p), c.c_void_p)
            _check(create_device(c.byref(guid), c.byref(device), None),
                   tr("Nelze otevřít X52 Pro", "Could not open the X52 Pro"))
            joystick = cls(device, interface, name)
            # The instance now owns both COM objects.
            device = interface = None
            try:
                joystick._initialize(module, unfiltered_buttons)
            except BaseException:
                joystick.close()
                raise
            return joystick
        finally:
            if device:
                _release(device)
            if interface:
                _release(interface)

    def __init__(self, device, interface, name):
        self.name = name
        self._device = device
        self._interface = interface
        self._window = None
        self._unfiltered_buttons = None
        self._state = _JoystickState()
        self._state_size = c.sizeof(_JoystickState)
        self._poll = _method(device, 25)
        self._acquire = _method(device, 7)
        self._read_state = _method(device, 9, w.DWORD, c.c_void_p)

    def _initialize(self, module, unfiltered_buttons):
        self._data_format, self._ranges, self._hats, self._buttons = _device_format(self._device)
        read_property = _method(self._device, 5, c.c_void_p, c.POINTER(_PropertyHeader))
        hid = _GuidAndPath(_PropertyHeader(c.sizeof(_GuidAndPath), c.sizeof(_PropertyHeader), 0, _DI_BY_DEVICE))
        self.hid_path = None
        if read_property(_DI_GUID_AND_PATH_PROPERTY, c.byref(hid.header)) >= 0:
            self.hid_path = hid.path or None

        # DirectInput requires a top-level window that belongs to this process.
        user32 = c.WinDLL("user32", use_last_error=True)
        create_window = _api(
            user32, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
            c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p,
        )
        self._destroy_window = _api(user32, "DestroyWindow", w.BOOL, w.HWND)
        self._window = create_window(
            0, "STATIC", "Black Adders Profiler", 0x80000000,  # WS_POPUP, without WS_VISIBLE
            0, 0, 0, 0, None, None, module, None,
        )
        if not self._window:
            raise c.WinError(c.get_last_error())

        set_cooperative = _method(self._device, 13, w.HWND, w.DWORD)
        _check(set_cooperative(self._window, _DI_NONEXCLUSIVE_BACKGROUND),
               tr("Nelze číst X52 Pro na pozadí", "Could not read the X52 Pro in the background"))
        _check(self._acquire(), tr("Přístup k X52 Pro selhal", "Could not access the X52 Pro"))
        if unfiltered_buttons and self.hid_path and not self.read()[0].intersection((28, 29, 30)):
            try:
                self._unfiltered_buttons = _UnfilteredButtons(self.hid_path)
            except OSError:
                # Generic HID and some driver versions already expose their own button reports.
                pass

    def read(self) -> tuple[frozenset[int], dict[str, float], tuple[str, ...]]:
        if not self._device:
            raise OSError(tr("Ovladač X52 Pro je zavřený.", "The X52 Pro device is closed."))

        result = self._poll()
        if result >= 0:
            result = self._read_state(self._state_size, c.byref(self._state))
        if result < 0:
            _check(self._acquire(), tr("X52 Pro je odpojený nebo nedostupný", "The X52 Pro is disconnected or unavailable"))
            read_error = tr("Čtení X52 Pro selhalo", "Could not read the X52 Pro")
            _check(self._poll(), read_error)
            _check(self._read_state(self._state_size, c.byref(self._state)), read_error)

        buttons = frozenset(index + 1 for index in self._buttons if self._state.buttons[index] & 0x80)
        axes = {}
        for index, (low, high) in self._ranges.items():
            value = (self._state.axes[index] - low) / (high - low) * 2 - 1
            axes[_AXIS_NAMES[index]] = max(-1.0, min(1.0, value))

        hats = tuple(
            _hat_direction(self._state.hats[index]) if index in self._hats else "neutral"
            for index in range(max(self._hats, default=-1) + 1)
        )
        return buttons, axes, hats

    def close(self) -> None:
        if self._unfiltered_buttons is not None:
            buttons, self._unfiltered_buttons = self._unfiltered_buttons, None
            buttons.close()
        if self._device:
            _method(self._device, 8)()  # IDirectInputDevice8W::Unacquire
            _release(self._device)
            self._device = None
        if self._interface:
            _release(self._interface)
            self._interface = None
        if self._window:
            self._destroy_window(self._window)
            self._window = None


def _hat_direction(value):
    if value & 0xFFFF == 0xFFFF:
        return "neutral"
    return _HAT_DIRECTIONS[((value + 2250) // 4500) % len(_HAT_DIRECTIONS)]


class _KeyboardInput(c.Structure):
    _fields_ = [
        ("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD),
        ("time", w.DWORD), ("extra", c.c_size_t),
    ]


class _MouseInput(c.Structure):
    _fields_ = [
        ("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD),
        ("flags", w.DWORD), ("time", w.DWORD), ("extra", c.c_size_t),
    ]


class _InputPayload(c.Union):
    # The larger mouse member determines the total INPUT size expected by SendInput.
    _fields_ = [("keyboard", _KeyboardInput), ("mouse", _MouseInput)]


class _Input(c.Structure):
    _fields_ = [("type", w.DWORD), ("payload", _InputPayload)]


class WindowsKeyboard:
    def __init__(self):
        self._send_input = c.WinDLL("user32", use_last_error=True).SendInput
        self._send_input.argtypes = (w.UINT, c.POINTER(_Input), c.c_int)
        self._send_input.restype = w.UINT
        self._held: dict[str, None] = {}

    def send(self, key: str, pressed: bool) -> None:
        scan_code, _ = KEYS[key]
        flags = 0x0008  # KEYEVENTF_SCANCODE
        virtual_key = 0
        if key == "Pause":
            # Pause is an E1 sequence, whereas KEYEVENTF_EXTENDEDKEY only sends E0.
            virtual_key, scan_code, flags = 0x13, 0, 0  # VK_PAUSE
        if scan_code & 0xFF00 == 0xE000:
            flags |= 0x0001  # KEYEVENTF_EXTENDEDKEY
        if not pressed:
            flags |= 0x0002  # KEYEVENTF_KEYUP

        event = _Input()
        event.type = 1  # INPUT_KEYBOARD
        event.payload.keyboard = _KeyboardInput(virtual_key, scan_code & 0xFF, flags, 0, 0)
        self._emit(event)
        if pressed:
            self._held[key] = None
        else:
            self._held.pop(key, None)

    def scroll(self, detents: int) -> None:
        event = _Input()  # INPUT_MOUSE
        event.payload.mouse = _MouseInput(0, 0, detents * 120, 0x0800, 0, 0)  # MOUSEEVENTF_WHEEL
        self._emit(event)

    def _emit(self, event):
        c.set_last_error(0)
        if self._send_input(1, c.byref(event), c.sizeof(event)) != 1:
            error = c.get_last_error()
            if error:
                raise c.WinError(error)
            raise OSError(tr("Windows odmítl odeslat vstup do aktivní aplikace.",
                             "Windows refused to send input to the active application."))

    def close(self) -> None:
        error = None
        for key in reversed(tuple(self._held)):
            try:
                self.send(key, False)
            except OSError as exc:
                if error is None:
                    error = exc
        if error is not None:
            raise error
