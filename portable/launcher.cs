// launcher.cs — Windowless one-click portable launcher for ZIM Maker Kit Portable.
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

        // Prevent accidental duplicate Hub launches when double-clicked with no arguments.
        bool useMutex = (args == null || args.Length == 0);
        Mutex mutex = null;
        bool createdNew = true;
        if (useMutex)
        {
            string hash = ShortHash(appDir.ToLowerInvariant());
            mutex = new Mutex(true, "Local\\ZIM_Maker_Kit_Hub_" + hash, out createdNew);
            if (!createdNew)
            {
                string existingUrl = ReadLastHubUrl(logPath) ?? "http://127.0.0.1:8780/";
                OpenUrlOrFile(existingUrl);
                mutex.Dispose();
                return 0;
            }
        }

        try
        {
            Directory.CreateDirectory(logsDir);
            object logLock = new object();
            StringBuilder recentErrors = new StringBuilder();

            using (StreamWriter logWriter = new StreamWriter(logPath, false, new UTF8Encoding(false)))
            {
                logWriter.AutoFlush = true;
                logWriter.WriteLine(string.Format("[{0:yyyy-MM-dd HH:mm:ss}] Starting ZIM Maker Kit Hub from {1}", DateTime.Now, appDir));

                StringBuilder argBuilder = new StringBuilder();
                argBuilder.Append("-B -X utf8 ");
                argBuilder.Append(QuoteArg(entryPy));
                argBuilder.Append(" hub");
                if (args != null)
                {
                    foreach (string a in args)
                    {
                        argBuilder.Append(' ');
                        argBuilder.Append(QuoteArg(a));
                    }
                }

                ProcessStartInfo psi = new ProcessStartInfo
                {
                    FileName = pythonExe,
                    Arguments = argBuilder.ToString(),
                    WorkingDirectory = appDir,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    StandardOutputEncoding = Encoding.UTF8,
                    StandardErrorEncoding = Encoding.UTF8
                };
                psi.EnvironmentVariables["PYTHONUTF8"] = "1";
                psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";

                using (Process proc = new Process())
                {
                    proc.StartInfo = psi;
                    proc.OutputDataReceived += (s, e) =>
                    {
                        if (e.Data == null) return;
                        lock (logLock) { logWriter.WriteLine(e.Data); }
                    };
                    proc.ErrorDataReceived += (s, e) =>
                    {
                        if (e.Data == null) return;
                        lock (logLock)
                        {
                            logWriter.WriteLine("[ERR] " + e.Data);
                            if (recentErrors.Length < 1200)
                            {
                                recentErrors.AppendLine(e.Data);
                            }
                        }
                    };

                    proc.Start();
                    proc.BeginOutputReadLine();
                    proc.BeginErrorReadLine();
                    proc.WaitForExit();

                    int code = proc.ExitCode;
                    lock (logLock)
                    {
                        logWriter.WriteLine(string.Format("[{0:yyyy-MM-dd HH:mm:ss}] Hub exited with code {1}", DateTime.Now, code));
                    }

                    if (code != 0)
                    {
                        string detail = recentErrors.ToString().Trim();
                        if (detail.Length > 700) detail = detail.Substring(detail.Length - 700);
                        string msg = "ZIM Maker Kit Hub exited unexpectedly (code " + code + ").\n\n" +
                                     (detail.Length > 0 ? detail + "\n\n" : "") +
                                     "Full log: " + logPath;
                        MessageBox.Show(msg, "ZIM Maker Kit Portable", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }
                    return code;
                }
            }
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "Failed to start ZIM Maker Kit Portable:\n" + ex.Message + "\n\nLog: " + logPath,
                "ZIM Maker Kit Portable",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }
        finally
        {
            if (mutex != null)
            {
                if (createdNew)
                {
                    try { mutex.ReleaseMutex(); } catch { }
                }
                mutex.Dispose();
            }
        }
    }

    private static string QuoteArg(string arg)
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

    private static string ReadLastHubUrl(string logPath)
    {
        try
        {
            if (!File.Exists(logPath)) return null;
            using (FileStream fs = new FileStream(logPath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
            using (StreamReader sr = new StreamReader(fs, Encoding.UTF8))
            {
                string content = sr.ReadToEnd();
                MatchCollection matches = Regex.Matches(content, @"http://127\.0\.0\.1:\d+/");
                if (matches.Count > 0) return matches[matches.Count - 1].Value;
            }
        }
        catch { }
        return null;
    }

    private static void OpenUrlOrFile(string target)
    {
        try
        {
            Process.Start(new ProcessStartInfo
            {
                FileName = target,
                UseShellExecute = true
            });
        }
        catch { }
    }
}
