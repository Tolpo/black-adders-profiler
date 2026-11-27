"""Import held key bindings from Saitek SST X52 Pro profiles."""

import re
from dataclasses import dataclass, field
from pathlib import Path

from .controls import CONTROLS, DIRECTIONS
from .keys import HID_KEYS
from .profile import Binding, Profile, read_profile_bytes


NAME = re.compile(r'[a-zA-Z0-9_-]+')
VALUE = re.compile(r'''(?:'((?:''|[^'])*)'|"((?:""|[^"])*)"|([^\s\[\]=\'"][^\s\[\]=]*))''')
SPACE = re.compile(r'\s*')
MODE_BUTTONS = {0x0009001C: '1', 0x0009001D: '2', 0x0009001E: '3'}
PINKIE_BUTTON = 0x00090006
HATS = {0x00010039: 'p1', 0x00090014: 'h2', 0x00090018: 'h3'}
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
        if single is not None:
            return single.replace("''", "'"), token.end()
        if double is not None:
            return double.replace('""', '"'), token.end()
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
    if command.name != 'actioncommand' or len(command.children) != 1:
        return DISABLED, 'pokročilý příkaz'
    block = command.children[0]
    if block.name != 'actionblock' or block.value.lower() == 'macro':
        return DISABLED, 'makro'
    if block.value or block.fields or set(command.fields) - {'name'}:
        return DISABLED, 'pokročilý příkaz'
    if not block.children:
        return Binding((), name), ''
    if any(action.fields.get('device', '').lower() == 'mouse' for action in block.children):
        return DISABLED, 'příkaz myši'
    keys = []
    for action in block.children:
        fields = action.fields
        if (action.name != 'action' or action.value or action.children
                or set(fields) - {'device', 'usage', 'page', 'value'}
                or fields.get('device', '').lower() != 'keyboard'
                or _number(fields.get('page', '')) != 7 or _number(fields.get('value', '')) != 1):
            return DISABLED, 'časovaná sekvence nebo pokročilý příkaz'
        key = HID_KEYS.get(_number(fields.get('usage', '')))
        if key is None:
            return DISABLED, 'nepodporovaná klávesa'
        if key in keys or len(keys) >= 8:
            return DISABLED, 'nepodporovaná kombinace kláves'
        keys.append(key)
    return Binding(tuple(keys), name), ''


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


def _assignments(shift, commands, labels, skipped):
    assignments = shift.first('assignments')
    result = {}
    if shift.fields.get('command'):
        skipped.append(f'{shift.fields.get("name", "Režim")} — akce při přepnutí režimu')
    if assignments is None:
        return result

    for entry in assignments.children:
        usage = _number(entry.value)
        mode_name = shift.fields.get('name', 'Režim')
        control_name = labels.get(usage) or entry.fields.get('name') or entry.value or entry.name
        context = f'{mode_name} / {control_name}'
        hat = HATS.get(usage) if entry.name == 'hat' else None
        button = f'b{usage & 0xFFFF}' if entry.name == 'button' and usage >> 16 == 9 else None
        if hat is None and button not in CONTROLS:
            skipped.append(f'{context} — {"nastavení osy" if entry.name == "axis" else "nepodporovaný ovladač"}')
            continue

        # A defined assignment takes precedence over the shift-state fallback.
        controls = ({number: f'{hat}:{direction}' for number, direction in enumerate(DIRECTIONS, 1)}
                    if hat else {1: button})
        role = entry.fields.get('role', '').lower()
        if role in ('fallback', 'fall-back'):
            continue
        result.update(dict.fromkeys(controls.values(), DISABLED))
        latched = entry.fields.get('latched', 'false').lower() not in ('0', 'false')
        if latched:
            skipped.append(f'{context} — západkový režim')
            continue
        if role not in ('', 'bands', 'unprogrammed'):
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
            if band.children or set(band.fields) - {'command'}:
                skipped.append(f'{context} — pokročilé nastavení příkazu')
                continue
            command = commands.get(band.fields['command'].lower())
            binding, reason = _action_binding(command)
            if reason:
                name = command.fields.get('name', '') if command else ''
                suffix = f' ({name})' if name else ''
                skipped.append(f'{context} — {reason}{suffix}')
            result[control] = binding
    return result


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
            shift, bindings = entries[identity]
            path.append(bindings)
            identity = shift.fields.get('fallback', '').lower()
        result = {}
        for bindings in reversed(path):
            result.update(bindings)
        return result

    name = root.value.strip() or Path(path).stem or 'Importovaný profil'
    profile = Profile(name=name[:100], pinkie=any(layer.endswith('+') for layer in layers),
                      automatic=automatic)
    for layer, identity in layers.items():
        shift = entries[identity][0]
        profile.bindings[layer] = expand(identity)
        if shift.fields.get('name'):
            profile.names[layer] = shift.fields['name'][:80]
    for layer in layers:
        if layer.endswith('+'):
            for control in profile.bindings[layer[0]]:
                profile.bindings[layer].setdefault(control, DISABLED)
    return profile, list(dict.fromkeys(skipped))
