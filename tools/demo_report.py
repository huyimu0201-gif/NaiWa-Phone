# SPDX-License-Identifier: Apache-2.0
"""Export an actual local audit of synthetic interactions. Nothing leaves the process."""

import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from naiwa.audit import load_report  # noqa: E402
from naiwa.contract import Fault  # noqa: E402
from naiwa.demo import DemoProvider  # noqa: E402
from naiwa.desktop import Desktop  # noqa: E402
from naiwa.gateway import Gateway  # noqa: E402
from naiwa.pool import Pool  # noqa: E402


def synthetic_report(directory: Path):
    def deny(event):
        if event:
            assert event["reason"] == "send"
            accepted = pool.device(event["device"]).gate.decide(event["id"], False)
            assert accepted

    demo = DemoProvider()
    pool = Pool([demo], notify=deny)
    desk = Desktop(Gateway(pool, audit_dir=directory, approval_mode="strict"))
    client = desk.gateway.client()
    client.identify("codex")
    try:
        task = client.audit
        client.call("phone_checkup")
        session = client.call("phone_connect")["session"]
        page = client.call("phone_step")

        def act(action, target):
            return client.call(
                "phone_step", {"session": session, "action": action, "target": target}
            )

        act("click", page["controls"][0]["ref"])
        typed = act("text", "奶蛙 🐸")
        toggled = act("click", typed["controls"][1]["ref"])
        try:
            act("click", toggled["controls"][2]["ref"])
        except Fault as exc:
            assert exc.code == "approval_denied"
        else:
            raise RuntimeError("Review fixture did not deny the action")
        assert demo.opened[0].actions == ["tap", "text", "tap"]
        client.call("phone_handoff", {"session": session})
        desk.command({"op": "resume", **desk.status()["handoff_controls"][0]})
        client.call("phone_close")
        return load_report(task.path)
    finally:
        client.disconnect()
        desk.close()
        pool.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as scratch:
        html = synthetic_report(Path(scratch))
    with args.output.open("x", encoding="utf-8", newline="\n") as dest:
        dest.write(html)
