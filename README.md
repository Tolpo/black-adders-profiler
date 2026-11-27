# Black Adders Profiler

Desktopová aplikace pro Logitech a Saitek **X52 Professional H.O.T.A.S.** Na Windows i Linuxu přiřazuje klávesy a kombinace k tlačítkům, kloboučkům a vychýlení os. Profily můžeš upravovat i s odpojeným joystickem.

## Instalace

### Windows 10 a 11 (x64)

Spusť `BlackAddersProfiler-0.1.0-Windows-x64-Setup.exe`. Balíček obsahuje Python a Tk. Instalátor je nepodepsaný a přidá aplikaci do nabídky Start pro aktuálního uživatele. Aplikaci odinstaluješ v **Nastavení → Aplikace**, kde ji najdeš pod názvem **Black Adders Profiler**.

### Debian a Ubuntu

Ve složce se staženým balíčkem spusť následující příkaz. Balíček vyžaduje Python 3.10 nebo novější.

```sh
sudo apt install ./black-adders-profiler_0.1.0_all.deb
```

Potom znovu připoj joystick a otevři **Black Adders Profiler** z nabídky aplikací. Balíček nastaví pravidla udev pro přístup přihlášeného uživatele k X52 Pro a k virtuální klávesnici. Aplikace běží pod běžným účtem. Odinstalovat ji můžeš příkazem `sudo apt remove black-adders-profiler`.

### Ostatní distribuce Linuxu

Nainstaluj Python 3.10 nebo novější s podporou Tk, rozbal `black-adders-profiler-0.1.0-linux.tar.gz` a ve vzniklé složce spusť `./install.sh`. Skript přidá aplikaci do uživatelské nabídky. Systém s udev a správou aktivních relací logind připravíš pro přístup k zařízení následujícími příkazy.

```sh
sudo install -m 0644 70-black-adders-profiler.rules /etc/udev/rules.d/
sudo modprobe uinput
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput
```

Znovu připoj joystick. Pokud se modul `uinput` po restartu nenačte, zopakuj `sudo modprobe uinput`. Aplikaci odebereš příkazem `./install.sh --uninstall` ze složky s rozbaleným instalátorem. Samostatně instalované pravidlo udev spravuješ v `/etc/udev/rules.d/70-black-adders-profiler.rules`.

## Použití

1. Připoj X52 Pro přes USB a zkontroluj stav vpravo nahoře. **Monitor vstupů** ukáže stisknutá tlačítka, směr POV a polohu os, které systém zpřístupňuje.
2. Zvol **Import** pro existující profil nebo **Nový** pro vlastní konfiguraci.
3. Vyber režim a dvakrát klikni na ovladač. S připojeným joystickem můžeš také zvolit **Zachytit ovladač** a stisknout tlačítko, použít klobouček nebo vychýlit osu. Zadej například `Ctrl + Shift + F`. Kombinace může obsahovat až osm kláves. Modifikátory zapisuj před ostatními klávesami.
4. Zvol **Uložit** pro uložení do knihovny. **Export** vytvoří přenositelný soubor `.bap.json` pro oba systémy.
5. Ve vybraném profilu klikni na **Aktivovat** a přepni do hry. Profiler nech běžet v otevřeném nebo minimalizovaném okně. Přiřazené klávesy jsou stisknuté po celou dobu aktivního vstupu a uvolní se po jeho skončení.

Klávesový výstup jde do okna, které má právě fokus. V okně profileru je výstup pozastavený. Aplikace zpracovává profil během hry na počítači. Původní joystickové vstupy jsou nadále dostupné hrám, které je čtou přímo. Na Windows mají aplikace omezenou možnost posílat klávesy do okna s vyššími oprávněními. [Microsoft SendInput](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-sendinput)

### Režimy a Pinkie

- Třípolohový volič X52 Pro přepíná režimy 1–3, pokud systém hlásí tlačítka B28–B30. V **Nastavení** můžeš vypnout automatický volič a vybírat režim v okně.
- Podržením Pinkie (B06) přepneš na příslušnou vrstvu `+ Pinkie`. Vlastní přiřazení v této vrstvě má přednost. Ostatní se přebírají ze základního režimu. **Odebrat přiřazení** umožní vstup ve vrstvě vypnout a při dalším použití obnovit převzetí.
- **Nastavení** nabízí společnou prahovou hodnotu pro přiřazení os ke klávesám. Každému směru osy můžeš přiřadit vlastní kombinaci.

### Import `.pr0`

Import převádí jednoduchá přiřazení držené klávesy nebo kombinace ze Saitek či Logitech profilů X52 Pro. Převede podporované režimy, vrstvy Pinkie a přiřazení tlačítek a kloboučků. V přehledu přeskočených položek se zobrazí časované sekvence, makra, příkazy myši, nastavení analogových os a další nepodporované akce. Výsledek můžeš upravit a uložit jako `.bap.json`.

## Uložené profily

- Windows `%LOCALAPPDATA%\Black Adders Profiler\profiles`
- Linux `$XDG_DATA_HOME/black-adders-profiler/profiles`, výchozí složka `~/.local/share/black-adders-profiler/profiles`

## Spuštění ze zdrojových souborů

Ze složky projektu spusť v Pythonu 3.10 nebo novějším s podporou Tk příkaz `python -m black_adders`. Na Linuxu se příkaz obvykle jmenuje `python3`. V Debianu a Ubuntu můžeš podporu Tk doplnit balíčkem `python3-tk`.

Testy profilu a klávesového výstupu používají simulované vstupy a spustíš je příkazem `python -m unittest discover -s test -v`. Fyzické zařízení bylo rozpoznáno ve Windows a monitor načetl jeho osy. Ověření na fyzickém zařízení pod Linuxem zbývá.

## Sestavení balíčků

- Windows `packaging/windows/build.ps1 -Runtime <složka přenosného Pythonu x64 s Tk>` používá kompilátor .NET Framework systému Windows. Verze 0.1.0 obsahuje CPython 3.13.18 a Tk 8.6.15 z archivního balíčku `install_only_stripped`. [Python Build Standalone](https://github.com/astral-sh/python-build-standalone/releases/tag/20261124)
- Linux `python3 packaging/linux/build.py` vytvoří `.deb` a `.tar.gz` ve složce `dist`.
