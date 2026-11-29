import sys
import time
import tkinter as tk
from dataclasses import replace
from math import ceil
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
from tkinter import filedialog, font, messagebox, ttk

from . import APP_NAME, VERSION
from .branding import APP_ICON, HEADER_ICON, WINDOWS_ICON
from .controls import (AXES, AXIS_LABELS, BMS_VIRTUAL_ROUTES, BUTTON_LABELS, CONTROLS, DIRECTION_LABELS,
                       LINUX_VIRTUAL_DEVICE_NAME, NATIVE_AXIS, VIRTUAL_AXES, localize_controls, virtual_axis_values)
from .engine import Engine
from .i18n import LANGUAGE_CHOICES, read_language, set_language, tr, write_language
from .key_capture import capture_keys
from .keys import KEYS
from .macro_editor import open_macro_editor
from .pr0_editor import Pr0Document
from .profile import (Binding, LAYERS, MODES, Profile, available_profile_paths, legacy_library_path, library_path, load_profile,
                      profile_filename, save_named_profile, save_profile)
from .startup_profile import StartupProfileState, is_profile_file, migrate_library

BG = "#0b131d"
PANEL = "#111e2b"
FIELD = "#152637"
EDGE = "#293e53"
TEXT = "#edf4f7"
MUTED = "#9cb1c1"
ACCENT = "#76e6b0"
WARN = "#f3be80"
FONT = "Segoe UI" if sys.platform == "win32" else "TkDefaultFont"


def configure_theme(root):
    root.configure(background=BG)
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", EDGE)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=(FONT, 10), background=PANEL, foreground=TEXT,
                    fieldbackground=FIELD, bordercolor=EDGE, lightcolor=EDGE, darkcolor=EDGE,
                    insertcolor=TEXT, arrowcolor=TEXT, selectbackground=EDGE, selectforeground=TEXT)
    style.configure("TButton", padding=(10, 6), background=FIELD)
    style.map("TButton", background=[("active", EDGE)], foreground=[("disabled", MUTED)])
    style.configure("Accent.TButton", background=ACCENT, foreground=BG, font=(FONT, 10, "bold"))
    style.map("Accent.TButton", background=[("active", "#a5f6cf"), ("disabled", FIELD)],
              foreground=[("disabled", MUTED), ("active", BG)])
    style.configure("TEntry", padding=6)
    style.configure("TCombobox", padding=5, background=FIELD)
    style.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)])
    style.configure("TCheckbutton", indicatorbackground=FIELD, indicatorforeground=ACCENT, padding=0)
    style.map("TCheckbutton", background=[("active", PANEL)], indicatorbackground=[("selected", EDGE)])
    style.configure("TNotebook", background=PANEL)
    style.configure("TNotebook.Tab", background=FIELD, foreground=MUTED, padding=(10, 7))
    style.map("TNotebook.Tab", background=[("selected", EDGE)], foreground=[("selected", TEXT)])
    style.configure("Treeview", rowheight=30, background=FIELD)
    style.configure("Treeview.Heading", padding=(9, 8), background=PANEL, foreground=MUTED,
                    font=(FONT, 9, "bold"))
    style.map("Treeview", background=[("selected", "#22483e")], foreground=[("selected", TEXT)])
    style.configure("Vertical.TScrollbar", background=FIELD, troughcolor=PANEL)
    style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=FIELD, borderwidth=0,
                    lightcolor=ACCENT, darkcolor=ACCENT)


def label(parent, text="", *, color=TEXT, size=10, bold=False, bg=PANEL, **kwargs):
    return tk.Label(parent, text=text, fg=color, bg=bg, anchor="w",
                    font=(FONT, size, "bold" if bold else "normal"), **kwargs)


def panel(parent, **kwargs):
    return tk.Frame(parent, bg=PANEL, highlightbackground=EDGE, highlightthickness=1, **kwargs)


class Profiler:
    def __init__(self, root, joystick_type, keyboard_type, virtual_axes_type=None, *,
                 native_backend=None, display_open=None, tray_type=None, at_login=False,
                 keep_virtual_axes=False, sst_set_profile=None):
        self.root = root
        self.joystick_type = joystick_type
        self.keyboard_type = keyboard_type
        self.virtual_axes_type = virtual_axes_type
        self.virtual_axes = None
        self.virtual_buttons_active = False
        self.keep_virtual_axes = keep_virtual_axes
        self.idle_virtual_axes = None
        self.native_backend = native_backend
        self.native_active = False
        self.sst_set_profile = sst_set_profile
        self.profile_extension = ".pr0" if sst_set_profile is not None else ".json"
        self.sst_profile = None
        self.sst_confirmed = False
        self.display_open = display_open
        self.display = None
        self.display_controls = []
        self.display_status = tr("Displej se připojí při aktivaci profilu.", "The display connects when a profile is activated.")
        self.tray = None
        self.system_busy = False
        self.update_busy = False
        self.latest_axes = {}
        self.latest_virtual_axes = {}
        self.joystick = None
        self.engine = Engine()
        self.pr0_document = Pr0Document.new() if self.profile_extension == ".pr0" else None
        self.profile = self.pr0_document.profile if self.pr0_document is not None else Profile()
        self.path = None
        self.saved_profile_name = None
        self.dirty = False
        self.library = []
        self.layer = "1"
        self.manual_mode = "1"
        self.next_scan = 0.0
        self.next_monitor_refresh = 0.0
        self.output_ready = 0.0
        self.capture = None
        self.revealed_control = None
        self.closing = False
        legacy = legacy_library_path()
        self.state_directory = legacy.parent
        self.directory = library_path()
        migration_error = None
        if self.profile_extension == ".json":
            try:
                migrate_library(legacy, self.directory)
            except OSError as error:
                migration_error = error
                self.directory = legacy
        self.startup_profile = StartupProfileState(self.directory, state_directory=self.state_directory,
                                                 extension=self.profile_extension)
        self.restore_pending = False

        root.title(APP_NAME)
        root.geometry("1220x790")
        root.minsize(900, 690)
        configure_theme(root)
        root.protocol("WM_DELETE_WINDOW", self.hide_or_close)
        root.bind("<Control-s>", self.save_shortcut)
        self.build()
        self.refresh_library()
        restore = at_login and self.startup_profile.restore_on_login()
        last = self.startup_profile.last_profile() if restore else None
        if last is not None and self.open_library(last, background=True):
            self.restore_pending = True
            self.report(tr("Profil {name} se aktivuje po připojení X52 Pro.",
                           "{name} will activate when the X52 Pro connects.").format(name=self.profile.name))
        else:
            if self.library:
                self.open_library(self.library[0][1], background=at_login)
            if restore:
                self.report(tr("Poslední používaný profil není dostupný. Aktivuj uložený profil z knihovny.",
                               "The last used profile is unavailable. Activate a saved profile from the library."),
                            warning=True)
        if migration_error is not None:
            self.report(tr("Knihovna profilů je dočasně v původní složce. Přesun do Dokumentů se nezdařil.",
                           "The profile library is temporarily in its original folder. Migration to Documents failed.")
                        + f" {migration_error}", warning=True)
        self.refresh_profile()
        if self.keep_virtual_axes and self.virtual_axes_type is not None:
            try:
                self.idle_virtual_axes = self.virtual_axes_type()
            except OSError:
                # Activation retries after uinput becomes accessible.
                pass
        if tray_type is not None:
            try:
                self.tray = tray_type(root, self.tray_menu, self.choose_tray_profile, self.show_window, self.close)
            except OSError:
                pass
            else:
                self.refresh_tray()
        root.after(50, self.poll)

    def build(self):
        self.header_icon = tk.PhotoImage(master=self.root, file=str(HEADER_ICON))
        if sys.platform == "win32":
            self.root.iconbitmap(default=str(WINDOWS_ICON))
        else:
            icon = tk.PhotoImage(master=self.root, file=str(APP_ICON))
            self.root.iconphoto(True, icon, self.header_icon)
        outer = tk.Frame(self.root, bg=BG, padx=24, pady=17)
        outer.pack(fill="both", expand=True)
        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x", pady=(0, 17))
        tk.Label(header, image=self.header_icon, bg=BG, borderwidth=0).pack(side="left", padx=(0, 12))
        brand = tk.Frame(header, bg=BG)
        brand.pack(side="left")
        label(brand, APP_NAME, size=21, bold=True, bg=BG).pack(anchor="w")
        label(brand, "X52 PROFESSIONAL H.O.T.A.S.", size=9, color=MUTED, bold=True, bg=BG).pack(anchor="w")
        self.connection = label(header, tr("Hledám joystick…", "Looking for joystick…"), color=MUTED, bg=FIELD, padx=12, pady=7)
        self.connection.pack(side="right")

        content = tk.Frame(outer, bg=BG)
        content.pack(fill="both", expand=True)
        content.columnconfigure(1, weight=1)
        content.rowconfigure(0, weight=1)
        sidebar = tk.Frame(content, width=268, bg=BG)
        sidebar.grid(row=0, column=0, sticky="ns", padx=(0, 14))
        sidebar.pack_propagate(False)

        library = panel(sidebar, padx=13, pady=12)
        library.pack(fill="x", pady=(0, 12))
        label(library, tr("Knihovna profilů", "Profile library"), size=13, bold=True).pack(fill="x", pady=(0, 8))
        self.profile_box = ttk.Combobox(library, state="readonly", width=19)
        self.profile_box.pack(fill="x", pady=(0, 7))
        self.profile_box.bind("<<ComboboxSelected>>", self.select_library)
        file_actions = ttk.Frame(library)
        file_actions.pack(fill="x")
        for index, (text, command) in enumerate(((tr("Nový", "New"), self.new), ("Import", self.import_file),
                                                   ("Export", self.export_file))):
            file_actions.columnconfigure(index, weight=1, uniform="file")
            ttk.Button(file_actions, text=text, command=command, width=5).grid(
                row=0, column=index, sticky="ew", padx=(0, 4) if index < 2 else 0)

        live = panel(sidebar, padx=13, pady=12)
        live.pack(fill="both", expand=True)
        label(live, tr("Monitor vstupů", "Input monitor"), size=13, bold=True).pack(fill="x", pady=(0, 6))
        self.live_mode = label(live, tr("Připoj X52 Pro přes USB.", "Connect the X52 Pro via USB."), color=MUTED, wraplength=235, justify="left")
        self.live_mode.pack(fill="x", pady=(0, 8))
        axes = ttk.Frame(live)
        axes.pack(fill="x")
        axes.columnconfigure(1, weight=1)
        self.axis_values = {}
        for row, axis in enumerate(AXES):
            label(axes, AXIS_LABELS[axis], color=MUTED, size=9).grid(row=row, column=0, sticky="w")
            bar = ttk.Progressbar(axes, maximum=200, value=0, length=48)
            bar.grid(row=row, column=1, sticky="ew", padx=7, pady=3)
            value = label(axes, "–", color=MUTED, size=9, width=5)
            value.grid(row=row, column=2, sticky="e")
            self.axis_values[axis] = bar, value
        self.live_buttons = label(live, tr("Tlačítka   –\nPOV 1      –", "Buttons   –\nPOV 1     –"),
                                  color=MUTED, wraplength=236, justify="left")
        self.live_buttons.pack(fill="x", pady=(10, 4))
        ttk.Button(live, text=tr("Osy a zařízení", "Axes and devices"), command=self.device_settings).pack(fill="x", pady=(6, 0))

        editor = panel(content, padx=15, pady=12)
        editor.grid(row=0, column=1, sticky="nsew")
        head = ttk.Frame(editor)
        head.pack(fill="x", pady=(0, 11))
        head.columnconfigure(0, weight=1)
        self.profile_title = label(head, size=17, bold=True)
        self.profile_title.grid(row=0, column=0, sticky="ew")
        ttk.Button(head, text=tr("Nastavení", "Settings"), command=self.settings).grid(row=0, column=3, padx=(7, 0))
        ttk.Button(head, text=tr("Uložit", "Save"), command=self.save).grid(row=0, column=2, padx=(7, 0))
        self.activate = ttk.Button(head, text=tr("Aktivovat", "Activate"), style="Accent.TButton", command=self.toggle_output)
        self.activate.grid(row=0, column=1)

        self.mode_layout = ttk.Frame(editor)
        self.mode_layout.pack(fill="x", pady=(0, 9))
        self.mode_buttons = {}
        for layer in LAYERS:
            title = f"{layer[0]} + Pinkie" if layer.endswith("+") else tr(f"Režim {layer}", f"Mode {layer}")
            self.mode_buttons[layer] = ttk.Button(self.mode_layout, text=title,
                                                 command=lambda chosen=layer: self.select_layer(chosen))

        toolbar = ttk.Frame(editor)
        toolbar.pack(fill="x", pady=(0, 8))
        self.layer_title = label(toolbar, bold=True)
        self.layer_title.pack(side="left", fill="x", expand=True)
        self.assigned_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(toolbar, text=tr("Jen přiřazené", "Assigned only"), variable=self.assigned_only,
                        command=self.refresh_filter).pack(side="right", padx=(8, 0))
        self.filter = tk.StringVar()
        label(toolbar, tr("Hledat", "Search"), color=MUTED).pack(side="left", padx=(8, 6))
        ttk.Entry(toolbar, textvariable=self.filter, width=18).pack(side="left")
        self.filter.trace_add("write", lambda *_: self.refresh_filter())

        table = ttk.Frame(editor)
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=("control", "keys", "label"), show="headings", selectmode="browse")
        self.tree.heading("control", text=tr("Ovladač", "Control"), anchor="w")
        self.tree.heading("keys", text=tr("Výstup", "Output"), anchor="w")
        self.tree.heading("label", text=tr("Popis", "Description"), anchor="w")
        self.tree.column("control", width=203, minwidth=143, stretch=True)
        self.tree.column("keys", width=210, minwidth=155, stretch=True)
        self.tree.column("label", width=180, minwidth=90, stretch=True)
        self.tree.tag_configure("odd", background="#172b3d")
        self.tree.tag_configure("inherited", foreground=MUTED)
        self.tree.tag_configure("input", foreground=ACCENT)
        bar = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self.edit_row)
        self.tree.bind("<Return>", self.edit_row)

        buttons = ttk.Frame(editor)
        buttons.pack(fill="x", pady=(10, 0))
        self.detect = ttk.Button(buttons, text=tr("Zachytit ovladač", "Detect control"), command=self.start_capture)
        self.detect.pack(side="left")
        ttk.Button(buttons, text=tr("Výstup os", "Axis output"), command=self.axis_settings).pack(side="left", padx=(7, 0))
        ttk.Button(buttons, text=tr("Odebrat přiřazení", "Remove binding"), command=self.remove_binding).pack(side="right")
        ttk.Button(buttons, text=tr("Upravit přiřazení", "Edit binding"), command=self.edit_row).pack(side="right", padx=(0, 7))

        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x", pady=(8, 0))
        self.status = label(footer, tr("Vyber ovladač dvojklikem a přiřaď mu klávesy.",
                                       "Double-click a control to assign keys."), color=MUTED, bg=BG)
        self.status.pack(side="left", fill="x", expand=True)
        label(footer, f"v{VERSION}", color=MUTED, bg=BG, size=9).pack(side="right", padx=(8, 0))
        ttk.Button(footer, text=tr("Aktualizace…", "Updates…"), command=self.check_updates).pack(side="right")

    def check_updates(self):
        from .update_dialog import open_updates

        open_updates(self)

    def report(self, text, warning=False):
        self.status.configure(text=text, fg=WARN if warning else MUTED)

    def tray_menu(self):
        return [(name, path, path == self.path and self.current_profile_active()) for name, path in self.library]

    def choose_tray_profile(self, path):
        if self.system_busy:
            self.show_window()
            return
        if self.path != path:
            if self.dirty:
                self.show_window()
            if not self.can_switch() or not self.open_library(path):
                return
        if not self.current_profile_active():
            self.activate_profile()

    def refresh_tray(self):
        if self.tray is not None:
            if self.sst_profile is not None:
                title = f"{APP_NAME} · {self.sst_profile.stem} (SST)"
            else:
                title = f"{APP_NAME} · {self.profile.name}" if self.output_active() else APP_NAME
            self.tray.update_tooltip(title)

    def deactivate_sst_profile(self):
        self.system_action(lambda: self.sst_set_profile(None), self.sst_cleared,
                           tr("Deaktivuji profil Logitech…", "Deactivating the Logitech profile…"),
                           failure=self.sst_failed)

    def apply_sst_profile(self, path):
        self.restore_pending = False
        self.stop_output()
        if self.display is not None:
            self.display.close()
            self.display = None
        self.reset_sst_input()

        def activated():
            self.set_sst_state(path, confirmed=True)
            self.remember_active_profile()
            self.refresh_library()
            self.report(tr("Ovladač Logitech používá profil {name}.",
                           "The Logitech driver is using {name}.").format(name=path.name))

        def failed(error):
            if self.sst_profile == path or getattr(error, "state_unknown", False):
                self.set_sst_state(path)
            self.sst_failed(error)

        self.system_action(lambda: self.sst_set_profile(path), activated,
                           tr("Aktivuji profil v ovladači Logitech…", "Activating the profile in the Logitech driver…"),
                           failure=failed)

    def reset_sst_input(self):
        # Drop control-panel reporting before SST can filter the DirectInput buttons.
        if self.joystick is not None:
            try:
                self.joystick.close()
            except OSError:
                pass
            self.joystick = None
        self.engine.reset()
        self.latest_axes = {}
        self.next_scan = 0.0

    def set_sst_state(self, path, *, confirmed=False):
        self.sst_profile = path
        self.sst_confirmed = confirmed
        self.activate.configure(text=tr("Deaktivovat", "Deactivate") if path is not None else tr("Aktivovat", "Activate"),
                                state="normal")
        self.refresh_tray()

    def sst_failed(self, error):
        if getattr(error, "state_unknown", False):
            self.sst_confirmed = False
        self.show_window()
        self.report(str(error), warning=True)

    def sst_cleared(self):
        self.restore_pending = False
        self.set_sst_state(None)
        self.reset_sst_input()
        self.report(tr("Profil Logitech je deaktivovaný.", "The Logitech profile is deactivated."))

    def clear_sst(self):
        if self.sst_profile is None:
            return True
        try:
            self.sst_set_profile(None)
        except OSError as error:
            self.sst_failed(error)
            return False
        self.sst_cleared()
        return True

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        if grab := self._current_grab():
            toplevel = self.root.tk.call("winfo", "toplevel", grab)
            self.root.tk.call("raise", toplevel)
            focus = self.root.tk.call("focus", "-lastfor", toplevel)
            self.root.tk.call("focus", "-force", focus)
        else:
            self.root.focus_force()

    def _current_grab(self):
        # Tk owns the combobox popdown without creating a corresponding Python widget.
        return self.root.tk.call("grab", "current", self.root)

    def hide_or_close(self):
        if self.tray is None or not self.tray.available:
            self.close()
        else:
            self.root.withdraw()

    def refresh_library(self):
        self.library = []
        paths = set()
        if self.directory.is_dir():
            try:
                paths.update(self.directory.iterdir())
            except OSError as error:
                self.report(str(error), warning=True)
        if self.profile_extension == ".pr0":
            paths.update(path for path in (self.path, self.startup_profile.last_profile()) if path is not None)
        for path in paths:
            if not is_profile_file(path, extension=self.profile_extension):
                continue
            try:
                if self.profile_extension == ".pr0":
                    from .legacy import import_pr0
                    profile, _notes = import_pr0(path)
                else:
                    profile = load_profile(path)
            except (OSError, ValueError, RecursionError):
                continue
            self.library.append((profile.name, path))
        self.library.sort(key=lambda item: (item[0].casefold(), item[1].name))
        self.profile_box["values"] = [title for title, _ in self.library]
        self.restore_library_selection()
        self.refresh_tray()

    def restore_library_selection(self):
        index = next((i for i, (_, path) in enumerate(self.library) if path == self.path), None)
        if index is None:
            self.profile_box.set(self.profile.name if self.pr0_document is not None else
                                 tr("Vybrat uložený profil…", "Select a saved profile…"))
        else:
            self.profile_box.current(index)

    def select_library(self, _event):
        index = self.profile_box.current()
        if index >= 0:
            path = self.library[index][1]
            if path != self.path and self.can_switch():
                self.open_library(path)
        self.restore_library_selection()

    def open_library(self, path, *, background=False):
        if path.suffix.casefold() != self.profile_extension:
            return False
        document = None
        try:
            if self.profile_extension == ".pr0":
                document = Pr0Document.load(path)
                profile = document.profile
            else:
                profile = load_profile(path)
        except (OSError, ValueError, RecursionError) as error:
            if not background:
                messagebox.showerror(tr("Otevření profilu", "Open profile"), str(error), parent=self.root)
            return False
        if not self.use_profile(profile, path, document=document):
            return False
        if document is not None:
            self.refresh_library()
        self.report(tr(f"Profil {profile.name} je otevřený.", f"Opened {profile.name}."))
        return True

    def use_profile(self, profile, path=None, dirty=False, *, document=None):
        if not self.clear_sst():
            return False
        self.stop_output()
        self.restore_pending = False
        self.profile = profile
        self.pr0_document = document
        self.path = path
        self.saved_profile_name = profile.name if path is not None else None
        self.dirty = dirty
        self.revealed_control = None
        self.layer = self.manual_mode = profile.mode_for("1")
        if self.automatic() and self.engine.hardware_mode is not None:
            shifted = profile.pinkie and "b6" in self.engine.active
            self.layer = profile.mode_for(self.engine.hardware_mode) + ("+" if shifted else "")
        if document is not None and self.layer not in document.layers:
            self.layer = document.layers[0]
        self.refresh_profile()
        self.restore_library_selection()
        self.refresh_tray()
        return True

    def refresh_profile(self):
        name = self.profile.name
        title = name if len(name) <= 28 else name[:27] + "…"
        self.profile_title.configure(text=title + (" *" if self.dirty else ""))
        visible_layers = (self.pr0_document.layers if self.pr0_document is not None else
                          [layer for layer in LAYERS if layer[0] in self.profile.enabled_modes])
        for index, (layer, button) in enumerate(self.mode_buttons.items()):
            used_column = index < len(visible_layers)
            self.mode_layout.columnconfigure(index, weight=int(used_column), uniform="layer" if used_column else "")
            if layer not in visible_layers:
                button.grid_remove()
        for index, layer in enumerate(visible_layers):
            button = self.mode_buttons[layer]
            button.grid(row=0, column=index, sticky="ew", padx=(0, 4) if index < len(visible_layers) - 1 else 0)
            button.configure(style="Accent.TButton" if self.layer == layer else "TButton",
                             state="normal" if self.profile.pinkie or not layer.endswith("+") else "disabled")
        self.layer_title.configure(text=self.profile.layer_name(self.layer)[:40])
        self.refresh_rows()

    def automatic(self):
        return self.profile.automatic

    def refresh_filter(self):
        self.revealed_control = None
        self.refresh_rows()

    def refresh_rows(self):
        selection = self.tree.selection()
        scroll = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        query = self.filter.get().strip().casefold()
        routes = self.profile.routes_for(self.layer)
        for control, text in CONTROLS.items():
            source = control[1:-1] if control.startswith("a") else None
            binding = self.profile.binding(self.layer, control)
            keys = (tr("Časované klávesy", "Timed keys") if binding.macro else " + ".join(binding.keys)) if binding else ""
            if binding and binding.wheel:
                keys = tr("Rolování nahoru", "Scroll up") if binding.wheel > 0 else tr("Rolování dolů", "Scroll down")
            description = binding.label if binding else ""
            inherited = binding and control not in self.profile.bindings[self.layer]
            if source in routes:
                if control.endswith("+"):
                    continue
                target = routes[source]
                if self.pr0_document is not None and self.sst_set_profile is not None:
                    keys = tr("Mapování Logitech SST", "Logitech SST mapping")
                else:
                    keys = (tr("Nativní osa X52 Pro", "Native X52 Pro axis") if target == NATIVE_AXIS
                            else tr("Virtuální osa {axis}", "Virtual axis {axis}").format(axis=target))
                text, description = AXIS_LABELS[source], ""
                inherited = source not in self.profile.axis_routes[self.layer]
            if not description and inherited:
                description = tr("Převzato ze základní vrstvy", "Inherited from the base layer")
            if self.profile.pinkie and control == "b6":
                description = tr("Přepíná vrstvu Pinkie", "Switches to the Pinkie layer")
            if self.automatic() and control in ("b28", "b29", "b30"):
                description = tr("Přepíná aktivní režim", "Selects the active mode")
            if control != self.revealed_control:
                if self.assigned_only.get() and not keys:
                    continue
                if query and query not in f"{text} {keys} {description}".casefold():
                    continue
            self.tree.insert("", "end", iid=control, values=(text, keys or "—", description),
                             tags=self.row_tags(control, bool(inherited)))
        if selection and self.tree.exists(selection[0]):
            self.tree.selection_set(selection[0])
        self.tree.yview_moveto(scroll)

    def row_tags(self, control, inherited):
        emphasis = ("input",) if control in self.engine.active else ("inherited",) if inherited else ()
        row = self.tree.index(control) if self.tree.exists(control) else len(self.tree.get_children())
        return emphasis + (("odd",) if row % 2 else ())

    def select_layer(self, layer):
        layers = self.pr0_document.layers if self.pr0_document is not None else self.profile.active_layers
        if layer not in layers:
            return
        self.layer = layer
        self.manual_mode = layer[0]
        self.refresh_profile()

    def follow_layer(self, previous):
        layer = self.engine.layer
        if self.pr0_document is not None and layer not in self.pr0_document.layers:
            return
        if self.automatic() and layer is not None and layer != previous and layer != self.layer:
            # Follow hardware changes while letting a manually selected tab stay open in between.
            self.layer = layer
            self.refresh_profile()

    def edited(self):
        self.dirty = True
        self.refresh_profile()

    def can_switch(self):
        if self.system_busy:
            self.report(tr("Počkej na dokončení změny zařízení.", "Wait for the device change to finish."))
            return False
        if not self.dirty:
            return True
        result = messagebox.askyesnocancel(tr("Změny profilu", "Profile changes"),
                                           tr("Uložit změny v otevřeném profilu?", "Save changes to the open profile?"),
                                           parent=self.root)
        return result is False or (result is True and self.save(reload_native=False))

    def new(self):
        if not self.can_switch():
            return
        document = Pr0Document.new() if self.profile_extension == ".pr0" else None
        profile = document.profile if document is not None else Profile()
        if self.use_profile(profile, document=document, dirty=True):
            self.settings()

    def save_shortcut(self, _event):
        self.save()
        return "break"

    def save(self, *, reload_native=True):
        if self.pr0_document is not None:
            return self.save_pr0(reload_native=reload_native)
        previous = self.path
        was_last = previous is not None and self.startup_profile.last_profile() == previous
        try:
            path = save_named_profile(self.profile, self.directory, previous, self.saved_profile_name)
        except (OSError, ValueError) as error:
            messagebox.showerror(tr("Uložení profilu", "Save profile"), str(error), parent=self.root)
            return False

        warning = None
        try:
            if self.output_active() or was_last:
                if not self.startup_profile.remember(path):
                    raise OSError(tr("Poslední používaný profil se nepodařilo zapamatovat.",
                                     "Could not remember the last used profile."))
            if previous is not None and previous != path:
                previous.unlink(missing_ok=True)
        except OSError as error:
            warning = error

        self.path, self.dirty = path, False
        self.saved_profile_name = self.profile.name
        self.refresh_profile()
        self.refresh_library()
        if warning is None:
            self.report(tr("Uloženo jako {filename}.", "Saved as {filename}.").format(filename=path.name))
        else:
            self.report(tr("Nový soubor byl uložen. {error}", "The new file was saved. {error}").format(error=warning),
                        warning=True)
        return True

    def save_pr0(self, *, reload_native):
        if self.system_busy:
            self.report(tr("Počkej na dokončení změny zařízení.", "Wait for the device change to finish."))
            return False
        changed = self.dirty
        document = self.pr0_document
        try:
            if document.path is None:
                filename = profile_filename(self.profile.name, ".pr0")
                for path in available_profile_paths(self.directory, filename):
                    try:
                        document.save(self.profile, path=path)
                    except FileExistsError:
                        continue
                    break
            else:
                document.save(self.profile)
        except (OSError, ValueError) as error:
            messagebox.showerror(tr("Uložení profilu", "Save profile"), str(error), parent=self.root)
            return False

        self.path = document.path
        self.profile = document.profile
        self.dirty = False
        self.saved_profile_name = self.profile.name
        self.refresh_profile()
        self.refresh_library()
        self.report(tr("Uloženo do {filename}.", "Saved to {filename}.").format(filename=self.path.name))
        if changed and reload_native and self.sst_profile == self.path:
            self.apply_sst_profile(self.path)
        return True

    def import_file(self):
        file = filedialog.askopenfilename(parent=self.root, title=tr("Importovat profil X52 Pro", "Import X52 Pro profile"),
                                          initialdir=str(self.directory) if self.directory.is_dir() else None,
                                          filetypes=[(tr("Profily X52 Pro", "X52 Pro profiles"), ("*.pr0", "*.json")),
                                                     (tr("Všechny soubory", "All files"), "*")])
        if not file or not self.can_switch():
            return
        path = Path(file)
        extension = path.suffix.casefold()
        if extension == self.profile_extension and (extension == ".pr0" or path.parent == self.directory):
            if self.open_library(path) and self.pr0_document is not None and self.pr0_document.notes:
                self.import_report(self.pr0_document.notes, converted=False)
            return
        document, notes = None, []
        try:
            if extension == ".pr0":
                from .legacy import import_pr0_for_software
                profile, notes = import_pr0_for_software(path)
            elif extension == ".json":
                profile = load_profile(path)
                if self.profile_extension == ".pr0":
                    document, notes = Pr0Document.from_profile(profile)
                    profile = document.profile
            else:
                raise ValueError(tr("Vyber soubor .pr0 nebo .json.", "Choose a .pr0 or .json file."))
        except (OSError, ValueError, RecursionError) as error:
            messagebox.showerror(tr("Import profilu", "Import profile"), str(error), parent=self.root)
            return
        if self.use_profile(profile, dirty=True, document=document):
            self.report(tr("Profil {name} je připravený k uložení jako {extension}.",
                           "{name} is ready to save as {extension}.")
                        .format(name=profile.name, extension=self.profile_extension))
            if notes:
                self.import_report(notes, converted=True)

    def import_report(self, notes, *, converted):
        window, body = self.open_dialog(tr("Import profilu", "Profile import"), 590)
        heading = (tr("Rozdíly po převodu profilu", "Profile conversion differences") if converted else
                   tr("Položky zachované ze souboru .pr0", "Items preserved from the .pr0 file"))
        label(body, heading, size=14, bold=True).pack(anchor="w", pady=(0, 8))
        reading = ttk.Frame(body)
        reading.pack(fill="both", expand=True, pady=(0, 12))
        area = tk.Text(reading, height=13, wrap="word", bg=FIELD, fg=TEXT, relief="flat", padx=8, pady=8)
        bar = ttk.Scrollbar(reading, command=area.yview)
        area.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        area.pack(fill="both", expand=True)
        area.insert("1.0", "\n".join(f"• {note}" for note in notes))
        area.configure(state="disabled")
        ttk.Button(body, text=tr("Zavřít", "Close"), command=window.destroy).pack(side="right")

    def export_file(self):
        pr0 = self.pr0_document is not None
        extension = self.profile_extension
        filename = profile_filename(self.profile.name, extension)
        file_type = tr("Profil Logitech SST", "Logitech SST profile") if pr0 else tr("Profil Black Adders", "Black Adders profile")
        file = filedialog.asksaveasfilename(parent=self.root, title=tr("Exportovat profil", "Export profile"),
                                            initialfile=filename, defaultextension=extension,
                                            filetypes=[(file_type, f"*{extension}")])
        if not file:
            return
        try:
            if Path(file).suffix.casefold() != extension:
                raise ValueError(tr("Použij příponu {extension}.", "Use the {extension} extension.")
                                 .format(extension=extension))
            if pr0:
                self.pr0_document.export(self.profile, Path(file))
            else:
                save_profile(self.profile, file)
        except (OSError, ValueError) as error:
            messagebox.showerror(tr("Export profilu", "Export profile"), str(error), parent=self.root)
            return
        self.report(tr(f"Profil byl exportovaný do {Path(file).name}.", f"Exported the profile to {Path(file).name}."))

    def open_dialog(self, title, width):
        if self.capture:
            self.start_capture()
        window = tk.Toplevel(self.root)
        window.withdraw()
        window.title(title)
        window.configure(bg=PANEL)
        window.transient(self.root)
        window.minsize(width, 1)
        window.resizable(True, False)
        body = ttk.Frame(window, padding=17)
        body.pack(fill="both", expand=True)
        window.bind("<Escape>", lambda _event: window.destroy())

        def show():
            # Establish the requested size after controls are packed, before KWin maps the dialog.
            window.update_idletasks()
            dialog_width = max(width, window.winfo_reqwidth())
            dialog_height = window.winfo_reqheight()
            x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog_width) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog_height) // 2
            window.geometry(f"+{max(0, x)}+{max(0, y)}")
            window.deiconify()
            window.grab_set()

        pending_show = window.after_idle(show)

        def cancel_show(event):
            if event.widget is window:
                window.after_cancel(pending_show)

        window.bind("<Destroy>", cancel_show, add="+")
        return window, body

    def settings(self):
        from .autostart import is_enabled, set_enabled

        window, body = self.open_dialog(tr("Nastavení", "Settings"), 390)
        profile = self.profile
        profile_settings_state = "normal" if self.pr0_document is None else "disabled"
        name = tk.StringVar(value=profile.name)
        label(body, tr("Název profilu", "Profile name"), bold=True).pack(fill="x")
        entry = ttk.Entry(body, textvariable=name)
        entry.pack(fill="x", pady=(3, 12))
        mode_auto = tk.BooleanVar(value=self.automatic())
        ttk.Checkbutton(body, text=tr("Používat fyzický volič režimů", "Use the physical mode selector"),
                        variable=mode_auto, state=profile_settings_state).pack(anchor="w")
        pinkie = tk.BooleanVar(value=profile.pinkie)
        ttk.Checkbutton(body, text=tr("Používat vrstvu Pinkie", "Use the Pinkie layer"),
                        variable=pinkie, state=profile_settings_state).pack(anchor="w", pady=(5, 12))
        label(body, tr("Režimy v profilu", "Profile modes"), bold=True).pack(fill="x")
        mode_choices = ttk.Frame(body)
        mode_choices.pack(fill="x", pady=(4, 5))
        enabled = {mode: tk.BooleanVar(value=mode in profile.enabled_modes) for mode in MODES}
        for mode, variable in enabled.items():
            ttk.Checkbutton(mode_choices, text=tr(f"Režim {mode}", f"Mode {mode}"), variable=variable,
                            state=profile_settings_state).pack(side="left", padx=(0, 10))
        mode_help = (tr("Režimy a volič vycházejí z otevřeného souboru Logitech .pr0.",
                        "Modes and selector positions come from the open Logitech .pr0 file.")
                     if self.pr0_document is not None else tr("Poloha vypnutého režimu použije první zapnutý režim.",
                                                              "A disabled position uses the first enabled mode."))
        label(body, mode_help,
              color=MUTED, wraplength=345, justify="left").pack(fill="x", pady=(0, 12))
        threshold = tk.DoubleVar(value=profile.threshold * 100)
        cutoff = label(body, bold=True)
        cutoff.pack(fill="x")
        cutoff_label = tr("Práh pro přiřazení os   {threshold:.0f} %", "Axis binding threshold   {threshold:.0f}%")

        def refresh_cutoff(*_):
            cutoff.configure(text=cutoff_label.format(threshold=threshold.get()))

        threshold.trace_add("write", refresh_cutoff)
        ttk.Scale(body, from_=20, to=95, variable=threshold, state=profile_settings_state).pack(fill="x", pady=(5, 14))
        refresh_cutoff()
        label(body, tr("Spouštění aplikace", "Startup"), bold=True).pack(fill="x", pady=(0, 4))
        try:
            startup_enabled = is_enabled()
        except OSError as error:
            startup_enabled = None
            label(body, str(error), color=WARN, wraplength=345, justify="left").pack(fill="x", pady=(0, 10))
        startup = tk.BooleanVar(value=bool(startup_enabled))
        ttk.Checkbutton(body, text=tr("Spustit se systémem", "Start at sign-in"), variable=startup,
                        state="disabled" if startup_enabled is None else "normal").pack(anchor="w", pady=(0, 5))
        restore_initial = self.startup_profile.restore_on_login()
        restore = tk.BooleanVar(value=restore_initial)
        ttk.Checkbutton(body, text=tr("Při přihlášení aktivovat poslední profil",
                                      "Activate the last used profile at sign-in"),
                        variable=restore).pack(anchor="w", pady=(0, 14))

        labels = (tr("Podle systému", "System default"), "Čeština", "English")
        language_initial = read_language(self.state_directory)
        label(body, tr("Jazyk aplikace", "App language"), bold=True).pack(fill="x")
        language_picker = ttk.Combobox(body, values=labels, state="readonly")
        language_picker.current(LANGUAGE_CHOICES.index(language_initial))
        language_picker.pack(fill="x", pady=(3, 4))
        label(body, tr("Změna se projeví po příštím spuštění Profileru.",
                       "The language changes the next time Profiler starts."), color=MUTED,
              wraplength=345, justify="left").pack(fill="x", pady=(0, 14))

        def apply():
            if self.profile is not profile:
                window.destroy()
                return
            title = name.get().strip()
            settings_title = tr("Nastavení profilu", "Profile settings")
            if not title or len(title) > 100:
                messagebox.showerror(settings_title, tr("Zadej název o délce 1 až 100 znaků.",
                                                        "Enter a name from 1 to 100 characters."), parent=window)
                return
            modes = tuple(mode for mode, variable in enabled.items() if variable.get())
            if not modes:
                messagebox.showerror(settings_title, tr("Ponech zapnutý alespoň jeden režim.",
                                                        "Keep at least one mode enabled."), parent=window)
                return
            cutoff_percent = threshold.get()
            cutoff_value = profile.threshold if cutoff_percent == profile.threshold * 100 else round(cutoff_percent) / 100
            updated = replace(profile, name=title, pinkie=pinkie.get(), threshold=cutoff_value,
                              automatic=mode_auto.get(), enabled_modes=modes)
            if conflict := updated.conflicting_axis_layer():
                mode_name = updated.layer_name(conflict)
                text = tr("V režimu {mode} vede více vstupů na stejnou virtuální osu.",
                          "More than one input is assigned to the same virtual axis in mode {mode}.")
                messagebox.showerror(settings_title, text.format(mode=mode_name), parent=window)
                return
            if startup_enabled is not None and startup.get() != startup_enabled:
                try:
                    set_enabled(startup.get())
                except OSError as error:
                    messagebox.showerror(tr("Spuštění se systémem", "Start at sign-in"), str(error), parent=window)
                    return
            if restore.get() != restore_initial:
                try:
                    self.startup_profile.set_restore_on_login(restore.get())
                except OSError as error:
                    messagebox.showerror(tr("Aktivace profilu při přihlášení", "Activate profile at sign-in"), str(error), parent=window)
                    return
                if not restore.get():
                    self.restore_pending = False
            preference = LANGUAGE_CHOICES[language_picker.current()]
            if preference != language_initial:
                try:
                    write_language(self.state_directory, preference)
                except OSError as error:
                    messagebox.showerror(tr("Jazyk aplikace", "App language"), str(error), parent=window)
                    return
            resume = self.output_active() and profile.active_layers != updated.active_layers
            if resume:
                self.stop_output()
            if profile != updated:
                self.profile = updated
                self.manual_mode = updated.mode_for(self.manual_mode)
                base = updated.mode_for(self.layer[0])
                if self.layer[0] not in modes and updated.automatic:
                    base = updated.mode_for(self.engine.hardware_mode or self.manual_mode)
                self.layer = base + ("+" if updated.pinkie and self.layer.endswith("+") else "")
                self.edited()
                if profile.name != title and self.output_active():
                    self.refresh_tray()
            else:
                self.refresh_profile()
            window.destroy()
            if resume:
                self.activate_profile()

        ttk.Button(body, text=tr("Potvrdit", "Apply"), style="Accent.TButton", command=apply).pack(side="right")
        ttk.Button(body, text=tr("Zrušit", "Cancel"), command=window.destroy).pack(side="right", padx=(0, 7))
        window.bind("<Return>", lambda _event: apply())
        entry.select_range(0, "end")
        entry.focus_set()

    def axis_settings(self, selected=None):
        if self.pr0_document is not None:
            self.report(tr("Výstup os v .pr0 určuje uložené mapování Logitech.",
                           "The saved Logitech mapping controls axis output in .pr0 files."))
            return
        profile = self.profile
        layer = self.layer
        window, body = self.open_dialog(tr("Výstup os", "Axis output"), 565)
        label(body, tr("Výstup os", "Axis output"), size=15, bold=True).pack(fill="x")
        label(body, profile.layer_name(layer), color=MUTED).pack(fill="x", pady=(2, 8))
        mapping = ttk.Frame(body)
        mapping.pack(fill="x")
        mapping.columnconfigure(2, weight=1)
        screen_to_target = {
            tr("Původní vstup / klávesy", "Original input / keys"): "",
            tr("Nativní osa X52 Pro", "Native X52 Pro axis"): NATIVE_AXIS,
        }
        if layer.endswith("+"):
            screen_to_target = {tr("Převzít ze základního režimu", "Inherit from the base mode"): None} | screen_to_target
        screen_to_target.update({tr(f"Virtuální osa {axis}", f"Virtual axis {axis}"): axis for axis in VIRTUAL_AXES})
        target_to_screen = {target: choice for choice, target in screen_to_target.items()}
        combos = {}
        positions, outputs = {}, {}
        for column, title in enumerate((tr("Vstup X52 Pro", "X52 Pro input"), tr("Poloha", "Position"),
                                        tr("Výstup", "Output"), tr("Odesláno", "Sent"))):
            label(mapping, title, color=MUTED, bold=True).grid(row=0, column=column, sticky="w", padx=(0, 8))
        for index, axis in enumerate(AXES, 1):
            label(mapping, AXIS_LABELS[axis], bold=axis in ("MicroX", "MicroY")).grid(
                row=index, column=0, sticky="w", padx=(0, 12))
            positions[axis] = label(mapping, color=MUTED, width=6)
            positions[axis].grid(row=index, column=1, sticky="w", padx=(0, 8))
            control = ttk.Combobox(mapping, state="readonly", values=list(screen_to_target), width=30)
            saved = profile.axis_routes[layer].get(axis, None if layer.endswith("+") else "")
            control.set(target_to_screen[saved])
            control.grid(row=index, column=2, sticky="ew", pady=2)
            combos[axis] = control
            outputs[axis] = label(mapping, color=ACCENT, width=6)
            outputs[axis].grid(row=index, column=3, sticky="w", padx=(8, 0))

        preview = label(body, color=MUTED, wraplength=515, justify="left")
        preview.pack(fill="x", pady=(6, 2))
        timer = None

        def refresh_preview():
            nonlocal timer
            if self.profile is not profile:
                window.destroy()
                return
            active_layer = self.engine.layer
            routes = profile.virtual_routes_for(layer) if layer == active_layer else {}
            if self.virtual_axes is None:
                status = tr("Výstup uvidíš po aktivaci profilu s virtuálními osami.",
                            "Activate the profile with virtual axes to see the output.")
            elif active_layer != layer:
                status = tr("Výstup právě řídí vrstva {layer}.", "{layer} is currently controlling the output.").format(
                    layer=profile.layer_name(active_layer or self.manual_mode))
            elif not routes:
                status = tr("Aktivní vrstva zatím neposílá virtuální osy.",
                            "The active layer has no virtual axis routes.")
            else:
                status = tr("Výstup virtuálního joysticku je aktivní.", "Virtual joystick output is active.")
            preview.configure(text=status)
            for axis in AXES:
                position = self.latest_axes.get(axis)
                sent = self.latest_virtual_axes.get(routes.get(axis))
                positions[axis].configure(text=f"{position:+.2f}" if position is not None else "–")
                outputs[axis].configure(text=f"{sent:+.2f}" if sent is not None else "–")
            timer = window.after(80, refresh_preview)

        def stop_preview(event):
            if event.widget is window and timer is not None:
                window.after_cancel(timer)

        window.bind("<Destroy>", stop_preview, add="+")
        refresh_preview()

        def use_bms_preset():
            for axis, control in combos.items():
                control.set(target_to_screen[BMS_VIRTUAL_ROUTES.get(axis, "")])

        preset = ttk.Frame(body)
        preset.pack(fill="x", pady=(8, 4))
        ttk.Button(preset, text=tr("Předvolba Falcon BMS", "Falcon BMS preset"), command=use_bms_preset).pack(side="left")
        all_layers = tk.BooleanVar(window)
        ttk.Checkbutton(preset, variable=all_layers, text=tr("Použít ve všech aktivních vrstvách",
                                                             "Apply to all enabled layers")).pack(side="right")
        device_name = "vJoy Device" if sys.platform == "win32" else LINUX_VIRTUAL_DEVICE_NAME
        preset_hint = tr("Předvolba vede šest letových os a microstick do jednoho virtuálního joysticku. "
                         "Ve hře vyber {device}. Fyzický posuvník může dál ovládat klávesy.",
                         "The preset sends six flight axes and the microstick to one virtual joystick. "
                         "Select {device} in the game. The physical slider remains available for key bindings.")
        label(body, preset_hint.format(device=device_name),
              color=MUTED, wraplength=515, justify="left").pack(fill="x", pady=(0, 9))

        def apply():
            if self.profile is not profile:
                window.destroy()
                return
            if self.system_busy:
                messagebox.showinfo(tr("Výstup os", "Axis output"),
                                    tr("Počkej na dokončení změny zařízení.", "Wait for the device change to finish."),
                                    parent=window)
                return
            chosen = {axis: screen_to_target[control.get()] for axis, control in combos.items()}
            shifted = layer.endswith("+")
            routes = {axis: target for axis, target in chosen.items() if target or (shifted and target == "")}
            use_all_layers = all_layers.get()
            updated = profile.with_axis_routes(layer, routes, all_layers=use_all_layers)
            if candidate := updated.conflicting_axis_layer():
                name = updated.layer_name(candidate)
                messagebox.showerror(tr("Výstup os", "Axis output"),
                                     tr("V režimu {name} je jedna výstupní osa zvolená vícekrát.",
                                        "An output axis is assigned more than once in mode {name}.").format(name=name),
                                     parent=window)
                return
            changed = (profile.axis_routes != updated.axis_routes if use_all_layers or shifted
                       else profile.routes_for(layer) != routes)
            resume = changed and self.output_active()
            if changed:
                if resume:
                    self.stop_output()
                self.profile = updated
                self.edited()
            window.destroy()
            if resume:
                self.activate_profile()
            elif changed:
                self.report(tr("Výstup os je nastavený. Pro odesílání virtuálních os profil aktivuj.",
                               "Axis routing is set. Activate the profile to send virtual axes."))

        ttk.Button(body, text=tr("Potvrdit", "Apply"), style="Accent.TButton", command=apply).pack(side="right")
        ttk.Button(body, text=tr("Zrušit", "Cancel"), command=window.destroy).pack(side="right", padx=(0, 7))
        if selected in combos:
            combos[selected].focus_set()

    def system_action(self, action, success, progress, *, failure=None):
        if self.system_busy:
            return
        self.system_busy = True
        self.report(progress)
        results = SimpleQueue()

        def work():
            try:
                action()
            except (OSError, ValueError) as error:
                results.put(error)
            else:
                results.put(None)

        def complete():
            try:
                error = results.get_nowait()
            except Empty:
                self.root.after(80, complete)
                return
            self.system_busy = False
            if error is None:
                success()
            elif failure is not None:
                failure(error)
            else:
                self.show_window()
                self.report(str(error), warning=True)

        Thread(target=work, daemon=True).start()
        self.root.after(80, complete)

    def device_settings(self):
        window, body = self.open_dialog(tr("Osy a zařízení", "Axes and devices"), 560)
        label(body, tr("Aktuální osy X52 Pro", "Live X52 Pro axes"), size=15, bold=True).pack(fill="x", pady=(0, 7))
        table = ttk.Treeview(body, columns=("axis", "code", "value"), show="headings", height=10)
        for key, title, width in (("axis", tr("Rozpoznaná osa", "Detected axis"), 235),
                                  ("code", tr("Vstup", "Input"), 110),
                                  ("value", tr("Poloha", "Position"), 100)):
            table.heading(key, text=title, anchor="w")
            table.column(key, width=width, anchor="w")
        table.pack(fill="x")
        live = label(body, color=MUTED)
        live.pack(fill="x", pady=(4, 0))
        display = label(body, color=MUTED, wraplength=515, justify="left")
        display.pack(fill="x", pady=(3, 10))

        if self.native_backend is not None:
            label(body, tr("Nativní mapování ve Windows", "Native mapping on Windows"), size=12, bold=True).pack(fill="x")
            detail = label(body, color=MUTED, wraplength=515, justify="left")
            detail.pack(fill="x", pady=(5, 7))
            backup = self.state_directory / "x52-pro-native-axes-backup.json"
            buttons = ttk.Frame(body)
            buttons.pack(fill="x", pady=(0, 7))

            def show_mapping():
                try:
                    mapping = self.native_backend.native_mapping_status(backup)
                    mouse = self.native_backend.x52_mouse_status()
                except OSError as error:
                    detail.configure(text=tr(f"Stav zařízení · {error}", f"Device status · {error}"), fg=WARN)
                    return
                states = {
                    "installed": tr("Nativní mapování je nainstalované", "Native mapping is installed"),
                    "partial": tr("Ve Windows je jiné mapování", "Windows is using a different mapping"),
                    "not-installed": tr("Nativní mapování zatím není nainstalované", "Native mapping is not installed"),
                }
                pointer = {
                    "enabled": tr("Saitek myš je zapnutá", "The Saitek mouse is enabled"),
                    "disabled": tr("Saitek myš je vypnutá", "The Saitek mouse is disabled"),
                    "missing": tr("Saitek myš nebyla nalezena", "The Saitek mouse was not found"),
                    "unavailable": tr("Saitek myš hlásí chybu zařízení", "The Saitek mouse reports a device error"),
                }
                can_restore = backup.is_file()
                status = f"{states.get(mapping, mapping)}. {pointer.get(mouse, mouse)}."
                if not can_restore:
                    status += tr(" Obnovení mapování vyžaduje zálohu původních os.",
                                 " Restoring the mapping requires a backup of the original axes.")
                detail.configure(text=status, fg=MUTED)
                install.configure(state="disabled" if mapping == "installed" else "normal")
                restore.configure(state="normal" if can_restore else "disabled")
                mouse_button.configure(text=tr("Obnovit myš", "Restore mouse") if mouse == "disabled" else tr("Vypnout myš", "Disable mouse"),
                                       state="normal" if mouse in ("enabled", "disabled") else "disabled",
                                       command=lambda: change_mouse(mouse == "disabled"))

            def change_mapping(restore_mapping):
                if self.system_busy:
                    return
                title = tr("Obnovit mapování", "Restore mapping") if restore_mapping else tr("Nainstalovat nativní osy", "Install native axes")
                text = (tr("Vrátit původní mapování X52 Pro ze zálohy?", "Restore the original X52 Pro mapping from the backup?")
                        if restore_mapping else tr(
                            "Použít mapování pro X52 Pro z přiloženého instalátoru? Původní hodnoty se zálohují. "
                            "Ve hrách s limitem os může zmizet fyzická osa směru.",
                            "Install the bundled X52 Pro mapping? The current mapping will be backed up. "
                            "Games with an axis limit may no longer list the physical rudder axis."))
                if not messagebox.askyesno(title, text, parent=window):
                    return
                self.stop_output()
                action = (self.native_backend.restore_native_mapping if restore_mapping
                          else self.native_backend.install_native_mapping)

                def done():
                    self.report(tr("Mapování bylo změněné. Znovu připoj X52 Pro a spusť hru znovu.",
                                   "Mapping updated. Reconnect the X52 Pro and restart the game."))
                    if window.winfo_exists():
                        show_mapping()

                self.system_action(lambda: action(backup), done, tr("Měním nativní mapování X52 Pro…", "Updating the native X52 Pro mapping…"))

            def change_mouse(enable):
                if self.system_busy:
                    return
                if enable:
                    self.stop_output()

                def done():
                    self.report(tr("Saitek myš je obnovená.", "The Saitek mouse was restored.") if enable
                                else tr("Emulovaná myš microsticku je vypnutá.",
                                        "Microstick mouse emulation is disabled."))
                    if window.winfo_exists():
                        show_mapping()

                self.system_action(lambda: self.native_backend.set_x52_mouse_enabled(enable), done,
                                   tr("Měním emulovanou myš Saitek…", "Updating the emulated Saitek mouse…"))

            install = ttk.Button(buttons, text=tr("Nainstalovat nativní osy", "Install native axes"), command=lambda: change_mapping(False))
            install.pack(side="left")
            restore = ttk.Button(buttons, text=tr("Obnovit mapování", "Restore mapping"), command=lambda: change_mapping(True))
            restore.pack(side="left", padx=6)
            mouse_button = ttk.Button(buttons, text=tr("Vypnout myš", "Disable mouse"))
            mouse_button.pack(side="right")
            show_mapping()

        def update_rows():
            if not window.winfo_exists():
                return
            axes = self.latest_axes
            order = [axis for axis in AXES if axis in axes]
            if list(table.get_children()) != order:
                table.delete(*table.get_children())
                for axis in order:
                    table.insert("", "end", iid=axis)
            for axis in order:
                table.item(axis, values=(AXIS_LABELS[axis], axis, f"{axes[axis]:+.3f}"))
            backend = "Windows / DirectInput" if sys.platform == "win32" else "Linux / evdev"
            live.configure(text=tr("{backend} · {count} os", "{backend} · {count} axes")
                           .format(backend=backend, count=len(order)) if order
                           else tr("Připoj X52 Pro pro výpis os.", "Connect the X52 Pro to list its axes."))
            display.configure(text=tr(f"Displej X52 Pro · {self.display_status}", f"X52 Pro display · {self.display_status}"))
            window.after(120, update_rows)

        if self.native_backend is not None:
            def driver_settings():
                from .driver_dialog import open_driver_settings

                window.destroy()
                open_driver_settings(self)

            ttk.Button(body, text=tr("Ovladač X52 Pro…", "X52 Pro driver…"), command=driver_settings).pack(
                side="left", pady=(6, 0))
        ttk.Button(body, text=tr("Zavřít", "Close"), command=window.destroy).pack(side="right", pady=(6, 0))
        update_rows()

    def control_selection(self):
        return next(iter(self.tree.selection()), None)

    def edit_row(self, event=None):
        if event is not None and event.num == 1:
            control = self.tree.identify_row(event.y)
        else:
            control = self.control_selection()
        if control:
            self.edit_binding(control)

    def edit_binding(self, control):
        profile = self.profile
        if profile.pinkie and control == "b6" or self.automatic() and control in ("b28", "b29", "b30"):
            self.report(tr("Ovladač teď přepíná vrstvy. Jeho chování změníš v nastavení.",
                           "This control switches layers. You can change its behavior in Settings."), warning=True)
            return
        layer = self.layer
        source = control[1:-1] if control.startswith("a") else None
        if source in profile.routes_for(layer):
            self.axis_settings(source)
            return
        window, body = self.open_dialog(tr("Přiřazení ovladače", "Control binding"), 490)
        current = profile.binding(layer, control) or Binding(())
        command = tk.StringVar(value=" + ".join(current.keys))
        description = tk.StringVar(value=current.label)
        macro = current.macro
        label(body, CONTROLS[control], size=14, bold=True).pack(fill="x")
        label(body, profile.layer_name(layer), color=MUTED).pack(fill="x", pady=(1, 10))
        actions = ttk.Notebook(body)
        actions.pack(fill="x", pady=(0, 12))
        shortcut_tab = ttk.Frame(actions, padding=10)
        macro_tab = ttk.Frame(actions, padding=10)
        actions.add(shortcut_tab, text=tr("Klávesová zkratka", "Keyboard shortcut"))
        actions.add(macro_tab, text=tr("Časované klávesy", "Timed keys"))

        label(shortcut_tab, tr("Klávesy · např. Ctrl + Shift + F", "Keys · e.g. Ctrl + Shift + F"), bold=True).pack(fill="x")
        sequence = ttk.Entry(shortcut_tab, textvariable=command)
        sequence.pack(fill="x", pady=(3, 8))
        shortcut_tools = ttk.Frame(shortcut_tab)
        shortcut_tools.pack(fill="x")
        ttk.Button(shortcut_tools, text=tr("Zachytit zkratku…", "Record shortcut…"),
                   command=lambda: capture_keys(window, lambda keys: command.set(" + ".join(keys)))).pack(side="left")
        key_picker = ttk.Combobox(shortcut_tools, state="readonly", values=list(KEYS), width=16)
        key_picker.set(tr("Přidat klávesu…", "Add a key…"))
        key_picker.pack(side="left", padx=(8, 0))

        def append_key(_event):
            value = command.get().strip()
            command.set(f"{value} + {key_picker.get()}" if value else key_picker.get())
            key_picker.set(tr("Přidat klávesu…", "Add a key…"))

        key_picker.bind("<<ComboboxSelected>>", append_key)

        macro_summary = label(macro_tab, color=MUTED)
        macro_summary.pack(fill="x", pady=(0, 8))
        macro_button = ttk.Button(macro_tab)
        macro_button.pack(anchor="w")

        def draft_macro(value):
            nonlocal macro
            macro = value
            if macro is None:
                macro_summary.configure(text=tr("Přidej akce pro stisk, držení nebo puštění.",
                                               "Add actions for pressing, holding, or releasing the control."))
                macro_button.configure(text=tr("Vytvořit makro…", "Create macro…"))
            else:
                summary = tr("Počet kroků · Stisk {press} · Držení {hold} · Puštění {release}",
                             "Steps · Press {press} · Hold {hold} · Release {release}")
                macro_summary.configure(text=summary.format(press=len(macro.press), hold=len(macro.repeat),
                                                            release=len(macro.release)))
                macro_button.configure(text=tr("Zobrazit a upravit makro…", "View and edit macro…"))

        macro_button.configure(command=lambda: open_macro_editor(window, macro, draft_macro))
        draft_macro(macro)
        if macro:
            actions.select(macro_tab)
        elif current.wheel:
            wheel_tab = ttk.Frame(actions, padding=10)
            actions.add(wheel_tab, text=tr("Rolování", "Scrolling"))
            label(wheel_tab, tr("Rolování nahoru", "Scroll up") if current.wheel > 0 else tr("Rolování dolů", "Scroll down")).pack(fill="x")
            actions.select(wheel_tab)

        label(body, "Popis akce", bold=True).pack(fill="x")
        ttk.Entry(body, textvariable=description).pack(fill="x", pady=(3, 14))

        def apply():
            if self.profile is not profile:
                window.destroy()
                return
            text = description.get().strip()
            if len(text) > 120:
                messagebox.showerror(tr("Přiřazení ovladače", "Control binding"),
                                     tr("Popis může mít nejvýše 120 znaků.",
                                        "The description can be up to 120 characters long."), parent=window)
                return
            selected = actions.select()
            if selected == str(shortcut_tab):
                names = {name.casefold(): name for name in KEYS}
                keys = tuple(names.get(part.strip().casefold()) for part in command.get().split("+"))
                if len(keys) > 8 or None in keys or len(set(keys)) != len(keys):
                    messagebox.showerror(tr("Klávesová zkratka", "Keyboard shortcut"),
                                         tr("Vyber 1 až 8 různých kláves.", "Select 1 to 8 different keys."),
                                         parent=window)
                    return
                binding = Binding(keys, text)
            elif selected == str(macro_tab):
                if macro is None:
                    open_macro_editor(window, macro, draft_macro)
                    return
                binding = Binding((), text, macro)
            else:
                binding = Binding((), text, wheel=current.wheel)
            if binding != current:
                profile.bindings[layer][control] = binding
                self.edited()
            window.destroy()

        ttk.Button(body, text=tr("Potvrdit", "Apply"), style="Accent.TButton", command=apply).pack(side="right")
        ttk.Button(body, text=tr("Zrušit", "Cancel"), command=window.destroy).pack(side="right", padx=(0, 7))
        window.bind("<Return>", lambda _event: apply())
        if macro:
            macro_button.focus_set()
        elif not current.wheel:
            sequence.select_range(0, "end")
            sequence.focus_set()

    def remove_binding(self):
        control = self.control_selection()
        if not control:
            return
        if control.startswith("a") and control[1:-1] in self.profile.routes_for(self.layer):
            self.axis_settings(control[1:-1])
            return
        mapping = self.profile.bindings[self.layer]
        if self.layer.endswith("+") and self.profile.bindings[self.layer[0]].get(control):
            if mapping.get(control) == Binding(()):
                mapping.pop(control)
                self.report(tr("Vrstva Pinkie znovu používá základní přiřazení.", "The Pinkie layer now inherits the base binding again."))
            else:
                mapping[control] = Binding(())
                self.report(tr("Přiřazení je vypnuté v této vrstvě. Dalším odebráním obnovíš převzetí.",
                               "The binding is disabled in this layer. Remove it again to restore inheritance."))
            self.edited()
        elif control in mapping:
            mapping.pop(control)
            self.edited()

    def start_capture(self):
        if self.capture:
            self.capture = None
            self.detect.configure(text=tr("Zachytit ovladač", "Detect control"))
            self.report(tr("Zachytávání skončilo.", "Control detection ended."))
            return
        if self.joystick is None:
            self.report(tr("Nejdřív připoj X52 Pro.", "Connect the X52 Pro first."), warning=True)
            return
        self.capture = time.monotonic() + 12
        self.detect.configure(text=tr("Zrušit zachytávání", "Cancel detection"))
        self.report(tr("Stiskni tlačítko, vychyl osu nebo použij klobouček.", "Press a button, move an axis, or use a hat switch."))

    @staticmethod
    def pressed_control(rising, priority):
        controls = sorted(rising & CONTROLS.keys())
        return next((control for prefix in priority for control in controls if control.startswith(prefix)), None)

    def reveal_input(self, rising):
        if not rising or not self.root.winfo_viewable() or self._current_grab():
            return
        if self.automatic():
            rising = rising - {"b28", "b29", "b30"}
        control = self.pressed_control(rising, "phb")
        if control is None:
            return
        if not self.tree.exists(control):
            self.revealed_control = control
            self.refresh_rows()
        elif self.revealed_control not in (None, control):
            self.revealed_control = None
            self.refresh_rows()
        self.tree.selection_set(control)
        self.tree.focus(control)
        self.tree.see(control)

    def capture_input(self, rising):
        control = self.pressed_control(rising, "phba")
        if control is None:
            return
        self.capture = None
        self.detect.configure(text=tr("Zachytit ovladač", "Detect control"))
        self.assigned_only.set(False)
        self.filter.set("")
        if control.startswith("a") and control[1:-1] in self.profile.routes_for(self.layer):
            control = control[:-1] + "−"
        self.tree.selection_set(control)
        self.tree.see(control)
        self.report(f"Zachyceno · {CONTROLS[control]}")
        self.edit_binding(control)

    def output_active(self):
        return self.engine.keyboard is not None or self.virtual_axes is not None or self.native_active

    def current_profile_active(self):
        return self.output_active() or (self.sst_profile is not None and self.sst_profile == self.path)

    def toggle_output(self):
        if self.system_busy:
            return
        if self.sst_profile is not None:
            self.deactivate_sst_profile()
            return
        if self.output_active():
            self.stop_output()
            self.report(tr("Výstup profilu je vypnutý.", "Profile output is disabled."))
            return
        self.activate_profile()

    def activate_profile(self, *, background=False):
        self.restore_pending = False
        if self.system_busy:
            return

        def failed(text):
            if not background:
                self.show_window()
            self.report(text, warning=True)

        if self.joystick is None:
            failed(tr("Připoj X52 Pro, potom aktivuj profil.", "Connect the X52 Pro, then activate the profile."))
            return
        if self.pr0_document is not None and self.sst_set_profile is not None:
            if self.sst_profile == self.path and self.sst_confirmed:
                return
            if (self.path is None or self.dirty) and not self.save(reload_native=False):
                return
            self.apply_sst_profile(self.path)
            return
        if self.sst_profile is not None:
            failed(tr("Nejdřív deaktivuj profil Logitech .pr0.", "Deactivate the Logitech .pr0 profile first."))
            return
        if self.native_backend is not None and self.profile.uses_micro_axes():
            try:
                mouse = self.native_backend.x52_mouse_status()
            except OSError as error:
                failed(tr(f"Stav emulované myši · {error}", f"Emulated mouse status · {error}"))
                return
            if mouse == "enabled":
                if background:
                    failed(tr("Profil při přihlášení potřebuje vypnout myš Saitek. Aktivuj ho ručně a potvrď změnu.",
                              "This profile needs the Saitek mouse disabled. Activate it manually and confirm the change."))
                    return
                self.show_window()
                self.system_action(lambda: self.native_backend.set_x52_mouse_enabled(False), self.start_output,
                                   tr("Vypínám emulovanou myš microsticku. Windows může požádat o potvrzení.",
                                      "Disabling microstick mouse emulation. Windows may prompt for confirmation."))
                return
            if mouse == "unavailable":
                failed(tr("Saitek myš hlásí chybu zařízení. Zkontroluj stav v Osy a zařízení.",
                          "The Saitek mouse reports a device error. Check its status in Axes and devices."))
                return
        self.start_output()

    def start_output(self):
        if self.joystick is None:
            self.report(tr("Připoj X52 Pro a znovu aktivuj profil.", "Connect the X52 Pro and activate the profile again."), warning=True)
            return
        errors = []
        try:
            self.engine.keyboard = self.keyboard_type()
        except OSError as error:
            errors.append(tr(f"Klávesy · {error}", f"Keys · {error}"))
        virtual_routes = [self.profile.virtual_routes_for(layer) for layer in self.profile.active_layers]
        targets = {target for routes in virtual_routes for target in routes.values()}
        if missing := {source for routes in virtual_routes for source in routes} - self.latest_axes.keys():
            errors.append(tr("Nedostupné vstupy virtuálních os · ", "Unavailable inputs for virtual axes · ")
                          + ", ".join(AXIS_LABELS[axis] for axis in sorted(missing)))
        native_axes = {source for layer in self.profile.active_layers
                       for source, target in self.profile.routes_for(layer).items() if target == NATIVE_AXIS}
        self.native_active = bool(native_axes & self.latest_axes.keys())
        if missing := native_axes - self.latest_axes.keys():
            errors.append(tr("Nedostupné nativní osy · ", "Unavailable native axes · ") + ", ".join(AXIS_LABELS[axis] for axis in sorted(missing)))
        button_count = max(self.profile.virtual_buttons, default=0)
        self.virtual_buttons_active = False
        if (targets or button_count) and self.virtual_axes_type is not None:
            try:
                if self.idle_virtual_axes is not None:
                    self.virtual_axes, self.idle_virtual_axes = self.idle_virtual_axes, None
                else:
                    options = {"button_count": button_count} if button_count else {}
                    self.virtual_axes = self.virtual_axes_type(
                        axis_names=None if self.keep_virtual_axes else targets, **options)
                self.virtual_buttons_active = bool(button_count)
            except OSError as error:
                errors.append(tr(f"Virtuální joystick · {error}", f"Virtual joystick · {error}"))
                if button_count and targets and not self.keep_virtual_axes:
                    try:
                        self.virtual_axes = self.virtual_axes_type(axis_names=targets)
                    except OSError as axis_error:
                        errors.append(tr(f"Virtuální osy · {axis_error}", f"Virtual axes · {axis_error}"))
        if errors:
            self.report(" | ".join(errors), warning=True)
        if not self.output_active():
            return
        self.output_ready = time.monotonic() + 0.35
        self.activate.configure(text=tr("Deaktivovat", "Deactivate"))
        if not errors:
            self.report(tr("Profil je aktivní. Přepni do hry a nech toto okno otevřené nebo minimalizované.",
                           "The profile is active. Switch to the game and leave this window open or minimized."))
        self.refresh_tray()
        self.remember_active_profile()

    def remember_active_profile(self):
        if self.path is not None:
            try:
                self.startup_profile.remember(self.path, external_sst=self.pr0_document is not None)
            except OSError as error:
                self.report(tr(f"Uložení posledního používaného profilu · {error}", f"Saving the last used profile · {error}"), warning=True)

    def display_control_label(self, layer, previous):
        active = self.engine.active
        pressed = active - previous if previous is not None else set()
        candidates = active & (set(self.display_controls) | pressed) & CONTROLS.keys()
        if self.profile.pinkie:
            candidates.discard("b6")
        if self.automatic():
            candidates.difference_update(("b28", "b29", "b30"))
        bindings = {control: self.profile.binding(layer, control) for control in candidates}
        assigned = {control for control, binding in bindings.items()
                    if binding and (binding.keys or binding.macro or binding.wheel)}
        routes = self.profile.routes_for(layer)
        # A parked axis or mode selector must not hide the last held button.
        available = {
            control for control in candidates
            if not (control.startswith("a") and (control not in assigned or control[1:-1] in routes))
            and not (control in ("b28", "b29", "b30") and control not in assigned)
        }
        still_held = available - pressed
        self.display_controls = [control for control in self.display_controls if control in still_held]
        self.display_controls.extend(sorted(available & pressed, key=lambda control: (control in assigned, control)))
        if not self.display_controls:
            return ""
        control = self.display_controls[-1]
        binding = bindings[control]
        if binding and binding.label.strip():
            return binding.label.strip()
        if control.startswith("b"):
            return BUTTON_LABELS.get(int(control[1:]), CONTROLS[control])
        return CONTROLS[control]

    def update_display(self, previous=None):
        if self.display_open is None:
            return
        layer = self.engine.layer or self.manual_mode
        try:
            if self.display is None:
                self.display = self.display_open()
            changed = self.display.set_profile(self.profile.name, self.profile.layer_name(layer), layer.endswith("+"),
                                               control=self.display_control_label(layer, previous),
                                               hid_path=getattr(self.joystick, "hid_path", None))
            if changed:
                self.display_status = tr("Čekám na potvrzení displeje…", "Waiting for display confirmation…")
            warning = self.display.refresh()
        except OSError as error:
            self.display_status = str(error)
        else:
            shown = self.display.shown_profile
            if warning or shown is not None:
                self.display_status = warning or shown
            elif self.display_status == self.profile.name:
                self.display_status = tr("Vyber stránku Black Adders Profiler na displeji.", "Select the Black Adders Profiler page on the display.")

    def clear_display(self):
        self.display_controls.clear()
        if self.display is not None:
            try:
                self.display.set_profile(None)
            except OSError:
                pass
        self.display_status = tr("Displej se připojí při aktivaci profilu.", "The display connects when a profile is activated.")

    def close_virtual_axes(self, *, keep_device=False):
        self.latest_virtual_axes = {}
        had_buttons, self.virtual_buttons_active = self.virtual_buttons_active, False
        if self.virtual_axes is not None:
            output, self.virtual_axes = self.virtual_axes, None
            if keep_device and self.keep_virtual_axes:
                try:
                    if had_buttons:
                        output.update_buttons(())
                    output.update({})
                except OSError:
                    try:
                        output.close()
                    except OSError:
                        pass
                    raise
                self.idle_virtual_axes = output
            else:
                output.close()

    def virtual_output_failed(self, error, context):
        try:
            self.close_virtual_axes()
        except OSError:
            pass
        if not self.output_active():
            self.activate.configure(text=tr("Aktivovat", "Activate"))
            self.clear_display()
            self.refresh_tray()
        self.report(f"{context} · {error}", warning=True)

    def update_virtual_buttons(self, buttons):
        try:
            self.virtual_axes.update_buttons(buttons)
        except OSError as error:
            self.virtual_output_failed(error, tr("Virtuální tlačítka", "Virtual buttons"))

    def stop_output(self):
        self.native_active = False
        self.clear_display()
        try:
            self.engine.close()
        except OSError as error:
            self.report(tr(f"Uvolnění kláves: {error}", f"Releasing keys · {error}"), warning=True)
        try:
            self.close_virtual_axes(keep_device=not self.closing)
        except OSError as error:
            self.report(tr(f"Uvolnění virtuálních os: {error}", f"Releasing virtual axes · {error}"), warning=True)
        self.activate.configure(text=tr("Aktivovat", "Activate"))
        self.refresh_tray()

    def refresh_monitor(self, buttons, axes, hats, previous):
        if self.joystick is not None:
            if self.sst_profile is not None:
                name = self.sst_profile.stem
                if self.sst_confirmed:
                    self.live_mode.configure(text=f"Logitech SST · {name}", fg=ACCENT)
                else:
                    self.live_mode.configure(text=tr("Stav profilu Logitech není potvrzený.",
                                                     "Logitech profile state is unconfirmed."), fg=WARN)
            else:
                mode = self.engine.layer or self.manual_mode
                armed = tr(" · aktivní", " · active") if self.output_active() else ""
                self.live_mode.configure(text=f"{self.profile.layer_name(mode)}{armed}", fg=ACCENT)
        for axis, (bar, label_value) in self.axis_values.items():
            value = axes.get(axis)
            bar.configure(value=(value + 1) * 100 if value is not None else 0)
            label_value.configure(text=f"{value:+.2f}" if value is not None else "–")
        shown = " ".join(f"B{button:02}" for button in sorted(buttons)) or "–"
        pov = DIRECTION_LABELS.get(hats[0], "–") if hats else "–"
        self.live_buttons.configure(text=tr(f"Tlačítka   {shown}\nPOV 1      {pov}", f"Buttons   {shown}\nPOV 1     {pov}"))
        for control in previous ^ self.engine.active:
            if self.tree.exists(control):
                binding = self.profile.binding(self.layer, control)
                inherited = binding and control not in self.profile.bindings[self.layer]
                self.tree.item(control, tags=self.row_tags(control, bool(inherited)))

    def poll(self):
        now = time.monotonic()
        if self.closing:
            return
        if self.joystick is None and now >= self.next_scan and not self.system_busy:
            self.next_scan = now + 2
            try:
                if self.sst_profile is None:
                    self.joystick = self.joystick_type.open()
                else:
                    self.joystick = self.joystick_type.open(unfiltered_buttons=False)
            except OSError as error:
                self.connection.configure(text=tr("Vstup nedostupný", "Input unavailable"), fg=WARN)
                self.live_mode.configure(text=str(error), fg=WARN)
            else:
                self.connection.configure(text=tr("X52 Pro připojený", "X52 Pro connected") if self.joystick
                                          else tr("X52 Pro odpojený", "X52 Pro disconnected"),
                                          fg=ACCENT if self.joystick else MUTED)
                if not self.joystick:
                    self.live_mode.configure(text=tr("Připoj X52 Pro přes USB.", "Connect the X52 Pro via USB."), fg=MUTED)
        if self.capture and now > self.capture:
            self.start_capture()
            self.report(tr("Zachytávání vypršelo. Zkus to znovu.", "Control detection timed out. Try again."), warning=True)
        if self.joystick is not None:
            try:
                buttons, axes, hats = self.joystick.read()
            except OSError as error:
                self.disconnect(error)
            else:
                self.latest_axes = axes
                previous = self.engine.active.copy()
                previous_layer = self.engine.layer
                send = (now >= self.output_ready
                        and not self.root.tk.call("focus", "-displayof", self.root))
                try:
                    self.engine.update(self.profile, buttons, axes, hats, self.manual_mode, self.automatic(), send,
                                       button_output=self.update_virtual_buttons if self.virtual_buttons_active else None)
                except OSError as error:
                    if self.virtual_axes is None and not self.native_active:
                        self.stop_output()
                    else:
                        try:
                            self.engine.close()
                        except OSError:
                            pass
                    self.report(tr(f"Výstup kláves: {error}", f"Keyboard output · {error}"), warning=True)
                self.follow_layer(previous_layer)
                if self.restore_pending and not self.system_busy and not self._current_grab():
                    self.activate_profile(background=True)
                if self.virtual_axes is not None and now >= self.output_ready:
                    values = virtual_axis_values(self.profile.virtual_routes_for(self.engine.layer), axes)
                    try:
                        self.virtual_axes.update(values)
                    except OSError as error:
                        self.virtual_output_failed(error, tr("Virtuální osy", "Virtual axes"))
                    else:
                        self.latest_virtual_axes = values
                if self.output_active():
                    self.update_display(previous)
                if previous != self.engine.active or now >= self.next_monitor_refresh:
                    self.refresh_monitor(buttons, axes, hats, previous)
                    self.next_monitor_refresh = now + 0.05
                rising = self.engine.active - previous
                if self.capture:
                    self.capture_input(rising)
                elif previous_layer is not None:
                    self.reveal_input(rising)
        deadline = self.engine.next_deadline
        delay = min(12, max(1, ceil((deadline - time.monotonic()) * 1000))) if deadline is not None else 12
        if getattr(self.joystick, "has_pending_reports", False):
            delay = min(delay, 4)
        self.root.after(delay, self.poll)

    def disconnect(self, error):
        previous = self.engine.active.copy()
        self.restore_pending = self.restore_pending or self.current_profile_active()
        if self.sst_profile is None:
            self.stop_output()
        else:
            self.sst_confirmed = False
        self.engine.reset()
        try:
            self.joystick.close()
        except OSError:
            pass
        self.joystick = None
        self.latest_axes = {}
        self.next_scan = time.monotonic() + 2
        self.capture = None
        self.detect.configure(text=tr("Zachytit ovladač", "Detect control"))
        self.connection.configure(text=tr("X52 Pro odpojený", "X52 Pro disconnected"), fg=MUTED)
        self.live_mode.configure(text=tr("Připoj X52 Pro přes USB.", "Connect the X52 Pro via USB."), fg=MUTED)
        self.refresh_monitor((), {}, (), previous)
        self.report(tr(f"Spojení s joystickem skončilo: {error}", f"Joystick connection ended · {error}"), warning=True)

    def close(self):
        if self.update_busy:
            return
        if self.dirty and not self.root.winfo_viewable():
            self.show_window()
        if not self.can_switch():
            return
        self.shutdown()

    def shutdown(self):
        if not self.clear_sst():
            return
        self.closing = True
        self.stop_output()
        if self.idle_virtual_axes is not None:
            output, self.idle_virtual_axes = self.idle_virtual_axes, None
            try:
                output.close()
            except OSError:
                pass
        if self.display is not None:
            try:
                self.display.close()
            except OSError:
                pass
        if self.tray is not None:
            self.tray.close()
        if self.joystick is not None:
            try:
                self.joystick.close()
            except OSError:
                pass
        self.root.destroy()


def main():
    from .single_instance import open_instance

    state_directory = legacy_library_path().parent
    set_language(read_language(state_directory))
    localize_controls()
    if sys.platform != "win32" and not sys.platform.startswith("linux"):
        _startup_error(tr("Podporované systémy jsou Windows a Linux.", "Windows and Linux are supported."))
        return
    try:
        instance = open_instance(state_directory)
    except OSError as error:
        _startup_error(tr("Kontrola spuštěné instance selhala.", "Could not check for a running instance.")
                       + f"\n\n{error}")
        return
    if instance is None:
        return
    try:
        _run_window(instance)
    finally:
        instance.close()


def _startup_error(message):
    root = tk.Tk()
    root.withdraw()
    try:
        messagebox.showerror(APP_NAME, message, parent=root)
    finally:
        root.destroy()


def _run_window(instance):
    global FONT
    at_login = "--autostart" in sys.argv[1:]
    root = tk.Tk() if sys.platform == "win32" else tk.Tk(className="Blackaddersprofiler")
    if at_login:
        root.withdraw()
    if sys.platform != "win32":
        FONT = font.nametofont("TkDefaultFont", root).actual("family")
    if sys.platform == "win32":
        from . import native_windows
        from .mfd import open_display
        from .sst_windows import set_profile as set_sst_profile
        from .tray_windows import WindowsTray
        from .windows import WindowsJoystick, WindowsKeyboard
        app = Profiler(root, WindowsJoystick, WindowsKeyboard, native_backend=native_windows,
                       display_open=open_display, tray_type=WindowsTray, at_login=at_login,
                       sst_set_profile=set_sst_profile)
    else:
        from .mfd import open_display
        from .linux import LinuxJoystick, LinuxKeyboard
        from .tray_linux import LinuxTray
        from .virtual_linux import LinuxVirtualAxes
        app = Profiler(root, LinuxJoystick, LinuxKeyboard, LinuxVirtualAxes,
                       display_open=open_display, tray_type=LinuxTray, at_login=at_login,
                       keep_virtual_axes=True)
    if at_login:
        def show_without_tray():
            if app.tray is None or not app.tray.available:
                root.deiconify()

        # Linux StatusNotifier connects asynchronously while Tk is running.
        root.after(750 if app.tray is not None else 0, show_without_tray)

    def show_on_request():
        try:
            requested = instance.take_activation_request()
        except OSError:
            app.report(tr("Nepodařilo se přijmout požadavek na otevření okna.",
                          "Could not receive the request to open this window."), warning=True)
            return
        if requested:
            app.show_window()
        root.after(150, show_on_request)

    root.after(150, show_on_request)
    root.mainloop()
