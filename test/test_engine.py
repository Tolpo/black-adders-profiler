import unittest

from black_adders.engine import Engine
from black_adders.profile import Binding, Profile


class RecordingKeyboard:
    def __init__(self):
        self.events = []
        self.closed = False

    def send(self, key, pressed):
        self.events.append((key, pressed))

    def close(self):
        self.closed = True


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.profile = Profile()
        self.engine = Engine()
        self.keyboard = RecordingKeyboard()
        self.engine.keyboard = self.keyboard

    def step(self, *buttons, axes=None, hats=(), allow_output=True, automatic=True, manual_mode="1"):
        self.engine.update(self.profile, frozenset(buttons), axes or {}, hats, manual_mode, automatic, allow_output)

    def test_held_controls_wait_for_repress_before_activation_and_after_focus(self):
        self.profile.bindings["1"]["b1"] = Binding(("Ctrl", "F"))
        self.step(1, allow_output=False)
        self.step(1)
        self.assertEqual(self.keyboard.events, [])

        self.step()
        self.step(1)
        self.step(1, allow_output=False)
        self.step(1)
        self.assertEqual(self.keyboard.events, [("Ctrl", True), ("F", True), ("F", False), ("Ctrl", False)])

        self.step()
        self.step(1)
        self.assertEqual(self.keyboard.events[-2:], [("Ctrl", True), ("F", True)])

    def test_mode_and_pinkie_release_held_actions_and_reserve_selectors(self):
        self.profile.bindings["1"]["b1"] = Binding(("A",))
        self.profile.bindings["2"]["b1"] = Binding(("B",))
        self.profile.bindings["2"]["b29"] = Binding(("C",))
        self.profile.bindings["2+"]["b1"] = Binding(("D",))
        self.profile.bindings["2+"]["b6"] = Binding(("E",))

        self.step(28)
        self.step(28, 1)
        self.step(29, 1)
        self.step(29)
        self.step(29, 1)
        self.step(29, 6, 1)
        self.step(29, 6)
        self.step(29, 6, 1)
        self.step(29, 6)

        self.assertEqual(self.engine.layer, "2+")
        self.assertEqual(self.keyboard.events, [
            ("A", True), ("A", False), ("B", True), ("B", False), ("D", True), ("D", False),
        ])

    def test_manual_mode_and_disabled_pinkie_make_buttons_assignable(self):
        self.profile.pinkie = False
        self.profile.bindings["3"]["b6"] = Binding(("P",))
        self.profile.bindings["3"]["b28"] = Binding(("Q",))
        self.step(automatic=False, manual_mode="3")
        self.step(6, 28, automatic=False, manual_mode="3")

        self.assertEqual(self.engine.layer, "3")
        self.assertCountEqual(self.keyboard.events, [("P", True), ("Q", True)])

    def test_two_controls_keep_a_shared_key_held_until_both_release(self):
        self.profile.bindings["1"]["b1"] = Binding(("Ctrl", "A"))
        self.profile.bindings["1"]["b2"] = Binding(("Ctrl", "B"))
        self.step()
        self.step(1)
        self.step(1, 2)
        self.step(2)
        self.step()

        self.assertEqual(self.keyboard.events, [
            ("Ctrl", True), ("A", True), ("B", True), ("A", False), ("B", False), ("Ctrl", False),
        ])

    def test_axis_hysteresis_and_hat_diagonal(self):
        self.profile.bindings["1"]["aX+"] = Binding(("Right",))
        self.profile.bindings["1"]["h2:up-right"] = Binding(("Space",))
        self.step(axes={"X": 0.0})
        self.step(20, 21, axes={"X": 0.8})
        self.step(20, 21, axes={"X": 0.68})
        self.assertEqual(self.keyboard.events, [("Right", True), ("Space", True)])

        self.step(20, axes={"X": 0.63})
        self.assertEqual(self.keyboard.events[-2:], [("Space", False), ("Right", False)])

    def test_reset_releases_keys_and_clears_previous_input(self):
        self.profile.bindings["1"]["b1"] = Binding(("Shift", "G"))
        self.step()
        self.step(1)
        self.engine.reset()

        self.assertEqual(self.keyboard.events[-2:], [("G", False), ("Shift", False)])
        self.assertTrue(self.keyboard.closed)
        self.assertIsNone(self.engine.keyboard)
        self.assertIsNone(self.engine.layer)
        self.assertFalse(self.engine.active or self.engine.blocked or self.engine.sent)


if __name__ == "__main__":
    unittest.main()
