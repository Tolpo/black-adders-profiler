"""Send axes and buttons through an installed vJoy driver."""

import ctypes as c
from ctypes import wintypes as w
from math import isfinite
import os
from pathlib import Path

from .i18n import tr


# Generic Desktop HID usages exposed by vJoy. Its second slider is named Dial.
_USAGES = {"X": 0x30, "Y": 0x31, "Z": 0x32, "Rx": 0x33, "Ry": 0x34,
           "Rz": 0x35, "Slider1": 0x36, "Slider2": 0x37}
_CONFIGURE_AXIS_NAMES = {"Slider1": "Slider (Slider1)", "Slider2": "Dial (Slider2)"}
_OWN, _FREE, _BUSY, _MISSING = range(4)


def _load_library():
    architecture = "x64" if c.sizeof(c.c_void_p) == 8 else "x86"
    folders = dict.fromkeys(os.environ.get(key) for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"))
    library = None
    for folder in folders:
        if not folder or not Path(folder).is_absolute():
            continue
        path = Path(folder) / "vJoy" / architecture / "vJoyInterface.dll"
        if path.is_file():
            try:
                library = c.CDLL(str(path))
            except OSError as error:
                raise OSError(tr(f"Nelze načíst rozhraní vJoy pro {architecture}: {error}",
                                 f"Could not load the vJoy interface for {architecture}: {error}")) from error
            break
    if library is None:
        raise OSError(tr("Virtuální osy vyžadují nainstalované vJoy s rozhraním vJoyInterface.dll.",
                         "Virtual axes require vJoy and its vJoyInterface.dll library."))

    _bind_functions(library, (
        ("vJoyEnabled", w.BOOL, ()),
        ("GetVJDStatus", c.c_int, (w.UINT,)),
        ("AcquireVJD", w.BOOL, (w.UINT,)),
        ("RelinquishVJD", None, (w.UINT,)),
        ("GetVJDAxisExist", w.BOOL, (w.UINT, w.UINT)),
        ("GetVJDAxisMin", w.BOOL, (w.UINT, w.UINT, c.POINTER(w.LONG))),
        ("GetVJDAxisMax", w.BOOL, (w.UINT, w.UINT, c.POINTER(w.LONG))),
        ("SetAxis", w.BOOL, (w.LONG, w.UINT, w.UINT)),
    ))
    return library


def _bind_functions(library, functions):
    for name, result, arguments in functions:
        try:
            function = getattr(library, name)
        except AttributeError as error:
            raise OSError(tr(f"Nainstalované rozhraní vJoy neobsahuje funkci {name}.",
                             f"The installed vJoy interface is missing the {name} function.")) from error
        function.restype = result
        function.argtypes = arguments


class WindowsVirtualAxes:
    """An exclusive vJoy feeder that resets its configured controls on close."""

    def __init__(self, device_id=1, axis_names=None, *, button_count=0):
        if type(device_id) is not int or not 1 <= device_id <= 16:
            raise ValueError(tr("Číslo zařízení vJoy musí být v rozsahu 1–16.",
                                "The vJoy device number must be between 1 and 16."))
        if type(button_count) is not int or not 0 <= button_count <= 39:
            raise ValueError(tr("Počet virtuálních tlačítek musí být od 0 do 39.",
                                "The virtual button count must be between 0 and 39."))
        requested = set(axis_names) if axis_names is not None else None
        if requested is not None and ((not requested and not button_count) or requested - _USAGES.keys()):
            raise ValueError(tr("Neplatný výběr výstupních os vJoy.", "Invalid selection of vJoy output axes."))

        self.device_id = device_id
        self._library = _load_library()
        self._ranges = {}
        self._values = {}
        self._button_count = button_count
        self._pressed_buttons = set(range(1, button_count + 1))
        self._uncertain_buttons = set()
        self._owned = False
        if not self._library.vJoyEnabled():
            raise OSError(tr("Ovladač vJoy není spuštěný.", "The vJoy driver is not running."))
        status = self._library.GetVJDStatus(device_id)
        if status in (_OWN, _BUSY):
            raise OSError(tr(f"Zařízení vJoy {device_id} už používá jiná instance mapování.",
                             f"Another instance is already using vJoy device {device_id}."))
        if status == _MISSING:
            raise OSError(tr(f"Povol zařízení {device_id} ve Configure vJoy.",
                             f"Enable device {device_id} in Configure vJoy."))
        if status != _FREE:
            raise OSError(tr(f"Stav zařízení vJoy {device_id} nelze určit.",
                             f"Could not determine the state of vJoy device {device_id}."))

        # The SDK returns a negative error code for absent axes despite the BOOL signature.
        available = {name for name, usage in _USAGES.items() if self._library.GetVJDAxisExist(device_id, usage) > 0}
        if requested is None:
            requested = available
        if missing := requested - available:
            names = ", ".join(_CONFIGURE_AXIS_NAMES.get(name, name) for name in _USAGES if name in missing)
            raise OSError(tr(f"Povol osy {names} pro zařízení {device_id} ve Configure vJoy.",
                             f"Enable axes {names} for device {device_id} in Configure vJoy."))
        if not requested and not button_count:
            raise OSError(tr(f"Zařízení vJoy {device_id} nemá povolené žádné osy.",
                             f"vJoy device {device_id} has no enabled axes."))
        if button_count:
            _bind_functions(self._library, (
                ("GetVJDButtonNumber", c.c_int, (w.UINT,)),
                ("SetBtn", w.BOOL, (w.BOOL, w.UINT, c.c_ubyte)),
            ))
            if self._library.GetVJDButtonNumber(device_id) < button_count:
                raise OSError(tr(f"V Configure vJoy nastav zařízení {device_id} alespoň {button_count} tlačítek.",
                                 f"Set at least {button_count} buttons for device {device_id} in Configure vJoy."))
        if not self._library.AcquireVJD(device_id):
            raise OSError(tr(f"Nepodařilo se získat zařízení vJoy {device_id}.",
                             f"Could not acquire vJoy device {device_id}."))
        self._owned = True

        try:
            self.update_buttons(())
            for name, usage in _USAGES.items():
                if name not in requested:
                    continue
                minimum, maximum = w.LONG(), w.LONG()
                if (not self._library.GetVJDAxisMin(device_id, usage, c.byref(minimum))
                        or not self._library.GetVJDAxisMax(device_id, usage, c.byref(maximum))
                        or minimum.value >= maximum.value):
                    raise OSError(tr(f"Nelze načíst rozsah osy {name} zařízení vJoy {device_id}.",
                                     f"Could not read the range of axis {name} on vJoy device {device_id}."))
                self._ranges[name] = (minimum.value, maximum.value)
            self.update({})
        except BaseException:
            try:
                self.close()
            except OSError:
                pass
            raise

    def update(self, axes):
        if not self._owned:
            return
        failed = []
        for name, (minimum, maximum) in self._ranges.items():
            value = axes.get(name, 0.0)
            value = max(-1.0, min(1.0, value)) if isfinite(value) else 0.0
            position = round(minimum + (value + 1.0) * (maximum - minimum) / 2.0)
            if self._values.get(name) == position:
                continue
            if self._library.SetAxis(position, self.device_id, _USAGES[name]):
                self._values[name] = position
            else:
                failed.append(name)
        if failed:
            axes = ", ".join(failed)
            raise OSError(tr(f"Zařízení vJoy {self.device_id} nepřijalo osy {axes}.",
                             f"vJoy device {self.device_id} rejected axes {axes}."))

    def update_buttons(self, buttons):
        if not self._owned:
            return
        pressed = {number for number in buttons if 1 <= number <= self._button_count}
        pending = (pressed ^ self._pressed_buttons) | self._uncertain_buttons
        failed = []
        for number in sorted(pending, key=lambda value: (value in pressed, value)):
            if not self._library.SetBtn(number in pressed, self.device_id, number):
                # The SDK can update its cached position before the device write fails.
                self._uncertain_buttons.add(number)
                failed.append(f"B{number:02}")
                continue
            self._uncertain_buttons.discard(number)
            if number in pressed:
                self._pressed_buttons.add(number)
            else:
                self._pressed_buttons.discard(number)
        if failed:
            names = ", ".join(failed)
            raise OSError(tr(f"Zařízení vJoy {self.device_id} nepřijalo tlačítka {names}.",
                             f"vJoy device {self.device_id} rejected buttons {names}."))

    def close(self):
        if self._owned:
            try:
                try:
                    self.update_buttons(())
                finally:
                    self.update({})
            finally:
                self._owned = False
                self._library.RelinquishVJD(self.device_id)
