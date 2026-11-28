"""Analog joystick output through an installed vJoy driver."""

import ctypes as c
from ctypes import wintypes as w
from math import isfinite
import os
from pathlib import Path

from .i18n import tr


# Generic Desktop HID usages exposed by vJoy. Its second slider is named Dial.
_USAGES = {"X": 0x30, "Y": 0x31, "Z": 0x32, "Rx": 0x33, "Ry": 0x34,
           "Rz": 0x35, "Slider1": 0x36, "Slider2": 0x37}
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

    functions = (
        ("vJoyEnabled", w.BOOL, ()),
        ("GetVJDStatus", c.c_int, (w.UINT,)),
        ("AcquireVJD", w.BOOL, (w.UINT,)),
        ("RelinquishVJD", None, (w.UINT,)),
        ("GetVJDAxisExist", w.BOOL, (w.UINT, w.UINT)),
        ("GetVJDAxisMin", w.BOOL, (w.UINT, w.UINT, c.POINTER(w.LONG))),
        ("GetVJDAxisMax", w.BOOL, (w.UINT, w.UINT, c.POINTER(w.LONG))),
        ("SetAxis", w.BOOL, (w.LONG, w.UINT, w.UINT)),
    )
    for name, result, arguments in functions:
        try:
            function = getattr(library, name)
        except AttributeError as error:
            raise OSError(tr(f"Nainstalované rozhraní vJoy neobsahuje funkci {name}.",
                             f"The installed vJoy interface is missing the {name} function.")) from error
        function.restype = result
        function.argtypes = arguments
    return library


class WindowsVirtualAxes:
    """An exclusive vJoy feeder that resets its configured axes on close."""

    def __init__(self, device_id=1, axis_names=None):
        if type(device_id) is not int or not 1 <= device_id <= 16:
            raise ValueError(tr("Číslo zařízení vJoy musí být v rozsahu 1–16.",
                                "The vJoy device number must be between 1 and 16."))
        requested = set(axis_names) if axis_names is not None else None
        if requested is not None and (not requested or requested - _USAGES.keys()):
            raise ValueError(tr("Neplatný výběr výstupních os vJoy.", "Invalid selection of vJoy output axes."))

        self.device_id = device_id
        self._library = _load_library()
        self._ranges = {}
        self._values = {}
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
            names = ", ".join(name for name in _USAGES if name in missing)
            raise OSError(tr(f"Povol osy {names} pro zařízení {device_id} ve Configure vJoy.",
                             f"Enable axes {names} for device {device_id} in Configure vJoy."))
        if not requested:
            raise OSError(tr(f"Zařízení vJoy {device_id} nemá povolené žádné osy.",
                             f"vJoy device {device_id} has no enabled axes."))
        if not self._library.AcquireVJD(device_id):
            raise OSError(tr(f"Nepodařilo se získat zařízení vJoy {device_id}.",
                             f"Could not acquire vJoy device {device_id}."))
        self._owned = True

        try:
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
            self._owned = False
            self._library.RelinquishVJD(device_id)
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

    def close(self):
        if self._owned:
            try:
                self.update({})
            finally:
                self._owned = False
                self._library.RelinquishVJD(self.device_id)
