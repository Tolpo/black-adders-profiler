#!/bin/sh
set -eu

if [ "$(id -u)" -eq 0 ]; then
    echo 'Spusť instalátor jako běžný uživatel.' >&2
    exit 1
fi

source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
data_dir=${XDG_DATA_HOME:-"$HOME/.local/share"}
app_dir=$data_dir/black-adders-profiler/app
desktop=$data_dir/applications/black-adders-profiler.desktop
icons=$data_dir/icons/hicolor/96x96/apps
if [ "${1:-}" = '--uninstall' ]; then
    if [ -f "$app_dir/black_adders/autostart.py" ]; then
        python3 -B - "$app_dir" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
from black_adders.autostart import set_enabled

try:
    set_enabled(False)
except OSError as error:
    print(f'Záznam automatického spuštění se nepodařilo odebrat. {error}', file=sys.stderr)
PY
    fi
    rm -f -- "$desktop" "$app_dir/launch.pyw" "$icons/black-adders-profiler.png"
    rm -f -- "$app_dir/black_adders/assets/black-adders-profiler.png" "$app_dir/black_adders/assets/header.png"
    for file in "$app_dir"/black_adders/*.py "$app_dir"/black_adders/__pycache__/*.pyc; do
        rm -f -- "$file"
    done
    rmdir -- "$app_dir/black_adders/__pycache__" "$app_dir/black_adders/assets" "$app_dir/black_adders" "$app_dir" 2>/dev/null || true
    exit 0
fi

if ! python3 -c 'import sys, tkinter; assert sys.version_info >= (3, 10)' 2>/dev/null; then
    echo 'Nainstaluj Python 3.10 nebo novější s podporou Tk a spusť instalátor znovu.' >&2
    exit 1
fi

mkdir -p -- "$app_dir/black_adders/assets" "$data_dir/applications" "$icons"
cp -- "$source_dir/launch.pyw" "$app_dir/launch.pyw"
cp -- "$source_dir"/black_adders/*.py "$app_dir/black_adders/"
cp -- "$source_dir/black_adders/assets/black-adders-profiler.png" "$source_dir/black_adders/assets/header.png" "$app_dir/black_adders/assets/"
cp -- "$app_dir/black_adders/assets/black-adders-profiler.png" "$icons/"
python3 - "$desktop" "$app_dir/launch.pyw" <<'PY'
import pathlib
import sys

desktop, launch = map(pathlib.Path, sys.argv[1:])
argument = str(launch).replace('%', '%%')
for character in ('\\', '"', '`', '$'):
    argument = argument.replace(character, '\\' + character)
argument = argument.replace('\\', '\\\\')
desktop.write_text(f'''[Desktop Entry]
Type=Application
Name=Black Adders Profiler
Comment=Profile editor for the X52 Pro
Comment[cs]=Editor profilů pro X52 Pro
Exec=python3 "{argument}"
Icon=black-adders-profiler
StartupWMClass=Blackaddersprofiler
Terminal=false
Categories=Game;Utility;
''', encoding='utf-8')
PY
echo 'Black Adders Profiler je dostupný v nabídce aplikací.'
echo 'Postup nastavení přístupu k joysticku a uinput je v README.md.'
