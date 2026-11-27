AXES = ("X", "Y", "Z", "Rx", "Ry", "Rz", "Slider1", "Slider2")
AXIS_LABELS = {
    "X": "Náklon", "Y": "Výška", "Z": "Plyn", "Rx": "Kolečko 2",
    "Ry": "Kolečko 1", "Rz": "Směr", "Slider1": "Posuvník", "Slider2": "Posuvník 2",
}
DIRECTIONS = ("up", "up-right", "right", "down-right", "down", "down-left", "left", "up-left")
DIRECTION_LABELS = dict(zip(DIRECTIONS, ("↑", "↗", "→", "↘", "↓", "↙", "←", "↖")))
BUTTON_LABELS = {
    1: "Spoušť", 2: "Launch", 3: "Fire A", 4: "Fire B", 5: "Fire C", 6: "Pinkie",
    7: "Fire D", 8: "Fire E", 9: "Toggle 1", 10: "Toggle 2", 11: "Toggle 3",
    12: "Toggle 4", 13: "Toggle 5", 14: "Toggle 6", 15: "Druhý stupeň spouště",
    16: "Mouse Fire", 17: "Kolečko nahoru", 18: "Kolečko dolů", 19: "Stisk kolečka",
    20: "POV 2 ↑", 21: "POV 2 →", 22: "POV 2 ↓", 23: "POV 2 ←",
    24: "Throttle Hat ↑", 25: "Throttle Hat →", 26: "Throttle Hat ↓", 27: "Throttle Hat ←",
    28: "Volič režimu 1", 29: "Volič režimu 2", 30: "Volič režimu 3", 31: "Clutch",
}

CONTROLS = {f"b{number}": f"B{number:02}   {BUTTON_LABELS.get(number, 'Tlačítko')}"
            for number in range(1, 40)}
CONTROLS.update({f"p{hat}:{direction}": f"POV {hat}   {DIRECTION_LABELS[direction]}"
                 for hat in range(1, 5) for direction in DIRECTIONS})
CONTROLS.update({f"h{hat}:{direction}": f"{label}   {DIRECTION_LABELS[direction]}"
                 for hat, label in ((2, "POV 2"), (3, "Throttle Hat")) for direction in DIRECTIONS})
CONTROLS.update({f"a{axis}{sign}": f"{AXIS_LABELS[axis]}   {sign}"
                 for axis in AXES for sign in ("−", "+")})


def pressed_controls(buttons, axes, hats, previous, threshold):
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
        for sign, multiplier in (("−", -1), ("+", 1)):
            control = f"a{axis}{sign}"
            cutoff = threshold - 0.08 if control in previous else threshold
            if value * multiplier >= cutoff:
                active.add(control)
    return active
