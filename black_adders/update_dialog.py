"""Check for and install a GitHub release from the main window."""

from queue import Empty, SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import messagebox, ttk

from . import VERSION
from .i18n import tr
from .updates import UpdateError, check_update, discard_update, download_update, start_install


def _error_message(error):
    messages = {
        "forbidden": ("GitHub odmítl požadavek. Zkus kontrolu později.",
                      "GitHub rejected the request. Try again later."),
        "not_found": ("GitHub veřejné vydání nenašel.", "GitHub could not find a public release."),
        "rate_limited": ("GitHub omezil počet požadavků. Zkus kontrolu později.",
                         "GitHub has limited the number of requests. Try again later."),
        "network": ("Připojení ke GitHubu selhalo. Zkus to znovu.",
                    "Could not connect to GitHub. Try again."),
        "invalid_release": ("GitHub vrátil neplatné údaje o vydání.", "GitHub returned invalid release information."),
        "unsupported_system": ("Tento systém nemá podporovaný instalátor.", "There is no supported installer for this system."),
        "asset_missing": ("Ve vydání chybí balíček pro tuto instalaci.",
                          "The release is missing a package for this installation."),
        "download_failed": ("Balíček se nepodařilo stáhnout nebo nesouhlasí jeho kontrolní součet.",
                              "The package could not be downloaded or did not match its checksum."),
        "install_unavailable": ("Chybí nástroj pro spuštění instalace. V Linuxu zkontroluj správce balíčků a pkexec.",
                                  "An installer tool is missing. On Linux, check your package manager and pkexec."),
        "install_failed": ("Balíček se nepodařilo ověřit nebo spustit.",
                            "The package could not be verified or started."),
    }
    return tr(*messages.get(error.code, messages["network"]))


def open_updates(app):
    title = tr("Aktualizace", "Updates")
    window, body = app.open_dialog(title, 525)
    update = None
    current_version = tr("Nainstalovaná verze {version}", "Installed version {version}").format(version=VERSION)
    ttk.Label(body, text=current_version).pack(anchor="w")
    status = tk.StringVar()
    ttk.Label(body, textvariable=status, wraplength=480, justify="left").pack(fill="x", pady=12)
    actions = ttk.Frame(body)
    actions.pack(fill="x")

    def close():
        if not app.update_busy:
            window.destroy()

    def busy(active, *, dismissible=False):
        app.update_busy = active and not dismissible
        state = "disabled" if active else "normal"
        check_button.configure(state=state)
        close_button.configure(state="normal" if dismissible else state)
        install_button.configure(state="normal" if not active and update is not None else "disabled")

    def run(action, on_success, failure, *, dismissible=False):
        results = SimpleQueue()
        busy(True, dismissible=dismissible)

        def work():
            try:
                results.put((action(), None))
            except UpdateError as error:
                results.put((None, error))
            except (OSError, ValueError):
                results.put((None, UpdateError(failure)))

        def complete():
            if not window.winfo_exists():
                return
            try:
                value, error = results.get_nowait()
            except Empty:
                app.root.after(100, complete)
                return
            busy(False)
            if error is None:
                on_success(value)
            else:
                status.set(_error_message(error))

        Thread(target=work, daemon=True).start()
        app.root.after(100, complete)

    def check():
        nonlocal update
        update = None
        status.set(tr("Kontroluji vydání na GitHubu…", "Checking GitHub releases…"))

        def checked(result):
            nonlocal update
            update = result
            if update is None:
                status.set(tr("Novější verze není dostupná.", "No newer version is available."))
                return
            status.set(tr("Je dostupná verze {version}.\n{package}", "Version {version} is available.\n{package}")
                       .format(version=update.version, package=update.name))
            busy(False)

        run(check_update, checked, "network", dismissible=True)

    def install():
        nonlocal update
        requested = update
        if requested is None:
            return
        prompt = tr("Stáhnout a nainstalovat verzi {version}?", "Download and install version {version}?")
        if requested.kind == "windows":
            prompt += "\n\n" + tr("Před spuštěním instalátoru se Profiler ukončí.",
                                    "Profiler will close before the installer starts.")
        if not messagebox.askyesno(title, prompt.format(version=requested.version), parent=window):
            return
        status.set(tr("Stahuji a ověřuji balíček…", "Downloading and verifying the package…"))

        def downloaded(path):
            if not app.can_switch() or (requested.kind == "windows" and not app.clear_sst()):
                discard_update(path)
                status.set(tr("Instalace je zrušená.", "Installation canceled."))
                return
            try:
                process = start_install(requested, path)
            except UpdateError as error:
                discard_update(path)
                status.set(_error_message(error))
                return
            if requested.kind == "windows":
                app.shutdown()
                return
            status.set(tr("Instaluji aktualizaci…", "Installing the update…"))
            busy(True)

            def wait_for_install():
                nonlocal update
                code = process.poll()
                if code is None:
                    window.after(250, wait_for_install)
                    return
                discard_update(path)
                if code == 0:
                    update = None
                    status.set(tr("Verze {version} je nainstalovaná. Spusť Profiler znovu.",
                                  "Version {version} is installed. Restart Profiler to use it.")
                               .format(version=requested.version))
                else:
                    status.set(tr("Instalace skončila s kódem {code}.", "Installation exited with code {code}.")
                               .format(code=code))
                busy(False)
                if code == 0:
                    check_button.configure(state="disabled")

            window.after(250, wait_for_install)

        run(lambda: download_update(requested), downloaded, "download_failed")

    check_button = ttk.Button(actions, text=tr("Zkontrolovat aktualizace", "Check for updates"), command=check)
    check_button.pack(side="left")
    install_button = ttk.Button(actions, text=tr("Stáhnout a nainstalovat", "Download and install"),
                                style="Accent.TButton", state="disabled", command=install)
    install_button.pack(side="left", padx=7)
    close_button = ttk.Button(actions, text=tr("Zavřít", "Close"), command=close)
    close_button.pack(side="right")
    window.protocol("WM_DELETE_WINDOW", close)
    window.bind("<Escape>", lambda _event: close())
    check_button.focus_set()
    check()
