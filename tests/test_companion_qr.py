# SPDX-License-Identifier: Apache-2.0
"""Actual QR matrices, the APK's Java TLS implementation and a loopback-only LAN."""

import base64
import hashlib
import json
import secrets
import shutil
import socket
import ssl
import struct
import subprocess
import time
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from test_companion import _read
from test_studio_enroll import ALIAS, HOST, _call, _certificate, _save, _unlock

from naiwa import studio_enroll
from naiwa.companion import CompanionProvider, invite, lan
from naiwa.companion.__main__ import issue
from naiwa.companion.transport import client_context
from naiwa.contract import Fault
from naiwa.pool import Pool

LAN = lan.Adapter(3, "Wi-Fi", "192.168.10.4", 71, True, b"network")
LOOP = "127.0.0.1"


@pytest.fixture
def wizard(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    with closing(Pool([])) as pool, closing(studio_enroll.Enrollment(pool)) as enroll:
        yield enroll


def test_network_filter_and_unforced_return_route(monkeypatch):
    ethernet = replace(LAN, index=4, kind=6, name="Ethernet")
    virtual = replace(ethernet, index=5, hardware=False, name="vEthernet (LAN)")
    rejected = [
        replace(LAN, host=host)
        for host in (
            "0.0.0.0",
            LOOP,
            "169.254.1.2",
            "224.0.0.1",
            "8.8.8.8",
            "::1",
            "fc00::1",
            "100.64.0.1",
        )
    ]
    rejected.extend(
        [
            replace(LAN, up=False),
            replace(LAN, kind=131),
            replace(LAN, tunnel=True),
            replace(virtual, name="Clash TUN"),
            replace(virtual, kind=23),
        ]
    )
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:7890")
    monkeypatch.setattr(lan, "adapters", lambda: [*rejected, virtual, ethernet, LAN])
    assert lan.candidates() == [LAN, ethernet, virtual]
    for route in [(5, LAN.host), (3, "10.0.0.1")]:
        monkeypatch.setattr(lan, "best_route", lambda peer: route)
        with pytest.raises(Fault, match="route_conflict"):
            lan.select(LAN.key, HOST)
    monkeypatch.setattr(lan, "best_route", lambda peer: (3, LAN.host))
    assert lan.select(LAN.key, HOST) == LAN
    with pytest.raises(Fault, match="network_changed"):
        lan.select(replace(LAN, network=b"other").key)


@pytest.fixture
def local_lan(monkeypatch):
    """Only translate physical socket addresses. Wire messages, TLS and pins are real."""
    listen = invite._listen
    connect = socket.create_connection
    payloads = []
    matrix = invite.matrix

    def capture(text, **kwargs):
        payloads.append(text)
        return matrix(text, **kwargs)

    class Listener:
        def __init__(self, host):
            assert host == LAN.host
            self.sock = listen(LOOP)

        def __getattr__(self, name):
            return getattr(self.sock, name)

        def accept(self):
            conn, (_, port) = self.sock.accept()
            return conn, (HOST, port)

    def reverse(address, timeout, source_address):
        assert address[0] == HOST and source_address == (LAN.host, 0)
        return connect((LOOP, address[1]), timeout)

    monkeypatch.setattr(lan, "adapters", lambda: [LAN])
    monkeypatch.setattr(lan, "best_route", lambda host: (LAN.index, LAN.host))
    monkeypatch.setattr(invite, "_listen", Listener)
    monkeypatch.setattr(invite, "matrix", capture)
    monkeypatch.setattr(socket, "create_connection", reverse)
    return payloads


def _start(wizard, identity):
    return _call(wizard, "invite", id=identity["id"], network=LAN.key)


def _wait(wizard, job, *phases):
    deadline = time.monotonic() + 10
    while True:
        result = _call(wizard, "poll", session=job["session"])
        assert "matrix" not in result
        if result["phase"] in phases:
            return result
        if time.monotonic() > deadline or result["phase"] in invite.TERMINAL:
            pytest.fail("unexpected enrollment state " + str(result.get("error", result["phase"])))
        time.sleep(0.025)


def test_matrix_decodes_with_independent_reader(wizard, local_lan):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    job = _start(wizard, _unlock(wizard))
    assert 89 <= job["seconds"] <= 90 and len(job["matrix"]) == 41
    cells = np.array(
        [[0 if c == "1" else 255 for c in row] for row in job["matrix"]], dtype="uint8"
    )
    image = np.pad(cells, 4, constant_values=255).repeat(8, axis=0).repeat(8, axis=1)
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(image)
    assert decoded == local_lan[-1] and decoded.startswith("NWP1")
    assert len(decoded) == 124 and decoded not in json.dumps(job)


@pytest.mark.parametrize("end", ["cancel", "expire", "network", "close", "heartbeat"])
def test_session_invalidation_and_no_credential_replay(wizard, local_lan, monkeypatch, end):
    identity = _unlock(wizard)
    job = _start(wizard, identity)
    old = wizard._invite
    if end == "cancel":
        _call(wizard, "cancel", session=job["session"])
    if end == "expire":
        old.deadline = time.monotonic() - 1
    if end == "heartbeat":
        old.last -= 7
    if end == "network":
        monkeypatch.setattr(lan, "adapters", lambda: [])
    if end == "close":
        wizard.close()
    if end != "close":
        _wait(wizard, job, "expired", "cancelled", "failed")
    assert old._closed.is_set() and not wizard._pool.providers
    if end == "cancel":
        new = _start(wizard, identity)
        assert new["session"] != job["session"]
        a, b = [invite.QR.unpack(base64.b64decode(s[4:])) for s in local_lan]
        assert a[0] != b[0] and a[-1] != b[-1] and a[-2] != b[-2]
        with pytest.raises(Fault):
            _call(wizard, "approve", session=job["session"], code="000000")


def test_busy_before_any_publication(wizard, local_lan, monkeypatch):
    secret = secrets.token_hex(16).encode()
    identity = _unlock(wizard, secret)
    pem = _certificate()[1].public_bytes(serialization.Encoding.PEM).decode()
    _call(wizard, "save", **_save(wizard, identity, pem))
    target = _unlock(wizard, secret, False)
    wizard._pool._tracks[ALIAS] = ("companion", 1)
    monkeypatch.setattr(studio_enroll, "_publish", lambda *a: pytest.fail("published while busy"))
    with pytest.raises(Fault, match="companion_busy"):
        _start(wizard, target)
    with pytest.raises(Fault, match="companion_busy"):
        _call(wizard, "save", **{**target, "confirmed": True, "host": "10.0.1.3"})
    assert not local_lan


@pytest.fixture(scope="module")
def java_classes(tmp_path_factory):
    if not shutil.which("javac"):
        pytest.skip("JDK required")
    classes = tmp_path_factory.mktemp("pair-jvm")
    module = Path(__file__).resolve().parents[1] / "companion"
    source = module / "src/io/naiwa/companion"
    subprocess.run(
        [
            "javac",
            "-encoding",
            "UTF-8",
            "-proc:none",
            "-d",
            classes,
            *(source / (name + ".java") for name in ("PairProtocol", "PairingChecks", "PinnedTls")),
            module / "checks/PairLoopback.java",
        ],
        check=True,
        timeout=45,
    )
    return classes


def _utf(text):
    return struct.pack(">H", len(text)) + text.encode()


def _handset(classes, scenario, qr, phone):
    password = secrets.token_hex(16)
    store = pkcs12.serialize_key_and_certificates(
        b"phone", *phone, None, serialization.BestAvailableEncryption(password.encode())
    )
    proc = subprocess.Popen(
        ["java", "-cp", classes, "io.naiwa.companion.PairLoopback", scenario],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    proc.stdin.write(_utf(qr) + _utf(password) + struct.pack(">I", len(store)) + store)
    proc.stdin.flush()
    return proc


@pytest.mark.integration
@pytest.mark.parametrize(
    "scenario",
    ["success", "wrong-pin", "wrong-token", "wrong-client", "refuse", "bad-code", "crash", "lost"],
)
def test_apk_handshake_and_durable_receipts(wizard, local_lan, java_classes, scenario, tmp_path):
    secret = secrets.token_hex(16).encode()
    identity = _unlock(wizard, secret)
    folder = wizard._draft.folder
    job = _start(wizard, identity)
    phone = _certificate()
    qr = local_lan[-1]
    with _handset(java_classes, scenario, qr, phone) as proc:
        try:
            if scenario in ("wrong-token", "wrong-pin"):
                assert _wait(wizard, job, "failed")["error"] in (
                    "companion_pin_mismatch",
                    "companion_scan_failed",
                )
            else:
                check = _wait(wizard, job, "compare")
                assert proc.stdout.readline().strip().decode() == check["code"]
                assert not check["approved"] and not wizard._pool.providers
                port = invite.QR.unpack(base64.b64decode(qr[4:]))[2]
                with closing(socket.socket()) as second:
                    second.settimeout(0.4)
                    assert second.connect_ex((LOOP, port)) != 0
                if scenario == "wrong-client":
                    other = tmp_path / "other"
                    issue(other, secret)
                    wizard._draft.context = client_context(
                        other / "desktop.crt", other / "desktop.key", secret
                    )
                if scenario == "bad-code":
                    with pytest.raises(Fault, match="pin_mismatch"):
                        _call(wizard, "approve", session=job["session"], code="abcdef")
                else:
                    _call(wizard, "approve", session=job["session"], code=check["code"])
                    assert _wait(wizard, job, "compare")["approved"]
                    assert not (folder / "phone.crt").exists()
                proc.stdin.write(bytes([scenario not in ("refuse", "bad-code")]))
                proc.stdin.flush()
            output, _ = proc.communicate(timeout=15)
            assert proc.returncode == 0
        finally:
            if proc.poll() is None:
                proc.kill()
    if scenario != "success":
        phase = "pending" if scenario in ("crash", "lost") else "failed"
        _wait(wizard, job, phase)
        assert not wizard._pool.providers
        assert all(
            not (folder / name).exists() for name in ("phone.crt", "config.json", "pairing.receipt")
        )
        if scenario == "lost":
            assert output.splitlines() == [b"STAGED", b"STOP"]
            _recover(wizard, secret, phone, folder, tmp_path)
        return
    assert output.splitlines() == [b"STAGED", b"DONE"]
    _wait(wizard, job, "paired")
    assert len(wizard._pool.providers) == 1
    assert json.loads((folder / "config.json").read_bytes())["devices"][0]["host"] == HOST
    receipt = json.loads((folder / "pairing.receipt").read_bytes())
    assert receipt["state"] == "done" and receipt["desktop"] == identity["desktop"]
    assert all(qr.encode() not in path.read_bytes() for path in folder.iterdir())
    unlocked = _unlock(wizard, secret, False)
    assert unlocked["verified"] is True
    assert _call(wizard, "reconnect", id=unlocked["id"]) == {"device": ALIAS, "saved": True}
    unlocked = _unlock(wizard, secret, False)
    with pytest.raises(Fault):
        _call(wizard, "forget", id=unlocked["id"], confirmed=False)
    assert _call(wizard, "forget", id=unlocked["id"], confirmed=True) == {"forgotten": True}
    assert not wizard._pool.providers
    assert {p.name for p in folder.iterdir()} == {"desktop.crt", "desktop.key"}


def _recover(wizard, secret, phone, folder, tmp_path):
    wizard.close()
    pool = Pool([])
    session = studio_enroll.Enrollment(pool)
    try:
        unlocked = _unlock(session, secret, False)
        assert unlocked["pending"] and "verified" not in unlocked
        with pytest.raises(Fault, match="recovery_required"):
            _start(session, unlocked)
        row = json.loads((folder / "pairing.pending").read_bytes())
        tx = bytes.fromhex(row["tx"])
        with closing(socket.socket()) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((LOOP, row["port"]))
            listener.listen(1)
            listener.settimeout(5)
            server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.minimum_version = ssl.TLSVersion.TLSv1_3
            server.verify_mode = ssl.CERT_REQUIRED
            server.load_verify_locations(cafile=folder / "desktop.crt")
            server.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
            password = secrets.token_hex(16)
            chain = tmp_path / "temporary"
            chain.write_bytes(
                phone[1].public_bytes(serialization.Encoding.PEM)
                + phone[0].private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.BestAvailableEncryption(password.encode()),
                )
            )
            server.load_cert_chain(chain, password=password)
            job = _call(session, "resume", id=unlocked["id"], network=LAN.key)
            assert "matrix" not in job
            with listener.accept()[0] as raw, server.wrap_socket(raw, server_side=True) as sock:
                assert hashlib.sha256(sock.getpeercert(True)).hexdigest() == unlocked["desktop"]
                for op, ack in [
                    (b"VRFY", b"RDY!"),
                    (b"CMIT", b"STOR"),
                    (b"ACK!", b"DONE"),
                    (b"LIVE", b"BOTH"),
                ]:
                    assert _read(sock, 36) == op + tx
                    assert not pool.providers
                    sock.sendall(ack + tx)
            _wait(session, job, "paired")
        assert (folder / "pairing.receipt").is_file() and not (folder / "pairing.pending").exists()
        assert len(pool.providers) == 1
    finally:
        session.close()
        pool.close()


@pytest.mark.integration
@pytest.mark.parametrize("failure", ["different-phone", "changed-network", "lost", "disk", "pool"])
def test_repair_failure_preserves_the_previous_address_and_registration(
    wizard, local_lan, java_classes, monkeypatch, failure
):
    secret = secrets.token_hex(16).encode()
    identity = _unlock(wizard, secret)
    folder = wizard._draft.folder
    phone = _certificate()
    previous = _save(wizard, identity, phone[1].public_bytes(serialization.Encoding.PEM).decode())
    _call(wizard, "save", **{**previous, "host": "10.1.1.4"})
    providers = wizard._pool.providers
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    unlocked = _unlock(wizard, secret, False)
    job = _start(wizard, unlocked)
    real_publish = studio_enroll._publish

    def publish(path, expected, content):
        if path.name == "pairing.receipt":
            raise OSError()
        real_publish(path, expected, content)

    def busy(*args):
        raise Fault("companion_busy")

    if failure == "disk":
        monkeypatch.setattr(studio_enroll, "_publish", publish)
    if failure == "pool":
        monkeypatch.setattr(wizard._pool, "enroll", busy)
    if failure == "different-phone":
        phone = _certificate()
    with _handset(java_classes, failure, local_lan[-1], phone) as proc:
        try:
            if failure == "different-phone":
                assert _wait(wizard, job, "failed")["error"] == "companion_identity_changed"
            else:
                check = _wait(wizard, job, "compare")
                assert proc.stdout.readline().decode().strip() == check["code"]
                _call(wizard, "approve", session=job["session"], code=check["code"])
                if failure == "changed-network":
                    monkeypatch.setattr(lan, "adapters", lambda: [])
                    assert _wait(wizard, job, "failed")["error"] == "companion_network_changed"
                proc.stdin.write(bytes([1]))
                proc.stdin.flush()
            proc.communicate(timeout=12)
            assert proc.returncode == 0
        finally:
            if proc.poll() is None:
                proc.kill()
    if failure in ("lost", "disk", "pool"):
        _wait(wizard, job, "pending")
        with pytest.raises(Fault, match="recovery_required"):
            _call(wizard, "reconnect", id=unlocked["id"])
        _call(wizard, "discard", id=unlocked["id"])
    assert wizard._pool.providers == providers
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


@pytest.mark.parametrize("prior,cut", [(False, 1), (False, 2), (False, 3), (True, 2), (True, 3)])
def test_restart_can_undo_only_our_interrupted_publication(wizard, prior, cut, monkeypatch):
    secret = secrets.token_hex(16).encode()
    identity = _unlock(wizard, secret)
    folder = wizard._draft.folder
    phone = _certificate()[1].public_bytes(serialization.Encoding.PEM)
    pin = _call(wizard, "inspect", id=identity["id"], pem=phone.decode())["phone"]
    desktop = identity["desktop"]
    if prior:
        (folder / "phone.crt").write_bytes(phone)
        (folder / "config.json").write_bytes(
            studio_enroll._configuration(ALIAS, "10.1.2.3", invite.PORT)
        )
        (folder / "pairing.receipt").write_bytes(
            studio_enroll._confirmation(desktop, pin, "aa" * 32)
        )
    before = {f.name: f.read_bytes() for f in folder.iterdir()}
    draft = studio_enroll._snapshot(folder)
    receipt = before.get("pairing.receipt", b"")
    tx = "bb" * 32
    journal = dict(
        version=studio_enroll._version((*draft, receipt)),
        desktop=desktop,
        phone=phone.decode(),
        host=HOST,
        port=51111,
        tx=tx,
        state="received",
        config=base64.b64encode(draft[3]).decode(),
        receipt=base64.b64encode(receipt).decode(),
    )
    (folder / "pairing.pending").write_bytes(json.dumps(journal).encode())
    target = [
        ("phone.crt", phone),
        ("config.json", studio_enroll._configuration(ALIAS, HOST, invite.PORT)),
        ("pairing.receipt", studio_enroll._confirmation(desktop, pin, tx)),
    ]
    for name, data in target[:cut]:
        (folder / name).write_bytes(data)
    if cut >= 2:
        monkeypatch.setenv("NAIWA_KEY_PHONE_1", secret.decode())
        with pytest.raises(ValueError, match="invalid companion configuration"):
            CompanionProvider.from_file(folder / "config.json")
    wizard.close()
    with closing(studio_enroll.Enrollment(wizard._pool)) as restarted:
        unlocked = _unlock(restarted, secret, False)
        assert unlocked["pending"] and not unlocked.get("verified")
        if prior:
            path = folder / "config.json"
            path.write_bytes(studio_enroll._configuration(ALIAS, "10.2.3.4", invite.PORT))
            with pytest.raises(Fault, match="identity_changed"):
                _call(restarted, "discard", id=unlocked["id"])
            with pytest.raises(Fault, match="identity_changed"):
                _unlock(restarted, secret, False)
            path.write_bytes(target[1][1])
            unlocked = _unlock(restarted, secret, False)
        _call(restarted, "discard", id=unlocked["id"])
        assert {f.name: f.read_bytes() for f in folder.iterdir()} == before
        assert bool(_unlock(restarted, secret, False).get("verified")) == prior
        if prior:
            assert CompanionProvider.from_file(folder / "config.json").companion_aliases == {ALIAS}


@pytest.mark.integration
@pytest.mark.parametrize(
    "tamper",
    ["tampered-challenge", "tampered-commit", "tampered-desktop", "bad-magic"],
)
def test_pairing_commit_then_reveal_blocks_tampered_sas_and_delays_hello(java_classes, tamper):
    import select
    from datetime import datetime, timedelta, timezone

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    def desktop_cert():
        key, _ = _certificate()
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "NaiWa Desktop")])
        now = datetime.now(timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=True)
            .sign(key, hashes.SHA256())
        )
        der = cert.public_bytes(serialization.Encoding.DER)
        return der, hashlib.sha256(der).digest()

    context, pin = invite._server()
    sid, token = secrets.token_bytes(16), secrets.token_bytes(32)
    challenge = secrets.token_bytes(32)
    desktop_der, desktop_pin = desktop_cert()
    other_der, _ = desktop_cert()
    phone = _certificate()
    with closing(invite._listen(LOOP)) as listener:
        port = listener.getsockname()[1]
        payload = invite.QR.pack(
            sid, socket.inet_aton(LAN.host), port, int(time.time()) + 90, pin, token
        )
        qr = "NWP1" + base64.b64encode(payload).decode("ascii")
        listener.settimeout(5)
        with _handset(java_classes, tamper, qr, phone) as proc:
            try:
                raw, _ = listener.accept()
                with raw, context.wrap_socket(raw, server_side=True) as sock:
                    sock.settimeout(5)
                    # Phone must not reveal HELLO / nonce before receiving NWC1 commitment.
                    assert not select.select([sock], [], [], 0.15)[0]
                    commit = invite.commit_digest(sid, challenge, desktop_pin)
                    if tamper == "tampered-commit":
                        commit = bytes([commit[0] ^ 1]) + commit[1:]
                    if tamper == "bad-magic":
                        sock.sendall(b"NWD1" + commit)
                        # Phone aborts before ever sending HELLO.
                        assert sock.recv(4) == b""
                    else:
                        sock.sendall(b"NWC1" + commit)
                        header = _read(sock, invite.HELLO.size)
                        magic, got_sid, got_token, _, _, cert_len = invite.HELLO.unpack(header)
                        assert magic == b"NWP1" and got_sid == sid and got_token == token
                        _read(sock, cert_len)
                        sent_challenge = (
                            bytes([challenge[0] ^ 1]) + challenge[1:]
                            if tamper == "tampered-challenge"
                            else challenge
                        )
                        sent_desktop = other_der if tamper == "tampered-desktop" else desktop_der
                        alias = ALIAS.encode("ascii")
                        sock.sendall(
                            b"NWD1"
                            + sent_challenge
                            + bytes([len(alias)])
                            + alias
                            + struct.pack(">H", len(sent_desktop))
                            + sent_desktop
                        )
                output, _ = proc.communicate(timeout=10)
                assert proc.returncode == 0
                # Phone must reject on commitment mismatch before displaying any 6-digit SAS.
                assert output.splitlines() == [b"STOP"]
            finally:
                if proc.poll() is None:
                    proc.kill()
