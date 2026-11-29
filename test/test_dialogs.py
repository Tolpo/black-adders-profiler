from pathlib import Path
import tempfile
from time import monotonic, sleep
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock, patch

from black_adders.app import Profiler
from black_adders.controls import localize_controls
from black_adders.i18n import language, set_language
from black_adders.legacy import import_pr0
from black_adders.pr0_editor import Pr0Document
from black_adders.profile import Binding, Profile, load_profile, save_profile


class Joystick:
    buttons = frozenset()

    @classmethod
    def open(cls, *, unfiltered_buttons=True):
        return cls()

    def read(self):
        return self.buttons, {"X": 0.25}, ()

    def close(self):
        pass


def children(parent, widget_type):
    for widget in parent.winfo_children():
        if isinstance(widget, widget_type):
            yield widget
        yield from children(widget, widget_type)


class _ProfilerDialogTestCase(unittest.TestCase):
    windows = False

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.addCleanup(self.destroy_root)
        previous = language()

        def restore_language():
            set_language(previous)
            localize_controls()

        self.addCleanup(restore_language)
        set_language("en")
        localize_controls()
        self.errors = []
        self.sst = Mock()
        self.root.report_callback_exception = lambda _type, error, _traceback: self.errors.append(error)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        temporary = Path(directory.name)
        with patch("black_adders.app.library_path", return_value=temporary / "profiles"), patch(
            "black_adders.app.legacy_library_path", return_value=temporary / "legacy"
        ):
            self.app = Profiler(self.root, Joystick, Mock, sst_set_profile=self.sst if self.windows else None)
        self.root.update()

    def destroy_root(self):
        for timer in self.root.tk.call("after", "info"):
            self.root.tk.call("after", "cancel", timer)
        self.root.destroy()

    def button(self, parent, text):
        return next(widget for widget in children(parent, ttk.Button) if widget.cget("text") == text)

    def wait_for(self, condition):
        deadline = monotonic() + 0.5
        while monotonic() < deadline:
            self.root.update()
            if condition():
                return
            sleep(0.01)
        self.fail("Tk did not finish displaying the dialog")


class DialogTests(_ProfilerDialogTestCase):
    def test_modal_buttons_are_visible_after_each_dialog_opens(self):
        self.app.tree.selection_set("b1")
        for button, title, dismiss in (
            ("Settings", "Settings", "Cancel"),
            ("Axes and devices", "Axes and devices", "Close"),
            ("Updates…", "Updates", "Close"),
            ("Edit binding", "Control binding", "Cancel"),
            ("Axis output", "Axis output", "Cancel"),
        ):
            with self.subTest(dialog=title):
                self.button(self.root, button).invoke()
                dialog = next(widget for widget in children(self.root, tk.Toplevel) if widget.title() == title)
                close = self.button(dialog, dismiss)
                self.wait_for(lambda: dialog.winfo_viewable() and close.winfo_height() >= close.winfo_reqheight())
                self.assertIs(self.root.grab_current(), dialog)
                close.invoke()
                self.root.update()
                self.assertIsNone(self.root.grab_current())
        self.assertEqual(self.errors, [])

    def test_controller_updates_continue_while_a_combobox_is_open(self):
        self.app.settings()
        self.root.update()
        dialog = self.root.grab_current()
        combo, = children(dialog, ttk.Combobox)
        self.app.engine.keyboard = Mock()
        self.app.joystick = Joystick()
        combo.tk.call("ttk::combobox::Post", combo)
        self.wait_for(lambda: str(self.app._current_grab()).endswith(".popdown"))
        self.app.joystick.buttons = frozenset({1})
        self.app.poll()
        self.assertEqual(self.app.latest_axes, {"X": 0.25})
        self.assertEqual(self.app.engine.active, {"b1"})
        self.app.show_window()
        combo.tk.call("ttk::combobox::Unpost", combo)
        self.wait_for(lambda: self.root.grab_current() is dialog)
        self.assertEqual(self.errors, [])

    def test_active_profile_recovers_after_joystick_read_fails(self):
        before = Mock()
        self.app.joystick = Mock()
        self.app.joystick.read.side_effect = OSError('joystick disconnected')
        self.app.engine.keyboard = before
        self.app.poll()
        before.close.assert_called_once()
        self.assertFalse(self.app.output_active())
        self.assertTrue(self.app.restore_pending)

        self.app.joystick = Joystick()
        self.app.joystick.buttons = frozenset({1})
        self.app.poll()
        self.assertTrue(self.app.output_active())
        self.assertFalse(self.app.restore_pending)
        self.assertIn('b1', self.app.engine.blocked)
        self.app.engine.keyboard.send.assert_not_called()

    def test_linux_imports_pr0_into_json_and_only_lists_json(self):
        self.app.directory.mkdir()
        path = self.app.directory / "Shared PR0.pr0"
        document = Pr0Document.new()
        profile = document.profile
        profile.name = "Shared"
        profile.bindings["1+"]["b5"] = Binding(("J",), "Jammer")
        document.save(profile, path=path)
        original = path.read_bytes()

        self.app.refresh_library()
        self.assertEqual(self.app.library, [])
        with patch("black_adders.app.filedialog.askopenfilename", return_value=str(path)), patch.object(
            self.app, "import_report"
        ):
            self.button(self.root, "Import").invoke()
        self.assertIsNone(self.app.pr0_document)
        self.assertIsNone(self.app.path)
        self.assertEqual(self.app.profile.binding("1+", "b5"), Binding(("J",), "Jammer"))
        self.button(self.root, "Save").invoke()

        target = self.app.directory / "Shared.json"
        self.assertEqual(self.app.path, target)
        self.assertEqual(load_profile(target).binding("1+", "b5"), Binding(("J",), "Jammer"))
        self.assertEqual(self.app.library, [("Shared", target)])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.errors, [])


class WindowsProfileDialogTests(_ProfilerDialogTestCase):
    windows = True

    def test_logitech_profile_owns_output_until_the_driver_clears_it(self):
        path = self.app.directory.parent / "Logitech profile.pr0"
        path.write_text("""
            [profile=Test
              [controllers [controller=unit [member=controller name=X52Pro]
                [shifts
                  [shift=base [selectionset [buttoncombo [buttonhid=0x0009001C]]]]
                  [shift=pinkie fallback=base
                    [selectionset [buttoncombo [buttonhid=0x0009001C] [buttonhid=0x00090006]]]]]]]]
        """, encoding="utf-16")
        software_keyboard = Mock()
        software_display = Mock()
        self.app.joystick = Joystick()
        self.app.engine.keyboard = software_keyboard
        self.app.display = software_display
        with patch("black_adders.app.filedialog.askopenfilename", return_value=str(path)), patch.object(
            Joystick, "open", wraps=Joystick.open
        ) as open_input:
            self.button(self.root, "Import").invoke()
            self.button(self.root, "Activate").invoke()
            self.wait_for(lambda: self.app.sst_profile == path and self.app.joystick is not None)
            open_input.assert_called_once_with(unfiltered_buttons=False)
        self.sst.assert_called_once_with(path)
        software_keyboard.close.assert_called_once()
        software_display.close.assert_called_once()
        self.app.activate_profile(background=True)
        self.assertFalse(self.app.output_active())
        self.assertEqual(self.app.path, path)

        self.app.profile.bindings["1+"]["b5"] = Binding(("J",), "Jammer")
        self.app.edited()
        self.button(self.root, "Save").invoke()
        self.wait_for(lambda: not self.app.system_busy)
        self.assertEqual(self.sst.call_count, 2)
        self.sst.assert_called_with(path)
        saved, _notes = import_pr0(path)
        self.assertEqual(saved.binding("1+", "b5"), Binding(("J",), "Jammer"))
        self.assertIsNone(saved.binding("1", "b5"))
        self.assertFalse(self.app.dirty)
        self.assertEqual(list(self.app.directory.parent.glob("*.pr0")), [path])
        self.assertFalse(self.app.directory.is_dir())

        self.app.joystick = Mock()
        self.app.joystick.read.side_effect = OSError("joystick disconnected")
        self.app.poll()
        self.assertTrue(self.app.restore_pending)
        self.assertFalse(self.app.sst_confirmed)
        self.app.joystick = Joystick()
        self.app.poll()
        self.wait_for(lambda: self.app.sst_confirmed and self.app.joystick is not None)
        self.assertEqual(self.sst.call_count, 3)
        self.sst.assert_called_with(path)

        self.sst.side_effect = OSError("driver blocked clear")
        self.button(self.root, "Deactivate").invoke()
        self.wait_for(lambda: not self.app.system_busy)
        self.assertEqual(self.app.sst_profile, path)
        self.assertEqual(str(self.app.activate.cget("text")), "Deactivate")

        self.sst.side_effect = None
        self.button(self.root, "Deactivate").invoke()
        self.wait_for(lambda: self.app.sst_profile is None and self.app.joystick is not None)
        self.sst.assert_called_with(None)
        self.assertEqual(str(self.app.activate.cget("state")), "normal")
        self.assertEqual(self.errors, [])

    def test_new_windows_profile_saves_pr0_without_overwriting(self):
        self.app.directory.mkdir()
        occupied = self.app.directory / "Training.pr0"
        original = Pr0Document.new()
        original.save(original.profile, path=occupied)
        original_bytes = occupied.read_bytes()

        self.button(self.root, "New").invoke()
        self.wait_for(lambda: self.root.grab_current() is not None)
        dialog = self.root.grab_current()
        name_entry, = (widget for widget in children(dialog, ttk.Entry) if not isinstance(widget, ttk.Combobox))
        name_entry.delete(0, "end")
        name_entry.insert(0, "Training")
        self.button(dialog, "Apply").invoke()

        self.assertIsNone(self.app.path)
        self.assertTrue(self.app.dirty)
        self.app.profile.bindings["1+"]["b5"] = Binding(("J",), "Jammer")
        self.button(self.root, "Save").invoke()
        path = self.app.directory / "Training (2).pr0"
        self.assertEqual(self.app.path, path)
        self.assertEqual(occupied.read_bytes(), original_bytes)
        self.assertEqual(set(self.app.directory.iterdir()), {occupied, path})
        self.assertTrue(self.app.open_library(path))
        self.assertEqual(self.app.profile.binding("1+", "b5"), Binding(("J",), "Jammer"))
        self.assertEqual(self.app.pr0_document.layers, ("1", "2", "3", "1+", "2+", "3+"))
        self.assertEqual(self.errors, [])

    def test_windows_imports_json_into_pr0_and_only_lists_pr0(self):
        self.app.directory.mkdir()
        path = self.app.directory / "Shared.json"
        source = Profile(name="Shared", enabled_modes=("1", "3"))
        source.bindings["1+"]["b5"] = Binding(("J",), "Jammer")
        save_profile(source, path)
        original = path.read_bytes()

        self.app.refresh_library()
        self.assertEqual(self.app.library, [])
        with patch("black_adders.app.filedialog.askopenfilename", return_value=str(path)), patch.object(
            self.app, "import_report"
        ):
            self.button(self.root, "Import").invoke()
        self.assertIsNotNone(self.app.pr0_document)
        self.assertIsNone(self.app.path)
        self.button(self.root, "Save").invoke()

        target = self.app.directory / "Shared.pr0"
        self.assertEqual(self.app.path, target)
        profile, _notes = import_pr0(target)
        self.assertEqual(profile.binding("1+", "b5"), Binding(("J",), "Jammer"))
        self.assertIsNone(profile.binding("1", "b5"))
        self.assertEqual(self.app.library, [("Shared", target)])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.errors, [])
