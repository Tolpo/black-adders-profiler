"""Build the Debian package and desktop archive using only the Python standard library."""

import io
import sys
import tarfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from black_adders import VERSION
from black_adders.branding import APP_ICON, HEADER_ICON

APP = "black-adders-profiler"
RULE = "70-black-adders-profiler.rules"
PACKAGING = Path(__file__).parent
DESKTOP = f"""[Desktop Entry]
Type=Application
Name=Black Adders Profiler
Comment=Profile editor for the X52 Pro
Comment[cs]=Editor profilů pro X52 Pro
Exec=/usr/bin/black-adders-profiler
Icon={APP}
StartupWMClass=Blackaddersprofiler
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
Recommends: python3-gi, gir1.2-ayatanaappindicator3-0.1, pkexec
Description: X52 Pro profile editor and input mapper
 Maps X52 Professional HOTAS buttons, hats and axis thresholds to keys.
 Routes analog axes to a virtual joystick.
"""
DEVICE_TIMEOUT = """bap_device_command() {
    # udevadm trigger --settle can wait indefinitely for a missing event.
    timeout --verbose --kill-after=1s 5s "$@"
}
"""
DEVICE_SETUP = """    if bap_device_command udevadm control --ping 2>/dev/null; then
        bap_device_command udevadm control --reload-rules || true
        if [ ! -e /sys/class/misc/uinput ] && command -v modprobe >/dev/null 2>&1; then
            bap_device_command modprobe uinput || true
        fi
        bap_device_command udevadm trigger --settle --subsystem-match=misc --sysname-match=uinput || true
        bap_device_command udevadm trigger --dry-run --verbose --subsystem-match=usb \\
            --attr-match=idVendor=06a3 --attr-match=idProduct=0762 |
        while IFS= read -r device; do
            bap_device_command udevadm trigger --settle --parent-match="$device" \\
                --sysname-match="${device##*/}" --sysname-match='event[0-9]*' || true
        done
    fi
"""
POSTINST = f"""#!/bin/sh
set -e
{DEVICE_TIMEOUT}
if [ "$1" = configure ]; then
{DEVICE_SETUP}fi
"""
POSTRM = f"""#!/bin/sh
set -e
{DEVICE_TIMEOUT}
if [ "$1" = remove ] && command -v udevadm >/dev/null 2>&1; then
    bap_device_command udevadm control --reload-rules || true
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


def application_files():
    sources = [ROOT / "launch.pyw", ROOT / "README.md", *sorted((ROOT / "black_adders").glob("*.py")), APP_ICON, HEADER_ICON,
               *sorted((ROOT / "licenses").glob("*.txt"))]
    return [(path.relative_to(ROOT).as_posix(), path.read_bytes(), 0o644) for path in sources]


def device_rule():
    return (PACKAGING / RULE).read_bytes().replace(b"\r\n", b"\n")


def main():
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    app_files = application_files()
    rule = device_rule()
    data = [(f"./usr/share/{APP}/{name}", contents, mode) for name, contents, mode in app_files]
    data.extend([
        (f"./usr/bin/{APP}", LAUNCHER, 0o755),
        (f"./usr/share/applications/{APP}.desktop", DESKTOP.encode(), 0o644),
        (f"./usr/share/icons/hicolor/96x96/apps/{APP}.png", APP_ICON.read_bytes(), 0o644),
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
