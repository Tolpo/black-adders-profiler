import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk
from uuid import uuid4

from . import APP_NAME, VERSION
from .controls import AXES, AXIS_LABELS, CONTROLS, DIRECTION_LABELS
from .engine import Engine
from .keys import KEYS
from .profile import Binding, LAYERS, Profile, library_path, load_profile, save_profile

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
    def __init__(self, root, joystick_type, keyboard_type):
        self.root = root
        self.joystick_type = joystick_type
        self.keyboard_type = keyboard_type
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
        self.closing = False
        self.directory = library_path()

        root.title(APP_NAME)
        root.geometry("1220x790")
        root.minsize(900, 690)
        configure_theme(root)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Control-s>", self.save_shortcut)
        self.build()
        self.refresh_library()
        if self.library:
            self.open_library(self.library[0][1])
        self.refresh_profile()
        root.after(50, self.poll)

    def build(self):
        outer = tk.Frame(self.root, bg=BG, padx=24, pady=17)
        outer.pack(fill="both", expand=True)
        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x", pady=(0, 17))
        mark = tk.Canvas(header, width=48, height=48, highlightthickness=0, bg=BG)
        mark.pack(side="left", padx=(0, 12))
        mark.create_polygon(6, 5, 42, 5, 42, 31, 24, 44, 6, 31, fill=FIELD, outline=ACCENT, width=2)
        mark.create_line(13, 26, 21, 16, 27, 23, 35, 15, fill=ACCENT, width=3)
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

        layout = ttk.Frame(editor)
        layout.pack(fill="x", pady=(0, 9))
        self.mode_buttons = {}
        for index, layer in enumerate(LAYERS):
            layout.columnconfigure(index, weight=1, uniform="layer")
            title = f"{layer[0]} + Pinkie" if layer.endswith("+") else f"Režim {layer}"
            button = ttk.Button(layout, text=title, command=lambda chosen=layer: self.select_layer(chosen))
            button.grid(row=0, column=index, sticky="ew", padx=(0, 4) if index < 5 else 0)
            self.mode_buttons[layer] = button

        toolbar = ttk.Frame(editor)
        toolbar.pack(fill="x", pady=(0, 8))
        self.layer_title = label(toolbar, bold=True)
        self.layer_title.pack(side="left", fill="x", expand=True)
        self.assigned_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(toolbar, text="Jen přiřazené", variable=self.assigned_only,
                        command=self.refresh_rows).pack(side="right", padx=(8, 0))
        self.filter = tk.StringVar()
        label(toolbar, "Hledat", color=MUTED).pack(side="left", padx=(8, 6))
        ttk.Entry(toolbar, textvariable=self.filter, width=18).pack(side="left")
        self.filter.trace_add("write", lambda *_: self.refresh_rows())

        table = ttk.Frame(editor)
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=("control", "keys", "label"), show="headings", selectmode="browse")
        self.tree.heading("control", text="Ovladač", anchor="w")
        self.tree.heading("keys", text="Klávesová kombinace", anchor="w")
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
        ttk.Button(buttons, text="Odebrat přiřazení", command=self.remove_binding).pack(side="right")
        ttk.Button(buttons, text="Upravit přiřazení", command=self.edit_row).pack(side="right", padx=(0, 7))

        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x", pady=(8, 0))
        self.status = label(footer, "Vyber ovladač dvojklikem a přiřaď mu klávesy.", color=MUTED, bg=BG)
        self.status.pack(side="left", fill="x", expand=True)
        label(footer, f"v{VERSION}", color=MUTED, bg=BG, size=9).pack(side="right", padx=(8, 0))

    def report(self, text, warning=False):
        self.status.configure(text=text, fg=WARN if warning else MUTED)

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

    def open_library(self, path):
        try:
            profile = load_profile(path)
        except (OSError, ValueError, RecursionError) as error:
            messagebox.showerror("Otevření profilu", str(error), parent=self.root)
            return
        self.use_profile(profile, path)
        self.report(f"Profil {profile.name} je otevřený.")

    def use_profile(self, profile, path=None, dirty=False):
        self.stop_output()
        self.profile = profile
        self.path = path
        self.dirty = dirty
        self.layer = self.manual_mode = "1"
        self.refresh_profile()
        self.restore_library_selection()

    def refresh_profile(self):
        name = self.profile.name
        title = name if len(name) <= 28 else name[:27] + "…"
        self.profile_title.configure(text=title + (" *" if self.dirty else ""))
        for layer, button in self.mode_buttons.items():
            button.configure(style="Accent.TButton" if self.layer == layer else "TButton",
                             state="normal" if self.profile.pinkie or not layer.endswith("+") else "disabled")
        self.layer_title.configure(text=self.profile.layer_name(self.layer)[:40])
        self.refresh_rows()

    def automatic(self):
        return self.profile.automatic

    def refresh_rows(self):
        selection = self.tree.selection()
        scroll = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        query = self.filter.get().strip().casefold()
        for control, text in CONTROLS.items():
            binding = self.profile.binding(self.layer, control)
            keys = " + ".join(binding.keys) if binding else ""
            description = binding.label if binding else ""
            inherited = binding and control not in self.profile.bindings[self.layer]
            if not description and inherited:
                description = "Převzato ze základní vrstvy"
            if self.profile.pinkie and control == "b6":
                description = "Přepíná vrstvu Pinkie"
            if self.automatic() and control in ("b28", "b29", "b30"):
                description = "Přepíná aktivní režim"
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
        self.layer = layer
        self.manual_mode = layer[0]
        self.refresh_profile()

    def edited(self):
        self.dirty = True
        self.refresh_profile()

    def can_switch(self):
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
        window, body = self.open_dialog("Nastavení profilu", 390)
        name = tk.StringVar(value=self.profile.name)
        label(body, "Název profilu", bold=True).pack(fill="x")
        entry = ttk.Entry(body, textvariable=name)
        entry.pack(fill="x", pady=(3, 12))
        mode_auto = tk.BooleanVar(value=self.automatic())
        ttk.Checkbutton(body, text="Používat fyzický volič režimů", variable=mode_auto).pack(anchor="w")
        pinkie = tk.BooleanVar(value=self.profile.pinkie)
        ttk.Checkbutton(body, text="Používat vrstvu Pinkie", variable=pinkie).pack(anchor="w", pady=(5, 12))
        threshold = tk.DoubleVar(value=self.profile.threshold * 100)
        cutoff = label(body, bold=True)
        cutoff.pack(fill="x")
        threshold.trace_add("write", lambda *_: cutoff.configure(text=f"Práh pro přiřazení os   {threshold.get():.0f} %"))
        ttk.Scale(body, from_=20, to=95, variable=threshold).pack(fill="x", pady=(5, 14))
        cutoff.configure(text=f"Práh pro přiřazení os   {threshold.get():.0f} %")

        def apply():
            title = name.get().strip()
            if not title or len(title) > 100:
                messagebox.showerror("Nastavení profilu", "Zadej název o délce 1 až 100 znaků.", parent=window)
                return
            cutoff_value = round(threshold.get()) / 100
            before = (self.profile.name, self.profile.pinkie, self.profile.threshold, self.profile.automatic)
            after = (title, pinkie.get(), cutoff_value, mode_auto.get())
            self.profile.name, self.profile.pinkie, self.profile.threshold, self.profile.automatic = after
            if not self.profile.pinkie:
                self.layer = self.layer[0]
            if before != after:
                self.edited()
            else:
                self.refresh_profile()
            window.destroy()

        ttk.Button(body, text="Potvrdit", style="Accent.TButton", command=apply).pack(side="right")
        ttk.Button(body, text="Zrušit", command=window.destroy).pack(side="right", padx=(0, 7))
        window.bind("<Return>", lambda _event: apply())
        entry.select_range(0, "end")
        entry.focus_set()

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
        if self.profile.pinkie and control == "b6" or self.automatic() and control in ("b28", "b29", "b30"):
            self.report("Ovladač teď přepíná vrstvy. Jeho chování změníš v nastavení.", warning=True)
            return
        window, body = self.open_dialog("Přiřazení kláves", 450)
        current = self.profile.binding(self.layer, control) or Binding(())
        command = tk.StringVar(value=" + ".join(current.keys))
        description = tk.StringVar(value=current.label)
        label(body, CONTROLS[control], size=14, bold=True).pack(fill="x")
        label(body, self.profile.layer_name(self.layer), color=MUTED).pack(fill="x", pady=(1, 10))
        label(body, "Klávesy   ·   např. Ctrl + Shift + F", bold=True).pack(fill="x")
        sequence = ttk.Entry(body, textvariable=command)
        sequence.pack(fill="x", pady=(3, 6))
        key_picker = ttk.Combobox(body, state="readonly", values=list(KEYS), width=18)
        key_picker.set("Přidat klávesu…")
        key_picker.pack(anchor="w", pady=(0, 10))

        def append_key(_event):
            value = command.get().strip()
            command.set(f"{value} + {key_picker.get()}" if value else key_picker.get())
            key_picker.set("Přidat klávesu…")

        key_picker.bind("<<ComboboxSelected>>", append_key)
        label(body, "Popis akce", bold=True).pack(fill="x")
        ttk.Entry(body, textvariable=description).pack(fill="x", pady=(3, 14))

        def apply():
            names = {name.casefold(): name for name in KEYS}
            parts = [item.strip() for item in command.get().split("+")]
            keys = tuple(names.get(item.casefold()) for item in parts)
            text = description.get().strip()
            if len(keys) > 8 or None in keys or len(set(keys)) != len(keys) or len(text) > 120:
                messagebox.showerror("Přiřazení kláves", "Vyber 1 až 8 různých kláves. Popis může mít 120 znaků.",
                                     parent=window)
                return
            self.profile.bindings[self.layer][control] = Binding(keys, text)
            self.edited()
            window.destroy()

        ttk.Button(body, text="Potvrdit", style="Accent.TButton", command=apply).pack(side="right")
        ttk.Button(body, text="Zrušit", command=window.destroy).pack(side="right", padx=(0, 7))
        window.bind("<Return>", lambda _event: apply())
        sequence.select_range(0, "end")
        sequence.focus_set()

    def remove_binding(self):
        control = self.control_selection()
        if not control:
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

    def capture_input(self, rising):
        priority = ("p", "h", "b", "a")
        control = next((value for prefix in priority for value in sorted(rising)
                        if value.startswith(prefix) and value in CONTROLS), None)
        if control is None:
            return
        self.capture = None
        self.detect.configure(text="Zachytit ovladač")
        self.filter.set("")
        self.assigned_only.set(False)
        self.refresh_rows()
        self.tree.selection_set(control)
        self.tree.see(control)
        self.report(f"Zachyceno · {CONTROLS[control]}")
        self.edit_binding(control)

    def toggle_output(self):
        if self.engine.keyboard is not None:
            self.stop_output()
            self.report("Klávesový výstup je vypnutý.")
            return
        if self.joystick is None:
            self.report("Připoj X52 Pro, potom aktivuj profil.", warning=True)
            return
        try:
            self.engine.keyboard = self.keyboard_type()
        except OSError as error:
            self.report(f"Klávesový výstup: {error}", warning=True)
            return
        self.output_ready = time.monotonic() + 0.35
        self.activate.configure(text="Deaktivovat")
        self.report("Profil je aktivní. Přepni do hry a nech toto okno otevřené nebo minimalizované.")

    def stop_output(self):
        try:
            self.engine.close()
        except OSError as error:
            self.report(f"Uvolnění kláves: {error}", warning=True)
        self.activate.configure(text="Aktivovat")

    def refresh_monitor(self, buttons, axes, hats, previous):
        if self.joystick is not None:
            mode = self.engine.layer or self.manual_mode
            armed = " · aktivní" if self.engine.keyboard is not None else ""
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
                previous = self.engine.active.copy()
                send = (self.engine.keyboard is not None and now >= self.output_ready
                        and self.root.focus_displayof() is None)
                try:
                    self.engine.update(self.profile, buttons, axes, hats, self.manual_mode, self.automatic(), send)
                except OSError as error:
                    self.stop_output()
                    self.report(f"Klávesový výstup: {error}", warning=True)
                if previous != self.engine.active or now >= self.next_monitor_refresh:
                    self.refresh_monitor(buttons, axes, hats, previous)
                    self.next_monitor_refresh = now + 0.05
                if self.capture:
                    self.capture_input(self.engine.active - previous)
        self.root.after(12, self.poll)

    def disconnect(self, error):
        previous = self.engine.active.copy()
        self.stop_output()
        self.engine.reset()
        try:
            self.joystick.close()
        except OSError:
            pass
        self.joystick = None
        self.next_scan = time.monotonic() + 2
        self.capture = None
        self.detect.configure(text="Zachytit ovladač")
        self.connection.configure(text="X52 Pro odpojený", fg=MUTED)
        self.live_mode.configure(text="Připoj X52 Pro přes USB.", fg=MUTED)
        self.refresh_monitor((), {}, (), previous)
        self.report(f"Spojení s joystickem skončilo: {error}", warning=True)

    def close(self):
        if not self.can_switch():
            return
        self.closing = True
        self.stop_output()
        if self.joystick is not None:
            try:
                self.joystick.close()
            except OSError:
                pass
        self.root.destroy()


def main():
    global FONT
    root = tk.Tk()
    if sys.platform != "win32":
        FONT = font.nametofont("TkDefaultFont", root).actual("family")
    if sys.platform == "win32":
        from .windows import WindowsJoystick, WindowsKeyboard
        Profiler(root, WindowsJoystick, WindowsKeyboard)
    elif sys.platform.startswith("linux"):
        from .linux import LinuxJoystick, LinuxKeyboard
        Profiler(root, LinuxJoystick, LinuxKeyboard)
    else:
        root.withdraw()
        messagebox.showerror(APP_NAME, "Podporované systémy jsou Windows a Linux.", parent=root)
        root.destroy()
        return
    root.mainloop()
