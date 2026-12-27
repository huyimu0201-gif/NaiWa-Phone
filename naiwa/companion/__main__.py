# SPDX-License-Identifier: Apache-2.0
"""Local enrollment and single-file tools. They are never registered with MCP."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import os
import ssl
import stat
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import CompanionProvider


def issue(folder: Path, password: bytes) -> str:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    if not 16 <= len(password) <= 1023 or b"\0" in password:
        raise ValueError("choose a passphrase between 16 and 1023 UTF-8 bytes")
    if folder.drive.startswith("\\\\") or ".." in folder.parts:
        raise ValueError("expected a local identity directory")
    folder = folder.absolute()
    for parent in reversed(folder.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("invalid identity parent")
    if os.path.lexists(folder):
        raise FileExistsError("choose a new identity folder")
    project = Path(__file__).resolve().parents[2]
    if (project / "pyproject.toml").is_file() and folder.resolve().is_relative_to(project):
        raise ValueError("choose a directory outside the source tree")
    now = datetime.now(timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "NaiWa Desktop")])
    secret = ec.generate_private_key(ec.SECP256R1())
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(secret.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=10))
        .not_valid_after(now + timedelta(days=730))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .sign(secret, hashes.SHA256())
    )
    key = secret.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password),
    )
    folder.mkdir(mode=0o700, exist_ok=False)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(folder / "desktop.key", flags, 0o600), "wb") as output:
        output.write(key)
    with (folder / "desktop.crt").open("xb") as output:
        output.write(certificate.public_bytes(serialization.Encoding.PEM))
    return certificate.fingerprint(hashes.SHA256()).hex()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m naiwa.companion", description="NaiWa Companion local enrollment and sharing"
    )
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("issue").add_argument("new_folder", type=Path)
    commands.add_parser("fingerprint").add_argument("certificate", type=Path)
    for command in ("push", "pull"):
        sub = commands.add_parser(command)
        sub.add_argument("config", type=Path)
        sub.add_argument("device")
        sub.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "issue":
            if not sys.stdin.isatty():
                parser.error("use an interactive terminal for local enrollment")
            password = getpass.getpass("Desktop key passphrase: ")
            if password != getpass.getpass("Confirm passphrase: "):
                parser.error("passphrases differ")
            print(issue(args.new_folder, password.encode()))
        elif args.action == "fingerprint":
            der = ssl.PEM_cert_to_DER_cert(args.certificate.read_text(encoding="ascii").strip())
            print(hashlib.sha256(der).hexdigest())
        else:
            share = CompanionProvider.from_file(args.config).files(args.device)
            count = share.push(args.file) if args.action == "push" else share.pull(args.file)
            print(f"{count} bytes verified")
    except (ValueError, OSError, ImportError):
        parser.error(
            "operation failed, check local credentials, file, and permissions before retrying"
        )


if __name__ == "__main__":
    main()
