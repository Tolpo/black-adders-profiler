import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from black_adders.profile import Binding, LAYERS, MAX_PROFILE_BYTES, Profile, load_profile, save_profile


class ProfileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "pilot.bap.json"

    def test_round_trip_preserves_chords_overrides_and_inheritance(self):
        profile = Profile(name="Černá zmije", names={"1": "Přistání"}, threshold=0.61, pinkie=True, automatic=False)
        profile.bindings["1"]["b1"] = Binding(("Ctrl", "Shift", "F"), "Vysuň podvozek")
        profile.bindings["1"]["b2"] = Binding(("G",))
        profile.bindings["1+"]["b2"] = Binding(())
        profile.bindings["3"]["p1:up-right"] = Binding(("Right", "Up"))

        save_profile(profile, self.path)
        restored = load_profile(self.path)

        self.assertEqual(restored, profile)
        self.assertEqual(restored.binding("1+", "b1"), profile.bindings["1"]["b1"])
        self.assertEqual(restored.binding("1+", "b2"), Binding(()))
        self.assertIsNone(restored.binding("2", "b2"))

    def test_minimal_json_with_bom_and_existing_profile_defaults(self):
        self.path.write_text('{"version": 1, "name": " Test "}', encoding="utf-8-sig")
        profile = load_profile(self.path)
        self.assertEqual(profile.name, "Test")
        self.assertEqual(profile.threshold, 0.72)
        self.assertTrue(profile.pinkie)
        self.assertTrue(profile.automatic)
        self.assertEqual(tuple(profile.bindings), LAYERS)

    def test_invalid_profiles_are_rejected(self):
        invalid = (
            {"version": True},
            {"name": "  "},
            {"threshold": float("nan")},
            {"pinkie": 1},
            {"automatic": "false"},
            {"bindings": {"4": {}}},
            {"bindings": {"1": {"b0": {"keys": ["A"]}}}},
            {"bindings": {"1": {"b1": {"keys": ["Ctrl", "Ctrl"]}}}},
            {"bindings": {"1": {"b1": {"keys": ["Unknown"]}}}},
            {"bindings": {"1": {"b1": {"keys": "A"}}}},
        )
        for overrides in invalid:
            with self.subTest(overrides=overrides):
                self.path.write_text(json.dumps({"version": 1, "name": "Test", **overrides}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_profile(self.path)

    def test_limits_input_files(self):
        self.path.write_bytes(b" " * (MAX_PROFILE_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "4 MB"):
            load_profile(self.path)

    def test_failed_replacement_keeps_previous_profile_and_cleans_temp_file(self):
        save_profile(Profile(name="Původní"), self.path)
        with patch("black_adders.profile.os.replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                save_profile(Profile(name="Nový"), self.path)

        self.assertEqual(load_profile(self.path).name, "Původní")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])


if __name__ == "__main__":
    unittest.main()
