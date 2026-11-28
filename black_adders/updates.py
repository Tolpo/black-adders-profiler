"""Find and install release assets from the private GitHub repository."""

import base64
from dataclasses import dataclass
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import VERSION


REPOSITORY = "Tolpo/black-adders-profiler"
_API = f"https://api.github.com/repos/{REPOSITORY}/releases"
_PACKAGE = "black-adders-profiler"
_ROOT = Path(__file__).resolve().parents[1]
_REMOTE_ASSET_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com",
                       "github-releases.githubusercontent.com"}
_MAX_METADATA_SIZE = 4 * 1024 * 1024
_MAX_ASSET_SIZE = 256 * 1024 * 1024
_READ_SIZE = 128 * 1024
_VERSION_PATTERN = re.compile(r"v?([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})")
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_]{16,255}")
_SHA256_PATTERN = re.compile(r"sha256:([a-f0-9]{64})")


class UpdateError(OSError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Update:
    version: str
    kind: str
    asset_id: int
    name: str
    size: int
    sha256: str


def _token(value):
    if not isinstance(value, str) or not _TOKEN_PATTERN.fullmatch(value.strip()):
        raise UpdateError("auth_required")
    return value.strip()


def github_cli_token():
    """Read the current CLI credential only for an explicitly selected check."""
    executable = shutil.which("gh")
    if executable is None and sys.platform == "win32":
        installed = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "GitHub CLI" / "gh.exe"
        executable = str(installed) if installed.is_file() else None
    if executable is None:
        raise UpdateError("auth_required")
    try:
        result = subprocess.run((executable, "auth", "token", "--hostname", "github.com"),
                                check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                stdin=subprocess.DEVNULL, text=True, timeout=8,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        raise UpdateError("auth_required") from None
    return _token(result.stdout)


class _ReleaseRedirect(HTTPRedirectHandler):
    def __init__(self, allow_asset_redirect):
        self.allow_asset_redirect = allow_asset_redirect

    def redirect_request(self, request, fp, code, message, headers, new_url):
        if not self.allow_asset_redirect:
            raise UpdateError("network")
        try:
            target = urlsplit(new_url)
            safe = (target.scheme == "https" and target.hostname in _REMOTE_ASSET_HOSTS
                    and target.port in (None, 443) and target.username is None and target.password is None)
        except ValueError:
            safe = False
        if not safe:
            raise UpdateError("network")
        redirected = super().redirect_request(request, fp, code, message, headers, new_url)
        if redirected is not None:
            redirected.remove_header("Authorization")
        return redirected


def _open_api(path, token, *, asset=False):
    request = Request(_API + path, headers={
        "Accept": "application/octet-stream" if asset else "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": f"BlackAddersProfiler/{VERSION}",
    })
    # urllib omits unredirected headers when following the signed download URL.
    request.add_unredirected_header("Authorization", f"Bearer {_token(token)}")
    try:
        return build_opener(_ReleaseRedirect(asset)).open(request, timeout=20)
    except HTTPError as error:
        code = {401: "auth_required", 403: "forbidden", 404: "not_found"}.get(error.code, "network")
        error.close()
        raise UpdateError(code) from None
    except (OSError, HTTPException):
        raise UpdateError("network") from None


def _version(value):
    match = _VERSION_PATTERN.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise UpdateError("invalid_release")
    return tuple(map(int, match.groups()))


def _linux_package_kind():
    data_home = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not data_home.is_absolute():
        data_home = Path.home() / ".local" / "share"
    if _ROOT == (data_home / _PACKAGE / "app").resolve():
        return "portable"
    try:
        release = platform.freedesktop_os_release()
    except (AttributeError, OSError):
        # freedesktop_os_release is available from Python 3.10.
        release = {}
    distro = release.get("ID", "")
    family = set(release.get("ID_LIKE", "").split()) | {distro}
    if family & {"arch", "cachyos"}:
        return "arch"
    if family & {"debian", "ubuntu"}:
        return "debian"
    return "portable"


def _package_kind():
    if sys.platform == "win32" and platform.machine().casefold() in {"amd64", "x86_64"}:
        return "windows"
    if sys.platform.startswith("linux"):
        return _linux_package_kind()
    raise UpdateError("unsupported_system")


def _asset_name(kind, version):
    if kind == "windows":
        return f"BlackAddersProfiler-{version}-Windows-x64-Setup.exe"
    if kind == "debian":
        return f"{_PACKAGE}_{version}_all.deb"
    if kind == "arch":
        return f"{_PACKAGE}-{version}-1-any.pkg.tar.zst"
    return f"{_PACKAGE}-{version}-linux.tar.gz"


def check_update(token):
    """Return the matching installer from the latest stable release, if newer."""
    try:
        with _open_api("/latest", token) as response:
            raw = response.read(_MAX_METADATA_SIZE + 1)
    except UpdateError:
        raise
    except (OSError, HTTPException):
        raise UpdateError("network") from None
    if len(raw) > _MAX_METADATA_SIZE:
        raise UpdateError("invalid_release")
    try:
        release = json.loads(raw)
    except (ValueError, RecursionError):
        raise UpdateError("invalid_release") from None
    if (not isinstance(release, dict) or release.get("draft") is not False
            or release.get("prerelease") is not False):
        raise UpdateError("invalid_release")
    latest = _version(release.get("tag_name"))
    if latest <= _version(VERSION):
        return None
    version = ".".join(map(str, latest))
    kind = _package_kind()
    name = _asset_name(kind, version)
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("invalid_release")
    candidates = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == name]
    if not candidates:
        raise UpdateError("asset_missing")
    asset = candidates[0]
    asset_id = asset.get("id")
    size = asset.get("size")
    digest = asset.get("digest")
    hashed = _SHA256_PATTERN.fullmatch(digest) if isinstance(digest, str) else None
    if (len(candidates) != 1 or asset.get("state") != "uploaded" or type(asset_id) is not int
            or asset_id <= 0 or type(size) is not int or not 0 < size <= _MAX_ASSET_SIZE or hashed is None):
        raise UpdateError("invalid_release")
    return Update(version, kind, asset_id, name, size, hashed.group(1))


def _transfer_checked(stream, update, destination=None):
    digest = hashlib.sha256()
    size = 0
    while chunk := stream.read(_READ_SIZE):
        size += len(chunk)
        if size > update.size:
            break
        digest.update(chunk)
        if destination is not None:
            destination.write(chunk)
    if size != update.size or digest.hexdigest() != update.sha256:
        raise UpdateError("download_failed")


def _download_prefix():
    return f"black-adders-update-{os.getpid()}-"


def _owned_download_folder(path):
    try:
        folder = Path(path).parent.resolve()
        if folder.parent == Path(tempfile.gettempdir()).resolve() and folder.name.startswith(_download_prefix()):
            return folder
    except OSError:
        pass
    return None


def discard_update(path):
    """Remove this process's temporary download and any extracted files."""
    folder = _owned_download_folder(path)
    if folder is not None:
        shutil.rmtree(folder, ignore_errors=True)


def download_update(update, token):
    """Download an authenticated asset to a private temporary directory."""
    folder = None
    try:
        folder = Path(tempfile.mkdtemp(prefix=_download_prefix()))
        path = folder / update.name
        with _open_api(f"/assets/{update.asset_id}", token, asset=True) as response, path.open("xb") as output:
            _transfer_checked(response, update, output)
        return path
    except (OSError, HTTPException) as error:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        if isinstance(error, UpdateError):
            raise
        raise UpdateError("download_failed") from None


def _extract_portable(path, version):
    prefix = f"{_PACKAGE}-{version}"
    destination = None
    total = 0
    try:
        destination = Path(tempfile.mkdtemp(prefix="portable-", dir=path.parent))
        with tarfile.open(path, mode="r:gz") as archive:
            for entry in archive:
                parts = PurePosixPath(entry.name).parts
                if (not parts or parts[0] != prefix or ".." in parts or "\\" in entry.name
                        or not (entry.isdir() or entry.isfile())):
                    raise UpdateError("install_failed")
                target = destination.joinpath(*parts)
                if entry.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                total += entry.size
                if entry.size < 0 or total > _MAX_ASSET_SIZE:
                    raise UpdateError("install_failed")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(entry) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
        script = destination / prefix / "install.sh"
        if not script.is_file():
            raise UpdateError("install_failed")
        return script
    except (EOFError, OSError, ValueError, tarfile.TarError):
        if destination is not None:
            shutil.rmtree(destination, ignore_errors=True)
        raise UpdateError("install_failed") from None


def install_command(update, path):
    """Resolve the expected setup command after verifying the local payload."""
    path = Path(path).absolute()
    if path.name != update.name:
        raise UpdateError("install_failed")
    try:
        with path.open("rb") as payload:
            _transfer_checked(payload, update)
    except OSError:
        raise UpdateError("install_failed") from None
    if update.kind == "windows":
        return str(path), "--skip-vjoy"
    if update.kind == "portable":
        return "/bin/sh", str(_extract_portable(path, update.version))
    admin = shutil.which("/usr/bin/pkexec")
    if update.kind == "debian":
        installer = shutil.which("/usr/bin/apt-get")
        arguments = "-y", "install", "--", str(path)
    elif update.kind == "arch":
        installer = shutil.which("/usr/bin/pacman")
        arguments = "-U", "--noconfirm", "--", str(path)
    else:
        raise UpdateError("unsupported_system")
    if admin is None or installer is None:
        raise UpdateError("install_unavailable")
    return admin, "--disable-internal-agent", installer, *arguments


def _windows_wait_command(installer):
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not powershell.is_file():
        raise UpdateError("install_unavailable")

    def literal(path):
        # PowerShell also treats the four typographic single quote marks as delimiters.
        quotes = {character: character * 2 for character in "'\u2018\u2019\u201a\u201b"}
        return "'" + str(path).translate(str.maketrans(quotes)) + "'"

    folder = _owned_download_folder(installer)
    script = ("try {\n"
              f"$p = Get-Process -Id {os.getpid()} -ErrorAction SilentlyContinue\n"
              "if ($null -ne $p -and -not $p.WaitForExit(60000)) { exit 1 }\n"
              f"$setup = Start-Process -FilePath {literal(installer)} -ArgumentList '--skip-vjoy' -PassThru -ErrorAction Stop\n"
              "$setup.WaitForExit()\n"
              "exit $setup.ExitCode\n"
              "} finally {\n")
    if folder is not None:
        script += (f"Remove-Item -LiteralPath {literal(installer)} -ErrorAction SilentlyContinue\n"
                   f"Remove-Item -LiteralPath {literal(folder)} -Confirm:$false -ErrorAction SilentlyContinue\n")
    script += "}\n"
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded


def start_install(update, path):
    """Start the platform installer, waiting for this app to exit on Windows."""
    command = install_command(update, path)
    flags = 0
    if update.kind == "windows":
        command = _windows_wait_command(command[0])
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, creationflags=flags)
    except OSError:
        raise UpdateError("install_failed") from None
