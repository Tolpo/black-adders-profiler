"""Control the vendor X52 Pro Profiler's Windows sign-in entry."""

import base64
from dataclasses import dataclass
import ntpath
import os
import sys
from time import time_ns

from .autostart import _APPROVAL_KEY, _RUN_KEY
from .i18n import tr


_VALUE_NAME = "X52 Professional"
_FILETIME_EPOCH = 116444736000000000


@dataclass(frozen=True)
class _Entry:
    hive: int
    command: str
    kind: int
    enabled: bool


def _is_profiler(command, kind, registry):
    if not isinstance(command, str) or kind not in (registry.REG_SZ, registry.REG_EXPAND_SZ):
        return False
    path = command.strip()
    if len(path) >= 2 and path[0] == path[-1] == '"':
        path = path[1:-1]
    if kind == registry.REG_EXPAND_SZ:
        path = ntpath.expandvars(path)
    path = ntpath.normcase(path)
    return any(path == ntpath.normcase(ntpath.join(root, vendor, "X52 Professional", "X52Pro_Profiler.exe"))
               for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)")
               if (root := os.environ.get(key)) and ntpath.isabs(root)
               for vendor in ("Logitech", "Saitek"))


def _read_value(registry, hive, path):
    try:
        access = registry.KEY_READ | registry.KEY_WOW64_64KEY
        with registry.OpenKey(hive, path, 0, access) as key:
            return registry.QueryValueEx(key, _VALUE_NAME)
    except FileNotFoundError:
        return None, None


def _startup_entry():
    if sys.platform != "win32":
        return None
    import winreg

    matches = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        command, kind = _read_value(winreg, hive, _RUN_KEY)
        if _is_profiler(command, kind, winreg):
            matches.append((hive, command, kind))
    if len(matches) > 1:
        raise OSError(tr("Windows má více položek spuštění pro X52 Pro. Zkontroluj Aplikace po spuštění.",
                         "Windows has multiple startup entries for the X52 Pro. Check Startup apps."))
    if not matches:
        return None
    hive, command, kind = matches[0]
    approval, approval_type = _read_value(winreg, hive, _APPROVAL_KEY)
    if approval is None:
        return _Entry(hive, command, kind, True)
    if approval_type == winreg.REG_BINARY and isinstance(approval, bytes) and len(approval) >= 4:
        state = int.from_bytes(approval[:4], "little")
        if state in (2, 3, 6, 7):
            return _Entry(hive, command, kind, state in (2, 6))
    raise OSError(tr("Stav položky spuštění Logitech Profileru nelze přečíst. Zkontroluj Aplikace po spuštění.",
                     "The Logitech Profiler startup state could not be read. Check Startup apps."))


def profiler_startup_enabled():
    """Return the found entry's state, or None when no recognized entry exists."""
    entry = _startup_entry()
    return entry.enabled if entry is not None else None


def _approval_bytes(enabled):
    timestamp = 0 if enabled else _FILETIME_EPOCH + time_ns() // 100
    return (2 if enabled else 3).to_bytes(4, "little") + timestamp.to_bytes(8, "little")


def _write_machine_approval(entry, approval):
    from .native_windows import run_elevated, windows_system_directory

    # Recheck the exact command in the elevated process after the UAC prompt.
    # Single-quoted PowerShell strings escape a literal apostrophe by doubling it.
    command = entry.command.replace("'", "''")
    state = ",".join(map(str, approval))
    script = rf"""
$ErrorActionPreference = 'Stop'
$root = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
$name = '{_VALUE_NAME}'
$run = $root.OpenSubKey('{_RUN_KEY}')
if ($null -eq $run) {{ exit 2 }}
try {{
    $command = $run.GetValue($name, $null, 'DoNotExpandEnvironmentNames')
    if ($command -cne '{command}' -or [int]($run.GetValueKind($name)) -ne {entry.kind}) {{ exit 2 }}
    $key = $root.CreateSubKey('{_APPROVAL_KEY}')
    try {{ $key.SetValue($name, [byte[]]({state}), 'Binary') }}
    finally {{ $key.Dispose() }}
}} finally {{
    $run.Dispose()
    $root.Dispose()
}}
"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    powershell = windows_system_directory() / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        code = run_elevated(powershell, ("-NoProfile", "-NonInteractive", "-EncodedCommand", encoded),
                            show=False, timeout=30_000)
    except TimeoutError:
        raise OSError(tr("Windows nepotvrdil změnu spuštění včas. Zkontroluj Aplikace po spuštění.",
                         "Windows timed out while changing startup. Check Startup apps.")) from None
    except OSError as error:
        if getattr(error, "winerror", None) == 1223:
            raise OSError(tr("Změna spuštění Logitech Profileru byla zrušena.",
                             "The Logitech Profiler startup change was canceled.")) from None
        raise
    if code:
        raise OSError(tr("Položku spuštění Logitech Profileru se nepodařilo změnit.",
                         "Could not change the Logitech Profiler startup entry."))


def set_profiler_startup_enabled(enabled):
    """Update only StartupApproved for the recognized vendor command."""
    if type(enabled) is not bool:
        raise TypeError("The startup state must be a boolean.")
    entry = _startup_entry()
    if entry is None:
        raise OSError(tr("Položka spuštění Logitech Profileru nebyla nalezena.",
                         "The Logitech Profiler startup entry was not found."))
    if entry.enabled == enabled:
        return False

    import winreg

    approval = _approval_bytes(enabled)
    if entry.hive == winreg.HKEY_CURRENT_USER:
        access = winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY
        with winreg.CreateKeyEx(entry.hive, _APPROVAL_KEY, 0, access) as key:
            winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_BINARY, approval)
    else:
        _write_machine_approval(entry, approval)
    if _startup_entry() != _Entry(entry.hive, entry.command, entry.kind, enabled):
        raise OSError(tr("Změnu spuštění Logitech Profileru nelze ověřit. Zkontroluj Aplikace po spuštění.",
                         "Could not verify the Logitech Profiler startup change. Check Startup apps."))
    return True
