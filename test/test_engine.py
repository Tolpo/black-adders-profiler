import unittest

from black_adders.engine import Engine
from black_adders.profile import Binding, KeyMacro, KeyStep, Profile


class RecordingKeyboard:
    def __init__(self):
        self.events = []
        self.closed = False

    def send(self, key, pressed):
        self.events.append((key, pressed))

    def scroll(self, detents):
        self.events.append(("wheel", detents))

    def close(self):
        self.closed = True


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.profile = Profile()
        self.engine = Engine()
        self.keyboard = RecordingKeyboard()
        self.engine.keyboard = self.keyboard

    def step(self, *buttons, axes=None, hats=(), allow_output=True, automatic=True, manual_mode="1", now=None,
             button_output=None):
        self.engine.update(self.profile, frozenset(buttons), axes or {}, hats, manual_mode, automatic, allow_output,
                           now=now, button_output=button_output)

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

    def test_wheel_actions_pulse_only_when_pressed_in_their_layer(self):
        self.profile.bindings["1+"]["b17"] = Binding((), "Scroll Up", wheel=1)
        self.profile.bindings["1+"]["b18"] = Binding((), "Scroll Down", wheel=-1)

        self.step(28, 6, 17, allow_output=False)
        self.step(28, 6, 17)
        self.step(28, 6)
        self.step(28, 6, 17)
        self.step(28, 6, 17)
        self.step(28, 6, 18)
        self.step(28)
        self.step(28, 18)

        self.assertEqual(self.keyboard.events, [("wheel", 1), ("wheel", -1)])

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

    def test_repeated_shifted_chords_never_send_base_virtual_buttons(self):
        self.profile.virtual_buttons = (6, 7, 8, 28)
        self.profile.bindings["1+"]["b8"] = Binding(("Alt", "P"))
        log = self.keyboard.events

        def output(buttons):
            log.append(("virtual", buttons))

        self.step(28, button_output=output)
        self.step(28, 7, button_output=output)
        self.assertEqual(log[-1], ("virtual", {7}))
        self.step(28, 6, 7, 8, button_output=output)
        self.assertEqual(log[-3:], [("virtual", set()), ("Alt", True), ("P", True)])
        for _ in range(3):
            self.step(28, 6, button_output=output)
            self.step(28, 6, 8, button_output=output)
            self.assertEqual(log[-3:], [("virtual", set()), ("Alt", True), ("P", True)])
        self.step(28, 8, button_output=output)
        self.assertEqual(log[-3:], [("virtual", set()), ("P", False), ("Alt", False)])
        self.step(28, button_output=output)
        self.step(28, 8, button_output=output)
        self.assertEqual(log[-1], ("virtual", {8}))

    def test_virtual_buttons_wait_for_fresh_press_when_output_resumes(self):
        self.engine.keyboard = None
        self.profile.virtual_buttons = (7,)
        snapshots = []
        self.step(button_output=snapshots.append)
        self.step(7, button_output=snapshots.append)
        self.step(7, allow_output=False, button_output=snapshots.append)
        self.step(7, button_output=snapshots.append)
        self.step(button_output=snapshots.append)
        self.step(7, button_output=snapshots.append)
        self.assertEqual(snapshots, [set(), {7}, set(), set(), set(), {7}])

    def test_manual_mode_and_disabled_pinkie_make_buttons_assignable(self):
        self.profile.pinkie = False
        self.profile.bindings["3"]["b6"] = Binding(("P",))
        self.profile.bindings["3"]["b28"] = Binding(("Q",))
        self.step(automatic=False, manual_mode="3")
        self.step(6, 28, automatic=False, manual_mode="3")

        self.assertEqual(self.engine.layer, "3")
        self.assertCountEqual(self.keyboard.events, [("P", True), ("Q", True)])

    def test_disabled_selector_position_uses_first_enabled_base_and_pinkie(self):
        self.profile.enabled_modes = ("1", "3")
        self.profile.bindings["1"]["b1"] = Binding(("A",))
        self.profile.bindings["1+"]["b1"] = Binding(("C",))
        self.profile.bindings["2"]["b1"] = Binding(("B",))

        self.step(29)
        self.step(29, 1)
        self.assertEqual(self.engine.layer, "1")
        self.assertEqual(self.keyboard.events, [("A", True)])

        self.step(29, 6)
        self.step(29, 6, 1)
        self.assertEqual(self.engine.layer, "1+")
        self.assertEqual(self.keyboard.events[-2:], [("A", False), ("C", True)])

        self.profile.enabled_modes = ("1", "2", "3")
        self.step(29)
        self.step(29, 1)
        self.assertEqual(self.engine.layer, "2")
        self.assertEqual(self.keyboard.events[-2:], [("C", False), ("B", True)])

        self.profile.enabled_modes = ("3",)
        self.step(automatic=False, manual_mode="1")
        self.assertEqual(self.engine.layer, "3")

    def test_selector_keeps_last_position_until_one_valid_contact_is_reported(self):
        self.profile.bindings["1"]["b1"] = Binding(("A",))
        self.profile.bindings["3"]["b1"] = Binding(("C",))
        self.step(30)
        self.step()
        self.step(28, 30)
        self.step(1)
        self.assertEqual(self.engine.layer, "3")
        self.assertEqual(self.keyboard.events, [("C", True)])

        self.step(28, 1)
        self.step(28)
        self.step(28, 1)
        self.assertEqual(self.engine.layer, "1")
        self.assertEqual(self.keyboard.events, [("C", True), ("C", False), ("A", True)])

        self.engine.reset()
        self.step(manual_mode="2")
        self.assertEqual(self.engine.layer, "2")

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

    def test_directional_axis_runs_a_timed_sequence_for_movement_away_from_center(self):
        self.profile.axis_steps["1+"]["Ry"] = 4
        self.profile.bindings["1+"]["aRy+"] = Binding((), "Gain Up", KeyMacro(press=(
            KeyStep(0, "F4", True), KeyStep(15, "F4", False),
            KeyStep(15, "F4", True), KeyStep(15, "F4", False),
        )))
        self.profile.bindings["1+"]["aRy−"] = Binding(("F3",))

        self.step(28, 6, axes={"Ry": 0.35}, now=0.00)
        self.step(28, 6, axes={"Ry": 0.84}, now=0.01)
        self.assertEqual(self.keyboard.events, [])
        self.step(28, 6, axes={"Ry": 0.86}, now=0.02)
        self.assertIn("aRy+", self.engine.active)
        for timestamp in (0.040, 0.060, 0.080, 0.100, 0.120):
            self.step(28, 6, axes={"Ry": 0.86}, now=timestamp)
        self.assertEqual(self.keyboard.events, [("F4", True), ("F4", False)] * 2)

        self.step(28, 6, axes={"Ry": 0.32}, now=0.13)
        self.assertIn("aRy−", self.engine.active)
        self.step(28, 6, axes={"Ry": 0.32}, now=0.17)
        self.assertEqual(self.keyboard.events[-2:], [("F3", True), ("F3", False)])

    def test_directional_axis_drops_queued_motion_and_rebaselines_on_focus_and_layer_change(self):
        self.profile.axis_steps["1+"]["Ry"] = 4
        self.profile.bindings["1+"]["aRy+"] = Binding(("F4",))
        self.step(28, 6, axes={"Ry": -1.0}, now=0.00)
        self.step(28, 6, axes={"Ry": 1.0}, now=0.01)
        self.step(28, 6, axes={"Ry": 1.0}, now=0.020, allow_output=False)
        self.step(28, 6, axes={"Ry": -1.0}, now=0.030, allow_output=False)
        self.step(28, 6, axes={"Ry": 1.0}, now=0.040)
        self.step(28, axes={"Ry": -1.0}, now=0.050)
        self.step(28, 6, axes={"Ry": 1.0}, now=0.060)
        self.step(28, 6, axes={"Ry": 1.0}, now=0.070)

        self.assertEqual(self.keyboard.events, [("F4", True), ("F4", False)])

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

    def test_macro_finishes_after_release_and_preserves_short_key_hold_on_late_poll(self):
        macro = KeyMacro((KeyStep(0, "Ctrl", True), KeyStep(5, "F", True),
                          KeyStep(5, "F", False), KeyStep(5, "Ctrl", False)))
        self.profile.bindings["1"]["b1"] = Binding((), macro=macro)
        self.step(now=0.0)
        self.step(1, now=1.0)
        self.assertAlmostEqual(self.engine.next_deadline, 1.005)
        self.step(now=2.0)
        self.step(now=2.001)
        self.assertEqual(self.keyboard.events, [("Ctrl", True), ("F", True)])

        self.step(now=2.006)
        self.step(now=2.012)
        self.assertEqual(self.keyboard.events[-2:], [("F", False), ("Ctrl", False)])
        self.assertIsNone(self.engine.next_deadline)

    def test_non_macro_press_row_is_cancelled_on_early_release(self):
        macro = KeyMacro((KeyStep(0, "Ctrl", True), KeyStep(3025, "F", True)),
                         finish_press_on_release=False)
        self.profile.bindings["1"]["b1"] = Binding((), macro=macro)
        self.step(now=0.0)
        self.step(1, now=1.0)
        self.step(now=1.5)
        self.step(now=6.0)
        self.assertEqual(self.keyboard.events, [("Ctrl", True), ("Ctrl", False)])

    def test_rapid_repress_keeps_the_previous_delayed_release(self):
        self.profile.bindings["1"]["b1"] = Binding((), macro=KeyMacro(release=(
            KeyStep(50, "F", True), KeyStep(10, "F", False),
        )))
        self.step(now=0.0)
        self.step(1, now=0.1)
        self.step(now=0.2)
        self.step(1, now=0.21)
        self.assertAlmostEqual(self.engine.next_deadline, 0.25)
        self.step(now=0.23)
        for timestamp in (0.251, 0.262, 0.281, 0.292):
            self.step(now=timestamp)

        self.assertEqual(self.keyboard.events, [("F", True), ("F", False)] * 2)
        self.assertIsNone(self.engine.next_deadline)

    def test_repeated_shifted_taps_keep_a_visible_gap_between_pulses(self):
        self.profile.bindings["1+"]["b5"] = Binding((), macro=KeyMacro(press=(
            KeyStep(0, "J", True), KeyStep(143, "J", False),
        )))
        self.step(28, 6, now=0)
        self.step(28, 6, 5, now=0.1)
        self.step(28, 6, now=0.14)
        self.step(28, 6, 5, now=0.233)
        self.assertEqual(self.keyboard.events, [("J", True)])
        self.step(28, 6, 5, now=0.244)
        self.step(28, 6, now=0.270)
        self.assertEqual(self.keyboard.events, [("J", True), ("J", False)])
        self.assertAlmostEqual(self.engine.next_deadline, 0.279)

        # Even a tap that begins and ends before the next pulse is sent must be kept.
        self.step(28, 6, 5, now=0.275)
        self.step(28, 6, now=0.278)
        for timestamp in (0.280, 0.424, 0.460, 0.604):
            self.step(28, 6, now=timestamp)

        self.assertEqual(self.engine.layer, "1+")
        self.assertEqual(self.keyboard.events, [("J", True), ("J", False)] * 3)
        self.assertIsNone(self.engine.next_deadline)

    def test_tap_just_after_a_natural_key_release_waits_for_the_gap(self):
        self.profile.bindings["1"]["b1"] = Binding((), macro=KeyMacro(press=(
            KeyStep(0, "F", True), KeyStep(100, "F", False),
        )))
        self.step(now=0.0)
        self.step(1, now=0.1)
        self.step(now=0.2)
        self.step(1, now=0.21)
        self.assertEqual(self.keyboard.events, [("F", True), ("F", False)])
        self.assertAlmostEqual(self.engine.next_deadline, 0.235)
        self.step(now=0.236)
        self.step(now=0.337)
        self.assertEqual(self.keyboard.events, [("F", True), ("F", False)] * 2)

    def test_layer_change_releases_the_old_chord_before_reusing_its_key(self):
        self.profile.bindings["1"]["b11"] = Binding(("Shift", "J"))
        self.profile.bindings["1+"]["b5"] = Binding(("J",))
        self.step(28, now=0)
        self.step(28, 11, now=0.1)
        self.step(28, 6, 5, now=0.2)
        self.step(28, 6, now=0.3)

        self.assertEqual(self.keyboard.events, [("Shift", True), ("J", True), ("J", False),
                                                ("Shift", False), ("J", True), ("J", False)])

    def test_queuing_a_pulse_does_not_release_a_key_held_by_another_control(self):
        self.profile.bindings["1+"]["b5"] = Binding((), macro=KeyMacro(press=(
            KeyStep(0, "J", True), KeyStep(143, "J", False),
        )))
        self.profile.bindings["1+"]["b7"] = Binding(("J",))
        self.step(28, 6, now=0)
        self.step(28, 6, 5, 7, now=0.1)
        self.step(28, 6, 7, now=0.14)
        self.step(28, 6, 5, 7, now=0.233)
        self.step(28, 6, 7, now=0.273)
        self.step(28, 6, 7, now=0.4)
        self.step(28, 6, now=0.5)
        self.step(28, 6, now=0.55)

        self.assertEqual(self.keyboard.events, [("J", True), ("J", False)])

    def test_layer_change_releases_keys_from_an_older_finishing_press(self):
        self.profile.bindings["1"]["b1"] = Binding((), macro=KeyMacro(press=(
            KeyStep(0, "Ctrl", True), KeyStep(50, "F", True), KeyStep(100, "F", False),
        )))
        self.step(28, now=0.0)
        self.step(28, 1, now=0.1)
        self.step(28, now=0.11)
        self.step(28, 1, now=0.12)
        self.step(28, 1, now=0.151)
        self.assertEqual(self.keyboard.events, [("Ctrl", True), ("F", True)])
        self.step(29, 1, now=0.16)
        self.step(29, now=0.3)

        self.assertEqual(self.keyboard.events[-2:], [("F", False), ("Ctrl", False)])
        self.assertIsNone(self.engine.next_deadline)

    def test_repeat_stops_on_release_while_a_shared_modifier_is_held(self):
        macro = KeyMacro((KeyStep(0, "Ctrl", True),), (KeyStep(5, "F", True),),
                         (KeyStep(0, "F", False), KeyStep(5, "Ctrl", False)))
        self.profile.bindings["1"]["b1"] = Binding((), macro=macro)
        self.profile.bindings["1"]["b2"] = Binding(("Ctrl", "A"))
        self.step(now=0.0)
        self.step(1, 2, now=1.0)
        self.step(1, 2, now=1.01)
        self.step(1, 2, now=1.02)
        self.step(2, now=1.03)
        self.step(2, now=1.04)
        self.step(now=1.05)

        self.assertEqual(self.keyboard.events, [
            ("Ctrl", True), ("A", True), ("F", True), ("F", True),
            ("F", False), ("A", False), ("Ctrl", False),
        ])

    def test_focus_and_layer_changes_cancel_macros_and_release_their_keys(self):
        macro = KeyMacro((KeyStep(0, "Ctrl", True), KeyStep(100, "F", True)))
        self.profile.bindings["1"]["b1"] = Binding((), macro=macro)
        self.step(28, now=0.0)
        self.step(28, 1, now=1.0)
        self.step(29, 1, now=1.1)
        self.step(28, now=1.2)
        self.step(28, 1, now=2.0)
        self.step(28, 1, now=2.1, allow_output=False)
        self.step(28, 1, now=2.3)
        self.assertEqual(self.keyboard.events, [("Ctrl", True), ("Ctrl", False)] * 2)

    def test_routed_axis_stays_in_monitor_without_triggering_its_directional_keys(self):
        self.profile.bindings["1"]["aMicroX+"] = Binding(("F",))
        self.profile.axis_routes["1"]["MicroX"] = "X"
        self.step(axes={"MicroX": 0.0})
        self.step(axes={"MicroX": 0.9})

        self.assertIn("aMicroX+", self.engine.active)
        self.assertEqual(self.keyboard.events, [])


if __name__ == "__main__":
    unittest.main()
