"""Capture an assignable chord from a focused Tk dialog."""

import sys
import tkinter as tk
from tkinter import ttk

from .i18n import tr
from .keys import KEYS


_MODIFIER_GROUPS = (
    ("Ctrl", "RightCtrl"), ("Shift", "RightShift"),
    ("Alt", "RightAlt"), ("Super", "RightSuper"),
)
_MODIFIER_ORDER = {key: index for index, key in enumerate(key for pair in _MODIFIER_GROUPS for key in pair)}
_MODIFIER_MASKS = (0x0004, 0x0001, 0x20000, 0x0040)  # Tk Control, Shift, Alt and Mod4.
_TK_EXTENDED = 0x40000  # Tk on Windows preserves the Win32 extended-key flag here.
_WIN_NUMPAD_NAVIGATION = {
    0x2D: "Num0", 0x23: "Num1", 0x28: "Num2", 0x22: "Num3", 0x25: "Num4",
    0x0C: "Num5", 0x27: "Num6", 0x24: "Num7", 0x26: "Num8", 0x21: "Num9", 0x2E: "NumDecimal",
}
_WINDOWS_SCANS = {scan: key for key, (scan, _) in KEYS.items()}
_LINUX_CODES = {code: key for key, (_, code) in KEYS.items()}
_KEYSYM_NAMES = {
    "Control_L": "Ctrl", "Control_R": "RightCtrl", "Shift_L": "Shift", "Shift_R": "RightShift",
    "Alt_L": "Alt", "Alt_R": "RightAlt", "ISO_Level3_Shift": "RightAlt",
    "Super_L": "Super", "Super_R": "RightSuper", "Meta_L": "Super", "Meta_R": "RightSuper",
    "Return": "Enter", "Escape": "Esc", "BackSpace": "Backspace", "space": "Space",
    "Caps_Lock": "CapsLock", "Scroll_Lock": "ScrollLock", "Num_Lock": "NumLock",
    "ISO_Left_Tab": "Tab", "Prior": "PageUp", "Next": "PageDown", "Break": "Pause",
    "KP_Enter": "NumEnter", "KP_Divide": "NumDivide", "KP_Multiply": "NumMultiply",
    "KP_Subtract": "NumMinus", "KP_Add": "NumPlus", "KP_Decimal": "NumDecimal", "KP_Separator": "NumDecimal",
    "minus": "Minus", "underscore": "Minus", "equal": "Equals", "plus": "Equals",
    "bracketleft": "LeftBracket", "braceleft": "LeftBracket", "bracketright": "RightBracket",
    "braceright": "RightBracket", "backslash": "Backslash", "bar": "Backslash",
    "semicolon": "Semicolon", "colon": "Semicolon", "apostrophe": "Apostrophe", "quotedbl": "Apostrophe",
    "grave": "Grave", "asciitilde": "Grave", "comma": "Comma", "less": "Comma",
    "period": "Period", "greater": "Period", "slash": "Slash", "question": "Slash",
}
_KEYSYM_NAMES.update({f"KP_{digit}": f"Num{digit}" for digit in range(10)})

if sys.platform == "win32":
    import ctypes as c
    from ctypes import wintypes as w

    _map_virtual_key = c.WinDLL("user32").MapVirtualKeyW
    _map_virtual_key.argtypes = (w.UINT, w.UINT)
    _map_virtual_key.restype = w.UINT
else:
    _map_virtual_key = None


def _key_name(keysym, keycode, state, window_system):
    symbolic = _KEYSYM_NAMES.get(keysym, keysym.upper() if len(keysym) == 1 else keysym)
    if window_system == "x11":
        # XKB's Linux evdev keymap adds eight to the input-event key code.
        return _LINUX_CODES.get(keycode - 8) or (symbolic if symbolic in KEYS else None)
    if window_system == "win32" and _map_virtual_key is not None:
        if symbolic in _MODIFIER_ORDER or symbolic == "Pause":
            return symbolic
        if keycode == 0x0D and state & _TK_EXTENDED:
            return "NumEnter"
        if not state & _TK_EXTENDED and keycode in _WIN_NUMPAD_NAVIGATION:
            return _WIN_NUMPAD_NAVIGATION[keycode]
        physical = _WINDOWS_SCANS.get(_map_virtual_key(keycode, 4))  # MAPVK_VK_TO_VSC_EX
        if physical is not None:
            return physical
    return symbolic if symbolic in KEYS else None


class _ChordCapture:
    def __init__(self, single):
        self.single = single
        self.reset()

    def reset(self):
        self.down = {}
        self.keys = ()
        self.error = ""

    def press(self, key, code, state, window_system):
        self.down.setdefault((key, code), None)
        if key is None:
            self.error = tr("Tato klávesa není podporovaná. Zkus jinou.", "This key is unsupported. Try a different key.")
            return
        if self.single:
            if not self.keys:
                self.keys = (key,)
            return
        keys = list(dict.fromkeys(name for name, _ in self.down if name is not None))
        if key not in _MODIFIER_ORDER:
            masks = _MODIFIER_MASKS if window_system == "win32" else (0x0004, 0x0001, 0x0008, 0x0040)
            for sides, mask in zip(_MODIFIER_GROUPS, masks):
                # A modifier may already be held when this window gets focus.
                if state & mask and not any(side in keys for side in sides):
                    keys.append(sides[0])
        if len(keys) > 8:
            self.error = tr("Zkratka může obsahovat nejvýše osm kláves.", "A shortcut can contain up to eight keys.")
        elif len(keys) > len(self.keys):
            self.keys = tuple(sorted(keys, key=lambda name: _MODIFIER_ORDER.get(name, len(_MODIFIER_ORDER))))

    def release(self, key, code):
        identity = (key, code)
        if identity not in self.down:
            # Windows Tk can report Right Shift as Left Shift on release.
            identity = next((held for held in self.down if held[1] == code), identity)
        self.down.pop(identity, None)
        return not self.down


def capture_keys(parent, on_capture, *, single=False):
    """Call on_capture with the captured tuple after releasing its keys."""
    previous_grab = parent.grab_current()
    previous_focus = parent.focus_get()
    window = tk.Toplevel(parent)
    window.title(tr("Zachytit klávesu", "Capture key") if single else
                 tr("Zachytit klávesovou zkratku", "Capture keyboard shortcut"))
    window.transient(parent)
    window.resizable(False, False)
    system = window.tk.call("tk", "windowingsystem")
    chord = _ChordCapture(single)
    pending = None

    body = ttk.Frame(window, padding=17)
    body.pack(fill="both", expand=True)
    instruction = (tr("Stiskni a pusť klávesu.", "Press and release the key.") if single else
                   tr("Stiskni zkratku a pusť všechny její klávesy.", "Press the shortcut, then release all its keys."))
    ttk.Label(body, text=instruction).pack(anchor="w")
    preview = tk.StringVar(master=window)
    ttk.Label(body, textvariable=preview, wraplength=320, width=43).pack(anchor="w", pady=(7, 10))

    def cancel_pending():
        nonlocal pending
        if pending is not None:
            window.after_cancel(pending)
            pending = None

    def close():
        cancel_pending()
        window.destroy()
        if previous_grab is not None and previous_grab.winfo_exists():
            previous_grab.grab_set()
        if previous_focus is not None and previous_focus.winfo_exists():
            previous_focus.focus_set()

    def finish():
        nonlocal pending
        pending = None
        keys, error = chord.keys, chord.error
        if error:
            chord.reset()
            preview.set(error)
        elif keys:
            close()
            on_capture(keys)

    def pressed(event):
        cancel_pending()
        key = _key_name(event.keysym, event.keycode, event.state, system)
        chord.press(key, event.keycode, event.state, system)
        preview.set(chord.error or " + ".join(chord.keys))
        return "break"

    def released(event):
        nonlocal pending
        key = _key_name(event.keysym, event.keycode, event.state, system)
        if chord.release(key, event.keycode) and pending is None:
            # X11 can deliver a synthetic release immediately before an auto-repeat press.
            pending = window.after(25, finish)
        return "break"

    def reset_on_blur():
        focus = window.focus_displayof()
        if focus is None or focus.winfo_toplevel() != window:
            cancel_pending()
            chord.reset()
            preview.set("")

    ttk.Button(body, text=tr("Zrušit", "Cancel"), command=close, takefocus=False).pack(side="right")
    window.protocol("WM_DELETE_WINDOW", close)
    window.bind("<KeyPress>", pressed)
    window.bind("<KeyRelease>", released)
    window.bind("<FocusOut>", lambda _event: window.after_idle(reset_on_blur))
    window.update_idletasks()
    window.grab_set()
    window.focus_set()
    return window
