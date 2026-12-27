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
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .companion import CompanionProvider
from .companion.__main__ import issue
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
        else:
            os.link(tmp, path)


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
    if role == "Desktop" and (
        cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
        or x509.ExtendedKeyUsageOID.CLIENT_AUTH
        not in cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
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


class Enrollment:
    """One short-lived, non-replayable draft. Never keep the passphrase between steps."""

    def __init__(self, pool: Pool):
        self._pool = pool
        self._lock = threading.Lock()
        self._expires = 0.0
        self._pending = None
        self._draft: _Draft | None = None
        self._profiles: dict[str, CompanionProvider] = {}

    def close(self):
        with self._lock:
            self._draft = self._pending = None

    def sweep(self):
        if self._lock.acquire(blocking=False):
            try:
                if time.monotonic() >= self._expires:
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
        with self._lock:
            if not connected():
                raise Fault("client_disconnected")
            try:
                if action == "challenge":
                    return self._challenge(request["alias"], request["create"])
                if time.monotonic() >= self._expires:
                    self._draft = self._pending = None
                    raise Fault("companion_enroll_expired")
                if action == "unlock":
                    return self._unlock(request, connected)
                draft = self._draft
                if not draft or request["id"] != draft.id:
                    raise Fault("companion_enroll_expired")
                if _snapshot(draft.folder) != draft.original:
                    raise Fault("companion_identity_changed")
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
        self._draft = _Draft(result["id"], folder, original, context, desktop, phone)
        self._expires = time.monotonic() + 900
        return result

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
        data = (json.dumps(_config(alias, host, port), indent=2) + "\n").encode()
        _parse(alias, data)
        draft.context.load_verify_locations(cadata=draft.phone.decode("ascii"))
        peer = Peer(alias, (host, port), draft.context, bytes.fromhex(request["phone"]))
        provider = CompanionProvider([peer])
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
        if not connected():
            raise Fault("client_disconnected")
        self._draft = None
        _publish(folder / "phone.crt", draft.original[2], draft.phone)
        _publish(folder / "config.json", draft.original[3], data)
        if _snapshot(folder) != (*draft.original[:2], draft.phone, data):
            raise Fault("companion_identity_changed")
        if not connected():
            raise Fault("client_disconnected")
        self._pool.enroll(alias, provider, prior)
        self._profiles[alias] = provider
        return {"saved": True, "device": alias}
