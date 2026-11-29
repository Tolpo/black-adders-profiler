"""Windows device driver setup and the original Profiler's startup entry."""

import tkinter as tk
from tkinter import messagebox, ttk

from .i18n import tr
from .logitech_driver import DRIVER_VERSION, install_driver
from .logitech_startup import profiler_startup_enabled, set_profiler_startup_enabled


def open_driver_settings(app):
    title = tr("Ovladač X52 Pro", "X52 Pro driver")
    window, body = app.open_dialog(title, 540)
    ttk.Label(body, text=tr("Oficiální balíček Logitech {version} pro Windows x64",
                            "Official Logitech package {version} for Windows x64").format(version=DRIVER_VERSION)
              ).pack(fill="x", pady=(0, 6))
    ttk.Label(body, text=tr("Instalátor obsahuje ovladač, DirectOutput pro displej a původní Logitech Profiler.",
                            "The installer includes the driver, DirectOutput for the display, and the original Logitech Profiler."),
              wraplength=500, justify="left").pack(fill="x", pady=(0, 9))
    install = ttk.Button(body, text=tr("Stáhnout a nainstalovat ovladač…", "Download and install driver…"),
                         style="Accent.TButton")
    install.pack(anchor="w")

    ttk.Separator(body).pack(fill="x", pady=12)
    ttk.Label(body, text=tr("Původní Logitech Profiler", "Original Logitech Profiler")).pack(fill="x")
    startup_status = tk.StringVar()
    ttk.Label(body, textvariable=startup_status, wraplength=500, justify="left").pack(fill="x", pady=(4, 8))
    toggle = ttk.Button(body)
    toggle.pack(anchor="w")

    status = tk.StringVar()
    ttk.Label(body, textvariable=status, wraplength=500, justify="left").pack(fill="x", pady=12)

    def close():
        if not app.system_busy:
            window.destroy()

    close_button = ttk.Button(body, text=tr("Zavřít", "Close"), command=close)
    close_button.pack(side="right")
    window.protocol("WM_DELETE_WINDOW", close)
    window.bind("<Escape>", lambda _event: close())

    def refresh_startup():
        try:
            enabled = profiler_startup_enabled()
        except OSError as error:
            startup_status.set(str(error))
            enabled = None
        else:
            if enabled is None:
                startup_status.set(tr("Windows nemá záznam pro automatické spuštění původního Profileru.",
                                      "Windows has no startup entry for the original Profiler."))
            elif enabled:
                startup_status.set(tr("Původní Profiler se spouští při přihlášení do Windows.",
                                      "The original Profiler starts when you sign in to Windows."))
            else:
                startup_status.set(tr("Automatické spuštění původního Profileru je vypnuté.",
                                      "The original Profiler's startup entry is disabled."))
        toggle.configure(text=tr("Vypnout automatické spuštění", "Disable at sign-in") if enabled
                         else tr("Zapnout automatické spuštění", "Enable at sign-in"),
                         state="disabled" if enabled is None else "normal", command=lambda: change_startup(not enabled))

    def run(action, success, progress):
        status.set(progress)
        for button in (install, toggle, close_button):
            button.configure(state="disabled")

        def complete(text, warning=False):
            status.set(text)
            app.report(text, warning=warning)
            install.configure(state="normal")
            close_button.configure(state="normal")
            refresh_startup()

        app.system_action(action, lambda: complete(success()), progress,
                          failure=lambda error: complete(str(error), warning=True))

    def change_startup(enable):
        if app.system_busy:
            return
        question = (tr("Zapnout automatické spuštění původního Profileru ve Windows?",
                       "Enable the original Profiler at Windows sign-in?") if enable else
                    tr("Vypnout automatické spuštění původního Profileru ve Windows?",
                       "Disable the original Profiler at Windows sign-in?"))
        explanation = tr("Změna se týká záznamu spuštění. U systémového záznamu platí pro všechny uživatele "
                         "a Windows může požádat o potvrzení správce. Ovladač i displej zůstanou dostupné.",
                         "This changes the startup entry. A system-wide entry applies to all users and may require "
                         "administrator approval. The driver and display stay available.")
        if not messagebox.askyesno(title, question + "\n\n" + explanation, parent=window):
            return
        run(lambda: set_profiler_startup_enabled(enable),
            lambda: tr("Nastavení spuštění bylo uloženo.", "Startup setting saved."),
            tr("Měním automatické spuštění…", "Changing startup setting…"))

    def download_and_install():
        if app.system_busy:
            return
        prompt = tr("Stáhnout a spustit originální instalátor Logitech? Výstup aktivního profilu se pozastaví.",
                    "Download and run the official Logitech installer? The active profile's output will stop.")
        if not messagebox.askyesno(title, prompt, parent=window) or not app.clear_sst():
            return
        app.stop_output()
        restart = False

        def setup():
            nonlocal restart
            restart = install_driver()

        def installed():
            if restart:
                return tr("Instalátor vyžaduje restart Windows.", "The installer requires a Windows restart.")
            return tr("Instalátor skončil. Znovu připoj X52 Pro a aktivuj profil.",
                      "The installer finished. Reconnect the X52 Pro and activate a profile.")

        run(setup, installed, tr("Stahuji a ověřuji instalátor Logitech…",
                                 "Downloading and verifying the Logitech installer…"))

    install.configure(command=download_and_install)
    refresh_startup()
