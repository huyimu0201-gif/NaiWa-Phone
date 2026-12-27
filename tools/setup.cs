// SPDX-License-Identifier: Apache-2.0
// Compile with build_setup.ps1. The appended archive is only needed for installation.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Runtime.Versioning;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("NaiWa Phone Setup")]
[assembly: AssemblyProduct("NaiWa Phone")]
[assembly: AssemblyVersion("0.4.0.0")]
[assembly: TargetFramework(".NETFramework,Version=v4.8")]

static class Setup
{
    const int Length = __LENGTH__;
    const string Digest = "__SHA__";
    const string Members = "__FILES__";
    const string App = "naiwa-phone-desktop.exe";
    const string Removal = "Uninstall.exe";
    const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\NaiWaPhone";
    const string Title = "NaiWa Phone 0.4.0";
    static readonly string Self = Assembly.GetExecutingAssembly().Location;
    static readonly string Home = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Programs", "NaiWa Phone");
    static readonly string Link = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.Programs), "NaiWa Phone.lnk");

    static string Text(string en, string zh)
    {
        return CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "zh" ? zh : en;
    }

    static bool Ask(string en, string zh)
    {
        return MessageBox.Show(Text(en, zh), Title, MessageBoxButtons.YesNo,
            MessageBoxIcon.Question) == DialogResult.Yes;
    }

    static string Hash(Stream data)
    {
        using (var algorithm = SHA256.Create())
            return BitConverter.ToString(algorithm.ComputeHash(data)).Replace("-", "");
    }

    static string FileHash(string path)
    {
        using (var file = File.OpenRead(path)) return Hash(file);
    }

    // Inspect every existing ancestor including the final path and dangling junctions.
    static bool Exists(string path)
    {
        if (!Regex.IsMatch(path, @"^[a-zA-Z]:\\") || Path.GetFullPath(path) != path)
            throw new InvalidDataException();
        bool found = false;
        for (var current = path; current != null; current = Path.GetDirectoryName(current))
        {
            try
            {
                if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException();
                if (current == path) found = true;
            }
            catch (FileNotFoundException) {}
            catch (DirectoryNotFoundException) {}
        }
        return found;
    }

    static Dictionary<string,string> Manifest()
    {
        var result = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        var rows = Encoding.UTF8.GetString(Convert.FromBase64String(Members)).Split('\n');
        foreach (var row in rows)
        {
            if (row == "") continue;
            var name = row.Substring(65);
            foreach (var part in name.Split('/'))
            {
                if (part == "" || part.EndsWith(".") || part.EndsWith(" ") ||
                    part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                    Regex.IsMatch(part, @"^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]) *(?:\.|$)",
                        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant))
                    throw new InvalidDataException();
            }
            result.Add(name, row.Substring(0, 64));
        }
        if (!result.ContainsKey(App) || result.ContainsKey(Removal)) throw new InvalidDataException();
        return result;
    }

    static void RemoveOriginals(string root, Dictionary<string,string> files)
    {
        var folders = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var pair in files)
        {
            var file = Path.Combine(root, pair.Key.Replace('/', '\\'));
            if (Exists(file) && FileHash(file) == pair.Value) File.Delete(file);
            for (var dir = Path.GetDirectoryName(file); dir != root; dir = Path.GetDirectoryName(dir))
                folders.Add(dir);
        }
        foreach (var dir in folders.OrderByDescending(d => d.Length))
            if (Exists(dir) && !Directory.EnumerateFileSystemEntries(dir).Any()) Directory.Delete(dir);
    }

    static void Extract(string dest, bool install)
    {
        if (Exists(dest) || dest.EndsWith("\\") || dest.EndsWith(" ") || dest.EndsWith("."))
            throw new IOException();
        var files = Manifest();
        var archive = new byte[Length];
        using (var input = File.OpenRead(Self))
        {
            input.Seek(-Length, SeekOrigin.End);
            using (var buffer = new MemoryStream(archive, true)) input.CopyTo(buffer);
        }
        if (Hash(new MemoryStream(archive)) != Digest) throw new InvalidDataException();

        var parent = Path.GetDirectoryName(dest);
        Directory.CreateDirectory(parent);
        string stage = Path.Combine(parent, ".naiwa-" + Guid.NewGuid().ToString("N"));
        if (Exists(stage)) throw new IOException();
        Directory.CreateDirectory(stage);
        try
        {
            using (var zip = new ZipArchive(new MemoryStream(archive), ZipArchiveMode.Read))
            {
                if (zip.Entries.Count != files.Count) throw new InvalidDataException();
                foreach (var entry in zip.Entries)
                {
                    string checksum;
                    if (!files.TryGetValue(entry.FullName, out checksum)) throw new InvalidDataException();
                    var file = Path.Combine(stage, entry.FullName.Replace('/', '\\'));
                    if (Exists(file)) throw new IOException();
                    Directory.CreateDirectory(Path.GetDirectoryName(file));
                    using (var output = new FileStream(file, FileMode.CreateNew))
                    using (var data = entry.Open()) data.CopyTo(output);
                    if (FileHash(file) != checksum) throw new InvalidDataException();
                }
            }
            if (install)
            {
                // Keep only the small PE prefix with the immutable removal manifest.
                using (var input = File.OpenRead(Self))
                using (var output = new FileStream(Path.Combine(stage, Removal), FileMode.CreateNew))
                {
                    var head = new BinaryReader(input).ReadBytes(checked((int)input.Length - Length));
                    output.Write(head, 0, head.Length);
                }
                files.Add(Removal, FileHash(Path.Combine(stage, Removal)));
            }
            Directory.Move(stage, dest);
        }
        catch
        {
            RemoveOriginals(stage, files);
            if (!Directory.EnumerateFileSystemEntries(stage).Any()) Directory.Delete(stage);
            throw;
        }
    }

    static void Install()
    {
        if (!Ask("Install NaiWa Phone for this account and add it to Start?\n\n" + Home,
                 "为当前用户安装 NaiWa Phone 并添加到开始菜单？\n\n" + Home)) return;
        using (var old = Registry.CurrentUser.OpenSubKey(Key))
            if (old != null || Exists(Link) || Exists(Home)) throw new IOException();
        Extract(Home, true);
        string app = Path.Combine(Home, App);
        string temp = Path.Combine(Path.GetDirectoryName(Link), Guid.NewGuid() + ".lnk");
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(Link));
            dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
            dynamic shortcut = shell.CreateShortcut(temp);
            shortcut.TargetPath = app;
            shortcut.WorkingDirectory = Home;
            shortcut.Save();
            string checksum = FileHash(temp);
            File.Move(temp, Link);
            using (var key = Registry.CurrentUser.CreateSubKey(Key))
            {
                key.SetValue("DisplayName", "NaiWa Phone");
                key.SetValue("DisplayVersion", "0.4.0");
                key.SetValue("DisplayIcon", app);
                key.SetValue("InstallLocation", Home);
                key.SetValue("ShortcutHash", checksum);
                key.SetValue("NoModify", 1);
                key.SetValue("NoRepair", 1);
                key.SetValue("UninstallString", "\"" + Path.Combine(Home, Removal) + "\"");
            }
        }
        catch
        {
            MessageBox.Show(Text("Files installed. Start menu registration failed. Open the folder to launch or uninstall.",
                "文件已安装，开始菜单注册失败。请在文件夹中启动或卸载。") + "\n\n" + Home, Title);
            return;
        }
        if (Ask("Installation complete. Open NaiWa Phone?", "安装成功。现在打开 NaiWa Phone？"))
            Process.Start(new ProcessStartInfo(app) { WorkingDirectory = Home, UseShellExecute = false });
    }

    static void Uninstall()
    {
        if (!Exists(Self) || !Ask("Close NaiWa Phone, then choose Yes to uninstall it. Changed files stay in place.",
            "请先关闭 NaiWa Phone，然后选择“是”卸载。已修改的文件会保留。")) return;
        RemoveOriginals(Home, Manifest());
        bool registered = false;
        using (var key = Registry.CurrentUser.OpenSubKey(Key))
        {
            if (key != null && (string)key.GetValue("InstallLocation") == Home)
            {
                registered = true;
                if (Exists(Link) && FileHash(Link) == (string)key.GetValue("ShortcutHash"))
                    File.Delete(Link);
            }
        }
        if (registered) Registry.CurrentUser.DeleteSubKey(Key);
        // A running image cannot delete itself. Move only this small stub to user temp.
        var tmp = Path.Combine(Path.GetTempPath(), "NaiWa-" + Guid.NewGuid() + ".tmp");
        if (Exists(tmp)) throw new IOException();
        File.Move(Self, tmp);
        if (!Directory.EnumerateFileSystemEntries(Home).Any()) Directory.Delete(Home);
        MessageBox.Show(Text("NaiWa Phone was removed.", "已卸载 NaiWa Phone。"), Title);
    }

    [STAThread]
    static int Main(string[] args)
    {
        try
        {
            if (args.Length == 2 && args[0] == "--extract") Extract(args[1], false);
            else if (args.Length != 0) return 2;
            else if (String.Equals(Self, Path.Combine(Home, Removal), StringComparison.OrdinalIgnoreCase))
                Uninstall();
            else Install();
            return 0;
        }
        catch (Exception)
        {
            if (args.Length == 0)
                MessageBox.Show(Text("Could not finish. Close NaiWa Phone, check the installer checksum and remove a previous installation before retrying.",
                    "未能完成。请关闭 NaiWa Phone，校验安装包摘要，并在重新安装前卸载旧版。"), Title);
            return 1;
        }
    }
}
