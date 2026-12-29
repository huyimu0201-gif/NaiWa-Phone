// SPDX-License-Identifier: Apache-2.0
// Compile with build_setup.ps1. The appended archive is only needed for installation.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.Versioning;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("NaiWa Phone Setup")]
[assembly: AssemblyProduct("NaiWa Phone")]
[assembly: AssemblyVersion("0.5.0.0")]
[assembly: TargetFramework(".NETFramework,Version=v4.8")]
[assembly: DefaultDllImportSearchPaths(DllImportSearchPath.System32)]

static class Setup
{
    const int Length = __LENGTH__;
    const string Digest = "__SHA__";
    const string Members = "__FILES__";
    const string App = "naiwa-phone-desktop.exe";
    const string Adb = "usb/adb.exe";
    const int AdbPort = 5037;
    const string Removal = "Uninstall.exe";
    const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\NaiWaPhone";
    const string Title = "NaiWa Phone 0.5.0";
    static readonly string Self = Assembly.GetExecutingAssembly().Location;
    static readonly string Home = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Programs", "NaiWa Phone");
    static readonly string Link = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.Programs), "NaiWa Phone.lnk");
    const string Busy = "请从系统托盘退出 NaiWa Phone，并断开占用此安装的 MCP 客户端，然后重试。";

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

    // Use Restart Manager for queries only, never for shutdown or restart.
    [DllImport("rstrtmgr.dll", CharSet = CharSet.Unicode)]
    static extern int RmStartSession(out uint session, uint flags, StringBuilder key);
    [DllImport("rstrtmgr.dll", CharSet = CharSet.Unicode)]
    static extern int RmRegisterResources(uint session, uint count, string[] files,
        uint apps, IntPtr processes, uint services, IntPtr names);
    [DllImport("rstrtmgr.dll")]
    static extern int RmGetList(uint session, out uint needed, ref uint count,
        [Out] Owner[] owners, out uint reasons);
    [DllImport("rstrtmgr.dll")]
    static extern int RmEndSession(uint session);

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct Owner
    {
        public uint Pid;
        public System.Runtime.InteropServices.ComTypes.FILETIME Started;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string Name;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)] public string Service;
        public uint Type, Status, Session, Restartable;
    }

    sealed class InUse : IOException
    {
        public InUse(string detail = "") : base(Busy + "\n" +
            "Quit NaiWa Phone from the system tray and disconnect the MCP client using it. " +
            "Check file permissions before retrying." + detail) {}

        public InUse(string adb, Owner[] owners) : base(
            "此安装的 USB 调试文件仍被占用或无法确认服务归属：\n" + adb + Describe(owners) +
            "\n请退出 NaiWa Phone，断开对应的 MCP 客户端，并关闭使用上述文件的调试工具后重试。" +
            "若仍被占用，请重启 Windows 后先运行安装程序。请勿结束其他目录的 adb.exe。\n\n" +
            "Close clients using the file above. If still locked, restart Windows and retry. " +
            "Do not stop adb.exe from other directories.") {}

        public static string Describe(Owner[] owners)
        {
            return "\n" + String.Join(", ", owners.Select(p => p.Name + " (PID " + p.Pid + ")"));
        }
    }

    static IEnumerable<string> InstalledFiles(string root)
    {
        foreach (var path in Directory.EnumerateFileSystemEntries(root))
        {
            var attrs = File.GetAttributes(path);
            if ((attrs & FileAttributes.ReparsePoint) != 0) throw new InvalidDataException();
            if ((attrs & FileAttributes.Directory) != 0)
            {
                foreach (var file in InstalledFiles(path)) yield return file;
            }
            else if (!String.Equals(path, Self, StringComparison.OrdinalIgnoreCase))
                yield return path;
        }
    }

    static Owner[] ImageOwners(string[] paths)
    {
        if (paths.Length == 0) return new Owner[0];
        uint session, needed, reasons;
        if (RmStartSession(out session, 0, new StringBuilder(33)) != 0) throw new InUse();
        try
        {
            if (RmRegisterResources(session, (uint)paths.Length, paths, 0, IntPtr.Zero,
                0, IntPtr.Zero) != 0) throw new InUse();
            var owners = new Owner[16];
            uint count = (uint)owners.Length;
            if (RmGetList(session, out needed, ref count, owners, out reasons) != 0)
                throw new InUse();
            return owners.Take((int)count).ToArray();
        }
        finally { RmEndSession(session); }
    }

    [DllImport("iphlpapi.dll")]
    static extern int GetExtendedTcpTable([Out] byte[] table, ref int size, bool sort,
        int family, int kind, int reserved);

    // Check both the listener and the server end of the *same* established socket.
    // A new CLI process could be redirected by ADB_SERVER_SOCKET or race a port rebind.
    static bool OwnsAdbSocket(uint pid, int peerPort = 0)
    {
        const int IPv4 = 2, OwnerPidAll = 5, MoreSpace = 122;
        const uint Listen = 2, Established = 5, Loopback = 0x0100007f;
        int size = 0;
        byte[] table = null;
        for (int attempt = 0; attempt < 4; ++attempt)
        {
            int status = GetExtendedTcpTable(table, ref size, false, IPv4, OwnerPidAll, 0);
            if (status == MoreSpace) { table = new byte[size]; continue; }
            if (status != 0) return false;
            using (var rows = new BinaryReader(new MemoryStream(table)))
            {
                // MIB_TCPROW_OWNER_PID stores each network-order port in a DWORD.
                uint count = rows.ReadUInt32();
                for (uint i = 0; i < count; ++i)
                {
                    uint state = rows.ReadUInt32(), local = rows.ReadUInt32();
                    int port = (ushort)IPAddress.NetworkToHostOrder((short)rows.ReadUInt32());
                    uint remote = rows.ReadUInt32();
                    int peer = (ushort)IPAddress.NetworkToHostOrder((short)rows.ReadUInt32());
                    if (rows.ReadUInt32() == pid && local == Loopback && port == AdbPort &&
                        (peerPort == 0 ? state == Listen :
                            state == Established && remote == Loopback && peer == peerPort))
                        return true;
                }
            }
            return false;
        }
        return false;
    }

    static bool StopBundledAdb(string path, Owner owner)
    {
        try
        {
            string expected;
            if (!Exists(path) || !Manifest().TryGetValue(Adb, out expected) ||
                FileHash(path) != expected) return false;
            using (var server = Process.GetProcessById((int)owner.Pid))
            {
                long start = ((long)owner.Started.dwHighDateTime << 32) |
                    (uint)owner.Started.dwLowDateTime;
                // Retain a handle to this exact process through HasExited and WaitForExit.
                if (server.Handle == IntPtr.Zero || server.StartTime.ToFileTimeUtc() != start ||
                    !String.Equals(server.MainModule.FileName, path, StringComparison.OrdinalIgnoreCase) ||
                    !OwnsAdbSocket(owner.Pid)) return false;
                using (var socket = new TcpClient(AddressFamily.InterNetwork))
                {
                    var pending = socket.BeginConnect(IPAddress.Loopback, AdbPort, null, null);
                    using (var ready = pending.AsyncWaitHandle)
                    {
                        if (!ready.WaitOne(1500)) return false;
                        socket.EndConnect(pending);
                    }
                    int peer = ((IPEndPoint)socket.Client.LocalEndPoint).Port;
                    if (!OwnsAdbSocket(owner.Pid, peer) || server.HasExited) return false;
                    socket.SendTimeout = 1500;
                    // adb kill-server's length-prefixed request. No subprocess or force kill.
                    byte[] request = Encoding.ASCII.GetBytes("0009host:kill");
                    socket.GetStream().Write(request, 0, request.Length);
                    return server.WaitForExit(5000);
                }
            }
        }
        catch (Exception) { return false; } // Cannot prove ownership or complete a clean stop.
    }

    static void Preflight(string root)
    {
        if (!Exists(root)) return;
        var paths = InstalledFiles(root).ToArray();
        // A mapped executable or DLL may no longer have an ordinary open handle.
        var images = paths.Where(p => Regex.IsMatch(p, @"\.(exe|dll|pyd)$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)).ToArray();
        var owners = ImageOwners(images);
        string adb = Path.Combine(Home, Adb.Replace('/', '\\'));
        if (owners.Length != 0 && root == Home && images.Contains(adb, StringComparer.OrdinalIgnoreCase))
        {
            var holders = ImageOwners(new[] { adb });
            if (holders.Length != 0)
            {
                // Do not disconnect a running desktop, MCP client or other lock holder.
                if (owners.Length != 1 || holders.Length != 1 || owners[0].Pid != holders[0].Pid ||
                    !StopBundledAdb(adb, holders[0])) throw new InUse(adb, owners);
                owners = ImageOwners(images);
                if (owners.Length != 0) throw new InUse(adb, owners);
            }
        }
        if (owners.Length != 0) throw new InUse(InUse.Describe(owners));
        foreach (var path in paths)
        {
            try { CheckUnlocked(path); }
            catch (InUse) when (String.Equals(path, adb, StringComparison.OrdinalIgnoreCase))
            { throw new InUse(adb, owners); }
        }
    }

    static void CheckUnlocked(string path)
    {
        try { using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.None)) {} }
        catch (IOException) { throw new InUse(); }
        catch (UnauthorizedAccessException) { throw new InUse(); }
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
        // Keep reads/writes excluded through deletion. If a late opener wins the
        // race after preflight, acquiring the whole set fails before the first delete.
        var originals = new List<FileStream>();
        try
        {
            foreach (var pair in files)
            {
                var file = Path.Combine(root, pair.Key.Replace('/', '\\'));
                if (Exists(file) && (File.GetAttributes(file) & FileAttributes.ReadOnly) == 0)
                {
                    var input = File.Open(file, FileMode.Open, FileAccess.Read, FileShare.Delete);
                    originals.Add(input);
                    if (Hash(input) != pair.Value)
                    {
                        originals.RemoveAt(originals.Count - 1);
                        input.Dispose();
                    }
                }
                for (var dir = Path.GetDirectoryName(file); dir != root; dir = Path.GetDirectoryName(dir))
                    folders.Add(dir);
            }
            foreach (var input in originals) File.Delete(input.Name);
        }
        finally { foreach (var input in originals) input.Dispose(); }
        foreach (var dir in folders.OrderByDescending(d => d.Length))
            if (Exists(dir) && !Directory.EnumerateFileSystemEntries(dir).Any()) Directory.Delete(dir);
    }

    static Dictionary<string,string> Extract(string dest, bool install)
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
            return files;
        }
        catch
        {
            RemoveOriginals(stage, files);
            if (!Directory.EnumerateFileSystemEntries(stage).Any()) Directory.Delete(stage);
            throw;
        }
    }

    static string Previous(string id)
    {
        return Home + ".previous-" + Guid.ParseExact(id, "N").ToString("N");
    }

    // The only interruption that could leave the old shortcut without a target
    // is between the two same-volume renames. Never follow a registry path.
    static string InstalledVersion()
    {
        using (var old = Registry.CurrentUser.OpenSubKey(Key))
        {
            if (old == null) return null;
            if (!String.Equals(old.GetValue("InstallLocation") as string, Home,
                StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException();
            var id = old.GetValue("PendingUpgrade") as string;
            if (id != null && !Exists(Home))
            {
                string previous = Previous(id);
                Preflight(previous);
                Directory.Move(previous, Home);
            }
            return old.GetValue("DisplayVersion") as string ?? "";
        }
    }

    static void Register(Action<string, object> set, string app, string shortcutHash)
    {
        set("DisplayName", "NaiWa Phone");
        set("DisplayIcon", app);
        set("InstallLocation", Home);
        if (shortcutHash != null) set("ShortcutHash", shortcutHash);
        set("NoModify", 1);
        set("NoRepair", 1);
        set("UninstallString", "\"" + Path.Combine(Home, Removal) + "\"");
        set("DisplayVersion", "0.5.0");
    }

    static void VerifyStage(string stage, Dictionary<string,string> payload)
    {
        if (!Exists(stage)) throw new InvalidDataException();
        int count = 0;
        foreach (var file in InstalledFiles(stage))
        {
            string name = file.Substring(stage.Length + 1).Replace('\\', '/');
            string expected;
            if (!payload.TryGetValue(name, out expected) || FileHash(file) != expected)
                throw new InvalidDataException();
            ++count;
        }
        if (count != payload.Count) throw new InvalidDataException();
    }

    static void CheckSwap(string stage, string backup, bool existing, Dictionary<string,string> payload)
    {
        if (existing != Exists(Home) || Exists(backup)) throw new IOException();
        Preflight(Home);
        VerifyStage(stage, payload);
    }

    static void BackupInstall(string stage, string backup, Dictionary<string,string> payload)
    {
        // A just-closed image can briefly prevent renaming the parent directory.
        // Retry only this first rename, before either installation has been moved.
        for (int attempt = 0; ; ++attempt)
        {
            try
            {
                Directory.Move(Home, backup);
                return;
            }
            catch (Exception error) when ((error is IOException || error is UnauthorizedAccessException) &&
                (error.HResult == unchecked((int)0x80070005) ||  // ERROR_ACCESS_DENIED
                 error.HResult == unchecked((int)0x80070020) ||  // ERROR_SHARING_VIOLATION
                 error.HResult == unchecked((int)0x80070021)))   // ERROR_LOCK_VIOLATION
            {
                if (attempt == 3)
                    throw new InUse("\n旧安装目录仍被占用或没有移动权限（Windows 错误 " +
                        (error.HResult & 0xffff) + "）。原目录已保留，请关闭占用程序并检查目录权限后重试。\n" + Home);
                Thread.Sleep(100 << attempt);
            }
            CheckSwap(stage, backup, true, payload);
        }
    }

    static void Install()
    {
        string version = InstalledVersion();
        bool existing = Exists(Home);
        string id = Guid.NewGuid().ToString("N");
        string backup = Previous(id);
        string stage = Home + ".new-" + id;
        string app = Path.Combine(Home, App);
        string temp = Path.Combine(Path.GetDirectoryName(Link), id + ".lnk");
        bool createLink = !Exists(Link);
        if (Self.StartsWith(Home + "\\", StringComparison.OrdinalIgnoreCase))
            throw new InUse();
        if (existing)
        {
            string label = String.IsNullOrEmpty(version) ? "" : " " + version;
            if (!Ask("Upgrade or repair NaiWa Phone" + label + "? The previous folder and all edits will remain at\n" + backup,
                     "升级或修复 NaiWa Phone" + label + "？旧目录和修改过的文件将完整保留在\n" + backup)) return;
        }
        else if (!Ask("Install NaiWa Phone for this account and add it to Start?\n\n" + Home,
                      "为当前用户安装 NaiWa Phone 并添加到开始菜单？\n\n" + Home)) return;

        Preflight(Home);
        var payload = Extract(stage, true);
        var undo = new Stack<Action<RegistryKey>>();
        string checksum = null;
        bool moved = false, activated = false, linked = false, registered = false;
        try
        {
            if (createLink)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(Link));
                if (Exists(temp)) throw new IOException();
                dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
                dynamic shortcut = shell.CreateShortcut(temp);
                shortcut.TargetPath = app;
                shortcut.WorkingDirectory = Home;
                shortcut.Save();
                checksum = FileHash(temp);
            }
            // Staging can take seconds. A client may have connected in the meantime.
            CheckSwap(stage, backup, existing, payload);
            using (var key = Registry.CurrentUser.CreateSubKey(Key))
            {
                registered = true;
                // Preserve raw values and registry types. Roll back only names we wrote.
                Action<string, object> set = (name, value) =>
                {
                    var before = key.GetValue(name, null, RegistryValueOptions.DoNotExpandEnvironmentNames);
                    var kind = before == null ? RegistryValueKind.None : key.GetValueKind(name);
                    key.SetValue(name, value);
                    if (before == null) undo.Push(k => k.DeleteValue(name, false));
                    else undo.Push(k => k.SetValue(name, before, kind));
                };
                if (existing)
                {
                    set("InstallLocation", Home);
                    set("PendingUpgrade", id);
                    key.Flush();
                    BackupInstall(stage, backup, payload);
                    moved = true;
                }
                Directory.Move(stage, Home);
                activated = true;
                if (createLink)
                {
                    File.Move(temp, Link);
                    linked = true;
                }
                Register(set, app, checksum);
                key.DeleteValue("PendingUpgrade", false);
            }
        }
        catch
        {
            if (activated) Directory.Move(Home, stage);
            if (moved) Directory.Move(backup, Home);
            if (linked && Exists(Link) && FileHash(Link) == checksum) File.Delete(Link);
            if (registered)
            {
                bool empty;
                using (var key = Registry.CurrentUser.OpenSubKey(Key, true))
                {
                    foreach (var restore in undo) restore(key);
                    empty = key.ValueCount == 0 && key.SubKeyCount == 0;
                }
                if (version == null && empty) Registry.CurrentUser.DeleteSubKey(Key, false);
            }
            throw;
        }
        finally
        {
            if (checksum != null && Exists(temp) && FileHash(temp) == checksum) File.Delete(temp);
            if (Exists(stage))
            {
                RemoveOriginals(stage, payload);
                if (!Directory.EnumerateFileSystemEntries(stage).Any()) Directory.Delete(stage);
            }
        }
        if (Ask("Installation complete. Open NaiWa Phone?", "安装成功。现在打开 NaiWa Phone？"))
            Process.Start(new ProcessStartInfo(app) { WorkingDirectory = Home, UseShellExecute = false });
    }

    static void Uninstall()
    {
        if (!Exists(Self) || !Ask("Quit from the tray and disconnect MCP clients, then choose Yes to uninstall. Changed files stay in place.",
            Busy + "\n选择“是”卸载，已修改的文件会保留。")) return;
        Preflight(Home);
        bool registered = false, removeLink = false;
        using (var key = Registry.CurrentUser.OpenSubKey(Key))
        {
            if (key != null && (string)key.GetValue("InstallLocation") == Home)
            {
                registered = true;
                if (Exists(Link))
                {
                    CheckUnlocked(Link);
                    removeLink = FileHash(Link) == (string)key.GetValue("ShortcutHash");
                }
            }
        }
        // A running image cannot delete itself. Move only this small stub to user temp.
        var tmp = Path.Combine(Path.GetTempPath(), "NaiWa-" + Guid.NewGuid() + ".tmp");
        if (Exists(tmp)) throw new IOException();
        File.Move(Self, tmp);
        try { RemoveOriginals(Home, Manifest()); }
        catch
        {
            File.Move(tmp, Self);
            throw;
        }
        if (removeLink) File.Delete(Link);
        if (registered) Registry.CurrentUser.DeleteSubKey(Key);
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
            else using (var mutex = new Mutex(false, @"Local\NaiWaPhone-Setup-" +
                Hash(new MemoryStream(Encoding.UTF8.GetBytes(Home)))))
            {
                try { if (!mutex.WaitOne(0)) throw new InUse(); }
                catch (AbandonedMutexException) {}
                try
                {
                    if (String.Equals(Self, Path.Combine(Home, Removal), StringComparison.OrdinalIgnoreCase))
                        Uninstall();
                    else Install();
                }
                finally { mutex.ReleaseMutex(); }
            }
            return 0;
        }
        catch (Exception error)
        {
            if (args.Length == 0)
                MessageBox.Show(error is InUse ? error.Message : Text(
                    "Could not finish. Quit from the tray, disconnect MCP clients and verify the setup checksum before retrying.",
                    "未能完成。请校验安装包摘要和目录权限。" + Busy), Title);
            return 1;
        }
    }
}
