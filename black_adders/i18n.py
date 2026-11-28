"""Application messages and the current user's language preference."""

import os
from pathlib import Path
import sys
import tempfile


LANGUAGE_CHOICES = ("system", "cs", "en")
_language = "cs"


def tr(czech, english):
    return czech if _language == "cs" else english


def language():
    return _language


def set_language(preference):
    global _language
    _language = preference if preference in ("cs", "en") else system_language()


def system_language():
    if sys.platform == "win32":
        import ctypes

        try:
            get_ui_language = ctypes.WinDLL("kernel32").GetUserDefaultUILanguage
            get_ui_language.restype = ctypes.c_ushort
            return "cs" if get_ui_language() & 0x3FF == 0x05 else "en"
        except (AttributeError, OSError):
            return "en"

    locale_name = next((os.environ[key] for key in ("LC_ALL", "LC_MESSAGES", "LANG")
                        if os.environ.get(key)), "C")
    if locale_name.partition(".")[0] in ("C", "POSIX"):
        return "en"
    for candidate in [*os.environ.get("LANGUAGE", "").split(":"), locale_name]:
        primary = candidate.lower().replace("-", "_").split("_")[0].split(".")[0].split("@")[0]
        if primary in ("cs", "en"):
            return primary
    return "en"


def read_language(state_directory):
    try:
        with (Path(state_directory) / "language.txt").open(encoding="utf-8") as stream:
            choice = stream.read(16).strip()
    except (OSError, ValueError):
        return "system"
    return choice if choice in LANGUAGE_CHOICES else "system"


def write_language(state_directory, preference):
    if preference not in LANGUAGE_CHOICES:
        raise ValueError("Unknown language preference")
    directory = Path(state_directory)
    directory.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(preference + "\n")
        temporary.replace(directory / "language.txt")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
