# SPDX-License-Identifier: Apache-2.0
"""The desktop demo is a real, demand-driven Annex B stream. No physical device is needed."""

import threading

import pytest

from naiwa.demo import DemoEndpoint, DemoProvider, _clip
from naiwa.video import VideoHub, _units


@pytest.mark.parametrize("codec", ["h264", "h265"])
@pytest.mark.parametrize("variant", range(5))
@pytest.mark.parametrize("detail", [True, False])
def test_movie_is_one_closed_gop_with_no_encoder_comments(codec, variant, detail):
    data = _clip(codec, variant, detail)
    assert len(data) == 180
    avc = codec == "h264"
    start = {7, 8} if avc else {32, 33, 34}
    idr = {5} if avc else {19, 20}
    delta = {1} if avc else {0, 1}
    for i, packet in enumerate(data):
        assert b"x264" not in packet and b"x265" not in packet
        kinds = [kind for kind, _, _ in _units(packet, codec)]
        assert kinds[-1] in (idr if i == 0 else delta)
        assert set(kinds[:-1]) == (start if i == 0 else set())


def _take(subscriber, wake):
    assert wake.wait(2)
    wake.clear()
    packet = subscriber.take()
    assert packet is not None
    return packet


@pytest.mark.parametrize("codec", ["h264", "h265"])
@pytest.mark.parametrize("fps", [60, 90, 120])
def test_movie_waits_for_credit_and_switches_by_idr(codec, fps):
    hub, wake = VideoHub(), threading.Event()
    endpoint = DemoEndpoint(True, codec, hub, motion=True, fps=fps)
    try:
        assert hub.stats()["frame"] == 0
        before = endpoint.snapshot()
        sub = hub.subscribe(wake.set)
        first, reset = _take(sub, wake)
        assert reset and first.key and first.payload == _clip(codec, 0)[0]
        assert not sub.ack(first.generation, first.sequence + 1)
        assert not wake.wait(0.05)
        assert sub.ack(first.generation, first.sequence)
        second, reset = _take(sub, wake)
        assert not reset and not second.key and second.pts > first.pts
        assert second.payload == _clip(codec, 0)[1]
        assert endpoint.snapshot() == before
        endpoint.dispatch("tap", {"x": 100, "y": 269})
        assert sub.ack(second.generation, second.sequence)
        selected, reset = _take(sub, wake)
        assert selected.key and selected.payload == _clip(codec, 1)[0]
        assert not reset and selected.generation == second.generation
        assert selected.sequence == second.sequence + 1
        assert endpoint.snapshot()["nodes"][2]["selected"]
        assert not sub.dropped
        sub.close()
        assert hub.stats()["subscribers"] == 0
        assert not endpoint.wait_change(endpoint.snapshot()["revision"], 0.06)
        assert hub.sequence == selected.sequence
        late = hub.subscribe(wake.set)
        resumed, reset = _take(late, wake)
        assert resumed.key and reset
        assert late.ack(resumed.generation, resumed.sequence)
        continued, _ = _take(late, wake)
        assert continued.sequence > selected.sequence
    finally:
        endpoint.close()
    assert not endpoint._worker.is_alive()
    assert hub.closed


def test_stalled_viewer_cannot_block_the_active_viewer():
    hub = VideoHub()
    endpoint = DemoEndpoint(True, "h264", hub, motion=True)
    try:
        passive, wake = threading.Event(), threading.Event()
        slow = hub.subscribe(passive.set)
        first, _ = _take(slow, passive)
        # No ACK from slow, including for its first picture.
        fast = hub.subscribe(wake.set)
        frame, _ = _take(fast, wake)
        assert frame == first
        for i in range(5):
            assert fast.ack(frame.generation, frame.sequence)
            frame, _ = _take(fast, wake)
            assert frame.sequence == first.sequence + i + 1
        assert slow.dropped > 0 and fast.dropped == 0
    finally:
        hub.close()
        endpoint.close()
    assert not endpoint._worker.is_alive()


def test_closing_motion_without_a_subscription_reclaims_waiting_worker():
    hub = VideoHub()
    endpoint = DemoEndpoint(False, "h264", hub, motion=True)
    assert endpoint._clock is None
    endpoint.close()
    assert not endpoint._worker.is_alive()
    assert endpoint._clock is None
    with pytest.raises(ConnectionError, match="video_closed"):
        hub.playback_credit()


def test_interaction_advances_one_slot_and_coalesces_revisions(monkeypatch):
    from naiwa import demo

    class Clock:
        now = 1_000_000_000
        waiting = threading.Event()
        interrupt = threading.Event()
        guard = threading.Event()
        resume = threading.Event()
        released = False

        def monotonic_ns(self):
            return self.now

        def wait(self, ns):
            self.waiting.set()
            assert self.interrupt.wait(3)
            self.interrupt.clear()

        def wake(self):
            self.interrupt.set()

        def sleep(self, seconds):
            self.guard.set()
            assert self.resume.wait(3)
            self.now += round(seconds * 1_000_000_000)

        def close(self):
            self.released = True

    clock = Clock()
    monkeypatch.setattr(demo, "time", clock)
    monkeypatch.setattr(demo, "PlaybackClock", lambda: clock)
    hub, wake = VideoHub(), threading.Event()
    ep = DemoEndpoint(True, "h264", hub, motion=True)
    tap = {"x": 100, "y": 270}
    try:
        viewer = hub.subscribe(wake.set)
        first, _ = _take(viewer, wake)
        assert viewer.ack(first.generation, first.sequence)
        assert clock.waiting.wait(2)
        # No passage of wall-clock time can complete the synthetic wait.
        clock.now += 500_000
        ep.dispatch("tap", tap)
        second, _ = _take(viewer, wake)
        assert second.pts == first.pts + 500 and second.payload == _clip("h264", 1)[0]
        assert viewer.ack(second.generation, second.sequence)
        assert clock.guard.wait(2)
        for _ in range(3):
            ep.dispatch("tap", tap)
        assert viewer.take() is None
        clock.waiting.clear()
        clock.resume.set()
        third, _ = _take(viewer, wake)
        assert third.key and third.payload == first.payload
        assert third.pts == first.pts + 16_666
        assert third.sequence == first.sequence + 2 and not viewer.dropped
        assert clock.waiting.wait(2)
    finally:
        clock.resume.set()
        ep.close()
    assert clock.released and ep._clock is None and not ep._worker.is_alive()


def test_playback_clock_can_close_twice_and_fall_back_to_sleep(monkeypatch):
    from naiwa import demo_clock

    clock = demo_clock.PlaybackClock()
    clock.wake()
    clock.wait(1_000_000)
    clock.close()
    clock.close()
    assert clock._handles is None
    clock._event = None
    fallback = []
    monkeypatch.setattr(demo_clock, "time", type("Timer", (), {"sleep": fallback.append}))
    clock.wait(1_000_000)
    assert fallback == [0.001]


def test_motion_checkup_and_focus_are_scoped_to_the_selected_display():
    provider = DemoProvider(3, motion=True)
    assert [r["brand"] for r in provider.list_devices()] == ["pixel", "xiaomi", "oplus"]
    assert [r["api"] for r in provider.list_devices()] == [35, 34, 33]

    def check(device, virtual):
        result = provider.checkup(device, virtual)
        assert result["guide"]["wireless"]
        assert len(result["checks"]) == 6
        return {c["name"]: c["status"] for c in result["checks"]}

    assert check("demo-2", True)["accessibility"] == "unknown"
    ep = provider.open("demo-2", True, "balanced", "h264", 60, VideoHub())
    try:
        ready = check("demo-2", True)
        assert ready["accessibility"] == "observed" and ready["unicode"] == "unknown"
        assert not ep.ops and not ep.actions
        ep.dispatch("tap", {"x": 96, "y": 181})
        ep.dispatch("text", {"mode": "insert", "text": "fixture"})
        assert check("demo-2", True)["unicode"] == "available"
        assert check("demo-1", True)["unicode"] == "unknown"
        assert check("demo-2", False)["unicode"] == "unknown"
        ep.sensitive = True
        assert check("demo-2", True)["unicode"] == "unknown"
        assert check("demo-2", True)["accessibility"] == "unknown"
    finally:
        ep.close()
    assert not ep.value
    assert check("demo-2", True)["accessibility"] == "unknown"
    reopened = provider.open("demo-2", True, "balanced", "h264", 60, VideoHub())
    try:
        assert provider.opened == [reopened]
    finally:
        reopened.close()


def test_demo_selection_uses_android_utf16_offsets_and_no_clipboard():
    ep = DemoEndpoint(False, "h264", VideoHub())
    try:
        with pytest.raises(PermissionError):
            ep.dispatch("shortcut", {"name": "select_all"})
        ep.dispatch("tap", {"x": 96, "y": 181})
        ep.dispatch("text", {"mode": "insert", "text": "青蛙🐸"})
        assert ep.snapshot()["nodes"][1]["selection_start"] == 4
        ep.dispatch("shortcut", {"name": "select_all"})
        focus = ep.snapshot()["nodes"][1]
        assert focus["selection_start"] == 0 and focus["selection_end"] == 4
        ep.dispatch("text", {"mode": "insert", "text": "水"})
        ep.dispatch("shortcut", {"name": "newline"})
        ep.dispatch("text", {"mode": "insert", "text": "波"})
        assert ep.value == "水\n波"
        ep.dispatch("shortcut", {"name": "select_all"})
        ep.dispatch("key", {"name": "delete"})
        assert ep.value == ""
        ep.dispatch("power", {"on": False})
        assert ep.alive() and not ep.screen_on
        with pytest.raises(ValueError):
            ep.dispatch("power", {"on": 1})
    finally:
        ep.close()


@pytest.mark.parametrize("codec", ["h264", "h265"])
def test_full_hd_detail_uses_the_actual_pixel_grid_for_both_media_and_control(codec):
    provider = DemoProvider(motion=True)
    hub = VideoHub()
    ep = provider.open("demo-1", True, "detail", codec, 60, hub)
    try:
        assert (ep.width, ep.height) == (1080, 1920)
        assert (hub.stats()["width"], hub.stats()["height"]) == (1080, 1920)
        assert ep.snapshot()["nodes"][1]["box"] == [72, 474, 1008, 654]
        ep.dispatch("tap", {"x": 304, "y": 537})
        ep.dispatch("text", {"text": "note", "mode": "insert"})
        ep.dispatch("key", {"name": "space"})
        assert ep.snapshot()["nodes"][1]["text"] == "note "
        ep.dispatch("tap", {"x": 360, "y": 768})
        assert ep.snapshot()["nodes"][2]["selected"]
    finally:
        ep.close()
        hub.close()


@pytest.mark.parametrize("codec", ["h264", "h265"])
def test_app_switch_replaces_the_picture_and_invalidates_the_old_review(codec):
    hub, wake = VideoHub(), threading.Event()
    endpoint = DemoEndpoint(False, codec, hub, motion=True)
    try:
        sub = hub.subscribe(wake.set)
        last, _ = _take(sub, wake)
        for package, variant in (("reader", 2), ("calculator", 4), ("notes", 0)):
            name = "org.example." + package
            endpoint.dispatch("launch", {"package": name})
            assert sub.ack(last.generation, last.sequence)
            current, reset = _take(sub, wake)
            assert reset and current.key and current.generation > last.generation
            assert current.payload != last.payload and current.payload == _clip(codec, variant)[0]
            assert endpoint.demo_view()["package"] == endpoint.snapshot()["package"] == name
            if variant == 4:
                endpoint.dispatch("tap", {"x": 57, "y": 340})
                assert endpoint.demo_view()["readout"] == "7"
            last = current
        assert not sub.dropped
        endpoint.dispatch("tap", {"x": 128, "y": 189})
        endpoint.dispatch("text", {"mode": "insert", "text": "中文输入"})
        assert endpoint.demo_view()["count"] == 4
        assert "中文输入" not in str(endpoint.demo_view())
        endpoint.sensitive = True
        assert endpoint.demo_view() == dict(package="", readout="", focused=False, count=0)
    finally:
        endpoint.close()


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ("7×8=", "56"),
        ("16÷4=", "4"),
        ("1.5+2=", "3.5"),
        ("2+3±=", "-1"),
        ("7÷0=", "Error"),
        ("99%", "0.99"),
    ],
)
def test_calculator_taps_hit_the_keys_drawn_in_the_video(keys, expected):
    from naiwa.demo_calculator import BUTTONS, Calculator

    calc = Calculator()
    positions = dict(BUTTONS)
    for key in keys:
        left, top, right, bottom = positions[key]
        calc.tap((left + right) // 2, (top + bottom) // 2)
    assert calc.display == expected


@pytest.mark.parametrize("codec", ["h264", "h265"])
def test_static_review_uses_the_visible_camera_button_for_both_apps(codec):
    hub = VideoHub()
    endpoint = DemoEndpoint(False, codec, hub, motion=False)
    try:
        sub = hub.subscribe()
        previous = 0
        for package, variant in (("notes", 0), ("reader", 2), ("notes", 0)):
            if previous:
                endpoint.dispatch("launch", {"package": "org.example." + package})
            for selected in (False, True):
                if selected:
                    endpoint.dispatch("tap", {"x": 100, "y": 269})
                frame, reset = sub.take()
                assert frame.key
                if selected:
                    assert not reset and frame.generation == previous
                else:
                    assert reset and frame.generation > previous
                assert frame.payload == _clip(codec, variant + int(selected))[0]
                tree = endpoint.snapshot()
                assert (
                    tree["package"] == endpoint.demo_view()["package"] == "org.example." + package
                )
                camera = [n for n in tree["nodes"] if n["text"] == "Allow camera"]
                assert len(camera) == 1 and camera[0]["box"] == [24, 506, 157, 542]
                assert sub.ack(frame.generation, frame.sequence) and sub.take() is None
                previous = frame.generation
        assert not sub.dropped and endpoint._worker is None
    finally:
        endpoint.close()
