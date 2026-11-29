import ctypes
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from black_adders import mfd, sst_windows
from black_adders.i18n import language, set_language


class SstWindowsTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(set_language, language())
        set_language("en")

    def api(self, *x52_handles):
        library = Mock()
        library.DirectOutput_Initialize.return_value = 0
        library.DirectOutput_Deinitialize.return_value = 0
        library.DirectOutput_SetProfile.return_value = 0

        def enumerate_devices(callback, context):
            callback(100, context)
            for handle in x52_handles:
                callback(handle, context)
            return 0

        def device_type(handle, identifier):
            if handle in x52_handles:
                ctypes.memmove(identifier, mfd._DIRECTOUTPUT_X52_PRO, 16)
            return 0

        library.DirectOutput_Enumerate.side_effect = enumerate_devices
        library.DirectOutput_GetDeviceType.side_effect = device_type
        return library

    def test_loads_only_the_x52_pro_with_the_utf16_character_count(self):
        library = self.api(101)
        profile = Path("Profil 💥.pr0")

        sst_windows._apply_profile(profile, library)

        library.DirectOutput_SetProfile.assert_called_once_with(101, len(str(profile)) + 1, str(profile))
        self.assertEqual(library.DirectOutput_SetProfile.argtypes,
                         (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p))
        self.assertEqual(library.DirectOutput_SetProfile.restype, ctypes.c_int32)
        library.DirectOutput_Deinitialize.assert_called_once_with()

    def test_clear_sends_a_null_pointer_and_zero_length(self):
        library = self.api(101)

        sst_windows._apply_profile(None, library)

        library.DirectOutput_SetProfile.assert_called_once_with(101, 0, None)
        library.DirectOutput_Deinitialize.assert_called_once_with()

    def test_refuses_to_change_profiles_when_the_x52_is_missing_or_ambiguous(self):
        for handles, profile in (((), Path("X52.pr0")), ((101, 102), None)):
            with self.subTest(handles=handles):
                library = self.api(*handles)
                with self.assertRaisesRegex(sst_windows.SstProfileError, "exactly one X52 Pro"):
                    sst_windows._apply_profile(profile, library)
                library.DirectOutput_SetProfile.assert_not_called()
                library.DirectOutput_Deinitialize.assert_called_once_with()

    def test_clear_with_no_connected_x52_releases_the_session(self):
        library = self.api()

        sst_windows._apply_profile(None, library)

        library.DirectOutput_SetProfile.assert_not_called()
        library.DirectOutput_Deinitialize.assert_called_once_with()

    def test_deinitializes_after_sdk_failure_and_marks_cleanup_failure_unknown(self):
        library = self.api(101)
        library.DirectOutput_SetProfile.return_value = -2147467263
        library.DirectOutput_Deinitialize.return_value = 0x80070006

        with self.assertRaisesRegex(sst_windows.SstProfileError, "0x80004001") as failure:
            sst_windows._apply_profile(None, library)
        self.assertFalse(failure.exception.state_unknown)
        library.DirectOutput_Deinitialize.assert_called_once_with()

        library.DirectOutput_SetProfile.return_value = 0
        with self.assertRaisesRegex(sst_windows.SstProfileError, "0x80070006") as failure:
            sst_windows._apply_profile(None, library)
        self.assertTrue(failure.exception.state_unknown)

    def test_runs_hidden_console_helper_with_absolute_profile_and_language(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory) / "Flight Profile.PR0"
            profile.touch()
            pythonw = profile.with_name("pythonw.exe")
            console = profile.with_name("python.exe")
            console.touch()
            result = subprocess.CompletedProcess([], 0, stderr="")
            with patch.object(sst_windows.sys, "platform", "win32"), \
                    patch.object(sst_windows.sys, "executable", str(pythonw)), \
                    patch.object(sst_windows.subprocess, "run", return_value=result) as launch:
                sst_windows.set_profile(profile)

        command, = launch.call_args.args
        self.assertEqual(command[0], str(console))
        self.assertEqual(command[-4:], ["-m", "black_adders.sst_windows", "en", str(profile)])
        self.assertEqual(launch.call_args.kwargs["cwd"], sst_windows._ROOT)
        self.assertEqual(launch.call_args.kwargs["timeout"], sst_windows._TIMEOUT)

    def test_relative_path_is_rejected_before_starting_the_helper(self):
        with patch.object(sst_windows.sys, "platform", "win32"), \
                patch.object(sst_windows.subprocess, "run") as launch:
            with self.assertRaisesRegex(sst_windows.SstProfileError, "full path"):
                sst_windows.set_profile(Path("relative.pr0"))
        launch.assert_not_called()

    def test_helper_errors_distinguish_rejection_from_an_unknown_driver_state(self):
        failure = subprocess.CompletedProcess([], sst_windows._FAILED, stderr="Profile rejected.\n")
        crash = subprocess.CompletedProcess([], 1, stderr="Unexpected traceback")
        timeout = subprocess.TimeoutExpired([], 15)
        with patch.object(sst_windows.sys, "platform", "win32"), \
                patch.object(sst_windows.subprocess, "run", side_effect=[failure, crash, timeout]):
            with self.assertRaisesRegex(sst_windows.SstProfileError, "Profile rejected") as rejected:
                sst_windows.set_profile(None)
            with self.assertRaisesRegex(sst_windows.SstProfileError, "code 1") as abnormal:
                sst_windows.set_profile(None)
            with self.assertRaisesRegex(sst_windows.SstProfileError, "timed out") as timed_out:
                sst_windows.set_profile(None)
        self.assertFalse(rejected.exception.state_unknown)
        self.assertTrue(abnormal.exception.state_unknown)
        self.assertTrue(timed_out.exception.state_unknown)
