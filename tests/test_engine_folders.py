# SPDX-License-Identifier: Apache-2.0
"""Isolated ADB transport with the actual JVM file protocol and ephemeral in-memory storage."""

import hashlib
import socket
import stat
import struct
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_companion import companion_classes as java_folder_classes  # noqa: F401
from test_engine_stream import frame
from test_engine_stream import lab as adb_lab  # noqa: F401

from naiwa.contract import CATALOG, Fault
from naiwa.demo import DemoProvider
from naiwa.desktop import Desktop
from naiwa.engine.apps import launcher_rows, scrcpy_rows
from naiwa.engine.folders import CHUNK, MAX_FILE, ROOTS, DirectoryClient, directory, numbered
from naiwa.gateway import Gateway
from naiwa.pool import Pool


def binding(desk, device):
    target = {"device": device, "virtual": False}
    pane = desk.command({"op": "open", "options": target})["pane"]
    surface = desk.gateway.pool.device(device).surfaces[False]
    return (
        pane,
        surface,
        {
            **target,
            "epoch": surface.device.gate.epoch,
            "generation": surface.video.generation,
            "stream": surface.video.stream,
        },
    )


@pytest.fixture
def demo():
    pool = Pool([DemoProvider(2)])
    desk = Desktop(Gateway(pool))
    try:
        yield desk, *binding(desk, "demo-1")
    finally:
        desk.close()
        pool.close()


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/",
        "/sdcard",
        "/sdcard/",
        "/sdcard/Android/data",
        "/storage/emulated/0/Download",
        "/sdcard/DownloadLink",
        "/sdcard/Downloads",
        "/sdcard/documents",
        "/data/system",
        "/sdcard/Download/",
        "/sdcard/Documents/../Android/data",
        "/sdcard/Documents/ANDROID/data",
        "/sdcard/Pictures/A\\B",
        "/sdcard/DCIM/a//b",
        "/sdcard/DCIM/\uff0e\uff0e",
        "/sdcard/Download/dir:ads",
        "/sdcard/Download/\u202eexe",
        "/sdcard/Documents/NUL.txt",
        "/sdcard/Download" + "/a" * 17,
        "/sdcard/Download" + ("/" + "a" * 180) * 6,
    ],
)
def test_forbidden_directories_never_open_a_channel_or_alias(demo, path, tmp_path):
    desk, _, _, bound = demo
    with pytest.raises(ValueError):
        directory(path)
    files = DirectoryClient(lambda _: pytest.fail("opened a channel"), lambda: True)
    with pytest.raises(ValueError):
        files.listing(path)
    source = tmp_path / "name.bin"
    source.write_bytes(b"sample")
    for op, fields in (
        ("file_list", {}),
        ("file_push", {"path": str(source)}),
        ("file_pull", {"path": str(tmp_path / "new.bin"), "name": source.name}),
    ):
        with pytest.raises(Fault, match="directory_not_allowed"):
            desk.command({**bound, "op": op, "directory": path, **fields})
    assert not (tmp_path / "new.bin").exists()


@pytest.mark.parametrize("root", ROOTS)
def test_direct_control_folder_roundtrip_deduplicates_both_directions(demo, tmp_path, root):
    desk, pane, surface, bound = demo
    assert not surface.device.gate.taken_over
    assert not any("file" in tool or "directory" in tool for tool in CATALOG)
    listing = {**bound, "op": "file_list", "directory": root}
    assert {"name": "示例", "dir": True, "size": 0} in desk.command(listing)["entries"]
    child = root + "/示例"
    source = tmp_path / "简历 1.txt"
    source.write_bytes(b"first")
    push = {**bound, "op": "file_push", "directory": child, "path": str(source)}
    assert desk.command(push) == {"bytes": 5, "name": source.name}
    source.write_bytes(b"second")
    assert desk.command(push) == {"bytes": 6, "name": "简历 1 (1).txt"}
    second, _, other = binding(desk, "demo-2")
    assert desk.command({**listing, **other, "directory": child})["entries"] == []
    desk.command({"op": "close", "pane": second})
    rows = desk.command({**listing, "directory": child})["entries"]
    assert {r["name"]: r["size"] for r in rows} == {source.name: 5, "简历 1 (1).txt": 6}
    pull = {**push, "op": "file_pull", "name": source.name}
    assert desk.command(pull) == {"bytes": 5, "name": "简历 1 (1).txt"}
    assert (tmp_path / "简历 1 (1).txt").read_bytes() == b"first"
    assert source.read_bytes() == b"second"
    assert "简历" not in str(desk.status())
    desk.transfers._directories[surface].expires = 0
    desk.transfers.sweep()
    assert desk.command({**listing, "directory": child})["entries"] == []
    desk.command({"op": "close", "pane": pane})
    assert not desk.transfers._directories


def test_file_transfer_rejects_unsafe_destination_or_link_before_io(demo, tmp_path, monkeypatch):
    desk, _, _, bound = demo
    path = tmp_path / "example.txt"
    path.write_bytes(b"demo")
    request = {**bound, "op": "file_push", "path": str(path), "directory": ROOTS[0]}
    for bad in (None, "", "../foo", "name\u2028txt", ".hidden", "AUX.bin", "c:ads"):
        with pytest.raises(Fault, match="invalid_file"):
            fields = {} if bad is None else {"name": bad}
            desk.command({**request, "op": "file_pull", **fields})
    with pytest.raises(Fault, match="invalid_file"):
        desk.command({**bound, "op": "file_pull", "name": "name.bin", "path": str(path)})
    original = Path.lstat

    def reparse(p):
        if p == path:
            return SimpleNamespace(
                st_mode=stat.S_IFREG,
                st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
            )
        return original(p)

    monkeypatch.setattr(Path, "lstat", reparse)
    with pytest.raises(Fault, match="invalid_file"):
        desk.command(request)
    assert path.read_bytes() == b"demo"


def test_bounded_files_and_live_occupancy(demo, tmp_path):
    desk, _, surface, bound = demo
    source = tmp_path / "empty.bin"
    source.touch()
    request = {**bound, "op": "file_push", "path": str(source), "directory": ROOTS[0]}
    with pytest.raises(Fault, match="file_size_limit"):
        desk.command(request)
    with source.open("wb") as stream:
        stream.truncate(MAX_FILE + 1)
    with pytest.raises(Fault, match="file_size_limit"):
        desk.command(request)
    with pytest.raises(Fault, match="display_changed"):
        desk.command({**request, "stream": "another"})
    agent = desk.gateway.client()
    try:
        agent.call("phone_connect", {"device": "demo-1", "virtual": False})
        with pytest.raises(Fault, match="takeover_required"):
            desk.command({**bound, "op": "file_list", "directory": ROOTS[0]})
        desk.transfers.sweep()
        assert surface not in desk.transfers._directories
    finally:
        agent.disconnect()


def test_demo_directories_share_one_recoverable_memory_budget(demo, tmp_path, monkeypatch):
    desk, first, _, bound = demo
    monkeypatch.setattr("naiwa.studio_files.MAX_FILE", 10)
    source = tmp_path / "sample.bin"
    source.write_bytes(b"012345")
    upload = {**bound, "op": "file_push", "path": str(source), "directory": ROOTS[0]}
    assert desk.command(upload)["bytes"] == 6
    _, _, other = binding(desk, "demo-2")
    with pytest.raises(Fault, match="demo_storage_full"):
        desk.command({**upload, **other})
    assert desk.transfers._reserved == 0
    desk.command({"op": "close", "pane": first})
    assert desk.command({**upload, **other})["bytes"] == 6
    assert desk.transfers._reserved == 0


def test_application_labels_are_real_localized_launchers_not_fabricated_segments():
    rows = scrcpy_rows(
        "List of apps:\n * 系统计算器                  io.example.calc\n"
        " - A real launcher with a long title\n                                  io.example.long\n"
        " * missing                      io.example.absent\n"
        " - 不接受\u202e歧义                   io.example.bad\n"
        " * app one                      io.example.conflict\n"
        " * app two                      io.example.conflict\n",
        {"io.example." + suffix for suffix in ("calc", "long", "bad", "conflict", "notes")},
    )
    assert rows == [
        {"name": "A real launcher with a long title", "package": "io.example.long"},
        {"name": "系统计算器", "package": "io.example.calc"},
    ]
    assert launcher_rows(rows, "计算") == launcher_rows(rows, "calc") == [rows[1]]
    assert len(numbered("汉" * 58 + ".txt", 99).encode()) <= 180


def test_prepared_upload_never_reads_a_replacement_file(tmp_path):
    source = tmp_path / "selected.bin"
    replacement = tmp_path / "replaced.bin"
    source.write_bytes(b"first")
    replacement.write_bytes(b"other")

    @contextmanager
    def request(*_args):
        replacement.replace(source)
        yield SimpleNamespace(sendall=lambda _: pytest.fail("sent another file")), float("inf")

    files = DirectoryClient(None, lambda: True)
    files._request = request
    with pytest.raises(ValueError, match="changed"):
        files.push(ROOTS[0], source)


def test_occupancy_revocation_during_a_block_prevents_commit_and_publication(tmp_path):
    active = threading.Event()
    active.set()
    body = b"x" * (CHUNK + 1)
    stream = bytearray(struct.pack(">Q", len(body)) + body + hashlib.sha256(body).digest())
    sent = []

    class Socket:
        def settimeout(self, _seconds):
            pass

        def recv_into(self, view):
            amount = len(view)
            view[:] = stream[:amount]
            del stream[:amount]
            if amount == CHUNK:
                active.clear()
            return amount

        def sendall(self, block):
            sent.append(len(block))
            active.clear()

    @contextmanager
    def request(*_args):
        yield Socket(), float("inf")

    files = DirectoryClient(None, active.is_set)
    files._request = request
    source = tmp_path / "original.bin"
    source.write_bytes(body)
    with pytest.raises(PermissionError, match="cancelled"):
        files.push(ROOTS[0], source)
    assert sent == [CHUNK]
    active.set()
    with pytest.raises(PermissionError, match="cancelled"):
        files.pull(ROOTS[0], source.name, tmp_path / "new.bin")
    assert len(stream) == 33 and list(tmp_path.iterdir()) == [source]


@pytest.mark.integration
def test_usb_framed_file_data_over_selected_transport_without_shell_paths(
    adb_lab,  # noqa: F811
    java_folder_classes,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    owner, alias, bus = adb_lab
    pool = Pool([owner])
    desk = Desktop(Gateway(pool))
    launched = []
    original = bus.open_service
    with subprocess.Popen(
        ["java", "-cp", str(java_folder_classes), "io.naiwa.share.FolderFixture", "12"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as fixture:
        try:
            with ThreadPoolExecutor(max_workers=1) as reader:
                port = int(reader.submit(fixture.stdout.readline).result(timeout=10))

            def connect(transport, service, timeout):
                if not service.endswith("app_process / io.naiwa.access.FolderService"):
                    return original(transport, service, timeout)
                assert transport == 1
                launched.append(service)
                return socket.create_connection(("127.0.0.1", port), timeout=timeout)

            monkeypatch.setattr(bus, "open_service", connect)
            pane, surface, bound = binding(desk, alias)
            ready = threading.Event()
            sub = surface.video.subscribe(ready.set)
            bus.peers(surface.endpoint)["video"].sendall(frame())
            assert ready.wait(2)
            bound["generation"] = surface.video.generation
            assert desk.status()["surfaces"][0]["capabilities"]["files"]
            root = "/sdcard/Pictures/示例"
            listing = {**bound, "op": "file_list", "directory": root}
            assert desk.command(listing)["entries"] == [{"name": "示例", "dir": True, "size": 0}]
            source = tmp_path / "文件 $(sample).bin"
            source.write_bytes(bytes(range(256)) * 1539)
            push = {**bound, "op": "file_push", "directory": root, "path": str(source)}
            assert desk.command(push)["name"] == source.name
            assert desk.command(push)["name"] == "文件 $(sample) (1).bin"
            assert len(desk.command(listing)["entries"]) == 3
            pull = {**push, "op": "file_pull", "name": source.name}
            actual = desk.command(pull)
            assert actual == {"bytes": source.stat().st_size, "name": "文件 $(sample) (1).bin"}
            assert (tmp_path / actual["name"]).read_bytes() == source.read_bytes()
            with pytest.raises(Fault, match="file_permission_required"):
                desk.command({**listing, "directory": "/sdcard/DCIM/denied"})
            with pytest.raises(Fault, match="directory_too_large"):
                desk.command({**listing, "directory": "/sdcard/DCIM/too-many"})
            with pytest.raises(Fault, match="file_size_limit"):
                desk.command({**pull, "name": "large"})
            with pytest.raises(Fault, match="directory_not_allowed"):
                desk.command({**listing, "directory": "/sdcard/Android/data"})
            failed = tmp_path / "bad-readback"
            failed.write_bytes(b"mismatched")
            with pytest.raises(Fault, match="transfer_outcome_unknown"):
                desk.command({**push, "path": str(failed)})
            with surface.endpoint.folder_connection(float("inf")) as channel:
                path, name = root.encode(), b"incomplete"
                channel.sendall(
                    b"NWF1\2"
                    + struct.pack(">H", len(path))
                    + path
                    + struct.pack(">H", len(name))
                    + name
                    + struct.pack(">Q", 1)
                )
                assert channel.recv(1) == b"\1"
                channel.sendall(b"x" + bytes(32))
                assert channel.recv(1) == b""
            with surface.endpoint.folder_connection(float("inf")) as channel:
                path = b"/sdcard/Download/../Android/data"
                channel.sendall(b"NWF1\1" + struct.pack(">H", len(path)) + path)
                assert channel.recv(1) == b"\0"
            assert len(desk.command(listing)["entries"]) == 3
            assert len(launched) == 12
            assert all(
                "$(sample)" not in str(items) for items in (bus.calls, launched, desk.status())
            )
            assert all(
                "/sdcard/" not in command and str(tmp_path) not in command for command in launched
            )
            assert fixture.wait(timeout=10) == 0
            sub.close()
            desk.command({"op": "close", "pane": pane})
        finally:
            desk.close()
            pool.close()
            if fixture.poll() is None:
                fixture.kill()
