import base64
from email.message import Message
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

from black_adders import updates


_PACKAGE_CONTENT = b"verified installer package"


def _update(kind, contents=_PACKAGE_CONTENT):
    return updates.Update("0.4.10", kind, "v0.4.10", updates._asset_name(kind, "0.4.10"),
                          len(contents), hashlib.sha256(contents).hexdigest())


def _asset(kind):
    update = _update(kind)
    return {"name": update.name, "size": update.size,
            "digest": "sha256:" + update.sha256, "state": "uploaded",
            "browser_download_url": "https://example.invalid/ignored"}


class ReleaseTests(unittest.TestCase):
    def load_release(self, kind, **fields):
        document = {"tag_name": "v0.4.10", "draft": False, "prerelease": False, "assets": [_asset(kind)]}
        document.update(fields)
        with patch.object(updates, "_open_github", return_value=io.BytesIO(json.dumps(document).encode())) as api, \
                patch.object(updates, "VERSION", "0.4.9"), patch.object(updates, "_package_kind", return_value=kind):
            result = updates.check_update()
        api.assert_called_once_with(updates._LATEST_RELEASE)
        return result

    def test_latest_comparison_and_platform_artifact_names(self):
        for kind in ("windows", "debian", "arch", "portable"):
            with self.subTest(kind=kind):
                self.assertEqual(self.load_release(kind), _update(kind))
        self.assertIsNone(self.load_release("windows", tag_name="v0.4.9", assets=[]))
        self.assertIsNone(self.load_release("windows", tag_name="v0.4.8", assets=[]))

    def test_missing_or_unverifiable_installer_is_rejected(self):
        with self.assertRaisesRegex(updates.UpdateError, "asset_missing"):
            self.load_release("windows", assets=[_asset("arch")])
        for fields in ({"draft": True}, {"prerelease": True}, {"tag_name": "v0.4.10-beta"},
                       {"assets": [_asset("windows") | {"digest": None}]},
                       {"assets": [_asset("windows") | {"size": True}]},
                       {"assets": [_asset("windows"), _asset("windows")]}):
            with self.subTest(fields=fields), self.assertRaisesRegex(updates.UpdateError, "invalid_release"):
                self.load_release("windows", **fields)

    def test_linux_portable_install_retains_its_installation_type(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_DATA_HOME": directory}), \
                patch.object(updates.platform, "freedesktop_os_release", return_value={"ID": "cachyos"}):
            with patch.object(updates, "_ROOT", Path(directory).resolve() / "black-adders-profiler" / "app"):
                self.assertEqual(updates._linux_package_kind(), "portable")
            self.assertEqual(updates._linux_package_kind(), "arch")
        with patch.object(updates.platform, "freedesktop_os_release", return_value={"ID_LIKE": "ubuntu debian"}):
            self.assertEqual(updates._linux_package_kind(), "debian")

    def test_download_redirect_rejects_unknown_origins_and_insecure_urls(self):
        request = Request(updates._RELEASE_DOWNLOAD + "/v0.4.10/package")
        handler = updates._ReleaseRedirect(True)
        target = "https://release-assets.githubusercontent.com/asset"
        redirected = handler.redirect_request(request, None, 302, "", {}, target)
        self.assertEqual(redirected.full_url, target)
        for url in ("http://release-assets.githubusercontent.com/asset",
                    "https://release-assets.githubusercontent.com.attacker.invalid/asset",
                    "https://release-assets.githubusercontent.com:444/asset"):
            with self.assertRaisesRegex(updates.UpdateError, "network"):
                handler.redirect_request(request, None, 302, "", {}, url)
        with self.assertRaisesRegex(updates.UpdateError, "network"):
            updates._ReleaseRedirect(False).redirect_request(request, None, 302, "", {}, target)

    def test_github_requests_are_anonymous(self):
        for url, asset in ((updates._LATEST_RELEASE, False),
                           (updates._RELEASE_DOWNLOAD + "/v0.4.10/package", True)):
            with self.subTest(asset=asset), patch.dict(os.environ, {"GH_TOKEN": "unused_test_token"}), \
                    patch.object(updates, "build_opener") as opener:
                updates._open_github(url, asset=asset)
                request = opener.return_value.open.call_args.args[0]
                self.assertEqual(request.full_url, url)
                self.assertIsNone(request.get_header("Authorization"))
                self.assertEqual(request.get_header("Accept"),
                                 "application/octet-stream" if asset else "application/vnd.github+json")

    def test_rate_limits_are_reported_separately_from_missing_releases(self):
        for status, fields, expected in ((429, {}, "rate_limited"),
                                         (403, {"X-RateLimit-Remaining": "0"}, "rate_limited"),
                                         (403, {"Retry-After": "60"}, "rate_limited"),
                                         (403, {}, "forbidden"), (404, {}, "not_found")):
            headers = Message()
            for name, value in fields.items():
                headers[name] = value
            failure = HTTPError(updates._LATEST_RELEASE, status, "", headers, io.BytesIO())
            with self.subTest(status=status, fields=fields), patch.object(updates, "build_opener") as opener:
                opener.return_value.open.side_effect = failure
                with self.assertRaisesRegex(updates.UpdateError, expected):
                    updates.check_update()


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)

    def test_verified_download_and_scoped_cleanup(self):
        update = _update("windows")
        device = self.directory / (updates._download_prefix() + "download")
        device.mkdir()
        unrelated = self.directory / "unrelated"
        unrelated.mkdir()
        with patch.object(updates.tempfile, "mkdtemp", return_value=str(device)), \
                patch.object(updates.tempfile, "gettempdir", return_value=self.temporary.name), \
                patch.object(updates, "_open_github", return_value=io.BytesIO(_PACKAGE_CONTENT)) as api:
            path = updates.download_update(update)
            self.assertEqual(path.read_bytes(), _PACKAGE_CONTENT)
            self.assertEqual(updates.install_command(update, path), (str(path), "--skip-vjoy"))
            api.assert_called_once_with(f"{updates._RELEASE_DOWNLOAD}/{update.tag}/{update.name}", asset=True)
            updates.discard_update(unrelated / update.name)
            updates.discard_update(path)
            self.assertFalse(device.exists())
            self.assertTrue(unrelated.exists())

    def test_corrupt_download_cleans_up_its_staging_directory(self):
        update = _update("windows")
        for contents in (b"x" * update.size, _PACKAGE_CONTENT + b"x", _PACKAGE_CONTENT[:-1]):
            with self.subTest(contents=contents):
                folder = self.directory / "downloads"
                folder.mkdir()
                with patch.object(updates.tempfile, "mkdtemp", return_value=str(folder)), \
                        patch.object(updates, "_open_github", return_value=io.BytesIO(contents)):
                    with self.assertRaisesRegex(updates.UpdateError, "download_failed"):
                        updates.download_update(update)
                self.assertFalse(folder.exists())

    def test_linux_package_manager_arguments_require_gui_authorization(self):
        for kind, command, flags in (("arch", "pacman", ("-U", "--noconfirm")),
                                     ("debian", "apt-get", ("-y", "install"))):
            with self.subTest(kind=kind):
                update = _update(kind)
                path = self.directory / update.name
                path.write_bytes(_PACKAGE_CONTENT)
                with patch.object(updates.shutil, "which", side_effect=lambda name: name):
                    self.assertEqual(updates.install_command(update, path),
                                     ("/usr/bin/pkexec", "--disable-internal-agent", f"/usr/bin/{command}",
                                      *flags, "--", str(path)))
                with patch.object(updates.shutil, "which", return_value=None):
                    with self.assertRaisesRegex(updates.UpdateError, "install_unavailable"):
                        updates.install_command(update, path)

    def test_portable_installer_extracts_only_package_files(self):
        shell_script = b"#!/bin/sh\nexit 0\n"
        prefix = "black-adders-profiler-0.4.10"
        installer = tarfile.TarInfo(prefix + "/install.sh")
        installer.size = len(shell_script)
        for unexpected in (None, tarfile.TarInfo(prefix + "/../escape")):
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode="w:gz") as archive:
                archive.addfile(installer, io.BytesIO(shell_script))
                if unexpected is not None:
                    archive.addfile(unexpected)
            data = stream.getvalue()
            update = _update("portable", data)
            path = self.directory / update.name
            path.write_bytes(data)
            if unexpected is None:
                executable, extracted = updates.install_command(update, path)
                self.assertEqual(executable, "/bin/sh")
                self.assertEqual(Path(extracted).read_bytes(), shell_script)
            else:
                with self.assertRaisesRegex(updates.UpdateError, "install_failed"):
                    updates.install_command(update, path)

    def test_windows_waits_for_this_process_and_quotes_literal_installer(self):
        with patch.object(Path, "is_file", return_value=True), patch.object(updates.os, "getpid", return_value=547):
            command = updates._windows_wait_command(r"C:\My folder's O’Connor\setup.exe")
        script = base64.b64decode(command[-1]).decode("utf-16-le")
        self.assertIn("Get-Process -Id 547", script)
        self.assertLess(script.index("$p.WaitForExit("), script.index("Start-Process"))
        self.assertIn(r"'C:\My folder''s O’’Connor\setup.exe'", script)
        self.assertIn(f"-WorkingDirectory '{Path(command[0]).parent}'", script)
        self.assertIn("$setup.WaitForExit()", script)

    def test_windows_update_waiter_uses_a_directory_outside_the_installation(self):
        setup = self.directory / _update("windows").name
        powershell = self.directory / "system" / "powershell.exe"
        command = (str(powershell), "-EncodedCommand", "script")
        with patch.object(updates, "install_command", return_value=(str(setup), "--skip-vjoy")), \
                patch.object(updates, "_windows_wait_command", return_value=command), \
                patch.object(updates.subprocess, "Popen") as launch:
            updates.start_install(_update("windows"), setup)
        launch.assert_called_once_with(command, stdin=updates.subprocess.DEVNULL,
                                       creationflags=getattr(updates.subprocess, "CREATE_NO_WINDOW", 0),
                                       cwd=powershell.parent)
