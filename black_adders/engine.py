from .controls import pressed_controls


class Engine:
    """Translate a joystick snapshot into a set of held keyboard positions."""

    def __init__(self):
        self.keyboard = None
        self.active = set()
        self.blocked = set()
        self.sent = []
        self.layer = None

    def update(self, profile, buttons, axes, hats, mode, automatic, allow_output):
        if automatic:
            mode = next((str(button - 27) for button in (28, 29, 30) if button in buttons), mode)
        shifted = profile.pinkie and 6 in buttons
        layer = mode + ("+" if shifted else "")
        active = pressed_controls(buttons, axes, hats, self.active, profile.threshold)
        if layer != self.layer or not allow_output:
            # Wait for a fresh physical press after arming or changing layers.
            self.blocked.update(active if not allow_output or self.layer is None else active & self.active)
        self.blocked.intersection_update(active)
        self.active = active
        self.layer = layer

        if self.keyboard is None:
            return
        reserved = {"b6"} if profile.pinkie else set()
        if automatic:
            reserved.update(("b28", "b29", "b30"))
        desired = {}
        if allow_output:
            for control in sorted(active - self.blocked - reserved):
                binding = profile.binding(layer, control)
                if binding:
                    desired.update(dict.fromkeys(binding.keys))
        for key in reversed(self.sent.copy()):
            if key not in desired:
                self.keyboard.send(key, False)
                self.sent.remove(key)
        for key in desired:
            if key not in self.sent:
                self.keyboard.send(key, True)
                self.sent.append(key)

    def suspend(self):
        self.blocked.update(self.active)
        if self.keyboard is None:
            return
        error = None
        for key in reversed(self.sent.copy()):
            try:
                self.keyboard.send(key, False)
            except OSError as failure:
                error = failure
            else:
                self.sent.remove(key)
        if error:
            raise error

    def close(self):
        try:
            self.suspend()
        finally:
            if self.keyboard is not None:
                try:
                    self.keyboard.close()
                finally:
                    self.keyboard = None
                    self.sent.clear()

    def reset(self):
        self.close()
        self.active.clear()
        self.blocked.clear()
        self.layer = None
