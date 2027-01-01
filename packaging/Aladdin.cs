// Aladdin.exe. It starts the window with the Python beside it, and then ends.
// The window runs as pythonw.exe on purpose: the rules of computer control block that program,
// so a task can never press buttons in Aladdin's own window.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

[assembly: AssemblyTitle("Aladdin")]
[assembly: AssemblyProduct("Aladdin")]
[assembly: AssemblyDescription("Aladdin")]
[assembly: AssemblyVersion("0.1.0.0")]
[assembly: AssemblyFileVersion("0.1.0.0")]

static class Program
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int MessageBoxW(IntPtr window, string text, string title, uint kind);

    static int Main()
    {
        string folder = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        try
        {
            using (var window = Process.Start(new ProcessStartInfo(
                Path.Combine(folder, "pythonw.exe"), "-m aladdin.desktop")
                { UseShellExecute = false, WorkingDirectory = folder }))
            {
                // 1 means that the window itself has already said what is wrong.
                if (!window.WaitForExit(8000) || window.ExitCode == 0 || window.ExitCode == 1) return 0;
                Say("Aladdin ended with an error.");
            }
        }
        catch (Exception)
        {
            Say("Parts of Aladdin are missing in " + folder + ".");
        }
        return 2;
    }

    static void Say(string text) { MessageBoxW(IntPtr.Zero, text, "Aladdin", 0x10); }
}
