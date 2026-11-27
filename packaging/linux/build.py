"""Build the Debian package and desktop archive using only the Python standard library."""

import io
import sys
import tarfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from black_adders import VERSION

APP = "black-adders-profiler"
RULE = "70-black-adders-profiler.rules"
PACKAGING = Path(__file__).parent
DESKTOP = """[Desktop Entry]
Type=Application
Name=Black Adders Profiler
Comment=Editor profilů pro X52 Pro
Exec=/usr/bin/black-adders-profiler
Icon=input-gaming
Terminal=false
Categories=Game;Utility;
"""
LAUNCHER = b'#!/bin/sh\nexec /usr/bin/python3 /usr/share/black-adders-profiler/launch.pyw "$@"\n'
CONTROL = f"""Package: {APP}
Version: {VERSION}
Architecture: all
Maintainer: Black Adders Profiler
Section: utils
Priority: optional
Depends: python3 (>= 3.10), python3-tk, udev
Description: X52 Pro profile editor and keyboard mapper
 Maps X52 Professional HOTAS buttons, hats and axis thresholds to keys.
"""
POSTINST = """#!/bin/sh
set -e
if [ "$1" = configure ]; then
    if command -v modprobe >/dev/null 2>&1; then modprobe uinput || true; fi
    udevadm control --reload-rules || true
    udevadm trigger --subsystem-match=misc --sysname-match=uinput || true
fi
"""
POSTRM = """#!/bin/sh
set -e
if [ "$1" = remove ] && command -v udevadm >/dev/null 2>&1; then
    udevadm control --reload-rules || true
fi
"""


def tar_data(entries):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz", format=tarfile.GNU_FORMAT) as archive:
        for name, contents, mode in entries:
            tar_info = tarfile.TarInfo(name)
            tar_info.size = len(contents)
            tar_info.mode = mode
            tar_info.uname = tar_info.gname = "root"
            archive.addfile(tar_info, io.BytesIO(contents))
    return output.getvalue()


def ar_entry(name, data):
    header = f"{name + '/':<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n"
    return header.encode("ascii") + data + (b"\n" if len(data) % 2 else b"")


def main():
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    sources = [ROOT / "launch.pyw", ROOT / "README.md", *sorted((ROOT / "black_adders").glob("*.py"))]
    app_files = [(path.relative_to(ROOT).as_posix(), path.read_bytes(), 0o644) for path in sources]
    rule = (PACKAGING / RULE).read_bytes().replace(b"\r\n", b"\n")
    data = [(f"./usr/share/{APP}/{name}", contents, mode) for name, contents, mode in app_files]
    data.extend([
        (f"./usr/bin/{APP}", LAUNCHER, 0o755),
        (f"./usr/share/applications/{APP}.desktop", DESKTOP.encode(), 0o644),
        (f"./lib/udev/rules.d/{RULE}", rule, 0o644),
        (f"./usr/lib/modules-load.d/{APP}.conf", b"uinput\n", 0o644),
    ])
    metadata = [("./control", CONTROL.encode(), 0o644), ("./postinst", POSTINST.encode(), 0o755),
                ("./postrm", POSTRM.encode(), 0o755)]
    package = (b"!<arch>\n" + ar_entry("debian-binary", b"2.0\n")
               + ar_entry("control.tar.gz", tar_data(metadata)) + ar_entry("data.tar.gz", tar_data(data)))
    debian_file = output / f"{APP}_{VERSION}_all.deb"
    debian_file.write_bytes(package)

    install = (PACKAGING / "install.sh").read_bytes().replace(b"\r\n", b"\n")
    prefix = f"{APP}-{VERSION}"
    portable_files = app_files + [("install.sh", install, 0o755), (RULE, rule, 0o644)]
    portable_file = output / f"{APP}-{VERSION}-linux.tar.gz"
    portable_file.write_bytes(tar_data([(f"{prefix}/{name}", contents, mode)
                                       for name, contents, mode in portable_files]))
    print(debian_file)
    print(portable_file)


if __name__ == "__main__":
    main()
