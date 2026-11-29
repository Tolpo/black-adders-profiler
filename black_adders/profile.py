import errno
from itertools import count
import json
import os
import re
import shutil
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import APP_NAME
from .controls import AXES, CONTROLS, MICRO_AXES, NATIVE_AXIS, VIRTUAL_AXES
from .documents import documents_path
from .i18n import tr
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
    name: str = field(default_factory=lambda: tr("Nový profil", "New profile"))
    bindings: dict[str, dict[str, Binding]] = field(default_factory=layer_map)
    names: dict[str, str] = field(default_factory=dict)
    threshold: float = 0.72
    pinkie: bool = True
    automatic: bool = True
    axis_routes: dict[str, dict[str, str]] = field(default_factory=layer_map)
    axis_limits: dict[str, dict[str, tuple[int, int]]] = field(default_factory=layer_map)
    enabled_modes: tuple[str, ...] = MODES
    axis_steps: dict[str, dict[str, int]] = field(default_factory=layer_map)
    virtual_buttons: tuple[int, ...] = ()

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
        mode = tr("Režim", "Mode")
        return self.names.get(layer) or f"{mode} {layer[0]}{' + Pinkie' if layer.endswith('+') else ''}"

    def routes_for(self, layer):
        routes = self.axis_routes[layer]
        if layer.endswith("+"):
            routes = self.axis_routes[layer[0]] | routes
        return {source: target for source, target in routes.items() if target}

    def virtual_routes_for(self, layer):
        return {source: target for source, target in self.routes_for(layer).items() if target != NATIVE_AXIS}

    def with_axis_routes(self, layer, routes, *, all_layers=False):
        if all_layers:
            if layer.endswith("+"):
                routes = self.axis_routes[layer[0]] | routes
            routes = {source: target for source, target in routes.items() if target}
            layers = {active: {} if active.endswith("+") else routes.copy() for active in self.active_layers}
        else:
            layers = {layer: routes}
        return replace(self, axis_routes=self.axis_routes | layers)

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
        raise ValueError(tr("Soubor profilu má více než 4 MB.", "The profile file exceeds 4 MB."))
    return data


def load_profile(path):
    source = json.loads(read_profile_bytes(path).decode("utf-8-sig"))
    if not isinstance(source, dict) or type(source.get("version")) is not int or source["version"] not in (1, 2, 3, 4, 5):
        raise ValueError(tr("Tento formát nebo verze profilu není podporovaná.",
                            "This profile format or version is unsupported."))
    name = source.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise ValueError(tr("Profil musí mít název o délce 1 až 100 znaků.",
                            "The profile name must be between 1 and 100 characters."))
    threshold = source.get("threshold", 0.72)
    pinkie = source.get("pinkie", True)
    automatic = source.get("automatic", True)
    if (type(threshold) not in (int, float) or not 0.2 <= threshold <= 0.95
            or type(pinkie) is not bool or type(automatic) is not bool):
        raise ValueError(tr("Profil obsahuje neplatné nastavení os nebo režimu.",
                            "The profile contains invalid axis or mode settings."))
    mappings = source.get("bindings", {})
    names = source.get("names", {})
    if not isinstance(mappings, dict) or not isinstance(names, dict) or set(mappings) - set(LAYERS) or set(names) - set(LAYERS):
        raise ValueError(tr("Profil obsahuje neplatné režimy.", "The profile contains invalid modes."))
    if any(not isinstance(value, str) or len(value) > 80 for value in names.values()):
        raise ValueError(tr("Názvy režimů musí být text o délce nejvýše 80 znaků.",
                            "Mode names must be text of up to 80 characters."))
    enabled = source.get("enabledModes", list(MODES))
    if (not isinstance(enabled, list) or not 1 <= len(enabled) <= len(MODES)
            or any(mode not in MODES for mode in enabled) or len(set(enabled)) != len(enabled)):
        raise ValueError(tr("Profil musí mít alespoň jeden platný režim bez opakování.",
                            "The profile must have at least one valid mode and no duplicates."))
    buttons = source.get("virtualButtons", [])
    if not isinstance(buttons, list) or any(type(button) is not int or not 1 <= button <= 39 for button in buttons):
        raise ValueError(tr("Virtuální tlačítka musí být v rozsahu B01 až B39.",
                            "Virtual buttons must be numbered from B01 to B39."))
    result = Profile(name=name.strip(), names=names, threshold=threshold, pinkie=pinkie, automatic=automatic,
                     enabled_modes=tuple(mode for mode in MODES if mode in enabled),
                     virtual_buttons=tuple(sorted(set(buttons))))
    for layer, mapping in mappings.items():
        if not isinstance(mapping, dict):
            raise ValueError(tr(f"Neplatný seznam přiřazení v režimu {layer}.",
                                f"Invalid list of bindings in mode {layer}."))
        for control, item in mapping.items():
            if control not in CONTROLS or not isinstance(item, dict):
                raise ValueError(tr(f"Neplatný ovladač {control} v režimu {layer}.",
                                    f"Invalid control {control} in mode {layer}."))
            keys = item.get("keys")
            label = item.get("label", "")
            if (not isinstance(keys, list) or len(keys) > 8
                    or any(not isinstance(key, str) or key not in KEYS for key in keys)
                    or len(set(keys)) != len(keys) or not isinstance(label, str) or len(label) > 120):
                raise ValueError(tr(f"Neplatná klávesová kombinace u ovladače {control}.",
                                    f"Invalid keyboard shortcut for control {control}."))
            macro = item.get("macro")
            wheel = item.get("wheel", 0)
            if macro is not None and keys:
                raise ValueError(tr(f"Ovladač {control} má zároveň makro a kombinaci kláves.",
                                    f"Control {control} has both a macro and a keyboard shortcut."))
            if type(wheel) is not int or not -128 <= wheel <= 127 or wheel and (keys or macro is not None):
                raise ValueError(tr(f"Neplatné rolování u ovladače {control} v režimu {layer}.",
                                    f"Invalid scrolling for control {control} in mode {layer}."))
            result.bindings[layer][control] = Binding(tuple(keys), label,
                                                      decode_macro(macro) if macro is not None else None, wheel)
    load_axis_settings(source, result)
    return result


def decode_macro(macro):
    if not isinstance(macro, dict):
        raise ValueError(tr("Makro musí obsahovat seznamy klávesových událostí.",
                            "A macro must contain lists of key events."))
    finish = macro.get("finishPressOnRelease", True)
    if type(finish) is not bool:
        raise ValueError(tr("Makro má neplatné nastavení dokončení po uvolnění.",
                            "The macro's finish-on-release setting is invalid."))
    rows = []
    for phase in ("press", "repeat", "release"):
        events = macro.get(phase, [])
        if not isinstance(events, list) or len(events) > MAX_MACRO_STEPS:
            raise ValueError(tr("Makro obsahuje příliš mnoho klávesových událostí.",
                                "The macro contains too many key events."))
        steps = []
        for step in events:
            if not isinstance(step, list) or len(step) != 3:
                raise ValueError(tr("Makro obsahuje neplatný krok.", "The macro contains an invalid step."))
            delay, key, pressed = step
            if (type(delay) is not int or not 0 <= delay <= MAX_STEP_DELAY
                    or not isinstance(key, str) or key not in KEYS or type(pressed) is not bool):
                raise ValueError(tr("Makro obsahuje neplatný čas, klávesu nebo typ kroku.",
                                    "The macro contains an invalid delay, key or event type."))
            steps.append(KeyStep(delay, key, pressed))
        rows.append(tuple(steps))
    if not any(rows):
        raise ValueError(tr("Makro musí obsahovat aspoň jednu událost.", "A macro must contain at least one event."))
    return KeyMacro(*rows, finish)


def load_axis_settings(source, profile):
    for key in ("axisRoutes", "axisLimits", "axisSteps"):
        rows = source.get(key, {})
        if not isinstance(rows, dict) or set(rows) - set(LAYERS):
            raise ValueError(tr("Nastavení os obsahuje neplatné režimy.", "The axis settings contain invalid modes."))
        for layer, mapping in rows.items():
            if not isinstance(mapping, dict) or set(mapping) - set(AXES):
                raise ValueError(tr(f"Neplatné ovládací osy v režimu {layer}.",
                                    f"Invalid input axes in mode {layer}."))
            if key == "axisRoutes":
                if any(target not in ("", NATIVE_AXIS, *VIRTUAL_AXES) for target in mapping.values()):
                    raise ValueError(tr(f"Neplatná virtuální osa v režimu {layer}.",
                                        f"Invalid virtual axis in mode {layer}."))
                profile.axis_routes[layer].update(mapping)
            elif key == "axisLimits":
                for axis, bounds in mapping.items():
                    if (not isinstance(bounds, list) or len(bounds) != 2
                            or any(type(value) is not int for value in bounds) or not 0 < bounds[0] < bounds[1] < 100):
                        raise ValueError(tr(f"Neplatné hranice pásem osy {axis} v režimu {layer}.",
                                            f"Invalid band limits for axis {axis} in mode {layer}."))
                    profile.axis_limits[layer][axis] = tuple(bounds)
            else:
                if any(type(rate) is not int or not 0 <= rate <= 100 for rate in mapping.values()):
                    raise ValueError(tr(f"Neplatná citlivost směrové osy v režimu {layer}.",
                                        f"Invalid directional axis sensitivity in mode {layer}."))
                profile.axis_steps[layer].update(mapping)
    if layer := profile.conflicting_axis_layer():
        raise ValueError(tr(f"V režimu {layer} vede více vstupů na stejnou virtuální osu.",
                            f"In mode {layer}, multiple inputs are assigned to the same virtual axis."))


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


def save_profile(profile, path, *, replace_existing=True):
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
    if profile.virtual_buttons:
        data.update(version=5, virtualButtons=profile.virtual_buttons)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                         dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        if replace_existing:
            os.replace(temporary, path)
        else:
            publish_new_profile(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def publish_new_profile(temporary, target):
    """Publish a completed file without replacing another profile."""
    if os.name == "nt":
        temporary.rename(target)
        return
    try:
        os.link(temporary, target)
    except OSError as error:
        if error.errno not in (errno.ENOSYS, errno.ENOTSUP, errno.EPERM):
            raise
        # Some redirected profile folders cannot create hard links.
        with temporary.open("rb") as source:
            stream = target.open("xb")
            try:
                with stream:
                    shutil.copyfileobj(source, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
            except BaseException:
                target.unlink(missing_ok=True)
                raise


_UNSAFE_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\ud800-\udfff]')
_DOS_NAME = re.compile(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]", re.IGNORECASE)


def profile_filename(name, extension=".json"):
    """Return a portable filename while leaving the profile's display name intact."""
    stem = _UNSAFE_FILENAME.sub("_", unicodedata.normalize("NFC", name)).strip(" .")
    if _DOS_NAME.fullmatch(stem.partition(".")[0].rstrip()):
        stem = "_" + stem
    # Leave room for the extension and a duplicate number within 255 UTF-8 bytes.
    stem = stem.encode("utf-8")[:230].decode("utf-8", errors="ignore").rstrip(" .")
    return f"{stem or 'Profile'}{extension}"


def available_profile_paths(directory, filename, previous=None):
    """Yield unused names, starting with the name without a numeric suffix."""
    directory.mkdir(parents=True, exist_ok=True)
    extension = Path(filename).suffix
    stem = filename.removesuffix(extension)
    occupied = {unicodedata.normalize("NFC", path.name).casefold() for path in directory.iterdir()
                if previous is None or path.name != previous.name}
    for index in count(1):
        path = directory / (filename if index == 1 else f"{stem} ({index}){extension}")
        if path.name.casefold() not in occupied:
            yield path


def save_named_profile(profile, directory, previous=None, previous_name=None):
    """Save to an available name and return the new path without removing the old file."""
    directory.mkdir(parents=True, exist_ok=True)
    if previous is not None and previous.parent.absolute() != directory.absolute():
        raise ValueError(tr("Původní profil je mimo knihovnu.", "The original profile is outside the library."))
    filename = profile_filename(profile.name)
    stem = filename.removesuffix(".json")
    if (previous is not None and previous_name == profile.name
            and re.fullmatch(rf"{re.escape(stem)}(?: \([0-9]+\))?\.json", previous.name)):
        save_profile(profile, previous)
        return previous

    for path in available_profile_paths(directory, filename, previous):
        try:
            save_profile(profile, path, replace_existing=path == previous)
        except FileExistsError:
            continue
        return path


def library_path():
    return documents_path() / APP_NAME / "profiles"


def legacy_library_path():
    if sys.platform == "win32":
        directory = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return directory / APP_NAME / "profiles"
    directory = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return directory / "black-adders-profiler" / "profiles"
