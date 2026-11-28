"""Optional native DirectInput layout and dedicated Saitek mouse control."""

from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
from subprocess import list2cmdline
import tempfile
from contextlib import contextmanager
from time import sleep
from uuid import UUID
import winreg

from .i18n import tr
from .windows import _Guid, _api


_KEY = (
    r"System\CurrentControlSet\Control\MediaProperties\PrivateProperties"
    r"\Joystick\OEM\VID_06A3&PID_0762\Axes"
)
_NAMES = ("", "Attributes")
# Layout supplied by Alexandre Simoes Tavares (MIT). Other registry data is
# preserved here; the source .reg replaces the entire Axes tree.
_LAYOUT = (
    ("X", 1, 0x30), ("Y", 1, 0x31), ("Throttle", 1, 0x32),
    ("Bottom Rotary", 1, 0x33), ("Top Rotary", 1, 0x34),
    ("Ministick X", 5, 0x24), ("Ministick Y", 5, 0x26),
    ("Slider", 1, 0x36), ("Rudder", 1, 0x35),
)
_TARGET = tuple(
    ((title, winreg.REG_SZ), (bytes((1, 0x81, 0, 0, page, 0, usage, 0)), winreg.REG_BINARY))
    for title, page, usage in _LAYOUT
)
_MOUSE_CLASS = _Guid.from_buffer_copy(UUID("4d36e96f-e325-11ce-bfc1-08002be10318").bytes_le)


def _read_layout():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _KEY):
            pass
    except FileNotFoundError:
        return False, (None,) * len(_TARGET)

    values = []
    for index in range(len(_TARGET)):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{_KEY}\\{index}") as key:
                slot = []
                for name in _NAMES:
                    try:
                        slot.append(winreg.QueryValueEx(key, name))
                    except FileNotFoundError:
                        slot.append(None)
                values.append(tuple(slot))
        except FileNotFoundError:
            values.append(None)
    return True, tuple(values)


def native_mapping_status(backup_path=None):
    """Return installed, partial or not-installed for the supplied X52 Pro layout."""
    _, values = _read_layout()
    if values == _TARGET:
        return "installed"
    if backup_path is not None and Path(backup_path).is_file():
        return "partial"
    if any(values[index] and values[index][1] == _TARGET[index][1] for index in (5, 6)):
        return "partial"
    return "not-installed"


def _delete_if_empty(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            children, values, _ = winreg.QueryInfoKey(key)
        if not children and not values:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        pass


def _write_layout(layout):
    root_present, slots = layout
    if root_present:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _KEY):
            pass
    for index, values in enumerate(slots):
        path = f"{_KEY}\\{index}"
        if values is None:
            try:
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE)
            except FileNotFoundError:
                continue
        else:
            key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, path)
        with key:
            for name, setting in zip(_NAMES, values or (None, None)):
                if setting is None:
                    try:
                        winreg.DeleteValue(key, name)
                    except FileNotFoundError:
                        pass
                else:
                    value, value_type = setting
                    winreg.SetValueEx(key, name, 0, value_type, value)
        if values is None:
            _delete_if_empty(path)
    if not root_present:
        _delete_if_empty(_KEY)


def _json_default(value):
    if isinstance(value, bytes):
        return {"hex": value.hex()}
    raise TypeError(tr("Neznámý formát hodnoty registru.", "Unknown registry value format."))


def _json_object(value):
    if set(value) == {"hex"}:
        return bytes.fromhex(value["hex"])
    return value


def _save_backup(path, layout):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".x52-axes-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump({"version": 1, "layout": layout}, file, default=_json_default)
            file.flush()
            os.fsync(file.fileno())
        os.rename(temporary, path)  # On Windows this also refuses to replace an existing backup.
    finally:
        Path(temporary).unlink(missing_ok=True)


def _load_backup(path):
    try:
        with path.open(encoding="utf-8") as file:
            backup = json.load(file, object_hook=_json_object)
        present, slots = backup["layout"]
        if backup["version"] != 1 or type(present) is not bool or len(slots) != len(_TARGET):
            raise ValueError
        if any(slot is not None and (not isinstance(slot, list) or len(slot) != len(_NAMES)) for slot in slots):
            raise ValueError
        if any(value is not None and (not isinstance(value, list) or len(value) != 2
                   or type(value[1]) is not int or not isinstance(value[0], (int, str, bytes, list, type(None))))
               for slot in slots if slot is not None for value in slot):
            raise ValueError
        return present, tuple(
            None if slot is None else tuple(None if value is None else tuple(value) for value in slot)
            for slot in slots
        )
    except (KeyError, TypeError, ValueError) as error:
        raise OSError(tr("Záloha původního mapování os X52 Pro je neplatná.",
                         "The original X52 Pro axis mapping backup is invalid.")) from error


@contextmanager
def _layout_lock():
    kernel = c.WinDLL("kernel32", use_last_error=True)
    create = _api(kernel, "CreateMutexW", w.HANDLE, c.c_void_p, w.BOOL, w.LPCWSTR)
    wait = _api(kernel, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
    release = _api(kernel, "ReleaseMutex", w.BOOL, w.HANDLE)
    close = _api(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    mutex = create(None, False, r"Local\BlackAddersProfiler.X52ProAxes")
    if not mutex:
        raise c.WinError(c.get_last_error())
    try:
        if wait(mutex, 3000) not in (0, 0x80):  # WAIT_OBJECT_0 or WAIT_ABANDONED
            raise OSError(tr("Mapování os X52 Pro právě mění jiná instance aplikace.",
                             "Another instance of the app is changing the X52 Pro axis mapping."))
        try:
            yield
        finally:
            release(mutex)
    finally:
        close(mutex)


def _check_unchanged(before, current):
    empty = (None,) * len(_NAMES)
    for original, active, supplied in zip(before[1], current[1], _TARGET):
        if any(value not in (initial, installed) for initial, value, installed in
               zip(original or empty, active or empty, supplied)):
            raise OSError(tr("Mapování os se po vytvoření zálohy změnilo. Záloha zůstala zachována.",
                             "The axis mapping changed after the backup was created. The backup was kept."))


def _replace_layout(before, after):
    try:
        _write_layout(after)
        present, slots = _read_layout()
        if (after[0] and not present or any(
            actual not in (None, (None, None)) if expected is None else actual != expected
            for actual, expected in zip(slots, after[1])
        )):
            raise OSError(tr("Nové mapování os X52 Pro nelze ověřit.",
                             "Could not verify the new X52 Pro axis mapping."))
    except (OSError, TypeError, ValueError, OverflowError) as error:
        _write_layout(before)
        if isinstance(error, OSError):
            raise
        raise OSError(tr("Mapování obsahuje neplatnou hodnotu registru.",
                         "The axis mapping contains an invalid registry value.")) from error


def install_native_mapping(backup_path):
    """Back up the current two per-slot values and install the supplied layout."""
    path = Path(backup_path)
    with _layout_lock():
        current = _read_layout()
        if current[1] == _TARGET:
            return False
        if path.exists():
            _check_unchanged(_load_backup(path), current)
        else:
            _save_backup(path, current)
        _replace_layout(current, (True, _TARGET))
        return True


def restore_native_mapping(backup_path):
    """Restore a layout backed up by this application, leaving other data alone."""
    path = Path(backup_path)
    with _layout_lock():
        if not path.is_file():
            return False
        original = _load_backup(path)
        current = _read_layout()
        _check_unchanged(original, current)
        _replace_layout(current, original)
        path.unlink()
        return True


class _DeviceInformation(c.Structure):
    _fields_ = [("size", w.DWORD), ("class_guid", _Guid), ("devinst", w.DWORD), ("reserved", c.c_size_t)]


def _mouse_device():
    setup = c.WinDLL("setupapi", use_last_error=True)
    config = c.WinDLL("cfgmgr32", use_last_error=True)
    data_pointer = c.POINTER(_DeviceInformation)
    get_set = _api(setup, "SetupDiGetClassDevsW", w.HANDLE, c.POINTER(_Guid), w.LPCWSTR, w.HWND, w.DWORD)
    enum = _api(setup, "SetupDiEnumDeviceInfo", w.BOOL, w.HANDLE, w.DWORD, data_pointer)
    close = _api(setup, "SetupDiDestroyDeviceInfoList", w.BOOL, w.HANDLE)
    get_id = _api(setup, "SetupDiGetDeviceInstanceIdW", w.BOOL, w.HANDLE, data_pointer,
                  w.LPWSTR, w.DWORD, c.POINTER(w.DWORD))
    get_status = _api(config, "CM_Get_DevNode_Status", w.DWORD, c.POINTER(w.DWORD),
                      c.POINTER(w.DWORD), w.DWORD, w.DWORD)
    get_parent = _api(config, "CM_Get_Parent", w.DWORD, c.POINTER(w.DWORD), w.DWORD, w.DWORD)
    get_parent_id = _api(config, "CM_Get_Device_IDW", w.DWORD, w.DWORD, w.LPWSTR, w.DWORD, w.DWORD)

    devices = get_set(c.byref(_MOUSE_CLASS), None, None, 2)  # DIGCF_PRESENT
    if devices == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    matches = []
    try:
        for index in range(1024):
            info = _DeviceInformation(size=c.sizeof(_DeviceInformation))
            if not enum(devices, index, c.byref(info)):
                error = c.get_last_error()
                if error != 259:  # ERROR_NO_MORE_ITEMS
                    raise c.WinError(error)
                break
            identifier = c.create_unicode_buffer(256)
            if not get_id(devices, c.byref(info), identifier, len(identifier), None):
                raise c.WinError(c.get_last_error())
            if not identifier.value.casefold().startswith("hid\\saitekmouse\\"):
                continue
            parent = w.DWORD()
            parent_id = c.create_unicode_buffer(256)
            if get_parent(c.byref(parent), info.devinst, 0) or get_parent_id(parent, parent_id, len(parent_id), 0):
                continue
            if not parent_id.value.casefold().startswith(("lsaitekmagicbus\\saitekmouse\\", "saitekmagicbus\\saitekmouse\\")):
                continue
            status, problem = w.DWORD(), w.DWORD()
            if get_status(c.byref(status), c.byref(problem), info.devinst, 0) != 0:
                raise OSError(tr("Nelze zjistit stav myšího zařízení Saitek.",
                                 "Could not determine the state of the Saitek mouse device."))
            if status.value & 8:  # DN_STARTED
                state = "enabled"
            elif status.value & 0x400 and problem.value == 22:  # DN_HAS_PROBLEM, CM_PROB_DISABLED
                state = "disabled"
            else:
                state = "unavailable"
            matches.append((identifier.value, state))
    finally:
        close(devices)

    if len(matches) > 1:
        raise OSError(tr("Windows hlásí víc myších zařízení Saitek. Nelze bezpečně vybrat jedno.",
                         "Windows reports multiple Saitek mouse devices. Could not identify the correct one."))
    return matches[0] if matches else None


def x52_mouse_status():
    """Status of the known separate Saitek pointer emulation device."""
    device = _mouse_device()
    return device[1] if device else "missing"


class _ShellExecuteInfo(c.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("fMask", w.ULONG), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR),
        ("lpFile", w.LPCWSTR), ("lpParameters", w.LPCWSTR), ("lpDirectory", w.LPCWSTR),
        ("nShow", c.c_int), ("hInstApp", w.HINSTANCE), ("lpIDList", c.c_void_p),
        ("lpClass", w.LPCWSTR), ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD),
        ("hIconOrMonitor", w.HANDLE), ("hProcess", w.HANDLE),
    ]


def windows_system_directory():
    kernel = c.WinDLL("kernel32", use_last_error=True)
    get_dir = _api(kernel, "GetSystemDirectoryW", w.UINT, w.LPWSTR, w.UINT)
    directory = c.create_unicode_buffer(32768)
    if not 0 < get_dir(directory, len(directory)) < len(directory):
        raise OSError(tr("Nelze najít systémovou složku Windows.", "The Windows system directory was not found."))
    return Path(directory.value)


def run_elevated(executable, arguments=(), *, show=True, timeout=None):
    """Launch a known executable through UAC and return its exit code."""
    shell = c.WinDLL("shell32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    ole = c.WinDLL("ole32")
    execute = _api(shell, "ShellExecuteExW", w.BOOL, c.POINTER(_ShellExecuteInfo))
    wait = _api(kernel, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
    get_code = _api(kernel, "GetExitCodeProcess", w.BOOL, w.HANDLE, c.POINTER(w.DWORD))
    close = _api(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    initialize = _api(ole, "CoInitializeEx", w.LONG, c.c_void_p, w.DWORD)
    uninitialize = _api(ole, "CoUninitialize", None)

    info = _ShellExecuteInfo(
        cbSize=c.sizeof(_ShellExecuteInfo), fMask=0x40 | 0x100, lpVerb="runas",
        lpFile=str(executable), lpParameters=list2cmdline(arguments) if arguments else None, nShow=1 if show else 0,
    )  # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC; UAC remains visible.
    com_initialized = initialize(None, 2 | 4) >= 0
    try:
        if not execute(c.byref(info)):
            raise c.WinError(c.get_last_error())
        if not info.hProcess:
            raise OSError(tr("Nelze ověřit dokončení systémové operace.", "Could not verify the system operation."))
        try:
            result = wait(info.hProcess, 0xFFFFFFFF if timeout is None else timeout)
            if result == 258:  # WAIT_TIMEOUT
                raise TimeoutError(tr("Systémová operace zatím neskončila.", "The system operation has not finished."))
            if result != 0:
                raise c.WinError(c.get_last_error())
            code = w.DWORD()
            if not get_code(info.hProcess, c.byref(code)):
                raise c.WinError(c.get_last_error())
            return code.value
        finally:
            close(info.hProcess)
    finally:
        if com_initialized:
            uninitialize()


def _change_mouse_device(identifier, enabled):
    if any(character in identifier for character in ('"', '\r', '\n')):
        raise OSError(tr("Neplatný identifikátor myšího zařízení Saitek.", "Invalid Saitek mouse device ID."))
    arguments = ("/enable-device" if enabled else "/disable-device", identifier)
    try:
        code = run_elevated(windows_system_directory() / "pnputil.exe", arguments, show=False, timeout=30_000)
    except TimeoutError as error:
        raise OSError(tr("Windows zatím nedokončil změnu emulované myši Saitek. Zkontroluj stav zařízení.",
                         "Windows is still changing the emulated Saitek mouse. Check the device status.")) from error
    except OSError as error:
        if getattr(error, "winerror", None) == 1223:
            raise OSError(tr("Změna myšího zařízení Saitek byla zrušena.",
                             "The change to the Saitek mouse device was canceled.")) from error
        raise
    if code == 3010:  # ERROR_SUCCESS_REBOOT_REQUIRED
        raise OSError(tr("Windows vyžaduje restart k dokončení změny myšího zařízení Saitek.",
                         "Restart Windows to complete the change to the Saitek mouse device."))
    if code:
        raise OSError(tr("Windows zařízení Saitek nezměnil (PnPUtil {code}).",
                         "Windows could not change the Saitek device (PnPUtil {code}).").format(code=code))


def set_x52_mouse_enabled(enabled):
    """Toggle the one identified Saitek pointer device through normal Windows UAC."""
    if type(enabled) is not bool:
        raise TypeError(tr("Stav myši musí být ano nebo ne.", "The mouse state must be enabled or disabled."))
    device = _mouse_device()
    desired = "enabled" if enabled else "disabled"
    if device is None or device[1] == "unavailable":
        raise OSError(tr("Samostatné myší zařízení Saitek nebylo nalezeno v použitelném stavu.",
                         "The separate Saitek mouse device is unavailable."))
    identifier, state = device
    if state == desired:
        return False
    _change_mouse_device(identifier, enabled)
    for _ in range(10):
        updated = _mouse_device()
        if updated and updated[0].casefold() == identifier.casefold() and updated[1] == desired:
            return True
        sleep(0.2)
    raise OSError(tr("Změnu stavu myšího zařízení Saitek nelze ověřit.",
                     "Could not verify the new state of the Saitek mouse device."))
