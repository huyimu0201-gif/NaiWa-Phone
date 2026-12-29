# SPDX-License-Identifier: Apache-2.0
"""Exercise the Windows Release launcher and capture only its own demo HWND.

Requires psutil and Pillow. Does not capture the desktop, enable remote debugging,
send mouse/keyboard input or connect to an existing instance.
"""

from __future__ import annotations

import argparse
import ctypes as c
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes as w
from pathlib import Path

import psutil
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "dist/phase25/27-native-compact.png"


def function(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.argtypes = args
    fn.restype = result
    return fn


def main_window(user, pid, expected="NaiWa Phone"):
    """Ignore the invisible event target and windows of unrelated processes."""
    callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    owner = function(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
    visible = function(user, "IsWindowVisible", w.BOOL, w.HWND)
    get_class = function(user, "GetClassNameW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
    get_title = function(user, "GetWindowTextW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
    get_rect = function(user, "GetWindowRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
    windows = []

    @callback
    def inspect(hwnd, _):
        process = w.DWORD()
        owner(hwnd, c.byref(process))
        if process.value == pid and visible(hwnd):
            title, kind = c.create_unicode_buffer(100), c.create_unicode_buffer(100)
            get_title(hwnd, title, len(title))
            get_class(hwnd, kind, len(kind))
            rect = w.RECT()
            if (
                kind.value == "Tauri Window"
                and title.value == expected
                and get_rect(hwnd, c.byref(rect))
            ):
                width, height = rect.right - rect.left, rect.bottom - rect.top
                if width > 200 and height > 200:
                    windows.append((hwnd, width, height))
        return True

    if not function(user, "EnumWindows", w.BOOL, callback, w.LPARAM)(inspect, 0):
        raise RuntimeError("Window enumeration failed")
    return windows[0] if len(windows) == 1 else None


def capture(user, hwnd, width, height, output=OUTPUT):
    """PrintWindow only. A compositor refusing the capture must fail this check."""
    if width * height > 32_000_000:
        raise RuntimeError("Unexpected demo window size")
    gdi = c.windll.gdi32
    handle = c.c_void_p
    dpi = function(user, "GetDpiForWindow", w.UINT, w.HWND)(hwnd)
    dc = function(user, "GetDC", handle, w.HWND)(hwnd)
    if not dc:
        raise RuntimeError("Cannot acquire window DC")
    mem = bitmap = old = None
    select = function(gdi, "SelectObject", handle, handle, handle)
    try:
        mem = function(gdi, "CreateCompatibleDC", handle, handle)(dc)
        bitmap = function(gdi, "CreateCompatibleBitmap", handle, handle, w.INT, w.INT)(
            dc, width, height
        )
        if not mem or not bitmap:
            raise RuntimeError("Cannot allocate capture buffer")
        old = select(mem, bitmap)
        if not old or not function(user, "PrintWindow", w.BOOL, w.HWND, handle, w.UINT)(
            hwnd, mem, 2
        ):
            raise RuntimeError("Window refused rendering")
        select(mem, old)
        old = None
        # A top-down, 32-bit BI_RGB bitmap with one plane.
        info = (c.c_int32 * 10)(40, width, -height, (32 << 16) | 1)
        pixels = c.create_string_buffer(width * height * 4)
        read = function(
            gdi, "GetDIBits", w.INT, handle, handle, w.UINT, w.UINT, handle, handle, w.UINT
        )
        if read(mem, bitmap, 0, height, pixels, info, 0) != height:
            raise RuntimeError("Incomplete capture")
        with Image.frombytes("RGB", (width, height), pixels.raw, "raw", "BGRX") as image:
            if sum(high - low for low, high in image.getextrema()) < 300:
                raise RuntimeError("Compositor returned a blank image")
            if output is None:
                # Only the animated lake and sail in the demo video. Exclude
                # the dock, window chrome, desktop and changing numeric HUD.
                box = (width // 3, height * 2 // 3, 2 * width // 3, 4 * height // 5)
                with image.crop(box) as scene:
                    return scene.tobytes()
            output.parent.mkdir(parents=True, exist_ok=True)
            image.save(output)
        print(f"PrintWindow: {width}x{height}, {dpi} DPI, demo=4, {output.name}")
    finally:
        if old:
            select(mem, old)
        if bitmap:
            function(gdi, "DeleteObject", w.BOOL, handle)(bitmap)
        if mem:
            function(gdi, "DeleteDC", w.BOOL, handle)(mem)
        function(user, "ReleaseDC", w.INT, w.HWND, handle)(hwnd, dc)


def owned_hosts(launcher, exe):
    if launcher.poll() is None:
        for host in psutil.Process(launcher.pid).children():
            if Path(host.exe()).resolve() == exe and "--demo" in host.cmdline():
                yield host


def find_demo(launcher, exe, user):
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline and launcher.poll() is None:
        time.sleep(0.25)
        try:
            for host in owned_hosts(launcher, exe):
                for child in host.children():
                    args = child.cmdline()
                    flags = {
                        "--demo",
                        "--demo-motion",
                        "--parent-stdin",
                        "--demo-count",
                        "--runtime-dir",
                    }
                    if flags.issubset(args) and args[args.index("--demo-count") + 1] == "4":
                        runtime = Path(args[args.index("--runtime-dir") + 1])
                        if runtime.is_dir() and main_window(user, host.pid):
                            return host, child, runtime
        except psutil.NoSuchProcess:
            continue
    raise RuntimeError("Expected a new Tauri window and its own four-device demo")


# Windows counter names are the OS English names. Limit instances to this
# profile's GPU process. Raw instance names and host identifiers stay in memory.
COUNTERS = r"""
$ErrorActionPreference = 'Stop'
$target = '\GPU Engine(pid_GPU_PID_*)\Utilization Percentage'
$samples = Get-Counter -Counter $target -MaxSamples 6 -SampleInterval 1
$values = foreach ($sample in $samples) {
    $row = @{}
    foreach ($m in $sample.CounterSamples) {
        if ($m.InstanceName -notlike 'pid_GPU_PID_*' -or $m.Status -notin 0,1) {continue}
        $engine = ($m.InstanceName -split 'engtype_')[-1].ToLowerInvariant()
        if ($engine -in '3d','copy','videodecode') { $row[$engine] += $m.CookedValue }
    }
    $row
}
ConvertTo-Json -Compress -InputObject @($values)
"""


def cpu_seconds(process):
    times = process.cpu_times()
    return times.user + times.system


def sample_resources(label, host, demo):
    group = {host, *host.children(recursive=True)}
    (gpu,) = [p for p in group if "--type=gpu-process" in p.cmdline()]
    query = COUNTERS.replace("GPU_PID", str(gpu.pid))
    before = {p: cpu_seconds(p) for p in group}
    stamp = time.perf_counter()
    sample = subprocess.run(
        ["pwsh.exe", "-NoProfile", "-NonInteractive", "-Command", query],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=40,
    )
    elapsed = time.perf_counter() - stamp
    if group != {host, *host.children(recursive=True)}:
        raise RuntimeError("Process tree changed while sampling")
    cpu = {p: (cpu_seconds(p) - before[p]) * 1000 for p in group}
    if sample.returncode:
        raise RuntimeError("The optional Windows GPU Engine counters are unavailable")
    rows = json.loads(sample.stdout)
    if len(rows) != 6 or not all("3d" in row and "videodecode" in row for row in rows):
        raise RuntimeError("GPU engine samples are incomplete")
    total = sum(cpu.values())
    print(
        f"{label}: {elapsed:.3f}s, {len(group)} processes, CPU {total:.2f}ms "
        f"({total / (10 * elapsed):.3f}% of one logical processor), "
        f"daemon {cpu[demo]:.2f}ms, host {cpu[host]:.2f}ms"
    )
    for kind in sorted(set.intersection(*(set(row) for row in rows))):
        values = [row[kind] for row in rows]
        print(f"WebView2 GPU {kind}: mean {sum(values) / 6:.3f}%, max {max(values):.3f}%, n=6")


def still_owned(user, hwnd, host):
    pid = w.DWORD()
    owner = function(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
    owner(hwnd, c.byref(pid))
    return pid.value == host.pid and host.is_running()


def quit_isolated(user, hwnd, host):
    """Use the same Quit path as the tray, only on an owned isolated test HWND."""
    register = function(user, "RegisterWindowMessageW", w.UINT, w.LPCWSTR)
    post = function(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    message = register("io.naiwa.phone.desktop.IsolatedQuit")
    return bool(message and still_owned(user, hwnd, host) and post(hwnd, message, 0, 0))


class ProcessTreeChanged(RuntimeError):
    """An auxiliary WebView2 process started or exited within the sample."""


def memory_sample(label, host, demo, seconds, validate=None):
    """Measure the entire isolated tree at fixed intervals, including private working set."""
    group = {host, *host.children(recursive=True)}
    if demo not in group or not any("--type=gpu-process" in p.cmdline() for p in group):
        raise RuntimeError("Incomplete or shared WebView2 tree")

    def role(process):
        if process == host:
            return "host"
        if process == demo:
            return "daemon"
        args = process.cmdline()
        if "--type=gpu-process" in args:
            return "gpu"
        if "--type=renderer" in args:
            return "renderer"
        return "other"

    roles = {p: role(p) for p in group}
    per_role = {key: [] for key in sorted(set(roles.values()))}
    if "renderer" not in per_role:
        raise ProcessTreeChanged("Process tree changed: missing WebView2 renderer")
    stamps = []
    available = []
    started = time.perf_counter()
    cpu = {p: cpu_seconds(p) for p in group}
    for i in range(seconds + 1):
        time.sleep(max(0, started + i - time.perf_counter()))
        if validate:
            validate()
        if group != {host, *host.children(recursive=True)}:
            raise ProcessTreeChanged("Process tree changed during memory measurement")
        info = {p: p.memory_full_info() for p in group}
        available.append(round(psutil.virtual_memory().available / (1 << 20)))
        stamps.append(
            [
                sum(getattr(p, key) for p in info.values()) / (1 << 20)
                for key in ("rss", "uss", "private")
            ]
        )
        for name, values in per_role.items():
            values.append(
                [
                    sum(getattr(m, key) for p, m in info.items() if roles[p] == name) / (1 << 20)
                    for key in ("rss", "uss", "private")
                ]
            )
    elapsed = time.perf_counter() - started
    deltas = {p: cpu_seconds(p) - cpu[p] for p in group}
    used = sum(deltas.values())
    if group != {host, *host.children(recursive=True)}:
        raise ProcessTreeChanged("Process tree changed during memory measurement")
    summary = {
        "state": label,
        "processes": len(group),
        "samples": len(stamps),
        "seconds": round(elapsed, 3),
        "logical_cpus": psutil.cpu_count(),
        "available_mib_range": [min(available), max(available)],
        "one_core_percent": round(used * 100 / elapsed, 3),
        "machine_percent": round(used * 100 / elapsed / psutil.cpu_count(), 4),
        "cpu_ms_by_role": {
            name: round(sum(ms for p, ms in deltas.items() if roles[p] == name) * 1000, 3)
            for name in per_role
        },
    }
    for name, values in zip(("rss_mib", "uss_mib", "private_mib"), zip(*stamps)):
        summary[name] = [round(fn(values), 2) for fn in (statistics.mean, min, max)]
    summary["samples_mib"] = [[round(v, 2) for v in row] for row in stamps]
    summary["mean_by_role_mib"] = {
        name: [round(statistics.mean(values), 2) for values in zip(*samples)]
        for name, samples in per_role.items()
    }
    print(json.dumps(summary), flush=True)


def stable_memory(label, host, demo, seconds, validate=None):
    # WebView2 can retire idle helpers in the middle of an otherwise stable
    # interval. Never blend their samples or CPU times into the next tree.
    for attempt in range(3):
        try:
            return memory_sample(label, host, demo, seconds, validate)
        except (ProcessTreeChanged, psutil.NoSuchProcess):
            if not host.is_running() or not demo.is_running() or attempt == 2:
                raise
            print(f"{label}: Process tree changed, discarded interval {attempt + 1}", flush=True)


def moving_pixels(left, right):
    if not left or len(left) != len(right) or len(left) % 3:
        raise RuntimeError("Invalid demo pixel sample")
    return sum(
        max(abs(left[i + j] - right[i + j]) for j in range(3)) > 8 for i in range(0, len(left), 3)
    )


def verify_playback(label, grab):
    # A non-iconic window can still be showing a frozen frame. Only compare
    # the demo's own pixels between intervals, never inside the timed span.
    first = grab()
    for delay in (0.38, 0.46):
        time.sleep(delay)
        changed = moving_pixels(first, grab())
        if changed >= 12:
            print(f"{label}: demo playback verified on {changed} changed pixels", flush=True)
            return
    raise RuntimeError("No visible playback change in demo window")


def resources(user, hwnd, host, demo, measure, seconds, settle, verify_frames=False):
    get_rect = function(user, "GetWindowRect", w.BOOL, w.HWND, c.POINTER(w.RECT))

    def size():
        rect = w.RECT()
        if not get_rect(hwnd, c.byref(rect)):
            raise RuntimeError("Demo closed while sampling")
        return rect.right - rect.left, rect.bottom - rect.top

    initial = size()

    def sample(label):
        def validate():
            if (
                not still_owned(user, hwnd, host)
                or bool(minimized(hwnd)) != (label == "minimized")
                or (label != "minimized" and size() != initial)
            ):
                raise RuntimeError("Unexpected window state during resource sampling")

        if settle:
            time.sleep(settle)
        validate()
        if seconds:
            stable_memory(label, host, demo, seconds, validate)
        if measure:
            sample_resources(label, host, demo)
        validate()
        if verify_frames and label != "minimized":

            def grab():
                validate()
                return capture(user, hwnd, *initial, output=None)

            verify_playback(label, grab)

    show = function(user, "ShowWindowAsync", w.BOOL, w.HWND, c.c_int)
    minimized = function(user, "IsIconic", w.BOOL, w.HWND)
    time.sleep(1)
    sample("shown")
    if not still_owned(user, hwnd, host):
        raise RuntimeError("Demo closed while sampling")
    try:
        show(hwnd, 6)  # SW_MINIMIZE
        time.sleep(4)
        if not minimized(hwnd):
            raise RuntimeError("Window did not minimize")
        sample("minimized")
    finally:
        # IsIconic windows can have a tiny placeholder rectangle.
        if still_owned(user, hwnd, host):
            show(hwnd, 9)  # SW_RESTORE
        time.sleep(4)
    if minimized(hwnd):
        raise RuntimeError("Window did not restore")
    sample("restored")


def smoke_capture(stage):
    """Only a direct child of this checkout's native_demo test can use this path."""
    user = c.windll.user32
    if not function(user, "SetProcessDpiAwarenessContext", w.BOOL, c.c_void_p)(-4):
        raise RuntimeError("Per-monitor DPI awareness required")
    parent = psutil.Process().parent()
    target = Path(os.getenv("CARGO_TARGET_DIR") or "src-tauri/target")
    binary = Path(parent.exe()).resolve()
    if (
        not binary.is_relative_to((ROOT / "desktop" / target).resolve())
        or not binary.name.startswith("naiwa_phone_desktop-")
        or "native_demo" not in parent.cmdline()
        or not any(
            {"--demo", "--demo-motion", "--parent-stdin"}.issubset(p.cmdline())
            for p in parent.children()
            if p.pid != os.getpid()
        )
    ):
        raise RuntimeError("Expected the isolated native_demo process")
    names = {
        "pair": [
            ("NaiWa Phone", "31-native-main"),
            ("NaiWa Phone · 独立应用", "32-native-calculator"),
        ],
        "studio": [("NaiWa Phone", "33-native-studio")],
    }
    for title, stem in names[stage]:
        window = main_window(user, parent.pid, title)
        if not window or not still_owned(user, window[0], parent):
            raise RuntimeError("Missing isolated test HWND")
        capture(user, *window, output=OUTPUT.with_name(stem + ".png"))


def probe(profile, measure, seconds=0, settle=0, verify_frames=False):
    user = c.windll.user32
    if not function(user, "SetProcessDpiAwarenessContext", w.BOOL, c.c_void_p)(-4):
        raise RuntimeError("Per-monitor DPI awareness required")
    target = Path(os.getenv("CARGO_TARGET_DIR") or "src-tauri/target")
    exe = (ROOT / "desktop" / target / "release/naiwa-phone-desktop.exe").resolve(strict=True)
    args = [
        "pwsh.exe",
        "-NoProfile",
        "-NonInteractive",
        "-File",
        ROOT / "desktop/launch.ps1",
        "-Release",
        "-NoBuild",
        "-IsolatedDemo",
    ]
    launcher = subprocess.Popen(
        args,
        cwd=ROOT,
        creationflags=subprocess.CREATE_NO_WINDOW,
        env={**os.environ, "TMP": profile, "TEMP": profile},
    )
    host = window = None
    try:
        host, demo, runtime = find_demo(launcher, exe, user)
        time.sleep(4)
        window = main_window(user, host.pid)
        if not window or not host.is_running() or not demo.is_running():
            raise RuntimeError("Demo closed early")
        capture(user, *window)
        if measure or seconds or verify_frames:
            print(f"Extra warm-up per state: {settle}s", flush=True)
            resources(user, window[0], host, demo, measure, seconds, settle, verify_frames)
    finally:
        children = host.children(recursive=True) if host and host.is_running() else []
        for owned in [host] if host else owned_hosts(launcher, exe):
            current = window if window else main_window(user, owned.pid)
            if current and still_owned(user, current[0], owned):
                if not quit_isolated(user, current[0], owned):
                    raise RuntimeError("Isolated Quit failed")
        result = launcher.wait(timeout=25)
        _, alive = psutil.wait_procs(children, timeout=6)
    retained = any(Path(profile).glob("naiwa-webview-*"))
    if (
        result != 0
        or host.is_running()
        or demo.is_running()
        or runtime.exists()
        or alive
        or retained
    ):
        raise RuntimeError(
            f"Incomplete shutdown: exit={result} host={host.is_running()} daemon={demo.is_running()}"
            f" runtime={runtime.exists()} children={len(alive)} profile={retained}"
        )
    print("Quit: launcher exit 0, desktop exited, daemon exited, temporary runtime removed")


if __name__ == "__main__":
    if sys.platform != "win32":
        sys.exit("This probe requires Windows")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--resources", action="store_true", help="Also sample CPU and Windows GPU Engine counters"
    )
    parser.add_argument("--memory", type=int, choices=range(1, 301), metavar="SECONDS", default=0)
    parser.add_argument(
        "--verify-frames", action="store_true", help="Verify demo motion after each visible sample"
    )
    parser.add_argument(
        "--settle",
        type=int,
        choices=range(0, 121),
        metavar="SECONDS",
        default=0,
        help="Extra warm-up per state, excluded from memory/CPU/GPU samples",
    )
    parser.add_argument("--smoke", choices=("pair", "studio"), help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.smoke:
        smoke_capture(options.smoke)
        sys.exit(0)
    with tempfile.TemporaryDirectory(prefix="naiwa-release-") as folder:
        probe(folder, options.resources, options.memory, options.settle, options.verify_frames)
