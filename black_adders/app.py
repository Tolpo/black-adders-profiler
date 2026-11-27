import sys
import time
import tkinter as tk
from dataclasses import replace
from math import ceil
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
from tkinter import filedialog, font, messagebox, ttk
from uuid import uuid4

from . import APP_NAME, VERSION
from .branding import APP_ICON, HEADER_ICON, WINDOWS_ICON
from .controls import AXES, AXIS_LABELS, BUTTON_LABELS, CONTROLS, DIRECTION_LABELS, NATIVE_AXIS, virtual_axis_values, VIRTUAL_AXES
from .engine import Engine
from .key_capture import capture_keys
from .keys import KEYS
from .macro_editor import open_macro_editor
from .profile import Binding, LAYERS, MODES, Profile, legacy_library_path, library_path, load_profile, save_profile
from .startup_profile import StartupProfileState, migrate_library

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
                 native_backend=None, display_open=None, tray_type=None, at_login=False):
        self.root = root
        self.joystick_type = joystick_type
        self.keyboard_type = keyboard_type
        self.virtual_axes_type = virtual_axes_type
        self.virtual_axes = None
        self.native_backend = native_backend
        self.native_active = False
        self.display_open = display_open
        self.display = None
        self.display_controls = []
        self.display_status = "Displej se připojí při aktivaci profilu."
        self.tray = None
        self.system_busy = False
        self.latest_axes = {}
        self.joystick = None
        self.engine = Engine()
        self.profile = Profile()
        self.path = None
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
        try:
            migrate_library(legacy, self.directory)
        except OSError as error:
            migration_error = error
            self.directory = legacy
        self.startup_profile = StartupProfileState(self.directory, state_directory=self.state_directory)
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
            self.report(f"Profil {self.profile.name} se aktivuje po připojení X52 Pro.")
        else:
            if self.library:
                self.open_library(self.library[0][1], background=at_login)
            if restore:
                self.report("Poslední používaný profil není dostupný. Aktivuj uložený profil z knihovny.", warning=True)
        if migration_error is not None:
            self.report(f"Knihovna profilů je dočasně v původní složce. Přesun do Dokumentů se nezdařil. {migration_error}",
                        warning=True)
        self.refresh_profile()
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
        self.connection = label(header, "Hledám joystick…", color=MUTED, bg=FIELD, padx=12, pady=7)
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
        label(library, "Knihovna profilů", size=13, bold=True).pack(fill="x", pady=(0, 8))
        self.profile_box = ttk.Combobox(library, state="readonly", width=19)
        self.profile_box.pack(fill="x", pady=(0, 7))
        self.profile_box.bind("<<ComboboxSelected>>", self.select_library)
        file_actions = ttk.Frame(library)
        file_actions.pack(fill="x")
        for index, (text, command) in enumerate((("Nový", self.new), ("Import", self.import_file),
                                                   ("Export", self.export_file))):
            file_actions.columnconfigure(index, weight=1, uniform="file")
            ttk.Button(file_actions, text=text, command=command, width=5).grid(
                row=0, column=index, sticky="ew", padx=(0, 4) if index < 2 else 0)

        live = panel(sidebar, padx=13, pady=12)
        live.pack(fill="both", expand=True)
        label(live, "Monitor vstupů", size=13, bold=True).pack(fill="x", pady=(0, 6))
        self.live_mode = label(live, "Připoj X52 Pro přes USB.", color=MUTED, wraplength=235, justify="left")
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
        self.live_buttons = label(live, "Tlačítka   –\nPOV 1      –", color=MUTED, wraplength=236, justify="left")
        self.live_buttons.pack(fill="x", pady=(10, 4))
        ttk.Button(live, text="Osy a zařízení", command=self.device_settings).pack(fill="x", pady=(6, 0))

        editor = panel(content, padx=15, pady=12)
        editor.grid(row=0, column=1, sticky="nsew")
        head = ttk.Frame(editor)
        head.pack(fill="x", pady=(0, 11))
        head.columnconfigure(0, weight=1)
        self.profile_title = label(head, size=17, bold=True)
        self.profile_title.grid(row=0, column=0, sticky="ew")
        ttk.Button(head, text="Nastavení", command=self.settings).grid(row=0, column=3, padx=(7, 0))
        ttk.Button(head, text="Uložit", command=self.save).grid(row=0, column=2, padx=(7, 0))
        self.activate = ttk.Button(head, text="Aktivovat", style="Accent.TButton", command=self.toggle_output)
        self.activate.grid(row=0, column=1)

        self.mode_layout = ttk.Frame(editor)
        self.mode_layout.pack(fill="x", pady=(0, 9))
        self.mode_buttons = {}
        for layer in LAYERS:
            title = f"{layer[0]} + Pinkie" if layer.endswith("+") else f"Režim {layer}"
            self.mode_buttons[layer] = ttk.Button(self.mode_layout, text=title,
                                                 command=lambda chosen=layer: self.select_layer(chosen))

        toolbar = ttk.Frame(editor)
        toolbar.pack(fill="x", pady=(0, 8))
        self.layer_title = label(toolbar, bold=True)
        self.layer_title.pack(side="left", fill="x", expand=True)
        self.assigned_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(toolbar, text="Jen přiřazené", variable=self.assigned_only,
                        command=self.refresh_filter).pack(side="right", padx=(8, 0))
        self.filter = tk.StringVar()
        label(toolbar, "Hledat", color=MUTED).pack(side="left", padx=(8, 6))
        ttk.Entry(toolbar, textvariable=self.filter, width=18).pack(side="left")
        self.filter.trace_add("write", lambda *_: self.refresh_filter())

        table = ttk.Frame(editor)
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=("control", "keys", "label"), show="headings", selectmode="browse")
        self.tree.heading("control", text="Ovladač", anchor="w")
        self.tree.heading("keys", text="Výstup", anchor="w")
        self.tree.heading("label", text="Popis", anchor="w")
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
        self.detect = ttk.Button(buttons, text="Zachytit ovladač", command=self.start_capture)
        self.detect.pack(side="left")
        ttk.Button(buttons, text="Výstup os", command=self.axis_settings).pack(side="left", padx=(7, 0))
        ttk.Button(buttons, text="Odebrat přiřazení", command=self.remove_binding).pack(side="right")
        ttk.Button(buttons, text="Upravit přiřazení", command=self.edit_row).pack(side="right", padx=(0, 7))

        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x", pady=(8, 0))
        self.status = label(footer, "Vyber ovladač dvojklikem a přiřaď mu klávesy.", color=MUTED, bg=BG)
        self.status.pack(side="left", fill="x", expand=True)
        label(footer, f"v{VERSION}", color=MUTED, bg=BG, size=9).pack(side="right", padx=(8, 0))

    def report(self, text, warning=False):
        self.status.configure(text=text, fg=WARN if warning else MUTED)

    def tray_menu(self):
        return [(name, path, path == self.path and self.output_active()) for name, path in self.library]

    def choose_tray_profile(self, path):
        if self.system_busy:
            self.show_window()
            return
        if self.path != path:
            if self.dirty:
                self.show_window()
            if not self.can_switch() or not self.open_library(path):
                return
        if not self.output_active():
            self.activate_profile()

    def refresh_tray(self):
        if self.tray is not None:
            title = f"{APP_NAME} · {self.profile.name}" if self.output_active() else APP_NAME
            self.tray.update_tooltip(title)

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide_or_close(self):
        if self.tray is None or not self.tray.available:
            self.close()
        else:
            self.root.withdraw()

    def refresh_library(self):
        self.library = []
        if self.directory.is_dir():
            try:
                for path in self.directory.glob("*.bap.json"):
                    try:
                        profile = load_profile(path)
                    except (OSError, ValueError, RecursionError):
                        continue
                    self.library.append((profile.name, path))
            except OSError as error:
                self.report(str(error), warning=True)
        self.library.sort(key=lambda item: (item[0].casefold(), item[1].name))
        self.profile_box["values"] = [title for title, _ in self.library]
        self.restore_library_selection()
        self.refresh_tray()

    def restore_library_selection(self):
        index = next((i for i, (_, path) in enumerate(self.library) if path == self.path), None)
        if index is None:
            self.profile_box.set("Vybrat uložený profil…")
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
        try:
            profile = load_profile(path)
        except (OSError, ValueError, RecursionError) as error:
            if not background:
                messagebox.showerror("Otevření profilu", str(error), parent=self.root)
            return False
        self.use_profile(profile, path)
        self.report(f"Profil {profile.name} je otevřený.")
        return True

    def use_profile(self, profile, path=None, dirty=False):
        self.stop_output()
        self.restore_pending = False
        self.profile = profile
        self.path = path
        self.dirty = dirty
        self.revealed_control = None
        self.layer = self.manual_mode = profile.mode_for("1")
        if self.automatic() and self.engine.hardware_mode is not None:
            shifted = profile.pinkie and "b6" in self.engine.active
            self.layer = profile.mode_for(self.engine.hardware_mode) + ("+" if shifted else "")
        self.refresh_profile()
        self.restore_library_selection()
        self.refresh_tray()

    def refresh_profile(self):
        name = self.profile.name
        title = name if len(name) <= 28 else name[:27] + "…"
        self.profile_title.configure(text=title + (" *" if self.dirty else ""))
        visible_layers = [layer for layer in LAYERS if layer[0] in self.profile.enabled_modes]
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
            keys = ("Časované klávesy" if binding.macro else " + ".join(binding.keys)) if binding else ""
            if binding and binding.wheel:
                keys = "Rolování nahoru" if binding.wheel > 0 else "Rolování dolů"
            description = binding.label if binding else ""
            inherited = binding and control not in self.profile.bindings[self.layer]
            if source in routes:
                if control.endswith("+"):
                    continue
                target = routes[source]
                keys = "Nativní osa X52 Pro" if target == NATIVE_AXIS else f"Virtuální osa {target}"
                text, description = AXIS_LABELS[source], ""
                inherited = source not in self.profile.axis_routes[self.layer]
            if not description and inherited:
                description = "Převzato ze základní vrstvy"
            if self.profile.pinkie and control == "b6":
                description = "Přepíná vrstvu Pinkie"
            if self.automatic() and control in ("b28", "b29", "b30"):
                description = "Přepíná aktivní režim"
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
        if layer not in self.profile.active_layers:
            return
        self.layer = layer
        self.manual_mode = layer[0]
        self.refresh_profile()

    def follow_layer(self, previous):
        layer = self.engine.layer
        if self.automatic() and layer is not None and layer != previous and layer != self.layer:
            # Follow hardware changes while letting a manually selected tab stay open in between.
            self.layer = layer
            self.refresh_profile()

    def edited(self):
        self.dirty = True
        self.refresh_profile()

    def can_switch(self):
        if self.system_busy:
            self.report("Počkej na dokončení změny zařízení.")
            return False
        if not self.dirty:
            return True
        result = messagebox.askyesnocancel("Změny profilu", "Uložit změny v otevřeném profilu?", parent=self.root)
        return result is False or (result is True and self.save())

    def new(self):
        if self.can_switch():
            self.use_profile(Profile())
            self.settings()

    def save_shortcut(self, _event):
        self.save()
        return "break"

    def save(self):
        path = self.path or self.directory / f"{uuid4().hex}.bap.json"
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            save_profile(self.profile, path)
        except OSError as error:
            messagebox.showerror("Uložení profilu", str(error), parent=self.root)
            return False
        self.path, self.dirty = path, False
        self.refresh_profile()
        self.refresh_library()
        self.report(f"Profil {self.profile.name} byl uložený do knihovny.")
        if self.output_active():
            self.remember_active_profile()
        return True

    def import_file(self):
        file = filedialog.askopenfilename(parent=self.root, title="Importovat profil X52 Pro",
                                          filetypes=[("Profily X52 Pro", ("*.pr0", "*.json")), ("Všechny soubory", "*")])
        if not file:
            return
        try:
            if Path(file).suffix.casefold() == ".pr0":
                from .legacy import import_pr0
                profile, notes = import_pr0(file)
            else:
                profile, notes = load_profile(file), []
        except (OSError, ValueError, RecursionError) as error:
            messagebox.showerror("Import profilu", str(error), parent=self.root)
            return
        if self.can_switch():
            self.use_profile(profile, dirty=True)
            if notes:
                self.import_report(notes)
            mode = profile.mode_for("1")
            routes = profile.routes_for(mode)
            if routes.get("MicroX") == "X" and routes.get("MicroY") == "Y":
                self.report(f"{profile.name} · Microstick posílá virtuální osy X a Y v režimu {mode}.")
            else:
                self.report(f"Profil {profile.name} je připravený k uložení.")

    def import_report(self, notes):
        window, body = self.open_dialog("Výsledek importu .pr0", 590)
        label(body, "Přeskočené položky", size=14, bold=True).pack(anchor="w", pady=(0, 8))
        reading = ttk.Frame(body)
        reading.pack(fill="both", expand=True, pady=(0, 12))
        area = tk.Text(reading, height=13, wrap="word", bg=FIELD, fg=TEXT, relief="flat", padx=8, pady=8)
        bar = ttk.Scrollbar(reading, command=area.yview)
        area.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        area.pack(fill="both", expand=True)
        area.insert("1.0", "\n".join(f"• {note}" for note in notes))
        area.configure(state="disabled")
        ttk.Button(body, text="Zavřít", command=window.destroy).pack(side="right")

    def export_file(self):
        file = filedialog.asksaveasfilename(parent=self.root, title="Exportovat profil",
                                            defaultextension=".bap.json",
                                            filetypes=[("Profil Black Adders", "*.bap.json")])
        if not file:
            return
        try:
            save_profile(self.profile, file)
        except OSError as error:
            messagebox.showerror("Export profilu", str(error), parent=self.root)
            return
        self.report(f"Profil byl exportovaný do {Path(file).name}.")

    def open_dialog(self, title, width):
        if self.capture:
            self.start_capture()
        window = tk.Toplevel(self.root)
        window.title(title)
        window.configure(bg=PANEL)
        window.transient(self.root)
        window.minsize(width, 1)
        window.resizable(True, False)
        window.grab_set()
        body = ttk.Frame(window, padding=17)
        body.pack(fill="both", expand=True)
        window.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2
        y = self.root.winfo_rooty() + 105
        window.geometry(f"+{x}+{y}")
        window.bind("<Escape>", lambda _event: window.destroy())
        return window, body

    def settings(self):
        from .autostart import is_enabled, set_enabled

        window, body = self.open_dialog("Nastavení", 390)
        profile = self.profile
        name = tk.StringVar(value=profile.name)
        label(body, "Název profilu", bold=True).pack(fill="x")
        entry = ttk.Entry(body, textvariable=name)
        entry.pack(fill="x", pady=(3, 12))
        mode_auto = tk.BooleanVar(value=self.automatic())
        ttk.Checkbutton(body, text="Používat fyzický volič režimů", variable=mode_auto).pack(anchor="w")
        pinkie = tk.BooleanVar(value=profile.pinkie)
        ttk.Checkbutton(body, text="Používat vrstvu Pinkie", variable=pinkie).pack(anchor="w", pady=(5, 12))
        label(body, "Režimy v profilu", bold=True).pack(fill="x")
        mode_choices = ttk.Frame(body)
        mode_choices.pack(fill="x", pady=(4, 5))
        enabled = {mode: tk.BooleanVar(value=mode in profile.enabled_modes) for mode in MODES}
        for mode, variable in enabled.items():
            ttk.Checkbutton(mode_choices, text=f"Režim {mode}", variable=variable).pack(side="left", padx=(0, 10))
        label(body, "Poloha vypnutého režimu použije první zapnutý režim.",
              color=MUTED, wraplength=345, justify="left").pack(fill="x", pady=(0, 12))
        threshold = tk.DoubleVar(value=profile.threshold * 100)
        cutoff = label(body, bold=True)
        cutoff.pack(fill="x")
        threshold.trace_add("write", lambda *_: cutoff.configure(text=f"Práh pro přiřazení os   {threshold.get():.0f} %"))
        ttk.Scale(body, from_=20, to=95, variable=threshold).pack(fill="x", pady=(5, 14))
        cutoff.configure(text=f"Práh pro přiřazení os   {threshold.get():.0f} %")
        label(body, "Spouštění aplikace", bold=True).pack(fill="x", pady=(0, 4))
        try:
            startup_enabled = is_enabled()
        except OSError as error:
            startup_enabled = None
            label(body, str(error), color=WARN, wraplength=345, justify="left").pack(fill="x", pady=(0, 10))
        startup = tk.BooleanVar(value=bool(startup_enabled))
        ttk.Checkbutton(body, text="Spustit se systémem", variable=startup,
                        state="disabled" if startup_enabled is None else "normal").pack(anchor="w", pady=(0, 5))
        restore_initial = self.startup_profile.restore_on_login()
        restore = tk.BooleanVar(value=restore_initial)
        ttk.Checkbutton(body, text="Při přihlášení aktivovat poslední profil", variable=restore).pack(anchor="w", pady=(0, 14))

        def apply():
            if self.profile is not profile:
                window.destroy()
                return
            title = name.get().strip()
            if not title or len(title) > 100:
                messagebox.showerror("Nastavení profilu", "Zadej název o délce 1 až 100 znaků.", parent=window)
                return
            modes = tuple(mode for mode, variable in enabled.items() if variable.get())
            if not modes:
                messagebox.showerror("Nastavení profilu", "Ponech zapnutý alespoň jeden režim.", parent=window)
                return
            cutoff_percent = threshold.get()
            cutoff_value = profile.threshold if cutoff_percent == profile.threshold * 100 else round(cutoff_percent) / 100
            updated = replace(profile, name=title, pinkie=pinkie.get(), threshold=cutoff_value,
                              automatic=mode_auto.get(), enabled_modes=modes)
            if conflict := updated.conflicting_axis_layer():
                mode_name = updated.layer_name(conflict)
                messagebox.showerror("Nastavení profilu", f"V režimu {mode_name} vede více vstupů na stejnou virtuální osu.",
                                     parent=window)
                return
            if startup_enabled is not None and startup.get() != startup_enabled:
                try:
                    set_enabled(startup.get())
                except OSError as error:
                    messagebox.showerror("Spuštění se systémem", str(error), parent=window)
                    return
            if restore.get() != restore_initial:
                try:
                    self.startup_profile.set_restore_on_login(restore.get())
                except OSError as error:
                    messagebox.showerror("Aktivace profilu při přihlášení", str(error), parent=window)
                    return
                if not restore.get():
                    self.restore_pending = False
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

        ttk.Button(body, text="Potvrdit", style="Accent.TButton", command=apply).pack(side="right")
        ttk.Button(body, text="Zrušit", command=window.destroy).pack(side="right", padx=(0, 7))
        window.bind("<Return>", lambda _event: apply())
        entry.select_range(0, "end")
        entry.focus_set()

    def axis_settings(self, selected=None):
        layer = self.layer
        window, body = self.open_dialog("Výstup os", 495)
        label(body, "Výstup os", size=15, bold=True).pack(fill="x")
        label(body, self.profile.layer_name(layer), color=MUTED).pack(fill="x", pady=(2, 12))
        mapping = ttk.Frame(body)
        mapping.pack(fill="x")
        mapping.columnconfigure(1, weight=1)
        screen_to_target = {"Původní vstup / klávesy": "", "Nativní osa X52 Pro": NATIVE_AXIS}
        if layer.endswith("+"):
            screen_to_target = {"Převzít ze základního režimu": None} | screen_to_target
        screen_to_target.update({f"Virtuální osa {axis}": axis for axis in VIRTUAL_AXES})
        target_to_screen = {target: choice for choice, target in screen_to_target.items()}
        combos = {}
        label(mapping, "Vstup X52 Pro", color=MUTED, bold=True).grid(row=0, column=0, sticky="w")
        label(mapping, "Výstup", color=MUTED, bold=True).grid(row=0, column=1, sticky="w")
        for index, axis in enumerate(AXES, 1):
            label(mapping, AXIS_LABELS[axis], bold=axis in ("MicroX", "MicroY")).grid(
                row=index, column=0, sticky="w", padx=(0, 20))
            control = ttk.Combobox(mapping, state="readonly", values=list(screen_to_target), width=32)
            saved = self.profile.axis_routes[layer].get(axis, None if layer.endswith("+") else "")
            control.set(target_to_screen[saved])
            control.grid(row=index, column=1, sticky="ew", pady=2)
            combos[axis] = control
        driver = "vJoy se zařízením č. 1" if sys.platform == "win32" else "virtuální joystick uinput"
        label(body, f"Nativní osy vybírej ve hře na X52 Pro. Virtuální osy předává hře {driver}.",
              color=MUTED, wraplength=445, justify="left").pack(fill="x", pady=(10, 12))

        def apply():
            if self.system_busy:
                messagebox.showinfo("Výstup os", "Počkej na dokončení změny zařízení.", parent=window)
                return
            chosen = {axis: screen_to_target[control.get()] for axis, control in combos.items()}
            shifted = layer.endswith("+")
            routes = {axis: target for axis, target in chosen.items() if target or (shifted and target == "")}
            updated = replace(self.profile, axis_routes=self.profile.axis_routes | {layer: routes})
            if candidate := updated.conflicting_axis_layer():
                name = updated.layer_name(candidate)
                messagebox.showerror("Výstup os", f"V režimu {name} je jedna výstupní osa zvolená vícekrát.",
                                     parent=window)
                return
            current = self.profile.axis_routes[layer] if shifted else self.profile.routes_for(layer)
            resume = current != routes and self.output_active()
            if current != routes:
                self.stop_output()
                self.profile.axis_routes[layer] = routes
                self.edited()
            window.destroy()
            if resume:
                self.activate_profile()

        ttk.Button(body, text="Potvrdit", style="Accent.TButton", command=apply).pack(side="right")
        ttk.Button(body, text="Zrušit", command=window.destroy).pack(side="right", padx=(0, 7))
        if selected in combos:
            combos[selected].focus_set()

    def system_action(self, action, success, progress):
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
            else:
                self.show_window()
                self.report(str(error), warning=True)

        Thread(target=work, daemon=True).start()
        self.root.after(80, complete)

    def device_settings(self):
        window, body = self.open_dialog("Osy a zařízení", 560)
        label(body, "Aktuální osy X52 Pro", size=15, bold=True).pack(fill="x", pady=(0, 7))
        table = ttk.Treeview(body, columns=("axis", "code", "value"), show="headings", height=10)
        for key, title, width in (("axis", "Rozpoznaná osa", 235), ("code", "Vstup", 110), ("value", "Poloha", 100)):
            table.heading(key, text=title, anchor="w")
            table.column(key, width=width, anchor="w")
        table.pack(fill="x")
        live = label(body, color=MUTED)
        live.pack(fill="x", pady=(4, 0))
        display = label(body, color=MUTED, wraplength=515, justify="left")
        display.pack(fill="x", pady=(3, 10))

        if self.native_backend is not None:
            label(body, "Nativní mapování ve Windows", size=12, bold=True).pack(fill="x")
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
                    detail.configure(text=f"Stav zařízení · {error}", fg=WARN)
                    return
                states = {"installed": "Nativní mapování je nainstalované", "partial": "Ve Windows je jiné mapování",
                          "not-installed": "Nativní mapování zatím není nainstalované"}
                pointer = {"enabled": "Saitek myš je zapnutá", "disabled": "Saitek myš je vypnutá",
                           "missing": "Saitek myš nebyla nalezena", "unavailable": "Saitek myš hlásí chybu zařízení"}
                can_restore = backup.is_file()
                status = f"{states.get(mapping, mapping)}. {pointer.get(mouse, mouse)}."
                if not can_restore:
                    status += " Obnovení mapování vyžaduje zálohu původních os."
                detail.configure(text=status, fg=MUTED)
                install.configure(state="disabled" if mapping == "installed" else "normal")
                restore.configure(state="normal" if can_restore else "disabled")
                mouse_button.configure(text="Obnovit myš" if mouse == "disabled" else "Vypnout myš",
                                       state="normal" if mouse in ("enabled", "disabled") else "disabled",
                                       command=lambda: change_mouse(mouse == "disabled"))

            def change_mapping(restore_mapping):
                if self.system_busy:
                    return
                title = "Obnovit mapování" if restore_mapping else "Nainstalovat nativní osy"
                text = ("Vrátit původní mapování X52 Pro ze zálohy?"
                        if restore_mapping else "Použít mapování pro X52 Pro z přiloženého instalátoru? "
                        "Původní hodnoty se zálohují. Ve hrách s limitem os může zmizet fyzická osa směru.")
                if not messagebox.askyesno(title, text, parent=window):
                    return
                self.stop_output()
                action = (self.native_backend.restore_native_mapping if restore_mapping
                          else self.native_backend.install_native_mapping)

                def done():
                    self.report("Mapování bylo změněné. Znovu připoj X52 Pro a spusť hru znovu.")
                    if window.winfo_exists():
                        show_mapping()

                self.system_action(lambda: action(backup), done, "Měním nativní mapování X52 Pro…")

            def change_mouse(enable):
                if self.system_busy:
                    return
                if enable:
                    self.stop_output()

                def done():
                    self.report("Saitek myš je obnovená." if enable else "Emulovaná myš microsticku je vypnutá.")
                    if window.winfo_exists():
                        show_mapping()

                self.system_action(lambda: self.native_backend.set_x52_mouse_enabled(enable), done,
                                   "Měním emulovanou myš Saitek…")

            install = ttk.Button(buttons, text="Nainstalovat nativní osy", command=lambda: change_mapping(False))
            install.pack(side="left")
            restore = ttk.Button(buttons, text="Obnovit mapování", command=lambda: change_mapping(True))
            restore.pack(side="left", padx=6)
            mouse_button = ttk.Button(buttons, text="Vypnout myš")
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
            live.configure(text=f"Windows / DirectInput · {len(order)} os" if sys.platform == "win32" and order
                           else f"Linux / evdev · {len(order)} os" if order else "Připoj X52 Pro pro výpis os.")
            display.configure(text=f"Displej X52 Pro · {self.display_status}")
            window.after(120, update_rows)

        ttk.Button(body, text="Zavřít", command=window.destroy).pack(side="right", pady=(6, 0))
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
            self.report("Ovladač teď přepíná vrstvy. Jeho chování změníš v nastavení.", warning=True)
            return
        layer = self.layer
        source = control[1:-1] if control.startswith("a") else None
        if source in profile.routes_for(layer):
            self.axis_settings(source)
            return
        window, body = self.open_dialog("Přiřazení ovladače", 490)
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
        actions.add(shortcut_tab, text="Klávesová zkratka")
        actions.add(macro_tab, text="Časované klávesy")

        label(shortcut_tab, "Klávesy · např. Ctrl + Shift + F", bold=True).pack(fill="x")
        sequence = ttk.Entry(shortcut_tab, textvariable=command)
        sequence.pack(fill="x", pady=(3, 8))
        shortcut_tools = ttk.Frame(shortcut_tab)
        shortcut_tools.pack(fill="x")
        ttk.Button(shortcut_tools, text="Zachytit zkratku…",
                   command=lambda: capture_keys(window, lambda keys: command.set(" + ".join(keys)))).pack(side="left")
        key_picker = ttk.Combobox(shortcut_tools, state="readonly", values=list(KEYS), width=16)
        key_picker.set("Přidat klávesu…")
        key_picker.pack(side="left", padx=(8, 0))

        def append_key(_event):
            value = command.get().strip()
            command.set(f"{value} + {key_picker.get()}" if value else key_picker.get())
            key_picker.set("Přidat klávesu…")

        key_picker.bind("<<ComboboxSelected>>", append_key)

        macro_summary = label(macro_tab, color=MUTED)
        macro_summary.pack(fill="x", pady=(0, 8))
        macro_button = ttk.Button(macro_tab)
        macro_button.pack(anchor="w")

        def draft_macro(value):
            nonlocal macro
            macro = value
            if macro is None:
                macro_summary.configure(text="Přidej akce pro stisk, držení nebo puštění.")
                macro_button.configure(text="Vytvořit makro…")
            else:
                macro_summary.configure(text=f"Počet kroků · Stisk {len(macro.press)} · Držení {len(macro.repeat)}"
                                             f" · Puštění {len(macro.release)}")
                macro_button.configure(text="Zobrazit a upravit makro…")

        macro_button.configure(command=lambda: open_macro_editor(window, macro, draft_macro))
        draft_macro(macro)
        if macro:
            actions.select(macro_tab)
        elif current.wheel:
            wheel_tab = ttk.Frame(actions, padding=10)
            actions.add(wheel_tab, text="Rolování")
            label(wheel_tab, "Rolování nahoru" if current.wheel > 0 else "Rolování dolů").pack(fill="x")
            actions.select(wheel_tab)

        label(body, "Popis akce", bold=True).pack(fill="x")
        ttk.Entry(body, textvariable=description).pack(fill="x", pady=(3, 14))

        def apply():
            if self.profile is not profile:
                window.destroy()
                return
            text = description.get().strip()
            if len(text) > 120:
                messagebox.showerror("Přiřazení ovladače", "Popis může mít nejvýše 120 znaků.", parent=window)
                return
            selected = actions.select()
            if selected == str(shortcut_tab):
                names = {name.casefold(): name for name in KEYS}
                keys = tuple(names.get(part.strip().casefold()) for part in command.get().split("+"))
                if len(keys) > 8 or None in keys or len(set(keys)) != len(keys):
                    messagebox.showerror("Klávesová zkratka", "Vyber 1 až 8 různých kláves.", parent=window)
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

        ttk.Button(body, text="Potvrdit", style="Accent.TButton", command=apply).pack(side="right")
        ttk.Button(body, text="Zrušit", command=window.destroy).pack(side="right", padx=(0, 7))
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
                self.report("Vrstva Pinkie znovu používá základní přiřazení.")
            else:
                mapping[control] = Binding(())
                self.report("Přiřazení je vypnuté v této vrstvě. Dalším odebráním obnovíš převzetí.")
            self.edited()
        elif control in mapping:
            mapping.pop(control)
            self.edited()

    def start_capture(self):
        if self.capture:
            self.capture = None
            self.detect.configure(text="Zachytit ovladač")
            self.report("Zachytávání skončilo.")
            return
        if self.joystick is None:
            self.report("Nejdřív připoj X52 Pro.", warning=True)
            return
        self.capture = time.monotonic() + 12
        self.detect.configure(text="Zrušit zachytávání")
        self.report("Stiskni tlačítko, vychyl osu nebo použij klobouček.")

    @staticmethod
    def pressed_control(rising, priority):
        controls = sorted(rising & CONTROLS.keys())
        return next((control for prefix in priority for control in controls if control.startswith(prefix)), None)

    def reveal_input(self, rising):
        if not rising or not self.root.winfo_viewable() or self.root.grab_current() is not None:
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
        self.detect.configure(text="Zachytit ovladač")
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

    def toggle_output(self):
        if self.system_busy:
            return
        if self.output_active():
            self.stop_output()
            self.report("Výstup profilu je vypnutý.")
            return
        self.activate_profile()

    def activate_profile(self, *, background=False):
        self.restore_pending = False

        def failed(text):
            if not background:
                self.show_window()
            self.report(text, warning=True)

        if self.joystick is None:
            failed("Připoj X52 Pro, potom aktivuj profil.")
            return
        if self.native_backend is not None and self.profile.uses_micro_axes():
            try:
                mouse = self.native_backend.x52_mouse_status()
            except OSError as error:
                failed(f"Stav emulované myši · {error}")
                return
            if mouse == "enabled":
                if background:
                    failed("Profil při přihlášení potřebuje vypnout myš Saitek. Aktivuj ho ručně a potvrď změnu.")
                    return
                self.show_window()
                self.system_action(lambda: self.native_backend.set_x52_mouse_enabled(False), self.start_output,
                                   "Vypínám emulovanou myš microsticku. Windows může požádat o potvrzení.")
                return
            if mouse == "unavailable":
                failed("Saitek myš hlásí chybu zařízení. Zkontroluj stav v Osy a zařízení.")
                return
        self.start_output()

    def start_output(self):
        if self.joystick is None:
            self.report("Připoj X52 Pro a znovu aktivuj profil.", warning=True)
            return
        errors = []
        try:
            self.engine.keyboard = self.keyboard_type()
        except OSError as error:
            errors.append(f"Klávesy · {error}")
        targets = {target for layer in self.profile.active_layers
                   for target in self.profile.virtual_routes_for(layer).values()}
        native_axes = {source for layer in self.profile.active_layers
                       for source, target in self.profile.routes_for(layer).items() if target == NATIVE_AXIS}
        self.native_active = bool(native_axes & self.latest_axes.keys())
        if missing := native_axes - self.latest_axes.keys():
            errors.append("Nedostupné nativní osy · " + ", ".join(AXIS_LABELS[axis] for axis in sorted(missing)))
        if targets and self.virtual_axes_type is not None:
            try:
                self.virtual_axes = self.virtual_axes_type(axis_names=targets)
            except OSError as error:
                errors.append(f"Virtuální osy · {error}")
        if errors:
            self.report(" | ".join(errors), warning=True)
        if not self.output_active():
            return
        self.output_ready = time.monotonic() + 0.35
        self.activate.configure(text="Deaktivovat")
        if not errors:
            self.report("Profil je aktivní. Přepni do hry a nech toto okno otevřené nebo minimalizované.")
        self.refresh_tray()
        self.remember_active_profile()

    def remember_active_profile(self):
        if self.path is not None:
            try:
                self.startup_profile.remember(self.path)
            except OSError as error:
                self.report(f"Uložení posledního používaného profilu · {error}", warning=True)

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
                self.display_status = "Čekám na potvrzení displeje…"
            warning = self.display.refresh()
        except OSError as error:
            self.display_status = str(error)
        else:
            shown = self.display.shown_profile
            if warning or shown is not None:
                self.display_status = warning or shown
            elif self.display_status == self.profile.name:
                self.display_status = "Vyber stránku Black Adders Profiler na displeji."

    def clear_display(self):
        self.display_controls.clear()
        if self.display is not None:
            try:
                self.display.set_profile(None)
            except OSError:
                pass
        self.display_status = "Displej se připojí při aktivaci profilu."

    def close_virtual_axes(self):
        if self.virtual_axes is not None:
            output, self.virtual_axes = self.virtual_axes, None
            output.close()

    def stop_output(self):
        self.native_active = False
        self.clear_display()
        try:
            self.engine.close()
        except OSError as error:
            self.report(f"Uvolnění kláves: {error}", warning=True)
        try:
            self.close_virtual_axes()
        except OSError as error:
            self.report(f"Uvolnění virtuálních os: {error}", warning=True)
        self.activate.configure(text="Aktivovat")
        self.refresh_tray()

    def refresh_monitor(self, buttons, axes, hats, previous):
        if self.joystick is not None:
            mode = self.engine.layer or self.manual_mode
            armed = " · aktivní" if self.output_active() else ""
            self.live_mode.configure(text=f"{self.profile.layer_name(mode)}{armed}", fg=ACCENT)
        for axis, (bar, label_value) in self.axis_values.items():
            value = axes.get(axis)
            bar.configure(value=(value + 1) * 100 if value is not None else 0)
            label_value.configure(text=f"{value:+.2f}" if value is not None else "–")
        shown = " ".join(f"B{button:02}" for button in sorted(buttons)) or "–"
        pov = DIRECTION_LABELS.get(hats[0], "–") if hats else "–"
        self.live_buttons.configure(text=f"Tlačítka   {shown}\nPOV 1      {pov}")
        for control in previous ^ self.engine.active:
            if self.tree.exists(control):
                binding = self.profile.binding(self.layer, control)
                inherited = binding and control not in self.profile.bindings[self.layer]
                self.tree.item(control, tags=self.row_tags(control, bool(inherited)))

    def poll(self):
        now = time.monotonic()
        if self.closing:
            return
        if self.joystick is None and now >= self.next_scan:
            self.next_scan = now + 2
            try:
                self.joystick = self.joystick_type.open()
            except OSError as error:
                self.connection.configure(text="Vstup nedostupný", fg=WARN)
                self.live_mode.configure(text=str(error), fg=WARN)
            else:
                self.connection.configure(text="X52 Pro připojený" if self.joystick else "X52 Pro odpojený",
                                          fg=ACCENT if self.joystick else MUTED)
                if not self.joystick:
                    self.live_mode.configure(text="Připoj X52 Pro přes USB.", fg=MUTED)
        if self.capture and now > self.capture:
            self.start_capture()
            self.report("Zachytávání vypršelo. Zkus to znovu.", warning=True)
        if self.joystick is not None:
            try:
                buttons, axes, hats = self.joystick.read()
            except OSError as error:
                self.disconnect(error)
            else:
                self.latest_axes = axes
                previous = self.engine.active.copy()
                previous_layer = self.engine.layer
                send = (self.engine.keyboard is not None and now >= self.output_ready
                        and self.root.focus_displayof() is None)
                try:
                    self.engine.update(self.profile, buttons, axes, hats, self.manual_mode, self.automatic(), send)
                except OSError as error:
                    self.stop_output()
                    self.report(f"Výstup profilu: {error}", warning=True)
                self.follow_layer(previous_layer)
                if self.restore_pending and not self.system_busy and self.root.grab_current() is None:
                    self.activate_profile(background=True)
                if self.virtual_axes is not None and now >= self.output_ready:
                    values = virtual_axis_values(self.profile.virtual_routes_for(self.engine.layer), axes)
                    try:
                        self.virtual_axes.update(values)
                    except OSError as error:
                        try:
                            self.close_virtual_axes()
                        except OSError:
                            pass
                        if not self.output_active():
                            self.activate.configure(text="Aktivovat")
                            self.clear_display()
                            self.refresh_tray()
                        self.report(f"Virtuální osy · {error}", warning=True)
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
        self.root.after(delay, self.poll)

    def disconnect(self, error):
        previous = self.engine.active.copy()
        self.stop_output()
        self.engine.reset()
        try:
            self.joystick.close()
        except OSError:
            pass
        self.joystick = None
        self.latest_axes = {}
        self.next_scan = time.monotonic() + 2
        self.capture = None
        self.detect.configure(text="Zachytit ovladač")
        self.connection.configure(text="X52 Pro odpojený", fg=MUTED)
        self.live_mode.configure(text="Připoj X52 Pro přes USB.", fg=MUTED)
        self.refresh_monitor((), {}, (), previous)
        self.report(f"Spojení s joystickem skončilo: {error}", warning=True)

    def close(self):
        if self.dirty and not self.root.winfo_viewable():
            self.show_window()
        if not self.can_switch():
            return
        self.closing = True
        self.stop_output()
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
    global FONT
    at_login = "--autostart" in sys.argv[1:]
    root = tk.Tk()
    if at_login:
        root.withdraw()
    if sys.platform != "win32":
        FONT = font.nametofont("TkDefaultFont", root).actual("family")
    if sys.platform == "win32":
        from . import native_windows
        from .mfd import open_display
        from .tray_windows import WindowsTray
        from .windows import WindowsJoystick, WindowsKeyboard
        from .virtual_windows import WindowsVirtualAxes
        app = Profiler(root, WindowsJoystick, WindowsKeyboard, WindowsVirtualAxes, native_backend=native_windows,
                       display_open=open_display, tray_type=WindowsTray, at_login=at_login)
    elif sys.platform.startswith("linux"):
        from .mfd import open_display
        from .linux import LinuxJoystick, LinuxKeyboard
        from .tray_linux import LinuxTray
        from .virtual_linux import LinuxVirtualAxes
        app = Profiler(root, LinuxJoystick, LinuxKeyboard, LinuxVirtualAxes,
                       display_open=open_display, tray_type=LinuxTray, at_login=at_login)
    else:
        root.withdraw()
        messagebox.showerror(APP_NAME, "Podporované systémy jsou Windows a Linux.", parent=root)
        root.destroy()
        return
    if at_login:
        def show_without_tray():
            if app.tray is None or not app.tray.available:
                root.deiconify()

        # Linux StatusNotifier connects asynchronously while Tk is running.
        root.after(750 if app.tray is not None else 0, show_without_tray)
    root.mainloop()
