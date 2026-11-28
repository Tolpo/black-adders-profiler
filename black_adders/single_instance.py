"""Give one instance per desktop session exclusive ownership of the Profiler."""

from hashlib import sha256
import os
from pathlib import Path
import stat
import sys


def open_instance(state_directory):
    """Claim the session, or request that its current Profiler opens its window."""
    if sys.platform == "win32":
        return _open_windows_instance(state_directory)
    return _open_linux_instance(state_directory)


_WAIT_SIGNALED = 0
_WAIT_ABANDONED = 0x80
_WAIT_TIMEOUT = 258


def _open_windows_instance(state_directory):
    import ctypes as c
    from ctypes import wintypes as w

    from .windows import _api

    kernel = c.WinDLL("kernel32", use_last_error=True)
    create_event = _api(kernel, "CreateEventW", w.HANDLE, c.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR)
    create_mutex = _api(kernel, "CreateMutexW", w.HANDLE, c.c_void_p, w.BOOL, w.LPCWSTR)
    wait = _api(kernel, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
    set_event = _api(kernel, "SetEvent", w.BOOL, w.HANDLE)
    release = _api(kernel, "ReleaseMutex", w.BOOL, w.HANDLE)
    close_handle = _api(kernel, "CloseHandle", w.BOOL, w.HANDLE)

    # Local\ is scoped to the Terminal Services session. The pathname separates
    # user accounts in that session, in addition to the default object ACLs.
    identity = os.path.normcase(str(Path(state_directory).absolute()))
    name = r"Local\BlackAddersProfiler." + sha256(os.fsencode(identity)).hexdigest()
    event = create_event(None, False, False, name + ".activate")
    if not event:
        raise c.WinError(c.get_last_error())
    mutex = None
    primary = False
    try:
        mutex = create_mutex(None, False, name + ".owner")
        if not mutex:
            raise c.WinError(c.get_last_error())
        result = wait(mutex, 0)
        if result in (_WAIT_SIGNALED, _WAIT_ABANDONED):
            primary = True
            return _WindowsInstance(mutex, event, wait, release, close_handle)
        if result != _WAIT_TIMEOUT or not set_event(event):
            raise c.WinError(c.get_last_error())
        return None
    finally:
        if not primary:
            if mutex:
                close_handle(mutex)
            close_handle(event)


class _WindowsInstance:
    def __init__(self, mutex, event, wait, release, close_handle):
        self._mutex = mutex
        self._event = event
        self._wait = wait
        self._release = release
        self._close_handle = close_handle

    def take_activation_request(self):
        # A successful wait clears this auto-reset event.
        return self._wait(self._event, 0) == _WAIT_SIGNALED

    def close(self):
        self._close_handle(self._event)
        self._release(self._mutex)
        self._close_handle(self._mutex)


def _open_linux_instance(state_directory):
    import fcntl

    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    if runtime.is_absolute():
        directory = runtime / "black-adders-profiler"
    else:
        directory = Path(state_directory) / "instances"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not (stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and info.st_mode & 0o077 == 0):
        raise PermissionError(directory)

    session = (os.environ.get("XDG_SESSION_ID") or os.environ.get("WAYLAND_DISPLAY")
               or os.environ.get("DISPLAY") or "default")
    scope = sha256(os.fsencode(session)).hexdigest()[:24]
    request = directory / (scope + ".activate")
    descriptor = os.open(directory / (scope + ".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    primary = False
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError(directory)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            try:
                request.touch(mode=0o600, exist_ok=False)
            except FileExistsError:
                pass  # Another launch has already queued the same action.
            return None
        primary = True
        return _LinuxInstance(descriptor, request)
    finally:
        if not primary:
            os.close(descriptor)


class _LinuxInstance:
    def __init__(self, descriptor, request):
        self._descriptor = descriptor
        self._request = request

    def take_activation_request(self):
        try:
            self._request.unlink()
        except FileNotFoundError:
            return False
        return True

    def close(self):
        # Keep the lock file in place, so concurrent starters always lock the
        # same inode. The kernel releases the lock when the owner exits.
        os.close(self._descriptor)
