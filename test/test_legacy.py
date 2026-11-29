import tempfile
import unittest
from pathlib import Path

from black_adders.i18n import language, set_language
from black_adders.legacy import import_pr0, import_pr0_for_software
from black_adders.profile import Binding, KeyMacro, KeyStep, load_profile, save_profile


class LegacyImportTests(unittest.TestCase):
    def test_escaped_command_name_and_macro_phases_survive_round_trip(self):
        text = r"""
        [profile=Test
          [controllers
            [controller=control
              [member=device name=X52Pro]
              [shifts
                [shift=primary
                  [selectionset [buttoncombo [buttonhid=0x0009001C]]]
                  [assignments
                    [button=0x00090003 [bands [band=1 command=macro]]]
                    [button=0x00090004 [bands [band=1 command=held]]]
                    [button=0x00090010 role=unprogrammed [bands [band=1 command=held]]]
                    [axis=0x00050024 role=directional
                      [mouse-x=15] [bands [band=20 command=held] [band=80] [band=100]]]
                    [axis=0x00050026 role=mouse-y [mouse-y=15]]
                    [axis=0x00010036 role=bands
                      [bands [band=22 command=held] [band=80] [band=100 command=held]]]]]
                [shift=shifted fallback=primary
                  [selectionset [buttoncombo [buttonhid=0x0009001C] [buttonhid=0x00090006]]]
                  [assignments
                    [axis=0x00050024 role=unprogrammed]
                    [axis=0x00050026 role=bands
                      [bands [band=30 command=held] [band=70] [band=100]]]]]]]]
          [commands
            [actioncommand=held name="Návrat"
              [actionblock [action device=keyboard page=7 usage=0x48 value=1]]]
            [actioncommand=macro name='Pilot\'s switch'
              [actionblock=macro [action device=keyboard page=7 usage=0xE0 value=1]]
              [actionblock type=repeat
                [action device=keyboard page=7 usage=4 value=1]
                [action device=keyboard page=7 usage=4 time=25]]
              [actionblock=macro type=release
                [action device=keyboard page=7 usage=0xE0]]]]]
        """
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "profile.pr0"
            exported = Path(temporary) / "profile.bap.json"
            source.write_text(text, encoding="utf-16")
            profile, notes = import_pr0(source)
            save_profile(profile, exported)
            self.assertEqual(load_profile(exported), profile)
            self.addCleanup(set_language, language())
            set_language("en")
            converted, conversion_notes = import_pr0_for_software(source)
            self.assertEqual(converted, profile)

        self.assertEqual(notes, [])
        self.assertEqual(profile.enabled_modes, ("1",))
        self.assertEqual(profile.binding("1", "b3"), Binding((), "Pilot's switch", KeyMacro(
            (KeyStep(0, "Ctrl", True),),
            (KeyStep(0, "A", True), KeyStep(25, "A", False)),
            (KeyStep(0, "Ctrl", False),),
        )))
        self.assertEqual(profile.binding("1", "b4"), Binding(("Pause",), "Návrat"))
        self.assertEqual(profile.binding("1", "b16"), Binding(()))
        self.assertEqual(profile.binding("1", "aMicroX−"), Binding(()))
        self.assertEqual(profile.routes_for("1"), {"MicroX": "X", "MicroY": "Y"})
        self.assertEqual(profile.routes_for("1+"), {})
        self.assertEqual(profile.limits_for("1"), {"Slider1": (22, 80)})
        self.assertEqual(profile.limits_for("1+"), {"Slider1": (22, 80), "MicroY": (30, 70)})
        self.assertTrue(any("Microstick X" in note and "virtual axis X" in note for note in conversion_notes))
        self.assertTrue(any("Microstick Y" in note and "virtual axis Y" in note for note in conversion_notes))
        self.assertTrue(any("inherited from other modes" in note for note in conversion_notes))
        self.assertTrue(any("original X52 Pro buttons and hats" in note for note in conversion_notes))

    def test_only_selected_positions_become_modes(self):
        text = """
        [profile=Test
          [controllers
            [controller=control
              [member=device name=X52Pro]
              [shifts
                [shift=emergency fallback=primary name=Emergency
                  [selectionset [buttoncombo [buttonhid=0x0009001E]]]]
                [shift=primary name=Primary
                  [selectionset [buttoncombo [buttonhid=0x0009001C]]]
                  [assignments [button=0x00090003 [bands [band=1 command=held]]]]]]]]
          [commands
            [actioncommand=held name=PrimaryBinding
              [actionblock [action device=keyboard page=7 usage=0x48 value=1]]]]]
        """
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "profile.pr0"
            source.write_text(text, encoding="utf-8")
            profile, notes = import_pr0(source)

        self.assertEqual(notes, [])
        self.assertEqual(profile.enabled_modes, ("1", "3"))
        self.assertEqual(profile.names, {"1": "Primary", "3": "Emergency"})
        self.assertEqual(profile.bindings["2"], {})
        self.assertEqual(profile.binding("3", "b3"), Binding(("Pause",), "PrimaryBinding"))

    def test_profile_with_only_shifted_selector_keeps_its_base_position(self):
        text = """
        [profile=Test
          [controllers
            [controller=control
              [member=device name=X52Pro]
              [shifts
                [shift=shifted name='Third + Pinkie'
                  [selectionset [buttoncombo [buttonhid=0x0009001E] [buttonhid=0x00090006]]]]]]]]
        """
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "profile.pr0"
            source.write_text(text, encoding="utf-8")
            profile, notes = import_pr0(source)

        self.assertEqual(notes, [])
        self.assertEqual(profile.enabled_modes, ("3",))
        self.assertTrue(profile.pinkie)

    def test_relative_axes_and_mouse_wheel_survive_import_and_round_trip(self):
        text = """
        [profile=Test
          [controllers
            [controller=control
              [member=device name=X52Pro]
              [shifts
                [shift=base
                  [selectionset [buttoncombo [buttonhid=0x0009001C]]]
                  [assignments
                    [axis=0x00010034 [directional=29 increment=up decrement=down]]]]
                [shift=shifted fallback=base
                  [selectionset [buttoncombo [buttonhid=0x0009001C] [buttonhid=0x00090006]]]
                  [assignments
                    [axis=0x00010034 role=unprogrammed]
                    [axis=0x00050024 role=directional [directional=12 decrement=down]]
                    [button=0x00090011 [bands [band=1 command=scrollup]]]
                    [button=0x00090012 [bands [band=1 command=scrolldown]]]]]]]]
          [commands
            [actioncommand=up name='Radar Gain Increase'
              [actionblock=macro
                [action device=keyboard page=7 usage=0x3D value=1]
                [action device=keyboard page=7 usage=0x3D time=15]]]
            [actioncommand=down name='Radar Gain Decrease'
              [actionblock [action device=keyboard page=7 usage=0x3C value=1]]]
            [actioncommand=scrollup name='Scroll Up'
              [actionblock [action device=mouse page=1 usage=0x38 value=1]]]
            [actioncommand=scrolldown name='Scroll Down'
              [actionblock [action device=mouse page=1 usage=0x38 value=0xFF]]]]]
        """
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "profile.pr0"
            exported = Path(temporary) / "profile.bap.json"
            source.write_text(text, encoding="utf-8")
            profile, notes = import_pr0(source)
            save_profile(profile, exported)
            self.assertEqual(load_profile(exported), profile)

        self.assertEqual(notes, [])
        self.assertEqual(profile.steps_for("1"), {"Ry": 29})
        self.assertEqual(profile.steps_for("1+"), {"MicroX": 12})
        self.assertEqual(profile.routes_for("1+"), {})
        self.assertEqual(profile.binding("1+", "aMicroX−"), Binding(("F3",), "Radar Gain Decrease"))
        self.assertEqual(profile.binding("1", "aRy+"), Binding((), "Radar Gain Increase", KeyMacro(
            press=(KeyStep(0, "F4", True), KeyStep(15, "F4", False)),
        )))
        self.assertEqual(profile.binding("1", "aRy−"), Binding(("F3",), "Radar Gain Decrease"))
        self.assertEqual(profile.binding("1+", "b17"), Binding((), "Scroll Up", wheel=1))
        self.assertEqual(profile.binding("1+", "b18"), Binding((), "Scroll Down", wheel=-1))
