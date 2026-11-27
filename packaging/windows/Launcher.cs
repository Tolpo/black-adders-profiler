using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Black Adders Profiler")]
[assembly: AssemblyProduct("Black Adders Profiler")]

internal static class Launcher
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length > 1 || (args.Length == 1 && args[0] != "--autostart")) return 2;
        try
        {
            string location = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
            string python = Path.Combine(location, @"python\pythonw.exe");
            string script = Path.Combine(location, "launch.pyw");
            string arguments = "-E -s -B \"" + script + "\"";
            if (args.Length == 1) arguments += " --autostart";
            using (Process child = Process.Start(new ProcessStartInfo(python, arguments)
                { WorkingDirectory = location, UseShellExecute = false })) { }
            return 0;
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "Black Adders Profiler", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
