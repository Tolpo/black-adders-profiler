from collections import deque
from itertools import chain, repeat
from time import monotonic

from .controls import pressed_controls
from .profile import KeyMacro, KeyStep


_MAX_AXIS_PULSES = 32
_MIN_KEY_PULSE_GAP = 0.035


class _MacroRun:
    def __init__(self, macro, now, *, held=True, previous_pulse=None):
        self.macro = macro
        self.held = held
        self.keys = {}
        self.previous_pulse = previous_pulse
        if macro.press:
            self._start("press", now)
        else:
            self._continue_after_press(now)

    def _start(self, phase, now):
        self.phase = phase
        self.steps = getattr(self.macro, phase, ())
        self.index = 0
        self.due = now + self.steps[0].delay_ms / 1000 if self.steps else None

    def _start_release(self, now):
        self._start("release" if self.macro.release else "done", now)

    def _continue_after_press(self, now):
        if self.held:
            self._start("repeat" if self.macro.repeat else "waiting", now)
        else:
            self._start_release(now)

    def release(self, now):
        if not self.held:
            return
        self.held = False
        if self.phase != "press" or not self.macro.finish_press_on_release:
            self._start_release(now)

    def is_immediate_key_pulse(self):
        press = self.macro.press
        return (len(press) == 2 and not self.macro.repeat and not self.macro.release
                and press[0].pressed and press[0].delay_ms == 0
                and press[0].key == press[1].key and not press[1].pressed)

    @property
    def deadline(self):
        if self.previous_pulse is not None and self.previous_pulse.phase != "done":
            return None
        return self.due

    def take_step(self, now, last_key_up):
        if self.deadline is None:
            return None
        self.previous_pulse = None
        if self.phase == "press" and self.index == 0 and self.is_immediate_key_pulse():
            released_at = last_key_up.get(self.steps[0].key)
            if released_at is not None:
                self.due = max(self.due, released_at + _MIN_KEY_PULSE_GAP)
        if self.due is None or self.due > now:
            return None
        step = self.steps[self.index]
        self.index += 1
        if self.index < len(self.steps):
            # Measure from the emitted step so a late poll does not shorten a key press.
            self.due = now + self.steps[self.index].delay_ms / 1000
        elif self.phase == "press":
            self._continue_after_press(now)
        elif self.phase == "repeat":
            self._start("repeat", now)
        else:
            self._start("done", now)
        return step


class Engine:
    """Translate joystick snapshots into held keys and timed key commands."""

    def __init__(self):
        self.keyboard = None
        self.active = set()
        self.blocked = set()
        self.sent = []
        self.layer = None
        self.hardware_mode = None
        self._macros = {}
        self._finishing_macros = []
        self._last_key_up = {}
        self._axis_positions = {}
        self._axis_pulses = {}
        self._axis_output = False

    @property
    def next_deadline(self):
        return min((deadline for run in self._macro_runs() if (deadline := run.deadline) is not None), default=None)

    def _macro_runs(self):
        return chain(self._finishing_macros, self._macros.values())

    def update(self, profile, buttons, axes, hats, mode, automatic, allow_output, *, now=None, button_output=None):
        detected_modes = [button for button in (28, 29, 30) if button in buttons]
        # The switch can briefly report no contact or two contacts in transit.
        if len(detected_modes) == 1:
            self.hardware_mode = str(detected_modes[0] - 27)
        if automatic and self.hardware_mode is not None:
            mode = self.hardware_mode
        shifted = profile.pinkie and 6 in buttons
        layer = profile.mode_for(mode) + ("+" if shifted else "")
        layer_changed = layer != self.layer
        relative = profile.steps_for(layer)
        absolute = {axis: value for axis, value in axes.items() if axis not in relative} if relative else axes
        active = pressed_controls(buttons, absolute, hats, self.active, profile.threshold, profile.limits_for(layer))
        motion = self._axis_motion(profile, layer, axes, relative, layer_changed, allow_output and self.keyboard is not None)
        newly_pressed = active - self.active
        if layer_changed or not allow_output:
            # Wait for a fresh physical press after arming or changing layers.
            self.blocked.update(active if not allow_output or self.layer is None else active & self.active)
        self.blocked.intersection_update(active)
        self.active = active | motion
        self.layer = layer

        reserved = {"b6"} if profile.pinkie else set()
        if automatic:
            reserved.update(("b28", "b29", "b30"))
        eligible = active - self.blocked - reserved
        if button_output is not None:
            # Release the game's base buttons before emitting the shift layer's keyboard output.
            routed = frozenset(button for button in profile.virtual_buttons if f"b{button}" in eligible)
            button_output(routed if allow_output and not shifted else frozenset())

        if self.keyboard is None:
            return
        if not allow_output:
            self.suspend()
            return
        timestamp = monotonic() if now is None else now
        if layer_changed:
            self._macros.clear()
            self._finishing_macros.clear()
            # A new binding can use the same key with different modifiers.
            # Release the old layer so the game sees a new key press.
            self._sync_keys({}, timestamp)

        eligible.difference_update(f"a{axis}{sign}" for axis in profile.routes_for(layer) for sign in ("−", "+"))
        chords = {}
        macros = {}
        scrolls = []
        for control in sorted(eligible):
            binding = profile.binding(layer, control)
            if binding is None:
                continue
            if binding.wheel:
                if control in newly_pressed:
                    scrolls.append(binding.wheel)
            elif binding.macro is None:
                chords.update(dict.fromkeys(binding.keys))
            else:
                macros[control] = binding.macro

        for control, run in tuple(self._macros.items()):
            if control not in macros:
                run.release(timestamp)
            if run.phase == "done":
                del self._macros[control]
        self._finishing_macros = [run for run in self._finishing_macros if run.phase != "done"]
        for control, macro in macros.items():
            run = self._macros.get(control)
            if run is None or not run.held or run.macro != macro:
                previous_pulse = None
                if run is not None and not run.held:
                    self._finishing_macros.append(run)
                    if run.macro == macro and run.is_immediate_key_pulse():
                        previous_pulse = run
                self._macros[control] = _MacroRun(macro, timestamp, previous_pulse=previous_pulse)
        self._start_axis_pulses(timestamp, scrolls)

        self._sync_keys(chords, timestamp)
        for run in self._macro_runs():
            # A late poll must still expose short press and release transitions to the game.
            step = run.take_step(timestamp, self._last_key_up)
            if step is None:
                continue
            if step.pressed:
                if step.key in run.keys:
                    repeat = getattr(self.keyboard, "repeat", None)
                    if repeat is not None:
                        repeat(step.key)
                    else:
                        self.keyboard.send(step.key, True)
                run.keys[step.key] = None
            else:
                run.keys.pop(step.key, None)
            self._sync_keys(chords, timestamp)

        for detents in scrolls:
            self.keyboard.scroll(detents)

    def _axis_motion(self, profile, layer, axes, relative, layer_changed, output):
        previous = self._axis_positions
        if layer_changed or output != self._axis_output:
            previous = {}
            self._axis_pulses.clear()
        self._axis_output = output
        self._axis_positions = {}
        motion = set()
        for axis, rate in relative.items():
            if axis not in axes:
                self._axis_pulses.pop(axis, None)
                continue
            value = axes[axis]
            before, remainder = previous.get(axis, (value, 0.0))
            # Linearly map legacy sensitivity N to N steps per full travel from -1 to +1.
            movement = remainder + (value - before) * rate / 2
            steps = int(round(movement, 9))
            self._axis_positions[axis] = value, movement - steps
            if not steps:
                continue
            control = f"a{axis}{'+' if steps > 0 else '−'}"
            motion.add(control)
            if not output:
                continue
            binding = profile.binding(layer, control)
            if binding is not None and (binding.keys or binding.macro or binding.wheel):
                pending = self._axis_pulses.setdefault(axis, deque())
                pending.extend(repeat((control, binding), min(abs(steps), _MAX_AXIS_PULSES - len(pending))))
        return motion

    def _start_axis_pulses(self, now, scrolls):
        for axis, pending in self._axis_pulses.items():
            if not pending or f"a{axis}+" in self._macros or f"a{axis}−" in self._macros:
                continue
            control, binding = pending.popleft()
            if binding.wheel:
                scrolls.append(binding.wheel)
                continue
            if binding.macro:
                macro = binding.macro
                pulse = KeyMacro(press=macro.press or macro.repeat, release=macro.release)
            else:
                press = tuple(KeyStep(0, key, True) for key in binding.keys)
                release = tuple(KeyStep(35 if index == 0 else 0, key, False)
                                for index, key in enumerate(reversed(binding.keys)))
                pulse = KeyMacro(press=press, release=release)
            self._macros[control] = _MacroRun(pulse, now, held=False)

    def _sync_keys(self, chords, now):
        desired = chords.copy()
        for run in self._macro_runs():
            desired.update(run.keys)
        for key in reversed(self.sent.copy()):
            if key not in desired:
                self.keyboard.send(key, False)
                self.sent.remove(key)
                self._last_key_up[key] = now
        for key in desired:
            if key not in self.sent:
                self.keyboard.send(key, True)
                self.sent.append(key)

    def suspend(self):
        self.blocked.update(self.active)
        self._macros.clear()
        self._finishing_macros.clear()
        self._last_key_up.clear()
        self._axis_pulses.clear()
        self._axis_output = False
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
        self.hardware_mode = None
        self._axis_positions.clear()
