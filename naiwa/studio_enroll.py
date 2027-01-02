# SPDX-License-Identifier: Apache-2.0
"""Foreground-only Companion enrollment. No credentials or paths in the renderer API."""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import ssl
import stat
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .companion import CompanionProvider, lan
from .companion.__main__ import issue
from .companion.invite import PORT, Invitation, Transaction
from .companion.transport import Peer, client_context, object_from
from .contract import Fault
from .demo import DemoProvider
from .pool import Pool

_ALIAS = re.compile(r"(?:phone|tablet)-[1-9][0-9]{0,2}")
_LAN = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_FILES = ("desktop.crt", "desktop.key", "phone.crt", "config.json")
_FIELDS = {
    "challenge": {"alias": str, "create": bool},
    "unlock": {"id": str, "sealed": str},
    "probe": {"alias": str},
    "networks": {"id": str},
    "invite": {"id": str, "network": str},
    "resume": {"id": str, "network": str},
    "discard": {"id": str},
    "reconnect": {"id": str},
    "forget": {"id": str, "confirmed": bool},
    "poll": {"session": str},
    "approve": {"session": str, "code": str},
    "cancel": {"session": str},
    "export": {"id": str},
    "inspect": {"id": str, "pem": str},
    "save": {"id": str, "desktop": str, "phone": str, "confirmed": bool, "host": str, "port": int},
}


def _directory(path: Path, create: bool = False) -> None:
    # Validate from the drive down, before creating or dereferencing anything.
    if not path.is_absolute() or path.drive.startswith("\\") or ".." in path.parts:
        raise ValueError
    if any(":" in p or p.endswith((" ", ".")) for p in path.parts[1:]):
        raise ValueError
    for parent in (*reversed(path.parents), path):
        if create and not os.path.lexists(parent):
            parent.mkdir(mode=0o700)
        info = parent.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError


def _folder(alias: str, create: bool) -> Path:
    if not _ALIAS.fullmatch(alias):
        raise Fault("invalid_companion_alias")
    base = Path(os.environ["LOCALAPPDATA"]) if os.name == "nt" else Path.home() / ".local/state"
    root = base / "NaiWaPhone" / "Companion"
    project = Path(__file__).resolve().parents[1]
    if (project / "pyproject.toml").is_file() and root.is_relative_to(project):
        raise ValueError
    _directory(root, create)
    if os.name != "nt" and (root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077):
        raise ValueError
    folder = root / alias
    if create:
        if os.path.lexists(folder):
            raise Fault("companion_alias_exists")
    else:
        _directory(folder)
    return folder


def _read(path: Path) -> bytes:
    if not os.path.lexists(path):
        return b""
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or not 0 < info.st_size <= 8192
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError
        data = stream.read(8193)
    if len(data) != info.st_size:
        raise ValueError
    return data


def _snapshot(folder: Path) -> tuple[bytes, ...]:
    _directory(folder)
    return tuple(_read(folder / name) for name in _FILES)


def _publish(path: Path, expected: bytes, data: bytes) -> None:
    if data == expected:
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        tmp = Path(work) / "pending"
        with tmp.open("xb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        if _read(path) != expected:
            raise Fault("companion_identity_changed")
        if expected:
            os.replace(tmp, path)  # Only a matching, previously validated config can be updated.
        elif os.name == "nt":
            os.rename(tmp, path)  # Windows rename refuses an existing destination.
        else:
            os.link(tmp, path)


def _restore(path: Path, published: bytes, original: bytes) -> None:
    _directory(path.parent)
    if _read(path) != published:
        raise Fault("companion_identity_changed")
    if original:
        _publish(path, published, original)
    else:
        path.unlink()


def _pin(pem: bytes, role: str) -> str:
    from cryptography import x509
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding

    if not 1 <= len(pem) <= 8192:
        raise ValueError
    cert = x509.load_pem_x509_certificate(pem)
    key = cert.public_key()
    now = datetime.now(timezone.utc)
    if (
        cert.public_bytes(Encoding.PEM).strip() != pem.replace(b"\r\n", b"\n").strip()
        or cert.subject.rfc4514_string() != "CN=NaiWa " + role
        or not cert.not_valid_before_utc <= now < cert.not_valid_after_utc
        or not isinstance(key, ec.EllipticCurvePublicKey)
        or not isinstance(key.curve, ec.SECP256R1)
    ):
        raise ValueError
    if role == "Companion":
        for ext in cert.extensions:
            usage = ext.value
            if (
                isinstance(usage, x509.BasicConstraints)
                and usage.ca
                or isinstance(usage, x509.KeyUsage)
                and not usage.digital_signature
                or isinstance(usage, x509.ExtendedKeyUsage)
                and set(usage) != {x509.ExtendedKeyUsageOID.SERVER_AUTH}
            ):
                raise ValueError
    if role == "Desktop" and (
        cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
        or set(cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value)
        != {x509.ExtendedKeyUsageOID.CLIENT_AUTH}
    ):
        raise ValueError
    cert.verify_directly_issued_by(cert)
    return hashlib.sha256(cert.public_bytes(Encoding.DER)).hexdigest()


def _config(alias: str, host: str, port: int) -> dict:
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        raise Fault("invalid_companion_address") from None
    if (
        not any(address in network for network in _LAN)
        or type(port) is not int
        or not 1024 <= port <= 65535
    ):
        raise Fault("invalid_companion_address")
    return {
        "devices": [
            {
                "device": alias,
                "host": host,
                "port": port,
                "client_cert": "desktop.crt",
                "client_key": "desktop.key",
                "phone_cert": "phone.crt",
                # Compatibility name for CLI users only. Studio never sets or reads this variable.
                "key_env": "NAIWA_KEY_" + alias.upper().replace("-", "_"),
            }
        ]
    }


def _parse(alias: str, data: bytes) -> dict:
    config = object_from(data)
    row = config["devices"][0]
    if type(row["host"]) is not str or config != _config(alias, row["host"], row["port"]):
        raise ValueError
    return {"host": row["host"], "port": row["port"]}


@dataclass(repr=False)
class _Draft:
    id: str
    folder: Path
    original: tuple[bytes, ...]
    context: ssl.SSLContext
    desktop: str
    phone: bytes
    pending: bytes = b""
    receipt: bytes = b""
    bound: bytes = b""

    def bind_phone(self, phone: bytes, pin: bytes):
        # An SSLContext cannot remove a trust anchor. A different candidate
        # must use a fresh unlock even if the previous handshake failed.
        if self.bound and self.bound != pin:
            raise Fault("companion_enroll_expired")
        if not self.bound:
            self.context.load_verify_locations(cadata=phone.decode("ascii"))
            self.bound = pin


def _version(values):
    return [hashlib.sha256(v).hexdigest() for v in values]


def _configuration(alias, host, port):
    return (json.dumps(_config(alias, host, port), indent=2) + "\n").encode()


def _confirmation(desktop, phone, tx):
    return json.dumps(dict(desktop=desktop, phone=phone, tx=tx, state="done")).encode()


def _read_pending(draft):
    row = object_from(draft.pending)
    phone = row["phone"].encode("ascii")
    tx = bytes.fromhex(row["tx"])
    host, port = row["host"], row["port"]
    if (
        set(row)
        != {"version", "host", "port", "phone", "tx", "state", "desktop", "config", "receipt"}
        or row["desktop"] != draft.desktop
        or len(tx) != 32
        or tx.hex() != row["tx"]
        or row["state"] not in ("prepare", "ack", "received")
        or port == PORT
        or not isinstance(host, str)
        or not lan.private(host)
        or type(port) is not int
        or not 1024 <= port <= 65535
    ):
        raise ValueError
    pin = _pin(phone, "Companion")
    # Only public state can change. The preimage permits cancellation even after
    # a crash between two renames. Never journal, replace or roll back a key.
    config = base64.b64decode(row["config"], validate=True)
    receipt = base64.b64decode(row["receipt"], validate=True)
    old_phone = b"" if row["version"][2] == hashlib.sha256(b"").hexdigest() else phone
    original = (*draft.original[:2], old_phone, config, receipt)
    if _version(original) != row["version"] or (config and not old_phone):
        raise Fault("companion_identity_changed")
    if config:
        _parse(draft.folder.name, config)
    target = (
        *draft.original[:2],
        phone,
        _configuration(draft.folder.name, host, PORT),
        _confirmation(draft.desktop, pin, row["tx"]),
    )
    # Publication writes phone, config and then receipt. Rollback undoes that
    # prefix in reverse. Anything else is a concurrent change, never our own.
    current = (*draft.original, draft.receipt)
    if current != original and (
        row["state"] != "received"
        or not any(current == target[:i] + original[i:] for i in (3, 4, 5))
    ):
        raise Fault("companion_identity_changed")
    return Transaction(host, port, phone, tx), original


def _discard(draft):
    _, original = _read_pending(draft)
    current = (*draft.original, draft.receipt)
    for i, name in ((4, "pairing.receipt"), (3, "config.json"), (2, "phone.crt")):
        if current[i] != original[i]:
            _restore(draft.folder / name, current[i], original[i])
    _restore(draft.folder / "pairing.pending", draft.pending, b"")
    draft.original = original[:4]
    draft.receipt = original[4]
    draft.phone = original[2]
    draft.pending = b""


def _receipt(draft):
    if not draft.receipt or not draft.original[3]:
        return False
    row = object_from(draft.receipt)
    return (
        row.get("desktop") == draft.desktop
        and row.get("phone") == _pin(draft.original[2], "Companion")
        and row.get("state") == "done"
        and re.fullmatch("[a-f0-9]{64}", row["tx"]) is not None
    )


class Enrollment:
    """One short-lived, non-replayable draft. Never keep the passphrase between steps."""

    def __init__(self, pool: Pool):
        self._pool = pool
        self._lock = threading.Lock()
        self._expires = 0.0
        self._pending = None
        self._draft: _Draft | None = None
        self._invite: Invitation | None = None
        self._profiles: dict[str, CompanionProvider] = {}

    def _cancel(self):
        if self._invite:
            self._invite.finish("cancelled")
            self._invite = None

    def close(self):
        with self._lock:
            self._cancel()
            self._draft = self._pending = None

    def sweep(self):
        if self._lock.acquire(blocking=False):
            try:
                if time.monotonic() >= self._expires:
                    self._cancel()
                    self._draft = self._pending = None
            finally:
                self._lock.release()

    def handle(self, request: dict, connected) -> dict:
        if any(isinstance(provider, DemoProvider) for provider in self._pool.providers):
            raise Fault("companion_real_only")
        action = request.get("action")
        fields = _FIELDS.get(action) if type(action) is str else None
        if (
            not fields
            or set(request) != {"action", *fields}
            or any(type(request[key]) is not kind for key, kind in fields.items())
        ):
            raise Fault("invalid_local_request")
        if action == "probe":
            with self._lock:
                provider = self._profiles.get(request["alias"])
                if not provider or not connected():
                    raise Fault("companion_enroll_expired")
            rows = provider.list_devices()
            with self._lock:
                return {
                    "listening": self._profiles.get(request["alias"]) is provider
                    and len(rows) == 1
                    and rows[0]["state"] == "device"
                }
        with self._lock:
            if not connected():
                raise Fault("client_disconnected")
            try:
                if action in ("poll", "approve", "cancel"):
                    current = self._invite
                    if not current or current.id != request["session"]:
                        raise Fault("companion_enroll_expired")
                    if action == "approve":
                        return current.approve(request["code"])
                    if action == "cancel":
                        current.finish("cancelled")
                    return current.status()
                if action == "challenge":
                    return self._challenge(request["alias"], request["create"])
                if time.monotonic() >= self._expires:
                    self._cancel()
                    self._draft = self._pending = None
                    raise Fault("companion_enroll_expired")
                if action == "unlock":
                    return self._unlock(request, connected)
                draft = self._draft
                if not draft or request["id"] != draft.id:
                    raise Fault("companion_enroll_expired")
                self._unchanged(draft)
                if self._invite and self._invite.status()["phase"] in (
                    "waiting",
                    "claimed",
                    "compare",
                    "verifying",
                    "committing",
                ):
                    raise Fault("companion_busy")
                if action == "networks":
                    return {"networks": [row.public() for row in lan.candidates()]}
                if action == "forget":
                    if not request["confirmed"] or not draft.original[2]:
                        raise Fault("invalid_local_request")
                    return self._forget(draft)
                if action == "discard" and draft.pending:
                    _discard(draft)
                    return {"discarded": True}
                if draft.pending and action != "resume":
                    raise Fault("companion_recovery_required")
                if action in ("invite", "resume"):
                    network = lan.select(request["network"])
                    record = _read_pending(draft)[0] if action == "resume" else None
                    if record:
                        lan.select(network.key, record.host)
                    alias = draft.folder.name
                    with self._pool.reserve_enrollment(alias, self._profiles.get(alias)):
                        if any(
                            alias in getattr(p, "companion_aliases", ())
                            and p is not self._profiles.get(alias)
                            for p in self._pool.providers
                        ):
                            raise Fault("companion_alias_exists")
                    self._cancel()
                    self._invite = Invitation(network, draft, self._commit, _pin)
                    try:
                        reply = self._invite.start(record)
                        if not connected():
                            raise Fault("client_disconnected")
                        return reply
                    except Exception:
                        self._cancel()
                        raise
                if action == "reconnect":
                    if not _receipt(draft):
                        raise Fault("companion_recovery_required")
                    draft.phone = draft.original[2]
                    return self._save(
                        draft,
                        dict(
                            confirmed=True,
                            desktop=draft.desktop,
                            phone=_pin(draft.phone, "Companion"),
                            **_parse(draft.folder.name, draft.original[3]),
                        ),
                        connected,
                    )
                if action == "discard":
                    raise Fault("companion_enroll_expired")
                if action == "export":
                    return {"pem": draft.original[0].decode("ascii")}
                if action == "inspect":
                    phone = request["pem"].encode("ascii")
                    fingerprint = _pin(phone, "Companion")
                    if draft.original[2] and fingerprint != _pin(draft.original[2], "Companion"):
                        raise Fault("companion_identity_changed")
                    draft.phone = draft.original[2] or phone
                    return {"phone": fingerprint}
                return self._save(draft, request, connected)
            except Fault:
                raise
            except ImportError:
                raise Fault("companion_crypto_required") from None
            except Exception:
                # OpenSSL, OS and parser errors can contain paths or user input.
                raise Fault("companion_enroll_invalid") from None

    def _challenge(self, alias: str, create: bool) -> dict:
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        self._cancel()
        self._draft = self._pending = None
        _folder(alias, create)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
        ticket = secrets.token_hex(32)
        self._pending = (ticket, alias, create, key)
        self._expires = time.monotonic() + 30
        return {"id": ticket, "spki": base64.b64encode(public).decode("ascii")}

    def _unlock(self, request: dict, connected) -> dict:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        pending, self._pending = self._pending, None
        if not pending or pending[0] != request["id"]:
            raise Fault("companion_enroll_expired")
        ticket, alias, create, key = pending
        password = key.decrypt(
            base64.b64decode(request["sealed"], validate=True),
            padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), ticket.encode("ascii")),
        )
        if not 16 <= len(password) <= 128 or b"\0" in password:
            raise ValueError
        folder = _folder(alias, create)
        if not connected():
            raise Fault("client_disconnected")
        issued = issue(folder, password) if create else None
        original = _snapshot(folder)
        client, encrypted, phone, config = original
        desktop = _pin(client, "Desktop")
        if (
            (issued and desktop != issued)
            or not encrypted.startswith(b"-----BEGIN ENCRYPTED " + b"PRIVATE KEY-----")
            or encrypted.count(b"-----BEGIN ") != 1
            or not encrypted.rstrip().endswith(b"-----END ENCRYPTED PRIVATE KEY-----")
            or (config and not phone)
        ):
            raise ValueError
        context = client_context(folder / "desktop.crt", folder / "desktop.key", password)
        del password
        result = {"id": secrets.token_hex(32), "desktop": desktop}
        if phone:
            result["phone"] = _pin(phone, "Companion")
        if config:
            result.update(_parse(alias, config))
        if _snapshot(folder) != original:
            raise Fault("companion_identity_changed")
        draft = _Draft(
            result["id"],
            folder,
            original,
            context,
            desktop,
            phone,
            _read(folder / "pairing.pending"),
            _read(folder / "pairing.receipt"),
        )
        if draft.pending:
            _read_pending(draft)
            result["pending"] = True
        elif _receipt(draft):
            result["verified"] = True
            from cryptography import x509

            if any(
                (
                    x509.load_pem_x509_certificate(cert).not_valid_after_utc
                    - datetime.now(timezone.utc)
                ).days
                < 30
                for cert in (client, phone)
            ):
                result["renew"] = True
        self._draft = draft
        self._expires = time.monotonic() + 900
        return result

    def _forget(self, draft):
        alias = draft.folder.name
        prior = self._profiles.get(alias)
        if any(
            alias in getattr(p, "companion_aliases", ()) and p is not prior
            for p in self._pool.providers
        ):
            raise Fault("companion_busy")
        if prior:
            self._pool.revoke_companion(alias, prior)
            del self._profiles[alias]
        self._unchanged(draft)
        with ExitStack() as rollback:
            for name, data in (
                ("pairing.pending", draft.pending),
                ("pairing.receipt", draft.receipt),
                ("config.json", draft.original[3]),
                ("phone.crt", draft.original[2]),
            ):
                if data:
                    path = draft.folder / name
                    _restore(path, data, b"")
                    rollback.callback(_publish, path, b"", data)
            rollback.pop_all()
        self._draft = None
        self._cancel()
        return {"forgotten": True}

    def _save(self, draft: _Draft, request: dict, connected) -> dict:
        if (
            not request["confirmed"]
            or request["desktop"] != draft.desktop
            or _pin(draft.original[0], "Desktop") != draft.desktop
            or not draft.phone
            or request["phone"] != _pin(draft.phone, "Companion")
        ):
            raise Fault("companion_pin_mismatch")
        folder = draft.folder
        alias = folder.name
        host, port = request["host"], request["port"]
        data = _configuration(alias, host, port)
        _parse(alias, data)
        peer = Peer(alias, (host, port), draft.context, bytes.fromhex(request["phone"]))
        provider = CompanionProvider([peer])
        prior = self._prior(peer)
        draft.bind_phone(draft.phone, peer.pin)
        with self._pool.reserve_enrollment(alias, prior):
            self._publish_profile(draft, provider, prior, draft.phone, data, connected)
        return {"saved": True, "device": alias}

    def _prior(self, peer):
        alias = peer.device
        prior = self._profiles.get(alias)
        for other in self._pool.providers:
            if (
                isinstance(other, CompanionProvider)
                and other is not prior
                and other.conflicts(peer)
            ):
                raise Fault("companion_alias_exists")
        if prior and not prior.matches(peer):
            raise Fault("companion_identity_changed")
        if not prior and len(self._profiles) >= 16:
            raise Fault("companion_profile_limit")
        return prior

    def _unchanged(self, draft):
        if (
            self._draft is not draft
            or _snapshot(draft.folder) != draft.original
            or _read(draft.folder / "pairing.pending") != draft.pending
            or _read(draft.folder / "pairing.receipt") != draft.receipt
        ):
            raise Fault("companion_identity_changed")

    @contextmanager
    def _commit(self, attempt, record, peer):
        draft = attempt.draft
        alias = draft.folder.name
        with self._lock:
            self._unchanged(draft)
            prior = self._prior(peer)
            draft.bind_phone(record.phone, peer.pin)
        provider = CompanionProvider([peer])
        data = _configuration(alias, record.host, PORT)
        pending = draft.folder / "pairing.pending"
        journal = (
            object_from(draft.pending)
            if draft.pending
            else dict(
                version=_version((*draft.original, draft.receipt)),
                config=base64.b64encode(draft.original[3]).decode("ascii"),
                receipt=base64.b64encode(draft.receipt).decode("ascii"),
                desktop=draft.desktop,
                phone=record.phone.decode(),
                host=record.host,
                port=record.port,
                tx=record.tx.hex(),
            )
        )

        def live():
            attempt.check()
            return True

        def publish(phase):
            with self._lock, attempt._lock:
                attempt.check()
                self._unchanged(draft)
                if phase != "activate":
                    stages = ["prepare", "ack", "received"]
                    if "state" in journal and stages.index(journal["state"]) >= stages.index(phase):
                        return
                    journal["state"] = phase
                    blob = json.dumps(journal).encode()
                    if len(blob) > 8192:
                        raise Fault("companion_enroll_invalid")
                    _publish(pending, draft.pending, blob)
                    draft.pending = blob
                    attempt.journaled = True
                    return
                receipt = _confirmation(draft.desktop, peer.pin.hex(), record.tx.hex())
                self._publish_profile(draft, provider, prior, record.phone, data, live, receipt)
                attempt.finish("paired")

        with self._pool.reserve_enrollment(alias, prior):
            yield publish

    def _publish_profile(self, draft, provider, prior, phone, data, connected, receipt=None):
        folder = draft.folder
        alias = folder.name
        self._unchanged(draft)
        if not connected():
            raise Fault("client_disconnected")
        with ExitStack() as rollback:
            for name, original, content in (
                ("phone.crt", draft.original[2], phone),
                ("config.json", draft.original[3], data),
                ("pairing.receipt", draft.receipt, receipt or draft.receipt),
            ):
                if content != original:
                    _publish(folder / name, original, content)
                    rollback.callback(_restore, folder / name, content, original)
            if _snapshot(folder) != (*draft.original[:2], phone, data) or _read(
                folder / "pairing.receipt"
            ) != (receipt or draft.receipt):
                raise Fault("companion_identity_changed")
            if not connected():
                raise Fault("client_disconnected")
            if draft.pending:
                path = folder / "pairing.pending"
                _restore(path, draft.pending, b"")
                rollback.callback(_publish, path, b"", draft.pending)
            self._pool.enroll(alias, provider, prior)
            rollback.pop_all()
        self._profiles[alias] = provider
        self._draft = None
