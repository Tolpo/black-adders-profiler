import base64
from contextlib import nullcontext
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from black_adders import logitech_startup as startup


class LogitechStartupTests(unittest.TestCase):
    def setUp(self):
        self.commands = {}
        self.writes = []
        self.registry = SimpleNamespace(
            HKEY_CURRENT_USER=1, HKEY_LOCAL_MACHINE=2, KEY_READ=1, KEY_SET_VALUE=2, KEY_WOW64_64KEY=256,
            REG_SZ=1, REG_EXPAND_SZ=2, REG_BINARY=3,
            OpenKey=lambda hive, path, *_: nullcontext((hive, path)),
            CreateKeyEx=lambda hive, path, *_: nullcontext((hive, path)),
            QueryValueEx=self.query, SetValueEx=self.write,
        )
        self.path = r"C:\Program Files\Logitech\X52 Professional\X52Pro_Profiler.exe"
        for context in (patch.object(sys, "platform", "win32"), patch.dict(sys.modules, {"winreg": self.registry}),
                        patch.dict(os.environ, {"ProgramFiles": r"C:\Program Files"})):
            context.start()
            self.addCleanup(context.stop)

    def query(self, key, name):
        try:
            return self.commands[key, name]
        except KeyError:
            raise FileNotFoundError from None

    def write(self, key, name, _, kind, data):
        self.writes.append((key, name, kind, data))
        self.commands[key, name] = data, kind

    def register(self, hive, command=None):
        self.commands[(hive, startup._RUN_KEY), startup._VALUE_NAME] = command or self.path, self.registry.REG_SZ

    def test_recognizes_only_the_x52_profiler_command(self):
        for other in (r"C:\Program Files\Logitech\DirectOutput\DirectOutputService.exe",
                      r"C:\Downloads\X52Pro_Profiler.exe", f'"{self.path}" --another-program'):
            with self.subTest(command=other):
                self.register(self.registry.HKEY_LOCAL_MACHINE, other)
                self.assertIsNone(startup.profiler_startup_enabled())
        self.register(self.registry.HKEY_LOCAL_MACHINE, f'"{self.path}"')
        self.assertTrue(startup.profiler_startup_enabled())

    def test_user_toggle_is_reversible_and_writes_only_approval(self):
        hive = self.registry.HKEY_CURRENT_USER
        self.register(hive)
        self.assertTrue(startup.set_profiler_startup_enabled(False))
        self.assertFalse(startup.profiler_startup_enabled())
        self.assertFalse(startup.set_profiler_startup_enabled(False))
        self.assertTrue(startup.set_profiler_startup_enabled(True))
        self.assertTrue(startup.profiler_startup_enabled())
        self.assertEqual(len(self.writes), 2)
        for key, name, kind, payload in self.writes:
            self.assertEqual((key, name, kind), ((hive, startup._APPROVAL_KEY), startup._VALUE_NAME,
                                                  self.registry.REG_BINARY))
            self.assertEqual(len(payload), 12)
        self.assertEqual(self.commands[(hive, startup._RUN_KEY), startup._VALUE_NAME][0], self.path)

    def test_duplicates_and_unrecognized_approval_are_left_alone(self):
        hive = self.registry.HKEY_CURRENT_USER
        self.register(hive)
        self.register(self.registry.HKEY_LOCAL_MACHINE)
        with self.assertRaises(OSError):
            startup.set_profiler_startup_enabled(False)
        del self.commands[(self.registry.HKEY_LOCAL_MACHINE, startup._RUN_KEY), startup._VALUE_NAME]
        self.commands[(hive, startup._APPROVAL_KEY), startup._VALUE_NAME] = b"invalid", self.registry.REG_BINARY
        with self.assertRaises(OSError):
            startup.set_profiler_startup_enabled(False)
        self.assertEqual(self.writes, [])

    def test_machine_toggle_checks_original_command_and_verifies_result(self):
        hive = self.registry.HKEY_LOCAL_MACHINE
        self.register(hive)

        def run(executable, arguments, **options):
            self.assertEqual(executable.name, "powershell.exe")
            self.assertEqual(options, {"show": False, "timeout": 30_000})
            self.assertEqual(arguments[:3], ("-NoProfile", "-NonInteractive", "-EncodedCommand"))
            script = base64.b64decode(arguments[3]).decode("utf-16-le")
            self.assertIn(f"$command -cne '{self.path}'", script)
            self.assertIn(f"OpenSubKey('{startup._RUN_KEY}')", script)
            self.assertIn(f"CreateSubKey('{startup._APPROVAL_KEY}')", script)
            self.commands[(hive, startup._APPROVAL_KEY), startup._VALUE_NAME] = b"\x03\0\0\0", self.registry.REG_BINARY
            return 0

        backend = SimpleNamespace(run_elevated=Mock(side_effect=run),
                                  windows_system_directory=lambda: Path("system-directory"))
        with patch.dict(sys.modules, {"black_adders.native_windows": backend}):
            self.assertTrue(startup.set_profiler_startup_enabled(False))
        self.assertFalse(startup.profiler_startup_enabled())
        backend.run_elevated.assert_called_once()
        self.assertEqual(self.writes, [])
