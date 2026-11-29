"""Restore the last active profile at sign-in and migrate older libraries."""

from hashlib import sha256
from itertools import count
import json
import os
from pathlib import Path
import stat
from string import ascii_letters
import tempfile

from .profile import publish_new_profile, read_profile_bytes


_MAX_STATE_BYTES = 4096
_CLOUD_REPARSE_TAG = 0x9000001A
_CLOUD_VARIANT_MASK = 0xF000
_PROFILE_EXTENSIONS = (".json", ".pr0")


class StartupProfileState:
    def __init__(self, library, *, state_directory=None, extension=None):
        self.library = Path(library)
        self._extensions = _profile_extensions(extension)
        state_directory = self.library.parent if state_directory is None else Path(state_directory)
        # These are independent settings. Separate atomic files let a profile activation
        # and a preference change in another instance complete without lost updates.
        self._restore = state_directory / "restore-on-login.json"
        self._last = state_directory / "last-active-profile.json"

    def restore_on_login(self):
        return _read(self._restore) is True

    def set_restore_on_login(self, enabled):
        _write(self._restore, bool(enabled))

    def last_profile(self):
        """Return the last used file if it is still eligible for restoration."""
        value = _read(self._last)
        if (".pr0" in self._extensions and isinstance(value, dict)
                and value.keys() == {"sst"} and isinstance(value["sst"], str)):
            path = Path(value["sst"])
            return path if _external_sst_file(path) else None
        return self._member(value)

    def remember(self, path, *, external_sst=False):
        """Remember a library member or an explicitly selected local SST profile."""
        if path is None:
            return False
        path = Path(path)
        if path.parent.absolute() == self.library.absolute() and self._member(path.name) is not None:
            value = path.name
        elif external_sst and ".pr0" in self._extensions and _external_sst_file(path):
            value = {"sst": str(path)}
        else:
            return False
        if _read(self._last) != value:
            _write(self._last, value)
        return True

    def _member(self, name):
        if (not isinstance(name, str) or not name.casefold().endswith(self._extensions)
                or any(character in name for character in "/\\:\0")):
            return None
        path = self.library / name
        return path if _regular_file(path, allow_cloud=True) else None


def migrate_library(legacy, library):
    marker = legacy.parent / "profile-library-migrated.json"
    if _read(marker) is True or legacy == library or not legacy.is_dir():
        return

    old_state = StartupProfileState(legacy)
    last = old_state.last_profile()
    migrated_last = None
    for source in sorted(legacy.iterdir()):
        if source.suffix.casefold() != ".json" or not _regular_file(source, allow_cloud=True):
            continue
        try:
            data = read_profile_bytes(source)
        except ValueError:
            continue
        library.mkdir(parents=True, exist_ok=True)
        destination = _migrate_profile(library, source.name, data)
        if source == last:
            migrated_last = destination

    if migrated_last is not None and migrated_last.name != last.name and old_state.last_profile() == last:
        StartupProfileState(library, state_directory=legacy.parent).remember(migrated_last)
    _write(marker, True)


def _migrate_profile(library, name, data):
    target = library / name
    extension = ".bap.json" if name.casefold().endswith(".bap.json") else ".json"
    digest = sha256(name.encode("utf-8", errors="surrogatepass") + b"\0" + data).hexdigest()[:24]
    for index in count(1):
        try:
            _copy_exclusive(target, data)
            return target
        except FileExistsError:
            if _regular_file(target, allow_cloud=True):
                try:
                    if read_profile_bytes(target) == data:
                        return target
                except ValueError:
                    pass
        suffix = "" if index == 1 else f"-{index}"
        target = library / f"migrated-{digest}{suffix}{extension}"


def _copy_exclusive(target, data):
    # Publish the completed copy without replacing an existing file.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        publish_new_profile(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def is_profile_file(path, *, extension=None):
    """Check whether a regular library file uses a supported profile extension."""
    return path.suffix.casefold() in _profile_extensions(extension) and _regular_file(path, allow_cloud=True)


def _profile_extensions(extension):
    if extension is None:
        return _PROFILE_EXTENSIONS
    extension = extension.casefold()
    if extension not in _PROFILE_EXTENSIONS:
        raise ValueError(f"Unsupported profile extension {extension!r}")
    return (extension,)


def _external_sst_file(path):
    if (not path.is_absolute() or path.suffix.casefold() != ".pr0" or ".." in path.parts
            or any(character in part for part in path.parts[1:] for character in "\\:\0")
            or not _local_root(path)):
        return False
    # Check ancestors before opening the file so a junction cannot redirect it.
    for parent in reversed(path.parents):
        try:
            info = parent.lstat()
        except (OSError, ValueError):
            return False
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return False
    return _regular_file(path)


def _local_root(path):
    if os.name != "nt":
        return path.anchor == "/"
    drive = path.drive
    if len(drive) != 2 or drive[0] not in ascii_letters or drive[1] != ":":
        return False

    from ctypes import WinDLL, c_uint, c_wchar_p

    drive_type = WinDLL("kernel32").GetDriveTypeW
    drive_type.argtypes = (c_wchar_p,)
    drive_type.restype = c_uint
    # Removable, fixed, optical and RAM disks are local volumes.
    return drive_type(path.anchor) in (2, 3, 5, 6)


def _regular_file(path, *, allow_cloud=False):
    try:
        info = path.lstat()
    except (OSError, ValueError):
        return False
    if not stat.S_ISREG(info.st_mode):
        return False
    if not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return True
    tag = getattr(info, "st_reparse_tag", 0)
    return allow_cloud and tag & ~_CLOUD_VARIANT_MASK == _CLOUD_REPARSE_TAG


def _read(path):
    if not _regular_file(path):
        return None
    try:
        with path.open("rb") as stream:
            data = stream.read(_MAX_STATE_BYTES + 1)
        if len(data) <= _MAX_STATE_BYTES:
            return json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        pass
    return None


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                         dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
