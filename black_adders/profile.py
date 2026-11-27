import json
import os
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import APP_NAME
from .controls import AXES, CONTROLS, MICRO_AXES, NATIVE_AXIS, VIRTUAL_AXES
from .documents import documents_path
from .keys import KEYS

MODES = ("1", "2", "3")
LAYERS = MODES + tuple(mode + "+" for mode in MODES)
MAX_PROFILE_BYTES = 4 * 1024 * 1024
MAX_MACRO_STEPS = 512
MAX_STEP_DELAY = 60_000


def layer_map():
    return {layer: {} for layer in LAYERS}


@dataclass(frozen=True)
class KeyStep:
    delay_ms: int
    key: str
    pressed: bool


@dataclass(frozen=True)
class KeyMacro:
    press: tuple[KeyStep, ...] = ()
    repeat: tuple[KeyStep, ...] = ()
    release: tuple[KeyStep, ...] = ()
    finish_press_on_release: bool = True


@dataclass(frozen=True)
class Binding:
    keys: tuple[str, ...]
    label: str = ""
    macro: KeyMacro | None = None
    wheel: int = 0


@dataclass
class Profile:
    name: str = "Nový profil"
    bindings: dict[str, dict[str, Binding]] = field(default_factory=layer_map)
    names: dict[str, str] = field(default_factory=dict)
    threshold: float = 0.72
    pinkie: bool = True
    automatic: bool = True
    axis_routes: dict[str, dict[str, str]] = field(default_factory=layer_map)
    axis_limits: dict[str, dict[str, tuple[int, int]]] = field(default_factory=layer_map)
    enabled_modes: tuple[str, ...] = MODES
    axis_steps: dict[str, dict[str, int]] = field(default_factory=layer_map)

    def mode_for(self, requested):
        return requested if requested in self.enabled_modes else self.enabled_modes[0]

    @property
    def active_layers(self):
        return tuple(layer for layer in LAYERS if layer[0] in self.enabled_modes
                     and (self.pinkie or not layer.endswith("+")))

    def binding(self, layer, control):
        mapping = self.bindings[layer]
        if control not in mapping and layer.endswith("+"):
            return self.bindings[layer[0]].get(control)
        return mapping.get(control)

    def layer_name(self, layer):
        return self.names.get(layer) or f"Režim {layer[0]}{' + Pinkie' if layer.endswith('+') else ''}"

    def routes_for(self, layer):
        routes = self.axis_routes[layer]
        if layer.endswith("+"):
            routes = self.axis_routes[layer[0]] | routes
        return {source: target for source, target in routes.items() if target}

    def virtual_routes_for(self, layer):
        return {source: target for source, target in self.routes_for(layer).items() if target != NATIVE_AXIS}

    def conflicting_axis_layer(self):
        for layer in self.active_layers:
            targets = self.virtual_routes_for(layer).values()
            if len(targets) != len(set(targets)):
                return layer
        return None

    def uses_micro_axes(self):
        return any(source in self.routes_for(layer) for layer in self.active_layers
                   for source in MICRO_AXES)

    def limits_for(self, layer):
        limits = self.axis_limits[layer]
        return self.axis_limits[layer[0]] | limits if layer.endswith("+") else limits

    def steps_for(self, layer):
        steps = self.axis_steps[layer]
        if layer.endswith("+"):
            steps = self.axis_steps[layer[0]] | steps
        routes = self.routes_for(layer)
        return {axis: rate for axis, rate in steps.items() if rate and axis not in routes}


def read_profile_bytes(path):
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_PROFILE_BYTES + 1)
    if len(data) > MAX_PROFILE_BYTES:
        raise ValueError("Soubor profilu má více než 4 MB.")
    return data


def load_profile(path):
    source = json.loads(read_profile_bytes(path).decode("utf-8-sig"))
    if not isinstance(source, dict) or type(source.get("version")) is not int or source["version"] not in (1, 2, 3, 4):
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
    enabled = source.get("enabledModes", list(MODES))
    if (not isinstance(enabled, list) or not 1 <= len(enabled) <= len(MODES)
            or any(mode not in MODES for mode in enabled) or len(set(enabled)) != len(enabled)):
        raise ValueError("Profil musí mít alespoň jeden platný režim bez opakování.")
    result = Profile(name=name.strip(), names=names, threshold=threshold, pinkie=pinkie, automatic=automatic,
                     enabled_modes=tuple(mode for mode in MODES if mode in enabled))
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
            macro = item.get("macro")
            wheel = item.get("wheel", 0)
            if macro is not None and keys:
                raise ValueError(f"Ovladač {control} má zároveň makro a kombinaci kláves.")
            if type(wheel) is not int or not -128 <= wheel <= 127 or wheel and (keys or macro is not None):
                raise ValueError(f"Neplatné rolování u ovladače {control} v režimu {layer}.")
            result.bindings[layer][control] = Binding(tuple(keys), label,
                                                      decode_macro(macro) if macro is not None else None, wheel)
    load_axis_settings(source, result)
    return result


def decode_macro(macro):
    if not isinstance(macro, dict):
        raise ValueError("Makro musí obsahovat seznamy klávesových událostí.")
    finish = macro.get("finishPressOnRelease", True)
    if type(finish) is not bool:
        raise ValueError("Makro má neplatné nastavení dokončení po uvolnění.")
    rows = []
    for phase in ("press", "repeat", "release"):
        events = macro.get(phase, [])
        if not isinstance(events, list) or len(events) > MAX_MACRO_STEPS:
            raise ValueError("Makro obsahuje příliš mnoho klávesových událostí.")
        steps = []
        for step in events:
            if not isinstance(step, list) or len(step) != 3:
                raise ValueError("Makro obsahuje neplatný krok.")
            delay, key, pressed = step
            if (type(delay) is not int or not 0 <= delay <= MAX_STEP_DELAY
                    or not isinstance(key, str) or key not in KEYS or type(pressed) is not bool):
                raise ValueError("Makro obsahuje neplatný čas, klávesu nebo typ kroku.")
            steps.append(KeyStep(delay, key, pressed))
        rows.append(tuple(steps))
    if not any(rows):
        raise ValueError("Makro musí obsahovat aspoň jednu událost.")
    return KeyMacro(*rows, finish)


def load_axis_settings(source, profile):
    for key in ("axisRoutes", "axisLimits", "axisSteps"):
        rows = source.get(key, {})
        if not isinstance(rows, dict) or set(rows) - set(LAYERS):
            raise ValueError("Nastavení os obsahuje neplatné režimy.")
        for layer, mapping in rows.items():
            if not isinstance(mapping, dict) or set(mapping) - set(AXES):
                raise ValueError(f"Neplatné ovládací osy v režimu {layer}.")
            if key == "axisRoutes":
                if any(target not in ("", NATIVE_AXIS, *VIRTUAL_AXES) for target in mapping.values()):
                    raise ValueError(f"Neplatná virtuální osa v režimu {layer}.")
                profile.axis_routes[layer].update(mapping)
            elif key == "axisLimits":
                for axis, bounds in mapping.items():
                    if (not isinstance(bounds, list) or len(bounds) != 2
                            or any(type(value) is not int for value in bounds) or not 0 < bounds[0] < bounds[1] < 100):
                        raise ValueError(f"Neplatné hranice pásem osy {axis} v režimu {layer}.")
                    profile.axis_limits[layer][axis] = tuple(bounds)
            else:
                if any(type(rate) is not int or not 0 <= rate <= 100 for rate in mapping.values()):
                    raise ValueError(f"Neplatná citlivost směrové osy v režimu {layer}.")
                profile.axis_steps[layer].update(mapping)
    if layer := profile.conflicting_axis_layer():
        raise ValueError(f"V režimu {layer} vede více vstupů na stejnou virtuální osu.")


def encode_binding(binding):
    result = {"keys": binding.keys, "label": binding.label}
    if binding.wheel:
        result["wheel"] = binding.wheel
    if binding.macro:
        result["macro"] = {
            phase: [(step.delay_ms, step.key, step.pressed) for step in getattr(binding.macro, phase)]
            for phase in ("press", "repeat", "release")
        }
        result["macro"]["finishPressOnRelease"] = binding.macro.finish_press_on_release
    return result


def save_profile(profile, path):
    path = Path(path)
    version = 3 if any(NATIVE_AXIS in mapping.values() for mapping in profile.axis_routes.values()) else 2
    data = {"version": version, "name": profile.name, "device": "X52 Pro", "threshold": profile.threshold,
            "pinkie": profile.pinkie, "automatic": profile.automatic, "names": profile.names,
            "axisRoutes": profile.axis_routes, "axisLimits": profile.axis_limits,
            "bindings": {layer: {control: encode_binding(binding)
                                 for control, binding in mapping.items()}
                         for layer, mapping in profile.bindings.items()}}
    if profile.enabled_modes != MODES:
        data.update(version=4, enabledModes=profile.enabled_modes)
    if any(profile.axis_steps.values()):
        data.update(version=4, axisSteps=profile.axis_steps)
    if any(binding.wheel for mapping in profile.bindings.values() for binding in mapping.values()):
        data["version"] = 4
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
    return documents_path() / APP_NAME / "profiles"


def legacy_library_path():
    if sys.platform == "win32":
        directory = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return directory / APP_NAME / "profiles"
    directory = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return directory / "black-adders-profiler" / "profiles"
