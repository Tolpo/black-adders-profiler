import json
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from black_adders.profile import Profile, load_profile, read_profile_bytes, save_profile
from black_adders.startup_profile import StartupProfileState, is_profile_file, migrate_library


class StartupProfileTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.library = self.directory / "profiles"
        self.library.mkdir()
        self.state = StartupProfileState(self.library)

    def profile(self, name):
        path = self.library / name
        path.touch()
        return path

    def test_profile_and_restore_option_are_independent_and_persisted(self):
        self.assertIsNone(self.state.last_profile())
        self.assertFalse(self.state.restore_on_login())

        first = self.profile("tréninkový profil.bap.json")
        self.assertTrue(self.state.remember(first))
        self.state.set_restore_on_login(True)
        another_instance = StartupProfileState(self.library)
        self.assertTrue(another_instance.restore_on_login())
        self.assertEqual(another_instance.last_profile(), first)

        second = self.profile("another.bap.json")
        self.assertTrue(another_instance.remember(second))
        self.assertTrue(self.state.restore_on_login())
        self.state.set_restore_on_login(False)
        self.assertEqual(self.state.last_profile(), second)
        self.assertFalse(another_instance.restore_on_login())
        second.unlink()
        self.assertIsNone(self.state.last_profile())

    def test_saved_logitech_profile_is_discovered_and_remembered_without_parsing(self):
        profile = self.library / "Flight profile.PR0"
        profile.write_bytes(b"[profile=logitech]\n")
        self.assertTrue(is_profile_file(profile))
        self.assertFalse(is_profile_file(self.profile("Flight profile.pr0.bak")))
        self.assertTrue(self.state.remember(profile))
        self.assertEqual(StartupProfileState(self.library).last_profile(), profile)

        profile.unlink()
        self.assertIsNone(self.state.last_profile())

    def test_library_and_startup_can_filter_existing_formats(self):
        logitech = self.profile("flight.PR0")
        portable = self.profile("flight.bap.JSON")
        windows = StartupProfileState(self.library, extension=".pr0")
        linux = StartupProfileState(self.library, extension=".json")

        self.assertTrue(is_profile_file(logitech, extension=".pr0"))
        self.assertFalse(is_profile_file(portable, extension=".pr0"))
        self.assertTrue(is_profile_file(portable, extension=".JSON"))
        self.assertFalse(is_profile_file(logitech, extension=".json"))
        self.assertTrue(linux.remember(portable))
        self.assertFalse(windows.remember(portable))
        self.assertIsNone(windows.last_profile())
        self.assertEqual(linux.last_profile(), portable)
        self.assertTrue(windows.remember(logitech))
        self.assertFalse(linux.remember(logitech))
        self.assertIsNone(linux.last_profile())
        self.assertEqual(windows.last_profile(), logitech)
        self.assertEqual(set(self.library.iterdir()), {logitech, portable})

    def test_explicit_external_sst_profile_is_remembered_in_place(self):
        profile = self.directory / "Pilot's profile.PR0"
        profile.write_bytes(b"[profile=logitech]\n")
        self.assertFalse(self.state.remember(profile))
        self.assertTrue(self.state.remember(profile, external_sst=True))
        last = self.directory / "last-active-profile.json"
        self.assertEqual(json.loads(last.read_text(encoding="utf-8")), {"sst": str(profile)})
        self.assertEqual(StartupProfileState(self.library).last_profile(), profile)
        self.assertEqual(list(self.library.iterdir()), [])

        profile.unlink()
        self.assertIsNone(self.state.last_profile())

    def test_only_pr0_startup_state_accepts_explicit_external_sst(self):
        external = self.directory / "flight.pr0"
        external.touch()
        windows = StartupProfileState(self.library, extension=".pr0")
        linux = StartupProfileState(self.library, extension=".json")

        self.assertTrue(windows.remember(external, external_sst=True))
        self.assertFalse(linux.remember(external, external_sst=True))
        self.assertEqual(windows.last_profile(), external)
        self.assertIsNone(linux.last_profile())

    def test_external_sst_tag_requires_an_absolute_local_pr0(self):
        external_json = self.directory / "external.json"
        external_json.touch()
        profile_folder = self.directory / "folder.pr0"
        profile_folder.mkdir()
        last = self.directory / "last-active-profile.json"
        for path in (external_json, profile_folder, Path("relative.pr0"), Path(r"\\server\share\remote.pr0"),
                     self.directory / "missing.pr0", self.library / ".." / "outside.pr0"):
            with self.subTest(path=path):
                self.assertFalse(self.state.remember(path, external_sst=True))
                last.write_text(json.dumps({"sst": str(path)}), encoding="utf-8")
                self.assertIsNone(self.state.last_profile())

    def test_external_sst_restore_rejects_a_reparse_file_or_ancestor(self):
        outside = self.directory / "Logitech"
        outside.mkdir()
        profile = outside / "Flight.pr0"
        profile.touch()
        self.assertTrue(self.state.remember(profile, external_sst=True))

        normal_lstat = Path.lstat
        for linked, mode in ((profile, stat.S_IFREG), (outside, stat.S_IFDIR)):
            def lstat(path):
                if path == linked:
                    return SimpleNamespace(st_mode=mode, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return normal_lstat(path)

            with self.subTest(linked=linked), patch.object(Path, "lstat", lstat):
                self.assertFalse(self.state.remember(profile, external_sst=True))
                self.assertIsNone(self.state.last_profile())

    def test_rejects_outside_and_linked_profiles(self):
        real = self.profile("safe.bap.json")
        outside = self.directory / real.name
        outside.touch()
        self.assertTrue(self.state.remember(real))
        self.assertFalse(self.state.remember(outside))
        self.assertFalse(self.state.remember(None))
        self.assertEqual(self.state.last_profile(), real)

        normal_lstat = Path.lstat
        for link_info in (SimpleNamespace(st_mode=stat.S_IFLNK),
                          SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)):
            def lstat(path):
                return link_info if path == real else normal_lstat(path)

            with patch.object(Path, "lstat", lstat):
                self.assertFalse(self.state.remember(real))
                self.assertIsNone(self.state.last_profile())

    def test_corrupt_or_external_preferences_are_ignored(self):
        restore = self.directory / "restore-on-login.json"
        last = self.directory / "last-active-profile.json"
        restore.write_text("1", encoding="utf-8")
        last.write_bytes(b"\xff")
        self.assertFalse(self.state.restore_on_login())
        self.assertIsNone(self.state.last_profile())

        for value in ("../outside.bap.json", "..\\outside.bap.json", "C:outside.bap.json",
                      "safe.bap.json:alternate.bap.json", "'" * 5000, ["outside.bap.json"]):
            with self.subTest(value=value[:70]):
                last.write_text(json.dumps(value), encoding="utf-8")
                self.assertIsNone(self.state.last_profile())

    def test_failed_atomic_update_preserves_the_existing_preference(self):
        self.state.set_restore_on_login(True)
        with patch("black_adders.startup_profile.os.replace", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                self.state.set_restore_on_login(False)
        self.assertTrue(self.state.restore_on_login())
        self.assertEqual({p.name for p in self.directory.iterdir()}, {"profiles", "restore-on-login.json"})

    def test_migration_keeps_profile_bytes_and_restores_from_documents_once(self):
        old = self.library / "falcon.bap.json"
        save_profile(Profile(name="ZMRD-BMS_FULL"), old)
        self.state.remember(old)
        self.state.set_restore_on_login(True)
        documents_library = self.directory / "Documents" / "Black Adders Profiler" / "profiles"

        migrate_library(self.library, documents_library)

        restored = StartupProfileState(documents_library, state_directory=self.directory)
        copied = documents_library / old.name
        self.assertTrue(restored.restore_on_login())
        self.assertEqual(restored.last_profile(), copied)
        self.assertEqual(copied.read_bytes(), old.read_bytes())

        copied.unlink()
        migrate_library(self.library, documents_library)
        self.assertFalse(copied.exists())
        self.assertTrue(old.is_file())

    def test_migration_reads_only_legacy_json_profiles(self):
        original = self.library / "flight.bap.json"
        save_profile(Profile(name="Flight"), original)
        logitech = self.library / "flight.PR0"
        logitech.write_bytes(b"[profile=logitech]\n")
        external = self.directory / "original.pr0"
        external.touch()
        self.assertTrue(self.state.remember(external, external_sst=True))
        documents_library = self.directory / "Documents" / "profiles"

        with patch("black_adders.startup_profile.read_profile_bytes", wraps=read_profile_bytes) as read:
            migrate_library(self.library, documents_library)

        read.assert_called_once_with(original)
        self.assertEqual(list(documents_library.iterdir()), [documents_library / original.name])
        self.assertEqual(logitech.read_bytes(), b"[profile=logitech]\n")
        self.assertEqual(StartupProfileState(documents_library, state_directory=self.directory).last_profile(), external)

    def test_migration_keeps_both_colliding_profiles_and_remaps_last_profile(self):
        old = self.library / "falcon.bap.json"
        save_profile(Profile(name="Legacy"), old)
        self.state.remember(old)
        documents_library = self.directory / "Documents" / "profiles"
        documents_library.mkdir(parents=True)
        existing = documents_library / old.name
        save_profile(Profile(name="Documents"), existing)

        migrate_library(self.library, documents_library)
        migrate_library(self.library, documents_library)

        restored = StartupProfileState(documents_library, state_directory=self.directory)
        self.assertEqual(load_profile(existing).name, "Documents")
        self.assertEqual(restored.last_profile().read_bytes(), old.read_bytes())
        self.assertEqual(len(list(documents_library.iterdir())), 2)

    def test_migration_can_retry_without_duplicating_files(self):
        old = self.library / "first.bap.json"
        save_profile(Profile(name="First"), old)
        documents_library = self.directory / "Documents" / "profiles"
        with patch("black_adders.startup_profile._write", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                migrate_library(self.library, documents_library)
        self.assertTrue(old.is_file())
        migrate_library(self.library, documents_library)
        self.assertEqual(list(documents_library.iterdir()), [documents_library / old.name])
