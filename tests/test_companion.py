# SPDX-License-Identifier: Apache-2.0
"""Authenticated loopback Companion independent of Android, ADB, and user credentials."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import shutil
import socket
import socketserver
import ssl
import struct
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from naiwa.companion import CompanionProvider
from naiwa.companion import endpoint as companion_endpoint
from naiwa.companion import files as single_files
from naiwa.companion.__main__ import issue
from naiwa.companion.endpoint import ControlHint, _pixel
from naiwa.companion.files import portable_name
from naiwa.companion.transport import MAX_RESPONSE, object_from, request
from naiwa.contract import Fault
from naiwa.engine.folders import CHUNK, DirectoryClient
from naiwa.gateway import Gateway
from naiwa.pool import Pool
from naiwa.safety import Policy
from naiwa.video import VideoHub

SPS = b"\0\0\0\1\x67\x42\xac\0\0\0\1\x68\xaa"
IDR = b"\0\0\0\1\x65\xa1"
HEVC = b"\0\0\0\1\x40\1\xaa\0\0\0\1\x42\1\xbb\0\0\0\1\x44\1\xcc"
IRAP = b"\0\0\0\1\x26\1\xaa"
ALIAS = "secure-lab"


def _phone_identity(*, android_format=False):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Loopback phone")])
    now = datetime.now(timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=10))
        .not_valid_after(now + timedelta(hours=1))
    )
    # AndroidKeyStore's self-signed identity does not promise X.509 extensions.
    if not android_format:
        builder = builder.add_extension(
            x509.BasicConstraints(ca=False, path_length=None), critical=True
        ).add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
    return key, builder.sign(key, hashes.SHA256())


def _server_context(folder: Path, password: str) -> ssl.SSLContext:
    key, cert = _phone_identity()
    certificate = folder / "phone.crt"
    certificate.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    encrypted = folder / "throwaway.key"
    encrypted.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(password.encode()),
        )
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.verify_mode = ssl.CERT_REQUIRED
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    context.load_cert_chain(certificate, encrypted, password=password)
    encrypted.unlink()
    context.load_verify_locations(cafile=folder / "desktop.crt")
    return context


def _read(sock, size):
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise EOFError
        data.extend(part)
    return bytes(data)


def _reply(sock, seq, **values):
    body = json.dumps({"v": 1, "seq": seq, "ok": True, **values}).encode()
    message = struct.pack(">I", len(body)) + body
    sock.sendall(message[:2])
    sock.sendall(message[2:])


def _node():
    return {
        "window": 10,
        "box": [100, 400, 840, 640],
        "text": "你好🙂",
        "id": "io.example.app:id/message",
        "hint": "",
        "class": "android.widget.EditText",
        "desc": "",
        "clickable": True,
        "focused": True,
        "editable": True,
        "enabled": True,
        "scrollable": False,
        "password": False,
        "selected": False,
        "selection_start": 4,
        "selection_end": 4,
    }


@pytest.mark.parametrize(
    ("signals", "bars", "context", "protected"),
    [
        ({}, True, [10, True, None, []], True),
        ({"focusable": True, "interactive": False}, True, [10, True, None, []], True),
        ({"focusable": False, "interactive": True}, True, [10, True, None, []], True),
        ({"focusable": False, "interactive": False}, False, [10, True, None, []], True),
        ({"focusable": False, "interactive": False}, True, None, True),
        ({"focusable": False, "interactive": False}, True, [10, False, None, []], True),
        ({"focusable": False, "interactive": False}, True, [10, True, 42, []], True),
        ({"focusable": False, "interactive": False}, True, [10, True, None, [77]], True),
        ({"focusable": False, "interactive": False}, True, [10, True, None, []], False),
    ],
)
def test_static_help_requires_passive_companion_evidence(signals, bars, context, protected):
    row = {
        **_node(),
        "class": "android.widget.TextView",
        "text": "FAQ: change password",
        "editable": False,
        "focused": False,
        "clickable": False,
        **signals,
    }
    data = {
        "display": 0,
        "width": 1080,
        "height": 2400,
        "revision": 5,
        "sensitive": False,
        "complete": True,
        "package": "io.example.app",
        "nodes": [row],
        "masks": [[0, 0, 1080, 30]],
        "system_bars_only": bars,
        "proof": "a" * 32,
    }
    if context is not None:
        data["input_context"] = context
    snapshot, _ = companion_endpoint._tree(data, 1080, 2400)
    scene = Policy().agent_scene(snapshot, display=0, width=1080, height=2400, strict=True)
    assert scene.protected is protected


@pytest.mark.parametrize(
    "bad_context",
    [
        "not-a-list",
        [10, True, None],
        [True, True, None, []],
        [10, 1, None, []],
        [10, True, "focus", []],
        [10, True, None, "ime"],
        [10, True, None, [-1]],
    ],
)
def test_companion_tree_rejects_malformed_input_context(bad_context):
    data = {
        "display": 0,
        "width": 1080,
        "height": 2400,
        "revision": 5,
        "sensitive": False,
        "complete": True,
        "package": "io.example.app",
        "nodes": [_node()],
        "masks": [],
        "input_context": bad_context,
        "proof": "a" * 32,
    }
    with pytest.raises(ValueError):
        companion_endpoint._tree(data, 1080, 2400)


def _ime_insert(node, text):
    existing = node["text"].encode("utf-16-le")
    start, end = sorted((node["selection_start"], node["selection_end"]))
    if not existing:
        start = end = 0
    if not 0 <= start <= end <= len(existing) // 2:
        return False
    try:
        prefix = existing[: 2 * start].decode("utf-16-le")
        suffix = existing[2 * end :].decode("utf-16-le")
    except UnicodeDecodeError:
        return False  # A selection cannot cut a surrogate pair.
    value = prefix + text + suffix
    if len(value.encode("utf-16-le")) > 2 * 4096:
        return False
    caret = start + len(text.encode("utf-16-le")) // 2
    node.update(text=value, selection_start=caret, selection_end=caret)
    return True


class Phone(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def __init__(self, folder: Path, password: str):
        super().__init__(("127.0.0.1", 0), socketserver.BaseRequestHandler)
        self.tls = _server_context(folder, password)
        self.folder = folder
        self.problem = ""
        self.received = []
        self.failures = []
        self.versions = []
        self.sync_requested = threading.Event()
        self.grant = False
        self.directory_grant = False
        self.directory_files = {}
        self.access = True
        self.keyboard = False
        self.sent = "共享内容".encode()
        self.proof = ""
        self.lease = secrets.token_hex(16)
        self.stop_accepted = threading.Event()
        self.release_stop_reply = threading.Event()
        self.video_socket = None
        self.brand = "Samsung"
        self.node = _node()
        self.input_context = [10, True, 1, []]
        self.titles = []
        self.codec = "h264"
        self.live_drag = False
        self.frame_receipt = False
        self.pointer_v = None
        self.pointer_frames = []
        self.bad_pointer_reply = None

    def load(self, **changes):
        profile = {
            "device": ALIAS,
            "host": "127.0.0.1",
            "port": self.server_address[1],
            "client_cert": "desktop.crt",
            "client_key": "desktop.key",
            "phone_cert": "phone.crt",
            "key_env": "NAIWA_KEY_LOOPBACK",
            **changes,
        }
        conf = self.folder / "config.json"
        conf.write_text(json.dumps({"devices": [profile]}), encoding="utf-8")
        return CompanionProvider.from_file(conf)

    def connect_app(self, hub, codec="h264"):
        return self.load().open(ALIAS, False, "balanced", codec, 90, hub)

    def finish_request(self, request, client_address):
        try:
            request.settimeout(5)
            with self.tls.wrap_socket(request, server_side=True) as sock:
                self.versions.append(sock.version())
                assert sock.getpeercert(binary_form=True)
                self.session(sock)
        except (EOFError, OSError):
            pass
        except Exception as error:
            self.failures.append(type(error).__name__)

    def session(self, sock):
        seq = 0
        control_lease = None
        while True:
            seq += 1
            header = _read(sock, 4)
            length = struct.unpack(">i", header)[0]
            if length < 0:
                assert control_lease == self.lease and self.video_socket is not None
                assert length == -seq and self.live_drag and self.pointer_v == 1
                tag = _read(sock, 1)
                body = _read(sock, {1: 22, 2: 26, 3: 25, 4: 8, 5: 8, 6: 4}[tag[0]])
                if tag[0] == 3:
                    body += _read(sock, body[-1])
                self.pointer_frames.append(header + tag + body)
                self.proof = ""
                if self.bad_pointer_reply is not None:
                    sock.sendall(self.bad_pointer_reply)
                    return
                sock.sendall(header[:2])
                sock.sendall(header[2:] + bytes([self.access and self.problem != "cancelled"]))
                continue
            assert 0 < length <= 65536
            data = json.loads(_read(sock, length))
            assert data["v"] == 1 and data["seq"] == seq
            self.received.append(data)
            op = data["op"]
            if op == "info":
                _reply(
                    sock,
                    seq,
                    active=True,
                    encoder=True,
                    access=self.access,
                    keyboard=self.keyboard,
                    brand=self.brand,
                    api=35,
                )
                return
            if op == "open":
                control_lease = self.lease
                self.codec = data["codec"]
                _reply(
                    sock,
                    seq,
                    lease=self.lease,
                    codec=self.codec,
                    width=1080,
                    height=2400,
                    video_width=864,
                    video_height=1920,
                    display=0,
                    **({"touch": True, "access": self.access} if self.live_drag else {}),
                    **({"frame_receipt": True} if self.frame_receipt else {}),
                    **({"pointer_v": self.pointer_v} if self.pointer_v is not None else {}),
                )
            elif op == "video":
                assert data["lease"] == self.lease
                self.video_socket = sock
                _reply(sock, seq)
                if self.problem == "bad-frame":
                    sock.sendall(struct.pack(">BQI", 1, 1, 2**31))
                    return
                config, key = (SPS, IDR) if self.codec == "h264" else (HEVC, IRAP)
                sock.sendall(struct.pack(">BQI", 3, 0, 0))
                for kind, when, payload in ((2, 0, config), (1, 10000, key)):
                    sock.sendall(struct.pack(">BQI", kind, when, len(payload)))
                    sock.sendall(payload)
                sock.recv(1)
                return
            elif op == "first_frame":
                assert self.frame_receipt and self.video_socket and data["lease"] == control_lease
                reply = secrets.token_hex(16) if self.problem == "wrong-frame-lease" else self.lease
                _reply(sock, seq, lease=reply, access=self.access)
            elif op == "stop_wireless":
                assert set(data) == {"v", "seq", "op", "lease"}
                if (
                    control_lease != self.lease
                    or data["lease"] != self.lease
                    or self.problem == "stop-refused"
                ):
                    _reply(sock, seq, ok=False)
                    continue
                self.grant = self.directory_grant = False
                self.stop_accepted.set()
                if self.problem == "stop-lost":
                    return
                if self.problem == "stop-video-first":
                    self.video_socket.shutdown(socket.SHUT_RDWR)
                    assert self.release_stop_reply.wait(4)
                if self.problem == "stop-missing":
                    _reply(sock, seq)
                elif self.problem == "stop-malformed":
                    _reply(sock, seq, stopping=1, lease=self.lease)
                elif self.problem == "stop-wrong-lease":
                    _reply(sock, seq, stopping=True, lease=secrets.token_hex(16))
                else:
                    _reply(sock, seq, stopping=True, lease=self.lease)
                return
            elif op == "snapshot":
                if self.problem == "oversized":
                    sock.sendall(struct.pack(">I", MAX_RESPONSE + 1))
                    return
                self.proof = secrets.token_hex(16)
                if self.problem == "moving" or self.access is not True:
                    self.proof = ""
                    _reply(
                        sock,
                        seq,
                        display=0,
                        width=1080,
                        height=2400,
                        revision=5,
                        sensitive=self.access is not True,
                        complete=False,
                        nodes=[],
                    )
                    continue
                _reply(
                    sock,
                    seq + int(self.problem == "sequence"),
                    display=0,
                    width=1080,
                    height=2400,
                    revision=5,
                    sensitive=self.problem == "sensitive",
                    complete=self.problem != "truncated",
                    package="io.example.app",
                    nodes=[self.node],
                    window_titles=self.titles,
                    masks=[[0, 0, 1080, 30]],
                    proof=self.proof,
                    debug="untrusted detail",
                    **(
                        {"input_context": self.input_context}
                        if self.input_context is not None
                        else {}
                    ),
                )
            elif op == "wait":
                assert 1 <= data["ms"] <= 150
                _reply(sock, seq, revision=6)
            elif op in ("manual", "act"):
                if op == "manual":
                    assert data["lease"] == self.lease and "proof" not in data
                    if self.access is not True:
                        _reply(sock, seq, ok=False)
                        continue
                else:
                    assert self.proof and data["proof"] == self.proof
                self.proof = ""
                if self.problem == "lost-ack":
                    return
                if data["action"] == "text" and data["args"]["mode"] == "insert":
                    if not _ime_insert(self.node, data["args"]["text"]):
                        _reply(sock, seq, ok=False)
                        continue
                receipt = {"dispatched": True, "input_route": "ime", "debug": "no"}
                if data.get("finish"):
                    assert op == "manual" and self.live_drag
                    receipt["completed"] = self.problem != "cancelled"
                if self.problem != "no-readback":
                    receipt["verified"] = self.problem != "unverified"
                _reply(sock, seq, **receipt)
            elif op == "packages":
                _reply(sock, seq, packages=["io.example.app"])
            elif op == "applications":
                assert "query" not in data
                if self.access is not True:
                    _reply(sock, seq, ok=False)
                    continue
                _reply(
                    sock,
                    seq,
                    apps=[
                        {"name": "示例笔记", "package": "io.example.app"},
                        {"name": "伪装\u202e标签", "package": "io.example.unsafe"},
                        {"name": "bad", "package": "not/a/package"},
                    ],
                )
            elif op == "idr":
                self.sync_requested.set()
                _reply(sock, seq)
            elif op == "put":
                # Once the client receives a denial it may grant its next put.
                # This request must only consume the grant advertised in its reply.
                ready = self.grant
                if ready:
                    self.grant = False
                _reply(sock, seq, ready=ready)
                if not ready:
                    return
                self.sent = _read(sock, data["size"])
                assert hashlib.sha256(self.sent).hexdigest() == data["sha256"]
                _reply(sock, seq, saved=True, sha256=data["sha256"])
                return
            elif op == "get":
                _reply(sock, seq, size=len(self.sent), sha256=hashlib.sha256(self.sent).hexdigest())
                sock.sendall(self.sent if self.problem != "corrupted" else b"?" * len(self.sent))
                return
            elif op == "directory":
                assert data["lease"] == self.lease
                _reply(sock, seq)
                self.share_folder(sock)
                return
            else:
                raise AssertionError("unsupported fake operation")

    def share_folder(self, sock):
        def name():
            length = int.from_bytes(_read(sock, 2), "big")
            return _read(sock, length).decode()

        def encoded(value):
            raw = value.encode()
            return struct.pack(">H", len(raw)) + raw

        assert _read(sock, 4) == b"NWF1"
        op = _read(sock, 1)
        path = name()
        assert path.startswith("/sdcard/Download")
        if not self.directory_grant:
            sock.sendall(b"\0")
            return
        if op == b"\x01":
            items = b"".join(
                encoded(key) + struct.pack(">BQ", 0, len(data))
                for key, data in self.directory_files.items()
            )
            sock.sendall(b"\1" + struct.pack(">H", len(self.directory_files)) + items)
        elif op == b"\x02":
            key = name()
            length = int.from_bytes(_read(sock, 8), "big")
            sock.sendall(b"\1")
            body = _read(sock, length)
            assert hashlib.sha256(body).digest() == _read(sock, 32)
            assert key not in self.directory_files
            self.directory_files[key] = body
            sock.sendall(b"\1" + encoded(key) + hashlib.sha256(body).digest())
        elif op == b"\x03":
            body = self.directory_files[name()]
            digest = bytes(32) if self.problem == "corrupted" else hashlib.sha256(body).digest()
            sock.sendall(b"\1" + struct.pack(">Q", len(body)) + body + digest)
        else:
            raise AssertionError("unsupported folder operation")


@pytest.fixture
def phone(monkeypatch):
    password = secrets.token_urlsafe(24)
    monkeypatch.setenv("NAIWA_KEY_LOOPBACK", password)
    with tempfile.TemporaryDirectory(prefix="naiwa-tls-test-") as scratch:
        folder = Path(scratch) / "certs"
        digest = issue(folder, password.encode())
        assert len(digest) == 64
        with Phone(folder, password) as server:
            worker = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            worker.start()
            try:
                yield server
            finally:
                server.shutdown()
                worker.join(2)
        assert not server.failures


@contextmanager
def _pointer_lease(phone, *, touch=True, version=1):
    phone.live_drag = touch
    phone.pointer_v = version
    hub = VideoHub()
    ready = threading.Event()
    sub = hub.subscribe(ready.set)
    endpoint = phone.connect_app(hub)
    try:
        assert ready.wait(3)
        yield endpoint
    finally:
        endpoint.close()
        sub.close()
        hub.close()


@pytest.mark.integration
@pytest.mark.parametrize(
    ("touch", "version"), [(False, 1), (True, None), (True, True), (True, 1.0), (True, 2)]
)
def test_pointer_requires_explicit_version_and_touch(phone, touch, version):
    with _pointer_lease(phone, touch=touch, version=version) as endpoint:
        assert endpoint.manual_dispatch(
            "swipe", dict(x=0, y=0, x2=100, y2=100, _live=lambda: True)
        )["dispatched"]
        assert not phone.pointer_frames
        assert phone.received[-1]["action"] == "swipe"
        assert phone.received[-1].get("finish", False) is touch


@pytest.mark.integration
def test_pointer_frames_keep_coordinates_duration_contact_and_json_order(phone):
    phone.lease = "00112233445566778899aabbccddeeff"
    point = dict(x=100, y=100, _live=lambda: True)
    drag = dict(point, id="A_1-byte")
    with _pointer_lease(phone) as endpoint:
        send = endpoint.manual_dispatch
        assert send("tap", dict(point, ms=10))["dispatched"]
        tap = phone.received[-1]
        assert tap["op"] == "manual" and tap["action"] == "tap" and tap["finish"] is True
        assert tap["args"] == {"x": 125, "y": 125, "ms": 10}
        assert send("swipe", dict(point, x=0, y=0, x2=863, y2=1919, ms=5000))["dispatched"]
        assert send("touch", dict(drag, phase="down", x2=180, y2=240))["dispatched"]
        assert endpoint.wait_change(5, 1)
        with pytest.raises(PermissionError):
            send("touch", dict(drag, phase="move", id="B_1-byte"))
        assert send("touch", dict(drag, phase="move", x=340, y=240))["dispatched"]
        assert send("touch", dict(drag, phase="up"))["dispatched"]
        key = "Z" * 64
        assert send("touch", dict(drag, phase="down", id=key, x2=180, y2=240))["dispatched"]
        endpoint.cancel_contact("A_1-byte")
        endpoint.cancel_contact(key)
        endpoint.cancel_contact(key)
        assert phone.pointer_frames == [
            bytes.fromhex(f"fffffffd 02 {phone.lease} 0000 0000 0437 095f 1388"),
            bytes.fromhex(f"fffffffc 03 {phone.lease} 007d 007d 00e1 012c 08") + b"A_1-byte",
            bytes.fromhex("fffffffa 04 00000004 01a9 012c"),
            bytes.fromhex("fffffff9 05 00000004 007d 007d"),
            bytes.fromhex(f"fffffff8 03 {phone.lease} 007d 007d 00e1 012c 40") + key.encode(),
            bytes.fromhex("fffffff7 06 00000008"),
        ]
        assert [m["op"] for m in phone.received] == ["open", "video", "manual", "wait"]


@pytest.mark.integration
def test_pointer_refusal_leaves_viewing_alive_but_invalidates_agent_proof(phone):
    point = dict(x=100, y=100, _live=lambda: True)
    drag = dict(point, id="contact-A")
    with _pointer_lease(phone) as endpoint:
        endpoint.snapshot()
        phone.problem = "cancelled"
        with pytest.raises(PermissionError):
            endpoint.manual_dispatch("swipe", dict(point, x2=180, y2=240))
        with pytest.raises(PermissionError):
            endpoint.dispatch("tap", point)
        phone.problem = ""
        phone.access = False
        with pytest.raises(PermissionError):
            endpoint.manual_dispatch("touch", dict(drag, phase="down", x2=180, y2=240))
        phone.access = True
        with pytest.raises(PermissionError):
            endpoint.manual_dispatch("touch", dict(drag, phase="move"))
        with pytest.raises(PermissionError):
            endpoint.manual_dispatch("tap", dict(point, _live=lambda: False))
        assert endpoint.alive()
        endpoint.manual_dispatch("touch", dict(drag, phase="down", x2=180, y2=240))
        endpoint.snapshot()
        phone.access = False
        endpoint.cancel_contact("contact-A")
        phone.access = True
        with pytest.raises(PermissionError):
            endpoint.dispatch("tap", point)
        endpoint.manual_dispatch("key", dict(name="home", _live=lambda: True))
        endpoint.snapshot()
        assert endpoint.dispatch("tap", point)["dispatched"]
        assert [frame[4] for frame in phone.pointer_frames] == [2, 3, 3, 6]
        assert [m["action"] for m in phone.received if "action" in m] == ["key", "tap"]
        assert phone.received[-1]["op"] == "act" and "proof" in phone.received[-1]


@pytest.mark.integration
@pytest.mark.parametrize("bad", ["", "fffffffe", "fffffffd01", "fffffffe02", "0000000201"])
def test_pointer_lost_or_invalid_response_disconnects_without_fallback(phone, bad):
    phone.bad_pointer_reply = bytes.fromhex(bad)
    with _pointer_lease(phone) as endpoint:
        with pytest.raises(ConnectionError):
            endpoint.manual_dispatch(
                "swipe", dict(x=100, y=100, x2=180, y2=240, _live=lambda: True)
            )
        assert not endpoint.alive()
        assert len(phone.pointer_frames) == 1
        assert [m["op"] for m in phone.received] == ["open", "video"]


@pytest.mark.integration
def test_pointer_timeout_during_write_is_ambiguous_and_never_retried(phone, monkeypatch):
    writes = []
    sendall = ssl.SSLSocket.sendall

    def partial_write(sock, data):
        if sock.server_side:
            return sendall(sock, data)
        writes.append(data)
        sendall(sock, data[:7])
        raise TimeoutError

    with _pointer_lease(phone) as endpoint:
        monkeypatch.setattr(ssl.SSLSocket, "sendall", partial_write)
        with pytest.raises(ConnectionError):
            endpoint.manual_dispatch(
                "swipe", dict(x=100, y=100, x2=180, y2=240, ms=5000, _live=lambda: True)
            )
        assert not endpoint.alive()
        assert writes == [bytes.fromhex(f"fffffffe 02 {phone.lease} 007d 007d 00e1 012c 1388")]


@pytest.mark.integration
def test_mtls_stationary_checkup_and_alias_only(phone):
    provider = phone.load()
    assert not phone.received
    assert provider.list_devices() == [
        {"device": ALIAS, "route": "secure", "state": "device", "brand": "samsung", "api": 35}
    ]
    phone.brand = "untrusted detail"
    report = provider.checkup(ALIAS, False)
    assert report["brand"] == "generic"
    assert "127.0.0.1" not in repr(report)
    assert "untrusted" not in repr(report)
    assert [row["name"] for row in report["checks"]] == [
        "adb",
        "video",
        "virtual_display",
        "touch",
        "unicode",
        "accessibility",
    ]
    assert "切换至" in report["checks"][4]["detail"]
    assert report["checks"][4]["status"] == "unknown"
    phone.keyboard = True
    keyboard = provider.checkup(ALIAS, False)["checks"][4]
    assert keyboard["status"] == "available" and "输入条可见" in keyboard["detail"]
    denied = provider.checkup(ALIAS, True)["checks"][4]
    assert denied["status"] == "blocked" and "仅主屏" in denied["detail"]
    with pytest.raises(ValueError, match="main-display"):
        provider.open(ALIAS, True, "balanced", "h264", 60, VideoHub())
    assert {item["op"] for item in phone.received} == {"info"}
    assert set(phone.versions) == {"TLSv1.3"}


@pytest.mark.integration
def test_mtls_read_only_input_and_independent_folder_permission(phone):
    provider = phone.load()
    phone.access = False
    report = provider.checkup(ALIAS, False)
    assert report["checks"][3]["status"] == "unknown"  # API 35 before first capture
    assert "先连接主屏" in report["checks"][4]["detail"]
    hub = VideoHub()
    endpoint = provider.open(ALIAS, False, "balanced", "h264", 60, hub)
    try:
        assert not endpoint.can_control and endpoint.control_status == "unknown"
        assert provider.checkup(ALIAS, False)["checks"][3]["status"] == "blocked"
        before = list(phone.received)
        for _ in range(8):
            assert not endpoint.can_control and endpoint.control_status == "blocked"
        assert phone.received == before  # Reading status never probes the device.
        phone.directory_grant = True
        files = DirectoryClient(endpoint.folder_connection, endpoint.alive)
        assert files.listing("/sdcard/Download") == []
        assert endpoint.snapshot()["sensitive"]
        with pytest.raises(PermissionError):
            endpoint.dispatch("text", {"text": "未授权"})
        with pytest.raises(PermissionError):
            endpoint.applications("")
        assert endpoint.control_status == "blocked"
        assert not any(item["op"] == "act" for item in phone.received)
        phone.access = True
        assert endpoint.snapshot()["complete"]
        assert endpoint.can_control and endpoint.control_status == "available"
        phone.problem = "sensitive"
        assert endpoint.snapshot()["sensitive"]
        assert not endpoint.can_control and endpoint.control_status == "unknown"
        assert endpoint.applications("笔记")[0]["name"] == "示例笔记"
        assert endpoint.can_control
        phone.access = "true"  # a string is not a grant
        assert provider.checkup(ALIAS, False)["checks"][3]["status"] == "unknown"
        assert endpoint.control_status == "unknown"
        phone.access = True
        provider.list_devices()
        assert endpoint.can_control
    finally:
        endpoint.close()
        hub.close()
    assert not endpoint.can_control and endpoint.control_status == "unknown"


def test_control_hint_ignores_old_lease_and_out_of_order_info():
    hint = ControlHint()
    active = {"active": True, "api": 33, "access": True}
    start = time.monotonic()
    assert hint.info(start, active) == "available"
    old, current = object(), object()
    hint.bind(old)
    assert hint.status(old) == "available"
    hint.release(old)
    hint.bind(current)
    assert hint.status(current) == "unknown"
    assert hint.info(start - 1, active) == "unknown"
    hint.observe(old, time.monotonic(), True)
    assert hint.status(current) == "unknown"
    hint.observe(current, time.monotonic(), True)
    assert hint.info(time.monotonic(), {**active, "access": False}, owner=old) == "unknown"
    assert hint.status(current) == "available"
    hint.release(old)
    assert hint.status(current) == "available"
    assert hint.status(old) == "unknown"
    hint.release(current)
    assert hint.info(time.monotonic(), {**active, "access": False}) == "blocked"


def test_control_hint_cannot_carry_expired_inventory_into_open():
    hint = ControlHint()
    active = {"active": True, "api": 33, "access": True}
    assert hint.info(time.monotonic() - 6, active) == "available"
    owner = object()
    hint.bind(owner)
    assert hint.status(owner) == "unknown"


def test_mtls_editor_preserves_utf16_selection_and_suffix(phone):
    phone.node.update(text="前🙂后", selection_start=3, selection_end=1)
    hub = VideoHub()
    endpoint = phone.connect_app(hub)
    try:
        endpoint.snapshot()
        assert endpoint.dispatch("text", {"text": "中文🙂"})["verified"]
        assert phone.node["text"] == "前中文🙂后"
        assert phone.node["selection_start"] == phone.node["selection_end"] == 5
        endpoint.snapshot()
        assert endpoint.dispatch("text", {"text": "!"})["verified"]
        assert phone.node["text"] == "前中文🙂!后"
        assert phone.node["selection_start"] == phone.node["selection_end"] == 6
        phone.node.update(selection_start=4, selection_end=5)
        endpoint.snapshot()
        with pytest.raises(PermissionError):
            endpoint.dispatch("text", {"text": "错"})
        assert phone.node["text"] == "前中文🙂!后"
    finally:
        endpoint.close()
        hub.close()


@pytest.mark.parametrize("problem", ["unverified", "no-readback"])
def test_mtls_text_requires_explicit_readback_without_replaying(phone, problem):
    phone.problem = problem
    hub = VideoHub()
    endpoint = phone.connect_app(hub)
    try:
        endpoint.snapshot()
        result = endpoint.dispatch("text", {"text": "电脑选词🙂"})
        assert result == {"dispatched": True, "verified": False, "input_route": "ime"}
        with pytest.raises(PermissionError):
            endpoint.dispatch("text", {"text": "电脑选词🙂"})
        assert sum(item["op"] == "act" for item in phone.received) == 1
        assert phone.node["text"] == "你好🙂电脑选词🙂"
    finally:
        endpoint.close()
        hub.close()


@pytest.mark.integration
@pytest.mark.parametrize(("codec", "key"), [("h264", IDR), ("h265", IRAP)])
def test_mtls_channel_video_control_and_no_replay(phone, codec, key):
    hub = VideoHub()
    ready = threading.Event()
    listener = hub.subscribe(ready.set)
    endpoint = phone.connect_app(hub, codec)
    try:
        assert ready.wait(3)
        frame, clear = listener.take()
        assert clear and frame.key and frame.payload.endswith(key) and frame.pts == 10000
        assert (endpoint.width, endpoint.height) == (864, 1920)
        assert endpoint.alive() and endpoint.packages("example") == ["io.example.app"]
        tree = endpoint.snapshot()
        assert tree["width"] == 1080 and tree["nodes"][0]["selection_end"] == 4
        assert "proof" not in tree and "debug" not in tree
        scene = Policy().project(tree, display=0, width=endpoint.width, height=endpoint.height)
        assert not scene.protected and scene.matches_text("你好🙂")
        assert "你好" not in repr(scene.controls())
        with ThreadPoolExecutor(max_workers=1) as other:
            with pytest.raises(PermissionError):
                other.submit(endpoint.dispatch, "key", {"name": "enter"}).result()
        result = endpoint.dispatch("text", {"text": "中文🙂"})
        assert result == {"dispatched": True, "verified": True, "input_route": "ime"}
        assert phone.received[-1]["args"]["text"] == "中文🙂"
        with pytest.raises(PermissionError):
            endpoint.dispatch("text", {"text": "中文🙂"})
        assert endpoint.wait_change(5, 1)
        assert not endpoint.wait_change(6, 1)
        endpoint.snapshot()
        endpoint.dispatch("swipe", {"x": 0, "y": 0, "x2": 863, "y2": 1919, "ms": 300})
        assert phone.received[-1]["args"] == {"x": 0, "y": 0, "x2": 1079, "y2": 2399, "ms": 300}
        endpoint.snapshot()
        with pytest.raises(ValueError):
            endpoint.dispatch("tap", {"width": 1080, "x": 120, "y": 200})
        assert sum(data["op"] == "act" for data in phone.received) == 2
        assert listener.ack(frame.generation, frame.sequence)
        delta = b"\0\0\0\1\x41\xba" if codec == "h264" else b"\0\0\0\1\x02\1\xba"
        assert hub.publish(delta, 11000, config=False, key=False)
        listener.resync()
        assert phone.sync_requested.wait(2)
    finally:
        endpoint.close()
        hub.close()
    assert not endpoint.alive()


@pytest.mark.parametrize("failure", ["truncated", "sensitive", "password"])
def test_companion_privacy_failure_drops_tree_and_proof(phone, failure):
    phone.problem = failure
    phone.node["password"] = failure == "password"
    endpoint = phone.connect_app(VideoHub())
    try:
        tree = endpoint.snapshot()
        assert tree["sensitive"] and not tree["nodes"] and not tree["package"]
        with pytest.raises(PermissionError):
            endpoint.dispatch("key", {"name": "enter"})
        assert all(row["op"] != "act" for row in phone.received)
    finally:
        endpoint.close()


@pytest.mark.parametrize("failure", ["oversized", "sequence", "lost-ack"])
def test_companion_protocol_failure_disconnects_without_retry(phone, failure):
    phone.problem = failure
    endpoint = phone.connect_app(VideoHub())
    with pytest.raises(ConnectionError):
        endpoint.snapshot()
        if failure == "lost-ack":
            endpoint.dispatch("key", {"name": "enter"})
    assert not endpoint.alive()
    assert sum(data["op"] == "act" for data in phone.received) == int(failure == "lost-ack")
    assert not any(data["op"] == "stop_wireless" for data in phone.received)


@pytest.mark.parametrize("access", [False, True])
def test_stop_wireless_requires_current_control_connection_and_confirmed_receipt(phone, access):
    phone.access = access
    phone.grant = phone.directory_grant = True
    hub = VideoHub()
    endpoint = phone.connect_app(hub)
    try:
        assert endpoint.stop_wireless() is None
        assert not endpoint.alive()
        assert phone.stop_accepted.is_set() and not phone.grant and not phone.directory_grant
        with pytest.raises(ConnectionError):
            endpoint.stop_wireless()
        stop = [r for r in phone.received if r["op"] == "stop_wireless"]
        assert len(stop) == 1 and stop[0]["lease"] == phone.lease and stop[0]["seq"] > 1
        assert {r["op"] for r in phone.received} <= {"open", "video", "idr", "stop_wireless"}
    finally:
        endpoint.close()
        hub.close()


def test_stop_wireless_is_neither_an_action_nor_an_implicit_close(phone):
    hub = VideoHub()
    endpoint = phone.connect_app(hub)
    try:
        endpoint.snapshot()
        with pytest.raises(ValueError):
            endpoint.dispatch("stop_wireless", {})
        endpoint.close()
        with pytest.raises(ConnectionError):
            endpoint.stop_wireless()
        assert not any(item["op"] in {"act", "stop_wireless"} for item in phone.received)
        assert not phone.stop_accepted.is_set()
    finally:
        endpoint.close()
        hub.close()


@pytest.mark.parametrize("problem", ["stop-refused", "stale"])
def test_stop_wireless_decline_keeps_mirror_and_never_resends(phone, problem):
    hub = VideoHub()
    endpoint = phone.connect_app(hub)
    try:
        if problem == "stale":
            phone.lease = secrets.token_hex(16)
        else:
            phone.problem = problem
        with pytest.raises(PermissionError):
            endpoint.stop_wireless()
        assert endpoint.alive() and endpoint.snapshot()["complete"]
        with pytest.raises(PermissionError):
            endpoint.stop_wireless()
        assert not phone.stop_accepted.is_set()
        assert sum(row["op"] == "stop_wireless" for row in phone.received) == 1
    finally:
        endpoint.close()
        hub.close()


@pytest.mark.parametrize(
    "problem", ["stop-lost", "stop-missing", "stop-malformed", "stop-wrong-lease"]
)
def test_stop_wireless_ambiguous_reply_closes_without_replaying(phone, problem):
    phone.problem = problem
    hub = VideoHub()
    endpoint = phone.connect_app(hub)
    try:
        with pytest.raises(ConnectionError, match="outcome unknown"):
            endpoint.stop_wireless()
        assert phone.stop_accepted.is_set() and not endpoint.alive()
        with pytest.raises(ConnectionError):
            endpoint.stop_wireless()
        assert sum(row["op"] == "stop_wireless" for row in phone.received) == 1
    finally:
        endpoint.close()
        hub.close()


def test_stop_wireless_final_receipt_can_arrive_after_video_eof(phone, monkeypatch):
    video_done = threading.Event()
    receive = companion_endpoint.read_exact

    def observe_eof(*args):
        try:
            return receive(*args)
        except OSError:
            video_done.set()
            raise

    monkeypatch.setattr(companion_endpoint, "read_exact", observe_eof)
    phone.problem = "stop-video-first"
    hub = VideoHub()
    endpoint = phone.connect_app(hub)
    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(endpoint.stop_wireless)
            try:
                assert video_done.wait(2) and phone.stop_accepted.is_set()
                second = workers.submit(endpoint.stop_wireless)
            finally:
                phone.release_stop_reply.set()
            assert first.result(2) is None
            with pytest.raises(ConnectionError):
                second.result(2)
        assert sum(row["op"] == "stop_wireless" for row in phone.received) == 1
    finally:
        endpoint.close()
        hub.close()


def test_companion_unpaired_client_or_phone_never_issues_request(phone, monkeypatch):
    peer = phone.load()._select(ALIAS)
    assert CompanionProvider([replace(peer, pin=bytes(32))]).list_devices()[0]["state"] == "offline"
    assert phone.load(phone_cert="desktop.crt").list_devices()[0]["state"] == "offline"
    password = secrets.token_urlsafe(24)
    other = phone.folder / "other"
    issue(other, password.encode())
    for path in other.iterdir():
        (phone.folder / path.name).write_bytes(path.read_bytes())
    monkeypatch.setenv("NAIWA_KEY_LOOPBACK", password)
    assert phone.load().list_devices()[0]["state"] == "offline"
    assert not phone.received


def test_companion_local_config_restricts_peer_and_credentials(phone, monkeypatch):
    for bad in [
        {"host": "192.0.2.24"},
        {"host": "localhost"},
        {"host": "::1"},
        {"port": True},
        {"key_env": "OTHER"},
        {"client_key": "../key"},
        {"device": "bad/alias"},
        {"unexpected": 1},
    ]:
        with pytest.raises(ValueError, match="configuration"):
            phone.load(**bad)
    monkeypatch.delenv("NAIWA_KEY_LOOPBACK")
    with pytest.raises(ValueError, match="configuration"):
        phone.load()
    assert not phone.received


def test_companion_enrollment_rejects_unsafe_inputs_before_writing(tmp_path):
    target = tmp_path / "credentials"
    for password in (b"short", bytes(24), b"a" * 1024):
        with pytest.raises(ValueError):
            issue(target, password)
        assert not target.exists()
    for raw in (b'{"device":"first", "device":"second"}', b'{"size":NaN}', b"\xff"):
        with pytest.raises(ValueError):
            object_from(raw)


def test_companion_file_grants_and_integrity(phone, tmp_path, monkeypatch):
    transfer = phone.load().files(ALIAS)
    source = tmp_path / "测试📦.bin"
    source.write_bytes(bytes(range(256)) * 1025)
    requests = []
    receive = single_files.read_exact

    def bounded(sock, length, deadline):
        assert length <= CHUNK
        requests.append(length)
        return receive(sock, length, deadline)

    monkeypatch.setattr(single_files, "read_exact", bounded)
    with pytest.raises(PermissionError):
        transfer.push(source)
    phone.grant = True
    assert transfer.push(source) == source.stat().st_size
    assert phone.sent == source.read_bytes()
    with pytest.raises(PermissionError):
        transfer.push(source)
    with pytest.raises(FileExistsError):
        transfer.pull(source)
    destination = tmp_path / "received.bin"
    phone.problem = "corrupted"
    with pytest.raises(ConnectionError, match="incomplete"):
        transfer.pull(destination)
    assert not destination.exists()
    phone.problem = ""
    assert transfer.pull(destination) == source.stat().st_size
    assert destination.read_bytes() == source.read_bytes()
    assert requests == ([CHUNK] * 4 + [256]) * 2


@pytest.mark.parametrize(
    "name",
    [
        "..",
        ".hidden",
        "x:y",
        "x/y",
        "a\\b",
        "CON",
        "nul .txt",
        "com1.doc",
        "file.",
        "notes\u202e.txt",
        "\x00",
        "导" * 61,
    ],
)
def test_companion_rejects_unsafe_portable_names(name):
    with pytest.raises(ValueError):
        portable_name(name)


COMPANION = Path(__file__).resolve().parents[1] / "companion"


def test_companion_file_shortcut_only_navigates_during_projection():
    from zipfile import ZipFile

    source = COMPANION / "src/io/naiwa/companion"
    panel = (source / "MainActivity.java").read_text(encoding="utf-8")
    card = panel.split('console.section("局域网投屏");', 1)[1].split("console.section(", 1)[0]
    assert 'fileSharing = button("文件互传与授权", active, v -> console.reveal(folders));' in card
    assert "fileSharing.setVisibility(View.GONE);" in card
    assert "for (View view : active) view.setEnabled(running);" in panel
    for view in ("fileSharing", "folders", "single"):
        assert f"{view}.setVisibility(running ? View.VISIBLE : View.GONE);" in panel
    console = (source / "ConsoleView.java").read_text(encoding="utf-8")
    assert "if (!child.isShown()) return;" in console
    assert 'announceForAccessibility("配对证书")' not in console
    with ZipFile(COMPANION / "build/NaiWa-Companion-unsigned.apk") as apk:
        assert "文件互传与授权".encode() in apk.read("classes.dex")


def test_companion_apk_select_all_avoids_context_menu_and_surrounding_reads():
    from zipfile import ZipFile

    with ZipFile(COMPANION / "build/NaiWa-Companion-unsigned.apk") as apk:
        dex = apk.read("classes.dex")
    assert b"setSelection\0" in dex
    for method in (
        b"performContextMenuAction",
        b"getExtractedText",
        b"getSurroundingText",
        b"getTextBeforeCursor",
        b"getTextAfterCursor",
        b"getSelectedText",
    ):
        assert method + b"\0" not in dex


def test_companion_apk_has_search_resize_receipt_for_verified_text_only():
    from zipfile import ZipFile

    with ZipFile(COMPANION / "build/NaiWa-Companion-unsigned.apk") as apk:
        dex = apk.read("classes.dex")
    assert b"resized_search\0" in dex and b"/search_src_text\0" in dex
    access = (COMPANION / "src/io/naiwa/companion/SafeAccess.java").read_text(encoding="utf-8")
    assert access.count('put("resized_search",') == 1
    guard = access.index("if (state == TextEdit.Result.VERIFIED && !before.equals(after))")
    assert (
        guard
        < access.index("EditorCommit.resizedSearch(")
        < access.index('result.put("resized_search", box(after))')
    )
    assert 'put("input_context", context)' in access
    assert access.index("if (item.isFocused())") < access.index("nodes.put(row);")
    assert "!tree.activeRoot || tree.ambiguousFocus || tree.inputObscured" in access
    assert access.index("!tree.activeRoot || tree.ambiguousFocus || tree.inputObscured") < access.index(
        "tree.edit("
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    ("node_patch", "context", "tool_name", "tool_args"),
    [
        # Missing input_context fails closed on Companion (matching USB provider.py).
        (
            {"text": "搜索", "class": "android.widget.Button", "editable": False, "focused": False},
            None,
            "phone_tap",
            {"x": 200, "y": 400, "width": 864, "height": 1920},
        ),
        # Missing input_context fails closed for op == "text" as well.
        (
            {},
            None,
            "phone_text",
            {"text": "草稿", "mode": "insert"},
        ),
        # Obscured window fails closed for op == "text".
        (
            {},
            [10, False, 1, []],
            "phone_text",
            {"text": "草稿", "mode": "insert"},
        ),
        # Unlabelled canvas View must be rejected by agent_target on Companion.
        (
            {"text": "", "class": "android.view.View", "editable": False, "focused": False},
            [10, True, None, []],
            "phone_tap",
            {"x": 200, "y": 400, "width": 864, "height": 1920},
        ),
        # Non-scrollable node must reject swipe on Companion.
        (
            {"text": "详情", "class": "android.widget.Button", "editable": False, "focused": False},
            [10, True, None, []],
            "phone_swipe",
            {"x": 200, "y": 500, "x2": 200, "y2": 360, "width": 864, "height": 1920},
        ),
        # Hidden/0x0/off-screen focused proxy (input_context reports focus, no visible focused node).
        (
            {"text": "搜索", "class": "android.widget.Button", "editable": False, "focused": False},
            [10, True, 9999, []],
            "phone_tap",
            {"x": 200, "y": 400, "width": 864, "height": 1920},
        ),
        # Obscured window reported by input_context.
        (
            {"text": "搜索", "class": "android.widget.Button", "editable": False, "focused": False},
            [10, False, None, []],
            "phone_tap",
            {"x": 200, "y": 400, "width": 864, "height": 1920},
        ),
        # Active IME window with no focused visible node.
        (
            {"text": "搜索", "class": "android.widget.Button", "editable": False, "focused": False},
            [10, True, None, [88]],
            "phone_tap",
            {"x": 200, "y": 400, "width": 864, "height": 1920},
        ),
    ],
)
def test_companion_gateway_enforces_agent_target_and_input_context(
    phone, node_patch, context, tool_name, tool_args
):
    phone.node.update(node_patch)
    phone.input_context = context
    prompts = []
    pool = Pool([phone.load()], notify=prompts.append, approval_seconds=1)
    client = Gateway(pool, approval_mode="strict").client()
    try:
        page = client.call("phone_connect", {"device": ALIAS, "virtual": False, "route": "secure"})
        assert not page["protected"]
        with pytest.raises(Fault, match="screen_protected"):
            client.call(tool_name, {"session": page["session"], **tool_args})
        assert not any(prompts)
        assert not any(item["op"] == "act" for item in phone.received)
    finally:
        client.disconnect()
        pool.close()


@pytest.mark.integration
def test_companion_post_approval_verify_rejects_lost_input_context_on_text(phone):
    prompts = []
    pool = Pool([phone.load()], notify=None, approval_seconds=2)

    def approve(event):
        if event:
            prompts.append(event)
            # Drop input_context before post-approval _verify re-inspects.
            phone.input_context = None
            assert pool.device(ALIAS).gate.decide(event["id"], True)

    pool.notify = approve
    client = Gateway(pool, approval_mode="strict").client()
    try:
        page = client.call("phone_connect", {"device": ALIAS, "virtual": False, "route": "secure"})
        assert not page["protected"]
        # replace on non-empty text triggers overwrite approval in strict mode.
        with pytest.raises(Fault, match="target_changed"):
            client.call(
                "phone_text",
                {"session": page["session"], "text": "替换草稿", "mode": "replace"},
            )
        assert len(prompts) == 1
        assert "替换草稿" not in repr(prompts[0])
        assert "替换文字" in prompts[0].get("detail", "")
        assert not any(item["op"] == "act" for item in phone.received)
    finally:
        client.disconnect()
        pool.close()


@pytest.mark.parametrize("context", [None, [10, False, 1, []]])
def test_companion_endpoint_dispatch_fails_closed_without_active_input_context(phone, context):
    from naiwa.engine.input import InputGuardRejected

    phone.input_context = context
    hub = VideoHub()
    endpoint = phone.connect_app(hub)
    try:
        endpoint.snapshot()
        with pytest.raises(InputGuardRejected, match="screen_protected"):
            endpoint.dispatch("text", {"text": "abc", "mode": "insert", "_live": lambda: True})
        assert not any(item["op"] == "act" for item in phone.received)
    finally:
        endpoint.close()
        hub.close()


def test_companion_manifest_contains_only_user_controlled_entry_points():
    android = "{http://schemas.android.com/apk/res/android}"
    manifest = ET.parse(COMPANION / "AndroidManifest.xml").getroot()
    assert manifest.find("uses-sdk").get(android + "minSdkVersion") == "29"
    app = manifest.find("application")
    assert app.get(android + "allowBackup") == "false"
    assert app.get(android + "usesCleartextTraffic") == "false"
    assert not app.findall("receiver")
    (bridge,) = app.findall("provider")
    assert bridge.get(android + "name") == ".OwnerInput"
    assert bridge.get(android + "authorities") == "io.naiwa.companion.usb"
    assert bridge.get(android + "permission") == "android.permission.DUMP"
    assert bridge.get(android + "grantUriPermissions") == "false"
    assert {node.get(android + "name") for node in manifest.findall("uses-permission")} == {
        "android.permission." + permission
        for permission in (
            "INTERNET",
            "CAMERA",
            "ACCESS_NETWORK_STATE",
            "FOREGROUND_SERVICE",
            "FOREGROUND_SERVICE_MEDIA_PROJECTION",
            "POST_NOTIFICATIONS",
        )
    }
    services = {service.get(android + "name"): service for service in app.findall("service")}
    assert services[".MirrorService"].get(android + "exported") == "false"
    for name, permission in (
        (".SafeAccess", "BIND_ACCESSIBILITY_SERVICE"),
        (".DesktopKeyboard", "BIND_INPUT_METHOD"),
    ):
        assert services[name].get(android + "permission") == "android.permission." + permission


@pytest.fixture(scope="module")
def companion_classes(tmp_path_factory):
    if not shutil.which("java") or not shutil.which("javac"):
        pytest.skip("the optional Companion JVM verification needs a JDK")
    classes = tmp_path_factory.mktemp("companion-jvm")
    source = COMPANION / "src/io/naiwa/companion"
    subprocess.run(
        [
            "javac",
            "-encoding",
            "UTF-8",
            "-proc:none",
            "-d",
            str(classes),
            *(
                str(source / f"{unit}.java")
                for unit in (
                    "Wire",
                    "PairingChecks",
                    "StreamWindow",
                    "PinnedTls",
                    "ProjectionGuard",
                    "CaptureRequest",
                    "EditorCommit",
                )
            ),
            str(COMPANION / "checks/BoundaryChecks.java"),
            str(COMPANION / "checks/Loopback.java"),
            str(COMPANION.parent / "access/src/io/naiwa/access/TextEdit.java"),
            str(COMPANION.parent / "access/src/io/naiwa/share/FolderRules.java"),
            str(COMPANION.parent / "access/src/io/naiwa/share/FolderProtocol.java"),
            str(COMPANION.parent / "access/checks/FolderFixture.java"),
        ],
        check=True,
        capture_output=True,
        timeout=45,
    )
    return classes


def test_companion_jvm_frame_queue_and_boundaries(companion_classes):
    result = subprocess.run(
        ["java", "-cp", str(companion_classes), "io.naiwa.companion.BoundaryChecks"],
        check=True,
        capture_output=True,
        timeout=20,
    )
    assert b"boundaries verified" in result.stdout


@pytest.mark.integration
def test_companion_python_client_to_production_jsse_server(phone, companion_classes):
    key, certificate = _phone_identity(android_format=True)
    (phone.folder / "phone.crt").write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    client = x509.load_pem_x509_certificate((phone.folder / "desktop.crt").read_bytes())
    der = serialization.Encoding.DER
    pieces = [
        key.private_bytes(der, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
        certificate.public_bytes(der),
        client.public_bytes(der),
    ]
    with subprocess.Popen(
        ["java", "-cp", str(companion_classes), "io.naiwa.companion.Loopback", "5"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as server:
        server.stdin.write(b"".join(struct.pack(">I", len(raw)) + raw for raw in pieces))
        server.stdin.close()
        with ThreadPoolExecutor(max_workers=1) as reader:
            try:
                port = int(reader.submit(server.stdout.readline).result(timeout=15))
                provider = phone.load(port=port)
                row = provider.list_devices()[0]
                assert row["state"] == "device" and row["brand"] == "pixel"

                @contextmanager
                def link(deadline):
                    deadline = min(deadline, time.monotonic() + 5)
                    with provider._select(ALIAS).connect(deadline) as channel:
                        request(channel, 1, "directory", deadline, lease=phone.lease)
                        yield channel

                files = DirectoryClient(link, lambda: True)
                source = phone.folder / "视频样本.bin"
                source.write_bytes(bytes(range(256)) * 1025)
                path = "/sdcard/DCIM/示例"
                assert files.push(path, source)["name"] == source.name
                assert files.push(path, source)["name"] == "视频样本 (1).bin"
                names = {item["name"] for item in files.listing(path)}
                assert names == {"示例", source.name, "视频样本 (1).bin"}
                result = files.pull(path, source.name, source)
                assert result == {"name": "视频样本 (1).bin", "bytes": source.stat().st_size}
                assert (phone.folder / result["name"]).read_bytes() == source.read_bytes()
                assert server.wait(timeout=10) == 0
            finally:
                if server.poll() is None:
                    server.kill()


def test_companion_oversize_video_invalidates_the_lease(phone):
    phone.problem = "bad-frame"
    endpoint = phone.connect_app(VideoHub())
    assert endpoint._closed.wait(2)
    assert not endpoint.alive()
    with pytest.raises(ConnectionError):
        endpoint.snapshot()


def test_companion_transition_can_wake_but_never_write(phone):
    phone.problem = "moving"
    endpoint = phone.connect_app(VideoHub())
    try:
        tree = endpoint.snapshot()
        scene = Policy().project(tree, display=0, width=endpoint.width, height=endpoint.height)
        assert scene.protected and scene.reason == "tree_incomplete"
        with pytest.raises(PermissionError):
            endpoint.dispatch("key", {"name": "home"})
        assert endpoint.wait_change(tree["revision"], 0.15)
        phone.problem = ""
        assert endpoint.snapshot()["complete"]
    finally:
        endpoint.close()


def test_companion_lease_rechecks_cancellation_and_generation_before_write(phone):
    hub = VideoHub()
    endpoint = phone.connect_app(hub)
    try:

        def disconnected():
            raise RuntimeError("untrusted error")

        for invalid in (False, lambda: False, lambda: 1, disconnected):
            endpoint.snapshot()
            with pytest.raises(PermissionError, match="cancelled"):
                endpoint.dispatch("key", {"name": "enter", "_live": invalid})
            with pytest.raises(PermissionError, match="fresh"):
                endpoint.dispatch("key", {"name": "enter"})
        endpoint.snapshot()
        hub.configure("h264", endpoint.width, endpoint.height)
        with pytest.raises(PermissionError, match="cancelled"):
            endpoint.dispatch("key", {"name": "enter", "_live": lambda: True})
        assert all(item["op"] != "act" for item in phone.received)
    finally:
        endpoint.close()
        hub.close()


def test_companion_inverse_geometry_including_exact_half_pixel_edges():
    for logical in range(1, 42):
        for encoded in range(1, logical + 1):
            scale = [(edge * encoded + logical // 2) // logical for edge in range(logical + 1)]
            for pixel in range(encoded):
                point = _pixel(pixel, encoded, logical)
                assert scale[point] <= pixel < scale[point + 1]


@pytest.mark.integration
def test_companion_stdio_bridge_to_streamable_http_to_mtls(phone, tmp_path):
    from naiwa.cli import _parser, _providers
    from naiwa.http import Server
    from naiwa.platforms import announce
    from naiwa.stdio import Bridge

    phone.load()
    directory = tmp_path / "private"
    args = _parser("naiwa_phone").parse_args(
        [
            "serve",
            "--companion-only",
            "--companion",
            str(phone.folder / "config.json"),
            "--no-console",
            "--runtime-dir",
            str(directory),
        ]
    )
    providers = _providers(args)
    assert len(providers) == 1 and isinstance(providers[0], CompanionProvider)

    async def exchange():
        server = Server(Gateway(Pool(providers)))
        address = await server.start()
        try:
            with announce(directory, address):
                bridge = Bridge(directory)
                stop = threading.Event()
                try:
                    options = {"device": ALIAS, "virtual": False, "route": "secure"}
                    response = await bridge("phone_connect", options, 1, stop)
                    model = response["structuredContent"]
                    assert (
                        model["route"] == "secure" and model["encrypted"] and not model["protected"]
                    )
                    edit = {"session": model["session"], "action": "text", "target": "相册"}
                    confirmed = await bridge("phone_step", edit, 2, stop)
                    assert confirmed["structuredContent"]["verified"]
                    public = json.dumps(confirmed, ensure_ascii=False)
                    assert all(
                        value not in public for value in ("你好", "相册", "proof", "127.0.0.1")
                    )
                    assert (await bridge("phone_close", {}, 3, stop))["content"][0][
                        "text"
                    ] == "Closed"
                finally:
                    await bridge.close()
        finally:
            await server.close()

    asyncio.run(exchange())
    assert not (directory / "agent.ipc").exists()


@pytest.mark.integration
def test_companion_transport_loss_requires_new_observation_and_session(phone):
    pool = Pool([phone.load()])
    client = Gateway(pool).client()
    try:
        options = {"device": ALIAS, "virtual": False, "route": "secure"}
        original = client.call("phone_connect", options)
        surface = pool.device(ALIAS).surfaces[False]
        surface.endpoint.close()
        pool.maintain()
        updated = client.call("phone_connect", options)
        assert surface.online() and updated["session"] != original["session"]
        with pytest.raises(Fault):
            client.call(
                "phone_step", {"session": original["session"], "action": "text", "target": "草稿"}
            )
        assert all(row["op"] != "act" for row in phone.received)
    finally:
        client.disconnect()
        pool.close()


@pytest.mark.integration
def test_companion_gateway_projection_edit_and_handoff(phone):
    pool = Pool([phone.load()])
    gateway = Gateway(pool)
    client = gateway.client()
    try:
        options = {"device": ALIAS, "virtual": False, "route": "secure"}
        result = client.call("phone_connect", options)
        assert result["encrypted"] and not result["protected"]
        session = result["session"]
        read = client.call("phone_step", {"session": session})
        assert read["controls"][0]["editor"] == "focused" and "你好" not in repr(read)
        edit = client.call(
            "phone_step", {"action": "text", "target": "文档", "session": session, "wait_ms": 0}
        )
        assert edit["verified"] and edit["ready"] and not edit["replay_safe"]
        assert "文档" not in repr(edit) and edit["input_route"] == "ime"
        assert "文档" not in gateway.report(result["task"])
        assert client.call("phone_handoff", {"session": session})["human"]
        with pytest.raises(Fault):
            client.call("phone_step", {"session": session})
        assert sum(item["op"] == "act" for item in phone.received) == 1
    finally:
        client.disconnect()
        pool.close()


@pytest.mark.parametrize("field", ["error", "state_description", "window_titles", "input_type"])
def test_companion_projects_ancillary_secret_metadata_as_protected(phone, field):
    if field == "window_titles":
        phone.titles = ["Verification code 415203"]
    elif field == "input_type":
        phone.node[field] = 0x81
    else:
        phone.node[field] = "Verification code 415203"
    endpoint = phone.connect_app(VideoHub())
    try:
        scene = Policy().project(
            endpoint.snapshot(), display=0, width=endpoint.width, height=endpoint.height
        )
        assert scene.protected and not scene.controls()
    finally:
        endpoint.close()


@pytest.mark.parametrize("access,wrong", [(True, False), (False, False), (True, True)])
def test_authenticated_first_frame_receipt_and_control_are_separate(phone, access, wrong):
    phone.frame_receipt = True
    phone.access = access
    if wrong:
        phone.problem = "wrong-frame-lease"
    with _pointer_lease(phone) as endpoint:
        end = time.monotonic() + 3
        while (
            time.monotonic() < end
            and endpoint.alive()
            and (
                not any(m["op"] == "first_frame" for m in phone.received)
                or wrong
                or endpoint.control_status == "unknown"
            )
        ):
            time.sleep(0.01)
        assert sum(m["op"] == "first_frame" for m in phone.received) == 1
        assert endpoint.alive() is not wrong
        assert endpoint.control_status == (
            "unknown" if wrong else "available" if access else "blocked"
        )


@pytest.mark.integration
def test_revoke_closes_existing_lease_and_allows_other_routes(phone):
    from naiwa.demo import DemoProvider

    provider = phone.load()
    pool = Pool([provider, DemoProvider()])
    try:
        target = dict(device=ALIAS, route="secure", virtual=False)
        surface = pool.acquire("owner", target, human=True)
        assert surface.online()
        with pytest.raises(Fault, match="companion_busy"):
            with pool.reserve_enrollment(ALIAS, provider):
                pytest.fail("reserved an active companion")
        pool.revoke_companion(ALIAS, provider)
        assert not surface.online() and not surface.owners
        with pytest.raises(Fault, match="companion_identity_changed"):
            pool._attach("stale", surface.target, True)
        usb = pool.acquire("owner", dict(device="demo-1", route="usb", virtual=False), human=True)
        assert usb.online()
        pool.release("owner", usb)
    finally:
        pool.close()
