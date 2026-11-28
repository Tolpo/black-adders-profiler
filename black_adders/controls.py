from .i18n import tr


VIRTUAL_AXES = ("X", "Y", "Z", "Rx", "Ry", "Rz", "Slider1", "Slider2")
LINUX_VIRTUAL_DEVICE_NAME = "X52 Professional H.O.T.A.S"
MICRO_AXES = ("MicroX", "MicroY")
BMS_VIRTUAL_ROUTES = {"X": "X", "Y": "Y", "Z": "Z", "Rx": "Rx", "Ry": "Ry", "Rz": "Rz",
                      "MicroX": "Slider1", "MicroY": "Slider2"}
NATIVE_AXIS = "native"
AXES = VIRTUAL_AXES + MICRO_AXES
DIRECTIONS = ("up", "up-right", "right", "down-right", "down", "down-left", "left", "up-left")
DIRECTION_LABELS = dict(zip(DIRECTIONS, ("↑", "↗", "→", "↘", "↓", "↙", "←", "↖")))
AXIS_LABELS = {}
BUTTON_LABELS = {}
CONTROLS = {}


def localize_controls():
    AXIS_LABELS.update({
        "X": tr("Náklon", "Roll"), "Y": tr("Výška", "Pitch"), "Z": tr("Plyn", "Throttle"),
        "Rx": tr("Kolečko 2", "Rotary 2"), "Ry": tr("Kolečko 1", "Rotary 1"),
        "Rz": tr("Směr", "Rudder"), "Slider1": tr("Posuvník", "Slider"),
        "Slider2": tr("Posuvník 2", "Slider 2"), "MicroX": "Microstick X", "MicroY": "Microstick Y",
    })
    mode_selector = tr("Volič režimu {mode}", "Mode selector {mode}")
    BUTTON_LABELS.update({
        1: "Trigger", 2: "Launch", 3: "Fire A", 4: "Fire B", 5: "Fire C", 6: "Pinkie",
        7: "Fire D", 8: "Fire E", 9: "Toggle 1", 10: "Toggle 2", 11: "Toggle 3",
        12: "Toggle 4", 13: "Toggle 5", 14: "Toggle 6", 15: "Second Trigger",
        16: "Mouse Fire", 17: tr("Kolečko nahoru", "Scroll up"), 18: tr("Kolečko dolů", "Scroll down"),
        19: tr("Stisk kolečka", "Scroll wheel press"),
        20: "POV 2 ↑", 21: "POV 2 →", 22: "POV 2 ↓", 23: "POV 2 ←",
        24: "Throttle Hat ↑", 25: "Throttle Hat →", 26: "Throttle Hat ↓", 27: "Throttle Hat ←",
        28: mode_selector.format(mode=1), 29: mode_selector.format(mode=2), 30: mode_selector.format(mode=3),
        31: "Clutch",
    })
    fallback = tr("Tlačítko", "Button")
    CONTROLS.update({f"b{number}": f"B{number:02}   {BUTTON_LABELS.get(number, fallback)}"
                     for number in range(1, 40)})
    CONTROLS.update({f"p{hat}:{direction}": f"POV {hat}   {DIRECTION_LABELS[direction]}"
                     for hat in range(1, 5) for direction in DIRECTIONS})
    CONTROLS.update({f"h{hat}:{direction}": f"{label}   {DIRECTION_LABELS[direction]}"
                     for hat, label in ((2, "POV 2"), (3, "Throttle Hat")) for direction in DIRECTIONS})
    CONTROLS.update({f"a{axis}{sign}": f"{AXIS_LABELS[axis]}   {sign}"
                     for axis in AXES for sign in ("−", "+")})


localize_controls()


def pressed_controls(buttons, axes, hats, previous, threshold, limits=None):
    active = {f"b{number}" for number in buttons}
    active.update(f"p{index}:{value}" for index, value in enumerate(hats, 1) if value in DIRECTIONS)
    for hat, base in ((2, 20), (3, 24)):
        horizontal = int(base + 1 in buttons) - int(base + 3 in buttons)
        vertical = int(base + 2 in buttons) - int(base in buttons)
        direction = {
            (0, -1): "up", (1, -1): "up-right", (1, 0): "right", (1, 1): "down-right",
            (0, 1): "down", (-1, 1): "down-left", (-1, 0): "left", (-1, -1): "up-left",
        }.get((horizontal, vertical))
        if direction:
            active.add(f"h{hat}:{direction}")
    for axis, value in axes.items():
        limits_for_axis = limits.get(axis) if limits else None
        low, high = ((limits_for_axis[0] / 50 - 1, limits_for_axis[1] / 50 - 1)
                     if limits_for_axis else (-threshold, threshold))
        negative, positive = f"a{axis}−", f"a{axis}+"
        margin = min(0.08, (high - low) / 3)
        if value <= low + (margin if negative in previous else 0):
            active.add(negative)
        elif value >= high - (margin if positive in previous else 0):
            active.add(positive)
    return active


def virtual_axis_values(routes, axes):
    output = {}
    for source, target in routes.items():
        if source not in axes:
            continue
        value = axes[source]
        if source in MICRO_AXES:
            # The four-bit microstick can report either side of zero at rest.
            deadzone = 0.1
            value = ((value + deadzone) / (1 - deadzone) if value < -deadzone
                     else (value - deadzone) / (1 - deadzone) if value > deadzone else 0.0)
        output[target] = value
    return output
