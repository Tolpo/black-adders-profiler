"""Build a CachyOS and Arch Linux package from the application checkout."""

import gzip
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath

from build import APP, APP_ICON, DESKTOP, ROOT, RULE, VERSION, application_files, device_rule


PACKAGE_VERSION = f"{VERSION}-1"
APP_DIR = f"usr/share/{APP}"
LAUNCHER = b'#!/bin/sh\nexec /usr/bin/python -B /usr/share/black-adders-profiler/launch.pyw "$@"\n'
INSTALL = b"""post_install() {
    if udevadm control --ping 2>/dev/null; then
        udevadm control --reload-rules || true
        modprobe uinput || true
        udevadm trigger --subsystem-match=misc --sysname-match=uinput || true
    fi
}

post_upgrade() {
    post_install
}
"""


def package_files():
    files = []
    for path, contents, mode in application_files():
        if path.startswith("licenses/"):
            name = f"usr/share/licenses/{APP}/{PurePosixPath(path).name}"
        elif path == "README.md":
            name = f"usr/share/doc/{APP}/{path}"
        else:
            name = f"{APP_DIR}/{path}"
        files.append((name, contents, mode))
    files.extend([
        (f"usr/bin/{APP}", LAUNCHER, 0o755),
        (f"usr/share/applications/{APP}.desktop", DESKTOP.encode("utf-8"), 0o644),
        (f"usr/share/icons/hicolor/96x96/apps/{APP}.png", APP_ICON.read_bytes(), 0o644),
        (f"usr/lib/udev/rules.d/{RULE}", device_rule(), 0o644),
        (f"usr/lib/modules-load.d/{APP}.conf", b"uinput\n", 0o644),
    ])
    directories = {parent.as_posix() for name, _, _ in files for parent in PurePosixPath(name).parents}
    directories.remove(".")
    return sorted(files + [(name, None, 0o755) for name in directories])


def package_info(size, timestamp):
    return f"""pkgname = {APP}
pkgbase = {APP}
xdata = pkgtype=pkg
pkgver = {PACKAGE_VERSION}
pkgdesc = X52 Pro profile editor and input mapper
url = https://github.com/Tolpo/black-adders-profiler
builddate = {timestamp}
packager = Black Adders Profiler
size = {size}
arch = any
depend = python>=3.10
depend = tk
depend = systemd
depend = hicolor-icon-theme
depend = python-gobject
depend = libayatana-appindicator
depend = polkit
optdepend = xorg-xwayland: graphical interface on Wayland desktops
""".encode("utf-8")


def mtree(files, timestamp):
    lines = ["#mtree", "/set uid=0 gid=0"]
    for name, contents, mode in files:
        attributes = f"mode={mode:o} time={timestamp}.0"
        if contents is None:
            lines.append(f"./{name} type=dir {attributes}")
        else:
            digest = hashlib.sha256(contents).hexdigest()
            lines.append(f"./{name} type=file {attributes} size={len(contents)} sha256digest={digest}")
    return gzip.compress(("\n".join(lines) + "\n").encode("ascii"), mtime=0)


def write_archive(path, files, timestamp):
    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as archive:
        for name, contents, mode in files:
            entry = tarfile.TarInfo(name)
            entry.mtime = timestamp
            entry.mode = mode
            entry.uname = entry.gname = "root"
            if contents is None:
                entry.type = tarfile.DIRTYPE
                archive.addfile(entry)
            else:
                entry.size = len(contents)
                archive.addfile(entry, io.BytesIO(contents))


def compress_archive(source, destination):
    zstd = shutil.which("zstd")
    if zstd:
        subprocess.run([zstd, "-q", "-o", str(destination), str(source)], check=True)
        return

    bsdtar = shutil.which("bsdtar")
    if bsdtar is None and sys.platform == "win32":
        bsdtar = shutil.which("tar.exe")
    if bsdtar is None:
        raise SystemExit("Building the CachyOS package requires zstd or bsdtar with Zstandard support.")
    subprocess.run([bsdtar, "--zstd", "--format=ustar", "-cf", str(destination), f"@{source}"], check=True)


def main():
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    package = output / f"{APP}-{PACKAGE_VERSION}-any.pkg.tar.zst"
    timestamp = int(os.environ.get("SOURCE_DATE_EPOCH", int(time.time())))
    files = package_files()
    size = sum(len(contents) for _, contents, _ in files if contents is not None)
    metadata = [(".PKGINFO", package_info(size, timestamp), 0o644), (".INSTALL", INSTALL, 0o644)]
    manifest = (".MTREE", mtree(metadata + files, timestamp), 0o644)

    with tempfile.TemporaryDirectory(dir=output) as temporary:
        tar_path = Path(temporary) / "package.tar"
        compressed = Path(temporary) / package.name
        write_archive(tar_path, metadata + [manifest] + files, timestamp)
        compress_archive(tar_path, compressed)
        compressed.replace(package)
    print(package)


if __name__ == "__main__":
    main()
