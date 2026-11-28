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


class Joystick:
    buttons = frozenset()

    @classmethod
    def open(cls):
        return cls()

    def read(self):
        return self.buttons, {"X": 0.25}, ()


def children(parent, widget_type):
    for widget in parent.winfo_children():
        if isinstance(widget, widget_type):
            yield widget
        yield from children(widget, widget_type)


class DialogTests(unittest.TestCase):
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
        self.root.report_callback_exception = lambda _type, error, _traceback: self.errors.append(error)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        temporary = Path(directory.name)
        with patch("black_adders.app.library_path", return_value=temporary / "profiles"), patch(
            "black_adders.app.legacy_library_path", return_value=temporary / "legacy"
        ):
            self.app = Profiler(self.root, Joystick, Mock)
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
