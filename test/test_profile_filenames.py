from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from black_adders.app import Profiler
from black_adders.profile import Profile, load_profile, profile_filename, save_named_profile, save_profile
from black_adders.startup_profile import StartupProfileState, migrate_library


class ProfileFilenameTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.library = self.root / "profiles"

    def test_filename_preserves_readable_names_and_is_portable(self):
        self.assertEqual(profile_filename("Český profil 1"), "Český profil 1.json")
        self.assertEqual(profile_filename('BMS: "Training" / 01?'), "BMS_ _Training_ _ 01_.json")
        self.assertEqual(profile_filename("COM¹.test"), "_COM¹.test.json")
        self.assertEqual(profile_filename(" .. "), "Profile.json")
        self.assertLessEqual(len(profile_filename("🚀" * 100).encode("utf-8")), 235)

    def test_colliding_names_preserve_both_files_and_keep_their_paths_on_resave(self):
        first = save_named_profile(Profile(name="Falcon"), self.library)
        profile = Profile(name="falcon", threshold=0.6)
        second = save_named_profile(profile, self.library)
        self.assertEqual(first.name, "Falcon.json")
        self.assertEqual(second.name, "falcon (2).json")
        self.assertEqual(load_profile(first).name, "Falcon")
        self.assertEqual(load_profile(second), profile)

        first.unlink()
        profile.threshold = 0.7
        self.assertEqual(save_named_profile(profile, self.library, second, "falcon"), second)
        self.assertEqual(load_profile(second).threshold, 0.7)

    def test_existing_unrelated_json_is_never_overwritten(self):
        self.library.mkdir()
        unrelated = self.library / "Falcon.json"
        unrelated.write_bytes(b'{"unrelated": true}')
        profile = Profile(name="Falcon")
        path = save_named_profile(profile, self.library)
        self.assertEqual(path.name, "Falcon (2).json")
        self.assertEqual(unrelated.read_bytes(), b'{"unrelated": true}')
        self.assertEqual(load_profile(path), profile)

    def test_legacy_file_is_replaced_only_after_updating_last_profile(self):
        app, legacy = self.fake_app()
        self.assertTrue(Profiler.save(app))
        self.assertEqual(app.path.name, "Falcon.json")
        self.assertEqual(app.startup_profile.last_profile(), app.path)
        self.assertFalse(legacy.exists())

        app.profile.name = "Training Falcon"
        self.assertTrue(Profiler.save(app))
        self.assertEqual(app.path.name, "Training Falcon.json")
        self.assertEqual(app.startup_profile.last_profile(), app.path)
        self.assertFalse((self.library / "Falcon.json").exists())

    def test_legacy_file_survives_if_remembering_the_new_path_fails(self):
        app, legacy = self.fake_app()
        with patch.object(app.startup_profile, "remember", side_effect=OSError("locked")):
            self.assertTrue(Profiler.save(app))
        self.assertEqual(app.startup_profile.last_profile(), legacy)
        self.assertTrue(legacy.exists())
        self.assertEqual(load_profile(app.path), app.profile)
        self.assertTrue(app.report.call_args.kwargs["warning"])

    def test_documents_migration_accepts_named_json_saved_in_old_library(self):
        old = self.root / "old" / "profiles"
        saved = save_named_profile(Profile(name="Falcon"), old)
        old_state = StartupProfileState(old)
        self.assertTrue(old_state.remember(saved))

        migrate_library(old, self.library)

        new_state = StartupProfileState(self.library, state_directory=old.parent)
        self.assertEqual(new_state.last_profile(), self.library / "Falcon.json")
        self.assertEqual(new_state.last_profile().read_bytes(), saved.read_bytes())

    def fake_app(self):
        self.library.mkdir()
        state = StartupProfileState(self.library)
        legacy = self.library / "043c8a8f85d74b08a180a9d9a9c71b32.bap.json"
        profile = Profile(name="Falcon")
        save_profile(profile, legacy)
        state.remember(legacy)
        app = SimpleNamespace(path=legacy, directory=self.library, profile=profile, pr0_document=None,
                              saved_profile_name=profile.name, dirty=True, startup_profile=state,
                              output_active=lambda: False, refresh_profile=Mock(), refresh_library=Mock(), report=Mock())
        return app, legacy
