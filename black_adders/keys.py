"""Physical keyboard positions (Windows scan code, Linux key code)."""

KEYS = {}
HID_KEYS = {}


def register(hid_usage, name, scan_code, linux_code=None):
    KEYS[name] = (scan_code, scan_code if linux_code is None else linux_code)
    HID_KEYS[hid_usage] = name


for offset, scan in enumerate((30, 48, 46, 32, 18, 33, 34, 35, 23, 36, 37, 38, 50,
                               49, 24, 25, 16, 19, 31, 20, 22, 47, 17, 45, 21, 44)):
    register(0x04 + offset, chr(ord("A") + offset), scan)
for offset, name in enumerate("1234567890"):
    register(0x1E + offset, name, 2 + offset)

for usage, name, scan, linux in (
    (0x28, "Enter", 0x1C, 28), (0x29, "Esc", 0x01, 1),
    (0x2A, "Backspace", 0x0E, 14), (0x2B, "Tab", 0x0F, 15),
    (0x2C, "Space", 0x39, 57), (0x2D, "Minus", 0x0C, 12),
    (0x2E, "Equals", 0x0D, 13), (0x2F, "LeftBracket", 0x1A, 26),
    (0x30, "RightBracket", 0x1B, 27), (0x31, "Backslash", 0x2B, 43),
    (0x33, "Semicolon", 0x27, 39), (0x34, "Apostrophe", 0x28, 40),
    (0x35, "Grave", 0x29, 41), (0x36, "Comma", 0x33, 51),
    (0x37, "Period", 0x34, 52), (0x38, "Slash", 0x35, 53),
    (0x39, "CapsLock", 0x3A, 58), (0x47, "ScrollLock", 0x46, 70),
    (0x48, "Pause", 0xE11D45, 119),
    (0x49, "Insert", 0xE052, 110), (0x4A, "Home", 0xE047, 102),
    (0x4B, "PageUp", 0xE049, 104), (0x4C, "Delete", 0xE053, 111),
    (0x4D, "End", 0xE04F, 107), (0x4E, "PageDown", 0xE051, 109),
    (0x4F, "Right", 0xE04D, 106), (0x50, "Left", 0xE04B, 105),
    (0x51, "Down", 0xE050, 108), (0x52, "Up", 0xE048, 103),
    (0x53, "NumLock", 0x45, 69), (0x54, "NumDivide", 0xE035, 98),
    (0x55, "NumMultiply", 0x37, 55), (0x56, "NumMinus", 0x4A, 74),
    (0x57, "NumPlus", 0x4E, 78), (0x58, "NumEnter", 0xE01C, 96),
    (0x63, "NumDecimal", 0x53, 83), (0x64, "IntlBackslash", 0x56, 86),
    (0x65, "Menu", 0xE05D, 127), (0xE0, "Ctrl", 0x1D, 29),
    (0xE1, "Shift", 0x2A, 42), (0xE2, "Alt", 0x38, 56),
    (0xE3, "Super", 0xE05B, 125), (0xE4, "RightCtrl", 0xE01D, 97),
    (0xE5, "RightShift", 0x36, 54), (0xE6, "RightAlt", 0xE038, 100),
    (0xE7, "RightSuper", 0xE05C, 126),
):
    register(usage, name, scan, linux)

for offset, scan in enumerate((0x4F, 0x50, 0x51, 0x4B, 0x4C, 0x4D, 0x47, 0x48, 0x49, 0x52)):
    register(0x59 + offset, f"Num{(offset + 1) % 10}", scan)
for offset, scan in enumerate((*range(0x3B, 0x45), 0x57, 0x58)):
    register(0x3A + offset, f"F{offset + 1}", scan)
for offset, scan in enumerate((*range(0x64, 0x6F), 0x76)):
    register(0x68 + offset, f"F{offset + 13}", scan, 183 + offset)

HID_KEYS[0x32] = "Backslash"  # The non-US key takes this physical position.
