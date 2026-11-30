# Black Adders Profiler

Black Adders Profiler is a desktop app for the Logitech and Saitek **X52 Professional H.O.T.A.S.** It maps buttons, hat switches, and axis movements to keystrokes and shortcuts on Windows and Linux. You can also route an input axis to a virtual joystick and edit profiles while the joystick is disconnected.

## Installation

Download the package for your system from [GitHub Releases](https://github.com/Tolpo/black-adders-profiler/releases). The examples below use version 0.4.11. Use the filename that matches your download.

### Windows 10 and 11 (x64)

Run `BlackAddersProfiler-0.4.11-Windows-x64-Setup.exe`. You can choose the installation folder and whether to create desktop and Start menu shortcuts. When you update, the installer defaults to your existing installation folder. Windows profiles run through the Logitech driver and DirectOutput. You can skip the optional vJoy component.

Open **Axes and devices → X52 Pro driver…** to download and run the official Logitech package for Windows x64. Black Adders Profiler verifies the download and its digital signature before opening the installer, which includes the driver, DirectOutput for the display, and the original Logitech Profiler. [Logitech X52 Pro download](https://support.logi.com/hc/en-us/articles/360025130594-X52-Professional-Space-Flight-H-O-T-A-S-Software)

In the same dialog, use **Disable at sign-in** to stop the original Logitech Profiler from starting with Windows. The driver and DirectOutput remain available. An entry shared by all users requires administrator approval. **Enable at sign-in** reverses the change.

### Debian and Ubuntu

Run the following command in the folder containing the downloaded package. The package requires Python 3.10 or later.

```sh
sudo apt install ./black-adders-profiler_0.4.11_all.deb
```

Reconnect the joystick and open **Black Adders Profiler** from the application menu. The package installs udev rules that give the signed-in user access to the X52 Pro and to the virtual keyboard and joystick. Run Profiler as a regular user. To uninstall it, run `sudo apt remove black-adders-profiler`.

### CachyOS and Arch Linux

Run the following command in the folder containing the downloaded package. [pacman documentation](https://man.archlinux.org/man/pacman.8)

```sh
sudo pacman -U ./black-adders-profiler-0.4.11-1-any.pkg.tar.zst
```

The package adds Profiler to the application menu and applies udev rules to connected X52 Pro devices and `uinput`. Run Profiler from your desktop session as a regular user. On Wayland, the Tk window requires XWayland (`xorg-xwayland`). If the input monitor still shows the X52 Pro as disconnected, reconnect the joystick. To uninstall Profiler, run `sudo pacman -R black-adders-profiler`.

### Other Linux distributions

Install Python 3.10 or later with Tk support, extract `black-adders-profiler-0.4.11-linux.tar.gz`, and run `./install.sh` from the extracted folder. The script adds Profiler to your application menu. Profiler uses the Linux kernel's built-in HID support. On systems that use udev and logind, run the following commands to set up device access.

```sh
sudo install -m 0644 70-black-adders-profiler.rules /etc/udev/rules.d/
sudo modprobe uinput
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput
```

Reconnect the joystick. If `uinput` does not load after a reboot, run `sudo modprobe uinput` again. To uninstall Profiler, run `./install.sh --uninstall` from the extracted folder. Manage the separately installed udev rule at `/etc/udev/rules.d/70-black-adders-profiler.rules`.

### Updates from GitHub

Open **Updates…** at the bottom of the main window to check the public GitHub releases. When an update is available, use **Download and install**. [Black Adders Profiler releases](https://github.com/Tolpo/black-adders-profiler/releases)

Profiler selects the package for your installation and verifies its SHA-256 checksum against the GitHub release. On Windows, Profiler closes before launching the installer. On Linux, system packages use `pkexec` to authorize installation, and per-user `.tar.gz` installations run their own install script. Restart Profiler after an update on Linux.

## Usage

1. Connect the X52 Pro via USB and check the status at the top right. The **Input monitor** shows pressed buttons, POV hat direction, and the position of each axis exposed by the operating system.
2. Click **Import** to open an existing profile or **New** to create your own.
3. Select a mode and double-click a control. With the joystick connected, you can also click **Detect control**, then press a button, use a hat switch, or move an axis. On the **Keyboard shortcut** tab, click **Record shortcut…**, press a shortcut such as `Ctrl + Shift + F`, and release the keys. You can also enter a combination of up to eight keys manually, starting with the modifiers.
4. Click **Save** to store the profile as `Profile Name.pr0` on Windows or `Profile Name.json` on Linux. To move a profile between systems, **Export** it on the source system and **Import** that file on the destination system.
5. With the profile selected, click **Activate** and switch to the game. Leave Profiler running with its window open or minimized.

On Windows, the Logitech driver runs the `.pr0` profile. On Linux, Profiler sends keys to the window with focus and pauses its output while you edit. Games can still read the original joystick inputs directly on Linux.

Under **Settings → App language**, choose Czech, English, or the system default. The system default uses Czech on Czech-language systems and English on other systems. A manual selection takes effect the next time Profiler starts. Saved profile names and binding descriptions appear in their original language.

Launching Profiler again opens its existing window, including when it is hidden in the notification area.

### Notification area

Right-click the Black Adders Profiler icon and choose a saved profile. If an X52 Pro is connected, the profile activates immediately. Closing the main window hides it in the notification area. Choose **Quit** to exit Profiler and release its outputs. On Linux, the icon requires a desktop with StatusNotifier support and GTK 3 with AppIndicator. [Ayatana AppIndicator](https://github.com/AyatanaIndicators/libayatana-appindicator)

Enable **Settings → Start at sign-in** to launch Profiler when you sign in to the current account. On Windows, you can also control the **Black Adders Profiler** entry under **Task Manager → Startup apps**. If the notification area is available, the icon appears next to the clock. [Microsoft startup apps guide](https://support.microsoft.com/en-us/windows/experience/startup-boot/configure-startup-applications-in-windows)

Enable **Activate the last used profile at sign-in** to reactivate the last saved profile you used once the X52 Pro is available. If Windows requires approval for a device change, activate the profile manually from the icon menu or the main window.

Pressing a button or moving a hat switch selects its row in the open list of bindings. If a filter hides that row, Profiler reveals it temporarily.

### Modes and Pinkie

- The X52 Pro's three-position selector switches the active bindings. On Windows, the active `.pr0` defines its selector and Pinkie layers. Select any available layer in the editor to view its bindings.
- On Linux, use **Settings → Profile modes** to disable modes you do not use. A disabled selector position uses the first enabled mode. You can also disable the physical selector and switch active modes in the main window.
- When the Pinkie (B06) layer is enabled, its bindings apply while you hold the button. Releasing it returns to the base mode. The Pinkie layer uses its own bindings where defined and inherits the rest from the base mode. Click **Remove binding** to disable an input in the layer. Click it again to restore inheritance.

### Moving profiles between Windows and Linux

On Windows, **New** creates a Logitech SST profile with three modes and their Pinkie layers. **Import** opens existing `.pr0` files directly and converts `.json` profiles to `.pr0`. **Activate** runs the current profile through the Logitech X52 Pro driver and DirectOutput. Saving an active `.pr0` reloads it in the driver.

On Linux, **New** creates a `.json` profile. **Import** also converts Logitech `.pr0` profiles. **Save** puts the converted profile in your Documents profile library.

Conversion transfers supported shortcuts, macros, scrolling, modes, Pinkie layers and axis commands. The import dialog lists settings that behave differently on the destination system, such as virtual buttons and axes on Linux. The source file stays available for settings specific to its original format.

### Analog axes and microstick

On Windows, the active `.pr0` determines axis behavior. On Linux, select a layer and click **Axis output** to assign keys, a native X52 Pro axis, or a virtual axis. The Pinkie layer can inherit or override the base mode's output. Choosing an analog output disables keys for both directions of that axis in the selected layer.

- **Native X52 Pro axis** uses the input reported to the operating system by the joystick. Select **X52 Pro** in the game. A native axis may remain available to the game after a layer change. Use virtual axes to control output by mode.
- **Virtual axis** on Linux routes values to a virtual **X52 Professional H.O.T.A.S**. Profiler creates this device through `uinput` and centers its axes when you deactivate a profile. Leave Profiler running to keep the virtual device available to games. [uinput documentation](https://docs.kernel.org/input/uinput.html)

**Axes and devices** shows the physical axes and their current positions. On Windows, you can install native X52 Pro mapping from Alexandre Simoes Tavares’s project. Profiler backs up the original settings so you can restore them. Reconnect the joystick and start the game to load the new settings. Games with an axis limit may stop listing the physical rudder axis. [X52 PRO Mouse Ministick to Axes](https://github.com/alex-smtv/X52-PRO-Mouse-Ministick-to-Axes)

On Windows, use **Axes and devices → Disable mouse** to turn off the separate **SaitekMouse** emulation when you use the physical microstick axes. This also disables clicking and scrolling from the emulated mouse device. **Restore mouse** re-enables emulation.

On Linux, **Axis output → Falcon BMS preset** maps the stick, throttle, rotaries, rudder and microstick to one virtual joystick. The preset puts the microstick on Slider and Dial. Use **Apply to all enabled layers** to apply those routes to every mode and Pinkie layer. The **Sent** column shows the values the virtual device receives.

Activate the profile before starting Falcon BMS Launcher. Under **Controls → All Axes**, select the physical X52 Pro on Windows. If you use the Linux preset, select the virtual **X52 Professional H.O.T.A.S** and bind Slider and Dial to **TQS: Cursor X & Y**. [Falcon BMS Launcher binding files](https://github.com/BenchmarkSims/FalconBMS-LauncherV3#current-json-binding-files)

On Linux, profiles with virtual button assignments send those buttons through the virtual joystick. Assign each base action to that device in the game and clear the old physical assignment. Profiler suspends those virtual buttons while Pinkie is held.

On Linux, if the game reads a physical button alongside its Pinkie shortcut, clear the game's direct button assignment and map the base and Pinkie shortcuts in Profiler. [Falcon BMS Launcher controls](https://github.com/BenchmarkSims/FalconBMS-LauncherV3)

### X52 Pro display

The multifunction display (MFD) shows the active mode on the first line, the held control’s binding description on the second, and the profile name on the third. If a binding has no description, the display uses the control name. Each line holds 16 unaccented characters. The SHIFT indicator lights up while the Pinkie layer is active. On Windows, Profiler uses Logitech DirectOutput for text and the Logitech driver interface for the SHIFT indicator. If you have multiple display pages, use the left wheel on the throttle to select the Profiler page. On Linux, Profiler controls the display over USB. Reconnect the joystick after installing updated udev rules. [Logitech X52 Pro and DirectOutput](https://www.logitech.com/assets/65327/3/x52-professional-hotas.pdf) · [X52 Pro protocol](https://git.nirenjan.com/mirror/libx52/commit/e9bfeb0f02c4289908754d2df12a22750bc24c5a)

### Timed keys

**Timed keys** lets a single button run a macro that presses and releases a sequence of keys with the original delays. Separate steps can run when you press, hold, or release the button.

When editing a control binding, open **Timed keys** and click **Create macro…** or **View and edit macro…**. For each step, choose a key, whether to press or release it, and the delay before that action in milliseconds. You can add, edit, reorder, and remove steps in each phase. The **Hold** phase repeats while you hold the control. The setting for completing the **Press** phase determines whether an early release finishes the remaining press steps or starts the **Release** phase immediately.

To record a full sequence, select a phase and click **Record macro**. Play the shortcut or key sequence in the recording window. Click **Stop** and then **Add steps** to append the recorded key presses, releases, and delays to the selected phase.

## Saved profiles

Profiler saves profiles in `Documents/Black Adders Profiler/profiles` for the current user. It uses the system’s Documents folder, including a redirected folder on Windows or the XDG-configured location on Linux.

New filenames follow the display name, for example `Training Falcon.pr0` on Windows or `Training Falcon.json` on Linux. If that filename is in use, Profiler adds a number. Windows can also open and save a `.pr0` at its existing location. On Linux, existing `.bap.json` profiles get a named `.json` file when you save them.

On Linux, older JSON profiles are copied from the application data directory to Documents. On Windows, use **Import** to convert any older JSON profiles you want to use.

## Running from source

From the project directory, run `python -m black_adders` with Python 3.10 or later and Tk support. On Linux, the Python command is usually `python3`. On Debian and Ubuntu, the `python3-tk` package provides Tk support.

Run the tests with `python -m unittest discover -s test -v`. Both microstick axes were tested on a physical X52 Pro running on Windows. Simulated interfaces were used to verify vJoy and `uinput` output.

## Building packages

- On Windows, `packaging/windows/build.ps1 -Runtime <portable x64 Python folder with Tk>` uses the Windows .NET Framework compiler. The package includes CPython 3.13.18 and Tk 8.6.15 from the `install_only_stripped` archive. [Python Build Standalone](https://github.com/astral-sh/python-build-standalone/releases/tag/20261124)
- Put the signed vJoy 2.2.2.0 installer in `.build/vjoy/` as `vJoySetup.exe` and the release license as `LICENSE.txt`. Use `-VJoyDirectory` to supply a different folder. The build checks the installer’s signature and the checksums of both files. [vJoy release](https://github.com/BrunnerInnovation/vJoy/releases/tag/v2.2.2.0) · [MIT license](https://raw.githubusercontent.com/BrunnerInnovation/vJoy/v2.2.2.0/LICENSE.txt)
- For Linux, `python3 packaging/linux/build.py` creates the `.deb` and `.tar.gz` packages in `dist`.
- For CachyOS and Arch Linux, `python3 packaging/linux/build_arch.py` creates the `.pkg.tar.zst` package in `dist`.
