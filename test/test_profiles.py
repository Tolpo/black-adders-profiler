import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from black_adders.controls import BMS_VIRTUAL_ROUTES, NATIVE_AXIS, VIRTUAL_AXES, virtual_axis_values
from black_adders.profile import Binding, LAYERS, MAX_PROFILE_BYTES, MODES, Profile, load_profile, save_profile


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
        self.assertEqual(profile.enabled_modes, MODES)
        self.assertEqual(profile.virtual_buttons, ())

    def test_virtual_buttons_round_trip_with_order_and_duplicates_normalized(self):
        self.path.write_text(json.dumps({
            "version": 5, "name": "Virtual buttons", "virtualButtons": [39, 3, 1, 3],
        }), encoding="utf-8")
        profile = load_profile(self.path)
        self.assertEqual(profile.virtual_buttons, (1, 3, 39))
        save_profile(profile, self.path)
        stored = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(stored["version"], 5)
        self.assertEqual(stored["virtualButtons"], [1, 3, 39])
        self.assertEqual(load_profile(self.path), profile)

    def test_disabled_modes_round_trip_with_editable_saved_bindings(self):
        profile = Profile(enabled_modes=("1", "3"))
        profile.bindings["2"]["b1"] = Binding(("B",), "Druhý režim")
        profile.axis_routes["2"].update(MicroX="X", MicroY="X")
        save_profile(profile, self.path)

        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(payload["version"], 4)
        self.assertEqual(payload["enabledModes"], ["1", "3"])
        restored = load_profile(self.path)
        self.assertEqual(restored, profile)
        self.assertFalse(restored.uses_micro_axes())
        self.assertIsNone(restored.conflicting_axis_layer())
        restored.enabled_modes = MODES
        self.assertEqual(restored.binding("2", "b1"), Binding(("B",), "Druhý režim"))
        self.assertTrue(restored.uses_micro_axes())
        self.assertEqual(restored.conflicting_axis_layer(), "2")

    def test_invalid_profiles_are_rejected(self):
        invalid = (
            {"version": True},
            {"name": "  "},
            {"threshold": float("nan")},
            {"pinkie": 1},
            {"automatic": "false"},
            {"enabledModes": []},
            {"enabledModes": ["1", "4"]},
            {"enabledModes": ["1", "1"]},
            {"enabledModes": "1"},
            {"virtualButtons": [0]},
            {"virtualButtons": [40]},
            {"virtualButtons": [True]},
            {"virtualButtons": ["1"]},
            {"virtualButtons": 1},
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

    def test_axis_routes_survive_export_with_explicit_pinkie_override(self):
        profile = Profile(name="Microstick")
        profile.axis_routes["1"].update(MicroX="X", MicroY="Y")
        profile.axis_routes["1+"].update(MicroX="", MicroY="Rz")
        profile.axis_limits["1+"]["MicroX"] = (30, 70)
        save_profile(profile, self.path)
        restored = load_profile(self.path)
        self.assertEqual(restored, profile)
        self.assertEqual(restored.routes_for("1+"), {"MicroY": "Rz"})
        self.assertEqual(virtual_axis_values(restored.routes_for("1"), {"MicroX": -1.0, "MicroY": 0.08}),
                         {"X": -1.0, "Y": 0.0})

    def test_rejects_duplicate_virtual_targets_through_pinkie_inheritance(self):
        self.path.write_text(json.dumps({"version": 2, "name": "Test", "axisRoutes": {
            "1": {"MicroX": "X"}, "1+": {"MicroY": "X"},
        }}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "stejnou virtuální osu"):
            load_profile(self.path)

    def test_native_routes_do_not_allocate_a_virtual_axis(self):
        profile = Profile(name="Nativní microstick")
        profile.axis_routes["1"].update(MicroX=NATIVE_AXIS, MicroY=NATIVE_AXIS, Slider1="Z")
        profile.axis_routes["1+"]["MicroX"] = ""
        save_profile(profile, self.path)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["version"], 3)
        restored = load_profile(self.path)
        self.assertTrue(restored.uses_micro_axes())
        self.assertEqual(restored.virtual_routes_for("1"), {"Slider1": "Z"})
        self.assertEqual(restored.routes_for("1+"), {"MicroY": NATIVE_AXIS, "Slider1": "Z"})

    def test_bms_routes_are_opt_in_and_retain_stored_key_bindings(self):
        profile = Profile(enabled_modes=("1", "3"))
        profile.axis_routes["1"].update(MicroX="X", MicroY="Y")
        profile.axis_routes["1+"].update(MicroX="", MicroY="")
        profile.axis_routes["2"]["MicroX"] = NATIVE_AXIS
        chord = Binding(("M",))
        profile.bindings["1+"]["aMicroX+"] = chord

        selected = profile.with_axis_routes("1", BMS_VIRTUAL_ROUTES.copy())
        self.assertEqual(set(selected.virtual_routes_for("1").values()), set(VIRTUAL_AXES))
        self.assertEqual(selected.virtual_routes_for("1+")["Ry"], "Ry")
        self.assertNotIn("MicroX", selected.virtual_routes_for("1+"))
        self.assertEqual(selected.virtual_routes_for("3"), {})
        self.assertEqual(profile.virtual_routes_for("1"), {"MicroX": "X", "MicroY": "Y"})

        all_layers = profile.with_axis_routes("1+", BMS_VIRTUAL_ROUTES, all_layers=True)
        self.assertTrue(all(all_layers.virtual_routes_for(layer) == BMS_VIRTUAL_ROUTES
                            for layer in all_layers.active_layers))
        self.assertEqual(all_layers.axis_routes["2"], {"MicroX": NATIVE_AXIS})
        self.assertEqual(all_layers.bindings["1+"]["aMicroX+"], chord)
        self.assertIsNone(all_layers.conflicting_axis_layer())
        save_profile(all_layers, self.path)
        self.assertEqual(load_profile(self.path), all_layers)

    def test_failed_replacement_keeps_previous_profile_and_cleans_temp_file(self):
        save_profile(Profile(name="Původní"), self.path)
        with patch("black_adders.profile.os.replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                save_profile(Profile(name="Nový"), self.path)

        self.assertEqual(load_profile(self.path).name, "Původní")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])


if __name__ == "__main__":
    unittest.main()
