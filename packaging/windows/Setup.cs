using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Black Adders Profiler")]
[assembly: AssemblyVersion("0.1.0.0")]

internal static class Setup
{
    private const string Name = "Black Adders Profiler";
    private const string Marker = ".black-adders-profiler";
    private const string RegistryPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\BlackAddersProfiler";
    private static readonly string InstallParent = Path.Combine(Environment.GetFolderPath(
        Environment.SpecialFolder.LocalApplicationData), "Programs");
    private static readonly string Location = Path.Combine(InstallParent, Name);
    private static readonly string Shortcut = Path.Combine(Environment.GetFolderPath(
        Environment.SpecialFolder.Programs), Name + ".lnk");

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
#if INSTALLER
            if (!Environment.Is64BitOperatingSystem)
                throw new InvalidOperationException("Balíček vyžaduje 64bitový systém Windows.");

            if (!Confirm("Nainstalovat Black Adders Profiler pro tohoto uživatele?"))
                return 0;
            Install();
            if (Confirm("Black Adders Profiler je nainstalovaný. Otevřít aplikaci?"))
                Process.Start(PythonPath(), "-E -s -B " + Quote(Path.Combine(Location, "launch.pyw")));
#else
            if (args.Length == 2 && args[0] == "--remove")
            {
                int launcherId = int.Parse(args[1]);
                try { Process.GetProcessById(launcherId).WaitForExit(8000); }
                catch (ArgumentException) { }
                Remove();
                MessageBox.Show("Aplikace byla odinstalovaná. Uložené profily jsou stále dostupné.", Name);
            }
            else if (Confirm("Odinstalovat Black Adders Profiler a ponechat uložené profily?"))
            {
                string temporary = Path.Combine(Path.GetTempPath(), "BlackAddersUninstall-" + Guid.NewGuid() + ".exe");
                File.Copy(Assembly.GetExecutingAssembly().Location, temporary);
                Process.Start(temporary, "--remove " + Process.GetCurrentProcess().Id);
            }
#endif
            return 0;
        }
        catch (Exception error)
        {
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

    private static void EnsureOwned()
    {
        if (Directory.Exists(Location) && (!File.Exists(Path.Combine(Location, Marker))
            || (File.GetAttributes(Location) & FileAttributes.ReparsePoint) != 0))
            throw new IOException("Instalační složka obsahuje data jiné aplikace: " + Location);
    }

    private static void EnsureClosed()
    {
        string bundledPython = Path.Combine(Location, @"python\pythonw.exe");
        foreach (Process process in Process.GetProcessesByName("pythonw"))
        {
            using (process)
            {
                string executable;
                try { executable = process.MainModule.FileName; }
                catch (Win32Exception) { continue; }
                catch (InvalidOperationException) { continue; }
                if (string.Equals(executable, bundledPython, StringComparison.OrdinalIgnoreCase))
                    throw new IOException("Zavři Black Adders Profiler a zkus akci znovu.");
            }
        }
    }

#if INSTALLER
    private static string PythonPath() { return Path.Combine(Location, @"python\pythonw.exe"); }

    private static void Install()
    {
        Directory.CreateDirectory(InstallParent);
        EnsureOwned();
        EnsureClosed();
        string stage = Location + ".install-" + Guid.NewGuid();
        string backup = Location + ".previous-" + Guid.NewGuid();
        Directory.CreateDirectory(stage);
        try
        {
            using (Stream resource = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
                Extract(resource, stage);
            File.WriteAllText(Path.Combine(stage, Marker), Name);
            if (Directory.Exists(Location))
                Directory.Move(Location, backup);
            try
            {
                Directory.Move(stage, Location);
                WriteShortcuts();
            }
            catch
            {
                if (Directory.Exists(Location)) Directory.Delete(Location, true);
                if (Directory.Exists(backup)) Directory.Move(backup, Location);
                throw;
            }
        }
        finally
        {
            if (Directory.Exists(stage)) Directory.Delete(stage, true);
            if (Directory.Exists(backup) && Directory.Exists(Location)) Directory.Delete(backup, true);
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

    private static void WriteShortcuts()
    {
        Directory.CreateDirectory(Path.GetDirectoryName(Shortcut));
        Type shellType = Type.GetTypeFromProgID("WScript.Shell", true);
        object shell = Activator.CreateInstance(shellType);
        object link = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod,
            null, shell, new object[] { Shortcut });
        Type linkType = link.GetType();
        linkType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, link, new object[] { PythonPath() });
        linkType.InvokeMember("Arguments", BindingFlags.SetProperty, null, link,
            new object[] { "-E -s -B " + Quote(Path.Combine(Location, "launch.pyw")) });
        linkType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, link, new object[] { Location });
        linkType.InvokeMember("Save", BindingFlags.InvokeMethod, null, link, null);
        using (RegistryKey key = Registry.CurrentUser.CreateSubKey(RegistryPath))
        {
            key.SetValue("DisplayName", Name);
            key.SetValue("DisplayVersion", "0.1.0");
            key.SetValue("InstallLocation", Location);
            key.SetValue("UninstallString", Quote(Path.Combine(Location, "Uninstall.exe")));
            key.SetValue("NoModify", 1);
            key.SetValue("NoRepair", 1);
        }
    }
#else
    private static void Remove()
    {
        EnsureOwned();
        EnsureClosed();
        if (Directory.Exists(Location)) Directory.Delete(Location, true);
        if (File.Exists(Shortcut)) File.Delete(Shortcut);
        Registry.CurrentUser.DeleteSubKeyTree(RegistryPath, false);
    }
#endif
}
