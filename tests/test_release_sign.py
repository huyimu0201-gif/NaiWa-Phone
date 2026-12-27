# SPDX-License-Identifier: Apache-2.0
"""No release credentials or phones required. Optional v3 checks use a disposable signer."""

import base64
import io
import os
import secrets
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12

from companion import release_sign as release
from naiwa import studio_install


@pytest.fixture(scope="module")
def credentials():
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Temporary test")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    password = secrets.token_hex(32)
    blob = pkcs12.serialize_key_and_certificates(
        b"test", key, cert, None, serialization.BestAvailableEncryption(password.encode())
    )
    return {
        "NAIWA_APK_KEYSTORE_B64": base64.b64encode(blob).decode("ascii"),
        "NAIWA_APK_PASSWORD": password,
        "NAIWA_APK_CERT_SHA256": cert.fingerprint(hashes.SHA256()).hex(),
    }


def test_no_secrets_verifies_original_without_fetching_or_reusing_files(monkeypatch, tmp_path):
    for name in release.SECRETS:
        monkeypatch.setenv(name, "")
    monkeypatch.setattr(release, "_apksig", lambda *a, **kw: pytest.fail("unexpected JAR"))
    assert release.sign_release(tmp_path) is None
    assert not list(tmp_path.iterdir())
    apk = tmp_path / release.APK_NAME
    apk.write_bytes(b"existing")
    with pytest.raises(ValueError, match="fresh"):
        release.sign_release(tmp_path)
    assert apk.read_bytes() == b"existing"
    monkeypatch.setattr(release.build, "APK", apk)
    with pytest.raises(ValueError, match="unsigned"):
        release.sign_release(tmp_path / "other")


def test_credential_requires_all_three_fields_and_correct_signer(credentials):
    assert release._identity(credentials)[2] == credentials["NAIWA_APK_CERT_SHA256"]
    for key in release.SECRETS:
        with pytest.raises(ValueError, match="incomplete"):
            release._identity({**credentials, key: ""})
    for key, bad in zip(release.SECRETS, ("invalid!", secrets.token_hex(32), "0" * 64)):
        with pytest.raises(ValueError) as exc:
            release._identity({**credentials, key: bad})
        assert bad not in str(exc.value)
        assert not any(value in str(exc.value) for value in credentials.values())


def test_bad_jar_is_not_used_or_cached(monkeypatch, tmp_path):
    cache = tmp_path / "test.jar"
    monkeypatch.setattr(release, "APKSIG_CACHE", cache)
    monkeypatch.setattr(release.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(b"bad"))
    with pytest.raises(ValueError, match="apksig"):
        release._apksig(None, fetch=True)
    assert not cache.exists()
    cache.write_bytes(b"bad")
    with pytest.raises(ValueError, match="apksig"):
        release._apksig(cache)


def test_offline_verifier_rejects_unpaired_or_unsigned_files(monkeypatch, tmp_path):
    monkeypatch.setattr(release, "_apksig", lambda *a, **kw: pytest.fail("unexpected JAR"))
    assert release.APK_NAME == studio_install.APK_NAME
    (tmp_path / release.APK_NAME).write_bytes(release.build.APK.read_bytes())
    with pytest.raises(ValueError):
        release.verify_release(tmp_path)
    (tmp_path / release.CERT_NAME).write_bytes(b"0" * 64 + b"\n")
    with pytest.raises(ValueError, match="payload"):
        release.verify_release(tmp_path)


def test_v3_sign_and_verify_without_any_persistent_key(monkeypatch, tmp_path, credentials):
    jar = Path(os.environ.get("APKSIG_JAR") or release.APKSIG_CACHE)
    if not jar.is_file():
        pytest.skip("set APKSIG_JAR to the pinned apksig 8.6.1 JAR for offline v3 checks")
    for name, value in credentials.items():
        monkeypatch.setenv(name, value)
    expected = credentials["NAIWA_APK_CERT_SHA256"]
    # Pytest retains tmp_path after the run. Discard the test-signed APK immediately.
    with tempfile.TemporaryDirectory(dir=tmp_path) as directory:
        out = Path(directory)
        assert release.sign_release(out, jar) == expected
        assert {item.name for item in out.iterdir()} == {release.APK_NAME, release.CERT_NAME}
        for name in release.SECRETS:
            monkeypatch.delenv(name)
        assert release.verify_release(out, jar) == expected
        monkeypatch.setenv("LOCALAPPDATA", directory)
        assert studio_install._signed_apk() == (out / release.APK_NAME).read_bytes()
        (out / release.CERT_NAME).write_bytes(b"0" * 64 + b"\n")
        with pytest.raises(ValueError):
            release.verify_release(out, jar)
