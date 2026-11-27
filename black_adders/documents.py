"""Resolve the signed-in user's Documents folder without creating it."""

import os
from pathlib import Path
import re
import sys


_XDG_DOCUMENTS = re.compile(
    r'^\s*XDG_DOCUMENTS_DIR\s*=\s*"(?P<home>\$HOME(?=/|"))?'
    r'(?P<path>(?:\\.|[^"\\$`])*)"\s*(?:#.*)?$'
)


def linux_documents_path() -> Path:
    home = Path.home()
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if not config_home.is_absolute():
        config_home = home / ".config"

    try:
        lines = (config_home / "user-dirs.dirs").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        lines = ()

    documents = home / "Documents"
    for line in lines:
        match = _XDG_DOCUMENTS.fullmatch(line)
        if not match:
            continue
        # Take only literal paths and the leading $HOME used by xdg-user-dirs.
        value = re.sub(r'\\([\\"`$])', r'\1', match["path"])
        if "\x00" in value:
            continue
        if match["home"]:
            documents = home / value.lstrip("/")
        elif Path(value).is_absolute():
            documents = Path(value)
    return documents


def _windows_documents_path() -> Path | None:
    import ctypes as c
    from ctypes import wintypes as w
    from uuid import UUID

    from .windows import _Guid, _api

    try:
        shell = c.WinDLL("shell32")
        ole = c.WinDLL("ole32")
        get_path = _api(
            shell, "SHGetKnownFolderPath", w.LONG,
            c.POINTER(_Guid), w.DWORD, w.HANDLE, c.POINTER(c.c_void_p),
        )
        initialize = _api(ole, "CoInitializeEx", w.LONG, c.c_void_p, w.DWORD)
        uninitialize = _api(ole, "CoUninitialize", None)
        free = _api(ole, "CoTaskMemFree", None, c.c_void_p)
    except (AttributeError, OSError):
        return None

    com_result = initialize(None, 2)  # COINIT_APARTMENTTHREADED
    if com_result < 0 and com_result != w.LONG(0x80010106).value:  # RPC_E_CHANGED_MODE
        return None

    folder_id = _Guid.from_buffer_copy(UUID("fdd39ad0-238f-46af-adb4-6c85480369c7").bytes_le)
    path_ptr = c.c_void_p()
    try:
        # KF_FLAG_DONT_VERIFY lets a redirected folder be resolved before it exists.
        if get_path(c.byref(folder_id), 0x4000, None, c.byref(path_ptr)) == 0 and path_ptr.value:
            return Path(c.wstring_at(path_ptr))
    finally:
        free(path_ptr)
        if com_result >= 0:
            uninitialize()
    return None


def documents_path() -> Path:
    if sys.platform == "win32":
        windows_documents = _windows_documents_path()
        if windows_documents is not None:
            return windows_documents
    elif sys.platform.startswith("linux"):
        return linux_documents_path()
    return Path.home() / "Documents"
