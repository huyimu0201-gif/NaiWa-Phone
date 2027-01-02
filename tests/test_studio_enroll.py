# SPDX-License-Identifier: Apache-2.0
"""Companion GUI enrollment with ephemeral keys and an in-process loopback handset."""

import base64
import hashlib
import json
import os
import secrets
import socket
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import test_companion as simulated
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding

from naiwa.companion import CompanionProvider
from naiwa.contract import Fault, validated
from naiwa.demo import DemoProvider
from naiwa.desktop import Desktop
from naiwa.gateway import Gateway
from naiwa.pool import Pool
from naiwa.studio_enroll import Enrollment, _folder

ALIAS = "phone-1"
HOST = "192.168.10.7"


@pytest.fixture
def wizard(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("NAIWA_KEY_PHONE_1", raising=False)
    pool = Pool([])
    session = Enrollment(pool)
    yield session
    session.close()
    pool.close()


def _certificate(expired=False):
    secret = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "NaiWa Companion")])
    now = datetime.now(timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(secret.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=2))
        .not_valid_after(now + timedelta(hours=-1 if expired else 1))
    )
    return secret, builder.sign(secret, hashes.SHA256())


def _call(wizard, action, **fields):
    return wizard.handle({"action": action, **fields}, lambda: True)


def _wrap(challenge, secret):
    key = serialization.load_der_public_key(base64.b64decode(challenge["spki"]))
    sealed = key.encrypt(
        secret,
        padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), challenge["id"].encode()),
    )
    return {"id": challenge["id"], "sealed": base64.b64encode(sealed).decode()}


def _unlock(wizard, secret=None, create=True, alias=ALIAS):
    challenge = _call(wizard, "challenge", alias=alias, create=create)
    sealed = _wrap(
        challenge, secret if secret is not None else secrets.token_bytes(24).hex().encode()
    )
    return _call(wizard, "unlock", **sealed)


def _save(wizard, session, pem):
    pin = _call(wizard, "inspect", id=session["id"], pem=pem)
    return {**session, **pin, "confirmed": True, "host": HOST, "port": 42961}


@pytest.mark.parametrize("update", [False, True])
def test_failed_enroll_restores_original_files_and_registration(wizard, monkeypatch, update):
    secret = secrets.token_urlsafe(24).encode()
    session = _unlock(wizard, secret)
    folder = _folder(ALIAS, False)
    pem = _certificate()[1].public_bytes(serialization.Encoding.PEM).decode()
    save = _save(wizard, session, pem)
    if update:
        _call(wizard, "save", **save)
        save = {**_unlock(wizard, secret, create=False), "confirmed": True, "port": 42962}
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    providers = wizard._pool.providers
    error = "companion_busy" if update else "service_closed"

    def fail(*args):
        assert (folder / "phone.crt").is_file() and (folder / "config.json").is_file()
        raise Fault(error)

    monkeypatch.setattr(wizard._pool, "enroll", fail)
    with pytest.raises(Fault, match=error):
        _call(wizard, "save", **save)
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    assert wizard._pool.providers == providers


def test_enroll_rollback_never_overwrites_a_concurrent_edit(wizard, monkeypatch):
    session = _unlock(wizard)
    folder = _folder(ALIAS, False)
    pem = _certificate()[1].public_bytes(serialization.Encoding.PEM).decode()

    def edit(*args):
        (folder / "config.json").write_bytes(b"intervening edit")
        raise Fault("service_closed")

    monkeypatch.setattr(wizard._pool, "enroll", edit)
    with pytest.raises(Fault):
        _call(wizard, "save", **_save(wizard, session, pem))
    assert (folder / "config.json").read_bytes() == b"intervening edit"
    assert not (folder / "phone.crt").exists()


def test_enroll_to_real_loopback_mtls_then_unlock(wizard, tmp_path, monkeypatch, capsys):
    secret = secrets.token_urlsafe(24).encode()
    session = _unlock(wizard, secret)
    folder = _folder(ALIAS, False)
    assert set(session) == {"id", "desktop"}
    exported = _call(wizard, "export", id=session["id"])
    assert exported == {"pem": (folder / "desktop.crt").read_text(encoding="ascii")}
    assert (
        hashlib.sha256(
            x509.load_pem_x509_certificate(exported["pem"].encode()).public_bytes(
                serialization.Encoding.DER
            )
        ).hexdigest()
        == session["desktop"]
    )
    assert (folder / "desktop.key").read_bytes().startswith(b"-----BEGIN ENCRYPTED ")
    assert not wizard._pool.providers
    lab = tmp_path / "loopback"
    lab.mkdir()
    (lab / "desktop.crt").write_bytes(exported["pem"].encode())
    monkeypatch.setattr(simulated, "_phone_identity", _certificate)
    with simulated.Phone(lab, secrets.token_urlsafe(20)) as server:
        start = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        start.start()
        connect = socket.create_connection

        def loopback(addr, *args, **kwargs):
            assert addr == (HOST, 42961)
            return connect(server.server_address, *args, **kwargs)

        monkeypatch.setattr(socket, "create_connection", loopback)
        try:
            save = _save(wizard, session, (lab / "phone.crt").read_text(encoding="ascii"))
            assert _call(wizard, "save", **save) == {"saved": True, "device": ALIAS}
            assert not server.received
            with pytest.raises(Fault, match="expired"):
                _call(wizard, "save", **save)
            target = {"device": ALIAS, "route": "secure", "virtual": False}
            with pytest.raises(Fault, match="companion_main_only"):
                wizard._pool.acquire(
                    "agent", validated("phone_connect", {**target, "virtual": True})
                )
            surface = wizard._pool.acquire("test", validated("phone_connect", target), human=True)
            try:
                assert surface.target.route == "secure" and surface.endpoint.display == 0
                assert set(server.versions) == {"TLSv1.3"}
                assert not any(item["op"] == "act" for item in server.received)
            finally:
                wizard._pool.release("test", surface)
        finally:
            server.shutdown()
            start.join(2)
        assert not server.failures
    assert "NAIWA_KEY_PHONE_1" not in os.environ
    assert all(secret not in file.read_bytes() for file in folder.iterdir())
    assert secret.decode() not in str(capsys.readouterr())
    config = folder / "config.json"
    assert json.loads(config.read_bytes())["devices"][0]["host"] == HOST
    with pytest.raises(Fault, match="alias_exists"):
        _unlock(wizard)
    with pytest.raises(Fault, match="enroll_invalid"):
        _unlock(wizard, secrets.token_urlsafe(24).encode(), create=False)
    reopened = _unlock(wizard, secret, create=False)
    assert reopened["host"] == HOST and reopened["phone"] == save["phone"]
    assert reopened["desktop"] == save["desktop"]
    assert _call(wizard, "save", **{**reopened, "host": "10.8.9.2"}, confirmed=True)["saved"]
    assert len(wizard._pool.providers) == 1
    assert json.loads(config.read_bytes())["devices"][0]["host"] == "10.8.9.2"
    monkeypatch.setenv("NAIWA_KEY_PHONE_1", secret.decode())
    assert isinstance(CompanionProvider.from_file(config), CompanionProvider)


def test_no_paths_demo_replays_or_expired_drafts(wizard, tmp_path, monkeypatch):
    demo = Enrollment(Pool([DemoProvider()]))
    with pytest.raises(Fault, match="real_only"):
        _unlock(demo)
    for alias in ("", "../phone-1", "phone-01", "phone-2:aux", "phone-1.", "user", "phone-３"):
        with pytest.raises(Fault, match="invalid_companion_alias"):
            _unlock(wizard, alias=alias)
    with pytest.raises(Fault, match="invalid_local_request"):
        _call(wizard, "challenge", alias=ALIAS, create=True, path=str(tmp_path))
    with pytest.raises(Fault, match="invalid_local_request"):
        _call(wizard, "unlock", id="a" * 64, password=secrets.token_urlsafe(24))
    challenge = _call(wizard, "challenge", alias=ALIAS, create=True)
    sealed = _wrap(challenge, b"x" * 15)
    with pytest.raises(Fault, match="enroll_invalid"):
        _call(wizard, "unlock", **sealed)
    with pytest.raises(Fault, match="expired"):
        _call(wizard, "unlock", **sealed)
    session = _unlock(wizard)
    with pytest.raises(Fault, match="invalid_local_request"):
        _call(wizard, "export", id=session["id"], path="desktop.key")
    wizard._expires = 0
    wizard.sweep()
    assert wizard._draft is None and wizard._pending is None
    with pytest.raises(Fault, match="expired"):
        _call(wizard, "export", id=session["id"])
    if os.name == "nt":
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / ".." / "elsewhere"))
    else:
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / ".." / "elsewhere"))
    with pytest.raises(Fault, match="enroll_invalid"):
        _call(wizard, "challenge", alias=ALIAS, create=True)


def test_pin_replacement_and_confirmed_address_checks(wizard):
    session = _unlock(wizard)
    folder = _folder(ALIAS, False)
    pem = _certificate()[1].public_bytes(serialization.Encoding.PEM).decode()
    bad = _certificate(expired=True)[1].public_bytes(serialization.Encoding.PEM).decode()
    for value in ("garbage", pem * 2, bad, pem + "suffix", (folder / "desktop.crt").read_text()):
        with pytest.raises(Fault, match="enroll_invalid"):
            _call(wizard, "inspect", id=session["id"], pem=value)
    save = _save(wizard, session, pem)
    for field, forged in (
        ("id", "f" * 64),
        ("desktop", "a" * 64),
        ("phone", save["phone"][:12]),
        ("phone", save["desktop"]),
        ("confirmed", False),
        ("confirmed", 1),
        ("host", "8.8.8.8"),
        ("host", "127.0.0.1"),
        ("host", "localhost"),
        ("host", "10.0.0.1:42961"),
        ("port", 1),
        ("port", 65536),
        ("port", True),
    ):
        with pytest.raises(Fault):
            _call(wizard, "save", **{**save, field: forged})
    assert not (folder / "config.json").exists() and not wizard._pool.providers
    _save(wizard, session, _certificate()[1].public_bytes(serialization.Encoding.PEM).decode())
    with pytest.raises(Fault, match="pin_mismatch"):
        _call(wizard, "save", **save)
    config = folder / "config.json"
    config.write_bytes(b"intervening edit")
    with pytest.raises(Fault, match="identity_changed"):
        _call(wizard, "save", **save)
    assert config.read_bytes() == b"intervening edit" and not wizard._pool.providers


def test_desktop_certificate_changed_or_hard_linked_after_review(wizard):
    session = _unlock(wizard)
    folder = _folder(ALIAS, False)
    pem = _certificate()[1].public_bytes(serialization.Encoding.PEM)
    save = _save(wizard, session, pem.decode())
    os.link(folder / "desktop.key", folder / "other.key")
    with pytest.raises(Fault, match="enroll_invalid"):
        _call(wizard, "save", **save)
    (folder / "other.key").unlink()
    (folder / "desktop.crt").write_bytes(pem)
    with pytest.raises(Fault, match="identity_changed"):
        _call(wizard, "save", **save)
    assert not wizard._pool.providers and not (folder / "config.json").exists()


def test_desktop_does_not_follow_modified_config_or_rebind_a_phone(wizard):
    password = secrets.token_urlsafe(24).encode()
    session = _unlock(wizard, password)
    pem = _certificate()[1].public_bytes(serialization.Encoding.PEM).decode()
    _call(wizard, "save", **_save(wizard, session, pem))
    other = _unlock(wizard, alias="tablet-1")
    with pytest.raises(Fault, match="alias_exists"):
        _call(wizard, "save", **_save(wizard, other, pem))
    assert len(wizard._pool.providers) == 1
    config = _folder(ALIAS, False) / "config.json"
    data = json.loads(config.read_bytes())
    for name, invalid in (
        ("phone_cert", "../other.crt"),
        ("key_env", "NAIWA_KEY_OTHER"),
        ("client_key", "desktop.crt"),
        ("device", "tablet-1"),
    ):
        row = {**data["devices"][0], name: invalid}
        config.write_text(json.dumps({"devices": [row]}), encoding="ascii")
        with pytest.raises(Fault, match="enroll_invalid"):
            _unlock(wizard, password, create=False)
        assert json.loads(config.read_bytes()) == {"devices": [row]}


def test_desktop_bridge_requires_the_owner_and_a_live_request(wizard):
    desktop = Desktop(Gateway(wizard._pool))
    request = {"action": "challenge", "alias": ALIAS, "create": True}
    command = {"op": "enroll_companion", "request": request}
    cancel = threading.Event()
    cancel.set()
    try:
        with pytest.raises(Fault, match="client_disconnected"):
            desktop.command(command, cancel=cancel)
        with pytest.raises(Fault, match="invalid_local_request"):
            desktop.command({**command, "path": "phone.crt"})
        with pytest.raises(Fault):
            desktop.gateway.client().call("enroll_companion", request)
        assert set(desktop.command(command)) == {"id", "spki"}
        assert not desktop.status()["tasks"]
    finally:
        desktop.close()
