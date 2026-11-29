"""Activate an X52 Pro SST profile through the Windows DirectOutput SDK."""

import ctypes as c
from pathlib import Path
import subprocess
import sys

from . import APP_NAME
from . import mfd
from .i18n import language, set_language, tr


_ROOT = Path(__file__).resolve().parents[1]
_TIMEOUT = 15
_FAILED = 3
_STATE_UNKNOWN = 4


class SstProfileError(OSError):
    """An SST failure with an indication that the active profile may have changed."""

    def __init__(self, message, *, state_unknown=False):
        super().__init__(message)
        self.state_unknown = state_unknown


def _validate_path(path):
    if path is not None and (not path.is_absolute() or path.suffix.casefold() != ".pr0" or not path.is_file()):
        raise SstProfileError(tr("Vyber existující profil Logitech s příponou .pr0 a úplnou cestou.",
                                 "Choose an existing Logitech .pr0 profile with a full path."))


def set_profile(path: Path | None) -> None:
    """Activate the requested SST file, or clear the active SST profile."""
    if sys.platform != "win32":
        raise SstProfileError(tr("Profily Logitech SST lze aktivovat pouze ve Windows.",
                                 "Logitech SST profiles can only be activated on Windows."))
    _validate_path(path)
    executable = Path(sys.executable)
    if executable.name.casefold() == "pythonw.exe":
        console = executable.with_name("python.exe")
        if console.is_file():
            executable = console

    # DirectOutput initialization is process-wide. The MFD owns its own client.
    command = [str(executable), "-E", "-s", "-B", "-X", "utf8", "-m", "black_adders.sst_windows", language()]
    if path is not None:
        command.append(str(path))
    try:
        result = subprocess.run(command, cwd=_ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=_TIMEOUT)
    except subprocess.TimeoutExpired as error:
        raise SstProfileError(
            tr("DirectOutput neodpověděl včas. Zkontroluj službu DirectOutput a připojení X52 Pro.",
               "DirectOutput timed out. Check the DirectOutput service and the X52 Pro connection."),
            state_unknown=True) from error
    except OSError as error:
        raise SstProfileError(tr(f"Pomocný proces Logitech SST se nepodařilo spustit. {error}",
                                 f"Could not start the Logitech SST helper. {error}")) from error
    if result.returncode:
        message = result.stderr.strip() if result.returncode in (_FAILED, _STATE_UNKNOWN) else ""
        if not message:
            message = tr(f"Pomocný proces Logitech SST skončil s kódem {result.returncode}. Ověř aktivní profil na X52 Pro.",
                         f"The Logitech SST helper exited with code {result.returncode}. Check the active profile on the X52 Pro.")
        raise SstProfileError(message, state_unknown=result.returncode != _FAILED)


def _check_result(result, message, *, state_unknown=False):
    if result != 0:
        raise SstProfileError(f"{message} (0x{result & 0xFFFFFFFF:08X})", state_unknown=state_unknown)


def _apply_profile(path, library):
    callback = getattr(c, "WINFUNCTYPE", c.CFUNCTYPE)
    on_device = callback(None, c.c_void_p, c.c_void_p)
    initialize = mfd._bind(library, "Initialize", c.c_wchar_p)
    deinitialize = mfd._bind(library, "Deinitialize")
    enumerate_devices = mfd._bind(library, "Enumerate", on_device, c.c_void_p)
    device_type = mfd._bind(library, "GetDeviceType", c.c_void_p, c.c_void_p)
    activate = mfd._bind(library, "SetProfile", c.c_void_p, c.c_uint32, c.c_wchar_p)
    devices = []

    @on_device
    def found(handle, _context):
        identifier = (c.c_ubyte * 16)()
        if device_type(handle, identifier) == 0 and bytes(identifier) == mfd._DIRECTOUTPUT_X52_PRO:
            devices.append(handle)

    _check_result(initialize(f"{APP_NAME} SST"),
                  tr("DirectOutput se nepodařilo spustit. Zkontroluj službu DirectOutput od Logitech.",
                     "Could not initialize DirectOutput. Check the Logitech DirectOutput service."))
    cleanup_error = None
    try:
        _check_result(enumerate_devices(found, None),
                      tr("DirectOutput nedokázal vyhledat zařízení. Zkontroluj připojení X52 Pro.",
                         "DirectOutput could not enumerate devices. Check the X52 Pro connection."))
        if not devices and path is None:
            return
        if len(devices) != 1:
            raise SstProfileError(tr("Pro změnu profilu připoj právě jeden X52 Pro s ovladačem Logitech.",
                                     "Connect exactly one X52 Pro with the Logitech driver to change a profile."))
        filename = str(path) if path is not None else None
        length = len(filename.encode("utf-16-le", errors="surrogatepass")) // 2 if filename is not None else 0
        message = tr("DirectOutput nepřijal změnu profilu SST. Zkontroluj profil a ovladač Logitech.",
                     "DirectOutput rejected the SST profile change. Check the profile and Logitech driver.")
        try:
            result = activate(devices[0], length, filename)
        except OSError as error:
            raise SstProfileError(f"{message} {error}", state_unknown=True) from error
        _check_result(result, message)
    finally:
        try:
            cleanup = deinitialize()
        except OSError as error:
            cleanup_error = error
    message = tr("Spojení s DirectOutput se nepodařilo ukončit. Ověř aktivní profil na X52 Pro.",
                 "Could not close the DirectOutput connection. Check the active profile on the X52 Pro.")
    if cleanup_error is not None:
        raise SstProfileError(f"{message} {cleanup_error}", state_unknown=True) from cleanup_error
    _check_result(cleanup, message, state_unknown=True)


def _main(arguments):
    if len(arguments) not in (1, 2):
        return 2
    set_language(arguments[0])
    path = Path(arguments[1]) if len(arguments) == 2 else None
    try:
        _validate_path(path)
        try:
            library = mfd._directoutput()
        except OSError as error:
            raise OSError(tr("Nainstaluj ovladač Logitech X52 Pro s knihovnou DirectOutput.",
                             "Install the Logitech X52 Pro driver with the DirectOutput library.")) from error
        _apply_profile(path, library)
    except OSError as error:
        print(error, file=sys.stderr)
        return _STATE_UNKNOWN if getattr(error, "state_unknown", False) else _FAILED
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
