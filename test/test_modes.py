import unittest
from unittest.mock import Mock

from black_adders.app import Profiler
from black_adders.engine import Engine
from black_adders.profile import Profile


class ProfilerModeTests(unittest.TestCase):
    def test_pressed_button_can_reveal_a_filtered_row_without_clearing_filters(self):
        profiler = Profiler.__new__(Profiler)
        profiler.profile = Profile()
        profiler.root = Mock()
        profiler.root.tk.call.return_value = ""
        profiler.tree = Mock()
        profiler.tree.exists.side_effect = lambda control: control == "b3"
        profiler.refresh_rows = Mock()
        profiler.revealed_control = None

        profiler.reveal_input({"b29", "b31"})
        self.assertEqual(profiler.revealed_control, "b31")
        profiler.tree.selection_set.assert_called_once_with("b31")
        profiler.tree.see.assert_called_once_with("b31")

        profiler.reveal_input({"aX+", "b28"})
        self.assertEqual(profiler.revealed_control, "b31")
        profiler.tree.selection_set.assert_called_once_with("b31")

        profiler.reveal_input({"b3"})
        self.assertIsNone(profiler.revealed_control)
        profiler.tree.selection_set.assert_called_with("b3")
        self.assertEqual(profiler.refresh_rows.call_count, 2)

        profiler.root.tk.call.return_value = ".!combobox.popdown"
        profiler.reveal_input({"b31"})
        self.assertIsNone(profiler.revealed_control)
        self.assertEqual(profiler.tree.selection_set.call_count, 2)

    def test_editor_follows_effective_changes_and_keeps_manual_selection_in_between(self):
        profiler = Profiler.__new__(Profiler)
        profiler.pr0_document = None
        profiler.engine = Engine()
        profiler.profile = Profile()
        profiler.layer = profiler.manual_mode = "1"
        profiler.refresh_profile = Mock()

        def switch(*buttons):
            previous = profiler.engine.layer
            profiler.engine.update(profiler.profile, frozenset(buttons), {}, (), profiler.manual_mode,
                                   profiler.automatic(), False)
            profiler.follow_layer(previous)

        switch(30)
        self.assertEqual(profiler.layer, "3")
        self.assertEqual(profiler.manual_mode, "1")

        profiler.select_layer("2")
        switch(30)
        switch()
        self.assertEqual(profiler.layer, "2")
        self.assertEqual(profiler.engine.layer, "3")

        switch(28)
        self.assertEqual(profiler.layer, "1")

        profiler.profile.automatic = False
        profiler.select_layer("2")
        switch(30)
        self.assertEqual(profiler.layer, "2")
        self.assertEqual(profiler.engine.layer, "2")

    def test_open_profile_with_disabled_hardware_position_selects_fallback_tab(self):
        profiler = Profiler.__new__(Profiler)
        profiler.sst_profile = None
        profiler.engine = Engine()
        profiler.engine.hardware_mode = "2"
        profiler.engine.active = {"b6"}
        profiler.stop_output = Mock()
        profiler.refresh_profile = Mock()
        profiler.restore_library_selection = Mock()
        profiler.refresh_tray = Mock()

        profiler.use_profile(Profile(enabled_modes=("1", "3")))
        self.assertEqual(profiler.layer, "1+")
        profiler.select_layer("2+")
        self.assertEqual(profiler.layer, "1+")
        profiler.select_layer("3+")
        self.assertEqual(profiler.layer, "3+")
