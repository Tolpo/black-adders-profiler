from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from black_adders.controls import NATIVE_AXIS
from black_adders.pr0_editor import Pr0Document
from black_adders.profile import Binding, KeyMacro, KeyStep, Profile


SOURCE = """[profile='Original' version=0x00000005
  [controllers
    [controller=x52 group='Flight Control System'
      [member=member name=X52Pro]
      [opaque Other='Preserve  exactly']
      [shifts
        [shift=base name=Primary
          [selectionset [buttoncombo [buttonhid=0x0009001C]]]
          [assignments
            [button=0x00090007 [bands [band] [band=1 command=shared]]]
            [button=0x00090008 [bands [band] [band=1 command=shared]]]
            [button=0x00090009 role=bands latched=true [bands [band] [band=1 command=shared]]]
            [button=0x0009000A role=unprogrammed [bands [band] [band=1 command=shared]]]
            [hat=0x00010039 role=bands [bands [band] [band=1 command=shared] [band=3 command=shared]]]
            [axis=0x00010036 role=bands [bands [band=22 command=shared] [band=80] [band=100 command=shared]]]
            [axis=0x00010034 [directional=29 increment=shared decrement=shared]]
            [axis=0x00050024 role=directional [mouse-x=15] [bands [band=20] [band=80] [band=100]]]]]
        [shift=shifted name='Primary + Pinkie' fallback=base
          [selectionset [buttoncombo [buttonhid=0x0009001C] [buttonhid=0x00090006]]]
          [assignments [button=0x00090005 role=bands [bands [band] [band=1 command=jammer]]]]]
        [shift=emergency fallback=base
          [selectionset [buttoncombo [buttonhid=0x0009001E]]]]]]]
  [commands
    [actioncommand=shared name='Shared  action'
      [actionblock [action device=keyboard page=7 usage=0x04 value=1]]]
    [actioncommand=jammer name='Jammer'
      [actionblock=macro [action device=keyboard page=7 usage=0x0D value=1]
        [action device=keyboard page=7 usage=0x0D time=143]]]]]
"""


class Pr0EditorTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / 'Original.pr0'

    def open(self, text=SOURCE, prefix=b'\xff\xfe', encoding='utf-16-le'):
        self.path.write_bytes(prefix + text.encode(encoding))
        return Pr0Document.load(self.path)

    def test_unchanged_copy_and_no_op_save_are_byte_exact(self):
        for prefix, codec in ((b'\xff\xfe', 'utf-16-le'), (b'\xfe\xff', 'utf-16-be'),
                              (b'\xef\xbb\xbf', 'utf-8'), (b'', 'utf-16-le'), (b'', 'utf-8')):
            with self.subTest(prefix=prefix, encoding=codec):
                document = self.open(SOURCE.replace('\n', '\r\n') + '\0', prefix, codec)
                original = self.path.read_bytes()
                document.save(document.profile)
                self.assertEqual(self.path.read_bytes(), original)
                copy = self.folder / 'Copy.pr0'
                document.export(document.profile, copy)
                self.assertEqual(copy.read_bytes(), original)
                self.assertEqual(document.path, self.path)
                copy.unlink()

    def test_edits_do_not_change_native_dx5_or_another_use_of_shared_command(self):
        document = self.open()
        profile = document.profile
        self.assertEqual(document.layers, ('1', '3', '1+'))
        self.assertIsNone(profile.binding('1', 'b5'))
        profile.name = "Čeština: Pilot's \\ profile"
        profile.names['3'] = 'Tísňový režim'
        profile.bindings['1+']['b5'] = Binding((), 'Jammer', KeyMacro(press=(KeyStep(0, 'J', True),
                                                                         KeyStep(250, 'J', False))))
        profile.bindings['1']['b7'] = Binding(('Ctrl', 'F'), 'New')
        document.save(profile)

        result = document.profile
        self.assertIsNone(result.binding('1', 'b5'))
        self.assertEqual(result.name, profile.name)
        self.assertEqual(result.names['3'], profile.names['3'])
        self.assertEqual(result.binding('1+', 'b5'), profile.binding('1+', 'b5'))
        self.assertEqual(result.binding('1', 'b7'), profile.binding('1', 'b7'))
        self.assertEqual(result.binding('1+', 'b7'), profile.binding('1', 'b7'))
        self.assertEqual(result.binding('1', 'b8'), Binding(('A',), 'Shared  action'))
        text = self.path.read_bytes().decode('utf-16')
        self.assertIn("[opaque Other='Preserve  exactly']", text)
        self.assertIn('[button=0x00090008 [bands [band] [band=1 command=shared]]]', text)
        self.assertIn('[button=0x0009000A role=unprogrammed [bands [band] [band=1 command=shared]]]', text)
        self.assertIn('[axis=0x00050024 role=directional [mouse-x=15] [bands [band=20] [band=80] [band=100]]]', text)

    def test_button_removal_inheritance_and_explicit_off_are_distinct(self):
        document = self.open()
        profile = document.profile
        del profile.bindings['3']['b7']
        profile.bindings['1+']['b8'] = Binding(())
        document.save(profile)
        self.assertEqual(document.profile.binding('3', 'b7'), Binding(()))
        self.assertEqual(document.profile.binding('1+', 'b8'), Binding(()))
        self.assertEqual(document.profile.binding('1', 'b8'), Binding(('A',), 'Shared  action'))
        self.assertIn('[button=0x00090007 role=unprogrammed', self.path.read_bytes().decode('utf-16'))

        profile = document.profile
        del profile.bindings['1+']['b8']
        document.save(profile)
        self.assertEqual(document.profile.binding('1+', 'b8'), Binding(('A',), 'Shared  action'))

    def test_edited_hat_direction_and_axis_keep_their_other_assignments(self):
        document = self.open()
        profile = document.profile
        profile.bindings['1+']['p1:right'] = Binding((), 'Scroll down', wheel=-4)
        profile.bindings['1']['aSlider1−'] = Binding(('F2',), 'Lower band')
        profile.bindings['1']['aRy+'] = Binding((), 'Macro', KeyMacro(
            (KeyStep(0, 'F1', True),), (KeyStep(100, 'F1', True),), (KeyStep(0, 'F1', False),),
        ))
        document.save(profile)
        result = document.profile
        self.assertEqual(result.binding('1+', 'p1:up'), Binding(('A',), 'Shared  action'))
        self.assertEqual(result.binding('1+', 'p1:right'), profile.binding('1+', 'p1:right'))
        self.assertEqual(result.limits_for('1')['Slider1'], (22, 80))
        self.assertEqual(result.binding('1', 'aSlider1−'), profile.binding('1', 'aSlider1−'))
        self.assertEqual(result.binding('1', 'aSlider1+'), Binding(('A',), 'Shared  action'))
        self.assertEqual(result.steps_for('1')['Ry'], 29)
        self.assertEqual(result.binding('1', 'aRy+'), profile.binding('1', 'aRy+'))
        self.assertEqual(result.binding('1', 'aRy−'), Binding(('A',), 'Shared  action'))

    def test_source_change_and_unsupported_change_leave_existing_files_intact(self):
        document = self.open()
        original = self.path.read_bytes()
        profile = document.profile
        profile.bindings['1']['b9'] = Binding(('F2',))
        with self.assertRaises(ValueError):
            document.save(profile)
        self.assertEqual(self.path.read_bytes(), original)

        profile = document.profile
        profile.axis_routes['1']['X'] = 'Slider1'
        with self.assertRaises(ValueError):
            document.save(profile)
        self.assertEqual(self.path.read_bytes(), original)

        self.path.write_bytes(original + b'\0\0')
        with self.assertRaises(OSError):
            document.save(document.profile)
        self.assertEqual(self.path.read_bytes(), original + b'\0\0')

    def test_save_as_updates_document_path_and_keeps_original(self):
        document = self.open()
        original = self.path.read_bytes()
        profile = document.profile
        profile.names['3'] = 'Emergency'
        profile.bindings['3']['b5'] = Binding(('F1',))
        target = self.folder / 'New.pr0'
        document.save(profile, path=target)
        self.assertEqual(document.path, target)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(document.profile.binding('3', 'b5'), Binding(('F1',)))
        self.assertEqual(document.profile.names['3'], 'Emergency')
        with self.assertRaises(FileExistsError):
            document.export(document.profile, self.path)

    def test_update_of_empty_shift_inserts_header_before_children(self):
        empty = "[profile=Minimal [controllers [controller=x [member=m name=X52Pro] [shifts [shift=main]]]]]"
        document = self.open(empty)
        profile = document.profile
        profile.names['1'] = 'Shared selector'
        profile.bindings['1']['b5'] = Binding(('J',))
        document.save(profile)
        self.assertEqual(document.profile.names['1'], 'Shared selector')
        self.assertEqual(document.profile.binding('2', 'b5'), Binding(('J',)))

    def test_new_x52_draft_can_save_native_passthrough_and_a_pinkie_command(self):
        draft = Pr0Document.new()
        profile = draft.profile
        self.assertIsNone(draft.path)
        self.assertEqual(draft.layers, ('1', '2', '3', '1+', '2+', '3+'))
        self.assertTrue(all(not bindings for bindings in profile.bindings.values()))
        self.assertTrue(all(not routes for routes in profile.axis_routes.values()))
        self.assertEqual(draft.notes, [])
        with self.assertRaises(ValueError):
            draft.save(profile)

        profile.name = 'New X52 native test'
        profile.bindings['1+']['b5'] = Binding((), 'Jammer', KeyMacro(
            press=(KeyStep(0, 'J', True), KeyStep(143, 'J', False)),
        ))
        draft.save(profile, path=self.path)
        self.assertEqual(draft.path, self.path)
        self.assertEqual(Pr0Document.load(self.path).profile, profile)
        self.assertIsNone(draft.profile.binding('1', 'b5'))
        data = self.path.read_bytes()
        self.assertTrue(data.startswith(b'\xff\xfe'))
        self.assertIn('\r\n', data.decode('utf-16'))
        self.assertIn('[member=75bb6cc8-fb40-4be1-bf2b-4b10397a98a8 ', data.decode('utf-16'))
        self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_draft_export_and_failed_first_save_leave_it_unsaved(self):
        draft = Pr0Document.new()
        draft.export(draft.profile, self.path)
        source = self.path.read_bytes()
        self.assertIsNone(draft.path)
        with self.assertRaises(FileExistsError):
            draft.save(draft.profile, path=self.path)
        self.assertIsNone(draft.path)
        self.assertEqual(self.path.read_bytes(), source)

    def test_converts_json_semantics_to_native_selectors_and_axis_assignments(self):
        source = Profile(name='Falcon profile', enabled_modes=('1', '3'), names={'3': 'Emergency'})
        source.bindings['1']['b5'] = Binding(())  # Native DX5 remains available.
        source.bindings['1']['b7'] = Binding(('Ctrl', 'K'), 'Inherited shortcut')
        source.bindings['1']['b8'] = Binding(('Shift', 'T'), 'Overridden shortcut')
        source.bindings['1+']['b5'] = Binding((), 'Jammer', KeyMacro(
            (KeyStep(0, 'J', True), KeyStep(143, 'J', False)),
            (KeyStep(90, 'L', True),), (KeyStep(0, 'L', False),),
        ))
        source.bindings['1+']['b8'] = Binding(())
        source.bindings['1+']['aRy+'] = Binding((), 'Scroll Up', wheel=1)
        source.axis_steps['1+']['Ry'] = 29
        source.bindings['3']['aSlider1−'] = Binding(('F2',), 'Lower')
        source.axis_limits['3']['Slider1'] = (22, 80)
        source.axis_routes['1']['MicroX'] = NATIVE_AXIS
        document, notes = Pr0Document.from_profile(source)
        result = document.profile
        self.assertIsNone(document.path)
        self.assertEqual(document.layers, ('1', '3', '1+', '3+'))
        self.assertEqual(len(notes), 1)
        self.assertIn('2', notes[0])
        self.assertEqual(result.name, 'Falcon profile')
        self.assertEqual(result.names['3'], 'Emergency')
        self.assertIsNone(result.binding('1', 'b5'))
        self.assertEqual(result.binding('1+', 'b5'), source.binding('1+', 'b5'))
        self.assertEqual(result.binding('1+', 'b7'), source.binding('1', 'b7'))
        self.assertEqual(result.binding('1+', 'b8'), Binding(()))
        self.assertEqual(result.binding('1+', 'aRy+'), source.binding('1+', 'aRy+'))
        self.assertEqual(result.steps_for('1+'), {'Ry': 29})
        self.assertEqual(result.binding('3+', 'aSlider1−'), source.binding('3', 'aSlider1−'))
        self.assertEqual(result.limits_for('3+'), {'Slider1': (22, 80)})
        self.assertEqual(result.routes_for('1'), {})
        self.assertEqual(source.routes_for('1'), {'MicroX': NATIVE_AXIS})

    def test_lists_virtual_outputs_and_inactive_or_unsupported_inputs_during_conversion(self):
        source = Profile(automatic=False, enabled_modes=('1',), pinkie=False, virtual_buttons=(5,))
        source.axis_routes['1']['Rx'] = 'X'
        source.bindings['1']['aRx+'] = Binding(('J',))
        source.bindings['1']['b39'] = Binding(('K',), 'Unsupported input')
        source.bindings['1']['b6'] = Binding(('H',), 'Pinkie as ordinary input')
        source.bindings['3']['b7'] = Binding(('T',), 'Inactive')
        document, notes = Pr0Document.from_profile(source)
        result = document.profile
        self.assertEqual(document.layers, ('1',))
        self.assertTrue(result.automatic)
        self.assertFalse(result.pinkie)
        self.assertEqual(result.virtual_buttons, ())
        self.assertEqual(result.routes_for('1'), {})
        self.assertEqual(result.binding('1', 'b6'), source.binding('1', 'b6'))
        self.assertEqual(result.bindings['3'], {})
        self.assertIsNone(result.binding('1', 'b39'))
        self.assertIsNone(result.binding('1', 'aRx+'))
        self.assertEqual(len(notes), 6)
        self.assertTrue(any('B05' in note for note in notes))
        self.assertTrue(any('Rx' in note and 'X' in note for note in notes))
        self.assertTrue(any('b39' in note for note in notes))
