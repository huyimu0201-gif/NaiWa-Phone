# SPDX-License-Identifier: Apache-2.0
"""Exercise the compiled setup with a disposable install root, shortcut and HKCU key."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import uuid
import zipfile
from contextlib import contextmanager, nullcontext
from pathlib import Path

import pytest

from tools import windows_release

if sys.platform == "win32":
    import winreg

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows installer")
ROOT = Path(__file__).resolve().parents[1]
APP = "naiwa-phone-desktop.exe"
PAYLOAD = {APP: b"desktop 0.5", "runtime/last.dll": b"library 0.5", "notes.txt": b"notes"}
PREFIX = "Software\\NaiWaSetupTest-"
ADB = "usb/adb.exe"
SERVER = "usb/adb-fixture.exe"


def test_release_setup_rebuild_is_independent_of_powershell_path_order(tmp_path, monkeypatch):
    paths = os.environ["PATH"].split(os.pathsep)
    hosts = [p for p in paths if (Path(p) / "pwsh.exe").is_file()]
    payload = windows_release.zip_bytes(PAYLOAD)
    builds = []
    for i, order in enumerate((hosts, hosts[::-1])):
        monkeypatch.setenv("PATH", os.pathsep.join(order + paths))
        folder = tmp_path / str(i)
        folder.mkdir()
        archive = folder / windows_release.PORTABLE
        archive.write_bytes(payload)
        output = folder / windows_release.SETUP
        windows_release.installer(archive, output)
        builds.append(output.read_bytes())
    assert builds[0].endswith(payload)
    assert builds[0] == builds[1]


def compile_setup(root: Path, archive: Path, *, server_fixture=False) -> Path:
    # Only change the test copy. A shipping setup has no test switches or path overrides.
    tools = root / "tools"
    tools.mkdir()
    icons = root / "desktop/src-tauri/icons"
    icons.mkdir(parents=True)
    shutil.copyfile(ROOT / "desktop/src-tauri/icons/icon.ico", icons / "icon.ico")
    shutil.copyfile(ROOT / "tools/build_setup.ps1", tools / "build_setup.ps1")
    source = (ROOT / "tools/setup.cs").read_text(encoding="utf-8")
    if server_fixture:
        # The offline suite never starts an executable named adb.exe.
        source = source.replace(f'"{ADB}"', f'"{SERVER}"')
    source = (
        source.replace(
            r'const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\NaiWaPhone";',
            r"""static readonly string Key = @"Software\NaiWaSetupTest-" +
            Guid.ParseExact(Environment.GetEnvironmentVariable("SETUP_RUN"), "N").ToString("N");""",
        )
        .replace(
            "Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData)",
            'Path.Combine(Environment.CurrentDirectory, "Local")',
        )
        .replace(
            "Environment.GetFolderPath(Environment.SpecialFolder.Programs)",
            'Path.Combine(Environment.CurrentDirectory, "Start")',
        )
        .replace(
            "const int AdbPort = 5037;",
            'static int AdbPort => int.Parse(Environment.GetEnvironmentVariable("TEST_ADB_PORT"));',
        )
    )
    start = source.index("    static bool Ask(")
    end = source.index("    static string Hash(")
    source = (
        source[:start]
        + """
    static FileStream retryLock;
    static bool Ask(string en, string zh) { return !en.StartsWith("Installation complete"); }
    static void Alert(string message, string title) { File.WriteAllText("message.txt", message); }
    """
        + source[end:]
        .replace("MessageBox.Show(", "Alert(")
        .replace("Alert(error is InUse ?", 'Alert(error.ToString() + "\\n" + (error is InUse ?')
        .replace("+ Busy), Title);", "+ Busy)), Title);")
    )
    injections = {
        "Directory.Move(stage, Home);": 'if (File.Exists("interrupt")) Environment.Exit(17);\n{}',
        "Directory.Move(Home, backup);": """
           if (File.Exists("rename-test")) {{
               File.AppendAllText("renames", "x");
               string mode = File.ReadAllText("rename-test");
               if (attempt == 0 && mode != "locked") {{
                   int code;
                   if (!Int32.TryParse(mode, out code)) code = 5;
                   if (mode == "alter") File.WriteAllText(Path.Combine(stage, App), "altered");
                   if (mode == "collision") File.WriteAllText(backup, "do not replace");
                   if (mode == "late-lock") retryLock = File.OpenRead(Path.Combine(Home, "notes.txt"));
                   throw new IOException("injected rename", unchecked((int)0x80070000) | code);
               }}
           }}
           {}""",
        "Register(set, app, checksum);": '{}\nif (File.Exists("fail")) throw new IOException("injected");',
        "VerifyStage(stage, payload);": """
           if (File.Exists("alter")) File.WriteAllText(Path.Combine(stage, App), "altered");
           if (File.Exists("extra")) File.WriteAllText(Path.Combine(stage, "extra.dll"), "extra");
           {}""",
    }
    for anchor, replacement in injections.items():
        assert source.count(anchor) == 1, f"Missing or ambiguous setup injection site: {anchor}"
        source = source.replace(anchor, replacement.format(anchor))
    assert not any(
        s in source
        for s in ("CurrentVersion", "GetFolderPath", "MessageBox.Show", "Registry.LocalMachine")
    )
    assert PREFIX in source and "SETUP_RUN" in source and "5037" not in source
    (tools / "setup.cs").write_text(source, encoding="utf-8")
    setup = root / "Setup.exe"
    subprocess.run(
        [
            "pwsh.exe",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            tools / "build_setup.ps1",
            "-Archive",
            archive,
            "-Output",
            setup,
        ],
        check=True,
        timeout=120,
    )
    return setup


def fake_adb(root: Path) -> Path:
    # A real mapped image and TCP owner. No platform-tools, USB access or fixed port.
    source = root / "fixture.cs"
    source.write_text(
        """
        using System;
        using System.IO;
        using System.Net;
        using System.Net.Sockets;
        using System.Text;
        using System.Threading;
        class Fixture {
            static void Main(string[] args) {
                var listener = new TcpListener(IPAddress.Loopback, 0);
                listener.Start();
                Console.WriteLine(((IPEndPoint)listener.LocalEndpoint).Port);
                new Thread(() => {
                    using (var client = listener.AcceptTcpClient())
                    using (var stream = client.GetStream()) {
                        var data = new BinaryReader(stream).ReadBytes(13);
                        File.WriteAllBytes(args[0], data);
                        if (Encoding.ASCII.GetString(data) == "0009host:kill" && args.Length == 1)
                            Environment.Exit(0);
                    }
                }) { IsBackground = true }.Start();
                Console.ReadLine();
            }
        }
        """,
        encoding="utf-8",
    )
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    target = root / Path(SERVER).name
    subprocess.run([compiler, "/nologo", f"/out:{target}", source], check=True, timeout=60)
    return target


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    root = tmp_path_factory.mktemp("builder")
    archive = root / "payload.zip"
    with zipfile.ZipFile(archive, "w") as package:
        for name, content in PAYLOAD.items():
            package.writestr(name, content)
        package.writestr(ADB, b"mock adb")
    return compile_setup(root, archive)


@pytest.fixture(scope="module")
def server_setup(tmp_path_factory):
    root = tmp_path_factory.mktemp("server-builder")
    archive = root / "payload.zip"
    with zipfile.ZipFile(archive, "w") as package:
        for name, content in PAYLOAD.items():
            package.writestr(name, content)
        package.write(fake_adb(root), SERVER)
    return compile_setup(root, archive, server_fixture=True)


def snapshot(path: Path):
    return {
        file.relative_to(path).as_posix(): hashlib.sha256(file.read_bytes()).digest()
        for file in path.rglob("*")
        if file.is_file()
    }


class Sandbox:
    def __init__(self, root: Path, setup: Path):
        self.setup, self.root = setup, root
        self.run_id = uuid.uuid4().hex
        self.key = PREFIX + self.run_id
        self.home = root / "Local/Programs/NaiWa Phone"
        self.link = root / "Start/NaiWa Phone.lnk"
        self.message = root / "message.txt"
        self.env = dict(os.environ, SETUP_RUN=self.run_id, TEMP=str(root), TMP=str(root))

    def run(self, expected=0, exe=None):
        self.message.unlink(missing_ok=True)
        result = subprocess.run([exe or self.setup], cwd=self.root, env=self.env, timeout=90)
        detail = self.message.read_text(encoding="utf-8-sig") if self.message.exists() else ""
        assert result.returncode == expected, detail

    def version(self):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.key) as key:
            return winreg.QueryValueEx(key, "DisplayVersion")[0]

    def registration(self):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.key) as key:
            return sorted(winreg.EnumValue(key, i) for i in range(winreg.QueryInfoKey(key)[1]))

    def install_old(self):
        self.run()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.key, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, "0.4.0")
        (self.home / APP).write_bytes(b"desktop 0.4")
        (self.home / "notes.txt").write_bytes(b"user changes")
        (self.home / "extra.txt").write_bytes(b"user additions")


@pytest.fixture
def box(tmp_path, setup):
    yield from sandbox(tmp_path, setup)


@pytest.fixture
def server_box(tmp_path, server_setup):
    yield from sandbox(tmp_path, server_setup)


def sandbox(tmp_path, setup):
    box = Sandbox(tmp_path, setup)
    identity = [tmp_path / "Local/NaiWaPhone/Companion", tmp_path / "Local/NaiWa-Companion-Lab"]
    for folder in identity:
        folder.mkdir(parents=True)
        (folder / "identity.txt").write_bytes(os.urandom(32))
    before = [snapshot(folder) for folder in identity]
    try:
        yield box
    finally:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, box.key)
        except FileNotFoundError:
            pass
        assert before == [snapshot(folder) for folder in identity]


def test_upgrade_repair_and_uninstall_preserve_changes(box):
    box.install_old()
    old, link = snapshot(box.home), box.link.read_bytes()
    box.run()
    assert box.version() == "0.6.0" and box.link.read_bytes() == link
    assert [snapshot(p) for p in box.home.parent.glob("*.previous-*")] == [old]
    for name, data in PAYLOAD.items():
        assert (box.home / name).read_bytes() == data
    (box.home / APP).unlink()
    box.run()
    assert (box.home / APP).read_bytes() == PAYLOAD[APP]
    (box.home / "notes.txt").write_bytes(b"custom")
    box.run(exe=box.home / "Uninstall.exe")
    assert not box.link.exists()
    assert snapshot(box.home) == {"notes.txt": hashlib.sha256(b"custom").digest()}
    box.run()  # A previous uninstall left a user-owned file in the destination.
    assert (box.home / APP).read_bytes() == PAYLOAD[APP]


@pytest.mark.parametrize("uninstall", [False, True])
def test_locked_dll_touches_nothing(box, uninstall):
    box.install_old()
    old, link = snapshot(box.home.parent), box.link.read_bytes()
    with (box.home / "runtime/last.dll").open("rb"):
        box.run(1, box.home / "Uninstall.exe" if uninstall else box.setup)
    message = box.message.read_text(encoding="utf-8-sig")
    assert "系统托盘退出" in message and "断开" in message and "MCP" in message
    assert box.version() == "0.4.0" and box.link.read_bytes() == link
    assert snapshot(box.home.parent) == old
    box.run()


def test_running_interpreter_blocked_without_terminating_it(box):
    box.install_old()
    # A harmless, mapped PE with an open stdin models an external stdio process.
    holder = box.home / "runtime/python.exe"
    shutil.copyfile(os.environ["ComSpec"], holder)
    old = snapshot(box.home.parent)
    with subprocess.Popen(
        [holder, "/d", "/q", "/k"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        cwd=box.root,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as proc:
        try:
            box.run(1)
            assert proc.poll() is None
            assert "MCP" in box.message.read_text(encoding="utf-8-sig")
            assert old == snapshot(box.home.parent)
        finally:
            proc.communicate(b"exit\r\n", timeout=10)
    box.run()


@contextmanager
def adb_server(path, log, *, refuse=False):
    with subprocess.Popen(
        [path, log, *(["refuse"] if refuse else [])],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        cwd=log.parent,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as proc:
        try:
            port = int(proc.stdout.readline())
            assert port > 1024 and port != 5037
            yield proc, str(port)
        finally:
            proc.communicate(timeout=10)  # Close only this fixture's stdin.


def test_stops_only_verified_bundled_adb_before_upgrade(server_box):
    box = server_box
    box.install_old()
    old = snapshot(box.home)
    mine, other = box.root / "bundled.log", box.root / "unrelated.log"
    with (
        adb_server(box.home / SERVER, mine) as (server, port),
        adb_server(box.setup.parent / Path(SERVER).name, other) as (external, redirect),
    ):
        box.env.update(
            TEST_ADB_PORT=port,
            ADB_SERVER_SOCKET=f"tcp:127.0.0.1:{redirect}",
            ANDROID_ADB_SERVER_PORT=redirect,
        )
        box.run()
        assert server.poll() == 0 and mine.read_bytes() == b"0009host:kill"
        assert external.poll() is None and not other.exists()
    assert box.version() == "0.6.0"
    assert [snapshot(p) for p in box.home.parent.glob("*.previous-*")] == [old]


@pytest.mark.parametrize("case", ["foreign_port", "changed_image", "active_client", "refused"])
def test_adb_shutdown_uncertain_leaves_everything_intact(server_box, case):
    box = server_box
    box.install_old()
    if case == "changed_image":
        with (box.home / SERVER).open("ab") as binary:
            binary.write(b"changed")
    old = snapshot(box.home.parent), box.link.read_bytes(), box.registration()
    mine, other = box.root / "bundled.log", box.root / "unrelated.log"
    with (
        adb_server(box.home / SERVER, mine, refuse=case == "refused") as (server, port),
        adb_server(box.setup.parent / Path(SERVER).name, other) as (external, redirect),
        (box.home / "runtime/last.dll").open("rb") if case == "active_client" else nullcontext(),
    ):
        box.env["TEST_ADB_PORT"] = redirect if case == "foreign_port" else port
        box.run(1)
        assert server.poll() is None and external.poll() is None and not other.exists()
        if case == "refused":
            assert mine.read_bytes() == b"0009host:kill"
        else:
            assert not mine.exists()
        message = box.message.read_text(encoding="utf-8-sig")
        assert str(box.home / SERVER) in message and f"PID {server.pid}" in message
        assert "重启 Windows" in message and "重试" in message
    assert (snapshot(box.home.parent), box.link.read_bytes(), box.registration()) == old
    box.run()


@pytest.mark.parametrize("uninstall", [False, True])
def test_adb_file_lock_without_server_is_actionable_and_atomic(box, uninstall):
    box.install_old()
    old = snapshot(box.home.parent), box.link.read_bytes(), box.registration()
    with (box.home / ADB).open("rb"):
        box.run(1, box.home / "Uninstall.exe" if uninstall else box.setup)
    message = box.message.read_text(encoding="utf-8-sig")
    assert str(box.home / ADB) in message and "重启 Windows" in message
    assert (snapshot(box.home.parent), box.link.read_bytes(), box.registration()) == old


@pytest.mark.parametrize("code", [5, 32, 33])
def test_transient_old_directory_rename_is_retried(box, code):
    box.install_old()
    old = snapshot(box.home)
    (box.root / "rename-test").write_text(str(code), encoding="ascii")
    box.run()
    assert (box.root / "renames").read_bytes() == b"xx"
    assert box.version() == "0.6.0"
    assert [snapshot(p) for p in box.home.parent.glob("*.previous-*")] == [old]


@pytest.mark.parametrize("case", ["183", "alter", "collision", "late-lock"])
def test_old_directory_rename_stops_on_unrelated_error_or_state_change(box, case):
    box.install_old()
    old = snapshot(box.home), box.link.read_bytes(), box.registration()
    (box.root / "rename-test").write_text(case, encoding="ascii")
    box.run(1)
    assert (box.root / "renames").read_bytes() == b"x"
    assert (snapshot(box.home), box.link.read_bytes(), box.registration()) == old
    if case == "collision":
        assert [p.read_bytes() for p in box.home.parent.glob("*.previous-*")] == [b"do not replace"]


def test_old_directory_rename_budget_exhausted_with_real_windows_lock(box):
    import ctypes
    from ctypes import wintypes

    box.install_old()
    old = snapshot(box.home.parent), box.link.read_bytes(), box.registration()
    (box.root / "rename-test").write_text("locked", encoding="ascii")
    # Hold the directory itself without FILE_SHARE_DELETE. No file is open, so
    # Restart Manager and the individual file checks can legitimately pass.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    handle = kernel.CreateFileW(str(box.home), 1, 3, None, 3, 0x02000000, None)
    assert handle != wintypes.HANDLE(-1).value, ctypes.get_last_error()
    try:
        box.run(1)
    finally:
        assert kernel.CloseHandle(wintypes.HANDLE(handle))
    assert (box.root / "renames").read_bytes() == b"xxxx"
    message = box.message.read_text(encoding="utf-8-sig")
    assert "原目录已保留" in message and "重试" in message and str(box.home) in message
    assert (snapshot(box.home.parent), box.link.read_bytes(), box.registration()) == old
    box.run()


def test_corruption_and_failed_registration_leave_previous_installation(box):
    box.install_old()
    old, link = snapshot(box.home.parent), box.link.read_bytes()
    damaged = box.root / "Damaged.exe"
    content = bytearray(box.setup.read_bytes())
    content[-1] ^= 1
    damaged.write_bytes(content)
    box.run(1, damaged)
    assert snapshot(box.home.parent) == old
    assert box.link.read_bytes() == link
    box.link.unlink()  # Force creation of a new shortcut and a different registered hash.
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, box.key, 0, winreg.KEY_WRITE) as key:
        winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_EXPAND_SZ, r"%TEMP%\custom.ico")
        winreg.SetValueEx(key, "ShortcutHash", 0, winreg.REG_SZ, "previous")
        winreg.SetValueEx(key, "Custom", 0, winreg.REG_BINARY, b"test")
        winreg.DeleteValue(key, "NoRepair")
    registration = box.registration()
    (box.root / "fail").touch()
    box.run(1)
    assert "injected" in box.message.read_text(encoding="utf-8-sig")
    assert snapshot(box.home.parent) == old and box.version() == "0.4.0"
    assert not box.link.exists() and box.registration() == registration


@pytest.mark.parametrize("change", ["alter", "extra"])
def test_final_stage_recheck_rejects_changed_or_extra_files(box, change):
    box.install_old()
    old = snapshot(box.home), box.registration(), box.link.read_bytes()
    (box.root / change).touch()
    box.run(1)
    assert "VerifyStage" in box.message.read_text(encoding="utf-8-sig")
    assert (snapshot(box.home), box.registration(), box.link.read_bytes()) == old


def test_retry_after_interrupt_between_renames(box):
    box.install_old()
    old = snapshot(box.home)
    interrupt = box.root / "interrupt"
    interrupt.touch()
    box.run(17)
    assert not box.home.exists()
    interrupt.unlink()
    (box.root / "fail").touch()
    box.run(1)
    assert snapshot(box.home) == old and box.version() == "0.4.0"
    (box.root / "fail").unlink()
    box.run()
    assert box.version() == "0.6.0"
