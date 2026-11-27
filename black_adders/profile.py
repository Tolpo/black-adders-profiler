import json
import os
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .controls import CONTROLS
from .keys import KEYS

LAYERS = ("1", "2", "3", "1+", "2+", "3+")
MAX_PROFILE_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class Binding:
    keys: tuple[str, ...]
    label: str = ""


@dataclass
class Profile:
    name: str = "Nový profil"
    bindings: dict[str, dict[str, Binding]] = field(default_factory=lambda: {layer: {} for layer in LAYERS})
    names: dict[str, str] = field(default_factory=dict)
    threshold: float = 0.72
    pinkie: bool = True
    automatic: bool = True

    def binding(self, layer, control):
        mapping = self.bindings[layer]
        if control not in mapping and layer.endswith("+"):
            return self.bindings[layer[0]].get(control)
        return mapping.get(control)

    def layer_name(self, layer):
        return self.names.get(layer) or f"Režim {layer[0]}{' + Pinkie' if layer.endswith('+') else ''}"


def read_profile_bytes(path):
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_PROFILE_BYTES + 1)
    if len(data) > MAX_PROFILE_BYTES:
        raise ValueError("Soubor profilu má více než 4 MB.")
    return data


def load_profile(path):
    source = json.loads(read_profile_bytes(path).decode("utf-8-sig"))
    if not isinstance(source, dict) or type(source.get("version")) is not int or source["version"] != 1:
        raise ValueError("Tento formát nebo verze profilu není podporovaná.")
    name = source.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise ValueError("Profil musí mít název o délce 1 až 100 znaků.")
    threshold = source.get("threshold", 0.72)
    pinkie = source.get("pinkie", True)
    automatic = source.get("automatic", True)
    if (type(threshold) not in (int, float) or not 0.2 <= threshold <= 0.95
            or type(pinkie) is not bool or type(automatic) is not bool):
        raise ValueError("Profil obsahuje neplatné nastavení os nebo režimu.")
    mappings = source.get("bindings", {})
    names = source.get("names", {})
    if not isinstance(mappings, dict) or not isinstance(names, dict) or set(mappings) - set(LAYERS) or set(names) - set(LAYERS):
        raise ValueError("Profil obsahuje neplatné režimy.")
    if any(not isinstance(value, str) or len(value) > 80 for value in names.values()):
        raise ValueError("Názvy režimů musí být text o délce nejvýše 80 znaků.")
    result = Profile(name=name.strip(), names=names, threshold=threshold, pinkie=pinkie, automatic=automatic)
    for layer, mapping in mappings.items():
        if not isinstance(mapping, dict):
            raise ValueError(f"Neplatný seznam přiřazení v režimu {layer}.")
        for control, item in mapping.items():
            if control not in CONTROLS or not isinstance(item, dict):
                raise ValueError(f"Neplatný ovladač {control} v režimu {layer}.")
            keys = item.get("keys")
            label = item.get("label", "")
            if (not isinstance(keys, list) or len(keys) > 8
                    or any(not isinstance(key, str) or key not in KEYS for key in keys)
                    or len(set(keys)) != len(keys) or not isinstance(label, str) or len(label) > 120):
                raise ValueError(f"Neplatná klávesová kombinace u ovladače {control}.")
            result.bindings[layer][control] = Binding(tuple(keys), label)
    return result


def save_profile(profile, path):
    path = Path(path)
    data = {"version": 1, "name": profile.name, "device": "X52 Pro", "threshold": profile.threshold,
            "pinkie": profile.pinkie, "automatic": profile.automatic, "names": profile.names,
            "bindings": {layer: {control: {"keys": binding.keys, "label": binding.label}
                                 for control, binding in mapping.items()}
                         for layer, mapping in profile.bindings.items()}}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                         dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def library_path():
    if sys.platform == "win32":
        directory = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return directory / "Black Adders Profiler" / "profiles"
    directory = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return directory / "black-adders-profiler" / "profiles"
