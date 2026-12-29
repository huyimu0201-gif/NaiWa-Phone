# SPDX-License-Identifier: Apache-2.0
import queue

import pytest

from naiwa.contract import Fault
from naiwa.demo import DemoProvider
from naiwa.desktop import Desktop
from naiwa.gateway import Gateway
from naiwa.pool import Pool
from naiwa.studio_demo import Rehearsal


@pytest.mark.parametrize("extra", [False, True])
def test_demo_unavailable_before_any_real_device_discovery(extra):
    class OtherProvider(DemoProvider):
        def list_devices(self):
            raise AssertionError("no discovery")

    providers = [OtherProvider()]
    if extra:
        providers.insert(0, DemoProvider())
    rehearsal = Rehearsal(Gateway(Pool(providers)))
    with pytest.raises(Fault, match="demo_only"):
        rehearsal.run("team")
    rehearsal.close()


@pytest.mark.parametrize("count", [1, 3, 4, 5])
def test_rehearsal_forwards_actual_gateway_actions_only(count):
    events = queue.Queue()
    provider = DemoProvider(count)
    pool = Pool([provider], notify=lambda data: events.put(data) if data else None)
    desktop = Desktop(Gateway(pool))
    run = desktop.command
    try:
        with pytest.raises(Fault):
            run({"op": "rehearse", "scenario": "invalid"})
        assert run({"op": "rehearse", "scenario": "team"})["started"]
        agents = desktop.status()["agents"]
        assert [a["client"] for a in agents] == ["codex", "claude", "dsh", "agy"][:count]
        assert all(a["phase"] == "working" and a["virtual"] for a in agents)
        assert len({a["device"] for a in agents}) == len(agents)
        assert run({"op": "rehearse", "scenario": "handoff"})["started"]
        assert desktop.status()["handoffs"] == ["demo-1"]
        with pytest.raises(Fault, match="human_control"):
            run({"op": "rehearse", "scenario": "review"})
        run({"op": "resume", "takeover_seq": 1, "device": "demo-1"})
        assert run({"op": "rehearse", "scenario": "review"})["started"]
        prompt = events.get(timeout=2)
        assert prompt["reason"] == "permission" and prompt["target"] == "Allow camera"
        with pytest.raises(Fault, match="client_busy"):
            run({"op": "rehearse", "scenario": "review"})
        run({"op": "rehearse", "scenario": "stop"})
        assert not desktop.status()["pending"]
        assert not desktop.status()["surfaces"]
        assert all(not ep.actions for ep in provider.opened)
    finally:
        desktop.close()
        pool.close()


def test_rehearsal_shares_selected_pane_without_switching_other_displays():
    pool = Pool([DemoProvider(2)])
    desktop = Desktop(Gateway(pool))
    try:
        run = desktop.command
        for virtual in (True, False):
            options = {
                "device": "demo-1",
                "codec": "h265",
                "profile": "quick",
                "fps": 90,
                "virtual": virtual,
            }
            run({"op": "open", "options": options})
        run({"op": "rehearse", "scenario": "handoff", "device": "demo-1", "virtual": True})
        surfaces = {
            s["virtual"]: s for s in desktop.status()["surfaces"] if s["device"] == "demo-1"
        }
        assert surfaces[True]["owners"] == 2
        assert surfaces[False]["owners"] == 1
        assert all(s["codec"] == "h265" and s["fps"] == 90 for s in surfaces.values())
        run({"op": "resume", "takeover_seq": 1, "device": "demo-1"})
        run({"op": "rehearse", "scenario": "stop"})
        assert all(s["owners"] == 1 for s in desktop.status()["surfaces"])
    finally:
        desktop.close()
        pool.close()
