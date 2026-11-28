"""Native Windows notification icon and profile menu on Tk's GUI thread."""

import ctypes as c
from ctypes import wintypes as w
from functools import partial
from uuid import uuid4

from .branding import WINDOWS_ICON
from .i18n import tr


_WINDOW_PROC = c.WINFUNCTYPE(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_TRAY_MESSAGE = 0x8000 + 42  # WM_APP
_WM_CONTEXTMENU = 0x007B
_WM_RBUTTONUP = 0x0205
_WM_LBUTTONDBLCLK = 0x0203
_NIN_SELECT, _NIN_KEYSELECT = 0x0400, 0x0401
_NIM_ADD, _NIM_MODIFY, _NIM_DELETE, _NIM_SETFOCUS, _NIM_SETVERSION = range(5)
_NIF_MESSAGE, _NIF_ICON, _NIF_TIP, _NIF_SHOWTIP = 1, 2, 4, 0x80
_MF_GRAYED, _MF_CHECKED, _MF_SEPARATOR = 1, 8, 0x0800
_TPM_RIGHTBUTTON, _TPM_NONOTIFY, _TPM_RETURNCMD = 2, 0x80, 0x100
_IMAGE_ICON, _LR_LOADFROMFILE = 1, 0x10
_SM_CXSMICON, _SM_CYSMICON = 49, 50
_DISPATCH_INTERVAL_MS = 40


class _WindowClass(c.Structure):
    _fields_ = [
        ("style", w.UINT), ("procedure", _WINDOW_PROC), ("class_extra", c.c_int), ("window_extra", c.c_int),
        ("instance", w.HINSTANCE), ("icon", w.HICON), ("cursor", w.HANDLE), ("background", w.HBRUSH),
        ("menu_name", w.LPCWSTR), ("class_name", w.LPCWSTR),
    ]


class _IconData(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("window", w.HWND), ("id", w.UINT), ("flags", w.UINT),
        ("message", w.UINT), ("icon", w.HICON), ("tooltip", w.WCHAR * 128), ("state", w.DWORD),
        ("state_mask", w.DWORD), ("info", w.WCHAR * 256), ("version", w.UINT),
        ("info_title", w.WCHAR * 64), ("info_flags", w.DWORD), ("guid", c.c_byte * 16),
        ("balloon_icon", w.HICON),
    ]


def _bind(library, name, result, *arguments):
    method = getattr(library, name)
    method.restype, method.argtypes = result, arguments
    return method


def _utf16_prefix(text, length):
    return text.replace("\0", "").encode("utf-16-le")[:length * 2].decode("utf-16-le", errors="ignore")


def _menu_label(text):
    return _utf16_prefix(" ".join(str(text).split()), 96).replace("&", "&&")


class WindowsTray:
    """Show a Windows tray icon with profile entries supplied by the live UI.

    `menu` yields (label, profile token, checked) tuples. Menu actions run on Tk's
    thread after the native popup dismisses, so they can open ordinary Tk dialogs.
    """

    def __init__(self, root, menu, choose, show, quit):
        self.root, self.menu, self.choose, self.show, self.quit = root, menu, choose, show, quit
        self._class_name = f"BlackAddersProfiler.Tray.{uuid4().hex}"
        self._registered = False
        self._visible = False
        self._version = 0
        self._window = None
        self._icon = None
        self._tooltip = "Black Adders Profiler"
        self._menu_pending = False
        self._show_pending = False
        self._taskbar_pending = False
        self._dispatch_id = None
        self._closed = False
        self._anchors = None

        user32 = c.WinDLL("user32", use_last_error=True)
        shell32 = c.WinDLL("shell32", use_last_error=True)
        kernel32 = c.WinDLL("kernel32", use_last_error=True)
        self._notify = _bind(shell32, "Shell_NotifyIconW", w.BOOL, w.DWORD, c.POINTER(_IconData))
        self._default = _bind(user32, "DefWindowProcW", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self._destroy_window = _bind(user32, "DestroyWindow", w.BOOL, w.HWND)
        self._unregister = _bind(user32, "UnregisterClassW", w.BOOL, w.LPCWSTR, w.HINSTANCE)
        self._destroy_icon = _bind(user32, "DestroyIcon", w.BOOL, w.HICON)
        self._create_menu = _bind(user32, "CreatePopupMenu", w.HMENU)
        self._destroy_menu = _bind(user32, "DestroyMenu", w.BOOL, w.HMENU)
        self._append = _bind(user32, "AppendMenuW", w.BOOL, w.HMENU, w.UINT, c.c_size_t, w.LPCWSTR)
        self._cursor = _bind(user32, "GetCursorPos", w.BOOL, c.POINTER(w.POINT))
        self._foreground = _bind(user32, "SetForegroundWindow", w.BOOL, w.HWND)
        self._post = _bind(user32, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self._track = _bind(user32, "TrackPopupMenu", w.UINT, w.HMENU, w.UINT, c.c_int, c.c_int,
                            c.c_int, w.HWND, c.POINTER(w.RECT))
        register_message = _bind(user32, "RegisterWindowMessageW", w.UINT, w.LPCWSTR)
        get_module = _bind(kernel32, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)
        register_class = _bind(user32, "RegisterClassW", w.ATOM, c.POINTER(_WindowClass))
        create_window = _bind(user32, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                              c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p)
        load_icon = _bind(user32, "LoadImageW", w.HICON, w.HINSTANCE, w.LPCWSTR, w.UINT, c.c_int, c.c_int, w.UINT)
        metric = _bind(user32, "GetSystemMetrics", c.c_int, c.c_int)
        self._taskbar_created = register_message("TaskbarCreated")
        self._instance = get_module(None)
        self._window_proc = _WINDOW_PROC(self._window_message)
        try:
            self._icon = load_icon(None, str(WINDOWS_ICON), _IMAGE_ICON, metric(_SM_CXSMICON),
                                   metric(_SM_CYSMICON), _LR_LOADFROMFILE)
            if not self._icon:
                raise c.WinError(c.get_last_error())
            window_class = _WindowClass(procedure=self._window_proc, instance=self._instance, class_name=self._class_name)
            if not register_class(c.byref(window_class)):
                raise c.WinError(c.get_last_error())
            self._registered = True
            # A hidden top-level window receives the Explorer restart broadcast.
            self._window = create_window(0, self._class_name, "Black Adders Profiler", 0x80000000,
                                         0, 0, 0, 0, None, None, self._instance, None)
            if not self._window:
                raise c.WinError(c.get_last_error())
            if not self._add_icon():
                raise OSError(tr("Windows nepřidal ikonu do oznamovací oblasti.",
                                 "Windows could not add the icon to the notification area."))
            self._dispatch_id = self.root.after(_DISPATCH_INTERVAL_MS, self._dispatch_events)
        except BaseException:
            self.close()
            raise

    def _data(self):
        return _IconData(size=c.sizeof(_IconData), window=self._window, id=1,
                         flags=_NIF_MESSAGE | _NIF_ICON | _NIF_TIP | _NIF_SHOWTIP,
                         message=_TRAY_MESSAGE, icon=self._icon, tooltip=self._tooltip)

    def _add_icon(self):
        data = self._data()
        self._visible = bool(self._notify(_NIM_ADD, c.byref(data)))
        if self._visible:
            data.version = 4
            self._version = 4 if self._notify(_NIM_SETVERSION, c.byref(data)) else 0
        return self._visible

    def update_tooltip(self, text):
        self._tooltip = _utf16_prefix(str(text), 127)
        if self._visible:
            self._notify(_NIM_MODIFY, c.byref(self._data()))

    @property
    def available(self):
        return self._visible

    def _restore_icon(self):
        self._taskbar_pending = False
        if not self._closed and not self._add_icon():
            self.show()

    def _window_message(self, window, message, wparam, lparam):
        # Tk's Windows message pump can invoke this callback while Tcl is busy.
        # Queue intent here and let a Tk timer call into Tcl from a safe context.
        if not self._closed and message == self._taskbar_created and self._taskbar_created:
            self._taskbar_pending = True
            return 0
        if not self._closed and message == _TRAY_MESSAGE:
            event = lparam & 0xFFFF
            if event in (_WM_CONTEXTMENU, _WM_RBUTTONUP) and not self._menu_pending:
                self._menu_pending = True
                if event == _WM_CONTEXTMENU and self._version == 4:
                    self._anchors = c.c_short(wparam & 0xFFFF).value, c.c_short((wparam >> 16) & 0xFFFF).value
            elif event in (_WM_LBUTTONDBLCLK, _NIN_SELECT, _NIN_KEYSELECT):
                self._show_pending = True
            return 0
        return self._default(window, message, wparam, lparam)

    def _dispatch_events(self):
        self._dispatch_id = None
        try:
            if self._taskbar_pending:
                self._restore_icon()
            if self._show_pending:
                self._show_pending = False
                self.show()
            if self._menu_pending:
                self._popup()
        finally:
            if not self._closed:
                self._dispatch_id = self.root.after(_DISPATCH_INTERVAL_MS, self._dispatch_events)

    def _popup(self):
        if self._closed:
            return
        menu = self._create_menu()
        try:
            if not menu:
                return
            commands = {1: self.show, 2: self.quit}
            self._append(menu, 0, 1, tr("Otevřít Black Adders Profiler", "Open Black Adders Profiler"))
            self._append(menu, _MF_SEPARATOR, 0, None)
            self._append(menu, _MF_GRAYED, 0, tr("Profily", "Profiles"))
            entries = list(self.menu())
            if not entries:
                self._append(menu, _MF_GRAYED, 0, tr("Žádný uložený profil", "No saved profiles"))
            for index, (label, token, checked) in enumerate(entries, start=3):
                if self._append(menu, _MF_CHECKED if checked else 0, index, _menu_label(label)):
                    commands[index] = partial(self.choose, token)
            self._append(menu, _MF_SEPARATOR, 0, None)
            self._append(menu, 0, 2, tr("Ukončit", "Quit"))
            position, self._anchors = self._anchors, None
            if position is None or position == (-1, -1):
                point = w.POINT()
                if not self._cursor(c.byref(point)):
                    return
                position = point.x, point.y
            self._foreground(self._window)
            chosen = self._track(menu, _TPM_RIGHTBUTTON | _TPM_NONOTIFY | _TPM_RETURNCMD,
                                 *position, 0, self._window, None)
            self._post(self._window, 0, 0, 0)  # WM_NULL lets later menus dismiss correctly.
            if chosen in commands:
                self.root.after_idle(commands[chosen])
            else:
                self._notify(_NIM_SETFOCUS, c.byref(self._data()))
        finally:
            if menu:
                self._destroy_menu(menu)
            self._menu_pending = False

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._dispatch_id is not None:
            self.root.after_cancel(self._dispatch_id)
            self._dispatch_id = None
        if self._visible:
            self._notify(_NIM_DELETE, c.byref(self._data()))
            self._visible = False
        if self._window:
            self._destroy_window(self._window)
            self._window = None
        if self._registered:
            self._unregister(self._class_name, self._instance)
            self._registered = False
        if self._icon:
            self._destroy_icon(self._icon)
            self._icon = None
