# SPDX-License-Identifier: Apache-2.0
"""Exercise the closed Studio command API, the production gate and real demo endpoints."""

import json
import queue
import threading
import time
from copy import deepcopy

import pytest

from naiwa.contract import CATALOG, Fault
from naiwa.demo import NOTES, READER, DemoProvider
from naiwa.desktop import Desktop
from naiwa.gateway import Gateway
from naiwa.playbooks import Library, bind, examples
from naiwa.pool import Pool
from naiwa.safety import Policy


@pytest.fixture
def studio(tmp_path):
    provider = DemoProvider(2)
    events = queue.Queue()
    pool = Pool([provider], notify=lambda p: events.put(p) if p else None, approval_seconds=3)
    desk = Desktop(Gateway(pool, audit_dir=tmp_path / "tasks"))
    rig = Rig(desk)
    rig.events = events
    rig.pane = rig.call("open", options={"device": "demo-1", "virtual": True})
    rig.phone = provider.opened[0]
    try:
        yield rig
    finally:
        desk.close()
        pool.close()


class Rig:
    def __init__(self, desktop):
        self.desk = desktop

    def call(self, op, **fields):
        return self.desk.command(dict(op=op, **fields))

    def frame(self):
        row = next(
            s for s in self.desk.status()["surfaces"] if s["virtual"] and s["device"] == "demo-1"
        )
        return dict(
            device="demo-1",
            virtual=True,
            epoch=row["epoch"],
            stream=row["video"]["stream"],
            generation=row["video"]["generation"],
        )

    def load(self, data):
        return self.call("playbook_import", content=json.dumps(data))["id"]

    def start(self, index=0, **override):
        book = self.call("playbook_list")["books"][index]
        fields = dict(
            **self.frame(),
            id=book["id"],
            confirm=True,
            mappings={},
            values={k: v["default"] for k, v in book["parameters"].items()},
        )
        self.run = self.call("playbook_start", **(fields | override))
        return self.run

    def request(self):
        return dict(
            **self.frame(),
            id=self.run["id"],
            revision=self.run["revision"],
            confirm=self.run["state"] == "confirm",
        )

    def wait(self):
        for _ in range(500):
            self.run = self.call("playbook_status", id=self.run["id"])
            if self.run["state"] != "working":
                return self.run
            time.sleep(0.01)
        pytest.fail("playbook worker did not settle")

    def advance(self):
        self.run = self.call("playbook_advance", **self.request())
        return self.wait()


def test_examples_end_to_end_and_no_replay(studio):
    books = studio.call("playbook_list")["books"]
    assert len(books) == 3 and all(b["official"] for b in books)
    assert not any("playbook" in tool for tool in CATALOG)
    for index, book in enumerate(books):
        run = studio.start(index)
        for i, step in enumerate(book["steps"]):
            old = studio.request()
            assert run["index"] == i
            if step["action"] == "confirm":
                assert run["state"] == "confirm"
                with pytest.raises(Fault, match="confirmation_required"):
                    studio.call("playbook_advance", **(old | {"confirm": False}))
            run = studio.advance()
            assert run["index"] == i + 1, run
            actions = studio.phone.actions.copy()
            with pytest.raises(Fault, match="stale_playbook"):
                studio.call("playbook_advance", **(old | studio.frame()))
            assert studio.phone.actions == actions
        assert run["state"] == "done"
        assert studio.phone.value == str(next(iter(book["parameters"].values()))["default"])
        assert not studio.desk.status()["surfaces"][0]["busy"]
        # Re-saving a run must preserve its explicit owner stops, not just the writes.
        task = studio.desk.status()["tasks"][-1]
        assert studio.call("playbook_save", task=task["task"])["id"] == book["id"]


@pytest.mark.parametrize(
    "mutation",
    [
        lambda b: b.update(version=True),
        lambda b: b.update(version=2),
        lambda b: b.update(official=True),
        lambda b: b.update(device="demo-2"),
        lambda b: b["permissions"].update(confirmation=False),
        lambda b: b["permissions"].update(screen="auto"),
        lambda b: b["permissions"].update(apps=[NOTES]),
        lambda b: b["permissions"].update(apps=[READER, NOTES]),
        lambda b: b["steps"][0].update(action="shell"),
        lambda b: b["steps"][0].update(code="anything"),
        lambda b: b["steps"][0].update(x=1, y=2),
        lambda b: b["steps"][0].update(app=NOTES),
        lambda b: b["steps"][0].update(success="always"),
        lambda b: b["steps"][0].update(checkpoint=b["steps"][1]["checkpoint"]),
        lambda b: b["steps"][2].update(selector="*"),
        lambda b: b["steps"][3].update(parameter="device"),
        lambda b: b["steps"][3].update(mode="replace"),
        lambda b: b["parameters"]["query"].update(type="script"),
        lambda b: b["parameters"]["query"].update(default="验证码"),
        lambda b: b["parameters"]["query"].update(default=False),
        lambda b: b.update(goal="hidden\u202eprompt"),
        lambda b: b.update(steps=b["steps"] * 7),
    ],
)
def test_closed_versioned_data_only(studio, mutation):
    book = examples()[0]
    mutation(book)
    with pytest.raises(Fault, match="invalid_playbook"):
        studio.load(book)
    assert not studio.phone.actions


def test_duplicate_keys_size_and_file_identity(studio, tmp_path):
    for content in ['{"version":1,"version":1}', "[]" * 25000, "[" * 2000, "NaN"]:
        with pytest.raises(Fault, match="invalid_playbook"):
            studio.call("playbook_import", content=content)
    book = examples()[0]
    book.update(goal="本地检索")
    key = studio.load(book)
    raw = studio.call("playbook_export", id=key)["content"]
    assert json.loads(raw) == book
    root = tmp_path / "playbooks"
    assert Library(root).get(key) == book
    assert not studio.call("playbook_list")["books"][-1]["official"]
    (root / f"{key}.json").write_text(json.dumps(examples()[1]), encoding="utf8")
    assert key not in Library(root).books
    assert studio.call("playbook_export", id=key)["content"] == raw
    with pytest.raises(Fault):
        studio.call("playbook_export", id="../outside")


def test_audit_to_semantic_steps_no_text_or_coordinates(studio, tmp_path):
    agent = studio.desk.gateway.client()
    first = agent.call("phone_connect", {"device": "demo-1", "virtual": True})
    task = first["task"]
    with pytest.raises(Fault, match="no_reusable_task"):
        studio.call("playbook_save", task=task)
    session = first["session"]
    agent.call("phone_tap", dict(session=session, x=108, y=189, width=360, height=640))
    agent.call("phone_step", dict(session=session, action="text", target="private draft"))
    agent.call("phone_close")
    key = studio.call("playbook_save", task=task)["id"]
    raw = studio.call("playbook_export", id=key)["content"]
    assert all(k not in raw for k in ("private draft", '"x"', '"y"', "demo-1", session))
    assert "private draft" not in (tmp_path / "tasks" / (task + ".jsonl")).read_text()
    book = json.loads(raw)
    assert [s["action"] for s in book["steps"]] == ["focus", "text"]
    assert book["steps"][0]["selector"] == "search"
    assert book["parameters"]["input_1"]["default"] == ""
    with pytest.raises(Fault, match="invalid_parameters"):
        studio.start(-1)
    studio.phone.value = ""
    studio.phone.focused = False
    studio.start(-1, values={"input_1": "new draft"})
    assert studio.advance()["index"] == 1
    assert studio.advance()["state"] == "done"
    assert studio.phone.value == "new draft"
    assert "new draft" not in studio.call("playbook_export", id=key)["content"]


def test_screen_owner_packages_and_parameter_permissions(studio):
    with pytest.raises(Fault, match="confirmation_required"):
        studio.start(confirm=False)
    with pytest.raises(Fault, match="app_mismatch"):
        studio.start(mappings={READER: NOTES})
    book = examples()[0]
    book["permissions"]["screen"] = "main"
    key = studio.load(book)
    with pytest.raises(Fault, match="screen_mismatch"):
        studio.start(id=key)
    with pytest.raises(Fault, match="invalid_parameters"):
        studio.start(values={"query": "验证码"})
    with pytest.raises(Fault, match="invalid_parameters"):
        studio.start(2, values={"amount": True})
    with pytest.raises(Fault, match="invalid_parameters"):
        studio.start(values={"query": "hello", "route": "secure"})
    studio.desk.gateway.policy = Policy([READER])
    studio.start()
    studio.call("playbook_advance", **studio.request())
    prompt = studio.events.get(timeout=2)
    assert prompt["reason"] == "guarded" and not studio.phone.actions
    studio.call("decide", device=prompt["device"], id=prompt["id"], allow=False)
    assert studio.wait()["error"] == "approval_denied"
    studio.call("playbook_cancel", id=studio.run["id"])
    studio.desk.gateway.disabled_tools = frozenset(["phone_click"])
    with pytest.raises(Fault, match="tool_disabled"):
        studio.start()
    assert studio.phone.actions == []
    assert len(studio.desk.status()["surfaces"]) == 1


def test_real_app_slots_need_exact_owner_mapping():
    book = examples()[0]
    values = {"query": "docs"}
    for mapping in ({}, {NOTES: READER}, {READER: "../cmd"}, {READER: NOTES, "x": "y"}):
        with pytest.raises(Fault, match="app_mismatch"):
            bind(book, values, mapping, demo=False)
    assert bind(book, values, {READER: "org.local.library"}, demo=False) == {
        READER: "org.local.library"
    }


def test_payment_and_f8_block_dispatch_even_after_authorization(studio, monkeypatch):
    studio.start()
    old = studio.request()
    for override in ({"device": "demo-2"}, {"virtual": False}, {"stream": "other"}):
        with pytest.raises(Fault):
            studio.call("playbook_advance", **(old | override))
    original = studio.phone.snapshot
    monkeypatch.setattr(studio.phone, "snapshot", lambda: {**original(), "payment": True})
    assert studio.advance()["state"] == "paused"
    assert not studio.phone.actions
    monkeypatch.setattr(studio.phone, "snapshot", original)
    prior = studio.request()
    held = studio.call("takeover", device="demo-1")
    assert studio.advance()["error"] == "human_control"
    studio.call("resume", device="demo-1", takeover_seq=held["takeover_seq"])
    with pytest.raises(Fault, match="stale_epoch"):
        studio.call("playbook_advance", **(prior | {"revision": studio.run["revision"]}))
    assert not studio.phone.actions
    assert studio.advance()["index"] == 1
    assert studio.phone.actions == ["launch"]


def test_in_flight_handoff_invalidates_worker(studio, monkeypatch):
    studio.start()
    entered, resume = threading.Event(), threading.Event()
    original = studio.phone.snapshot

    def slow():
        entered.set()
        assert resume.wait(3)
        return original()

    monkeypatch.setattr(studio.phone, "snapshot", slow)
    request = studio.request()
    studio.call("playbook_advance", **request)
    assert entered.wait(2)
    studio.call("takeover", device="demo-1")
    resume.set()
    assert studio.wait()["state"] == "paused"
    assert not studio.phone.actions


def test_ambiguous_node_wrong_app_and_nonempty_editor(studio, monkeypatch):
    studio.start()
    assert studio.advance()["index"] == 1
    studio.phone.package = NOTES
    assert studio.advance()["error"] == "app_mismatch"
    studio.phone.package = READER
    assert studio.advance()["index"] == 2
    original = studio.phone.snapshot

    def duplicate():
        data = original()
        data["nodes"].append(deepcopy(data["nodes"][1]))
        return data

    monkeypatch.setattr(studio.phone, "snapshot", duplicate)
    assert studio.advance()["error"] == "control_not_unique"
    monkeypatch.setattr(studio.phone, "snapshot", original)
    assert studio.advance()["index"] == 3
    studio.phone.value = "keep me"
    assert studio.advance()["error"] == "editor_not_empty"
    assert studio.phone.actions == ["launch", "tap"]
    assert studio.phone.value == "keep me"


def test_lost_write_receipt_rechecks_only_and_never_replays(studio, monkeypatch):
    studio.start(1)
    for _ in range(3):
        studio.advance()
    original = studio.phone.dispatch

    def lose(op, args):
        result = original(op, args)
        if op == "text":
            raise ConnectionError
        return result

    monkeypatch.setattr(studio.phone, "dispatch", lose)
    assert studio.advance()["state"] == "uncertain"
    expected = studio.phone.value
    assert expected and studio.phone.actions.count("text") == 1
    studio.phone.value = ""
    assert studio.advance()["state"] == "uncertain"
    assert studio.call("playbook_list")["run"]["index"] == 3
    studio.phone.value = expected
    assert studio.advance()["state"] == "confirm"
    assert studio.advance()["state"] == "done"
    assert studio.phone.actions == ["launch", "tap", "text"]


def start_camera_book(studio):
    book = dict(
        version=1,
        goal="检查控件",
        parameters={},
        permissions=dict(screen="virtual", apps=[NOTES], confirmation=False),
        steps=[
            dict(
                action="click", selector="camera", success="changed", app=NOTES, checkpoint="first"
            )
        ],
    )
    studio.start(id=studio.load(book), values={})


@pytest.mark.parametrize("secret", [None, "password", "pin", "numeric"])
def test_playbook_widget_may_be_approved_but_never_on_a_secret(studio, monkeypatch, secret):
    start_camera_book(studio)
    snapshot = studio.phone.snapshot

    def widget():
        data = snapshot()
        data["nodes"][1]["package"] = "com.taobao.taobao"
        if secret == "pin":
            data["window_titles"] = ["请输入支付密码"]
        elif secret == "numeric":
            data["nodes"][0]["inputType"] = 0x12
        elif secret:
            data["nodes"][1]["password"] = True
        return data

    monkeypatch.setattr(studio.phone, "snapshot", widget)
    if secret:
        assert studio.advance()["error"] == "screen_protected"
        assert studio.events.empty() and not studio.phone.actions
    else:
        studio.call("playbook_advance", **studio.request())
        review = studio.events.get(timeout=2)
        assert review["reason"] == "widget" and not studio.phone.actions
        studio.call("decide", id=review["id"], device="demo-1", allow=True)
        studio.wait()
        assert studio.phone.actions == ["tap"]


def test_import_cannot_bypass_device_review_or_duplicate_a_step(studio):
    start_camera_book(studio)
    request = studio.request()
    studio.call("playbook_advance", **request)
    review = studio.events.get(timeout=2)
    assert review["reason"] == "permission"
    with pytest.raises(Fault, match="stale_playbook"):
        studio.call("playbook_advance", **request)
    studio.call("decide", id=review["id"], device="demo-1", allow=False)
    assert studio.wait()["error"] == "approval_denied"
    assert not studio.phone.actions
    studio.call("playbook_cancel", id=studio.run["id"])
    with pytest.raises(Fault, match="stale_playbook"):
        studio.call("playbook_advance", **request)


def test_closing_last_pane_revokes_run_even_if_same_alias_reopens(studio):
    studio.start()
    assert studio.advance()["state"] == "confirm"
    saved = studio.request()
    studio.call("close", pane=studio.pane["pane"])
    assert not studio.phone.alive()
    assert "run" not in studio.call("playbook_list")
    studio.call("open", options={"device": "demo-1", "virtual": True})
    with pytest.raises(Fault, match="stale_playbook"):
        studio.call("playbook_advance", **(saved | studio.frame()))


def test_resized_editor_requires_underlying_verified_readback(studio, monkeypatch):
    studio.start()
    for _ in range(3):
        studio.advance()
    original, dispatch = studio.phone.snapshot, studio.phone.dispatch
    box = (24, 158, 292, 218)

    def moved():
        data = original()
        if studio.phone.value:
            data["nodes"][1]["box"] = list(box)
        return data

    def acknowledged(op, args):
        result = dispatch(op, args)
        return {**result, "input_route": "accessibility", "resized_search": box}

    monkeypatch.setattr(studio.phone, "snapshot", moved)
    monkeypatch.setattr(studio.phone, "dispatch", acknowledged)
    assert studio.advance()["state"] == "confirm"
    assert studio.phone.actions.count("text") == 1


def test_mapped_examples_use_only_selected_launchers_and_screen(tmp_path):
    # Exercise the physical-provider branch with a different package inventory.
    from naiwa.demo import APPS

    class MappedPhone(DemoProvider):
        def open(self, *args, **kwargs):
            phone = super().open(*args, **kwargs)
            snapshot = phone.snapshot
            dispatch = phone.dispatch
            names = {app: app.replace("org.example.", "org.local.") for app in APPS}
            original = {name: app for app, name in names.items()}

            def launch(op, fields):
                if op == "launch":
                    fields = {**fields, "package": original[fields["package"]]}
                return dispatch(op, fields)

            phone.snapshot = lambda: {**snapshot(), "package": names[phone.package]}
            phone.dispatch = launch
            phone.applications = lambda query, refresh=False: [
                dict(package=names[p], name=label) for p, label in APPS.items()
            ]
            return phone

    provider = MappedPhone()
    pool = Pool([provider], notify=lambda _: None)
    desk = Desktop(Gateway(pool, audit_dir=tmp_path / "tasks"))
    try:
        rig = Rig(desk)
        rig.call("open", options={"device": "demo-1", "virtual": True})
        for index, book in enumerate(rig.call("playbook_list")["books"]):
            with pytest.raises(Fault, match="app_mismatch"):
                rig.start(index)
            mappings = {
                p: p.replace("org.example.", "org.local.") for p in book["permissions"]["apps"]
            }
            assert rig.start(index, mappings=mappings)["apps"] == list(mappings.values())
            for i, step in enumerate(book["steps"], 1):
                assert rig.advance()["index"] == i
            assert rig.run["state"] == "done"
            assert rig.run["virtual"] and len(provider.opened) == 1
    finally:
        desk.close()
        pool.close()


def test_documented_example_is_importable(studio):
    from pathlib import Path

    doc = (Path(__file__).parents[1] / "docs/PLAYBOOKS.md").read_text("utf8")
    sample = json.loads(doc.split("```json")[1].split("```")[0])
    key = studio.load(sample)
    assert json.loads(studio.call("playbook_export", id=key)["content"]) == sample
