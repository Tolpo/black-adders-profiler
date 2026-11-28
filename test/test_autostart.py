from pathlib import Path
from contextlib import nullcontext
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from black_adders import autostart


class AutostartTests(unittest.TestCase):
    def test_linux_writes_and_removes_one_entry_for_the_current_launcher(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {"XDG_CONFIG_HOME": directory}), \
                patch.object(autostart.sys, "platform", "linux"), \
                patch.object(autostart, "_LAUNCH", Path(directory) / "Path with 5% of data" / "launch.pyw"):
            entry = Path(directory) / "autostart" / "black-adders-profiler.desktop"
            self.assertFalse(autostart.is_enabled())

            autostart.set_enabled(True)
            first = entry.read_text(encoding="utf-8")
            self.assertTrue(autostart.is_enabled())
            self.assertIn('Exec="', first)
            self.assertIn('Path with 5%% of data', first)
            self.assertIn('" --autostart\n', first)
            autostart.set_enabled(True)
            self.assertEqual(list(entry.parent.iterdir()), [entry])

            entry.write_text(first + "Hidden=true\n", encoding="utf-8")
            self.assertFalse(autostart.is_enabled())
            autostart.set_enabled(False)
            self.assertFalse(entry.exists())

    def test_linux_keeps_entry_from_another_launcher(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {"XDG_CONFIG_HOME": directory}), \
                patch.object(autostart.sys, "platform", "linux"), \
                patch.object(autostart, "_LAUNCH", Path(directory) / "launch.pyw"):
            entry = Path(directory) / "autostart" / "black-adders-profiler.desktop"
            entry.parent.mkdir()
            original = "[Desktop Entry]\nName=Other launcher\n"
            entry.write_text(original, encoding="utf-8")

            with self.assertRaises(OSError):
                autostart.set_enabled(True)
            autostart.set_enabled(False)
            self.assertEqual(entry.read_text(encoding="utf-8"), original)

    def test_linux_manages_a_launcher_copied_by_kde_autostart(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {"XDG_CONFIG_HOME": directory}), \
                patch.object(autostart.sys, "platform", "linux"), \
                patch.object(autostart, "_LAUNCH", autostart._SYSTEM_LAUNCH):
            entry = Path(directory) / "autostart" / "black-adders-profiler.desktop"
            entry.parent.mkdir()
            launcher = ("[Desktop Entry]\nType=Application\nName=Black Adders Profiler\n"
                        "Exec=/usr/bin/black-adders-profiler\n")
            entry.write_text(launcher + "[Desktop Action Example]\nHidden=true\nExec=example\n",
                             encoding="utf-8")
            self.assertTrue(autostart.is_enabled())
            autostart.set_enabled(False)
            self.assertFalse(entry.exists())

            entry.write_text(launcher + "Hidden=true\n", encoding="utf-8")
            self.assertFalse(autostart.is_enabled())
            autostart.set_enabled(True)
            self.assertTrue(autostart.is_enabled())
            self.assertIn('Exec="/usr/bin/black-adders-profiler" --autostart\n',
                          entry.read_text(encoding="utf-8"))

    def test_windows_keeps_its_named_startup_entry_and_reflects_task_manager_approval(self):
        registry = Mock()
        registry.REG_SZ = 1
        registry.REG_BINARY = 3
        registry.KEY_SET_VALUE = 2
        entry = autostart._RUN_KEY, "BlackAddersProfiler"
        decision = autostart._APPROVAL_KEY, "BlackAddersProfiler"
        values = {}
        registry.OpenKey.side_effect = lambda root, path, *args: nullcontext(path)
        registry.CreateKeyEx.side_effect = registry.OpenKey.side_effect

        def query(path, name):
            if (path, name) not in values:
                raise FileNotFoundError
            return values[path, name]

        registry.QueryValueEx.side_effect = query
        registry.SetValueEx.side_effect = lambda path, name, _, kind, value: values.update({(path, name): (value, kind)})
        application = '"C:\\Apps\\Profiler\\Black Adders Profiler.exe" --autostart'
        legacy = '"C:\\Apps\\Profiler\\python\\pythonw.exe" -E -s -B "C:\\Apps\\Profiler\\launch.pyw" --autostart'
        with patch.dict(sys.modules, {"winreg": registry}), patch.object(autostart.sys, "platform", "win32"), \
                patch.object(autostart, "_windows_command", return_value=application), \
                patch.object(autostart, "_legacy_windows_command", return_value=legacy):
            self.assertFalse(autostart.is_enabled())
            values[entry] = legacy, registry.REG_SZ
            self.assertTrue(autostart.is_enabled())
            values[decision] = b"\x03" + b"\0" * 11, registry.REG_BINARY
            self.assertFalse(autostart.is_enabled())

            autostart.set_enabled(True)
            self.assertEqual(values[entry], (application, registry.REG_SZ))
            self.assertEqual(values[decision], (b"\x02" + b"\0" * 11, registry.REG_BINARY))
            self.assertTrue(autostart.is_enabled())
            autostart.set_enabled(False)
            self.assertEqual(values[entry], (application, registry.REG_SZ))
            state, kind = values[decision]
            self.assertEqual((state[:4], len(state), kind), (b"\x03\0\0\0", 12, registry.REG_BINARY))
            self.assertFalse(autostart.is_enabled())
            values[decision] = b"\x02" + b"\0" * 11, registry.REG_BINARY
            self.assertTrue(autostart.is_enabled())

            values[entry] = "another launch command", registry.REG_SZ
            before = values.copy()
            autostart.set_enabled(False)
            with self.assertRaises(OSError):
                autostart.set_enabled(True)
            self.assertEqual(values, before)


if __name__ == "__main__":
    unittest.main()
