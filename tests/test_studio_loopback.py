# SPDX-License-Identifier: Apache-2.0
"""Reproducible control-path timings, explicitly excluding a physical phone or renderer."""

import asyncio
import secrets
import statistics
import struct
import time

import aiohttp
import pytest
from test_engine_stream import frame
from test_engine_stream import lab as adb_fixture  # noqa: F401

from naiwa.engine.adb import receive
from naiwa.gateway import Gateway
from naiwa.http import Server
from naiwa.pool import Pool
from naiwa.video import VIDEO_HEADER


@pytest.mark.integration
def test_live_touch_roundtrip_with_video_and_lost_view(adb_fixture):  # noqa: F811
    owner, alias, bus = adb_fixture
    pool = Pool([owner])
    token = secrets.token_urlsafe(32)
    server = Server(Gateway(pool), desktop_token=token)
    target = {"device": alias, "virtual": True}
    headers = {"Authorization": "Bearer " + token}

    async def run():
        address = await server.start()
        async with aiohttp.ClientSession(
            trust_env=False, timeout=aiohttp.ClientTimeout(total=8)
        ) as http:

            async def post(op, **args):
                async with http.post(
                    address.url + "/v1/desktop", headers=headers, json={"op": op, **args}
                ) as r:
                    assert r.status == 200
                    return await r.json()

            pane = await post("open", options=target)
            surface = pool.device(alias).surfaces[True]
            peer = bus.peers(surface.endpoint)
            grant = await post("video_ticket", **target)
            epoch = (await post("takeover", **target))["epoch"]
            samples = []
            async with http.ws_connect(
                address.url + grant["path"], origin="https://tauri.localhost"
            ) as ws:
                await ws.send_json({"ticket": grant["ticket"]})
                hello = await ws.receive_json(timeout=3)
                binding = {
                    **target,
                    "stream": hello["stream"],
                    "generation": hello["generation"],
                    "epoch": epoch,
                }

                async def publish(seq):
                    peer["video"].sendall(frame(pts=seq * 16667))
                    data = await ws.receive_bytes(timeout=3)
                    head = VIDEO_HEADER.unpack_from(data)
                    assert head[0] == b"NWV1" and head[4:6] == (binding["generation"], seq)
                    await ws.send_json({"op": "ack", "generation": head[4], "sequence": seq})

                async def submit(key, phase, x):
                    args = dict(
                        pane=pane["pane"], id=key, phase=phase, x=x, y=1200, width=720, height=1440
                    )
                    start = time.perf_counter_ns()
                    result = await post("input", **binding, action="touch", arguments=args)
                    # HTTP acknowledges after writing this unbuffered control packet.
                    raw = receive(peer["control"], 32)
                    elapsed = (time.perf_counter_ns() - start) / 1e6
                    assert result == {"dispatched": True}
                    expected = {"down": 0, "move": 2, "up": 1}[phase]
                    assert struct.unpack(">BBqiiHHHII", raw)[:7] == (
                        2,
                        expected,
                        -2,
                        x,
                        1200,
                        720,
                        1440,
                    )
                    return elapsed

                await publish(1)
                await submit("warmup-A", "down", 84)
                await submit("warmup-A", "up", 84)
                for index in range(300):
                    if index % 10 == 0:
                        await publish(2 + index // 10)
                    key = f"pointer-{index // 50}"
                    phase = {0: "down", 49: "up"}.get(index % 50, "move")
                    samples.append(await submit(key, phase, 100 + index % 50))
                await ws.send_json({"op": "stats"})
                stats = await ws.receive_json(timeout=3)
                assert stats["frame"] == 31 and stats["client_dropped"] == 0
                await submit("last-contact", "down", 101)
            # Closing the actual WebSocket revokes the gesture independently of the pane.
            cancel = await asyncio.to_thread(receive, peer["control"], 32)
            assert cancel[:2] == b"\x02\x03"
            assert surface.video.stats()["subscribers"] == 0
            await post("close", pane=pane["pane"])
            p = statistics.quantiles(samples, n=100, method="inclusive")
            print(
                f"HTTP + synthetic UiAutomation + scrcpy socketpair, {len(samples)} ordered inputs, "
                f"p50={p[49]:.3f} ms, p95={p[94]:.3f} ms, p99={p[98]:.3f} ms, "
                f"NWV1 packets={stats['frame']}, dropped={stats['client_dropped']}, disconnect=CANCEL"
            )

    async def main():
        try:
            await run()
        finally:
            await server.close()

    asyncio.run(main())
