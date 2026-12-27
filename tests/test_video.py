# SPDX-License-Identifier: Apache-2.0
import struct
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from naiwa import video
from naiwa.video import VIDEO_HEADER, Lag, VideoHub, _units

START = b"\x00\x00\x00\x01"
NAL = {
    "h264": (b"\x67profile", b"\x68pps", b"\x65key", b"\x41delta"),
    "h265": (b"\x40\x01vps", b"\x42\x01sps", b"\x44\x01pps", b"\x26\x01key", b"\x02\x01delta"),
}


def parts(codec):
    *params, key, delta = NAL[codec]
    return b"".join(START + p for p in params), START + key, START + delta


@pytest.mark.parametrize("codec", ["h264", "h265"])
def test_header_and_recovery(codec):
    video = VideoHub()
    video.configure(codec, 640, 360)
    config, key, delta = parts(codec)
    sub = video.subscribe()
    assert not video.publish(delta, 1, config=False, key=False)
    assert not video.publish(key, 2, config=False, key=True)
    for k in NAL[codec][:-2]:
        video.publish(START + k, 0, config=True, key=False)
    assert not video.publish(delta, 3, config=False, key=True)
    assert not sub.take()
    assert video.publish(key, 4, config=False, key=False)
    f, reset = sub.take()
    wire = f.binary(reset)
    assert VIDEO_HEADER.size == 32
    assert struct.unpack_from(">4sBBHIIQHHI", wire) == (
        b"NWV1",
        1 if codec == "h264" else 2,
        3,
        32,
        1,
        1,
        4,
        640,
        360,
        0,
    )
    assert wire[32:] == config + key
    assert not sub.ack(0, 1) and sub.ack(1, 1) and not sub.ack(1, 1)
    assert video.publish(delta, 5, config=False, key=False)
    frame, reset = sub.take()
    assert not frame.key and not reset and frame.payload == delta
    assert video.stats()["frame"] == 2
    sub.close()
    assert video.stats()["subscribers"] == 0


@pytest.mark.parametrize("codec", ["h264", "h265"])
def test_slow_client_does_not_delay_a_second_client(codec):
    stream = VideoHub()
    stream.configure(codec, 720, 1280)
    config, key, delta = parts(codec)
    fast, slow = stream.subscribe(), stream.subscribe()
    stream.publish(config, 0, config=True, key=False)
    for i in range(360):
        is_key = i % 30 == 0
        stream.publish(key if is_key else delta, i * 8333, key=is_key, config=False)
        frame, reset = fast.take()
        assert frame.sequence == i + 1 and reset == (i == 0)
        assert fast.ack(frame.generation, frame.sequence)
        if i < 2:
            assert slow.take()
    assert not slow.take()
    assert not slow.ack(1, 2)
    assert slow.ack(1, 1) and slow.ack(1, 2)
    assert slow.dropped == 358 and fast.dropped == 0
    stream.publish(key, 360 * 8333, config=False, key=True)
    fresh, reset = slow.take()
    assert reset and fresh.key and fresh.sequence == 361 and fresh.payload.startswith(config)
    stream.close()
    assert slow.closed and fast.closed


def test_rotation_is_a_hard_format_barrier_and_new_subscriber_resyncs():
    stream = VideoHub()
    hit = threading.Event()
    stream.set_reset(hit.set)
    stream.configure("h264", 360, 640)
    cfg, key, delta = parts("h264")
    stream.publish(cfg + key, 1, key=True, config=False)
    old = stream.subscribe()
    assert old.take()[0].payload == cfg + key
    stream.publish(delta, 2, key=False, config=False)
    waiting = stream.subscribe()
    assert hit.wait(1) and not waiting.take()
    stream.configure("h265", 640, 360)
    cfg, key, delta = parts("h265")
    assert not old.take() and not waiting.take()
    assert not stream.publish(key, 0, key=True, config=False)
    stream.publish(cfg, 0, key=False, config=True)
    stream.publish(key, 1, key=True, config=False)
    for sub in (old, waiting):
        record, reset = sub.take()
        assert reset and record.generation == 2 and record.codec == "h265"
        assert record.width == 640 and record.height == 360


@pytest.fixture
def reset_clock(monkeypatch):
    """Run immediate callbacks inline and let each test fire delayed callbacks explicitly."""
    clock = SimpleNamespace(now=10.0, timers=[])

    def schedule(delay, callback):
        task = threading.Timer(delay, callback)
        task.start = (lambda: clock.timers.append(task)) if delay else callback
        return task

    local_time = SimpleNamespace(
        monotonic=lambda: clock.now, monotonic_ns=lambda: int(clock.now * 1e9)
    )
    local_threads = SimpleNamespace(Timer=schedule, RLock=threading.RLock)
    monkeypatch.setattr(video, "time", local_time)
    monkeypatch.setattr(video, "threading", local_threads)
    return clock


@pytest.mark.parametrize("codec", NAL)
def test_burst_and_delayed_ack_keep_contiguous_chain(reset_clock, codec):
    hub = VideoHub()
    hub.configure(codec, 320, 640)
    cfg, key, delta = parts(codec)
    wakeups, requests = [], []
    hub.set_reset(lambda: requests.append(True))
    viewer = hub.subscribe(lambda: wakeups.append(True))
    hub.publish(cfg + key, 1, key=True, config=False)
    for n in range(2, 5):
        hub.publish(delta, n, key=False, config=False)
    assert len(wakeups) == 1 and viewer.key_pending()
    for n in range(1, 7):
        if n > 4:
            hub.publish(delta, n, key=False, config=False)
        frame, reset = viewer.take()
        assert frame.sequence == n and reset == (n == 1)
    wakeups.clear()
    for n in range(7, 11):
        hub.publish(delta, n, key=False, config=False)
    assert not viewer.take() and not wakeups
    assert not viewer.ack(1, 2) and not viewer.take()
    for n in range(1, 7):
        assert viewer.ack(1, n)
    assert len(wakeups) == 1
    for n in range(7, 11):
        frame, reset = viewer.take()
        assert frame.sequence == n and not reset and viewer.ack(1, n)
    assert not viewer.take() and not viewer.dropped and not requests
    hub.close()


def test_overflow_recovers_from_latest_buffered_key_without_encoder_reset(reset_clock):
    hub = VideoHub()
    hub.configure("h264", 320, 640)
    cfg, key, delta = parts("h264")
    requests = []
    hub.set_reset(lambda: requests.append(True))
    viewer = hub.subscribe()
    hub.publish(cfg + key, 1, key=True, config=False)
    assert viewer.take() and viewer.ack(1, 1)
    for n, packet in enumerate((delta, key, delta, key, delta), 2):
        hub.publish(packet, n, key=packet == key, config=False)
    assert viewer.key_pending() and viewer.dropped == 3
    frame, reset = viewer.take()
    assert frame.sequence == 5 and frame.key and reset
    frame, reset = viewer.take()
    assert frame.sequence == 6 and not frame.key and not reset
    assert not viewer.take() and not requests
    hub.close()


def test_exhausted_credits_defer_recovery_until_viewer_returns(reset_clock):
    hub = VideoHub()
    hub.configure("h264", 320, 640)
    cfg, key, delta = parts("h264")
    requests = []
    hub.set_reset(lambda: requests.append(True))
    viewer = hub.subscribe()
    for n in range(1, 15):
        hub.publish(cfg + key if n == 1 else delta, n, key=n == 1, config=False)
        if n <= 6:
            assert viewer.take()
    assert not requests and viewer.dropped == 8
    assert viewer.ack(1, 1) and requests == [True] and not viewer.take()
    hub.publish(delta, 15, key=False, config=False)
    assert not viewer.take() and viewer.dropped == 9
    hub.publish(key, 16, key=True, config=False)
    frame, reset = viewer.take()
    assert frame.sequence == 16 and frame.key and reset and not viewer.ack(1, 16)
    hub.close()


@pytest.mark.parametrize("codec", NAL)
def test_static_screen_late_subscriber_gets_one_deferred_keyframe(reset_clock, codec):
    clock, calls = reset_clock, []
    hub = VideoHub()
    hub.configure(codec, 320, 640)
    hub.set_reset(lambda: calls.append(clock.now))
    cfg, key, delta = parts(codec)
    hub.publish(cfg + key, 1, key=True, config=False)
    hub.publish(delta, 2, key=False, config=False)
    first = hub.subscribe()
    assert calls == [10.0]
    for pts, packet in ((3, key), (4, delta)):
        hub.publish(packet, pts, key=packet == key, config=False)
        frame, _ = first.take()
        assert first.ack(frame.generation, frame.sequence)

    clock.now += 0.25
    late = hub.subscribe()
    for _ in range(10):
        late.resync()
    another = hub.subscribe()
    assert calls == [10.0] and not late.take() and not another.take()
    assert len(clock.timers) == 1
    timer = clock.timers.pop()
    assert timer.interval == 0.75 and not timer.finished.is_set()
    # No more encoded pictures arrive on this static screen.
    clock.now += timer.interval
    timer.function()
    assert calls == [10.0, 11.0] and not clock.timers
    hub.publish(key, 5, key=True, config=False)
    for sub in (late, another):
        frame, reset = sub.take()
        assert reset and frame.key and frame.payload == cfg + key
    hub.close()


def test_subscriber_joining_during_a_reset_keeps_its_request(reset_clock):
    clock, calls, late = reset_clock, [], []
    hub = VideoHub()
    hub.configure("h264", 320, 640)
    cfg, key, delta = parts("h264")
    hub.publish(cfg + key, 1, key=True, config=False)
    first = hub.subscribe()
    assert first.take() and first.ack(1, 1)
    hub.publish(delta, 2, key=False, config=False)

    def request():
        calls.append(clock.now)
        if len(calls) == 1:
            # The encoder delivers the first requested key before the RPC returns.
            hub.publish(key, 3, key=True, config=False)
            first.take()
            hub.publish(delta, 4, key=False, config=False)
            late.append(hub.subscribe())

    hub.set_reset(request)
    first.resync()
    assert calls == [10.0] and len(late) == len(clock.timers) == 1
    clock.now += 1
    clock.timers.pop().function()
    assert calls == [10.0, 11.0]
    hub.close()


@pytest.mark.parametrize("finish", ["key", "unsubscribe", "shutdown"])
def test_deferred_keyframe_cancelled_when_no_longer_needed(reset_clock, finish):
    clock, calls = reset_clock, []
    hub = VideoHub()
    hub.configure("h264", 320, 640)
    hub.set_reset(lambda: calls.append(clock.now))
    cfg, key, delta = parts("h264")
    hub.publish(cfg + key, 1, key=True, config=False)
    hub.publish(delta, 2, key=False, config=False)
    first = hub.subscribe()
    hub.publish(key, 3, key=True, config=False)
    assert first.take()
    hub.publish(delta, 4, key=False, config=False)
    waiting = hub.subscribe()
    timer = clock.timers.pop()
    if finish == "key":
        hub.publish(key, 5, key=True, config=False)
        assert waiting.take()[1]
    elif finish == "unsubscribe":
        waiting.close()
        assert not first.closed
        hub.subscribe()
        replacement = clock.timers.pop()
    else:
        hub.close()
    assert timer.finished.is_set()
    clock.now += 1
    # A cancelled callback may already have woken up and be waiting on the hub lock.
    timer.function()
    assert calls == [10.0] and not clock.timers
    if finish == "unsubscribe":
        replacement.function()
        assert calls == [10.0, 11.0]
    hub.close()


def test_pts_regression_and_codec_specific_data_changes_reset_chain():
    hub = VideoHub()
    hub.configure("h264", 320, 640)
    cfg, key, delta = parts("h264")
    hub.publish(cfg + key, 40, key=True, config=False)
    sub = hub.subscribe()
    f, reset = sub.take()
    sub.ack(f.generation, f.sequence)
    assert not hub.publish(delta, 30, key=False, config=False)
    assert not sub.take()
    hub.publish(key, 50, key=True, config=False)
    f, reset = sub.take()
    assert f.generation == 2 and reset
    sub.ack(f.generation, f.sequence)
    hub.publish(START + b"\x67new", 0, key=False, config=True)
    assert not hub.publish(delta, 51, key=False, config=False)
    hub.publish(key, 52, key=True, config=False)
    f, reset = sub.take()
    assert f.payload.startswith(START + b"\x67new") and b"profile" not in f.payload
    assert reset and f.generation == 3


def test_lag_uses_minimum_clock_difference_and_resets_on_idle():
    clock = Lag()
    assert clock.update(20_000, 3_000_000) == 0
    assert clock.update(28_333, 3_018_333) == 10_000
    assert clock.update(36_666, 3_015_000) == 0
    assert clock.update(45_000, 6_100_000) == 0
    assert clock.update(12, 6_120_000) == 0
    for i in range(1, 3603):
        clock.update(i * 10000, 6_150_000 + i * 10000 + i)
    # Receive intervals are 10,001 us. Exactly 2,999 such intervals fit in 30 s.
    assert clock.us == 30_000_000 // 10001 and len(clock.samples) == 3000


@pytest.mark.parametrize("packet", [b"", b"not Annex B", START, START + b"\x67" + START, START * 3])
def test_rejects_incomplete_units(packet):
    hub = VideoHub()
    hub.configure("h264", 100, 200)
    with pytest.raises(ValueError):
        hub.publish(packet, 0, config=True, key=False)
    assert hub.sequence == 0


def test_packet_limits_and_shutdown():
    hub = VideoHub()
    with pytest.raises(ValueError):
        hub.configure("vp9", 600, 800)
    hub.configure("h264", 100, 200)
    for pts in (-1, 2**61, 1.5, True):
        with pytest.raises(ValueError):
            hub.publish(b"payload", pts, config=False, key=False)
    clients = [hub.subscribe() for _ in range(8)]
    with pytest.raises(ConnectionError):
        hub.subscribe()
    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(lambda client: client.close(), clients))
    assert hub.stats()["subscribers"] == 0
    hub.close()
    with pytest.raises(ConnectionError):
        hub.subscribe()


@pytest.mark.parametrize("codec", NAL.keys())
def test_real_encoded_synthetic_idrs_have_no_encoder_comment(codec):
    root = Path(__file__).resolve().parents[1] / "naiwa" / "data"
    for i in (0, 1):
        frame = (root / f"demo-{i}.{codec}").read_bytes()
        kinds = {k for k, _, _ in _units(frame, codec)}
        target = {7, 8, 5} if codec == "h264" else {32, 33, 34, 20}
        assert target.issubset(kinds)
        assert b"x264" not in frame and b"x265" not in frame
