# SPDX-License-Identifier: Apache-2.0
"""Small, mutually pinned TLS client for explicitly enrolled Companion devices."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import ipaddress
import json
import os
import re
import socket
import ssl
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path

PROTOCOL = 1
MAX_REQUEST = 64 * 1024
MAX_RESPONSE = 2 * 1024 * 1024
MAX_CHUNK = 8 * 1024 * 1024
MAX_FILE = 32 * 1024 * 1024
PACKET = struct.Struct(">BQI")
_LOCAL = tuple(
    ipaddress.ip_network(value)
    for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")
)


def _distinct(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate field")
        result[name] = value
    return result


def _invalid_number(literal: str) -> None:
    raise ValueError("non-finite JSON value")


def object_from(data: bytes) -> dict:
    try:
        obj = json.loads(
            data.decode("utf-8"), object_pairs_hook=_distinct, parse_constant=_invalid_number
        )
    except (ValueError, RecursionError):
        raise ValueError("invalid companion JSON") from None
    if not isinstance(obj, dict):
        raise ValueError("expected an object")
    return obj


def integer(value: object, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid companion integer")
    return value


def _local_file(root: Path, name: str) -> Path:
    # A config is a user-selected directory of local identities, never a URL or UNC location.
    if not isinstance(name, str) or not re.fullmatch(r"[\w.-]{1,100}", name):
        raise ValueError("use an identity file next to the configuration")
    path = root / name
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 64 * 1024:
        raise ValueError("invalid identity file")
    return path


def client_context(client: Path, key: Path, password: bytes | str) -> ssl.SSLContext:
    """Unlock just once. The GUI never puts the passphrase in the environment."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    # The phone's address may change. Its pinned certificate identifies the peer.
    context.check_hostname = False
    context.verify_mode = ssl.CERT_REQUIRED
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    context.load_cert_chain(client, key, password=password)
    return context


@dataclass(frozen=True, repr=False)
class Peer:
    device: str
    address: tuple[str, int]
    context: ssl.SSLContext = field(repr=False)
    pin: bytes = field(repr=False)

    @classmethod
    def load(cls, root: Path, config: dict) -> Peer:
        if os.path.lexists(root / "pairing.pending"):
            raise ValueError("Companion enrollment pending")
        required = {"device", "host", "port", "client_cert", "client_key", "key_env", "phone_cert"}
        if not isinstance(config, dict) or set(config) != required:
            raise ValueError("invalid companion configuration")
        device = config["device"]
        if not isinstance(device, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", device):
            raise ValueError("invalid device alias")
        host = config["host"]
        if not isinstance(host, str):
            raise ValueError("only local IPv4 addresses are supported")
        address = ipaddress.IPv4Address(host)
        if not any(address in network for network in _LOCAL):
            raise ValueError("only local IPv4 addresses are supported")
        port = integer(config["port"], 1024, 65535)
        env = config["key_env"]
        if not isinstance(env, str) or not re.fullmatch(r"NAIWA_KEY_[A-Z0-9_]{1,48}", env):
            raise ValueError("invalid key environment variable")
        password = os.environ.get(env)
        if not password:
            raise ValueError("the client key passphrase is unavailable")
        client = _local_file(root, config["client_cert"])
        key = _local_file(root, config["client_key"])
        phone = _local_file(root, config["phone_cert"]).read_text(encoding="ascii").strip()
        if phone.count("BEGIN CERTIFICATE") != 1 or not key.read_bytes().startswith(
            b"-----BEGIN ENCRYPTED "
        ):
            raise ValueError("expected one peer certificate and an encrypted client key")
        der = ssl.PEM_cert_to_DER_cert(phone)
        context = client_context(client, key, password)
        context.load_verify_locations(cadata=der)
        return cls(device, (host, port), context, hashlib.sha256(der).digest())

    def connect(self, deadline: float) -> ssl.SSLSocket:
        connection = None
        try:
            with socket.create_connection(self.address, timeout=remaining(deadline)) as raw:
                raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                raw.settimeout(remaining(deadline))
                connection = self.context.wrap_socket(raw)
            received = connection.getpeercert(binary_form=True)
            if not received or not hmac.compare_digest(hashlib.sha256(received).digest(), self.pin):
                raise ssl.SSLError("unpaired peer")
            return connection
        except (OSError, ValueError):
            disconnect(connection)
            raise ConnectionError("companion TLS unavailable") from None


def remaining(deadline: float) -> float:
    duration = deadline - time.monotonic()
    if duration <= 0:
        raise TimeoutError("companion deadline")
    return duration


def disconnect(sock: ssl.SSLSocket | None) -> None:
    if sock is not None:
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(OSError):
            sock.close()


def read_exact(sock: ssl.SSLSocket, size: int, deadline: float) -> bytes:
    data = bytearray(size)
    view = memoryview(data)
    while view:
        sock.settimeout(remaining(deadline))
        read = sock.recv_into(view)
        if not read:
            raise ConnectionError("companion disconnected")
        view = view[read:]
    return bytes(data)


def send(sock: ssl.SSLSocket, message: dict, deadline: float) -> None:
    data = json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    if not 0 < len(data) <= MAX_REQUEST:
        raise ValueError("companion message too large")
    sock.settimeout(remaining(deadline))
    sock.sendall(struct.pack(">I", len(data)) + data)


def receive(sock: ssl.SSLSocket, seq: int, deadline: float) -> dict:
    size = struct.unpack(">I", read_exact(sock, 4, deadline))[0]
    if not 0 < size <= MAX_RESPONSE:
        raise ConnectionError("invalid companion frame")
    response = object_from(read_exact(sock, size, deadline))
    if (
        integer(response.get("v"), PROTOCOL, PROTOCOL) != PROTOCOL
        or integer(response.get("seq"), 1, 2**31 - 1) != seq
        or type(response.get("ok")) is not bool
    ):
        raise ConnectionError("unexpected companion response")
    if not response["ok"]:
        # Never forward untrusted device strings to an agent, log or exception.
        raise PermissionError("companion refused the operation")
    return response


def request(sock: ssl.SSLSocket, seq: int, op: str, deadline: float, **arguments: object) -> dict:
    send(sock, {"v": PROTOCOL, "seq": seq, "op": op, **arguments}, deadline)
    return receive(sock, seq, deadline)


def _pointer_frame(seq: int, message: dict, contact: tuple[str, int] | None) -> bytes:
    """Encode a validated manual gesture. A negative sequence replaces the JSON length."""
    prefix = -integer(seq, 2, 2**31 - 1)
    args = message["args"]
    kind = args["phase"] if message["action"] == "touch" else message["action"]
    if kind in ("swipe", "down"):
        lease = bytes.fromhex(message["lease"])
        start = lease, args["x"], args["y"]
        end = args["x2"], args["y2"]
        if kind == "swipe":
            return struct.pack(">iB16sHHHHH", prefix, 2, *start, *end, args["ms"])
        key = args["id"].encode("ascii")
        return struct.pack(">iB16sHHHHB", prefix, 3, *start, *end, len(key)) + key
    if contact is None or contact[0] != args["id"]:
        raise ValueError("missing companion contact")
    if kind == "cancel":
        return struct.pack(">iBi", prefix, 6, contact[1])
    if kind in ("move", "up"):
        tag = 4 if kind == "move" else 5
        return struct.pack(">iBiHH", prefix, tag, contact[1], args["x"], args["y"])
    raise ValueError("invalid companion pointer")


def pointer_request(
    sock: ssl.SSLSocket, seq: int, deadline: float, message: dict, contact: tuple[str, int] | None
) -> dict:
    frame = _pointer_frame(seq, message, contact)
    sock.settimeout(remaining(deadline))
    sock.sendall(frame)
    echo, status = struct.unpack(">iB", read_exact(sock, 5, deadline))
    if echo != -seq or status not in (0, 1):
        raise ConnectionError("unexpected companion pointer response")
    if not status:
        raise PermissionError("companion refused the operation")
    # The swipe acknowledgment follows the phone's completion callback.
    return {"dispatched": True, "completed": True}
