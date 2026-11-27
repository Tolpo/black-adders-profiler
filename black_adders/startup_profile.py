"""Restore the last saved profile at sign-in and migrate older libraries."""

import errno
from hashlib import sha256
from itertools import count
import json
import os
from pathlib import Path
import stat
import tempfile

from .profile import read_profile_bytes


_MAX_STATE_BYTES = 4096
_CLOUD_REPARSE_TAG = 0x9000001A
_CLOUD_VARIANT_MASK = 0xF000


class StartupProfileState:
    def __init__(self, library, *, state_directory=None):
        self.library = Path(library)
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
        """Return the last used file only if it is still in the saved profile library."""
        return self._member(_read(self._last))

    def remember(self, path):
        """Remember a library member after activation and return whether it was eligible."""
        if path is None:
            return False
        path = Path(path)
        if path.parent.absolute() != self.library.absolute() or self._member(path.name) is None:
            return False
        if _read(self._last) != path.name:
            _write(self._last, path.name)
        return True

    def _member(self, name):
        if (not isinstance(name, str) or not name.endswith(".bap.json")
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
        if not source.name.endswith(".bap.json") or not _regular_file(source, allow_cloud=True):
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
        target = library / f"migrated-{digest}{suffix}.bap.json"


def _copy_exclusive(target, data):
    # Publish the completed copy without replacing an existing file.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            temporary.rename(target)
        else:
            try:
                os.link(temporary, target)
            except OSError as error:
                if error.errno not in (errno.ENOSYS, errno.ENOTSUP, errno.EPERM):
                    raise
                # Some redirected Linux folders cannot create hard links.
                stream = target.open("xb")
                try:
                    with stream:
                        stream.write(data)
                        stream.flush()
                        os.fsync(stream.fileno())
                except BaseException:
                    target.unlink(missing_ok=True)
                    raise
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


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
