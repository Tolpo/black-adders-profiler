# Black Adders Profiler

Desktopová aplikace pro Logitech a Saitek **X52 Professional H.O.T.A.S.** Na Windows i Linuxu přiřazuje klávesy a kombinace k tlačítkům, kloboučkům a vychýlení os. Vstupní osu lze také směrovat na virtuální joystick. Profily můžeš upravovat i s odpojeným joystickem.

## Instalace

### Windows 10 a 11 (x64)

Spusť `BlackAddersProfiler-0.4.4-Windows-x64-Setup.exe`. V instalátoru můžeš vybrat složku aplikace a zástupce na ploše i v nabídce Start. Při aktualizaci instalátor předvyplní dosavadní umístění. Balíček obsahuje Python, Tk a podepsaný instalátor vJoy. Pro nativní osy můžeš nabídku instalace vJoy přeskočit. Instalaci vJoy potvrzuje správce Windows.

### Debian a Ubuntu

Ve složce se staženým balíčkem spusť následující příkaz. Balíček vyžaduje Python 3.10 nebo novější.

```sh
sudo apt install ./black-adders-profiler_0.4.4_all.deb
```

Potom znovu připoj joystick a otevři **Black Adders Profiler** z nabídky aplikací. Balíček nastaví pravidla udev pro přístup přihlášeného uživatele k X52 Pro a k virtuální klávesnici a joysticku. Aplikace běží pod běžným účtem. Odinstalovat ji můžeš příkazem `sudo apt remove black-adders-profiler`.

### CachyOS a Arch Linux

Ve složce se staženým balíčkem spusť následující příkaz. [Dokumentace pacman](https://man.archlinux.org/man/pacman.8)

```sh
sudo pacman -U ./black-adders-profiler-0.4.4-1-any.pkg.tar.zst
```

Balíček přidá aplikaci do nabídky a nainstaluje pravidla udev pro X52 Pro a `uinput`. Po instalaci připoj joystick znovu. Aplikaci odebereš pomocí `sudo pacman -R black-adders-profiler`.

### Ostatní distribuce Linuxu

Nainstaluj Python 3.10 nebo novější s podporou Tk, rozbal `black-adders-profiler-0.4.4-linux.tar.gz` a ve vzniklé složce spusť `./install.sh`. Skript přidá aplikaci do uživatelské nabídky. Systém s udev a správou aktivních relací logind připravíš pro přístup k zařízení následujícími příkazy.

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
3. Vyber režim a dvakrát klikni na ovladač. S připojeným joystickem můžeš také zvolit **Zachytit ovladač** a stisknout tlačítko, použít klobouček nebo vychýlit osu. V záložce **Klávesová zkratka** klikni na **Zachytit zkratku**, stiskni například `Ctrl + Shift + F` a pusť klávesy. Kombinaci až osmi kláves můžeš také zapsat ručně s modifikátory na začátku.
4. Zvol **Uložit** pro uložení do knihovny. **Export** vytvoří přenositelný soubor `.bap.json` pro oba systémy.
5. Ve vybraném profilu klikni na **Aktivovat** a přepni do hry. Profiler nech běžet v otevřeném nebo minimalizovaném okně. Přiřazené klávesy jsou stisknuté po celou dobu aktivního vstupu a uvolní se po jeho skončení.

Klávesový výstup jde do okna, které má právě fokus. V okně profileru je výstup pozastavený. Aplikace zpracovává profil během hry na počítači. Původní joystickové vstupy jsou nadále dostupné hrám, které je čtou přímo. Na Windows mají aplikace omezenou možnost posílat klávesy do okna s vyššími oprávněními. [Microsoft SendInput](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-sendinput)

### Oznamovací oblast

Klikni pravým tlačítkem na ikonu Black Adders Profileru a vyber uložený profil. Při připojeném X52 Pro se rovnou aktivuje. Křížek v hlavním okně ho schová do oznamovací oblasti. Nabídka **Ukončit** zavře celou aplikaci a uvolní výstupy. Na Linuxu potřebuje ikona desktop s podporou StatusNotifier a GTK 3 s AppIndicator. [Ayatana AppIndicator](https://github.com/AyatanaIndicators/libayatana-appindicator)

Volba **Nastavení → Spustit se systémem** spustí Profiler po přihlášení do aktuálního účtu. Ve Windows můžeš stejnou volbu ovládat přes položku **Black Adders Profiler** ve **Správci úloh → Aplikace po spuštění**. Pokud je dostupná oznamovací oblast, ikona se objeví u hodin. [Návod Microsoftu](https://support.microsoft.com/en-us/windows/experience/startup-boot/configure-startup-applications-in-windows)

Volba **Při přihlášení aktivovat poslední profil** použije naposledy aktivovaný uložený profil, jakmile je dostupný X52 Pro. Pokud aktivace vyžaduje potvrzení změny zařízení ve Windows, můžeš profil aktivovat ručně z nabídky ikony nebo z okna.

Stisk tlačítka nebo použití kloboučku vybere jeho řádek v otevřené tabulce přiřazení. Pokud řádek skrývá filtr, Profiler ho dočasně ukáže.

### Režimy a Pinkie

- Třípolohový volič X52 Pro přepíná přiřazení i zobrazenou vrstvu. Mezi přepnutími můžeš ručně otevřít jinou vrstvu k úpravě. Pokud ovladač Logitech ve Windows polohy skrývá, Profiler při připojení požádá o stejný režim čtení tlačítek, jaký používá ovládací panel joysticku. Při ukončení jej uvolní. V **Nastavení** lze fyzický volič vypnout a přepínat aktivní režim v okně.
- V **Nastavení → Režimy v profilu** můžeš skrýt nepotřebné režimy. Poloha vypnutého režimu používá první zapnutý režim. Opětovným zapnutím se v editoru objeví i jeho uložená přiřazení.
- Při zapnuté vrstvě Pinkie (B06) platí její přiřazení po dobu držení tlačítka. Po puštění se vrátí základní režim. Vlastní přiřazení v této vrstvě má přednost. Ostatní se přebírají ze základního režimu. **Odebrat přiřazení** umožní vstup ve vrstvě vypnout a při dalším použití obnovit převzetí.
- **Nastavení** nabízí společnou prahovou hodnotu pro přiřazení os ke klávesám. Každému směru osy můžeš přiřadit vlastní kombinaci.

### Analogové osy a microstick

Vyber vrstvu a klikni na **Výstup os**. Ke každému vstupu můžeš přiřadit klávesy, přímou osu X52 Pro nebo virtuální osu. Vrstva Pinkie může převzít výstup ze základního režimu nebo ho změnit. Pro nativní i virtuální osu Profiler v dané vrstvě pozastaví klávesová přiřazení obou směrů.

- **Nativní osa X52 Pro** používá vstup, který systému hlásí joystick. Ve hře vyber zařízení **X52 Pro**. Nativní osa může zůstat pro hru dostupná i po přepnutí vrstvy. Pro řízení výstupu podle režimu použij virtuální osy.
- **Virtuální osa** přeposílá hodnotu na zvolenou osu samostatného virtuálního joysticku. Ve Windows se používá vJoy **1**. V Linuxu Profiler při aktivaci vytvoří **Black Adders Profiler Virtual Joystick** přes `uinput`. [vJoy](https://github.com/BrunnerInnovation/vJoy/releases/tag/v2.2.2.0) · [Dokumentace uinput](https://docs.kernel.org/input/uinput.html)

V **Osy a zařízení** najdeš aktuální výpis fyzických os a jejich polohu. Ve Windows můžeš nainstalovat nativní mapování pro X52 Pro z projektu Alexandreho Simoese Tavarese. Profiler zálohuje původní nastavení, aby ho mohl obnovit. Změnu načte hra po opětovném připojení joysticku a spuštění hry. Některé hry s limitem os mohou přestat zobrazovat fyzickou osu směru. [X52 PRO Mouse Ministick to Axes](https://github.com/alex-smtv/X52-PRO-Mouse-Ministick-to-Axes)

Při aktivaci profilu s microstickem jako osami Profiler vypne samostatnou emulovanou myš **SaitekMouse**, pokud ji Windows hlásí. Tím se vypnou i kliky a rolování tohoto virtuálního zařízení. Potvrzení správce se zobrazí jen při změně jeho stavu. **Osy a zařízení → Obnovit myš** vrátí emulaci zpět.

Ve Falcon BMS Launcheru v3 otevři **Controls → All Axes → TQS: Cursor X & Y**. V náhledu přiřaď pohyb microsticku z X52 Pro, pokud používáš nativní osy. Pro virtuální výstup vyber X a Y zařízení vJoy. [Návod Falcon BMS Launcheru v3](https://github.com/BenchmarkSims/FalconBMS-LauncherV3#mapping-the-stick-and-cursor-ministick)

### Displej X52 Pro

První řádek MFD zobrazuje aktivní režim, druhý popis právě drženého ovladače a třetí název profilu. Bez popisu přiřazení se použije název ovladače. Každý řádek má 16 znaků bez diakritiky. Indikace SHIFT svítí, když je aktivní vrstva Pinkie. Ve Windows používá Profiler pro text Logitech DirectOutput a pro indikaci SHIFT rozhraní ovladače Logitech. Pokud používáš více stránek displeje, stránku Profileru vybereš levým kolečkem na plynovce. V Linuxu se displej ovládá přes USB a po instalaci aktualizovaných pravidel udev je potřeba joystick znovu připojit. [Logitech X52 Pro a DirectOutput](https://www.logitech.com/assets/65327/3/x52-professional-hotas.pdf) · [Protokol X52 Pro](https://git.nirenjan.com/mirror/libx52/commit/e9bfeb0f02c4289908754d2df12a22750bc24c5a)

### Import `.pr0`

Import převádí naprogramované režimy a vrstvy Pinkie, klávesová přiřazení, makra a jednotlivé akce svislého rolování. U os podporuje tři poziční pásma s neutrálním středem a příkazy podle směru pohybu. Citlivost směrové osy převádí lineárně na počet akcí při pohybu od kraje do kraje. Pokud profil používá microstick pro pohyb myši, import v příslušné vrstvě nastaví virtuální osy X a Y. Nepodporované položky zobrazí v přehledu. Výsledek můžeš upravit a uložit jako `.bap.json`. Profiler umí načíst i profily uložené v předchozích verzích.

**Časované klávesy** jsou makro. Jedno tlačítko může postupně stisknout a uvolnit několik kláves s původními prodlevami. Samostatné kroky můžou běžet při stisku, držení i uvolnění tlačítka.

V přiřazení ovladače otevři **Časované klávesy** a zvol **Vytvořit makro** nebo **Zobrazit a upravit makro**. U každého kroku vyber klávesu, stisk nebo uvolnění a prodlevu před akcí v milisekundách. Kroky můžeš v každé fázi přidávat, upravovat, přesouvat a odebírat. Fáze **Držení** se opakuje po dobu držení ovladače. Volba dokončení rozpracované fáze **Stisk** určuje, zda se při brzkém puštění nejdřív dokončí zbývající kroky stisku, nebo se rovnou spustí fáze **Puštění**.

Pro záznam celé sekvence vyber fázi a klikni na **Nahrát makro**. Zahraj zkratku nebo posloupnost kláves v nahrávacím okně. Tlačítka **Zastavit** a **Přidat kroky** vloží zachycené stisky, uvolnění a prodlevy na konec zvolené fáze.

## Uložené profily

Profiler ukládá profily do `Dokumenty/Black Adders Profiler/profiles` aktuálního uživatele. Používá systémovou složku Dokumenty, včetně přesměrované složky ve Windows a umístění nastaveného přes XDG v Linuxu.

Při prvním spuštění po aktualizaci Profiler zkopíruje stávající profily z aplikačních dat. Zachová už uložené profily v Dokumentech i nastavení obnovení posledního profilu. Původní soubory v aplikačních datech zůstanou jako záloha.

## Spuštění ze zdrojových souborů

Ze složky projektu spusť v Pythonu 3.10 nebo novějším s podporou Tk příkaz `python -m black_adders`. Na Linuxu se příkaz obvykle jmenuje `python3`. V Debianu a Ubuntu můžeš podporu Tk doplnit balíčkem `python3-tk`.

Testy spustíš příkazem `python -m unittest discover -s test -v`. Čtení obou os microsticku bylo ověřeno s fyzickým X52 Pro ve Windows. Výstup přes vJoy a `uinput` byl ověřen se simulovaným rozhraním.

## Sestavení balíčků

- Windows `packaging/windows/build.ps1 -Runtime <složka přenosného Pythonu x64 s Tk>` používá kompilátor .NET Framework systému Windows. Balíček obsahuje CPython 3.13.18 a Tk 8.6.15 z archivního balíčku `install_only_stripped`. [Python Build Standalone](https://github.com/astral-sh/python-build-standalone/releases/tag/20261124)
- Do `.build/vjoy/` vlož podepsaný instalátor vJoy 2.2.2.0 pod názvem `vJoySetup.exe` a licenci vydání jako `LICENSE.txt`. Jinou složku můžeš předat parametrem `-VJoyDirectory`. Sestavení kontroluje podpis instalátoru a kontrolní součty obou souborů. [Vydání vJoy](https://github.com/BrunnerInnovation/vJoy/releases/tag/v2.2.2.0) · [Licence MIT](https://raw.githubusercontent.com/BrunnerInnovation/vJoy/v2.2.2.0/LICENSE.txt)
- Linux `python3 packaging/linux/build.py` vytvoří `.deb` a `.tar.gz` ve složce `dist`.
- CachyOS a Arch Linux `python3 packaging/linux/build_arch.py` vytvoří `.pkg.tar.zst` ve složce `dist`.
