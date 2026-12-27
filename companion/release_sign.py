# SPDX-License-Identifier: Apache-2.0
"""Sign the pinned Companion APK with a maintainer credential, or verify it offline."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import os
import re
import subprocess
import tempfile
import urllib.request
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_STORED, BadZipFile, ZipFile

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12

if __package__:
    from . import build
else:
    import build

APK_NAME = "NaiWa-Companion-0.3.0.apk"
CERT_NAME = APK_NAME.removesuffix(".apk") + ".signer-sha256.txt"
UNSIGNED_SHA256 = "9c78d7533d43f99e23c8bb75b7a7bd38837eb1cb63bb13f68b0d311a5bff4d1b"
APKSIG_URL = (
    "https://dl.google.com/dl/android/maven2/com/android/tools/build/apksig/8.6.1/apksig-8.6.1.jar"
)
APKSIG_SHA256 = "c070ed1394629d74641aa0906f60b2ffa1ee77e6366a1f93437f59717b1aeb89"
APKSIG_CACHE = build.ROOT.parent / "dist/phase3c/tools/apksig-8.6.1.jar"
SECRETS = ("NAIWA_APK_KEYSTORE_B64", "NAIWA_APK_PASSWORD", "NAIWA_APK_CERT_SHA256")


def _identity(env: Mapping[str, str]):
    encoded, password, expected = (env.get(name, "") for name in SECRETS)
    if not any((encoded, password, expected)):
        return None
    if not all((encoded, password, expected)):
        raise ValueError("incomplete Companion signing configuration")
    if not re.fullmatch("[a-fA-F0-9]{64}", expected) or len(encoded) > 65536:
        raise ValueError("invalid Companion credential format")
    try:
        key, cert, chain = pkcs12.load_key_and_certificates(
            base64.b64decode(encoded, validate=True), password.encode()
        )
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ValueError("cannot unlock Companion signing identity") from None
    if (
        not isinstance(key, rsa.RSAPrivateKey)
        or key.key_size < 3072
        or cert is None
        or chain
        or key.public_key() != cert.public_key()
        or not cert.not_valid_before_utc <= datetime.now(timezone.utc) < cert.not_valid_after_utc
        or "@" in cert.subject.rfc4514_string()
    ):
        raise ValueError("invalid Companion signing identity")
    cert.verify_directly_issued_by(cert)
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    if fingerprint != expected.lower():
        raise ValueError("Companion certificate differs from the pinned fingerprint")
    return key, cert, fingerprint


def _apksig(path: Path | None, *, fetch: bool = False) -> bytes:
    source = path or APKSIG_CACHE
    download = fetch and path is None and not source.exists()
    if download:
        with urllib.request.urlopen(APKSIG_URL, timeout=45) as response:
            data = response.read(2 << 20)
    else:
        with source.open("rb") as stream:
            data = stream.read(2 << 20)
    if hashlib.sha256(data).hexdigest() != APKSIG_SHA256:
        raise ValueError("unexpected apksig 8.6.1 digest")
    if download:
        source.parent.mkdir(parents=True, exist_ok=True)
        with source.open("xb") as stream:
            stream.write(data)
    return data


def _unsigned() -> bytes:
    data = build.APK.read_bytes()
    if (
        hashlib.sha256(data).hexdigest() != UNSIGNED_SHA256
        or build.SUM.read_text("ascii").strip() != f"{UNSIGNED_SHA256}  {build.APK.name}"
    ):
        raise ValueError("unexpected unsigned Companion digest")
    build.verify(build.APK)
    return data


def _check_payload(original: bytes, signed: bytes) -> None:
    with ZipFile(io.BytesIO(original)) as before, ZipFile(io.BytesIO(signed)) as after:
        if (
            signed[after.start_dir - 16 : after.start_dir] != b"APK Sig Block 42"
            or sorted(before.namelist()) != sorted(after.namelist())
            or any(
                item.compress_type != ZIP_STORED
                or item.file_size != before.getinfo(item.filename).file_size
                or before.read(item.filename) != after.read(item)
                for item in after.infolist()
            )
        ):
            raise ValueError("Companion payload changed during signing")


def verify_release(output_dir: Path, apksig: Path | None = None) -> str:
    """Offline. Verify the same bytes against both apksig and the pinned unsigned payload."""
    try:
        with (output_dir / CERT_NAME).open("rb") as stream:
            digest = stream.read(66)
        if not re.fullmatch(rb"[a-f0-9]{64}\n", digest):
            raise ValueError("invalid Companion signer fingerprint")
        fingerprint = digest[:-1].decode("ascii")
        with (output_dir / APK_NAME).open("rb") as stream:
            package = stream.read((4 << 20) + 1)
        if len(package) > 4 << 20:
            raise ValueError("unexpected Companion size")
        _check_payload(_unsigned(), package)
        with tempfile.TemporaryDirectory(prefix="naiwa-verify-") as scratch:
            jar = Path(scratch) / "apksig.jar"
            jar.write_bytes(_apksig(apksig))
            apk = Path(scratch) / APK_NAME
            apk.write_bytes(package)
            build.run("java", "-cp", jar, "checks/CheckRelease.java", apk, fingerprint)
        return fingerprint
    except (BadZipFile, OSError, RuntimeError, subprocess.SubprocessError):
        raise ValueError("cannot verify signed Companion or pinned offline apksig") from None


def sign_release(output_dir: Path, apksig: Path | None = None) -> str | None:
    original = _unsigned()
    apk, marker = output_dir / APK_NAME, output_dir / CERT_NAME
    if os.path.lexists(apk) or os.path.lexists(marker):
        raise ValueError("use fresh Companion output paths")
    identity = _identity(os.environ)
    if identity is None:
        return None
    key, cert, fingerprint = identity
    jar_bytes = _apksig(apksig, fetch=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output_dir.resolve()) as scratch:
        folder = Path(scratch)
        unsigned = folder / "unsigned.apk"
        unsigned.write_bytes(original)
        jar = folder / "apksig.jar"
        jar.write_bytes(jar_bytes)
        # build.run strips NAIWA_* from child environments, and pipes the key to apksig.
        signed = build.sign_verified(folder, unsigned, jar, key, cert)
        _check_payload(original, signed.read_bytes())
        public = folder / CERT_NAME
        public.write_bytes(f"{fingerprint}\n".encode("ascii"))
        os.link(public, marker)
        try:
            os.link(signed, apk)
        except OSError:
            marker.unlink()
            raise
    return fingerprint


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--apksig", type=Path, help="Local apksig 8.6.1 JAR for offline use")
    parser.add_argument("--verify", action="store_true", help="Check a release offline, no key")
    args = parser.parse_args()
    try:
        action = verify_release if args.verify else sign_release
        fingerprint = action(args.output_dir, args.apksig)
        if fingerprint is None:
            print("Verified unsigned Companion. No signing secrets, skipping signed APK.")
            return
        print("Companion signer SHA-256", fingerprint)
        print("Signed APK SHA-256", build.digest(args.output_dir / APK_NAME))
    except ValueError as error:
        parser.error(str(error))
    except (
        BadZipFile,
        OSError,
        TypeError,
        InvalidSignature,
        UnsupportedAlgorithm,
        subprocess.SubprocessError,
    ):
        parser.error("Companion check failed, verify credentials, output directory, JDK and apksig")


if __name__ == "__main__":
    main()
