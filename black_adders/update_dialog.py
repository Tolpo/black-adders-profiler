"""Check for and install a GitHub release from the main window."""

from queue import Empty, SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import messagebox, ttk
import webbrowser

from . import VERSION
from .i18n import tr
from .updates import (UpdateError, check_update, discard_update, download_update, github_cli_token,
                      start_install)


def _error_message(error):
    messages = {
        "auth_required": ("Přihlas se přes GitHub CLI nebo zadej platný přístupový token.",
                          "Sign in with GitHub CLI or enter a valid access token."),
        "forbidden": ("GitHub odmítl požadavek. Zkontroluj oprávnění tokenu nebo zkus kontrolu později.",
                      "GitHub rejected the request. Check the token permissions or try again later."),
        "not_found": ("Přihlašovací údaje nemají přístup k repozitáři nebo repozitář nemá vydání.",
                      "These credentials cannot access the repository or it has no published release."),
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
    token = tk.StringVar(value="")
    status = tk.StringVar(value=tr("Nainstalovaná verze {version}", "Installed version {version}")
                          .format(version=VERSION))
    help_text = tr("Pokud už jsi přihlášený přes GitHub CLI, nech pole prázdné. Jinak zadej token pro "
                   "Tolpo/black-adders-profiler s oprávněním Contents: Read-only. Profiler token neukládá.",
                   "If you are already signed in with GitHub CLI, leave the field blank. Otherwise enter a token "
                   "for Tolpo/black-adders-profiler with Contents: Read-only access. Profiler does not save the token.")
    ttk.Label(body, text=help_text, wraplength=480, justify="left").pack(fill="x", pady=(0, 9))
    ttk.Label(body, text=tr("Přístupový token GitHubu", "GitHub access token")).pack(anchor="w")
    credential = ttk.Entry(body, textvariable=token, show="*")
    credential.pack(fill="x", pady=(3, 6))
    ttk.Button(body, text=tr("Vytvořit token na GitHubu…", "Create a GitHub token…"), command=lambda: webbrowser.open(
        "https://github.com/settings/personal-access-tokens/new")).pack(anchor="w")
    ttk.Label(body, textvariable=status, wraplength=480, justify="left").pack(fill="x", pady=12)
    actions = ttk.Frame(body)
    actions.pack(fill="x")

    def close():
        if not app.update_busy:
            window.destroy()

    def busy(active):
        app.update_busy = active
        state = "disabled" if active else "normal"
        check_button.configure(state=state)
        close_button.configure(state=state)
        credential.configure(state=state)
        install_button.configure(state="normal" if not active and update is not None else "disabled")

    def run(action, on_success, failure):
        results = SimpleQueue()
        busy(True)

        def work():
            try:
                results.put((action(), None))
            except UpdateError as error:
                results.put((None, error))
            except (OSError, ValueError):
                results.put((None, UpdateError(failure)))

        def complete():
            try:
                value, error = results.get_nowait()
            except Empty:
                window.after(100, complete)
                return
            busy(False)
            if error is None:
                on_success(value)
            else:
                status.set(_error_message(error))

        Thread(target=work, daemon=True).start()
        window.after(100, complete)

    def check():
        nonlocal update
        update = None
        secret = token.get().strip()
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

        run(lambda: check_update(secret or github_cli_token()), checked, "network")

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
        secret = token.get().strip()
        status.set(tr("Stahuji a ověřuji balíček…", "Downloading and verifying the package…"))

        def downloaded(path):
            if not app.can_switch():
                discard_update(path)
                status.set(tr("Instalace je zrušená.", "Installation canceled."))
                return
            try:
                process = start_install(requested, path)
            except UpdateError as error:
                discard_update(path)
                status.set(_error_message(error))
                return
            token.set("")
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

        run(lambda: download_update(requested, secret or github_cli_token()), downloaded, "download_failed")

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
