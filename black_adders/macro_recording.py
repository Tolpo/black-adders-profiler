"""Collect timed keyboard transitions during an explicit macro recording."""

from .profile import KeyStep, MAX_STEP_DELAY


class MacroRecording:
    def __init__(self, limit):
        self.limit = limit
        self.steps = []
        self.held = {}
        self.last_time = None
        self.error = ""

    def _append(self, key, pressed, timestamp):
        delay = 0 if self.last_time is None else timestamp - self.last_time
        if delay > MAX_STEP_DELAY:
            self.error = f"Nahrávání skončilo po prodlevě delší než {MAX_STEP_DELAY} ms."
            return False
        self.steps.append(KeyStep(delay, key, pressed))
        self.last_time = timestamp
        return True

    def press(self, key, code, timestamp):
        identity = (key, code)
        if key is None or identity in self.held:
            return
        # Keep one slot for each key's release, including while the user clicks Stop.
        if len(self.steps) + len(self.held) + 2 > self.limit:
            self.error = "Nahrávání dosáhlo limitu kroků vybrané fáze."
        elif self._append(key, True, timestamp):
            self.held[identity] = None

    def release(self, key, code, timestamp):
        identity = (key, code)
        if identity not in self.held:
            # Tk on Windows may report a different modifier side on release.
            identity = next((held for held in self.held if held[1] == code), None)
        if identity is not None and self._append(identity[0], False, timestamp):
            del self.held[identity]

    def finish(self, timestamp):
        if self.held:
            # Balance the recorded presses within the saved macro format's delay limit.
            end = min(timestamp, self.last_time + MAX_STEP_DELAY)
            if end != timestamp and not self.error:
                self.error = f"Poslední prodleva dosáhla limitu {MAX_STEP_DELAY} ms."
            for key, _code in reversed(self.held):
                self._append(key, False, end)
            self.held.clear()
        return tuple(self.steps)
