"""Edit the three phases of a timed keyboard binding."""

import tkinter as tk
from time import monotonic_ns
from tkinter import messagebox, ttk

from .i18n import tr
from .key_capture import _key_name, capture_keys
from .keys import KEYS
from .macro_recording import MacroRecording
from .profile import KeyMacro, KeyStep, MAX_MACRO_STEPS, MAX_STEP_DELAY


def _action_label(pressed):
    return tr("Stisknout", "Press") if pressed else tr("Uvolnit", "Release")


def _show_dialog(window, parent, focus, *, escape_closes=True):
    """Keep the parent binding dialog modal after this editor closes."""
    previous_grab = parent.grab_current()
    previous_focus = parent.focus_get()

    def close():
        window.destroy()
        if previous_grab is not None and previous_grab.winfo_exists():
            previous_grab.grab_set()
        if previous_focus is not None and previous_focus.winfo_exists():
            previous_focus.focus_set()

    def escape(_event):
        close()
        return "break"

    window.protocol("WM_DELETE_WINDOW", close)
    if escape_closes:
        window.bind("<Escape>", escape)
    window.update_idletasks()
    x = parent.winfo_rootx() + (parent.winfo_width() - window.winfo_reqwidth()) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - window.winfo_reqheight()) // 2
    window.geometry(f"+{max(0, x)}+{max(0, y)}")
    window.deiconify()
    window.grab_set()
    focus.focus_set()
    return close


def _edit_step(parent, step, on_accept):
    window = tk.Toplevel(parent)
    window.withdraw()
    title = tr("Krok makra", "Macro step")
    window.title(title)
    window.transient(parent)
    window.resizable(False, False)
    body = ttk.Frame(window, padding=16)
    body.pack(fill="both", expand=True)

    key = tk.StringVar(window, value=step.key if step is not None else "")
    delay = tk.StringVar(window, value=str(step.delay_ms if step is not None else 0))
    choices = (_action_label(True), _action_label(False))
    action = tk.StringVar(window, value=choices[0 if step is None or step.pressed else 1])
    ttk.Label(body, text=tr("Klávesa", "Key")).grid(row=0, column=0, sticky="w", pady=(0, 4))
    key_picker = ttk.Combobox(body, state="readonly", textvariable=key, values=tuple(KEYS), width=17)
    key_picker.grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(0, 12))
    ttk.Button(body, text=tr("Zachytit klávesu", "Capture key"),
               command=lambda: capture_keys(window, lambda keys: key.set(keys[0]), single=True)).grid(
                   row=1, column=1, sticky="w", pady=(0, 12))
    ttk.Label(body, text=tr("Akce", "Action")).grid(row=2, column=0, sticky="w", pady=(0, 4))
    ttk.Label(body, text=tr("Prodleva před krokem (ms)", "Delay before step (ms)")).grid(
        row=2, column=1, sticky="w", pady=(0, 4))
    ttk.Combobox(body, state="readonly", textvariable=action, values=choices, width=17).grid(
        row=3, column=0, sticky="ew", padx=(0, 8), pady=(0, 14))
    ttk.Spinbox(body, from_=0, to=MAX_STEP_DELAY, textvariable=delay, width=10).grid(
        row=3, column=1, sticky="w", pady=(0, 14))

    def accept():
        try:
            delay_ms = int(delay.get().strip())
        except ValueError:
            delay_ms = -1
        if key.get() not in KEYS or not 0 <= delay_ms <= MAX_STEP_DELAY:
            message = tr("Vyber klávesu a zadej celou prodlevu od 0 do {limit} ms.",
                         "Select a key and enter a whole-number delay from 0 to {limit} ms.")
            messagebox.showerror(title, message.format(limit=MAX_STEP_DELAY), parent=window)
            return
        updated = KeyStep(delay_ms, key.get(), action.get() == choices[0])
        close()
        on_accept(updated)

    buttons = ttk.Frame(body)
    buttons.grid(row=4, column=0, columnspan=2, sticky="e")
    ttk.Button(buttons, text=tr("Potvrdit krok", "Confirm step"), command=accept,
               style="Accent.TButton").pack(side="right")
    ttk.Button(buttons, text=tr("Zrušit", "Cancel"), command=lambda: close()).pack(side="right", padx=(0, 8))
    close = _show_dialog(window, parent, key_picker)


def _record_steps(parent, phase, limit, on_accept):
    window = tk.Toplevel(parent)
    window.withdraw()
    window.title(tr("Nahrát makro", "Record macro"))
    window.transient(parent)
    window.resizable(False, False)
    system = window.tk.call("tk", "windowingsystem")
    recording = MacroRecording(limit)
    recorded = None
    pending = None
    release_timer = None
    focus_timer = None

    body = ttk.Frame(window, padding=16)
    body.pack(fill="both", expand=True)
    title = tr("Fáze {phase} · Přidání na konec", "{phase} phase · Append steps")
    ttk.Label(body, text=title.format(phase=phase)).pack(anchor="w")
    status = ttk.Label(body, text=tr("Stiskni a pusť klávesy. Záznam ukonči tlačítkem Zastavit.",
                                    "Press and release the keys. Click Stop when finished."),
                       width=55, wraplength=385)
    status.pack(fill="x", pady=(6, 8))
    count = ttk.Label(body)
    count.pack(anchor="w", pady=(0, 12))

    def flush_release():
        nonlocal pending, release_timer
        if release_timer is not None:
            window.after_cancel(release_timer)
            release_timer = None
        if pending is not None:
            key, code, timestamp, _event_time = pending
            recording.release(key, code, timestamp)
            pending = None

    def update_count():
        steps = len(recording.steps)
        count.configure(text=tr("Počet zachycených kroků · {steps}", "Steps recorded · {steps}").format(steps=steps))

    update_count()

    def stop(reason=None):
        nonlocal recorded
        if recorded is not None:
            return
        flush_release()
        had_held_keys = bool(recording.held)
        recorded = recording.finish(monotonic_ns() // 1_000_000)
        message = recording.error or reason or tr("Nahrávání zastaveno. Kroky můžeš přidat do vybrané fáze.",
                                                 "Recording stopped. You can add the steps to the selected phase.")
        if had_held_keys:
            message += tr(" Na konci je uvolnění držených kláves.", " Releases for held keys were added at the end.")
        status.configure(text=message if recorded else tr("Záznam je prázdný.", "The recording is empty."))
        update_count()
        window.unbind("<KeyPress>")
        window.unbind("<KeyRelease>")
        stop_button.state(["disabled"])
        if recorded:
            accept_button.state(["!disabled"])
            accept_button.focus_set()
        else:
            cancel_button.focus_set()

    def finish_release():
        nonlocal release_timer
        release_timer = None
        flush_release()
        if recording.error:
            stop()
        else:
            update_count()

    def pressed(event):
        nonlocal pending
        if pending is not None:
            # X11 sends an adjacent release/press pair with the same keycode and time on auto-repeat.
            if (event.keycode, event.time) == (pending[1], pending[3]):
                pending = None
                flush_release()
                return "break"
            flush_release()
        key = _key_name(event.keysym, event.keycode, event.state, system)
        if key is None:
            status.configure(text=tr("Nepodporovaná klávesa. Nahrávání pokračuje.",
                                     "Unsupported key. Recording continues."))
        elif not recording.error:
            recording.press(key, event.keycode, monotonic_ns() // 1_000_000)
        if recording.error:
            stop()
        else:
            update_count()
        return "break"

    def released(event):
        nonlocal pending, release_timer
        flush_release()
        key = _key_name(event.keysym, event.keycode, event.state, system)
        pending = (key, event.keycode, monotonic_ns() // 1_000_000, event.time)
        if system == "x11" and not recording.error:
            release_timer = window.after(25, finish_release)
        else:
            finish_release()
        return "break"

    def stop_on_blur():
        nonlocal focus_timer
        focus_timer = None
        focus = window.focus_displayof()
        if focus is None or focus.winfo_toplevel() != window:
            stop(tr("Nahrávání skončilo po ztrátě fokusu.", "Recording stopped when the window lost focus."))

    def focus_lost(_event):
        nonlocal focus_timer
        if focus_timer is None:
            focus_timer = window.after_idle(stop_on_blur)

    def cancel_timers(event):
        if event.widget is window:
            for timer in (release_timer, focus_timer):
                if timer is not None:
                    window.after_cancel(timer)

    def accept():
        close()
        on_accept(recorded)

    buttons = ttk.Frame(body)
    buttons.pack(fill="x")
    stop_button = ttk.Button(buttons, text=tr("Zastavit", "Stop"), command=stop)
    stop_button.pack(side="left")
    accept_button = ttk.Button(buttons, text=tr("Přidat kroky", "Add steps"), style="Accent.TButton",
                               command=accept, state="disabled")
    accept_button.pack(side="right")
    cancel_button = ttk.Button(buttons, text=tr("Zrušit", "Cancel"), command=lambda: close())
    cancel_button.pack(side="right", padx=(0, 8))
    window.bind("<KeyPress>", pressed)
    window.bind("<KeyRelease>", released)
    window.bind("<FocusOut>", focus_lost)
    window.bind("<Destroy>", cancel_timers)
    close = _show_dialog(window, parent, window, escape_closes=False)


class _MacroEditor:
    def __init__(self, parent, macro, on_accept):
        initial = macro if macro is not None else KeyMacro()
        self.phases = {"press": tr("Stisk", "Press"), "repeat": tr("Držení", "Hold"),
                       "release": tr("Puštění", "Release")}
        self.steps = {phase: list(getattr(initial, phase)) for phase in self.phases}
        self.window = window = tk.Toplevel(parent)
        window.withdraw()
        window.title(tr("Časované klávesy", "Timed keystrokes"))
        window.transient(parent)
        window.minsize(570, 390)
        self.on_accept = on_accept
        self.phase = tk.StringVar(window, value="press")
        self.finish_press = tk.BooleanVar(window, value=initial.finish_press_on_release)

        body = ttk.Frame(window, padding=16)
        body.pack(fill="both", expand=True)
        phases = ttk.Frame(body)
        phases.pack(fill="x", pady=(0, 8))
        self.phase_buttons = {}
        for phase, caption in self.phases.items():
            button = ttk.Radiobutton(phases, text=caption, variable=self.phase, value=phase, command=self.refresh)
            button.pack(side="left", padx=(0, 16))
            self.phase_buttons[phase] = button

        table = ttk.Frame(body)
        table.pack(fill="both", expand=True)
        columns = ("position", "delay", "key", "action")
        self.tree = ttk.Treeview(table, columns=columns, show="headings", selectmode="browse", height=7)
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        titles = (tr("Krok", "Step"), tr("Prodleva (ms)", "Delay (ms)"), tr("Klávesa", "Key"), tr("Akce", "Action"))
        for column, title, width, elastic in zip(columns, titles, (58, 130, 150, 173), (False, False, True, True)):
            self.tree.heading(column, text=title)
            self.tree.column(column, width=width, minwidth=width // 2, stretch=elastic)
        self.tree.bind("<<TreeviewSelect>>", self.update_actions)
        self.tree.bind("<Double-1>", self.edit_on_double_click)

        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(8, 10))
        self.record = ttk.Button(actions, text=tr("Nahrát makro", "Record macro"), command=self.record_steps)
        self.add = ttk.Button(actions, text=tr("Přidat krok", "Add step"), command=self.add_step)
        self.edit = ttk.Button(actions, text=tr("Upravit krok", "Edit step"), command=self.edit_step)
        self.remove = ttk.Button(actions, text=tr("Odebrat", "Remove"), command=self.remove_step)
        self.up = ttk.Button(actions, text=tr("Nahoru", "Up"), command=lambda: self.move_step(-1))
        self.down = ttk.Button(actions, text=tr("Dolů", "Down"), command=lambda: self.move_step(1))
        for button in (self.record, self.add, self.edit, self.remove, self.up, self.down):
            button.pack(side="left", padx=(0, 5))

        ttk.Label(body, text=tr("Fáze Držení se opakuje, dokud držíš tlačítko.",
                               "The Hold phase repeats while the button is held.")).pack(anchor="w", pady=(0, 5))
        ttk.Checkbutton(body, text=tr("Dokončit fázi Stisk po puštění tlačítka",
                                     "Finish the Press phase after releasing the button"),
                        variable=self.finish_press).pack(anchor="w", pady=(0, 14))
        footer = ttk.Frame(body)
        footer.pack(fill="x")
        self.accept_button = ttk.Button(footer, text=tr("Použít makro", "Apply macro"), style="Accent.TButton",
                                        command=self.accept)
        self.accept_button.pack(side="right")
        ttk.Button(footer, text=tr("Zrušit", "Cancel"), command=lambda: self.close()).pack(side="right", padx=(0, 8))
        self.refresh()
        self.close = _show_dialog(window, parent, self.add)

    def refresh(self, selected=None):
        self.tree.delete(*self.tree.get_children())
        for index, step in enumerate(self.steps[self.phase.get()]):
            self.tree.insert("", "end", iid=str(index),
                             values=(index + 1, step.delay_ms, step.key, _action_label(step.pressed)))
        if selected is not None:
            row = str(selected)
            self.tree.selection_set(row)
            self.tree.focus(row)
            self.tree.see(row)
        for phase, title in self.phases.items():
            self.phase_buttons[phase].configure(text=f"{title} ({len(self.steps[phase])})")
        self.update_actions()

    def selected_index(self):
        return next((int(row) for row in self.tree.selection()), None)

    def update_actions(self, _event=None):
        size = len(self.steps[self.phase.get()])
        index = self.selected_index()
        for button, enabled in (
            (self.record, size <= MAX_MACRO_STEPS - 2),
            (self.add, size < MAX_MACRO_STEPS),
            (self.edit, index is not None),
            (self.remove, index is not None),
            (self.up, index is not None and index > 0),
            (self.down, index is not None and index + 1 < size),
            (self.accept_button, any(self.steps.values())),
        ):
            button.state(["!disabled" if enabled else "disabled"])

    def record_steps(self):
        phase = self.phase.get()
        steps = self.steps[phase]
        insertion = len(steps)

        def accept(recorded):
            steps.extend(recorded)
            self.refresh(insertion)

        _record_steps(self.window, self.phases[phase], MAX_MACRO_STEPS - insertion, accept)

    def add_step(self):
        steps = self.steps[self.phase.get()]
        index = self.selected_index()
        insertion = len(steps) if index is None else index + 1

        def accept(step):
            steps.insert(insertion, step)
            self.refresh(insertion)

        _edit_step(self.window, None, accept)

    def edit_step(self):
        steps = self.steps[self.phase.get()]
        index = self.selected_index()
        if index is None:
            return

        def accept(step):
            steps[index] = step
            self.refresh(index)

        _edit_step(self.window, steps[index], accept)

    def edit_on_double_click(self, event):
        row = self.tree.identify_row(event.y)
        if row:
            self.tree.selection_set(row)
            self.edit_step()
            return "break"

    def remove_step(self):
        steps = self.steps[self.phase.get()]
        index = self.selected_index()
        if index is not None:
            del steps[index]
            self.refresh(min(index, len(steps) - 1) if steps else None)

    def move_step(self, offset):
        steps = self.steps[self.phase.get()]
        index = self.selected_index()
        if index is not None and 0 <= index + offset < len(steps):
            target = index + offset
            steps[index], steps[target] = steps[target], steps[index]
            self.refresh(target)

    def accept(self):
        macro = KeyMacro(*(tuple(self.steps[phase]) for phase in self.phases),
                         finish_press_on_release=self.finish_press.get())
        self.close()
        self.on_accept(macro)


def open_macro_editor(parent, macro, on_accept):
    """Present a modal, working-copy editor and deliver the confirmed KeyMacro."""
    return _MacroEditor(parent, macro, on_accept).window
