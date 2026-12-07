using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("SYLVA")]
[assembly: AssemblyProduct("S.Y.L.V.A.")]
[assembly: AssemblyDescription("Screen-Yielding Lightweight Visual Assistant")]
[assembly: AssemblyVersion("0.1.0.0")]
[assembly: AssemblyFileVersion("0.1.0.0")]

namespace SylvaLauncher
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            string rootDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(
                Path.DirectorySeparatorChar,
                Path.AltDirectorySeparatorChar
            );

            string venvPythonW = Path.Combine(rootDir, ".venv", "Scripts", "pythonw.exe");
            string venvPython = Path.Combine(rootDir, ".venv", "Scripts", "python.exe");
            string targetExe = File.Exists(venvPythonW) ? venvPythonW : (File.Exists(venvPython) ? venvPython : "");

            if (string.IsNullOrEmpty(targetExe))
            {
                MessageBox.Show(
                    "Virtual environment SYLVA (.venv) tidak ditemukan di:\n" + rootDir +
                    "\n\nJalankan setup di SETUP.md terlebih dahulu (python -m venv .venv).",
                    "SYLVA Launcher",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }

            string extraArgs = "";
            if (args != null && args.Length > 0)
            {
                for (int i = 0; i < args.Length; i++)
                {
                    extraArgs += " \"" + args[i].Replace("\"", "\\\"") + "\"";
                }
            }

            var psi = new ProcessStartInfo
            {
                FileName = targetExe,
                Arguments = "-m sylva" + extraArgs,
                WorkingDirectory = rootDir,
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden
            };

            try
            {
                Process.Start(psi);
                return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Gagal menjalankan SYLVA:\n" + ex.Message,
                    "SYLVA Launcher",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
        }
    }
}
