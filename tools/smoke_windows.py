# SPDX-License-Identifier: Apache-2.0
"""Cold-start both local Windows builds. No installation, device discovery or UI input."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes as w
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

import psutil

if __package__:
    from .probe_release_window import function, main_window, quit_isolated, still_owned
else:
    from probe_release_window import function, main_window, quit_isolated, still_owned

PORTABLE = "NaiWa-Phone-0.5.0-windows-x64.zip"
INSTALLER = "NaiWa-Phone-0.5.0-setup.exe"
SUMS = "SHA256SUMS.txt"
HOST = "naiwa-phone-desktop.exe"
PYTHON = "runtime/python.exe"
ADB = "usb/adb.exe"
SERVER = "usb/scrcpy-server-v5.2"
SERVER_SHA256 = "24c077cb675b72adfa759e9d46a561585201a999fba172e196de85c71aae7e56"
REQUIRED = {
    HOST,
    PYTHON,
    ADB,
    SERVER,
    "CONTENTS.sha256",
    "usb/AdbWinApi.dll",
    "usb/AdbWinUsbApi.dll",
    "app/run.py",
    "app/pyproject.toml",
    "app/naiwa/cli.py",
}


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def check_file(path: Path, *, directory: bool = False) -> None:
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not expected(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError("Unexpected file type or link in release")


def verify_sums(folder: Path) -> None:
    check_file(folder, directory=True)
    for item in folder.iterdir():
        check_file(item)
    entries = {}
    for line in (folder / SUMS).read_text("ascii").splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})  ([A-Za-z0-9][A-Za-z0-9_.+-]*)", line)
        if not match or match[2] in entries:
            raise ValueError("Invalid or duplicate checksum line")
        entries[match[2]] = match[1].lower()
    names = {item.name for item in folder.iterdir()} - {SUMS}
    if not {PORTABLE, INSTALLER} <= names or entries.keys() != names:
        raise ValueError("Incomplete release checksums")
    if any(digest(folder / name) != checksum for name, checksum in entries.items()):
        raise ValueError("Release checksum mismatch")


def safe_part(part: str) -> bool:
    # Reject aliases, streams, reserved devices and traversal before creating any file.
    return bool(
        part
        and not part.endswith((" ", "."))
        and not re.search(r'[<>:"\\|?*\x00-\x1f]', part)
        and not re.fullmatch(
            r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]",
            part.partition(".")[0].rstrip(),
            re.I,
        )
    )


def extract_zip(source: Path, target: Path) -> None:
    with ZipFile(source) as archive:
        items = archive.infolist()
        if archive.comment or len(items) > 15000 or sum(i.file_size for i in items) > 512 << 20:
            raise ValueError("Unexpected portable archive size or comment")
        seen = set()
        for item in items:
            mode = stat.S_IFMT(item.external_attr >> 16)
            if (
                item.orig_filename != item.filename
                or not all(map(safe_part, item.filename.split("/")))
                or item.filename.casefold() in seen
                or item.flag_bits & 1
                or item.comment
                or item.compress_type not in (ZIP_DEFLATED, ZIP_STORED)
                or mode not in (0, stat.S_IFREG)
                or item.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise ValueError("Unsafe or duplicate portable archive member")
            seen.add(item.filename.casefold())
        if not {name.casefold() for name in REQUIRED} <= seen:
            raise ValueError("Portable archive lacks required application files")
        target.mkdir()
        for item in items:
            path = target / item.filename
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst)


def inventory(root: Path) -> dict[str, str]:
    check_file(root, directory=True)
    records = {}
    for folder, directories, files in os.walk(root, onerror=raise_error):
        for name in directories:
            check_file(Path(folder) / name, directory=True)
        for name in files:
            path = Path(folder) / name
            check_file(path)
            records[path.relative_to(root).as_posix()] = digest(path)
    manifest = "".join(
        f"{sha}  {name}\n" for name, sha in sorted(records.items()) if name != "CONTENTS.sha256"
    )
    if (root / "CONTENTS.sha256").read_bytes() != manifest.encode():
        raise ValueError("Installed file set or content digest differs from CONTENTS.sha256")
    return records


def raise_error(exc: OSError) -> None:
    raise exc


def isolated(home: Path) -> dict[str, str]:
    # Inherit only OS locations needed by WebView2 and the installer. No credentials,
    # launcher overrides, existing profiles, debug settings, ADB keys or development PATH.
    system = Path(os.environ["SystemRoot"])
    keep = (
        "SystemRoot",
        "WINDIR",
        "SystemDrive",
        "ComSpec",
        "ProgramFiles",
        "ProgramFiles(x86)",
        "ProgramW6432",
        "ProgramData",
        "CommonProgramFiles",
        "CommonProgramFiles(x86)",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
    )
    env = {key: os.environ[key] for key in keep if key in os.environ}
    local, roaming, temp = home / "Local", home / "Roaming", home / "Temp"
    for path in (local, roaming, temp):
        path.mkdir(parents=True)
    env.update(
        PATH=os.pathsep.join([str(system / "System32"), str(system)]),
        PATHEXT=".COM;.EXE;.BAT;.CMD",
        USERPROFILE=str(home),
        HOME=str(home),
        HOMEDRIVE=home.drive,
        HOMEPATH=str(home)[2:],
        LOCALAPPDATA=str(local),
        APPDATA=str(roaming),
        TEMP=str(temp),
        TMP=str(temp),
        NAIWA_TEMPORARY_WEBVIEW="1",
    )
    for name in ("python", "python3", "adb"):
        if shutil.which(name, path=env["PATH"]):
            raise RuntimeError("System Python or adb visible on the isolated PATH")
    return env


def invoke(env, *args, timeout=30, packets=None) -> bytes:
    result = subprocess.run(
        args,
        cwd=env["USERPROFILE"],
        env=env,
        stdin=subprocess.DEVNULL if packets is None else None,
        input=packets,
        capture_output=True,
        timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise RuntimeError(f"{Path(args[0]).name} exited with {result.returncode}")
    return result.stdout


IMPORT_CHECK = """
import pathlib, shutil, sys
import aiohttp, tomlkit, cryptography, ssl
from cryptography.hazmat.primitives import hashes
from PIL import Image
root = pathlib.Path(sys.argv[1])
assert sys.version_info[:3] == (3, 13, 16)
assert pathlib.Path(sys.executable).samefile(root / "runtime/python.exe")
assert not any(shutil.which(name) for name in ("python", "python3", "adb"))
for module in (aiohttp, Image, tomlkit, cryptography, hashes):
    assert pathlib.Path(module.__file__).resolve().is_relative_to(root)
assert hashes.Hash(hashes.SHA256()).finalize()
assert ssl.OPENSSL_VERSION
print("ready")
"""


def preflight(root: Path, env) -> None:
    python = (root / PYTHON, "-I", "-B", "-X", "utf8")
    if invoke(env, *python, "-c", IMPORT_CHECK, root).strip() != b"ready":
        raise RuntimeError("Embedded Python import test failed")
    if invoke(env, *python, root / "app/run.py", "--version").strip() != b"0.5.0":
        raise RuntimeError("Unexpected NaiWa version")
    version = invoke(env, root / ADB, "version")
    if not re.search(rb"(?m)^Version 36\.0\.2(?:-|\s|$)", version):
        raise RuntimeError("Unexpected bundled adb version")
    if digest(root / SERVER) != SERVER_SHA256:
        raise RuntimeError("Unexpected scrcpy server digest")
    print(
        "Clean PATH: Python 3.13.16 + dependencies, NaiWa 0.5.0, adb 36.0.2, scrcpy 5.2 SHA-256 OK"
    )


def bundled_child(host, root: Path):
    expected = [
        root / PYTHON,
        "-I",
        "-B",
        "-X",
        "utf8",
        root / "app/run.py",
        "serve",
        "--parent-stdin",
        "--no-console",
        "--port",
        "0",
        "--adb",
        root / ADB,
        "--server",
        root / SERVER,
    ]
    for child in host.children():
        try:
            exe = Path(child.exe())
            if exe.name.lower() != "python.exe":
                continue
            args = child.cmdline()
            if (
                not exe.samefile(root / PYTHON)
                or len(args) != len(expected)
                or not all(
                    (Path(arg).is_absolute() and goal.samefile(arg))
                    if isinstance(goal, Path)
                    else arg == goal
                    for arg, goal in zip(args, expected)
                )
            ):
                raise RuntimeError("Unexpected interpreter, entry point or daemon arguments")
            return child
        except psutil.NoSuchProcess:
            continue
    return None


def check_bridge(root: Path, env) -> None:
    """Run the bundled stdio bridge while the main WebView is suspended."""
    requests = [
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "clientInfo": {"name": "naiwa-smoke", "version": "0.5.0"},
                "capabilities": {},
            },
        },
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
    ]
    packets = "".join(json.dumps({"jsonrpc": "2.0", **row}) + "\n" for row in requests)
    output = invoke(
        env,
        root / PYTHON,
        "-I",
        "-B",
        "-X",
        "utf8",
        root / "app/run.py",
        "stdio",
        "--name",
        "naiwa_phone",
        packets=packets.encode(),
        timeout=15,
    )
    replies = [json.loads(line) for line in output.splitlines()]
    if (
        [row.get("id") for row in replies] != [1, 2]
        or replies[0].get("result", {}).get("serverInfo", {}).get("name") != "naiwa_phone"
        or not replies[1].get("result", {}).get("tools")
    ):
        raise RuntimeError("The hidden app's MCP bridge failed its read-only tools/list probe")


def close_to_tray(user, hwnd, host) -> None:
    post = function(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    visible = function(user, "IsWindowVisible", w.BOOL, w.HWND)
    if not still_owned(user, hwnd, host) or not post(hwnd, 0x10, 0, 0):  # WM_CLOSE
        raise RuntimeError("Could not send close to the owned main window")
    deadline = time.monotonic() + 5
    while visible(hwnd) and time.monotonic() < deadline:
        time.sleep(0.05)
    if visible(hwnd) or not still_owned(user, hwnd, host):
        raise RuntimeError("WM_CLOSE failed to hide and retain the original window")


def launch(root: Path, env) -> None:
    user = ctypes.windll.user32
    ipc = Path(env["LOCALAPPDATA"]) / "NaiWaPhone/run/agent.ipc"
    temp = Path(env["TEMP"])
    process = subprocess.Popen(
        [root / HOST],
        cwd=env["USERPROFILE"],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    host = psutil.Process(process.pid)
    window = None
    children = set()
    try:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline and process.poll() is None:
            if main_window(user, host.pid) and ipc.is_file():
                break
            time.sleep(0.2)
        else:
            raise RuntimeError(f"Missing isolated daemon or visible window, exit={process.poll()}")
        time.sleep(1.5)
        window = main_window(user, host.pid)
        daemon = bundled_child(host, root)
        profiles = list(temp.glob("naiwa-webview-*"))
        if (
            not window
            or not still_owned(user, window[0], host)
            or not Path(host.exe()).samefile(root / HOST)
            or not daemon
            or not daemon.is_running()
            or not ipc.is_file()
            or len(profiles) != 1
            or not any(profiles[0].iterdir())
        ):
            raise RuntimeError("Missing window, bundled daemon or isolated WebView2 profile")
        print(f"Tauri Window {window[1]}x{window[2]}: bundled Python child, --adb and --server OK")
        children.update(host.children(recursive=True))
        hwnd = window[0]
        close_to_tray(user, hwnd, host)
        check_bridge(root, env)
        if not daemon.is_running() or not ipc.is_file() or main_window(user, host.pid):
            raise RuntimeError("Daemon or hidden window changed during the tray MCP probe")
        invoke(env, root / HOST, timeout=10)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            restored = main_window(user, host.pid)
            if restored and restored[0] == hwnd:
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("Second launch did not restore the resident window")
        if bundled_child(host, root) != daemon or list(temp.glob("naiwa-webview-*")) != profiles:
            raise RuntimeError("Second launch replaced the daemon or created a WebView profile")
        close_to_tray(user, hwnd, host)
        print(
            "WM_CLOSE: hidden, stdio tools/list OK, second launch restored the same HWND and daemon"
        )
    finally:
        if host.is_running():
            children.update(host.children(recursive=True))
        current = window or (main_window(user, host.pid) if process.poll() is None else None)
        sent = current and quit_isolated(user, current[0], host)
        try:
            status = process.wait(timeout=25)
        except subprocess.TimeoutExpired:
            process.kill()  # This Popen handle only. A forced shutdown always fails the probe.
            process.wait(timeout=5)
            raise RuntimeError("The new desktop process did not close gracefully") from None
        _, alive = psutil.wait_procs(children, timeout=10)
    if (
        not sent
        or status
        or alive
        or daemon.is_running()
        or ipc.exists()
        or any(temp.glob("naiwa-webview-*"))
    ):
        raise RuntimeError("Incomplete shutdown or retained temporary state")
    print("Quit from tray: exit 0, all child processes exited, rendezvous and profile removed")


def smoke(release_dir: Path) -> None:
    verify_sums(release_dir)
    with tempfile.TemporaryDirectory(prefix="NaiWa ") as scratch:
        base = Path(scratch).resolve()
        portable, installed = base / "便携 ZIP", base / "安装 EXE"
        extract_zip(release_dir / PORTABLE, portable)
        invoke(
            isolated(base / "解包"), release_dir / INSTALLER, "--extract", installed, timeout=120
        )
        records = inventory(portable)
        if inventory(installed) != records:
            raise RuntimeError("Installer extraction differs from the portable ZIP")
        print(f"SHA256SUMS.txt OK. ZIP and setup --extract: {len(records)} identical files")
        for label, root in (("ZIP", portable), ("Setup --extract", installed)):
            print(f"{label}: starting without arguments", flush=True)
            env = isolated(base / (root.name + " profile"))
            preflight(root, env)
            launch(root, env)
            if inventory(root) != records:
                raise RuntimeError("Launching changed the release files")
    print("PASS: both clean-PATH launches completed without installation or phone actions")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--release-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "dist/phase3c/release",
    )
    options = parser.parse_args()
    if sys.platform != "win32":
        parser.error("This probe requires Windows")
    try:
        smoke(options.release_dir.absolute())
    except (OSError, BadZipFile, psutil.Error, subprocess.SubprocessError) as error:
        sys.exit(f"Windows smoke failed: {type(error).__name__}")
    except (ValueError, RuntimeError) as error:
        sys.exit(f"Windows smoke failed: {error}")
