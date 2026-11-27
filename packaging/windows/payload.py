"""Collect the app and verified portable Python into the Windows installer payload."""

import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


project, runtime, uninstaller, output = map(Path, sys.argv[1:])
with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
    for path in sorted(runtime.rglob("*")):
        relative = path.relative_to(runtime)
        if path.is_file() and "__pycache__" not in relative.parts:
            archive.write(path, Path("python") / relative)
    for path in [project / "launch.pyw", project / "README.md", *sorted((project / "black_adders").glob("*.py"))]:
        archive.write(path, path.relative_to(project))
    archive.write(uninstaller, "Uninstall.exe")
