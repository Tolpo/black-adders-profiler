"""Import Saitek SST X52 Pro keyboard assignments and axis settings."""

import re
from dataclasses import dataclass, field
from pathlib import Path

from .controls import CONTROLS, DIRECTIONS
from .keys import HID_KEYS
from .profile import MAX_MACRO_STEPS, MAX_STEP_DELAY, Binding, KeyMacro, KeyStep, Profile, read_profile_bytes


NAME = re.compile(r'[a-zA-Z0-9_-]+')
VALUE = re.compile(r'''(?:'((?:\\['\\]|''|\\(?!['\\])|[^'\\])*)'|"((?:\\["\\]|""|\\(?!["\\])|[^"\\])*)"|([^\s\[\]=\'"][^\s\[\]=]*))''')
SPACE = re.compile(r'\s*')
MODE_BUTTONS = {0x0009001C: '1', 0x0009001D: '2', 0x0009001E: '3'}
PINKIE_BUTTON = 0x00090006
HATS = {0x00010039: 'p1', 0x00090014: 'h2', 0x00090018: 'h3'}
AXIS_USAGES = {
    0x00010030: 'X', 0x00010031: 'Y', 0x00010032: 'Z',
    0x00010033: 'Rx', 0x00010034: 'Ry', 0x00010035: 'Rz',
    0x00010036: 'Slider1', 0x00010037: 'Slider2',
    0x00050024: 'MicroX', 0x00050026: 'MicroY',
}
MICRO_OUTPUTS = {'MicroX': 'X', 'MicroY': 'Y'}
DISABLED = Binding(())


@dataclass
class Node:
    name: str
    value: str = ''
    fields: dict[str, str] = field(default_factory=dict)
    children: list['Node'] = field(default_factory=list)

    def select(self, name):
        return [child for child in self.children if child.name == name]

    def first(self, name):
        return next((child for child in self.children if child.name == name), None)


def _parse(text):
    def skip_space(index):
        return SPACE.match(text, index).end()

    def read_value(index):
        token = VALUE.match(text, skip_space(index))
        if token is None:
            raise ValueError('V profilu .pr0 chybí hodnota.')
        single, double, bare = token.groups()
        for value, quote in ((single, "'"), (double, '"')):
            if value is not None:
                escaped = re.escape(quote)
                decoded = re.sub(r'\\([' + escaped + r'\\])|' + escaped * 2,
                                 lambda match: match[1] or quote, value)
                return decoded, token.end()
        return bare, token.end()

    stack = [Node('root')]
    index = skip_space(0)
    while index < len(text):
        if text[index] == ']' and len(stack) > 1:
            stack.pop()
            index = skip_space(index + 1)
            continue
        if text[index] != '[' or len(stack) >= 64:
            raise ValueError('Profil .pr0 má neplatnou strukturu závorek.')
        token = NAME.match(text, skip_space(index + 1))
        if token is None:
            raise ValueError('V profilu .pr0 chybí název položky.')
        node = Node(token.group().lower())
        index = skip_space(token.end())
        if index < len(text) and text[index] == '=':
            node.value, index = read_value(index + 1)
            index = skip_space(index)
        while index < len(text) and text[index] not in '[]':
            token = NAME.match(text, index)
            if token is None:
                raise ValueError('Profil .pr0 obsahuje neplatný název vlastnosti.')
            name = token.group().lower()
            index = skip_space(token.end())
            if index >= len(text) or text[index] != '=' or name in node.fields:
                raise ValueError('Profil .pr0 obsahuje neplatnou vlastnost.')
            node.fields[name], index = read_value(index + 1)
            index = skip_space(index)
        stack[-1].children.append(node)
        stack.append(node)

    if len(stack) != 1 or len(stack[0].children) != 1 or stack[0].children[0].name != 'profile':
        raise ValueError('Soubor neobsahuje platný profil .pr0.')
    return stack[0].children[0]


def _number(text):
    try:
        return int(text, 16) if text.lower().startswith('0x') else int(text)
    except ValueError:
        return -1


def _action_binding(command):
    if command is None:
        return DISABLED, 'chybějící definice příkazu'
    name = command.fields.get('name', '')[:120]
    if command.name != 'actioncommand' or set(command.fields) - {'name'}:
        return DISABLED, 'nepodporovaný příkaz'

    sequences = {}
    macro_rows = set()
    wheel = 0
    for block in command.children:
        phase = block.fields.get('type', 'press').lower()
        mode = block.value.lower()
        if (block.name != 'actionblock' or set(block.fields) - {'type'} or mode not in ('', 'macro')
                or phase not in ('press', 'repeat', 'release') or phase in sequences):
            return DISABLED, 'nepodporovaný blok příkazu'
        detents = _wheel_detents(block) if phase == 'press' else 0
        if detents:
            wheel, steps = detents, ()
        else:
            steps, reason = _keyboard_steps(block)
            if reason:
                return DISABLED, reason
        sequences[phase] = steps
        if mode == 'macro':
            macro_rows.add(phase)

    press = sequences.get('press', ())
    repeat = sequences.get('repeat', ())
    release = sequences.get('release', ())
    if wheel:
        if repeat or release:
            return DISABLED, 'příkaz myši s opakováním nebo uvolněním'
        return Binding((), name, wheel=wheel), ''
    if not (press or repeat or release):
        return Binding((), name), ''
    keys = tuple(step.key for step in press)
    if (not repeat and not release and 'press' not in macro_rows and len(keys) <= 8
            and len(set(keys)) == len(keys) and all(step.pressed and not step.delay_ms for step in press)):
        return Binding(keys, name), ''
    macro = KeyMacro(press, repeat, release, finish_press_on_release='press' in macro_rows)
    return Binding((), name, macro), ''


def _wheel_detents(block):
    if len(block.children) != 1:
        return 0
    action = block.children[0]
    fields = action.fields
    if (action.name != 'action' or action.value or action.children
            or set(fields) - {'device', 'usage', 'page', 'value', 'time'}
            or fields.get('device', '').lower() != 'mouse'
            or _number(fields.get('usage', '')) != 0x38 or _number(fields.get('page', '')) != 1
            or _number(fields.get('time', '0')) != 0):
        return 0
    value = _number(fields.get('value', ''))
    return value - 256 if 128 <= value <= 255 else value if 1 <= value < 128 else 0


def _keyboard_steps(block):
    if len(block.children) > MAX_MACRO_STEPS:
        return (), 'příliš dlouhá klávesová sekvence'

    steps = []
    for action in block.children:
        fields = action.fields
        device = fields.get('device', '').lower()
        if device == 'mouse':
            return (), 'příkaz myši'
        if (action.name != 'action' or action.value or action.children
                or set(fields) - {'device', 'usage', 'page', 'value', 'time'}
                or device != 'keyboard' or _number(fields.get('page', '')) != 7):
            return (), 'nepodporovaná akce příkazu'
        key = HID_KEYS.get(_number(fields.get('usage', '')))
        if key is None:
            return (), 'nepodporovaná klávesa'
        value = _number(fields.get('value', '0'))
        delay = _number(fields.get('time', '0'))
        if value not in (0, 1) or not 0 <= delay <= MAX_STEP_DELAY:
            return (), 'neplatná hodnota nebo časování klávesy'
        steps.append(KeyStep(delay, key, bool(value)))
    return tuple(steps), ''


def _layers(shift):
    selector = shift.first('selectionset')
    if selector is None or not selector.children:
        return ()
    layers = []
    for combo in selector.children:
        if (combo.name != 'buttoncombo' or combo.fields or combo.value
                or not all(button.name == 'buttonhid' and not button.fields and not button.children
                           for button in combo.children)):
            return None
        usages = {_number(button.value) for button in combo.children}
        selected = set(MODE_BUTTONS) & usages
        if len(selected) != 1 or usages - set(MODE_BUTTONS) - {PINKIE_BUTTON}:
            return None
        mode = MODE_BUTTONS[selected.pop()]
        layers.append(mode + ('+' if PINKIE_BUTTON in usages else ''))
    return tuple(dict.fromkeys(layers))


def _band_binding(band, commands, context, skipped):
    if band.children or set(band.fields) - {'command'}:
        skipped.append(f'{context} — pokročilé nastavení příkazu')
        return DISABLED
    return _command_binding(band.fields['command'], commands, context, skipped)


def _command_binding(identity, commands, context, skipped):
    command = commands.get(identity.lower())
    binding, reason = _action_binding(command)
    if reason:
        name = command.fields.get('name', '') if command else ''
        suffix = f' ({name})' if name else ''
        skipped.append(f'{context} — {reason}{suffix}')
    return binding


def _axis_assignment(entry, axis, role, commands, context, skipped, bindings, routes, limits, steps):
    if axis is None:
        skipped.append(f'{context} — nepodporovaná osa')
        return

    low_control, high_control = f'a{axis}−', f'a{axis}+'
    bindings[low_control] = bindings[high_control] = DISABLED
    routes[axis] = ''
    limits.pop(axis, None)
    steps.pop(axis, None)
    if role == 'unprogrammed':
        return
    if axis in MICRO_OUTPUTS and (role in ('directional', 'mouse', 'mouse-x', 'mouse-y')
                                  or not role and any(entry.first(name) for name in ('mouse-x', 'mouse-y'))):
        routes[axis] = MICRO_OUTPUTS[axis]
        return

    relative = entry.first('directional')
    if relative is not None and role in ('', 'directional'):
        sensitivity = _number(relative.value)
        if (not 1 <= sensitivity <= 100 or relative.children or len(entry.children) != 1
                or not relative.fields or set(relative.fields) - {'increment', 'decrement'}):
            skipped.append(f'{context} — nepodporované směrové nastavení osy')
            return
        steps[axis] = sensitivity
        for control, direction in ((low_control, 'decrement'), (high_control, 'increment')):
            if identity := relative.fields.get(direction):
                bindings[control] = _command_binding(identity, commands, context, skipped)
        return

    bands = entry.first('bands')
    if role not in ('', 'bands') or bands is None:
        if role or entry.children or entry.fields.get('command'):
            skipped.append(f'{context} — nepodporované nastavení osy')
        return

    boundaries = [_number(band.value) for band in bands.children]
    if len(boundaries) != 3 or any(band.name != 'band' for band in bands.children):
        skipped.append(f'{context} — nepodporované členění pásma osy')
        return
    low, high, end = boundaries
    low_band, middle_band, high_band = bands.children
    if not 0 < low < high < end == 100 or middle_band.fields or middle_band.children:
        skipped.append(f'{context} — nepodporované členění pásma osy')
        return
    limits[axis] = (low, high)
    for control, band in ((low_control, low_band), (high_control, high_band)):
        if band.fields.get('command'):
            bindings[control] = _band_binding(band, commands, context, skipped)


def _assignments(shift, commands, labels, skipped):
    result, routes, limits, steps = {}, {}, {}, {}
    assignments = shift.first('assignments')
    mode_name = shift.fields.get('name', 'Režim')
    if shift.fields.get('command'):
        skipped.append(f'{mode_name} — akce při přepnutí režimu')
    if assignments is None:
        return result, routes, limits, steps

    for entry in assignments.children:
        usage = _number(entry.value)
        control_name = labels.get(usage) or entry.fields.get('name') or entry.value or entry.name
        context = f'{mode_name} / {control_name}'
        role = entry.fields.get('role', '').lower()
        if role in ('fallback', 'fall-back'):
            continue
        if entry.name == 'axis':
            axis = AXIS_USAGES.get(usage)
            if axis in MICRO_OUTPUTS:
                context = f'{mode_name} / Microstick {MICRO_OUTPUTS[axis]}'
            _axis_assignment(entry, axis, role, commands, context, skipped, result, routes, limits, steps)
            continue

        hat = HATS.get(usage) if entry.name == 'hat' else None
        button = f'b{usage & 0xFFFF}' if entry.name == 'button' and usage >> 16 == 9 else None
        if hat is None and button not in CONTROLS:
            skipped.append(f'{context} — nepodporovaný ovladač')
            continue

        # A defined assignment takes precedence over the shift-state fallback.
        controls = ({number: f'{hat}:{direction}' for number, direction in enumerate(DIRECTIONS, 1)}
                    if hat else {1: button})
        result.update(dict.fromkeys(controls.values(), DISABLED))
        if role == 'unprogrammed':
            continue
        latched = entry.fields.get('latched', 'false').lower() not in ('0', 'false')
        if latched:
            skipped.append(f'{context} — západkový režim')
            continue
        if role not in ('', 'bands'):
            skipped.append(f'{context} — nepodporovaný režim ovladače {role}')
            continue

        bands = entry.first('bands')
        if bands is None:
            if entry.children or entry.fields.get('command'):
                skipped.append(f'{context} — nepodporované přiřazení')
            continue
        for band in bands.children:
            if band.name != 'band' or not band.fields.get('command'):
                continue
            control = controls.get(_number(band.value))
            if control is None:
                skipped.append(f'{context} — příkaz pro nepodporovanou polohu {band.value or "0"}')
                continue
            result[control] = _band_binding(band, commands, context, skipped)
    return result, routes, limits, steps


def import_pr0(path):
    """Return the editable Black Adders profile and a list of skipped items."""
    data = read_profile_bytes(path)
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        text = data.decode('utf-16')
    elif b'\0' in data[:32]:
        text = data.decode('utf-16-le')
    else:
        text = data.decode('utf-8-sig')
    root = _parse(text.rstrip('\0\r\n \t'))

    controllers = root.first('controllers')
    candidates = controllers.select('controller') if controllers else []
    matches = [controller for controller in candidates
               if any('x52pro' in ''.join(member.fields.get(field, '').lower().split())
                      for member in controller.select('member') for field in ('name', 'shortname'))]
    if len(matches) != 1:
        raise ValueError('Profil .pr0 musí obsahovat právě jeden ovladač X52 Pro.')
    controller = matches[0]
    shifts = controller.first('shifts')
    if shifts is None:
        raise ValueError('Profil .pr0 neobsahuje režimy X52 Pro.')
    command_list = root.first('commands')
    commands = {node.value.lower(): node for node in command_list.children if node.value} if command_list else {}
    control_list = controller.first('controls')
    labels = {_number(node.value): node.fields.get('name', '') for node in control_list.children if node.value
              } if control_list else {}
    skipped = ['Přiřazení ostatních ovladačů'] if len(candidates) > 1 else []

    entries = {}
    layers = {}
    default_shift = None
    for shift in shifts.select('shift'):
        identity = shift.value.lower()
        if not identity or identity in entries:
            raise ValueError('Profil .pr0 obsahuje chybějící nebo duplicitní identifikátor režimu.')
        layer_names = _layers(shift)
        entries[identity] = (shift, _assignments(shift, commands, labels, skipped))
        if layer_names is None or (not layer_names and default_shift is not None):
            skipped.append(f'{shift.fields.get("name", "Režim")} — nepodporovaná kombinace voliče')
        elif not layer_names:
            default_shift = identity
        else:
            for layer in layer_names:
                if layer in layers:
                    skipped.append(f'{shift.fields.get("name", "Režim")} — duplicitní volič režimu {layer}')
                else:
                    layers[layer] = identity

    automatic = bool(layers)
    if default_shift is not None:
        for layer in ('1', '2', '3'):
            layers.setdefault(layer, default_shift)
    if not layers:
        raise ValueError('Profil .pr0 neobsahuje použitelný režim X52 Pro.')

    def expand(identity):
        path = []
        seen = set()
        while identity:
            if identity in seen or identity not in entries:
                raise ValueError('Profil .pr0 obsahuje cyklus nebo chybějící odkaz mezi režimy.')
            seen.add(identity)
            shift, assignments = entries[identity]
            path.append(assignments)
            identity = shift.fields.get('fallback', '').lower()
        result, effective_routes, effective_limits, effective_steps = {}, {}, {}, {}
        for bindings, routes, limits, steps in reversed(path):
            result.update(bindings)
            effective_routes.update(routes)
            for axis in routes:
                effective_limits.pop(axis, None)
                effective_steps.pop(axis, None)
            effective_limits.update(limits)
            effective_steps.update(steps)
        return result, effective_routes, effective_limits, effective_steps

    name = root.value.strip() or Path(path).stem or 'Importovaný profil'
    enabled_modes = tuple(mode for mode in MODE_BUTTONS.values() if mode in layers or f'{mode}+' in layers)
    profile = Profile(name=name[:100], pinkie=any(layer.endswith('+') for layer in layers),
                      automatic=automatic, enabled_modes=enabled_modes)
    for layer, identity in layers.items():
        shift = entries[identity][0]
        bindings, routes, limits, steps = expand(identity)
        profile.bindings[layer] = bindings
        profile.axis_routes[layer] = routes
        profile.axis_limits[layer] = limits
        profile.axis_steps[layer] = steps
        if shift.fields.get('name'):
            profile.names[layer] = shift.fields['name'][:80]
    for layer in layers:
        if layer.endswith('+'):
            for control in profile.bindings[layer[0]]:
                profile.bindings[layer].setdefault(control, DISABLED)
            for axis in profile.axis_routes[layer[0]]:
                profile.axis_routes[layer].setdefault(axis, '')
            for axis in profile.axis_steps[layer[0]]:
                profile.axis_steps[layer].setdefault(axis, 0)
    return profile, list(dict.fromkeys(skipped))
