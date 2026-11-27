"""Collect the app and verified portable Python into the Windows installer payload."""

import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


project, runtime, uninstaller, launcher, vjoy_license, output = map(Path, sys.argv[1:])
assets = project / "black_adders" / "assets"
with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
    for path in sorted(runtime.rglob("*")):
        relative = path.relative_to(runtime)
        if path.is_file() and "__pycache__" not in relative.parts:
            archive.write(path, Path("python") / relative)
    for path in [project / "launch.pyw", project / "README.md", *sorted((project / "black_adders").glob("*.py")),
                 assets / "black-adders-profiler.png", assets / "header.png", assets / "black-adders-profiler.ico"]:
        archive.write(path, path.relative_to(project))
    archive.write(uninstaller, "Uninstall.exe")
    archive.write(launcher, launcher.name)
    archive.write(vjoy_license, "licenses/vJoy.txt")
    native_axes_license = Path("licenses/X52-PRO-Mouse-Ministick-to-Axes.txt")
    archive.write(project / native_axes_license, native_axes_license)
