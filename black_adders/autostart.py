"""Manage the current user's opt-in launch at desktop sign-in."""

import os
from pathlib import Path
import sys
import tempfile
from time import time_ns

from . import APP_NAME
from .i18n import tr


_ROOT = Path(__file__).resolve().parents[1]
_LAUNCH = _ROOT / "launch.pyw"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_APPROVAL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
_RUN_NAME = "BlackAddersProfiler"
_DESKTOP_NAME = "black-adders-profiler.desktop"
_DESKTOP_OWNER = "X-BlackAddersProfiler-Launcher"
_SYSTEM_LAUNCH = Path("/usr/share/black-adders-profiler/launch.pyw")
_SYSTEM_EXECUTABLE = "/usr/bin/black-adders-profiler"


def _legacy_windows_command():
    python = Path(sys.executable).resolve()
    pythonw = python.with_name("pythonw.exe")
    if pythonw.is_file():
        python = pythonw
    return f'"{python}" -E -s -B "{_LAUNCH}" --autostart'


def _windows_command():
    launcher = _LAUNCH.with_name(f"{APP_NAME}.exe")
    return f'"{launcher}" --autostart' if launcher.is_file() else _legacy_windows_command()


def _windows_value(path):
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, _RUN_NAME)
    except FileNotFoundError:
        return None, None


def _owns_windows_command(command):
    return isinstance(command, str) and command.casefold() in (
        _windows_command().casefold(), _legacy_windows_command().casefold())


def _set_windows(enabled):
    import winreg

    current, kind = _windows_value(_RUN_KEY)
    if current is not None and (kind != winreg.REG_SZ or not _owns_windows_command(current)):
        if enabled:
            raise OSError(tr("Záznam automatického spuštění už používá jiná instalace.",
                             "Another installation is already using the startup entry."))
        return
    if current is None and not enabled:
        return
    command = _windows_command()
    update_command = current is None or current.casefold() != command.casefold()
    if update_command and len(command.encode("utf-16-le")) // 2 > 260:
        raise OSError(tr("Cesta ke spuštění je pro automatický start Windows příliš dlouhá.",
                         "The launch command is too long for Windows startup."))
    # Explorer and Task Manager use a DWORD state followed by a FILETIME.
    # Enabled records contain a zero time. Disabled ones keep the disabling time.
    changed_at = 0 if enabled else time_ns() // 100 + 116444736000000000
    state = (2 if enabled else 3).to_bytes(4, "little") + changed_at.to_bytes(8, "little")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _APPROVAL_KEY, 0, winreg.KEY_SET_VALUE) as approval:
        if not update_command:
            winreg.SetValueEx(approval, _RUN_NAME, 0, winreg.REG_BINARY, state)
            return
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, _RUN_NAME, 0, winreg.REG_SZ, command)
            try:
                winreg.SetValueEx(approval, _RUN_NAME, 0, winreg.REG_BINARY, state)
            except OSError:
                if current is None:
                    winreg.DeleteValue(key, _RUN_NAME)
                else:
                    winreg.SetValueEx(key, _RUN_NAME, 0, winreg.REG_SZ, current)
                raise


def _linux_path():
    config = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if not config.is_absolute():
        config = Path.home() / ".config"
    return config / "autostart" / _DESKTOP_NAME


def _entry_fields(path):
    try:
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except UnicodeError as error:
        raise OSError(tr("Záznam automatického spuštění nelze přečíst.",
                         "Could not read the startup entry.")) from error
    values = {}
    in_entry = False
    for line in content.split("\n"):
        stripped = line.strip()
        if stripped.startswith("["):
            if in_entry:
                break
            in_entry = stripped == "[Desktop Entry]"
        elif in_entry and not stripped.startswith("#"):
            key, separator, value = line.partition("=")
            if separator:
                values[key.strip()] = value
    return values


def _desktop_value(value):
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


def _desktop_argument(value):
    quoted = "".join("\\" + char if char in '\\"`$' else char for char in value.replace("%", "%%"))
    return '"' + _desktop_value(quoted) + '"'


def _linux_entry():
    if _LAUNCH == _SYSTEM_LAUNCH:
        executable = _SYSTEM_EXECUTABLE
        arguments = (executable,)
    else:
        executable = sys.executable
        arguments = (executable, "-B", str(_LAUNCH))
    command = " ".join(_desktop_argument(value) for value in arguments) + " --autostart"
    return (f"[Desktop Entry]\nType=Application\nName={APP_NAME}\n"
            f"Exec={command}\nTryExec={_desktop_value(executable)}\n"
            f"Icon=black-adders-profiler\nTerminal=false\n"
            f"{_DESKTOP_OWNER}={_desktop_value(str(_LAUNCH))}\n")


def _owns_linux_entry(values):
    owner = values.get(_DESKTOP_OWNER)
    if owner is not None:
        return owner == _desktop_value(str(_LAUNCH))
    if values.get("Type") != "Application":
        return False
    # KDE can copy the application menu entry into the autostart directory.
    command = values.get("Exec", "").removesuffix(" --autostart")
    if _LAUNCH == _SYSTEM_LAUNCH:
        name = Path(_SYSTEM_EXECUTABLE).name
        return command in (_SYSTEM_EXECUTABLE, name, _desktop_argument(_SYSTEM_EXECUTABLE), _desktop_argument(name))
    return command == f"python3 {_desktop_argument(str(_LAUNCH))}"


def _set_linux(enabled):
    path = _linux_path()
    values = _entry_fields(path)
    owned = _owns_linux_entry(values)
    if not enabled:
        if owned:
            path.unlink(missing_ok=True)
        return
    if path.exists() and not owned and _DESKTOP_OWNER not in values:
        raise OSError(tr("Záznam automatického spuštění už používá jiná aplikace.",
                         "Another application is already using the startup entry."))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                         dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(_linux_entry())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def is_enabled():
    """Return whether this copy of Profiler is set to launch at desktop sign-in."""
    if sys.platform == "win32":
        import winreg

        command, kind = _windows_value(_RUN_KEY)
        if kind != winreg.REG_SZ or not _owns_windows_command(command):
            return False
        state, kind = _windows_value(_APPROVAL_KEY)
        return state is None or (kind == winreg.REG_BINARY and len(state) >= 4
                                 and int.from_bytes(state[:4], "little") in (2, 6))
    if sys.platform.startswith("linux"):
        values = _entry_fields(_linux_path())
        return (_owns_linux_entry(values)
                and values.get("Hidden", "false").lower() != "true"
                and values.get("X-GNOME-Autostart-enabled", "true").lower() != "false")
    return False


def set_enabled(enabled):
    """Update the current user's startup entry."""
    if sys.platform == "win32":
        _set_windows(enabled)
    elif sys.platform.startswith("linux"):
        _set_linux(enabled)
    else:
        raise OSError(tr("Automatické spuštění je dostupné ve Windows a v Linuxu.",
                         "Startup at sign-in is available on Windows and Linux."))
