using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Security.Principal;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Black Adders Profiler")]

internal static class Setup
{
    private const string Name = "Black Adders Profiler";
    private const string Marker = ".black-adders-profiler";
    private const string RegistryPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\BlackAddersProfiler";
    private const string AutostartKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    private const string AutostartApprovalKey = @"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run";
    private const string AutostartValue = "BlackAddersProfiler";
    private static readonly string DefaultLocation = Path.Combine(Environment.GetFolderPath(
        Environment.SpecialFolder.LocalApplicationData), "Programs", Name);
    private static readonly string StartMenuShortcut = Path.Combine(Environment.GetFolderPath(
        Environment.SpecialFolder.Programs), Name + ".lnk");
    private static readonly string DesktopShortcut = Path.Combine(Environment.GetFolderPath(
        Environment.SpecialFolder.DesktopDirectory), Name + ".lnk");

    [STAThread]
    private static int Main(string[] args)
    {
#if INSTALLER
        bool quiet = false;
        bool skipVJoy = false;
        foreach (string argument in args)
        {
            if (argument == "--quiet" && !quiet)
                quiet = true;
            else if (argument == "--skip-vjoy" && !skipVJoy)
                skipVJoy = true;
            else
                return 2;
        }
#endif
        try
        {
#if INSTALLER
            if (!Environment.Is64BitOperatingSystem)
                throw new InvalidOperationException("Balíček vyžaduje 64bitový systém Windows.");

            InstallOptions options = ReadOptions();
            if (!quiet)
            {
                Application.EnableVisualStyles();
                options = ChooseOptions(options);
            }
            if (options == null)
                return 0;
            string vJoyStatus = null;
            bool restart = false;
            bool installed = false;
            WithInstallLock(delegate { installed = Install(options, quiet, skipVJoy, out vJoyStatus, out restart); });
            if (quiet)
            {
                WriteInstallLog((installed ? "Black Adders Profiler je nainstalovaný. " : "Instalace aplikace nebyla dokončena. ")
                    + vJoyStatus);
                return installed ? (restart ? 3010 : 0) : 1;
            }
            if (!installed)
                return 1;
            if (Confirm("Black Adders Profiler je nainstalovaný.\r\n\r\n" + vJoyStatus
                + "\r\n\r\nOtevřít aplikaci?"))
                Process.Start(new ProcessStartInfo(PythonPath(options.Location), LaunchArguments(options.Location))
                    { WorkingDirectory = options.Location });
#else
            if (args.Length == 3 && args[0] == "--remove")
            {
                int launcherId = int.Parse(args[1]);
                try
                {
                    using (Process launcher = Process.GetProcessById(launcherId))
                    {
                        if (!launcher.WaitForExit(8000))
                            throw new IOException("Odinstalátor se nepodařilo ukončit. Zkus akci znovu.");
                    }
                }
                catch (ArgumentException) { }
                WithInstallLock(delegate { Remove(NormalizeLocation(args[2])); });
                MessageBox.Show("Aplikace byla odinstalovaná. Uložené profily jsou stále dostupné.", Name);
            }
            else if (args.Length == 0 && Confirm("Odinstalovat Black Adders Profiler a ponechat uložené profily?"))
            {
                string location = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
                EnsureOwned(location, false);
                EnsureClosed(location);
                string temporary = Path.Combine(Path.GetTempPath(), "BlackAddersUninstall-" + Guid.NewGuid() + ".exe");
                File.Copy(Assembly.GetExecutingAssembly().Location, temporary);
                Process.Start(temporary, "--remove " + Process.GetCurrentProcess().Id + " " + Quote(location));
            }
#endif
            return 0;
        }
        catch (Exception error)
        {
#if INSTALLER
            if (quiet)
            {
                WriteInstallLog(error.Message);
                return 1;
            }
#endif
            MessageBox.Show(error.Message, Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static string Quote(string value) { return '"' + value + '"'; }

    private static bool Confirm(string text)
    {
        return MessageBox.Show(text, Name, MessageBoxButtons.YesNo, MessageBoxIcon.Question)
            == DialogResult.Yes;
    }

    private static string NormalizeLocation(string path)
    {
        string value = path.Trim().Replace(Path.AltDirectorySeparatorChar, Path.DirectorySeparatorChar);
        string root = Path.GetPathRoot(value);
        if (string.IsNullOrEmpty(root) || root.Length < 3 || root[1] != ':' || root[2] != '\\')
            throw new ArgumentException("Zadej úplnou cestu ke složce na místním disku.");
        string location = Path.GetFullPath(value);
        if (location.Length == root.Length)
            throw new ArgumentException("Vyber složku na disku.");
        return location.TrimEnd(Path.DirectorySeparatorChar);
    }

    private static string RegisteredLocation()
    {
        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(RegistryPath))
        {
            string location = key == null ? null : key.GetValue("InstallLocation") as string;
            return string.IsNullOrWhiteSpace(location) ? null : NormalizeLocation(location);
        }
    }

    private static bool SamePath(string first, string second)
    {
        return string.Equals(first, second, StringComparison.OrdinalIgnoreCase);
    }

    private static string AutostartCommand(string location)
    {
        return Quote(Path.Combine(location, Name + ".exe")) + " --autostart";
    }

    private static string LegacyAutostartCommand(string location)
    {
        return Quote(PythonPath(location)) + " -E -s -B " + Quote(Path.Combine(location, "launch.pyw")) + " --autostart";
    }

    private static bool OwnsAutostart(object command, string location)
    {
        string value = command as string;
        return value != null && location != null && (SamePath(value, AutostartCommand(location))
            || SamePath(value, LegacyAutostartCommand(location)));
    }

    private static void RemoveAutostart(string location)
    {
        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(AutostartKey, true))
        {
            if (key == null || !OwnsAutostart(key.GetValue(AutostartValue), location)) return;
            using (RegistryKey approval = Registry.CurrentUser.OpenSubKey(AutostartApprovalKey, true))
            {
                key.DeleteValue(AutostartValue, false);
                if (approval != null) approval.DeleteValue(AutostartValue, false);
            }
        }
    }

    private static void RegisterAutostart(string previous, string location)
    {
        string command = AutostartCommand(location);
        using (RegistryKey key = Registry.CurrentUser.CreateSubKey(AutostartKey))
        {
            object current = key.GetValue(AutostartValue);
            if (SamePath(current as string, command)) return;
            if (current != null)
            {
                if (!OwnsAutostart(current, previous) && !OwnsAutostart(current, location)) return;
                if (command.Length > 260)
                    throw new IOException("Cesta ke spuštění je pro automatický start Windows příliš dlouhá.");
                // Keep the existing Task Manager decision, including a missing enabled-by-default record.
                key.SetValue(AutostartValue, command, RegistryValueKind.String);
                return;
            }
            if (command.Length > 260) return;
            using (RegistryKey approval = Registry.CurrentUser.CreateSubKey(AutostartApprovalKey))
            {
                object oldApproval = approval.GetValue(AutostartValue, null, RegistryValueOptions.DoNotExpandEnvironmentNames);
                RegistryValueKind oldKind = oldApproval == null ? RegistryValueKind.None : approval.GetValueKind(AutostartValue);
                byte[] disabled = new byte[12];
                disabled[0] = 3;
                Buffer.BlockCopy(BitConverter.GetBytes(DateTime.UtcNow.ToFileTimeUtc()), 0, disabled, 4, 8);
                // Make a fresh registration visible in Startup Apps without opting the user in.
                approval.SetValue(AutostartValue, disabled, RegistryValueKind.Binary);
                try { key.SetValue(AutostartValue, command, RegistryValueKind.String); }
                catch
                {
                    if (oldApproval == null) approval.DeleteValue(AutostartValue, false);
                    else approval.SetValue(AutostartValue, oldApproval, oldKind);
                    throw;
                }
            }
        }
    }

    private static void EnsureOwned(string location, bool allowEmpty)
    {
        if (File.Exists(location))
            throw new IOException("Na zvolené cestě už existuje soubor: " + location);
        if (!Directory.Exists(location))
            return;

        string markerFile = Path.Combine(location, Marker);
        if ((File.GetAttributes(location) & FileAttributes.ReparsePoint) == 0)
        {
            if (File.Exists(markerFile) && (File.GetAttributes(markerFile) & FileAttributes.ReparsePoint) == 0
                && File.ReadAllText(markerFile) == Name)
                return;
            if (allowEmpty && Directory.GetFileSystemEntries(location).Length == 0)
                return;
        }
        throw new IOException("Vyber novou nebo prázdnou složku, případně složku s instalací Profileru: " + location);
    }

    private static string PythonPath(string location) { return Path.Combine(location, @"python\pythonw.exe"); }

    private static void EnsureClosed(string location)
    {
        string bundledPython = PythonPath(location);
        foreach (Process process in Process.GetProcessesByName("pythonw"))
        {
            using (process)
            {
                string executable;
                try { executable = process.MainModule.FileName; }
                catch (Win32Exception) { continue; }
                catch (InvalidOperationException) { continue; }
                if (SamePath(executable, bundledPython))
                    throw new IOException("Zavři Black Adders Profiler a zkus akci znovu.");
            }
        }
    }

    private static void WithInstallLock(Action action)
    {
        using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
        using (Mutex mutex = new Mutex(false, @"Global\BlackAddersProfiler.Setup." + identity.User.Value))
        {
            bool acquired;
            try { acquired = mutex.WaitOne(0); }
            catch (AbandonedMutexException) { acquired = true; }
            if (!acquired)
                throw new IOException("Už probíhá instalace nebo odinstalace Black Adders Profileru.");
            try { action(); }
            finally { mutex.ReleaseMutex(); }
        }
    }

#if INSTALLER
    private sealed class InstallOptions
    {
        public readonly string Location;
        public readonly bool Desktop;
        public readonly bool StartMenu;

        public InstallOptions(string location, bool desktop, bool startMenu)
        {
            Location = location;
            Desktop = desktop;
            StartMenu = startMenu;
        }
    }

    private static string LaunchArguments(string location) { return "-E -s -B " + Quote(Path.Combine(location, "launch.pyw")); }
    private static string IconPath(string location)
    {
        return Path.Combine(location, "black_adders", "assets", "black-adders-profiler.ico");
    }

    private static InstallOptions ReadOptions()
    {
        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(RegistryPath))
        {
            return new InstallOptions(RegisteredLocation() ?? DefaultLocation,
                key == null || !Equals(key.GetValue("DesktopShortcut"), 0),
                key == null || !Equals(key.GetValue("StartMenuShortcut"), 0));
        }
    }

    private static InstallOptions ChooseOptions(InstallOptions defaults)
    {
        InstallOptions selected = null;
        using (Form form = new Form())
        using (System.Drawing.Icon icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath))
        {
            form.Text = "Instalace Black Adders Profileru";
            form.Icon = icon;
            form.StartPosition = FormStartPosition.CenterScreen;
            form.FormBorderStyle = FormBorderStyle.FixedDialog;
            form.AutoScaleMode = AutoScaleMode.Font;
            form.MaximizeBox = false;
            form.MinimizeBox = false;
            form.ClientSize = new System.Drawing.Size(590, 172);

            Label label = new Label { Text = "Instalační složka", Left = 12, Top = 13, AutoSize = true };
            TextBox location = new TextBox { Text = defaults.Location, Left = 12, Top = 34, Width = 470 };
            Button browse = new Button { Text = "Procházet…", Left = 490, Top = 32, Width = 88 };
            browse.Click += delegate
            {
                using (FolderBrowserDialog dialog = new FolderBrowserDialog())
                {
                    dialog.Description = "Vyber složku pro Black Adders Profiler.";
                    if (Directory.Exists(location.Text)) dialog.SelectedPath = location.Text;
                    if (dialog.ShowDialog(form) == DialogResult.OK) location.Text = dialog.SelectedPath;
                }
            };
            CheckBox desktop = new CheckBox { Text = "Vytvořit zástupce na ploše",
                Checked = defaults.Desktop, Left = 12, Top = 68, AutoSize = true };
            CheckBox startMenu = new CheckBox { Text = "Vytvořit zástupce v nabídce Start",
                Checked = defaults.StartMenu, Left = 12, Top = 93, AutoSize = true };
            Button install = new Button { Text = "Nainstalovat", Left = 390, Top = 133, Width = 92 };
            Button cancel = new Button { Text = "Zrušit", Left = 490, Top = 133, Width = 88, DialogResult = DialogResult.Cancel };
            install.Click += delegate
            {
                try
                {
                    string destination = NormalizeLocation(location.Text);
                    CheckDestination(destination, RegisteredLocation());
                    selected = new InstallOptions(destination, desktop.Checked, startMenu.Checked);
                    form.DialogResult = DialogResult.OK;
                }
                catch (Exception error)
                {
                    MessageBox.Show(form, error.Message, Name, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    location.Focus();
                }
            };

            form.Controls.AddRange(new Control[] { label, location, browse, desktop, startMenu, install, cancel });
            form.AcceptButton = install;
            form.CancelButton = cancel;
            form.ShowDialog();
        }
        return selected;
    }

    private static void WriteInstallLog(string message)
    {
        Console.Error.WriteLine(message);
        string folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), Name);
        try
        {
            Directory.CreateDirectory(folder);
            File.AppendAllText(Path.Combine(folder, "install.log"), DateTimeOffset.Now.ToString("O")
                + "  " + message + Environment.NewLine);
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    private static void CheckDestination(string location, string previous)
    {
        EnsureOwned(location, true);
        if (previous == null || SamePath(previous, location) || !Directory.Exists(previous))
            return;
        if (location.StartsWith(previous + "\\", StringComparison.OrdinalIgnoreCase)
            || previous.StartsWith(location + "\\", StringComparison.OrdinalIgnoreCase))
            throw new IOException("Nová a původní instalační složka nesmějí být vnořené do sebe.");
        EnsureOwned(previous, false);
    }

    private static void DeleteStagingFolder(string path)
    {
        if (path == null) return;
        try { if (Directory.Exists(path)) Directory.Delete(path, true); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    private const int SharingViolation = unchecked((int)0x80070020);

    private static IOException MoveError(string source, string destination, Exception error)
    {
        return new IOException("Přesun z „" + source + "“ do „" + destination + "“ se nezdařil. "
            + error.Message, error);
    }

    private static void MoveInstallEntry(string source, string destination)
    {
        try
        {
            if ((File.GetAttributes(source) & FileAttributes.Directory) != 0)
                Directory.Move(source, destination);
            else
                File.Move(source, destination);
        }
        catch (IOException error) { throw MoveError(source, destination, error); }
        catch (UnauthorizedAccessException error) { throw MoveError(source, destination, error); }
    }

    private static void MoveInstallEntries(string source, string destination,
        List<KeyValuePair<string, string>> moves)
    {
        foreach (string entry in Directory.GetFileSystemEntries(source))
        {
            string target = Path.Combine(destination, Path.GetFileName(entry));
            MoveInstallEntry(entry, target);
            moves.Add(new KeyValuePair<string, string>(entry, target));
        }
    }

    private static void InstallInPlace(string location, string stage, string backup, Action register,
        out bool keepRecoveryFiles)
    {
        keepRecoveryFiles = false;
        EnsureOwned(location, false);
        Directory.CreateDirectory(backup);
        var moves = new List<KeyValuePair<string, string>>();
        try
        {
            MoveInstallEntries(location, backup, moves);
            MoveInstallEntries(stage, location, moves);
            register();
        }
        catch (Exception error)
        {
            keepRecoveryFiles = true;
            var rollbackErrors = new List<Exception>();
            for (int index = moves.Count - 1; index >= 0; index--)
            {
                KeyValuePair<string, string> move = moves[index];
                try { MoveInstallEntry(move.Value, move.Key); }
                catch (Exception rollbackError) { rollbackErrors.Add(rollbackError); }
            }
            if (rollbackErrors.Count != 0)
            {
                string rollbackMessage = rollbackErrors[0].Message;
                rollbackErrors.Insert(0, error);
                throw new IOException("Aktualizace se nezdařila a původní instalaci se nepodařilo úplně obnovit. "
                    + error.Message + " " + rollbackMessage + " Záložní složky: " + backup + " a " + stage,
                    new AggregateException(rollbackErrors));
            }
            keepRecoveryFiles = false;
            DeleteStagingFolder(backup);
            throw;
        }
        DeleteStagingFolder(backup);
    }

    private static bool Install(InstallOptions options, bool quiet, bool skipVJoy, out string vJoyStatus, out bool restart)
    {
        string location = options.Location;
        string previous = RegisteredLocation();
        CheckDestination(location, previous);
        EnsureClosed(location);
        bool relocate = previous != null && !SamePath(previous, location) && Directory.Exists(previous);
        if (relocate) EnsureClosed(previous);

        string stage = location + ".install-" + Guid.NewGuid().ToString("N");
        string backup = location + ".previous-" + Guid.NewGuid().ToString("N");
        string previousBackup = relocate ? previous + ".previous-" + Guid.NewGuid().ToString("N") : null;
        try { Directory.CreateDirectory(stage); }
        catch (UnauthorizedAccessException error)
        {
            throw new IOException("Do zvolené složky nelze zapisovat. Vyber jinou složku nebo spusť instalátor jako správce pod svým účtem.", error);
        }

        bool keepRecoveryFiles = false;
        try
        {
            using (Stream resource = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
                Extract(resource, stage);
            if (!PrepareVJoy(stage, quiet, skipVJoy, out vJoyStatus, out restart))
                return false;
            File.WriteAllText(Path.Combine(stage, Marker), Name);
            CheckDestination(location, previous);
            EnsureClosed(location);
            if (relocate) EnsureClosed(previous);
            if (Directory.Exists(location))
            {
                try { Directory.Move(location, backup); }
                catch (IOException error)
                {
                    if (error.HResult != SharingViolation || (previous != null && !SamePath(previous, location)))
                        throw MoveError(location, backup, error);
                    // Older updaters wait here with the installation root as their working directory.
                    InstallInPlace(location, stage, backup, delegate { RegisterInstallation(options); },
                        out keepRecoveryFiles);
                    return true;
                }
                catch (UnauthorizedAccessException error) { throw MoveError(location, backup, error); }
            }
            bool staged = false;
            try
            {
                if (relocate) MoveInstallEntry(previous, previousBackup);
                MoveInstallEntry(stage, location);
                staged = true;
                RegisterInstallation(options);
            }
            catch
            {
                if (staged) Directory.Move(location, stage);
                if (Directory.Exists(backup)) Directory.Move(backup, location);
                if (previousBackup != null && Directory.Exists(previousBackup)) Directory.Move(previousBackup, previous);
                throw;
            }
            DeleteStagingFolder(backup);
            DeleteStagingFolder(previousBackup);
            return true;
        }
        finally
        {
            if (!keepRecoveryFiles) DeleteStagingFolder(stage);
        }
    }

    private static bool PrepareVJoy(string stage, bool quiet, bool skipVJoy, out string status, out bool restart)
    {
        restart = false;
        if (VJoyAxesReady(stage))
        {
            status = "Zařízení vJoy 1 má povolené osy X a Y.";
            return true;
        }

        const string nativeStatus = "Pro přímé použití os microsticku otevři v aplikaci nastavení nativních os X52 Pro.";
        if (skipVJoy)
        {
            status = nativeStatus;
            return true;
        }

        if (VJoyPresent())
            return AskInstallWithoutVJoy("V nainstalovaném vJoy nejsou dostupné osy X a Y na zařízení 1."
                + " Zkontroluj zařízení v Configure vJoy.", quiet, out status);

        if (!quiet)
        {
            DialogResult choice = MessageBox.Show(
                "Nainstalovat také podepsaný ovladač vJoy pro virtuální osy?"
                + "\r\n\r\nAno přidá vJoy. Windows může požádat o oprávnění správce."
                + "\r\nNe pokračuje instalací pro přímé použití os X52 Pro.",
                Name, MessageBoxButtons.YesNoCancel, MessageBoxIcon.Question, MessageBoxDefaultButton.Button1);
            if (choice != DialogResult.Yes)
            {
                status = choice == DialogResult.No ? nativeStatus : "Instalace byla zrušena.";
                return choice == DialogResult.No;
            }
        }

        int result;
        try { result = RunVJoyInstaller(); }
        catch (Win32Exception error)
        {
            string message = error.NativeErrorCode == 1223
                ? "Instalace vJoy byla zrušená při potvrzení oprávnění správce."
                : "Instalátor vJoy se nepodařilo spustit. " + error.Message;
            return AskInstallWithoutVJoy(message, quiet, out status);
        }
        catch (TimeoutException error)
        {
            // The driver's child process can wait for a Windows restart after
            // the virtual HID device has already become available.
            if (VJoyAxesReady(stage))
            {
                status = "Zařízení vJoy 1 s osami X a Y je dostupné. Dokončení instalace ovladače ještě může vyžadovat restart Windows.";
                restart = true;
                return true;
            }
            return AskInstallWithoutVJoy(error.Message, quiet, out status);
        }

        if (result == 8 || result == 3010)
        {
            status = "Instalace vJoy bude pokračovat po restartu Windows.";
            restart = true;
            return true;
        }
        if (result != 0)
            return AskInstallWithoutVJoy("Instalace vJoy skončila s kódem " + result + ".", quiet, out status);

        for (int attempt = 0; attempt < 12; attempt++)
        {
            if (VJoyAxesReady(stage))
            {
                status = "Zařízení vJoy 1 má povolené osy X a Y.";
                return true;
            }
            Thread.Sleep(350);
        }
        return AskInstallWithoutVJoy("Instalátor vJoy skončil, ale zařízení 1 s osami X a Y se nepřihlásilo."
            + " Zkontroluj zařízení v Configure vJoy.", quiet, out status);
    }

    private static bool AskInstallWithoutVJoy(string message, bool quiet, out string status)
    {
        status = message;
        if (quiet)
            return false;
        return MessageBox.Show(message + "\r\n\r\nPokračovat instalací aplikace bez virtuálních os?", Name,
            MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
    }

    private static bool VJoyPresent()
    {
        using (RegistryKey service = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\vjoy"))
        {
            if (service != null) return true;
        }
        return File.Exists(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                   @"vJoy\x64\vJoyInterface.dll"))
            || File.Exists(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                   @"vJoy\x64\vJoyInterface.dll"));
    }

    private static bool VJoyAxesReady(string stage)
    {
        const string probe = "import os, sys\n"
            + "sys.path.insert(0, os.getcwd())\n"
            + "from black_adders.virtual_windows import _load_library\n"
            + "try:\n    library = _load_library()\n"
            + "except OSError:\n    sys.exit(1)\n"
            + "ready = library.vJoyEnabled() and library.GetVJDStatus(1) in (0, 1, 2) and all(\n"
            + "    library.GetVJDAxisExist(1, axis) > 0 for axis in (0x30, 0x31))\n"
            + "sys.exit(0 if ready else 1)";
        using (Process check = Process.Start(new ProcessStartInfo(Path.Combine(stage, @"python\python.exe"),
            "-I -B -c " + Quote(probe)) { WorkingDirectory = stage, UseShellExecute = false, CreateNoWindow = true }))
        {
            if (check.WaitForExit(15000)) return check.ExitCode == 0;
            try { check.Kill(); }
            catch (InvalidOperationException) { }
            return false;
        }
    }

    private static int RunVJoyInstaller()
    {
        string folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "BAP-vJoy-" + Guid.NewGuid().ToString("N"));
        string installer = Path.Combine(folder, "vJoySetup.exe");
        Directory.CreateDirectory(folder);
        bool keepForRestart = false;
        try
        {
            using (Stream resource = Assembly.GetExecutingAssembly().GetManifestResourceStream("vJoySetup.exe"))
            using (FileStream file = new FileStream(installer, FileMode.CreateNew))
                resource.CopyTo(file);

            using (FileStream file = new FileStream(installer, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (SHA256 sha256 = SHA256.Create())
            using (X509Certificate signer = X509Certificate.CreateFromSignedFile(installer))
            {
                if (!string.Equals(BitConverter.ToString(sha256.ComputeHash(file)).Replace("-", ""),
                        BundledVJoy.Sha256, StringComparison.OrdinalIgnoreCase)
                    || !string.Equals(signer.GetCertHashString(), BundledVJoy.Signer, StringComparison.OrdinalIgnoreCase))
                    throw new IOException("Podpis nebo kontrolní součet přiloženého instalátoru vJoy nesouhlasí.");

                using (Process process = Process.Start(new ProcessStartInfo(installer,
                    @"/VERYSILENT /SP- /SUPPRESSMSGBOXES /NORESTART /NOCLOSEAPPLICATIONS /NORESTARTAPPLICATIONS /RESTARTEXITCODE=3010 /COMPONENTS=Apps\vJoyConf,Apps\vJoyMon")
                    { WorkingDirectory = folder, UseShellExecute = true, Verb = "runas" }))
                {
                    if (!process.WaitForExit(300000))
                    {
                        keepForRestart = true;
                        throw new TimeoutException("Instalátor vJoy se do pěti minut nedokončil."
                            + " Zkontroluj jeho okna a dokonči instalaci vJoy před opakováním instalace aplikace.");
                    }
                    // Upstream points its restart continuation at this exact installer path.
                    keepForRestart = process.ExitCode == 8 || process.ExitCode == 3010;
                    return process.ExitCode;
                }
            }
        }
        finally
        {
            if (!keepForRestart)
            {
                try
                {
                    File.Delete(installer);
                    Directory.Delete(folder);
                }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
        }
    }

    private static void Extract(Stream resource, string destination)
    {
        string prefix = Path.GetFullPath(destination) + Path.DirectorySeparatorChar;
        using (ZipArchive archive = new ZipArchive(resource, ZipArchiveMode.Read))
        {
            foreach (ZipArchiveEntry entry in archive.Entries)
            {
                string target = Path.GetFullPath(Path.Combine(destination, entry.FullName));
                if (!target.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                    throw new IOException("Neplatná cesta v instalačním balíčku.");
                if (entry.Name.Length == 0)
                    Directory.CreateDirectory(target);
                else
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    entry.ExtractToFile(target);
                }
            }
        }
    }

    private static void WriteShortcut(string path, string location, bool enabled)
    {
        if (!enabled)
        {
            File.Delete(path);
            return;
        }
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        Type shellType = Type.GetTypeFromProgID("WScript.Shell", true);
        object shell = Activator.CreateInstance(shellType);
        object link = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod,
            null, shell, new object[] { path });
        Type linkType = link.GetType();
        linkType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, link, new object[] { PythonPath(location) });
        linkType.InvokeMember("Arguments", BindingFlags.SetProperty, null, link,
            new object[] { LaunchArguments(location) });
        linkType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, link, new object[] { location });
        linkType.InvokeMember("Description", BindingFlags.SetProperty, null, link, new object[] { Name });
        linkType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, link,
            new object[] { IconPath(location) + ",0" });
        linkType.InvokeMember("Save", BindingFlags.InvokeMethod, null, link, null);
    }

    private static void RestoreShortcut(string path, byte[] previous)
    {
        if (previous != null) File.WriteAllBytes(path, previous);
        else if (File.Exists(path)) File.Delete(path);
    }

    private static void RegisterInstallation(InstallOptions options)
    {
        string previous = RegisteredLocation();
        var values = new Dictionary<string, object>
        {
            { "DisplayName", Name },
            { "DisplayVersion", Assembly.GetExecutingAssembly().GetName().Version.ToString(3) },
            { "InstallLocation", options.Location },
            { "UninstallString", Quote(Path.Combine(options.Location, "Uninstall.exe")) },
            { "DisplayIcon", Quote(IconPath(options.Location)) + ",0" },
            { "DesktopShortcut", options.Desktop ? 1 : 0 },
            { "StartMenuShortcut", options.StartMenu ? 1 : 0 },
            { "NoModify", 1 },
            { "NoRepair", 1 },
        };
        var previousValues = new Dictionary<string, object>();
        var previousKinds = new Dictionary<string, RegistryValueKind>();
        bool hadRegistration;
        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(RegistryPath))
        {
            hadRegistration = key != null;
            if (key != null)
            {
                foreach (string valueName in values.Keys)
                {
                    object value = key.GetValue(valueName, null, RegistryValueOptions.DoNotExpandEnvironmentNames);
                    if (value == null) continue;
                    previousValues.Add(valueName, value);
                    previousKinds.Add(valueName, key.GetValueKind(valueName));
                }
            }
        }
        byte[] desktop = File.Exists(DesktopShortcut) ? File.ReadAllBytes(DesktopShortcut) : null;
        byte[] startMenu = File.Exists(StartMenuShortcut) ? File.ReadAllBytes(StartMenuShortcut) : null;
        bool registryTouched = false;
        try
        {
            WriteShortcut(DesktopShortcut, options.Location, options.Desktop);
            WriteShortcut(StartMenuShortcut, options.Location, options.StartMenu);
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(RegistryPath))
            {
                registryTouched = true;
                foreach (KeyValuePair<string, object> value in values)
                    key.SetValue(value.Key, value.Value);
            }
            RegisterAutostart(previous, options.Location);
        }
        catch
        {
            try
            {
                if (registryTouched && !hadRegistration)
                    Registry.CurrentUser.DeleteSubKeyTree(RegistryPath, false);
                else if (registryTouched)
                {
                    using (RegistryKey key = Registry.CurrentUser.OpenSubKey(RegistryPath, true))
                    {
                        foreach (string valueName in values.Keys)
                        {
                            object value;
                            if (previousValues.TryGetValue(valueName, out value))
                                key.SetValue(valueName, value, previousKinds[valueName]);
                            else
                                key.DeleteValue(valueName, false);
                        }
                    }
                }
            }
            finally
            {
                try { RestoreShortcut(DesktopShortcut, desktop); }
                finally { RestoreShortcut(StartMenuShortcut, startMenu); }
            }
            throw;
        }
    }
#else
    private static void Remove(string location)
    {
        EnsureOwned(location, false);
        EnsureClosed(location);
        bool registered = SamePath(location, RegisteredLocation());
        RemoveAutostart(location);
        if (Directory.Exists(location)) Directory.Delete(location, true);
        if (registered)
        {
            if (File.Exists(DesktopShortcut)) File.Delete(DesktopShortcut);
            if (File.Exists(StartMenuShortcut)) File.Delete(StartMenuShortcut);
            Registry.CurrentUser.DeleteSubKeyTree(RegistryPath, false);
        }
    }
#endif
}
