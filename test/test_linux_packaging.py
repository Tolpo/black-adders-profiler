import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


PACKAGING = Path(__file__).resolve().parents[1] / "packaging/linux"
X52_PATH = "/sys/devices/usb1/1-3"
FAKE_UDEV = """#!/bin/sh
printf '%s\\n' "$*" >> "$UDEV_LOG"
case "$1 $2" in
    'control --ping') [ "$SCENARIO" != offline ] ;;
    'trigger --dry-run') printf '%s\\n' "$X52_PATH" ;;
    'trigger --settle')
        if [ "$SCENARIO" = stuck ]; then
            if [ "$3" = --subsystem-match=misc ]; then
                trap '' TERM
            fi
            sleep 8
            printf '%s\\n' 'settle returned without a timeout' >> "$UDEV_LOG"
        fi
        ;;
esac
"""


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("timeout"), "Requires Linux and timeout")
class LinuxPackagingTests(unittest.TestCase):
    def run_hook(self, source, arguments, *, scenario):
        script = subprocess.check_output([sys.executable, "-B", "-c", source], cwd=PACKAGING)
        with TemporaryDirectory() as temporary:
            bin_dir = Path(temporary)
            udevadm = bin_dir / "udevadm"
            udevadm.write_text(FAKE_UDEV)
            udevadm.chmod(0o755)
            (bin_dir / "modprobe").symlink_to("/bin/true")
            log = bin_dir / "udev.log"
            env = {**os.environ, "PATH": f"{bin_dir}:{os.defpath}",
                   "UDEV_LOG": str(log), "SCENARIO": scenario, "X52_PATH": X52_PATH}
            subprocess.run(arguments, input=script, env=env, capture_output=True, check=True, timeout=24)
            return log.read_text().splitlines()

    def test_arch_upgrade_finishes_when_both_udev_triggers_stall(self):
        calls = self.run_hook('from build_arch import INSTALL; print(INSTALL.decode()); print("post_upgrade")',
                              ["/bin/bash", "-es"], scenario="stuck")
        self.assertEqual(calls, [
            "control --ping",
            "control --reload-rules",
            "trigger --settle --subsystem-match=misc --sysname-match=uinput",
            "trigger --dry-run --verbose --subsystem-match=usb --attr-match=idVendor=06a3 --attr-match=idProduct=0762",
            f"trigger --settle --parent-match={X52_PATH} --sysname-match=1-3 --sysname-match=event[0-9]*",
        ])

    def test_debian_configure_completes_if_udev_is_offline(self):
        calls = self.run_hook("from build import POSTINST; print(POSTINST)", ["/bin/sh", "-s", "configure"],
                              scenario="offline")
        self.assertEqual(calls, ["control --ping"])


if __name__ == "__main__":
    unittest.main()
