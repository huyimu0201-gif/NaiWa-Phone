# SPDX-License-Identifier: Apache-2.0
"""Opt-in browser test with installed Playwright, a disposable profile and only local fixtures."""

from __future__ import annotations

import argparse
import asyncio
import io
import struct
import subprocess
import sys
import time
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from naiwa.demo import DemoProvider  # noqa: E402
from naiwa.gateway import Gateway  # noqa: E402
from naiwa.http import Server  # noqa: E402
from naiwa.pool import Pool  # noqa: E402

ORIGIN = "https://tauri.localhost"
ASSETS = ROOT / "examples"


async def assets(route):
    path = route.request.url
    if path == ORIGIN + "/":
        await route.fulfill(content_type="text/html", body='<canvas id="view"></canvas>')
    elif path == ORIGIN + "/webcodecs.mjs":
        await route.fulfill(content_type="application/javascript", path=ASSETS / "webcodecs.mjs")
    elif path == ORIGIN + "/audit.html":
        await route.fulfill(content_type="text/html", path=ASSETS / "audit.html")
    else:
        await route.abort()


def prepare_stream(media_python, codec, fps):
    # The optional codecs may live in a separate environment from the host.
    ready = subprocess.run(
        [
            media_python,
            "-B",
            str(ROOT / "tools" / "probe_media.py"),
            "--stream",
            codec,
            "--fps",
            str(fps),
        ],
        check=True,
        stdout=subprocess.PIPE,
        timeout=60,
    )
    source = io.BytesIO(ready.stdout)
    packets = []
    for _ in range(121):
        (n,) = struct.unpack(">I", source.read(4))
        payload = source.read(n)
        assert len(payload) == n and n > 0
        packets.append(payload)
    assert source.read() == b""
    return packets


async def paced(page, ep, codec, fps, media_python):
    packets = await asyncio.to_thread(prepare_stream, media_python, codec, fps)
    hub = ep.video
    # Fixed one-in-thirty IDRs. Don't let the static demo send extra I frames.
    hub.set_reset(lambda: None)
    hub.configure(codec, 360, 640)
    await page.evaluate("probe.frames.length = 0")
    hub.publish(packets[0], 0, key=True, config=False)
    await page.wait_for_function("probe.frames.length || probe.error", timeout=5000)
    assert not await page.evaluate("probe.error")

    def feed():
        start = time.perf_counter()
        for i, data in enumerate(packets[1:], 1):
            due = start + i / fps
            # Arrival schedule for synthetic media, independent of agent waiting.
            if (remaining := due - time.perf_counter()) > 0:
                time.sleep(remaining)
            hub.publish(data, i * 1_000_000 // fps, key=i % 30 == 0, config=False)
        return time.perf_counter() - start

    duration = await asyncio.to_thread(feed)
    await page.wait_for_function(
        "end => probe.error || probe.frames.at(-1)?.ptsUs === end",
        arg=str(120_000_000 // fps),
        timeout=5000,
    )
    await page.evaluate("() => {probe.stats=null; probe.view.stats()}")
    await page.wait_for_function("probe.stats || probe.error", timeout=5000)
    result = await page.evaluate("({frames:probe.frames,error:probe.error,stats:probe.stats})")
    assert not result["error"], result["error"]
    frames = result["frames"]
    assert all(f["generation"] == hub.generation for f in frames)
    assert all(int(a["ptsUs"]) <= int(b["ptsUs"]) for a, b in zip(frames, frames[1:]))
    decoded = frames[-1]["decoded"] - frames[0]["decoded"] + 1
    assert 1 < len(frames) <= decoded
    print(
        f"{codec} / {fps} fps synthetic loopback: 121 AUs, {decoded} decoded, "
        f"{len(frames)} painted, {result['stats']['client_dropped']} transport drops, "
        f"{duration:.3f}s paced input, final PTS reached"
    )


async def check_codec(page, server, demo, codec, media_python):
    command = server.desktop.command
    pane = command({"op": "open", "options": {"codec": codec, "fps": 120}})
    try:
        grant = command({"op": "video_ticket", "device": pane["device"], "virtual": True})
        await page.evaluate(
            """async args => {
            const {mirror, mapPoint} = await import('/webcodecs.mjs');
            const rect = {left:10,top:5,width:720,height:640};
            const xy = (x,y) => mapPoint(rect,360,640,x,y);
            if (xy(189,5) || xy(550,100) || xy(190,645) ||
                xy(190,5).x !== 0 || xy(549,644).y !== 639) throw Error('bad geometry');
            const canvas = document.querySelector('#view');
            window.probe = {frames:[], error:null, stats:null};
            const p = window.probe;
            p.view = mirror({...args, canvas,
                onFrame: frame => {
                    const rgb = canvas.getContext('2d').getImageData(175,270,1,1).data;
                    p.frames.push({...frame,green:rgb[1]});
                },
                onState: m => { if (m.type === 'stats') p.stats = m; },
                onError: e => { p.error = e; }
            });
        }""",
            {"port": server.port, "ticket": grant["ticket"]},
        )
        await page.wait_for_function("probe.frames.length || probe.error", timeout=5000)
        error = await page.evaluate("probe.error")
        if error == "codec_unsupported" and codec == "h265":
            print("h265 unsupported by this browser. Use the h264 profile here.")
            return False
        assert not error, (codec, error)
        ep = demo.opened[-1]
        ep.selected = True
        ep.change()
        await page.wait_for_function("probe.frames.length >= 2 || probe.error", timeout=5000)
        await page.evaluate("probe.view.stats()")
        await page.wait_for_function("probe.stats || probe.error", timeout=5000)
        data = await page.evaluate("({frames:probe.frames,error:probe.error,stats:probe.stats})")
        assert not data["error"], data["error"]
        first, second = data["frames"][:2]
        assert first["width"] == 360 and first["height"] == 640
        assert first["green"] + 15 < second["green"]
        assert first["timestamp"] == 0 and second["timestamp"] == 16667
        assert first["stream"] == second["stream"] == data["stats"]["stream"]
        assert data["stats"]["client_dropped"] == 0
        await page.evaluate("probe.view.resync()")
        await page.wait_for_function("probe.frames.length >= 3 || probe.error", timeout=5000)
        assert not await page.evaluate("probe.error")
        print(f"{codec} {first['codec']}: 360x640 pixel change, PTS, ACK, resync, geometry OK")
        if media_python:
            for fps in (60, 120):
                await paced(page, ep, codec, fps, media_python)
        return True
    finally:
        await page.evaluate("window.probe?.view?.close()")
        command({"op": "close", "pane": pane["pane"]})


async def check_report(page):
    await page.goto(ORIGIN + "/audit.html")
    assert await page.locator("tbody > tr").count() == 10
    assert await page.locator(".blocked").count() == 1
    assert await page.locator("script,iframe,img,link").count() == 0
    for w in (1280, 390):
        await page.set_viewport_size({"width": w, "height": 850})
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert await page.evaluate("""() => {
            const table = document.querySelector('section');
            const decision = document.querySelector('.blocked .decision');
            const rect = decision.getBoundingClientRect();
            return table.scrollWidth <= table.clientWidth && rect.width > 0
                && rect.right <= innerWidth && decision.textContent === '已拒绝';
        }""")
    print("Audit: 10 rows, 1 denied, no scripts or overflow on 1280px / 390px page")


async def main(channel, require_hevc, media_python):
    demo = DemoProvider()
    server = Server(Gateway(Pool([demo])))
    await server.start()
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                channel=channel or None,
                headless=True,
                args=[
                    "--disable-background-networking",
                    "--disable-component-update",
                    "--disable-sync",
                    "--no-proxy-server",
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                ],
            )
            try:
                print("Chromium engine", browser.version)
                context = await browser.new_context(service_workers="block")
                # This synthetic origin has no network server. Scope Chromium's
                # loopback permission to this disposable context and origin.
                await context.grant_permissions(["local-network-access"], origin=ORIGIN)
                await context.route("**/*", assets)
                page = await context.new_page()
                await page.goto(ORIGIN + "/")
                await check_codec(page, server, demo, "h264", media_python)
                hevc = await check_codec(page, server, demo, "h265", media_python)
                if require_hevc and not hevc:
                    raise RuntimeError("HEVC WebCodecs unavailable")
                await check_report(page)
                await context.close()
            finally:
                await browser.close()
    finally:
        await server.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", default="", help="Installed browser channel (chrome, msedge)")
    parser.add_argument("--require-hevc", action="store_true")
    parser.add_argument(
        "--media-python", type=Path, help="Optional Python with PyAV for paced I/P sequences"
    )
    options = parser.parse_args()
    asyncio.run(main(options.channel, options.require_hevc, options.media_python))
