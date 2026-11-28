# Black Adders Profiler

Black Adders Profiler is a desktop app for the Logitech and Saitek **X52 Professional H.O.T.A.S.** It maps buttons, hat switches, and axis movements to keystrokes and shortcuts on Windows and Linux. You can also route an input axis to a virtual joystick and edit profiles while the joystick is disconnected.

## Installation

Download the package for your system from [GitHub Releases](https://github.com/Tolpo/black-adders-profiler/releases). The examples below use version 0.4.8. Use the filename that matches your download.

### Windows 10 and 11 (x64)

Run `BlackAddersProfiler-0.4.8-Windows-x64-Setup.exe`. You can choose the installation folder and whether to create desktop and Start menu shortcuts. When you update, the installer defaults to your existing installation folder. The package includes Python, Tk, and a signed vJoy installer. If you use native axes, you can skip vJoy. Installing vJoy requires Windows administrator approval.

Open **Axes and devices → X52 Pro driver…** to download and run the official Logitech package for Windows x64. Black Adders Profiler verifies the download and its digital signature before opening the installer, which includes the driver, DirectOutput for the display, and the original Logitech Profiler. [Logitech X52 Pro download](https://support.logi.com/hc/en-us/articles/360025130594-X52-Professional-Space-Flight-H-O-T-A-S-Software)

In the same dialog, use **Disable at sign-in** to stop the original Logitech Profiler from starting with Windows. The driver and DirectOutput remain available. An entry shared by all users requires administrator approval. **Enable at sign-in** reverses the change.

### Debian and Ubuntu

Run the following command in the folder containing the downloaded package. The package requires Python 3.10 or later.

```sh
sudo apt install ./black-adders-profiler_0.4.8_all.deb
```

Reconnect the joystick and open **Black Adders Profiler** from the application menu. The package installs udev rules that give the signed-in user access to the X52 Pro and to the virtual keyboard and joystick. Run Profiler as a regular user. To uninstall it, run `sudo apt remove black-adders-profiler`.

### CachyOS and Arch Linux

Run the following command in the folder containing the downloaded package. [pacman documentation](https://man.archlinux.org/man/pacman.8)

```sh
sudo pacman -U ./black-adders-profiler-0.4.8-1-any.pkg.tar.zst
```

The package adds Profiler to the application menu and applies udev rules to connected X52 Pro devices and `uinput`. Run Profiler from your desktop session as a regular user. On Wayland, the Tk window requires XWayland (`xorg-xwayland`). If the input monitor still shows the X52 Pro as disconnected, reconnect the joystick. To uninstall Profiler, run `sudo pacman -R black-adders-profiler`.

### Other Linux distributions

Install Python 3.10 or later with Tk support, extract `black-adders-profiler-0.4.8-linux.tar.gz`, and run `./install.sh` from the extracted folder. The script adds Profiler to your application menu. Profiler uses the Linux kernel's built-in HID support. On systems that use udev and logind, run the following commands to set up device access.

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
4. Click **Save** to store the profile in the library as `Profile Name.json`. **Export** suggests the same name for a portable copy that works on Windows and Linux.
5. With the profile selected, click **Activate** and switch to the game. Leave Profiler running with its window open or minimized. Profiler holds the bound keys while the input is active and releases them when it ends.

Profiler sends keystrokes to the window with focus and pauses output while its own window has focus. It processes the profile locally while you play. Games can still read the original joystick inputs directly. Windows restricts applications from sending keystrokes to windows running with higher privileges. [Microsoft SendInput documentation](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-sendinput)

Under **Settings → App language**, choose Czech, English, or the system default. The system default uses Czech on Czech-language systems and English on other systems. A manual selection takes effect the next time Profiler starts. Saved profile names and binding descriptions appear in their original language.

Launching Profiler again opens its existing window, including when it is hidden in the notification area.

### Notification area

Right-click the Black Adders Profiler icon and choose a saved profile. If an X52 Pro is connected, the profile activates immediately. Closing the main window hides it in the notification area. Choose **Quit** to exit Profiler and release its outputs. On Linux, the icon requires a desktop with StatusNotifier support and GTK 3 with AppIndicator. [Ayatana AppIndicator](https://github.com/AyatanaIndicators/libayatana-appindicator)

Enable **Settings → Start at sign-in** to launch Profiler when you sign in to the current account. On Windows, you can also control the **Black Adders Profiler** entry under **Task Manager → Startup apps**. If the notification area is available, the icon appears next to the clock. [Microsoft startup apps guide](https://support.microsoft.com/en-us/windows/experience/startup-boot/configure-startup-applications-in-windows)

Enable **Activate the last used profile at sign-in** to reactivate the last saved profile you used once the X52 Pro is available. If Windows requires approval for a device change, activate the profile manually from the icon menu or the main window.

Pressing a button or moving a hat switch selects its row in the open list of bindings. If a filter hides that row, Profiler reveals it temporarily.

### Modes and Pinkie

- The X52 Pro’s three-position selector switches the active bindings and the displayed layer. You can open another layer for editing between selector changes. If the Windows Logitech driver hides the selector positions, Profiler requests the same button reporting mode as the joystick control panel when it connects and releases that mode when it exits. You can disable the physical selector in **Settings** and switch the active mode in the main window.
- Under **Settings → Profile modes**, disable modes you do not use. A disabled selector position uses the first enabled mode. Re-enable a mode to see its saved bindings in the editor.
- When the Pinkie (B06) layer is enabled, its bindings apply while you hold the button. Releasing it returns to the base mode. The Pinkie layer uses its own bindings where defined and inherits the rest from the base mode. Click **Remove binding** to disable an input in the layer. Click it again to restore inheritance.
- **Settings** provides a shared threshold for mapping axes to keys. You can bind a different key combination to each direction of an axis.

### Analog axes and microstick

Select a layer and click **Axis output**. You can assign keys, a native X52 Pro axis, or a virtual axis to each input. The Pinkie layer can inherit or override the base mode’s output. Selecting a native or virtual axis disables key bindings for both directions of that axis in the selected layer.

- **Native X52 Pro axis** uses the input reported to the operating system by the joystick. Select **X52 Pro** in the game. A native axis may remain available to the game after a layer change. Use virtual axes to control output by mode.
- **Virtual axis** routes values to **vJoy Device** on Windows (device **1**) and **X52 Professional H.O.T.A.S** on Linux. Profiler creates the Linux device through `uinput` at startup and centers its axes when you deactivate a profile. Keep Profiler running while you switch profiles or play so the game can keep using the same device. [vJoy](https://github.com/BrunnerInnovation/vJoy/releases/tag/v2.2.2.0) · [uinput documentation](https://docs.kernel.org/input/uinput.html)

**Axes and devices** shows the physical axes and their current positions. On Windows, you can install native X52 Pro mapping from Alexandre Simoes Tavares’s project. Profiler backs up the original settings so you can restore them. Reconnect the joystick and start the game to load the new settings. Games with an axis limit may stop listing the physical rudder axis. [X52 PRO Mouse Ministick to Axes](https://github.com/alex-smtv/X52-PRO-Mouse-Ministick-to-Axes)

When you activate a profile that uses the microstick as axes, Profiler disables the separate emulated mouse **SaitekMouse** if Windows reports it. This also disables clicking and scrolling for that virtual device. Windows requests administrator approval only when the device state changes. **Axes and devices → Restore mouse** re-enables emulation.

For one device in Falcon BMS, open **Axis output → Falcon BMS preset** in Profiler. The preset maps the stick, throttle, rotaries and rudder to virtual X, Y, Z, Rx, Ry and Rz. It maps the microstick to Slider and Dial. The physical precision slider remains available for key bindings. By default the preset applies to the selected layer. Use **Apply to all enabled layers** to use the same analog routes in every active mode and Pinkie layer. The **Sent** column shows the values delivered to the virtual joystick while the profile and layer are active.

Activate the profile before starting Falcon BMS Launcher. Under **Controls → All Axes**, bind the flight axes and **TQS: Cursor X & Y** under **X52 Professional H.O.T.A.S** on Linux or **vJoy Device** on Windows. Use Slider for Cursor X and Dial for Cursor Y. On Windows, enable those axes in **Configure vJoy** for device **1**. On CachyOS, GE-Proton exposes the same product ID and axis order through DirectInput, so Falcon BMS Launcher can reuse bindings created under either name. If an earlier Linux build used **Black Adders Profiler Virtual Joystick**, move its saved assignments to **X52 Professional H.O.T.A.S** once. [Falcon BMS Launcher binding files](https://github.com/BenchmarkSims/FalconBMS-LauncherV3#current-json-binding-files) · [Proton DirectInput](https://github.com/ValveSoftware/wine/blob/proton_10.0/dlls/dinput/joystick_hid.c#L628-L638)

Profiles with virtual button assignments send the selected buttons through the same virtual joystick. For each routed button, assign the base action to the virtual device in the game and clear its old physical assignment. Profiler suspends those virtual buttons while Pinkie is held. On Windows, set the button count for vJoy device **1** to cover the highest routed button number.

To use Pinkie shortcuts with native X52 Pro axes and keyboard output, assign the game's keyboard shortcut in the base layer and the desired shortcut in the Pinkie layer. Clear the corresponding direct button assignment in Falcon BMS Launcher. Falcon BMS can report a physical button in its input monitor even when that button has no action assigned. [Falcon BMS Launcher controls](https://github.com/BenchmarkSims/FalconBMS-LauncherV3)

### X52 Pro display

The multifunction display (MFD) shows the active mode on the first line, the held control’s binding description on the second, and the profile name on the third. If a binding has no description, the display uses the control name. Each line holds 16 unaccented characters. The SHIFT indicator lights up while the Pinkie layer is active. On Windows, Profiler uses Logitech DirectOutput for text and the Logitech driver interface for the SHIFT indicator. If you have multiple display pages, use the left wheel on the throttle to select the Profiler page. On Linux, Profiler controls the display over USB. Reconnect the joystick after installing updated udev rules. [Logitech X52 Pro and DirectOutput](https://www.logitech.com/assets/65327/3/x52-professional-hotas.pdf) · [X52 Pro protocol](https://git.nirenjan.com/mirror/libx52/commit/e9bfeb0f02c4289908754d2df12a22750bc24c5a)

### Importing `.pr0` profiles

The importer converts programmed modes and Pinkie layers, key bindings, macros, and individual vertical scroll actions. For axes, it supports three position bands with a neutral center and commands triggered by movement direction. It converts sensitivity for directional axes linearly into the number of actions from end to end. If a profile uses the microstick to move the mouse, the importer assigns virtual X and Y axes in that layer. The import summary lists unsupported items. You can edit the imported profile and save it as a `.json` profile.

**Timed keys** lets a single button run a macro that presses and releases a sequence of keys with the original delays. Separate steps can run when you press, hold, or release the button.

When editing a control binding, open **Timed keys** and click **Create macro…** or **View and edit macro…**. For each step, choose a key, whether to press or release it, and the delay before that action in milliseconds. You can add, edit, reorder, and remove steps in each phase. The **Hold** phase repeats while you hold the control. The setting for completing the **Press** phase determines whether an early release finishes the remaining press steps or starts the **Release** phase immediately.

To record a full sequence, select a phase and click **Record macro**. Play the shortcut or key sequence in the recording window. Click **Stop** and then **Add steps** to append the recorded key presses, releases, and delays to the selected phase.

## Saved profiles

Profiler saves profiles in `Documents/Black Adders Profiler/profiles` for the current user. It uses the system’s Documents folder, including a redirected folder on Windows or the XDG-configured location on Linux.

Profile filenames follow the display name, for example `Training Falcon.json`. If that filename is already in use, Profiler adds a number such as `Training Falcon (2).json`. Existing `.bap.json` profiles still open and get a named `.json` file when you save them. Renaming the saved file also updates the last used profile at sign-in.

On first launch after updating, Profiler copies existing profiles from the application data directory. It retains profiles already saved in Documents and the setting to restore the last used profile. The original files in the application data directory remain available as a backup.

## Running from source

From the project directory, run `python -m black_adders` with Python 3.10 or later and Tk support. On Linux, the Python command is usually `python3`. On Debian and Ubuntu, the `python3-tk` package provides Tk support.

Run the tests with `python -m unittest discover -s test -v`. Both microstick axes were tested on a physical X52 Pro running on Windows. Simulated interfaces were used to verify vJoy and `uinput` output.

## Building packages

- On Windows, `packaging/windows/build.ps1 -Runtime <portable x64 Python folder with Tk>` uses the Windows .NET Framework compiler. The package includes CPython 3.13.18 and Tk 8.6.15 from the `install_only_stripped` archive. [Python Build Standalone](https://github.com/astral-sh/python-build-standalone/releases/tag/20261124)
- Put the signed vJoy 2.2.2.0 installer in `.build/vjoy/` as `vJoySetup.exe` and the release license as `LICENSE.txt`. Use `-VJoyDirectory` to supply a different folder. The build checks the installer’s signature and the checksums of both files. [vJoy release](https://github.com/BrunnerInnovation/vJoy/releases/tag/v2.2.2.0) · [MIT license](https://raw.githubusercontent.com/BrunnerInnovation/vJoy/v2.2.2.0/LICENSE.txt)
- For Linux, `python3 packaging/linux/build.py` creates the `.deb` and `.tar.gz` packages in `dist`.
- For CachyOS and Arch Linux, `python3 packaging/linux/build_arch.py` creates the `.pkg.tar.zst` package in `dist`.
