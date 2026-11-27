"""Paths to the packaged Black Adders squadron patch."""

from pathlib import Path


_ASSETS = Path(__file__).with_name("assets")
APP_ICON = _ASSETS / "black-adders-profiler.png"
HEADER_ICON = _ASSETS / "header.png"
WINDOWS_ICON = APP_ICON.with_suffix(".ico")
