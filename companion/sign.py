# SPDX-License-Identifier: Apache-2.0
"""Sign an existing verified Companion APK locally. No installation or key export."""

from __future__ import annotations

import argparse
import getpass
import os
import secrets
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

if __package__:
    from . import build
else:
    import build

PROJECT = build.ROOT.parent.resolve()


def external(path: Path, *, exists: bool = False) -> Path:
    """Require a local, non-linked path outside the source tree. No implicit overwrite."""
    if ".." in path.parts:
        raise ValueError("local paths only")
    path = path.absolute()
    if path.drive.startswith("\\\\") or (
        os.name == "nt" and any(part.endswith((" ", ".")) or ":" in part for part in path.parts[1:])
    ):
        raise ValueError("local paths only")
    for parent in reversed(path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or _linked(info):
            raise ValueError("unexpected identity directory")
    if exists:
        if _linked(path.lstat()):
            raise ValueError("unexpected link")
    elif os.path.lexists(path):
        raise FileExistsError("choose a fresh output")
    if path.resolve().is_relative_to(PROJECT):
        raise ValueError("choose a directory outside the source tree")
    return path


def _linked(info: os.stat_result) -> bool:
    return bool(
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _create(path: Path, data: bytes) -> None:
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags, 0o600), "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())


def identity(folder: Path, password: bytes, *, create: bool):
    if not 16 <= len(password) <= 1023 or b"\0" in password:
        raise ValueError("invalid passphrase")
    folder = external(folder, exists=not create)
    now = datetime.now(timezone.utc)
    if create:
        folder.mkdir(mode=0o700)
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "NaiWa Companion Local")])
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=10))
            .not_valid_after(now + timedelta(days=10958))
            .sign(key, hashes.SHA256())
        )
        _create(
            external(folder / "signing.key"),
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.BestAvailableEncryption(password),
            ),
        )
        _create(external(folder / "signing.crt"), cert.public_bytes(serialization.Encoding.PEM))
    keyfile = external(folder / "signing.key", exists=True)
    certfile = external(folder / "signing.crt", exists=True)
    for path in (keyfile, certfile):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size < 65536:
            raise ValueError("invalid signing identity")
    key = serialization.load_pem_private_key(keyfile.read_bytes(), password=password)
    cert = x509.load_pem_x509_certificate(certfile.read_bytes())
    if (
        not isinstance(key, rsa.RSAPrivateKey)
        or key.key_size < 3072
        or key.public_key() != cert.public_key()
        or not cert.not_valid_before_utc <= now < cert.not_valid_after_utc
    ):
        raise ValueError("invalid signing identity")
    cert.verify_directly_issued_by(cert)
    return key, cert


def sign(folder: Path, output: Path, apksig: Path, password: bytes, *, create: bool) -> str:
    output = external(output)
    if output.suffix.lower() != ".apk" or not apksig.is_file():
        raise ValueError("choose an APK output and a local apksig JAR")
    build.verify(build.APK)
    expected = build.SUM.read_text(encoding="ascii").strip()
    if expected != f"{build.digest(build.APK)}  {build.APK.name}":
        raise ValueError("unsigned APK digest changed")
    key, cert = identity(folder, password, create=create)
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        signed = build.sign_verified(Path(scratch), build.APK, apksig.resolve(), key, cert)
        build.verify(signed)
        os.link(signed, external(output))
    return cert.fingerprint(hashes.SHA256()).hex()


def self_test(apksig: Path) -> None:
    """Exercise creation and upgrade with disposable credentials outside the checkout."""
    with tempfile.TemporaryDirectory(prefix="naiwa-sign-") as temp:
        root = Path(temp)
        password = secrets.token_bytes(32).hex().encode()
        folder = root / "identity"
        initial = sign(folder, root / "first.apk", apksig, password, create=True)
        updated = sign(folder, root / "upgrade.apk", apksig, password, create=False)
        if initial != updated:
            raise ValueError("signer changed")
        try:
            identity(folder, password[::-1], create=False)
        except ValueError:
            pass
        else:
            raise ValueError("wrong passphrase accepted")
    print(
        "Self-test passed: encrypted identity, signed APK, upgrade signer, wrong-passphrase denial"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apksig", type=Path, required=True)
    parser.add_argument("--identity", type=Path, help="Private local folder outside the checkout")
    parser.add_argument("--output", type=Path, help="New signed APK outside the checkout")
    parser.add_argument("--create", action="store_true", help="Create a new signing identity")
    parser.add_argument("--self-test", action="store_true", help="Temporary offline verification")
    args = parser.parse_args()
    try:
        if args.self_test:
            if args.identity or args.output or args.create:
                parser.error("--self-test uses only generated paths")
            self_test(args.apksig)
            return
        if not args.identity or not args.output or not sys.stdin.isatty():
            parser.error("choose --identity and --output in an interactive terminal")
        password = getpass.getpass("Local signing passphrase (16–1023 UTF-8 bytes): ").encode()
        if args.create and password != getpass.getpass("Confirm passphrase: ").encode():
            parser.error("passphrases differ")
        digest = sign(args.identity, args.output, args.apksig, password, create=args.create)
        print("Signer SHA-256", digest)
        print("Signed APK SHA-256", build.digest(args.output))
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        parser.error("signing failed, check the external folder, credentials and build inputs")


if __name__ == "__main__":
    main()
