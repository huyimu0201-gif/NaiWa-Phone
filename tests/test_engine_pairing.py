# SPDX-License-Identifier: Apache-2.0
"""No discovery or network activity, only fake ADB transcripts and in-memory QR tests."""

from __future__ import annotations

import hashlib
import re
from types import SimpleNamespace

import pytest

from naiwa.engine import Adb, AndroidProvider, EngineError, pairing, qr_matrix, qr_terminal
from naiwa.engine.pairing import address, services

_HOST = "192.0.2.24"
_PAIR = _HOST + ":31001"
_CONNECT = _HOST + ":31002"
_GUID = "adb-demo-identity"
_CODE = "12" + "34" + "56"


class PairingAdb(Adb):
    def __init__(self):
        self.calls = []
        self.name = "naiwa-fixture"
        self.device = ""
        self.identity = "sample-a"
        self.guid = _GUID
        self.reply = None
        self.mdns_enabled = True
        self.duplicate = False
        self.pair_inputs = []

    def run(self, *args, stdin=None, timeout=5):
        self.calls.append(args)
        if args == ("mdns", "services"):
            if not self.mdns_enabled:
                raise EngineError("adb_request_failed")
            out = (
                f"{self.name}\t_adb-tls-pairing._tcp.\t{_PAIR}\n"
                "unrelated\t_adb-tls-pairing._tcp.\t192.0.2.54:43900\n"
                "ignored\t_adb._tcp\t192.0.2.5:5555\n"
                "not-this-one\t_adb-tls-connect._tcp\t192.0.2.9:32345\n"
                f"{_GUID}\t_adb-tls-connect._tcp\t{_CONNECT}\n"
            )
            if self.duplicate:
                out += f"{_GUID}\t_adb-tls-connect._tcp\t192.0.2.91:39100\n"
            return out
        if args == ("pair", _PAIR):
            self.pair_inputs.append(stdin)
            if self.reply is not None:
                return self.reply
            return f"Enter pairing code: Successfully paired to {_PAIR} [guid={self.guid}]\n"
        if args == ("connect", _CONNECT):
            self.device = _CONNECT
            return "connected to " + _CONNECT
        if args == ("devices", "-l"):
            return f"{self.device} device transport_id:9" if self.device else ""
        if args[:3] == ("-t", "9", "shell") and "wm size" in args[-1]:
            return (
                f"ro.serialno={self.identity}\nro.build.version.sdk=35\nservice.adb.tls.port=31002"
            )
        raise AssertionError("unexpected network or device operation")


def test_qr_unique_only_matching_service_and_no_password_in_argv():
    fake = PairingAdb()
    owner = AndroidProvider(transport=fake)
    values = []

    def show(value):
        match = re.fullmatch(r"WIFI:T:ADB;S:(naiwa-[0-9a-f]{10});P:([A-Za-z0-9_-]{16});;", value)
        assert match
        fake.name = match[1]
        values.append(match[2])

    for _ in range(2):
        fake.device = ""
        result = owner.pair_qr(show)
        assert result["paired"] and result["connected"]
        assert result["device"].startswith("wifi-")
        assert all(s not in str(result) for s in [_HOST, _GUID, fake.name, values[-1]])
        assert values[-1] not in str(fake.calls)
        assert fake.pair_inputs[-1] == values[-1].encode("ascii") + b"\n"
    assert values[0] != values[1]
    assert [c for c in fake.calls if c[0] == "connect"] == [("connect", _CONNECT)] * 2


def test_code_reuses_only_same_guid_and_never_repeats_pairing():
    fake = PairingAdb()
    owner = AndroidProvider(transport=fake)
    result = owner.pair_code(_PAIR, _CODE)
    assert fake.pair_inputs == [_CODE.encode("ascii") + b"\n"]
    assert _CODE not in str(fake.calls)
    assert result["connected"] and _GUID not in str(result)
    fake.device = ""
    assert owner.reconnect(result["device"])
    assert len(fake.pair_inputs) == 1
    fake.identity = "sample-b"
    with pytest.raises(EngineError, match="wireless_identity_changed"):
        owner.reconnect(result["device"])
    assert len(fake.pair_inputs) == 1
    assert not owner.reconnect("unrecognized")


def test_connection_after_pairing_is_adopted_without_duplicate_address():
    fake = PairingAdb()
    fake.device = f"{_GUID}._adb-tls-connect._tcp."
    owner = AndroidProvider(transport=fake)
    assert owner.pair_code(_PAIR, _CODE)["connected"]
    assert all(arg[0] not in {"connect", "mdns"} for arg in fake.calls)


def test_explicit_connect_fallback_and_missing_mdns_produce_clear_results():
    fake = PairingAdb()
    fake.mdns_enabled = False
    provider = AndroidProvider(transport=fake)
    report = provider.pair_code(_PAIR, _CODE)
    assert report == {"paired": True, "connected": False, "reason": "connect_address_required"}
    assert provider.connect_wifi(_CONNECT)["connected"]
    assert provider.pair_code(_PAIR, _CODE, connect=_CONNECT)["connected"]
    count = len(fake.pair_inputs)
    for wrong in (_PAIR, "192.0.2.32:38899"):
        with pytest.raises(ValueError):
            provider.pair_code(_PAIR, _CODE, connect=wrong)
    assert len(fake.pair_inputs) == count


def test_pair_error_and_discovery_conflict_do_not_blindly_connect():
    fake = PairingAdb()
    provider = AndroidProvider(transport=fake)
    fake.reply = "error containing the PIN " + _CODE
    with pytest.raises(EngineError, match="^pairing_failed$"):
        provider.pair_code(_PAIR, _CODE)
    fake.reply = None
    fake.duplicate = True
    with pytest.raises(EngineError, match="ambiguous_wireless_service"):
        provider.pair_code(_PAIR, _CODE)
    assert not any(arg[0] == "connect" for arg in fake.calls)


def test_expired_qr_and_invalid_code_abort_before_pairing(monkeypatch):
    fake = PairingAdb()
    provider = AndroidProvider(transport=fake)
    for code in ("", "abc", "１２３４５６", _CODE + "\n"):
        with pytest.raises(ValueError):
            provider.pair_code(_PAIR, code)
    for duration in (0, -1, float("inf"), float("nan"), 301):
        with pytest.raises(ValueError):
            provider.pair_qr(lambda text: None, timeout=duration)
    ticks = iter([1.0, 3.0])
    monkeypatch.setattr(pairing, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    with pytest.raises(EngineError, match="expired"):
        provider.pair_qr(lambda text: None, timeout=1)
    assert not fake.calls


@pytest.mark.parametrize(
    "value",
    [
        "localhost:100",
        "192.0.2.5",
        "192.0.2.1:65536",
        "192.0.2.1:22;exit",
        "127.0.0.1:100",
        "-P",
        "224.0.0.1:4",
        "0.0.0.0:80",
        "[::1]:5037",
        "[fe80::1%unsafe]:9",
    ],
)
def test_peer_validation_and_no_legacy_discovery(value):
    with pytest.raises(ValueError):
        address(value)
    assert not services(f"demo _adb-tls-connect._tcp {value}\nlegacy _adb._tcp {_CONNECT}")


def test_ipv6_local_wireless_address():
    assert address("[fd00:0:0::a]:1234") == "[fd00::a]:1234"
    assert address("[fe80::1%3]:32000") == "[fe80::1%3]:32000"


def test_malformed_success_response_never_connects_a_different_phone():
    adb = PairingAdb()
    adb.reply = "Successfully paired to 192.0.2.88:43001 [guid=unknown]"
    provider = AndroidProvider(transport=adb)
    with pytest.raises(EngineError, match="invalid_pairing_reply"):
        provider.pair_code(_PAIR, _CODE)
    assert not any(args[0] == "connect" for args in adb.calls)


def test_named_and_ip_transport_merge_only_after_guid_and_identity_agree():
    adb = PairingAdb()
    adb.device = f"{_CONNECT} device transport_id:8\n{_GUID}._adb-tls-connect._tcp"

    class DuplicateAdb(PairingAdb):
        def run(self, *args, **kwargs):
            if args[:2] == ("-t", "8"):
                args = ("-t", "9", *args[2:])
            return super().run(*args, **kwargs)

    fake = DuplicateAdb()
    fake.device = adb.device
    provider = AndroidProvider(transport=fake)
    rows = provider.list_devices()
    assert len(rows) == 1 and rows[0]["state"] == "device"
    record = provider.registry.resolve(rows[0]["device"])
    assert record.entry.transport_id == 9 and record.guid == _GUID


@pytest.mark.parametrize(
    ("api", "address_text", "expected"),
    [
        (29, _CONNECT, "unverified_wireless"),
        (33, _CONNECT, "device"),
        (33, _HOST + ":5555", "unverified_wireless"),
        (35, "legacy._adb._tcp", "unverified_wireless"),
        (35, "sample._adb-tls-connect._tcp.", "device"),
    ],
)
def test_direct_wifi_routes_require_android_wireless_debugging(api, address_text, expected):
    class KnownPorts(PairingAdb):
        def run(self, *args, **kwargs):
            if args[:3] == ("-t", "9", "shell"):
                return (
                    f"ro.serialno=sample\nro.build.version.sdk={api}\n"
                    "service.adb.tcp.port=5555\nservice.adb.tls.port=31002"
                )
            return super().run(*args, **kwargs)

    adb = KnownPorts()
    adb.device = address_text
    adb.mdns_enabled = False
    owner = AndroidProvider(transport=adb)
    row = owner.list_devices()[0]
    assert row["state"] == expected
    if expected != "device":
        assert owner.checkup(row["device"])["checks"][0]["status"] == "blocked"


def test_qr_byte_mode_structure_and_golden_reference():
    text = "WIFI:T:ADB;S:naiwa-synthetic;P:Test_only;;"
    matrix = qr_matrix(text)
    assert len(matrix) == 29 and all(len(row) == 29 for row in matrix)
    assert all(type(v) is bool for row in matrix for v in row)
    assert matrix[0][:8] == [True] * 7 + [False]
    assert matrix[3][0:7] == [True, False, True, True, True, False, True]
    fingerprint = hashlib.sha256(bytes(cell for row in matrix for cell in row)).hexdigest()
    assert fingerprint == "64d62f5f9d8841543f250ebb35924a87ef4a21be36187286fc71445463894a07"
    output = qr_terminal(text)
    lines = re.sub(r"\x1b\[\d+m", "", output).splitlines()
    assert len(lines) == 37 and all(len(line) == 74 for line in lines)
    assert text not in output
    with pytest.raises(ValueError):
        qr_matrix("x" * 54)


def test_optional_independent_camera_decoder_without_saving_material():
    # Optional verification only. Neither package is part of the engine or its base install.
    cv = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    decoder = cv.QRCodeDetector()
    for length in (1, 17, 44, 50, 53):
        value = "QR-local-only-" * 4
        value = value[:length]
        pixels = np.pad(np.asarray(qr_matrix(value), dtype=np.uint8), 4)
        pixels = (255 - pixels * 255).repeat(10, axis=0).repeat(10, axis=1)
        assert decoder.detectAndDecode(pixels)[0] == value
