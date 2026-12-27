# SPDX-License-Identifier: Apache-2.0
"""Signing and enrollment checks generate only disposable, off-checkout identities."""

import os
import secrets
import stat
import tempfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes

from companion import sign
from naiwa.companion.__main__ import issue


def test_local_signer_is_encrypted_stable_and_exclusive():
    with tempfile.TemporaryDirectory(prefix="naiwa-sign-test-") as temp:
        base = Path(temp)
        folder = base / "identity"
        password = secrets.token_hex(32).encode()
        private, signer = sign.identity(folder, password, create=True)
        original = (folder / "signing.key").read_bytes()
        assert original.startswith(b"-----BEGIN ENCRYPTED ")
        assert private.key_size >= 3072
        assert private.public_key() == signer.public_key()
        if os.name != "nt":
            assert stat.S_IMODE(folder.stat().st_mode) == 0o700
            assert stat.S_IMODE((folder / "signing.key").stat().st_mode) == 0o600
        _, reload = sign.identity(folder, password, create=False)
        assert signer.fingerprint(hashes.SHA256()) == reload.fingerprint(hashes.SHA256())
        with pytest.raises(ValueError):
            sign.identity(folder, password + b"invalid", create=False)
        with pytest.raises(FileExistsError):
            sign.identity(folder, password, create=True)
        with pytest.raises(FileExistsError):
            sign.external(folder / "signing.key")
        assert (folder / "signing.key").read_bytes() == original
        other = base / "desktop"
        issue(other, password)
        (folder / "signing.crt").write_bytes((other / "desktop.crt").read_bytes())
        with pytest.raises(ValueError, match="identity"):
            sign.identity(folder, password, create=False)


def test_signing_and_pairing_reject_unsafe_locations_before_creating_secrets():
    password = secrets.token_hex(32).encode()
    for folder in (sign.PROJECT / "denied-identity", sign.PROJECT / ".." / "denied-parent"):
        with pytest.raises(ValueError):
            sign.identity(folder, password, create=True)
        with pytest.raises(ValueError):
            issue(folder, password)
    if os.name == "nt":
        remote = Path(r"\\not-local\identity")
        with pytest.raises(ValueError):
            sign.external(remote)
        with pytest.raises(ValueError):
            issue(remote, password)
    for invalid in (b"", password[:15], b"a" * 1024, password + b"\0"):
        with pytest.raises(ValueError, match="passphrase"):
            sign.identity(sign.PROJECT, invalid, create=True)


def test_local_signature_requires_verified_build_before_identity_is_created(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="naiwa-build-test-") as temp:
        root = Path(temp)
        invalid = root / "invalid.sha256"
        invalid.write_bytes(b"not the expected digest")
        monkeypatch.setattr(sign.build, "SUM", invalid)
        target = root / "new.apk"
        identity = root / "identity"
        with pytest.raises(ValueError, match="digest"):
            sign.sign(identity, target, invalid, secrets.token_hex(32).encode(), create=True)
        assert not target.exists() and not identity.exists()
