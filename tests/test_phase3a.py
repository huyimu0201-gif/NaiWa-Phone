# SPDX-License-Identifier: Apache-2.0
"""Paired owner/Agent cases and revocation while a JPEG is being painted."""

import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from PIL import Image

from naiwa.contract import Fault
from naiwa.demo import READER, DemoProvider
from naiwa.desktop import Desktop
from naiwa.engine.input import _display_tasks
from naiwa.engine.scrcpy import Settings
from naiwa.gateway import Gateway
from naiwa.pool import Pool
from naiwa.safety import Scene
from naiwa.safety.payment import payment_screen


@pytest.fixture
def lab(tmp_path):
    pool = Pool([DemoProvider()], notify=lambda _: None, approval_seconds=3)
    gateway = Gateway(pool, audit_dir=tmp_path)
    desktop = Desktop(gateway)
    client = gateway.client()
    client.identify("Muse Code")
    screen = desktop.command({"op": "open", "options": {"virtual": False}})
    page = client.call("phone_connect", {"virtual": False})
    state = pool.device(screen["device"])
    surface = state.surfaces[False]
    try:
        yield desktop, client, surface, page
    finally:
        client.disconnect()
        desktop.close()
        pool.close()


@pytest.mark.parametrize("mode", ["strict", "payments-only"])
@pytest.mark.parametrize(
    "field,label",
    [
        ("text", "输入支付密码"),
        ("state_description", "付款密码"),
        ("error", "支付密码"),
        ("desc", "x" * 300 + "payment password"),
    ],
)
def test_payment_transition_no_ref_no_image_no_action_but_owner_can_tap(
    lab, monkeypatch, field, label, mode
):
    desktop, client, surface, page = lab
    desktop.gateway.approval.select(mode)
    ep = surface.endpoint
    stale = client.call("phone_step")["controls"][1]["ref"]
    snapshot = ep.snapshot

    def payment():
        raw = snapshot()
        raw["nodes"][0][field] = label
        return raw

    monkeypatch.setattr(ep, "snapshot", payment)
    for name, fields in [
        ("phone_click", {"ref": stale}),
        ("phone_key", {"name": "back"}),
        ("phone_launch", {"package": READER}),
        ("phone_text", {"text": "foo"}),
    ]:
        with pytest.raises(Fault, match="payment_blocked"):
            client.call(name, {"session": page["session"], **fields})
    assert client.call("phone_step")["controls"] == []
    assert client.call("phone_elements")["items"] == []
    shot = client.call("phone_see")
    assert shot["reason_code"] == "payment" and not shot["buttons"]
    assert Image.open(io.BytesIO(shot["jpeg"])).getbbox() is None
    assert not ep.actions and not desktop.status()["pending"]
    state = desktop.command({"op": "takeover", "device": page["device"]})
    assert desktop.command(
        dict(
            op="input",
            device=page["device"],
            virtual=False,
            epoch=state["epoch"],
            stream=surface.video.stream,
            generation=surface.video.generation,
            action="tap",
            arguments=dict(x=100, y=260, width=360, height=640),
        )
    )["dispatched"]
    assert ep.actions == ["tap"] and not client.can_publish(page["session"])


def test_payment_distinguishes_prompts_from_navigation_prices_and_drafts():
    assert not payment_screen(
        dict(
            package="com.eg.android.AlipayGphone",
            nodes=[
                {"text": "微信支付"},
                {"text": "钱包"},
                {"text": "¥23.50"},
                {"editable": True, "text": "确认付款"},
            ],
        )
    )
    assert payment_screen(dict(nodes=[{"text": "支付方式"}, {"text": "¥39.50"}]))
    assert payment_screen(
        dict(
            nodes=[
                {"text": "支付", "box": [45, 15, 80, 40]},
                {"text": "确认", "box": [5, 15, 45, 40]},
            ]
        )
    )
    assert payment_screen({"activity": "org.example.plugin.wallet.WalletPayUI"})


def test_default_elevated_permissions_approval_and_length_only_audit(lab):
    desktop, client, surface, page = lab
    token = page["session"]
    controls = client.call("phone_step")["controls"]
    camera = next(c for c in controls if c["label"] == "Allow camera")
    with ThreadPoolExecutor(1) as workers:
        action = workers.submit(
            client.call, "phone_click", {"session": token, "ref": camera["ref"], "wait_ms": 0}
        )
        deadline = time.monotonic() + 2
        while not desktop.status()["pending"] and time.monotonic() < deadline:
            time.sleep(0.01)
        (prompt,) = desktop.status()["pending"]
        assert prompt["reason"] == "permission" and not surface.endpoint.actions
        assert desktop.command(
            dict(op="decide", id=prompt["id"], device=prompt["device"], allow=True)
        )["accepted"]
        response = action.result(timeout=2)
    assert response["dispatched"] and not desktop.status()["pending"]
    focus = client.call("phone_step")["controls"][0]
    client.call("phone_click", {"session": token, "ref": focus["ref"]})
    phrase = "清风与山谷 2026 🐸"
    edit = client.call("phone_step", {"action": "text", "target": phrase, "session": token})
    assert edit["verified"] and surface.endpoint.value == phrase
    assert client.audit.rows[-1]["input_length"] == len(phrase)
    assert client.audit.rows[-1]["client"] == "muse"
    assert phrase not in client.audit.path.read_text(encoding="utf8") + client.audit.report()
    result = client.call("phone_launch", {"session": token, "package": READER})
    assert result["pageChanged"] and result["newTitle"] == "Reader"


def test_verify_gate_does_not_dispatch_third_write_without_explicit_observation(lab):
    _, client, surface, page = lab
    surface.endpoint.focused = True
    fields = {"session": page["session"], "name": "left", "wait_ms": 0}
    for _ in range(2):
        client.call("phone_step")
        result = client.call("phone_key", fields)
        assert not result["ready"] and not result["pageChanged"]
    assert result["verifyGate"] == "observe_again"
    with pytest.raises(Fault, match="verify_gate"):
        client.call("phone_key", fields)
    assert surface.endpoint.actions == ["key", "key"]
    client.call("phone_elements")
    assert client.call("phone_key", fields)["dispatched"]


@pytest.mark.parametrize("op", ["intercept", "takeover"])
def test_slow_image_dropped_and_authority_revoked_within_half_second(lab, monkeypatch, op):
    desktop, client, surface, page = lab
    entered, resume = threading.Event(), threading.Event()

    def paint(_):
        entered.set()
        assert resume.wait(3)
        return b"revoked"

    monkeypatch.setattr(Scene, "jpeg", paint)
    with ThreadPoolExecutor(1) as executor:
        reading = executor.submit(client.call, "phone_see")
        assert entered.wait(2)
        try:
            params = {"op": op, "device": page["device"]}
            if op == "intercept":
                params.update(
                    virtual=False,
                    stream=surface.video.stream,
                    generation=surface.video.generation,
                    epoch=surface.device.desktop_epoch,
                )
            start = time.monotonic()
            assert desktop.command(params)["human"]
            assert not client.can_publish(page["session"])
            assert time.monotonic() - start < 0.5
        finally:
            resume.set()
        with pytest.raises(Fault, match="human_control|stale_session"):
            reading.result(timeout=1)


def test_h264_limits_and_oem_fallback_are_display_scoped():
    device = SimpleNamespace(api=31)
    opts = Settings(False, "detail", "h264", 60).options(device)
    assert "max_size=1920" in opts and "video_bit_rate=7500000" in opts
    assert "max_size=0" in Settings(False, "detail", "h265").options(device)
    device.shell = lambda script, **_: (
        "unknown command"
        if script.startswith("cmd")
        else "Display #0\nActivityRecord{7 u0 org.example.home/.Home}\n"
        "Display #5\nActivityRecord{8 u0 org.example.reader/.Reader}\n"
    )
    _display_tasks(device, "com.huawei.calculator", 5)
    with pytest.raises(PermissionError, match="another_display"):
        _display_tasks(device, "org.example.home", 5)
