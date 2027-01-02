# SPDX-License-Identifier: Apache-2.0
"""Companion v1, one QR claim followed by a reverse pinned TLS receipt exchange."""

from __future__ import annotations

import base64
import hashlib
import hmac
import math
import secrets
import socket
import ssl
import struct
import tempfile
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..contract import Fault
from ..qr import matrix
from . import lan
from .transport import Peer, read_exact, remaining

PORT = 42961
QR = struct.Struct(">16s4sHI32s32s")
HELLO = struct.Struct(">4s16s32s32sHH")
TERMINAL = {"paired", "expired", "cancelled", "failed", "pending"}


def commit_digest(sid: bytes, challenge: bytes, desktop_pin: bytes) -> bytes:
    return hashlib.sha256(b"NWP1/commit\0" + sid + challenge + desktop_pin).digest()


def _server():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "NaiWa Invitation")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(seconds=30))
        .not_valid_after(now + timedelta(seconds=90))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), critical=True)
        .sign(key, hashes.SHA256())
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.num_tickets = 0
    password = secrets.token_hex(32).encode()
    with tempfile.TemporaryDirectory() as directory:
        chain = Path(directory) / "invite"
        chain.write_bytes(
            cert.public_bytes(serialization.Encoding.PEM)
            + key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.BestAvailableEncryption(password),
            )
        )
        context.load_cert_chain(chain, password=password)
    return context, cert.fingerprint(hashes.SHA256())


@dataclass(frozen=True, repr=False)
class Transaction:
    host: str
    port: int
    phone: bytes
    tx: bytes


def _listen(host):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind((host, 0))
        listener.listen(1)
        return listener
    except Exception:
        listener.close()
        raise


class Invitation:
    """The listener owns exactly one accept. Polling never returns the QR again."""

    def __init__(self, adapter, draft, commit, validate):
        self.adapter = adapter
        self.draft = draft
        self.commit = commit
        self.validate = validate
        self.id = secrets.token_hex(32)
        self.last = time.monotonic()
        self.deadline = self.last + 90
        self.phase = "waiting"
        self.error = ""
        self.code = ""
        self.peer = ""
        self._lock = threading.RLock()
        self._closed = threading.Event()
        self._approved = threading.Event()
        self._sockets = []
        self.journaled = False

    def start(self, recovery: Transaction | None = None):
        with self._lock:
            if recovery:
                self.journaled = True
                self.phase = "verifying"
                args = (recovery,)
                driver = self._reverse
            else:
                context, pin = _server()
                listener = self._track(_listen(self.adapter.host))
                sid, token = secrets.token_bytes(16), secrets.token_bytes(32)
                payload = QR.pack(
                    sid,
                    socket.inet_aton(self.adapter.host),
                    listener.getsockname()[1],
                    int(time.time()) + 90,
                    pin,
                    token,
                )
                text = "NWP1" + base64.b64encode(payload).decode("ascii")
                grid = matrix(text, size=41, blocks=2, capacity=68, parity=18)
                args = (listener, context, sid, token)
                driver = self._claim
            result = self.status()
            if not recovery:
                result["matrix"] = ["".join("1" if v else "0" for v in row) for row in grid]
            threading.Thread(target=self._run, args=(driver, args), daemon=True).start()
            threading.Thread(target=self._watch, daemon=True).start()
            return result

    def _track(self, sock):
        with self._lock:
            if self._closed.is_set():
                sock.close()
                raise Fault("companion_cancelled")
            self._sockets.append(sock)
        return sock

    def finish(self, phase, error=""):
        with self._lock:
            if self._closed.is_set():
                return
            self.phase = "pending" if self.journaled and phase != "paired" else phase
            self.error = error
            self._closed.set()
            self._approved.set()
            for sock in self._sockets:
                with suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
                with suppress(OSError):
                    sock.close()
            self._sockets.clear()

    def check(self):
        now = time.monotonic()
        if self._closed.is_set():
            raise Fault("companion_cancelled")
        if now >= self.deadline or now - self.last >= 6:
            raise Fault("companion_expired")
        lan.select(self.adapter.key, self.peer or None)

    def _watch(self):
        while not self._closed.wait(0.5):
            try:
                self.check()
            except Fault as e:
                self.finish("expired" if e.code == "companion_expired" else "failed", e.code)
            except Exception:
                self.finish("failed", "companion_network_changed")

    def status(self):
        with self._lock:
            if not self._closed.is_set():
                try:
                    self.check()
                    self.last = time.monotonic()
                except Fault as e:
                    self.finish("expired" if e.code == "companion_expired" else "failed", e.code)
            left = 0 if self._closed.is_set() else math.ceil(self.deadline - self.last)
            result = dict(session=self.id, phase=self.phase, seconds=max(0, left))
            if self.phase == "compare":
                result.update(code=self.code, phone=self.label, approved=self._approved.is_set())
            if self.error:
                result["error"] = self.error
            return result

    def approve(self, code):
        with self._lock:
            self.check()
            if self.phase != "compare" or self._approved.is_set() or code != self.code:
                self.finish("failed", "companion_pin_mismatch")
                raise Fault("companion_pin_mismatch")
            self._approved.set()
            return self.status()

    def _run(self, driver, args):
        try:
            driver(*args)
        except Fault as e:
            self.finish("expired" if e.code == "companion_expired" else "failed", e.code)
        except (ValueError, ssl.SSLError):
            self.finish("failed", "companion_pin_mismatch")
        except OSError:
            if time.monotonic() >= self.deadline:
                self.finish("expired", "companion_expired")
                return
            self.finish(
                "failed",
                "companion_reverse_failed"
                if self.phase in ("verifying", "committing")
                else "companion_scan_failed",
            )
        except Exception:
            self.finish("failed", "companion_enroll_invalid")

    def _phase(self, phase):
        with self._lock:
            self.check()
            self.phase = phase

    def _claim(self, listener, context, sid, token):
        listener.settimeout(remaining(self.deadline))
        raw, (self.peer, _) = listener.accept()
        listener.close()
        with self._track(raw):
            self._phase("claimed")
            raw.settimeout(min(5, remaining(self.deadline)))
            with self._track(
                context.wrap_socket(raw, server_side=True, do_handshake_on_connect=False)
            ) as sock:
                sock.do_handshake()
                stop = min(time.monotonic() + 5, self.deadline)
                challenge = secrets.token_bytes(32)
                desktop_pin = bytes.fromhex(self.draft.desktop)
                commit = commit_digest(sid, challenge, desktop_pin)
                sock.settimeout(remaining(stop))
                sock.sendall(b"NWC1" + commit)
                magic, session, secret, nonce, port, length = HELLO.unpack(
                    read_exact(sock, HELLO.size, stop)
                )
                if (
                    magic != b"NWP1"
                    or session != sid
                    or not hmac.compare_digest(secret, token)
                    or not 1024 <= port <= 65535
                    or port == PORT
                    or not 1 <= length <= 4096
                ):
                    raise Fault("companion_pin_mismatch")
                der = read_exact(sock, length, stop)
                pem = ssl.DER_cert_to_PEM_cert(der).encode()
                fingerprint = self.validate(pem, "Companion")
                old = self.draft.original[2]
                if old and fingerprint != self.validate(old, "Companion"):
                    raise Fault("companion_identity_changed")
                desktop = ssl.PEM_cert_to_DER_cert(self.draft.original[0].decode())
                alias = self.draft.folder.name.encode("ascii")
                tx = hashlib.sha256(
                    b"NWP1/desktop\0"
                    + sid
                    + challenge
                    + desktop_pin
                    + b"phone\0"
                    + nonce
                    + bytes.fromhex(fingerprint)
                    + struct.pack(">H", port)
                    + alias
                ).digest()
                self.code = f"{int.from_bytes(tx[:4], 'big') % 1000000:06d}"
                self.label = fingerprint[:10]
                self._phase("compare")
                sock.sendall(
                    b"NWD1"
                    + challenge
                    + bytes([len(alias)])
                    + alias
                    + struct.pack(">H", len(desktop))
                    + desktop
                )
                if read_exact(sock, 36, self.deadline) != b"YES1" + tx:
                    raise Fault("companion_pin_mismatch")
                if not self._approved.wait(remaining(self.deadline)):
                    raise Fault("companion_expired")
                self._phase("verifying")
                sock.sendall(b"GO!!" + tx)
        self._reverse(Transaction(self.peer, port, old or pem, tx))

    def _reverse(self, record):
        self.peer = record.host
        self.check()
        pin = self.validate(record.phone, "Companion")
        peer = Peer(
            self.draft.folder.name, (self.peer, PORT), self.draft.context, bytes.fromhex(pin)
        )
        with self.commit(self, record, peer) as publish:
            stop = min(time.monotonic() + 12, self.deadline)
            raw = socket.create_connection(
                (self.peer, record.port),
                timeout=min(4, remaining(stop)),
                source_address=(self.adapter.host, 0),
            )
            with (
                self._track(raw),
                self._track(peer.context.wrap_socket(raw, do_handshake_on_connect=False)) as sock,
            ):
                sock.do_handshake()
                if not hmac.compare_digest(
                    hashlib.sha256(sock.getpeercert(True)).digest(), peer.pin
                ):
                    raise Fault("companion_pin_mismatch")

                def exchange(send, receive):
                    self.check()
                    sock.settimeout(remaining(stop))
                    sock.sendall(send + record.tx)
                    if read_exact(sock, 36, stop) != receive + record.tx:
                        raise Fault("companion_pin_mismatch")

                exchange(b"VRFY", b"RDY!")
                self._phase("committing")
                publish("prepare")
                exchange(b"CMIT", b"STOR")
                publish("ack")
                exchange(b"ACK!", b"DONE")
                publish("received")
                exchange(b"LIVE", b"BOTH")
                publish("activate")
