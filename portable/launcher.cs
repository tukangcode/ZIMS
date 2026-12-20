// launcher.cs — Windows control panel and portable launcher for ZIM Maker Kit Portable.
// Compiles with built-in Windows .NET Framework 4 csc.exe (/target:winexe).
using System;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

internal static class Launcher
{
    [STAThread]
    private static int Main(string[] args)
    {
        string appDir = Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        string pythonExe = Path.Combine(appDir, "runtime", "python.exe");
        string entryPy = Path.Combine(appDir, "zmk_main.py");
        string logsDir = Path.Combine(appDir, "logs");
        string logPath = Path.Combine(logsDir, "hub_launch.log");

        if (!File.Exists(pythonExe) || !File.Exists(entryPy))
        {
            MessageBox.Show(
                "Could not find runtime\\python.exe or zmk_main.py in:\n" + appDir,
                "ZIM Maker Kit Portable",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }

        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        string key = @"Local\ZIMS_" + ShortHash(appDir.ToLowerInvariant());
        bool created;
        using (var signal = new EventWaitHandle(false, EventResetMode.AutoReset, key, out created))
        {
            if (!created) { signal.Set(); return 0; }
            try
            {
                Directory.CreateDirectory(logsDir);
                using (var panel = new ControlPanel(appDir, logPath, args, signal))
                    Application.Run(panel);
                return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "ZIMS", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }
    }

    internal static string QuoteArg(string arg)
    {
        if (string.IsNullOrEmpty(arg)) return "\"\"";
        bool needsQuotes = false;
        foreach (char c in arg)
        {
            if (char.IsWhiteSpace(c) || c == '"') { needsQuotes = true; break; }
        }
        if (!needsQuotes) return arg;

        StringBuilder sb = new StringBuilder();
        sb.Append('"');
        int backslashes = 0;
        foreach (char c in arg)
        {
            if (c == '\\')
            {
                backslashes++;
            }
            else if (c == '"')
            {
                sb.Append('\\', backslashes * 2 + 1);
                sb.Append('"');
                backslashes = 0;
            }
            else
            {
                if (backslashes > 0) { sb.Append('\\', backslashes); backslashes = 0; }
                sb.Append(c);
            }
        }
        if (backslashes > 0) sb.Append('\\', backslashes * 2);
        sb.Append('"');
        return sb.ToString();
    }

    private static string ShortHash(string text)
    {
        using (SHA256 sha = SHA256.Create())
        {
            byte[] bytes = sha.ComputeHash(Encoding.UTF8.GetBytes(text));
            StringBuilder sb = new StringBuilder(16);
            for (int i = 0; i < 8; i++) sb.Append(bytes[i].ToString("x2"));
            return sb.ToString();
        }
    }

}
