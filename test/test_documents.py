import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from black_adders.documents import documents_path, linux_documents_path


class DocumentsTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)

    def write_user_dirs(self, configuration, content):
        configuration.mkdir(parents=True, exist_ok=True)
        (configuration / "user-dirs.dirs").write_text(content, encoding="utf-8")

    def test_uses_localized_directory_and_ignores_relative_xdg_config_home(self):
        self.write_user_dirs(self.home / ".config", 'XDG_DOCUMENTS_DIR="$HOME/Písemnosti"\n')
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": "relative"}):
            self.assertEqual(linux_documents_path(), self.home / "Písemnosti")
        self.assertFalse((self.home / "Písemnosti").exists())

    def test_honors_absolute_xdg_config_home_and_documents_path(self):
        configuration = self.home / "xdg"
        documents = self.home / "custom documents"
        self.write_user_dirs(configuration, f'XDG_DOCUMENTS_DIR="{documents.as_posix()}"\n')
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(configuration)}):
            self.assertEqual(linux_documents_path(), documents)

    def test_allows_escaped_literal_dollar_and_disabled_documents(self):
        configuration = self.home / ".config"
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": ""}):
            self.write_user_dirs(configuration, r'XDG_DOCUMENTS_DIR="$HOME/\$shared"')
            self.assertEqual(linux_documents_path(), self.home / "$shared")
            self.write_user_dirs(configuration, 'XDG_DOCUMENTS_DIR="$HOME/"')
            self.assertEqual(linux_documents_path(), self.home)
            self.write_user_dirs(configuration, 'XDG_DOCUMENTS_DIR="$HOME"')
            self.assertEqual(linux_documents_path(), self.home)

    def test_falls_back_when_configuration_is_missing_or_unusable(self):
        configuration = self.home / ".config"
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": ""}):
            self.assertEqual(linux_documents_path(), self.home / "Documents")
            self.write_user_dirs(configuration, 'XDG_DOCUMENTS_DIR="$HOME/$(other-command)"\n'
                                                'XDG_DOCUMENTS_DIR="relative"\n')
            self.assertEqual(linux_documents_path(), self.home / "Documents")
        self.assertFalse((self.home / "Documents").exists())

    def test_windows_uses_redirected_path_and_falls_back_on_error(self):
        redirected = self.home / "OneDrive" / "Documents"
        with patch("black_adders.documents.sys.platform", "win32"):
            with patch("black_adders.documents._windows_documents_path", return_value=redirected):
                self.assertEqual(documents_path(), redirected)
            with patch("black_adders.documents._windows_documents_path", return_value=None):
                self.assertEqual(documents_path(), self.home / "Documents")
