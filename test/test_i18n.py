import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from black_adders import i18n
from black_adders.controls import AXIS_LABELS, BUTTON_LABELS, CONTROLS, localize_controls
from black_adders.profile import Profile


class LanguageTests(unittest.TestCase):
    def setUp(self):
        previous = i18n.language()
        self.addCleanup(localize_controls)
        self.addCleanup(i18n.set_language, previous)

    def test_linux_uses_the_message_locale_and_falls_back_to_english(self):
        with patch.object(i18n.sys, "platform", "linux"):
            for environment, expected in (
                ({"LANG": "cs_CZ.UTF-8"}, "cs"),
                ({"LANG": "cs_CZ.UTF-8", "LC_MESSAGES": "en_US.UTF-8"}, "en"),
                ({"LANG": "en_US.UTF-8", "LANGUAGE": "cs:en"}, "cs"),
                ({"LANG": "de_DE.UTF-8"}, "en"),
                ({"LC_ALL": "C", "LANGUAGE": "cs"}, "en"),
            ):
                with self.subTest(environment=environment), patch.dict(os.environ, environment, clear=True):
                    self.assertEqual(i18n.system_language(), expected)

    def test_preference_is_saved_per_user_and_overrides_system(self):
        with TemporaryDirectory() as directory:
            state = Path(directory) / "user"
            self.assertEqual(i18n.read_language(state), "system")
            with patch.object(i18n, "system_language", return_value="cs"):
                i18n.write_language(state, "en")
                i18n.set_language(i18n.read_language(state))
                self.assertEqual(i18n.tr("Nastavení", "Settings"), "Settings")
                i18n.write_language(state, "system")
                i18n.set_language(i18n.read_language(state))
                self.assertEqual(i18n.tr("Nastavení", "Settings"), "Nastavení")

    def test_trigger_names_match_in_both_languages_and_saved_names_remain_literal(self):
        profile = Profile(name="Můj profil", names={"2": "Můj režim"})
        axes = AXIS_LABELS.copy()
        for language, mode in (("cs", "Režim 1"), ("en", "Mode 1")):
            i18n.set_language(language)
            localize_controls()
            self.assertEqual((BUTTON_LABELS[1], BUTTON_LABELS[15]), ("Trigger", "Second Trigger"))
            self.assertEqual(CONTROLS["b1"], "B01   Trigger")
            self.assertEqual(CONTROLS["b15"], "B15   Second Trigger")
            self.assertEqual(profile.layer_name("1"), mode)
            self.assertEqual(profile.layer_name("2"), "Můj režim")
        self.assertEqual(profile.name, "Můj profil")
        self.assertEqual(set(AXIS_LABELS), set(axes))
