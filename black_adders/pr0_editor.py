"""Edit a Logitech SST profile while retaining its original document."""

from collections import defaultdict
from copy import deepcopy
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .controls import DIRECTIONS, NATIVE_AXIS
from .i18n import tr
from .keys import HID_KEYS
from .legacy import (AXIS_USAGES, HATS, MODE_BUTTONS, PINKIE_BUTTON, _decode_pr0, _index_shifts, _number, _parse,
                     _profile_from_tree, _x52_controller)
from .profile import LAYERS, MAX_PROFILE_BYTES, KeyStep, Profile, publish_new_profile, read_profile_bytes


# Preserve the preferred (US) HID usage for key names that have aliases.
_KEY_USAGES = {key: usage for usage, key in reversed(tuple(HID_KEYS.items()))}
_HAT_USAGES = {name: usage for usage, name in HATS.items()}
_AXIS_USAGES = {name: usage for usage, name in AXIS_USAGES.items()}
# These identify the X52 Pro controller definition and its member in Logitech SST.
_X52_CONTROLLER = '1f732691-3bc6-41ec-a977-c5bf0b03a3dc'
_X52_MEMBER = '75bb6cc8-fb40-4be1-bf2b-4b10397a98a8'
_BUTTON_NAMES = ('Trigger', 'Launch', 'Fire A', 'Fire B', 'Fire C', 'Pinkie', 'Fire D', 'Fire E',
                 *(f'Toggle {number}' for number in range(1, 7)), 'Second Trigger', 'Mouse Fire',
                 'Wheel Scroll Up', 'Wheel Scroll Down', 'Wheel Button')
_BUTTON_USAGES = frozenset((0x0009001F, *range(0x00090001, 0x00090001 + len(_BUTTON_NAMES))))
_AXIS_NAMES = {'X': 'X Axis', 'Y': 'Y Axis', 'Z': 'Throttle', 'Rx': 'Rotary 2', 'Ry': 'Rotary 1', 'Rz': 'Twist',
               'Slider1': 'Precision Slide', 'MicroX': 'Mouse X Axis', 'MicroY': 'Mouse Y Axis'}


def _quote(value):
    return "'" + value.replace('\\', '\\\\').replace("'", "\\'") + "'"


def _new_document_bytes(profile, assignments, commands):
    lines = [f'[profile={_quote(profile.name)} version=0x00000005', '  [controllers',
             f"    [controller={_X52_CONTROLLER} group='Flight Control System'",
             f'      [member={_X52_MEMBER} name=X52Pro shortname=X52Pro]', '      [controls']
    lines.extend(f'        [button=0x{0x00090000 | number:08X} name={_quote(name)}]'
                 for number, name in enumerate(_BUTTON_NAMES, 1))
    lines.extend(("        [button=0x0009001F name='Clutch Button']", '        [slider name=Mode'))
    lines.extend(f"          [button=0x{usage:08X} name='Mode {mode}' latchable=false]"
                 for usage, mode in MODE_BUTTONS.items())
    lines.append('        ]')
    lines.extend(f'        [hat=0x{usage:08X} name={_quote(name)} way=5]'
                 for usage, name in zip(HATS, ('POV 1', 'POV 2', 'Throttle Hat')))
    lines.extend(f'        [axis=0x{_AXIS_USAGES[axis]:08X} name={_quote(name)}]' for axis, name in _AXIS_NAMES.items())
    lines.extend(('      ]', '      [shifts'))

    bases = {mode: uuid4() for mode in profile.enabled_modes}
    for shifted in (False, True) if profile.pinkie else (False,):
        for usage, mode in MODE_BUTTONS.items():
            if mode not in bases:
                continue
            identity = uuid4() if shifted else bases[mode]
            fallback = f' fallback={bases[mode]}' if shifted else ''
            layer = mode + ('+' if shifted else '')
            name = _quote(profile.layer_name(layer))
            pinkie = f' [buttonhid=0x{PINKIE_BUTTON:08X}]' if shifted else ''
            lines.extend((f'        [shift={identity}{fallback} name={name}',
                          f'          [selectionset [buttoncombo [buttonhid=0x{usage:08X}]{pinkie}]]',
                          '          [assignments'))
            lines.extend('            ' + assignment for assignment in assignments.get(layer, ()))
            lines.append('          ]]')

    lines.extend(('      ]', '    ]', '  ]', '  [commands'))
    lines.extend('    ' + command for command in commands)
    lines.extend(('  ]', ']', ''))
    return b'\xff\xfe' + '\r\n'.join(lines).encode('utf-16-le')


def _control_address(control):
    if control.startswith('b') and control[1:].isdigit() and 1 <= int(control[1:]) <= 39:
        return 'button', 0x00090000 | int(control[1:]), 1
    hat, separator, direction = control.partition(':')
    if separator and hat in _HAT_USAGES and direction in DIRECTIONS:
        return 'hat', _HAT_USAGES[hat], DIRECTIONS.index(direction) + 1
    if control.startswith('a') and control[1:-1] in _AXIS_USAGES and control[-1:] in ('−', '+'):
        axis = control[1:-1]
        return 'axis', _AXIS_USAGES[axis], -1 if control[-1] == '−' else 1
    raise ValueError(tr(f'Tento výstup nelze zapsat do profilu .pr0: {control}.',
                        f'This output cannot be saved in a .pr0 profile: {control}.'))


def _action(step):
    try:
        usage = _KEY_USAGES[step.key]
    except KeyError as error:
        raise ValueError(tr(f'Klávesa {step.key} nemá kód pro Logitech SST.',
                            f'Key {step.key} has no Logitech SST code.')) from error
    delay = f' time=0x{step.delay_ms:08X}' if step.delay_ms else ''
    down = ' value=0x00000001' if step.pressed else ''
    return f'[action device=keyboard{delay} usage=0x{usage:08X} page=0x00000007{down}]'


def _command(identity, binding):
    if binding.macro is not None:
        macro = binding.macro
        phases = tuple(' '.join(map(_action, steps)) for steps in (macro.press, macro.repeat, macro.release))
        press_mode = '=macro' if macro.finish_press_on_release else ''
    elif binding.wheel:
        scroll = f'[action device=mouse usage=0x00000038 page=0x00000001 value=0x{binding.wheel & 0xFF:08X}]'
        phases, press_mode = (scroll, '', ''), ''
    else:
        keys = ' '.join(_action(KeyStep(0, key, True)) for key in binding.keys)
        phases, press_mode = (keys, '', ''), '' if binding.keys else '=macro'

    def block(header, actions):
        return f'[{header} {actions}]' if actions else f'[{header}]'

    press, repeat, release = phases
    return ' '.join((
        f'[actioncommand={identity} name={_quote(binding.label)}',
        block(f'actionblock{press_mode}', press),
        block('actionblock type=repeat', repeat),
        block('actionblock=macro type=release', release) + ']',
    ))


def _programmed(binding):
    return binding is not None and bool(binding.keys or binding.wheel or binding.macro)


class _NativeConversion:
    def __init__(self, profile):
        self.profile = profile
        self.notes = []
        self.commands = []

    def convert(self):
        profile = self.profile
        if not profile.automatic:
            self.notes.append(tr('Ruční volbu režimu nahradí fyzický volič na X52 Pro.',
                                 'The X52 Pro selector replaces manual mode selection.'))
        omitted = ', '.join(mode for mode in MODE_BUTTONS.values() if mode not in profile.enabled_modes)
        if omitted:
            self.notes.append(tr(f'Polohy voliče {omitted} zůstanou bez vlastní vrstvy. Záložní režim Black Adders se do SST nepřenáší.',
                                 f'Selector positions {omitted} have no layer. The Black Adders mode fallback is not carried into SST.'))
        if profile.virtual_buttons:
            buttons = ', '.join(f'B{button:02d}' for button in profile.virtual_buttons)
            self.notes.append(tr(f'Virtuální tlačítka {buttons} SST nepřevádí. Ve hře lze přiřadit fyzické vstupy.',
                                 f'SST cannot reproduce virtual buttons {buttons}. The game can use physical inputs.'))

        groups = {layer: self.groups_for(layer) for layer in profile.active_layers}
        for layer in LAYERS:
            if layer not in groups and (any(map(_programmed, profile.bindings[layer].values()))
                                        or any(profile.axis_routes[layer].values())):
                self.notes.append(tr(f'Neaktivní vrstva {layer} má přiřazení uložená v původním JSON.',
                                     f'Inactive layer {layer} has assignments in the original JSON.'))

        assignments = {}
        for layer, settings in groups.items():
            parent = groups[layer[0]] if layer.endswith('+') else {}
            assignments[layer] = rows = []
            for key in sorted(settings.keys() | parent.keys()):
                setting = settings.get(key)
                if setting != parent.get(key):
                    rows.append(self.render_assignment(key, setting))
        return _new_document_bytes(profile, assignments, self.commands)

    def groups_for(self, layer):
        profile = self.profile
        local = profile.bindings[layer]
        inherited = profile.bindings[layer[0]] if layer.endswith('+') else {}
        routes = profile.routes_for(layer)
        for axis, target in profile.axis_routes[layer].items():
            if target and target != NATIVE_AXIS:
                self.notes.append(tr(f'Režim {layer}: virtuální osu {axis} → {target} nahradí fyzický vstup {axis}.',
                                     f'Mode {layer}: physical input {axis} replaces virtual axis {axis} → {target}.'))

        positions = defaultdict(dict)
        for control in sorted(local.keys() | inherited.keys()):
            binding = profile.binding(layer, control)
            if not _programmed(binding):
                if control not in local or not _programmed(inherited.get(control)):
                    if binding is not None and binding.label and control in local:
                        self.notes.append(tr(f'Režim {layer}: popis nepřiřazeného vstupu {control} zůstává v JSON.',
                                             f'Mode {layer}: the label of unassigned input {control} remains in JSON.'))
                    continue
            try:
                kind, usage, position = _control_address(control)
            except ValueError:
                self.unsupported_control(layer, control)
                continue
            reserved = (kind == 'button' and (usage in MODE_BUTTONS or (profile.pinkie and usage == PINKIE_BUTTON)))
            if reserved or (kind == 'button' and usage not in _BUTTON_USAGES):
                self.unsupported_control(layer, control)
                continue
            if kind == 'axis' and AXIS_USAGES[usage] not in _AXIS_NAMES:
                self.unsupported_control(layer, control)
                continue
            if kind == 'axis' and AXIS_USAGES[usage] in routes:
                continue
            positions[kind, usage][position] = binding

        steps = profile.steps_for(layer)
        limits = profile.limits_for(layer)
        settings = {}
        for key, bindings in positions.items():
            kind, usage = key
            option = None
            if kind == 'axis':
                axis = AXIS_USAGES[usage]
                if axis in steps:
                    option = steps[axis]
                else:
                    cut = int(profile.threshold * 50 + 0.5)
                    option = limits.get(axis, (50 - cut, 50 + cut))
                    if axis not in limits and abs(cut / 50 - profile.threshold) > 1e-9:
                        threshold = cut * 2
                        self.notes.append(tr(f'Režim {layer}: práh osy {axis} je v SST zaokrouhlen na {threshold} %.',
                                             f'Mode {layer}: the {axis} threshold rounds to {threshold}% in SST.'))
            settings[key] = bindings, option
        return settings

    def unsupported_control(self, layer, control):
        self.notes.append(tr(f'Režim {layer}: tento vstup SST nepodporuje: {control}.',
                             f'Mode {layer}: SST does not support this input: {control}.'))

    def render_assignment(self, key, setting):
        kind, usage = key
        header = f'[{kind}=0x{usage:08X}'
        if setting is None:
            return header + ' role=unprogrammed]'
        bindings, option = setting
        refs = {}
        for position, binding in sorted(bindings.items()):
            identity = uuid4()
            self.commands.append(_command(identity, binding))
            refs[position] = identity
        if kind != 'axis':
            bands = '[band] ' + ' '.join(f'[band={position} command={identity}]' for position, identity in refs.items())
        elif isinstance(option, int):
            names = {-1: 'decrement', 1: 'increment'}
            fields = ''.join(f' {names[position]}={identity}' for position, identity in refs.items())
            return f'{header} [directional={option}{fields}]]'
        else:
            low, high = option
            bands = ' '.join(f'[band={boundary}' + (f' command={refs[position]}' if position in refs else '') + ']'
                             for position, boundary in ((-1, low), (0, high), (1, 100)))
        return header + ' role=bands [bands ' + bands + ']]'


def _assignments(shift):
    block = shift.first('assignments')
    return block.children if block is not None else ()


def _entry_for(shift, kind, usage):
    matches = [item for item in _assignments(shift) if item.name == kind and _number(item.value) == usage]
    if len(matches) > 1:
        raise ValueError(tr('Tento vstup je v profilu Logitech přiřazen vícekrát.',
                            'This input has duplicate assignments in the Logitech profile.'))
    return matches[0] if matches else None


def _local_role(entry):
    return entry.fields.get('role', '').lower()


class _ProfilePatch:
    def __init__(self, text, root, shifts, original, edited):
        self.text = text
        self.root = root
        self.shifts, self.layers, _ = _index_shifts(shifts, [])
        self.original = original
        self.edited = edited
        self.edits = []
        self.commands = []
        self.newline = '\r\n' if '\r\n' in text else '\n'

    def rewrite(self):
        self.validate_settings()
        if self.edited.name != self.original.name:
            name = self.edited.name.strip()
            if not 1 <= len(name) <= 100:
                raise ValueError(tr('Název profilu musí mít 1 až 100 znaků.',
                                    'The profile name must contain 1 to 100 characters.'))
            if span := self.root.value_span:
                self.edits.append((*span, _quote(name)))
            else:
                at = self.root.name_end
                self.edits.append((at, at, '=' + _quote(name)))

        by_identity = defaultdict(list)
        for layer in LAYERS:
            previous = self.original.bindings[layer]
            current = self.edited.bindings[layer]
            changes = {control: current.get(control) for control in previous.keys() | current.keys()
                       if current.get(control) != previous.get(control)}
            old_name = self.original.names.get(layer, '')
            name = self.edited.names.get(layer, '')
            rename = name if name != old_name else None
            if layer in self.layers and (changes or rename is not None):
                by_identity[self.layers[layer]].append((layer, changes, rename))
            elif changes or rename is not None:
                raise ValueError(tr(f'Režim {layer} ve zdrojovém .pr0 chybí.',
                                    f'Mode {layer} is missing from the source .pr0 profile.'))

        for identity, layer_changes in by_identity.items():
            layer, changes, rename = layer_changes[0]
            for _, edits, name in layer_changes[1:]:
                conflicting_bindings = any(control in changes and changes[control] != binding
                                           for control, binding in edits.items())
                if conflicting_bindings or (name is not None and rename is not None and name != rename):
                    raise ValueError(tr('Několik pozic voliče sdílí jeden režim Logitech s různými úpravami.',
                                        'Several selector positions share one Logitech mode with conflicting edits.'))
                changes.update(edits)
                if name is not None:
                    rename = name
            shift = self.shifts[identity]
            if rename is not None:
                self.set_field(shift, 'name', _quote(rename))
            self.edit_assignments(shift, layer, changes)

        if self.commands:
            commands = self.root.first('commands')
            if commands is None:
                self.insert_children(self.root, ('[commands ' + ' '.join(self.commands) + ']',))
            else:
                self.insert_children(commands, self.commands)
        result = self.text
        for _, (start, end, replacement) in sorted(enumerate(self.edits),
                                                    key=lambda edit: (*edit[1][:2], edit[0]), reverse=True):
            result = result[:start] + replacement + result[end:]
        return result

    def validate_settings(self):
        if any(getattr(self.original, field) != getattr(self.edited, field)
               for field in ('pinkie', 'automatic', 'enabled_modes')):
            raise ValueError(tr('Výběr režimů a vrstvy Pinkie měň v originálním editoru Logitech.',
                                'Change the mode selector layout and Pinkie layers in the Logitech editor.'))
        if any(getattr(self.original, field) != getattr(self.edited, field)
               for field in ('axis_routes', 'axis_limits', 'axis_steps', 'threshold', 'virtual_buttons')):
            raise ValueError(tr('Tato změna os nebo virtuálních tlačítek není v .pr0 podporovaná.',
                                'This change to axes or virtual buttons is unsupported for .pr0.'))

    def set_field(self, node, field, value):
        if span := node.field_spans.get(field):
            self.edits.append((*span, value))
        else:
            self.edits.append((node.header_end, node.header_end, f' {field}={value}'))

    def insert_children(self, node, children):
        at = node.end - 1
        line_start = self.text.rfind('\n', 0, node.start) + 1
        indent = self.text[line_start:node.start]
        if not indent or indent.isspace():
            line = self.newline + indent + '  '
            text = line + line.join(children)
        else:
            text = ' ' + ' '.join(children)
        self.edits.append((at, at, text))

    def edit_assignments(self, shift, layer, changes):
        groups = defaultdict(dict)
        for control, binding in sorted(changes.items()):
            kind, usage, position = _control_address(control)
            groups[kind, usage][position] = binding
        inserted = []
        for (kind, usage), positions in groups.items():
            entry = _entry_for(shift, kind, usage)
            fallback = self.find_fallback(shift, kind, usage)
            replacement = self.edit_entry(kind, usage, entry, fallback, positions, layer.endswith('+'))
            if entry is not None:
                self.edits.append((entry.start, entry.end, replacement))
            elif replacement:
                inserted.append(replacement)
        if inserted:
            assignments = shift.first('assignments')
            if assignments is not None:
                self.insert_children(assignments, inserted)
            else:
                self.insert_children(shift, ('[assignments ' + ' '.join(inserted) + ']',))

    def find_fallback(self, shift, kind, usage):
        while identity := shift.fields.get('fallback', '').lower():
            shift = self.shifts[identity]
            entry = _entry_for(shift, kind, usage)
            if entry is not None and _local_role(entry) not in ('fallback', 'fall-back'):
                return entry
        return None

    @staticmethod
    def check_entry(entry):
        if entry is None:
            return
        if (set(entry.fields) - {'role', 'latched'}
                or entry.fields.get('latched', 'false').lower() not in ('false', '0')
                or _local_role(entry) not in ('', 'bands', 'unprogrammed', 'fallback', 'fall-back')
                or len(entry.children) > 1 or any(child.name != 'bands' for child in entry.children)):
            raise ValueError(tr('Tento vstup používá pokročilé přiřazení Logitech, které editor nemůže přepsat.',
                                'This input uses an advanced Logitech assignment that the editor cannot replace.'))

    def band_nodes(self, entry):
        self.check_entry(entry)
        if entry is None or _local_role(entry) not in ('', 'bands'):
            return {}
        bands = entry.first('bands')
        nodes = {}
        for band in bands.children if bands is not None else ():
            pos = _number(band.value) if band.value else 0
            if (band.name != 'band' or pos < 0 or pos in nodes or band.children
                    or set(band.fields) - {'command'}):
                raise ValueError(tr('Tento vstup používá pokročilé členění Logitech.',
                                    'This input uses an advanced Logitech band layout.'))
            nodes[pos] = band
        return nodes

    def edit_entry(self, kind, usage, entry, fallback, positions, shifted):
        if kind == 'axis':
            return self.edit_axis(usage, entry, fallback, positions, shifted)
        self.check_entry(entry)
        header = f'[{kind}=0x{usage:08X}'
        if kind == 'button' and positions[1] is None:
            if shifted or fallback is None or _local_role(fallback) == 'unprogrammed':
                return ''
            return header + ' role=unprogrammed [bands [band] [band=1]]]'

        initial = entry
        if kind == 'hat' and (initial is None or _local_role(initial) in ('fallback', 'fall-back')):
            initial = fallback
        nodes = self.band_nodes(initial)
        rendered = {position: self.text[node.start:node.end] for position, node in nodes.items()}
        has_command = {position for position, node in nodes.items() if node.fields.get('command')}
        inherited = self.band_nodes(fallback) if shifted and kind == 'hat' and None in positions.values() else {}
        for position, binding in positions.items():
            if binding is None:
                if band := inherited.get(position):
                    rendered[position] = self.text[band.start:band.end]
                    if band.fields.get('command'):
                        has_command.add(position)
                    else:
                        has_command.discard(position)
                else:
                    rendered.pop(position, None)
                    has_command.discard(position)
                continue
            rendered[position] = f'[band={position} command={self.add_command(binding)}]'
            has_command.add(position)
        if not has_command:
            return header + ' role=unprogrammed]'
        rendered.setdefault(0, '[band]')
        return header + ' role=bands [bands ' + ' '.join(rendered[pos] for pos in sorted(rendered)) + ']]'

    def add_command(self, binding):
        identity = uuid4()
        self.commands.append(_command(identity, binding))
        return identity

    @staticmethod
    def axis_template(entry):
        if entry is None or _local_role(entry) in ('unprogrammed', 'fallback', 'fall-back'):
            return None, None
        role = _local_role(entry)
        if set(entry.fields) - {'role'} or len(entry.children) != 1:
            raise ValueError(tr('Tato osa používá pokročilé nastavení Logitech.',
                                'This axis uses advanced Logitech settings.'))
        child = entry.children[0]
        if (child.name == 'directional' and role in ('', 'directional') and not child.children
                and not set(child.fields) - {'decrement', 'increment'} and 1 <= _number(child.value) <= 100):
            return child, None
        if child.name == 'bands' and role in ('', 'bands') and len(child.children) == 3:
            nodes = child.children
            low, high, end = (_number(node.value) for node in nodes)
            if (0 < low < high < end == 100 and not nodes[1].fields
                    and all(node.name == 'band' and not node.children and not set(node.fields) - {'command'}
                            for node in nodes)):
                return None, nodes
        raise ValueError(tr('Tato osa používá pokročilé nastavení Logitech.',
                            'This axis uses advanced Logitech settings.'))

    def edit_axis(self, usage, entry, fallback, positions, shifted):
        header = f'[axis=0x{usage:08X}'
        if entry is not None and set(entry.fields) - {'role'}:
            raise ValueError(tr('Tato osa používá pokročilé nastavení Logitech.',
                                'This axis uses advanced Logitech settings.'))
        initial = fallback if entry is None or _local_role(entry) in ('fallback', 'fall-back') else entry
        directional, bands = self.axis_template(initial)
        parent_directional, parent_bands = (self.axis_template(fallback)
                                             if shifted and None in positions.values() else (None, None))
        if directional is not None:
            names = {-1: 'decrement', 1: 'increment'}
            commands = directional.fields.copy()
            for position, binding in positions.items():
                field = names[position]
                if binding is not None:
                    commands[field] = self.add_command(binding)
                elif parent_directional is not None and field in parent_directional.fields:
                    commands[field] = parent_directional.fields[field]
                else:
                    commands.pop(field, None)
            if commands:
                fields = ''.join(f' {name}={value}' for name, value in commands.items())
                return f'{header} [directional={directional.value}{fields}]]'
            return header + ' role=unprogrammed]'

        cut = round(50 * self.original.threshold)
        values = [50 - cut, 50 + cut, 100] if bands is None else [node.value for node in bands]
        by_position = {-1: 0, 1: 2}
        commands = [node.fields.get('command') for node in bands] if bands else [None, None, None]
        for position, binding in positions.items():
            index = by_position[position]
            if binding is not None:
                commands[index] = self.add_command(binding)
            else:
                commands[index] = parent_bands[index].fields.get('command') if parent_bands else None
        if any(commands):
            rendered = (f'[band={value}' + (f' command={command}' if command else '') + ']'
                        for value, command in zip(values, commands))
            return header + ' role=bands [bands ' + ' '.join(rendered) + ']]'
        return header + ' role=unprogrammed]'


class Pr0Document:
    """Keep the vendor source and a baseline for a single editable .pr0 file."""

    def __init__(self, path, data):
        self._path = Path(path).absolute() if path is not None else None
        self._data = data
        self._text, self._encoding, self._prefix = _decode_pr0(data)
        self._root = _parse(self._text.rstrip('\0\r\n \t'))
        self._baseline, self.notes = _profile_from_tree(self._root, self._path)
        controller, _ = _x52_controller(self._root)
        self._shifts = controller.first('shifts')
        _, layers, _ = _index_shifts(self._shifts, [])
        self.layers = tuple(layer for layer in LAYERS if layer in layers)

    @property
    def path(self):
        return self._path

    @property
    def profile(self):
        return deepcopy(self._baseline)

    @classmethod
    def load(cls, path):
        return cls(path, read_profile_bytes(path))

    @classmethod
    def new(cls):
        """Create an unsaved X52 Pro profile with all six selector layers."""
        return cls(None, _new_document_bytes(Profile(), {}, ()))

    @classmethod
    def from_profile(cls, profile):
        """Project a Black Adders profile into a new native SST document."""
        conversion = _NativeConversion(profile)
        data = conversion.convert()
        if len(data) > MAX_PROFILE_BYTES:
            raise ValueError(tr('Soubor profilu má více než 4 MB.', 'The profile file exceeds 4 MB.'))
        document = cls(None, data)
        return document, list(dict.fromkeys(conversion.notes + document.notes))

    def save(self, profile, *, path=None):
        target = self.path if path is None else Path(path).absolute()
        if target is None:
            raise ValueError(tr('Pro nový profil vyber soubor .pr0.', 'Choose a .pr0 file for the new profile.'))
        saved = self._write(profile, target, allow_replace=target == self.path)
        self.__dict__.update(saved.__dict__)

    def export(self, profile, path):
        self._write(profile, Path(path).absolute(), allow_replace=False)

    def _write(self, profile, target, *, allow_replace):
        if target.suffix.casefold() != '.pr0':
            raise ValueError(tr('Soubor musí mít příponu .pr0.', 'The file must have a .pr0 extension.'))
        self._check_source()
        if profile == self._baseline:
            data = self._data
            if allow_replace:
                return self
        else:
            text = _ProfilePatch(self._text, self._root, self._shifts, self._baseline, profile).rewrite()
            data = self._prefix + text.encode(self._encoding)
        if len(data) > MAX_PROFILE_BYTES:
            raise ValueError(tr('Soubor profilu má více než 4 MB.', 'The profile file exceeds 4 MB.'))

        saved = type(self)(target, data)
        for layer in self.layers:
            for control, binding in profile.bindings[layer].items():
                if (binding != self._baseline.bindings[layer].get(control)
                        and binding != saved._baseline.bindings[layer].get(control)):
                    raise ValueError(tr(f'Výstup {control} v režimu {layer} nelze uložit beze změny významu.',
                                        f'Output {control} in mode {layer} cannot be saved without altering its meaning.'))
        temporary = None
        try:
            with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            self._check_source()
            if allow_replace:
                os.replace(temporary, target)
            else:
                publish_new_profile(temporary, target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return saved

    def _check_source(self):
        if self.path is not None and read_profile_bytes(self.path) != self._data:
            raise OSError(tr('Profil .pr0 byl změněn na disku. Otevři ho znovu před uložením.',
                            'The .pr0 profile changed on disk. Reopen it before saving.'))
