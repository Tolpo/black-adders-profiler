"""Install the official Windows x64 X52 Pro driver package on request."""

import base64
from hashlib import sha256
from http.client import HTTPException
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from .i18n import tr


DRIVER_VERSION = "8.0.213.0"
_FILENAME = "X52_Professional_HOTAS_x64_8_0_213_0.exe"
_URL = "https://download01.logi.com/web/ftp/pub/techsupport/simulation/" + _FILENAME
_SIZE = 17_299_608
_SHA256 = "84f548508d03cdc8f0a39d43557d833b1e13e91c079d5f5a58000e0c64509e09"
_SIGNER = "F8ECB3C1838307F8B2619477A459C75A951B3362"


def _download(target):
    request = Request(_URL, headers={"User-Agent": "Black Adders Profiler"})
    size = 0
    digest = sha256()
    try:
        with urlopen(request, timeout=20) as response, target.open("xb") as stream:
            if response.geturl() != _URL:
                raise ValueError("Unexpected driver URL")
            while chunk := response.read(128 * 1024):
                size += len(chunk)
                if size > _SIZE:
                    break
                digest.update(chunk)
                stream.write(chunk)
    except (OSError, ValueError, HTTPException):
        raise OSError(tr("Instalátor ovladače se nepodařilo stáhnout z webu Logitech.",
                         "Could not download the driver installer from Logitech.")) from None
    if size != _SIZE or digest.hexdigest() != _SHA256:
        raise OSError(tr("Kontrolní součet instalátoru ovladače nesouhlasí.",
                         "The driver installer's checksum did not match."))


def _verify_publisher(installer, directory):
    path = "'" + str(installer).replace("'", "''") + "'"
    script = (f"$s = Get-AuthenticodeSignature -LiteralPath {path}\n"
              f"if ($s.Status -eq 'Valid' -and $s.SignerCertificate.Thumbprint -eq '{_SIGNER}') {{ exit 0 }}\n"
              "exit 1\n")
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    powershell = directory / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    # Windows PowerShell should load its own Security module, even when
    # Profiler was started from a shell with a different PSModulePath.
    environment = os.environ.copy()
    environment["PSModulePath"] = str(powershell.parent / "Modules")
    try:
        subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded], check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=45, env=environment)
    except (OSError, subprocess.SubprocessError):
        raise OSError(tr("Windows neověřil digitální podpis Logitech.",
                         "Windows could not verify the Logitech digital signature.")) from None


def install_driver():
    """Download and open the verified Logitech installer. Return whether a restart is required."""
    if sys.platform != "win32" or platform.machine().casefold() not in ("amd64", "x86_64"):
        raise OSError(tr("Tento ovladač vyžaduje 64bitový Windows pro x86.",
                         "This driver requires x64 Windows."))
    from .native_windows import run_elevated, windows_system_directory

    with TemporaryDirectory(prefix="black-adders-x52-driver-", ignore_cleanup_errors=True) as temporary:
        installer = Path(temporary) / _FILENAME
        _download(installer)
        _verify_publisher(installer, windows_system_directory())
        try:
            code = run_elevated(installer)
        except OSError as error:
            if getattr(error, "winerror", None) == 1223:
                raise OSError(tr("Instalace ovladače byla zrušena.", "Driver installation was canceled.")) from None
            raise
    if code in (1602, 1223):
        raise OSError(tr("Instalace ovladače byla zrušena.", "Driver installation was canceled."))
    if code not in (0, 1641, 3010):
        message = tr("Instalátor Logitech skončil s kódem {code}.", "The Logitech installer exited with code {code}.")
        raise OSError(message.format(code=code))
    return code in (1641, 3010)
