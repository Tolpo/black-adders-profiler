import unittest

from black_adders.macro_recording import MacroRecording
from black_adders.profile import KeyStep, MAX_STEP_DELAY


class MacroRecordingTests(unittest.TestCase):
    def test_records_key_transitions_with_relative_delays_and_skips_repeats(self):
        recording = MacroRecording(12)
        recording.press('Ctrl', 17, 15_000)
        recording.press('F', 70, 15_038)
        recording.press('F', 70, 15_058)
        recording.press(None, 222, 15_081)
        recording.release('F', 70, 15_091)
        recording.release('Ctrl', 17, 15_150)

        self.assertEqual(recording.finish(15_300), (
            KeyStep(0, 'Ctrl', True), KeyStep(38, 'F', True),
            KeyStep(53, 'F', False), KeyStep(59, 'Ctrl', False),
        ))

    def test_limit_keeps_room_to_release_keys_that_are_still_down(self):
        recording = MacroRecording(4)
        recording.press('Shift', 16, 0)
        recording.press('F', 70, 30)
        recording.press('A', 65, 60)

        self.assertTrue(recording.error)
        self.assertEqual(recording.finish(60), (
            KeyStep(0, 'Shift', True), KeyStep(30, 'F', True),
            KeyStep(30, 'F', False), KeyStep(0, 'Shift', False),
        ))

    def test_releases_modifiers_by_keycode_if_tk_reports_a_different_side(self):
        recording = MacroRecording(2)
        recording.press('RightShift', 16, 1)
        recording.release('Shift', 16, 17)

        self.assertEqual(recording.finish(18), (KeyStep(0, 'RightShift', True), KeyStep(16, 'RightShift', False)))

    def test_long_delay_stops_recording_and_balances_with_maximum_delay(self):
        recording = MacroRecording(2)
        recording.press('F', 70, 25)
        recording.release('F', 70, 25 + MAX_STEP_DELAY + 1)

        self.assertTrue(recording.error)
        self.assertEqual(recording.finish(25 + MAX_STEP_DELAY + 1), (
            KeyStep(0, 'F', True), KeyStep(MAX_STEP_DELAY, 'F', False),
        ))
