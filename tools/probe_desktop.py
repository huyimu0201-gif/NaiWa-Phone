# SPDX-License-Identifier: Apache-2.0
"""Exercise the production UI against a dedicated offline daemon in an isolated Chrome profile."""

from __future__ import annotations

import argparse
import asyncio
import base64
import os
import re
import secrets
import struct
import sys
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import aiohttp
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://tauri.localhost"
ASSETS = ROOT / "desktop" / "dist"
OUT = ROOT / "dist" / "phase25"
BRIDGE = """
// The test observes one real pixel via a separate 1x1 target. Repeated direct reads
// can switch Chromium's production-size display canvas to a software backing.
window.probeDetails = el => {
  const pixel=new OffscreenCanvas(1,1).getContext('2d',{alpha:false,willReadFrequently:false});
  return () => {
    const x=286*el.width/360, y=260*el.height/640;
    pixel.drawImage(el,x,y,1,1,0,0,1,1);
    return pixel.getImageData(0,0,1,1).data[1];
  };
}
window.__TAURI_INTERNALS__ = {
  async invoke(cmd, {request}) {
    if (cmd !== 'desktop') throw new Error('unavailable');
    const value = await window.probeIPC(JSON.parse(JSON.stringify(request)));
    if (value.error) throw new Error(value.error);
    return value;
  }
}
"""
ACTIONS = {
    "status",
    "devices",
    "checkup",
    "apps",
    "video_ticket",
    "open",
    "open_app",
    "stop_wireless",
    "approval_mode",
    "file_list",
    "file_push",
    "file_pull",
    "close",
    "report",
    "input",
    "takeover",
    "intercept",
    "resume",
    "decide",
    "guide",
    "rehearse",
    "config_preview",
    "pair_qr",
    "pair_code",
    "pair_status",
    "pair_connect",
    "pair_cancel",
    "playbook_list",
}


class LocalHost:
    """Test-only IPC binding with no listener. Only accepts the daemon just started here."""

    def __init__(self, http, url, token, temp):
        self.http = http
        self.url = url
        self.token = token
        self.temp = temp
        self.info = {"demo": True, "studio": False, "pinned": False}
        self.page = None
        self.saved = None
        self.undo = None
        self.gif = None
        self.review_mismatch = False
        self.wireless_mismatch = False
        self.stage = None
        self.slow_stage = False
        self.delayed_pair = False
        self.prepaint = []
        self.events = []
        self.points = []
        self.app_reloads = []
        self.input_acks = []
        self.active = True
        self.sizes = {"compact": (432, 722), "studio": (1320, 852)}
        self.calls = []

    async def op(self, op, **fields):
        async with self.http.post(
            self.url + "/v1/desktop",
            headers={"Authorization": "Bearer " + self.token},
            json={"op": op, **fields},
            allow_redirects=False,
        ) as reply:
            return await reply.json()

    async def invoke(self, source, body):
        assert source["frame"] == self.page.main_frame and source["frame"].url == ORIGIN + "/"
        op = body.pop("op")
        self.calls.append(op)
        if op == "host":
            return self.info
        if op == "window":
            action = body["action"]
            if action in self.sizes:
                self.info["studio"] = action == "studio"
                w, h = self.sizes[action]
                if action == "studio":
                    color = await self.page.evaluate(
                        "getComputedStyle(document.documentElement).backgroundColor"
                    )
                    from PIL import ImageColor

                    token = await self.page.evaluate(
                        "getComputedStyle(document.documentElement).getPropertyValue('--base').trim()"
                    )
                    assert color == f"rgb{ImageColor.getrgb(token)}", (color, token)
                    self.prepaint.append(color)
                await self.page.set_viewport_size({"width": w, "height": h})
            if action == "pin":
                self.info["pinned"] = not self.info["pinned"]
            if action == "close":
                await self.page.evaluate("dispatchEvent(new Event('naiwa-close'))")
            return self.info
        if op == "config_apply":
            if self.saved and self.saved[0] == body.get("id"):
                with (self.temp / "fresh-copy.toml").open("xb") as file:
                    file.write(self.saved[1])
                self.saved = None
                return {"created": True}
            return {"error": "preview_expired"}
        if op == "gif_save":
            self.gif = base64.b64decode(body["data"], validate=True)
            assert self.gif.startswith(b"GIF89a") and len(self.gif) < 8 << 20
            return {"created": True}
        if op in ("config_write", "config_rollback"):
            # Browser bridge has no native dialog. Never accept a path from the renderer.
            assert body["confirm"] is True
            path, bak = self.temp / "isolated.toml", self.temp / "isolated.toml.bak"
            if op == "config_write":
                assert self.saved and self.saved[0] == body["id"]
                with bak.open("xb") as f:
                    f.write(path.read_bytes())
                path.write_bytes(self.saved[1])
                self.saved = None
                self.undo = secrets.token_urlsafe(16)
                return {"backup": self.undo}
            assert self.undo and self.undo == body["backup"]
            path.write_bytes(bak.read_bytes())
            self.undo = None
            return {"restored": True}
        if op == "file_drag":
            assert self.stage and self.stage == body["id"]
            self.stage = None
            return {"dropped": True}
        if op == "file_stage":
            assert "path" not in body
            if self.slow_stage:
                await asyncio.sleep(0.35)
            name = "released.txt" if self.slow_stage else "staged.txt"
            result = await self.op("file_pull", path=str(self.temp / name), **body)
            assert "error" not in result, result
            self.stage = secrets.token_urlsafe(16)
            return {**result, "id": self.stage}
        if op not in ACTIONS or not self.active:
            return {"error": "lost_connection"}
        if op == "config_preview":
            self.saved = None
            pick = body.pop("pick")
            if pick:
                body["original"] = (self.temp / "isolated.toml").read_bytes().decode()
        if op == "input":
            self.events.append(body["action"])
            if body["action"] in ("tap", "swipe"):
                args = body["arguments"]
                self.points.append(tuple(args[k] for k in ("x", "y", "width", "height")))
        if op == "apps":
            self.app_reloads.append(body.get("refresh", False))
        if op in ("file_pull", "file_push"):
            assert "path" not in body
            if op == "file_push":
                assert body.pop("id") in {"drop1", "drop2"}
                body["path"] = str(self.temp / "演示.txt")
            else:
                body["path"] = str(self.temp / "copy.txt")
        started = time.perf_counter()
        r = await self.op(op, **body)
        if self.delayed_pair and op in ("pair_status", "pair_qr"):
            await asyncio.sleep(0.35)
        if op == "input":
            self.input_acks.append(round((time.perf_counter() - started) * 1000, 3))
        if "error" in r:
            print("daemon", op, r["error"])
            return r
        if op == "config_preview":
            r["id"] = secrets.token_urlsafe(16)
            r["writable"] = pick
            self.saved = (r["id"], r.pop("merged").encode())
        if op == "video_ticket":
            return {"port": int(self.url.rsplit(":", 1)[1]), "ticket": r["ticket"]}
        if op == "status":
            # Exercise the stop dialog with a stale route. The offline daemon
            # has only simulated USB sources and must refuse the mismatched stop.
            if self.wireless_mismatch:
                for s in r["surfaces"]:
                    assert s["route"] == "usb"
                    s["route"] = "wifi"
            for review in r["pending"]:
                review.pop("binding", None)
                if self.review_mismatch:
                    review["package"] = "org.example.notes"
        assert self.token not in str(r) and "unrelated-" not in str(r)
        return r


@asynccontextmanager
async def daemon():
    with TemporaryDirectory(prefix="naiwa-studio-") as folder:
        token = secrets.token_urlsafe(36)
        env = {key: value for key, value in os.environ.items() if not key.startswith("NAIWA_")}
        env["NAIWA_DESKTOP_TOKEN"] = token
        env["NAIWA_MCP_TOKEN"] = secrets.token_urlsafe(36)
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            str(ROOT / "run.py"),
            "serve",
            "--demo",
            "--demo-count",
            "4",
            "--demo-motion",
            "--no-console",
            "--port",
            "0",
            "--runtime-dir",
            folder,
            "--parent-stdin",
            env=env,
            cwd=ROOT,
            stdin=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
        )
        try:
            first = await asyncio.wait_for(process.stderr.readline(), 15)
            match = re.search(rb"(http://127\.0\.0\.1:\d+)/mcp", first)
            assert match and b"offline demo" in first, "offline daemon did not start"
            print("serve --demo --demo-motion --demo-count 4 / local IPC ready")
            async with aiohttp.ClientSession(
                trust_env=False, timeout=aiohttp.ClientTimeout(total=10)
            ) as http:
                host = LocalHost(http, match[1].decode(), token, Path(folder))
                host.pid = process.pid
                host.agent = env["NAIWA_MCP_TOKEN"]
                yield host
        finally:
            process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), 10)
            except TimeoutError:
                process.kill()
                await process.wait()
                raise
            assert process.returncode == 0, "daemon failed during shutdown"
            print("daemon exit 0")


async def assets(route):
    table = {
        "/": "index.html",
        "/pc_logo.png": "pc_logo.png",
        "/app.css": "app.css",
        "/dragon-pearl.svg": "dragon-pearl.svg",
        "/app.js": "app.js",
        "/audit-worker.js": "audit-worker.js",
        **{
            f"/{name}.webp": f"{name}.webp"
            for name in (
                "studio",
                "guide-welcome",
                "guide-mirror",
                "guide-local",
                "guide-cloud",
                "guide-dev",
                "stage-aurora-dark",
                "stage-aurora-light",
                "naiwa-hero-idle",
                "naiwa-badge",
                "pet-codex",
                "pet-claude",
                "pet-dsh",
                "pet-agy",
                "pet-gemini",
                "pet-agent",
            )
        },
        **{f"/{name}.png": f"{name}.png" for name in ("dragon", "clawd", "whale", "cat")},
    }
    target = table.get(route.request.url.removeprefix(ORIGIN))
    if not route.request.url.startswith(ORIGIN + "/") or not target:
        await route.abort()
        return
    await route.fulfill(
        path=ASSETS / target,
        headers={
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "worker-src 'self'; connect-src ws://127.0.0.1:*; frame-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'"
        },
    )


async def checkpoint(page, out, name):
    await page.wait_for_timeout(370)
    await page.locator(".app-mark,.pet-figure,.dragon-pearl").evaluate_all(
        "xs=>Promise.all(xs.map(x=>x.decode()))"
    )
    assert await page.locator(".pet-figure").evaluate_all(
        "xs=>xs.every(x=>x.naturalWidth===256 && x.naturalHeight===256)"
    )
    assert await page.locator(".app-mark").evaluate_all(
        "xs=>xs.every(x=>x.getAttribute('src')==='./pc_logo.png'&&x.naturalWidth===256)"
    )
    await page.screenshot(path=out / (name + ".png"), omit_background=True, timeout=18000)
    over = await page.evaluate("""() => [...document.querySelectorAll(
      'html,body,main,.drawer-content,.capsule,.agent-bar,.pet-dock,.panel,.scroll,.choices,.approval,.preview-commands,.demo-controls,.lane,.device,.settings-form'
    )].filter(e=>e.clientWidth&&e.scrollWidth>e.clientWidth+1)
        .map(e=>[e.className||e.tagName,e.clientWidth,e.scrollWidth])""")
    print("render", name, page.viewport_size, "overflow", over)
    assert not over


async def check_dragon_artwork(context):
    """Check the full-resolution contours away from the live video canvas."""

    def image(path, mime):
        return f"data:image/{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")

    art = await context.new_page()
    try:
        result = await art.evaluate(
            """async urls => {
                const alpha = await Promise.all(urls.map(async url => {
                    const img = new Image();
                    img.src = url;
                    await img.decode();
                    const ctx = new OffscreenCanvas(1254,1254).getContext('2d');
                    ctx.drawImage(img,0,0);
                    return ctx.getImageData(0,0,1254,1254).data;
                }));
                let coverage=0, spill=0;
                for(let i=3;i<alpha[0].length;i+=4) {
                    if(alpha[1][i]<=4) continue;
                    coverage++;
                    if(alpha[0][i]<240) spill++;
                }
                return {coverage,spill};
            }""",
            [
                image(ROOT / "brand/pets/dragon.png", "png"),
                image(ASSETS / "dragon-pearl.svg", "svg+xml"),
            ],
        )
        print("Codex SVG coverage at 1254px", result)
        assert result["coverage"] > 10000 and not result["spill"]
    finally:
        await art.close()


async def check_pets(page, *, working):
    dock = page.locator(".pet-dock")
    await dock.locator(".pet-figure").nth(3).wait_for()
    await wait_js(
        page,
        """()=>!document.querySelector('.handset').getAnimations()
        .some(a=>a.playState==='running')""",
    )
    await dock.locator(".pet-figure,.dragon-pearl").evaluate_all(
        "xs=>Promise.all(xs.map(x=>x.decode()))"
    )
    result = await dock.evaluate("""el=>{
      const images = [...el.querySelectorAll('.pet-figure')];
      const figures=images.map(e=>e.closest('.naiwa').getAttribute('data-species'));
      const active=images.filter(e=>e.getAnimations().length).length;
      const glaze=el.querySelector('.dragon .dragon-pearl');
      // The full-size pearl is verified by check_dragon_artwork. At dock
      // scale it must decode but stay hidden so the contour gaps are clear.
      const pearl=glaze && glaze.naturalWidth===1254 && getComputedStyle(glaze).display==='none' &&
        !glaze.getClientRects().length && getComputedStyle(images[0]).display!=='none' &&
        el.querySelectorAll('.dragon-pearl').length===1;
      const rects=images.map(e=>e.getBoundingClientRect());
      const space=rects.every((r,i)=>r.x>=0 && r.y>=0 && r.right<=innerWidth && r.bottom<=innerHeight
          && r.width>25 && (!i || r.left>=rects[i-1].right-1));
      return {figures,active,space,pearl,dpr:devicePixelRatio,
        badges:el.querySelectorAll('.pet-signal').length,
        animations:el.getAnimations({subtree:true}).length,
        glass:getComputedStyle(el).backdropFilter.includes('blur')};
    }""")
    print("pets", result)
    assert result["figures"] == ["dragon", "clawd", "whale", "cat"]
    assert result["pearl"] and result["space"] and not result["glass"] and result["dpr"] >= 2
    assert result["badges"] == (4 if working else 0)
    if working:
        assert result["active"] == 4
    else:
        assert result["animations"] == 0


async def pet_evidence(host, page, out):
    """No DOM mocks. Four demo leases on four devices, including the selected main pane."""
    await page.locator(".pet.working").nth(3).wait_for()
    await page.mouse.move(192, 134)
    await page.locator(".toast,.capsule.shown").first.wait_for(state="hidden")
    await page.wait_for_timeout(340)
    await check_pets(page, working=True)
    await checkpoint(page, out, "21-compact-team")
    # Move the real handoff bar out of the close-up with a pointer gesture.
    # Neither drag may leak through to the phone canvas or trigger takeover.
    bar = page.locator(".agent-bar")

    async def move_bar(up: bool):
        initial = (len(host.events), host.calls.count("intercept"))
        bounds = await bar.bounding_box()
        x, y = bounds["x"] + 40, bounds["y"] + bounds["height"] / 2
        await page.mouse.move(x, y)
        await page.mouse.down()
        await page.mouse.move(x, y + (-96 if up else 96), steps=6)
        await page.mouse.up()
        await page.locator(".agent-bar:not(.low)" if up else ".agent-bar.low").wait_for()
        assert initial == (len(host.events), host.calls.count("intercept"))

    await move_bar(False)
    # Take an additional 3x scale detail directly from Chromium. Include the lower
    # bezel so a cut-off badge or any overlap with the video is visible.
    await host.cdp.send(
        "Emulation.setDeviceMetricsOverride",
        {"width": 432, "height": 722, "deviceScaleFactor": 3, "mobile": False},
    )
    try:
        await page.wait_for_timeout(230)
        await check_pets(page, working=True)
        await host.cdp.send(
            "Emulation.setDefaultBackgroundColorOverride",
            {"color": {"r": 0, "g": 0, "b": 0, "a": 0}},
        )
        snap = await host.cdp.send(
            "Page.captureScreenshot",
            {
                "format": "png",
                "fromSurface": True,
                "clip": {"x": 0, "y": 610, "width": 432, "height": 112, "scale": 1},
            },
        )
        data = base64.b64decode(snap["data"])
        dimensions = struct.unpack(">II", data[16:24])
        print("3x dock screenshot pixels", dimensions)
        assert dimensions == (1296, 336)
        (out / "22-dock-3x.png").write_bytes(data)
    finally:
        await host.cdp.send("Emulation.setDefaultBackgroundColorOverride")
        await host.cdp.send(
            "Emulation.setDeviceMetricsOverride",
            {"width": 432, "height": 722, "deviceScaleFactor": 2, "mobile": False},
        )
    await move_bar(True)
    print("handoff strip moved up and down: no touch or takeover")
    dock = page.locator(".pet-dock")
    rect = await page.locator("canvas").bounding_box()
    await page.get_by_role("button", name="隐藏奶蛙", exact=True).click()
    await dock.locator(".quick-label").wait_for()
    assert not await dock.locator(".naiwa").count()
    assert await page.locator("canvas").bounding_box() == rect
    await page.keyboard.press("Alt+m")
    await dock.locator(".pet.working").nth(3).wait_for()
    await page.emulate_media(reduced_motion="reduce")
    await page.wait_for_timeout(230)
    assert await dock.evaluate("e=>e.getAnimations({subtree:true}).length") == 0
    assert await dock.locator(".pet-signal").count() == 4
    await page.emulate_media(reduced_motion="no-preference")
    await check_pets(page, working=True)
    print("four portraits, minus and Alt+M; screen unchanged, OS reduced motion = 0 animations")


async def idle_inputs(host, page, out):
    canvas = page.locator("canvas")
    xy = {"x": 286, "y": 260}
    before = await canvas.evaluate("e=>probeDetails(e)()")
    await canvas.click(position=xy)
    await wait_js(
        page, "v=>Math.abs(probeDetails(document.querySelector('canvas'))()-v)>12", before
    )
    assert host.events == ["tap"] and "takeover" not in host.calls
    assert host.points == [(858, 780, 1080, 1920)], host.points
    await canvas.click(position={"x": 96, "y": 186})
    await page.keyboard.insert_text("中文")
    await page.locator(".demo-editor").filter(has_text="2 字符").wait_for()
    assert host.events == ["tap", "tap", "text"]
    assert "中文" not in await page.locator("body").inner_text()
    await page.mouse.move(192, 300)
    await page.mouse.wheel(0, -150)
    await page.wait_for_timeout(260)
    await page.mouse.down()
    await page.mouse.move(84, 295, steps=5)
    await page.mouse.up()
    await page.locator('canvas[data-app="org.example.reader"]').wait_for()
    assert host.events[-2:] == ["swipe", "swipe"], host.events
    assert all(p[2:] == (1080, 1920) for p in host.points[-2:])
    print("full source points: tap (858, 780), wheel and drag at 1080x1920")
    assert "takeover" not in host.calls
    await page.keyboard.press("Alt+h")
    await page.locator('canvas[data-app="org.example.notes"]').wait_for()
    await page.wait_for_timeout(240)
    # Compare the actual decoded frame as well as the status target. A change
    # of the application's label alone cannot meet this check.
    host.notes = await canvas.evaluate("""e=>{
      const c=new OffscreenCanvas(36,64).getContext('2d');
      c.drawImage(e,0,0,36,64);
      return [...c.getImageData(0,0,36,64).data];
    }""")
    print("idle click / Chinese keyboard / first wheel / first drag / home: sent once, no takeover")


async def folder_flow(host, page, out):
    def button(label):
        return page.get_by_role("button", name=label, exact=True)

    await button("文件").click()
    await page.get_by_text("NaiWa 说明.txt", exact=True).wait_for()
    selector = page.get_by_label("手机目录", exact=True)
    assert await selector.locator("option").all_text_contents() == [
        "Download",
        "Pictures",
        "DCIM",
        "Documents",
    ]
    await selector.select_option("Pictures")
    await page.get_by_text("文件夹为空", exact=True).wait_for(state="hidden")
    await button("示例").click()
    await page.locator(".path-up").filter(has_text="Pictures/示例").wait_for()
    await page.get_by_text("文件夹为空", exact=True).wait_for()
    data = "来自本地临时文件的内容".encode()
    (host.temp / "演示.txt").write_bytes(data)
    await page.evaluate(
        "dispatchEvent(new CustomEvent('naiwa-drop',{detail:{ids:['drop1','drop2']}}))"
    )
    await page.locator(".files bdi").filter(has_text="演示 (1).txt").wait_for()
    assert host.calls.count("file_push") == 2
    (host.temp / "copy.txt").write_bytes(b"keep")
    await button("另存 演示 (1).txt").click()
    await page.locator(".capsule-notice").filter(has_text="已另存").wait_for()
    assert (host.temp / "copy.txt").read_bytes() == b"keep"
    assert (host.temp / "copy (1).txt").read_bytes() == data
    row = page.locator(".drag-file").first
    stages, drags = host.calls.count("file_stage"), host.calls.count("file_drag")
    await row.click()
    await row.hover()
    await page.mouse.down()
    await page.wait_for_timeout(160)
    assert host.calls.count("file_stage") == stages
    await page.mouse.move(108, 254, steps=4)
    await page.locator(".capsule-notice").filter(has_text="文件已拖出").wait_for()
    await page.mouse.up()
    assert host.calls.count("file_stage") == stages + 1
    assert host.calls.count("file_drag") == drags + 1
    assert (host.temp / "staged.txt").read_bytes() == data
    host.slow_stage = True
    await row.hover()
    await page.mouse.down()
    await page.mouse.move(108, 254, steps=2)
    await row.filter(has_text="正在准备").wait_for()
    await page.mouse.up()
    await row.filter(has_text="正在准备").wait_for(state="hidden")
    assert host.calls.count("file_stage") == stages + 2
    assert host.calls.count("file_drag") == drags + 1
    host.slow_stage = False
    print("ordinary file click and held press: no download, early release: no late drag")
    await page.locator(".capsule-notice").wait_for(state="hidden")
    await checkpoint(page, out, "17-transfer")
    print("four roots, subfolder, 2-file drop, staged outbound drag and save-as without overwrite")


async def layout_flow(host, page):
    def button(label):
        return page.get_by_role("button", name=label, exact=True)

    sizes = (
        """()=>['.sidebar','.stage','.inspector'].map(k=>document.querySelector(k).clientWidth)"""
    )
    assert await page.evaluate(sizes) == [240, 704, 360]
    assert host.prepaint and await page.evaluate("!document.documentElement.dataset.resize")
    await button("折叠侧栏").click()
    assert await page.evaluate(sizes) == [56, 888, 360]
    await button("展开侧栏").click()
    split = page.get_by_role("separator", name="任务栏宽度")
    await split.hover()
    await page.mouse.down()
    await page.mouse.move(853, 390, steps=4)
    await page.mouse.up()
    await wait_js(page, "()=>localStorage.getItem('naiwa.ui.inspector')==='400'")
    assert await page.evaluate(sizes) == [240, 664, 400]
    await split.press("Home")
    assert await page.evaluate(sizes) == [240, 764, 300]
    await split.press("ArrowLeft")
    assert await page.evaluate(sizes) == [240, 760, 304]
    await split.dblclick()
    assert await page.evaluate(sizes) == [240, 704, 360]
    print(
        "1320x852: 8px safe / 240,704,360 / rail 56 / persisted drag 400 / keyboard 300..304 / double-click reset"
    )


async def takeover_flow(host, page):
    canvas = page.locator("canvas")
    box = await canvas.bounding_box()
    pos = {"x": 286 * box["width"] / 360, "y": 260 * box["height"] / 640}
    count = len(host.events)
    before = await canvas.evaluate("e=>probeDetails(e)()")
    await canvas.click(position=pos)
    resume = page.get_by_role("button", name="允许 Agent 继续", exact=True)
    await resume.wait_for()
    assert len(host.events) == count and host.calls.count("intercept") == 1
    await canvas.click(position=pos)
    await wait_js(
        page, "v=>Math.abs(probeDetails(document.querySelector('canvas'))()-v)>12", before
    )
    await page.wait_for_timeout(380)
    assert host.events[count:] == ["tap"], host.events
    assert (await host.op("status"))["handoffs"] == ["demo-1"]
    await resume.click()
    await page.get_by_role("button", name="接管设备", exact=True).wait_for()
    host.events.clear()
    print(
        "active: takeover click swallowed, next click 1 tap and visible change, no replay or cross-device pause"
    )


async def held_press_flow(host, page):
    """A real lease joins between pointerdown and pointerup, including two cancel paths."""
    canvas = page.locator("canvas")
    target = dict(device="demo-1", virtual=False)
    for mode in ("blur", "generation", "hold"):
        await page.locator(".agent-bar").wait_for(state="hidden")
        await page.wait_for_selector("main[data-playing=true]")
        rect = await canvas.bounding_box()
        x, y = rect["x"] + rect["width"] * 0.7, rect["y"] + rect["height"] * 0.42
        count, attempts = len(host.events), host.calls.count("intercept")
        await page.mouse.move(x, y)
        await canvas.evaluate("e=>e.onpointerdown=event=>{window.heldId=event.pointerId}")
        await page.mouse.down()
        try:
            assert await canvas.evaluate("e=>e.hasPointerCapture(heldId)")
            if mode == "blur":
                await page.evaluate("dispatchEvent(new Event('blur'))")
            elif mode == "generation":
                s = (await host.op("status"))["surfaces"][0]
                assert s["device"] == "demo-1" and not s["virtual"]
                change = await host.op(
                    "input",
                    **target,
                    epoch=s["epoch"],
                    stream=s["video"]["stream"],
                    generation=s["video"]["generation"],
                    action="launch",
                    arguments={"package": "org.example.reader"},
                )
                assert change["dispatched"] is True, change
                await page.locator('canvas[data-app="org.example.reader"]').wait_for()
            assert (await host.op("rehearse", scenario="team", **target))["started"]
            expected = "允许 Agent 继续" if mode == "hold" else "接管设备"
            await page.get_by_role("button", name=expected, exact=True).wait_for()
        finally:
            await page.mouse.up()
        await page.wait_for_timeout(250)
        assert host.events[count:] == []
        assert host.calls.count("intercept") == attempts + int(mode == "hold")
        handoffs = (await host.op("status"))["handoffs"]
        if mode == "hold":
            assert handoffs == ["demo-1"]
            before = await canvas.evaluate("e=>probeDetails(e)()")
            await page.mouse.click(x, y)
            await wait_js(
                page, "v=>Math.abs(probeDetails(document.querySelector('canvas'))()-v)>12", before
            )
            assert host.events[count:] == ["tap"]
            await page.get_by_role("button", name=expected, exact=True).click()
            await page.get_by_role("button", name="接管设备", exact=True).wait_for()
        else:
            assert handoffs == []
        assert (await host.op("rehearse", scenario="stop"))["started"]
    print(
        "held press: blur/app switch cancelled, same frame + new Agent intercepted once, 0 replay, next tap observed"
    )


async def refresh_apps_flow(host, page):
    search = page.get_by_role("searchbox", name="搜索应用")
    start = len(host.app_reloads)
    await search.fill("笔记+（工作）")
    await page.get_by_text("没有匹配的应用", exact=True).wait_for()
    await page.get_by_role("button", name="刷新应用", exact=True).click()
    async with asyncio.timeout(3):
        while len(host.app_reloads) < start + 2:
            await asyncio.sleep(0.04)
    await search.fill("计算")
    await page.get_by_text("org.example.calculator", exact=True).wait_for()
    await search.fill("")
    await page.get_by_text("org.example.notes", exact=True).wait_for()
    assert host.app_reloads[start:] == [False, True, False, False]
    print("literal launcher punctuation, manual cache bypass once, next searches reused inventory")


async def exercise(host, page, out, quick, decoder):
    await page.goto(ORIGIN + "/", wait_until="networkidle")
    await page.wait_for_selector("main[data-playing=true]")
    await page.mouse.move(192, 134)
    await page.wait_for_timeout(2300)
    dimensions = await page.locator("canvas").evaluate("""e=>{
      const m=e.performanceCounters;
      return [m.sourceWidth,m.sourceHeight,e.width,e.height]
    }""")
    print("idle source and backing dimensions", dimensions)
    assert dimensions == [1080, 1920, 720, 1280]
    await checkpoint(page, out, "01-compact")
    await page.locator(".pet-dock.collapsed .quick-label").wait_for()
    assert not await page.locator(".agent-bar,.pet-dock .naiwa,.capsule.shown").count()
    assert not await page.evaluate("document.getAnimations().length")
    assert await page.locator(".pet-dock").evaluate("""e=>e.getBoundingClientRect().top >
        document.querySelector('canvas').getBoundingClientRect().bottom""")
    print("idle: canvas unobstructed, no active animations")
    if not quick:
        await idle_inputs(host, page, out)
    rim = await page.locator(".edge-tab").bounding_box()
    assert rim["width"] >= 24 and rim["height"] >= 112
    x, y = rim["x"] + 10, rim["y"] + 30
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x - 76, y, steps=6)
    await page.mouse.up()
    await page.get_by_text("org.example.notes", exact=True).wait_for()
    await page.locator(".drawer-head .app-mark").wait_for()
    await checkpoint(page, out, "02-drawer")
    if not quick:
        await refresh_apps_flow(host, page)
        await folder_flow(host, page, out)
        await page.get_by_role("button", name="连接", exact=True).click()
        assert not await page.locator(".advanced").evaluate("e=>e.open")
        primary = await page.get_by_role("button", name="应用连接设置").bounding_box()
        region = await page.locator(".drawer-content").bounding_box()
        assert primary["y"] + primary["height"] <= region["y"] + region["height"]
        await page.locator(".capsule-notice").wait_for(state="hidden")
        await checkpoint(page, out, "18-connection")
        handle = await page.locator(".pull").bounding_box()
        await page.mouse.move(handle["x"] + 75, handle["y"] + 8)
        await page.mouse.down()
        await page.mouse.move(handle["x"] + 75, handle["y"] + 109, steps=8)
        await page.mouse.up()
    else:
        await page.keyboard.press("Escape")
    await page.locator(".drawer").wait_for(state="hidden")
    if not quick:
        await page.keyboard.press("Alt+d")
        reader = page.get_by_role("button", name="在当前屏打开 Reader", exact=True)
        assert await reader.is_enabled()
        assert await page.get_by_role(
            "button", name="另开独立桌面窗口 计算器", exact=True
        ).is_enabled()
        await reader.click()
        await page.locator('canvas[data-app="org.example.reader"]').wait_for()
        await page.locator(".drawer").wait_for(state="hidden")
        await page.wait_for_timeout(260)
        distance = await page.locator("canvas").evaluate(
            """(e,notes)=>{
          const c=new OffscreenCanvas(36,64).getContext('2d');
          c.drawImage(e,0,0,36,64);
          const px=c.getImageData(0,0,36,64).data;
          return px.reduce((total,n,i)=>total+Math.abs(n-notes[i]),0)/px.length
        }""",
            host.notes,
        )
        assert distance > 8, distance
        print("Notes to Reader decoded pixel mean delta", round(distance, 2))
        await page.wait_for_timeout(2000)
        await checkpoint(page, out, "28-reader")
    await page.evaluate("window.firstCanvas=document.querySelector('canvas')")
    first = host.calls.count("video_ticket")
    await page.get_by_role("button", name="展开 Studio", exact=True).click()
    await page.locator(".guide-skip").click()
    await page.get_by_role("button", name="多机协作", exact=True).click()
    await page.locator(".lane").nth(3).wait_for()
    await page.locator(".check-grid button").nth(5).wait_for()
    await page.wait_for_timeout(2150)
    await page.locator(".titlebar .app-mark").wait_for()
    await checkpoint(page, out, "03-studio")
    assert await page.evaluate("firstCanvas===document.querySelector('canvas')")
    assert host.calls.count("video_ticket") == first
    assert host.calls.count("report") == 0
    print("one canvas and subscription across modes; lanes use status only")
    await layout_flow(host, page)
    if not quick:
        await takeover_flow(host, page)
        await complete(host, page, out, decoder)


async def theme_roundtrip(page):
    """Check the painted scroll layer. Computed styles alone missed stale pixels on Edge."""
    from io import BytesIO

    from PIL import Image, ImageColor

    panel = page.locator(".tool-page")
    await panel.evaluate("el => Promise.all(el.getAnimations().map(a => a.finished))")
    bounds = await panel.bounding_box()
    # Inside the left padding, clear of panel shadows, scrollbars and text.
    clip = {"x": bounds["x"] + 5, "y": bounds["y"] + 24, "width": 2, "height": 2}
    initial = await page.locator("html").get_attribute("data-theme")
    await page.get_by_test_id("theme-trigger").click()
    for theme in ("clay", "crystal", "obsidian", "parchment", initial):
        await page.get_by_test_id("theme-popover").locator(f'[data-theme-choice="{theme}"]').click()
        await page.locator(f'html[data-theme="{theme}"]').wait_for()
        token = await panel.evaluate("el => getComputedStyle(el).getPropertyValue('--base').trim()")
        with Image.open(BytesIO(await page.screenshot(clip=clip))) as image:
            pixel = image.convert("RGB").getpixel((0, 0))
        assert pixel == ImageColor.getrgb(token), (theme, token, pixel)
    await page.keyboard.press("Escape")


async def complete(host, page, out, decoder):
    def button(text):
        return page.get_by_role("button", name=text, exact=True)

    def nav(text):
        return page.locator(".sidebar nav").get_by_role("button", name=text, exact=True)

    async def switch_screen():
        await page.locator("main[data-playing=true]").wait_for()
        await wait_js(page, "()=>document.querySelector('canvas').performanceCounters?.painted>8")

    await page.locator(".to-compact").click()
    await pet_evidence(host, page, out)
    await page.set_viewport_size({"width": 310, "height": 506})
    await page.locator(".pet.working").nth(3).wait_for()
    await checkpoint(page, out, "19-narrow-team")
    await check_pets(page, working=True)
    await page.keyboard.press("Alt+s")
    await page.locator(".lane").nth(3).wait_for()
    await page.set_viewport_size({"width": 900, "height": 600})
    await checkpoint(page, out, "04-small")
    await page.set_viewport_size({"width": 1320, "height": 852})
    await button("偏好设置").click()
    mode = page.get_by_role("switch", name="严格模式")
    assert await mode.get_attribute("aria-checked") == "false"
    assert (await host.op("status"))["approval_mode"] == "payments-only"
    await mode.click()
    await page.locator(".settings-form section:nth-child(3) .switch[aria-checked=true]").wait_for()
    assert (await host.op("status"))["approval_mode"] == "strict"
    await mode.click()
    await page.locator(".settings-form section:nth-child(3) .switch[aria-checked=false]").wait_for()
    assert (await host.op("status"))["approval_mode"] == "payments-only"
    motion = page.get_by_role("switch", name="减少动画")
    await motion.click()
    await page.locator("main.reduce").wait_for()
    await page.locator(".pet-family").scroll_into_view_if_needed()
    await checkpoint(page, out, "23-pet-settings")
    await nav("工作台").click()
    await switch_screen()
    assert await page.locator(".pet-row").evaluate("e=>e.getAnimations({subtree:true}).length") == 0
    assert await page.locator(".pet.working .pet-signal").count() == 4
    print("user reduced motion = 0 animations, 4 visible status badges")
    await button("偏好设置").click()
    await motion.click()
    await nav("工作台").click()
    await switch_screen()
    await page.locator(".toast").wait_for(state="hidden")
    # Inject only a mismatched status label, never a real or simulated decision.
    host.review_mismatch = True
    await button("发起审批").click()
    await page.get_by_role("dialog").wait_for()
    await button("刷新画面").wait_for()
    assert await button("复核并允许").is_disabled()
    await checkpoint(page, out, "29-stale-review")
    host.review_mismatch = False
    await button("刷新画面").click()
    await page.locator(".approval dd").filter(has_text="org.example.reader").wait_for()
    await page.locator(".approval .dragon.pose-approval_pending .bell").wait_for()
    await page.locator('canvas[data-app="org.example.reader"]').wait_for()
    await wait_js(page, "()=>!document.querySelector('.review-actions .primary').disabled")
    await checkpoint(page, out, "05-approval")
    await button("拒绝").click()
    await page.get_by_role("dialog").wait_for(state="hidden")
    assert host.calls.count("decide") == 1
    await page.locator(".lane.denied").filter(has_text="已拒绝").wait_for()
    await page.locator(".toast").filter(has_text="已拒绝").wait_for()
    assert not await page.locator(".pet.error,.lane.error").count()
    await page.locator(".pet.denied .dragon.pose-denied").wait_for()
    await checkpoint(page, out, "24-denied")
    await button("发起审批").click()
    await page.get_by_role("dialog").wait_for()
    await button("复核并允许").click()
    await page.get_by_role("dialog").wait_for(state="hidden")
    assert host.calls.count("decide") == 2
    await button("交给我").click()
    await button("允许 Agent 继续").wait_for()
    await page.locator(".toast").wait_for(state="hidden")
    await page.locator(".pet.handoff .dragon.pose-handoff").wait_for()
    hint = await page.locator(".agent-bar").inner_text()
    assert all(w in hint for w in ("本设备", "demo-1", "Codex", "恢复后重新观察")), hint
    await checkpoint(page, out, "06-handoff")
    assert (await host.op("status"))["handoffs"] == ["demo-1"]
    canvas = page.locator("canvas")

    async def at(x, y):
        rect = await canvas.bounding_box()
        return {"x": x * rect["width"] / 360, "y": y * rect["height"] / 640}

    before = await canvas.evaluate("e=>probeDetails(e)()")
    await canvas.click(position=await at(286, 260))
    await wait_js(
        page,
        "v=>Math.abs(probeDetails(document.querySelector('canvas'))()-v)>12",
        before,
    )
    assert host.events == ["tap"]
    await canvas.click(position=await at(97, 179))
    await page.keyboard.insert_text("笔记")
    await host.cdp.send(
        "Input.imeSetComposition", {"text": "naiwa", "selectionStart": 5, "selectionEnd": 5}
    )
    await page.locator(".preedit").wait_for()
    await host.cdp.send("Input.insertText", {"text": "奶蛙"})
    await page.locator(".preedit").wait_for(state="hidden")
    await page.keyboard.press("Space")
    await page.keyboard.press("Control+Shift+a")
    await page.keyboard.press("Control+a")
    await page.keyboard.press("ArrowLeft")
    await page.wait_for_timeout(300)
    assert host.events == ["tap", "tap", "text", "text", "key", "shortcut", "key"], host.events
    print("IME composition committed once; Space, Ctrl+A, arrow dispatched in order")
    await click_latency(host, page, canvas, await at(286, 260))
    await button("允许 Agent 继续").click()
    await button("接管设备").wait_for()
    await page.locator(".toast").wait_for(state="hidden")
    await checkpoint(page, out, "07-resumed")
    assert not (await host.op("status"))["handoffs"]
    await page.locator(".lane").first.click()
    await page.locator(".timeline button").first.wait_for()
    audit = await page.locator(".timeline").inner_text()
    assert all(
        word in audit for word in ("已允许", "已拒绝", "phone_handoff", "已恢复", "恢复本设备")
    ), audit
    await button("导出操作复盘 GIF").click()
    await page.locator(".toast").filter(has_text="已保存操作复盘 GIF").wait_for()
    assert host.calls.count("gif_save") == 1
    from io import BytesIO

    from PIL import Image

    with Image.open(BytesIO(host.gif)) as gif:
        assert gif.size == (720, 400)
        assert gif.n_frames == await page.locator(".timeline button").count()
        frames = set()
        for index in range(gif.n_frames):
            gif.seek(index)
            frames.add(gif.convert("RGB").tobytes())
        assert len(frames) == gif.n_frames
        print("worker GIF89a", gif.size, gif.n_frames, "unique frames", len(host.gif), "bytes")
    (out / "30-replay.gif").write_bytes(host.gif)
    await button("播放").click()
    await wait_js(page, "()=>document.querySelector('input[type=range]').value==='1'")
    await button("暂停").click()
    await page.locator(".timeline button").last.click()
    await checkpoint(page, out, "08-replay")
    await button("HTML 报告").click()
    frame = page.frame_locator("iframe")
    await frame.locator("tbody tr").first.wait_for()
    assert not await frame.locator("a,script,img,iframe").count()
    assert await page.locator("iframe").get_attribute("sandbox") == ""
    denied = frame.locator("tbody tr.denied td.outcome")
    assert (await denied.all_text_contents()) == ["已拒绝"]
    assert (
        await frame.locator("body").evaluate("e=>getComputedStyle(e).backgroundColor")
        == "rgb(20, 21, 23)"
    )
    viewport = await frame.locator("body").evaluate("()=>[innerWidth,innerHeight]")
    outer = await page.locator("iframe").bounding_box()
    assert all(abs(viewport[i] - outer[k]) <= 1 for i, k in enumerate(("width", "height"))), (
        viewport,
        outer,
    )
    print("sandbox report viewport", viewport, "matches embedded bounds")
    await page.locator(".toast").wait_for(state="hidden")
    await denied.scroll_into_view_if_needed()
    await checkpoint(page, out, "09-audit")
    await nav("设备体检").click()
    await page.locator(".check-row").nth(5).wait_for()
    retry = button("复查文字输入")
    await retry.wait_for()
    checks = host.calls.count("checkup")
    await retry.click()
    await page.get_by_role("button", name="重新体检", exact=True).wait_for()
    assert host.calls.count("checkup") == checks + 1
    print("input focus unknown: one inline recheck, no text or key sent")
    await checkpoint(page, out, "10-checkup")
    await page.get_by_label("选择品牌").select_option("xiaomi")
    await page.get_by_text("小米 / Redmi / POCO", exact=True).wait_for()
    await nav("无线配对").click()
    await button("生成单次二维码").click()
    await page.locator(".matrix").wait_for()
    await page.keyboard.press("Alt+p")
    await page.locator(".titlebar button[aria-label=窗口置顶][aria-pressed=true]").wait_for()
    assert await page.locator(".matrix").is_visible()
    await page.keyboard.press("Alt+p")
    await checkpoint(page, out, "11-wireless")
    for index in range(10):
        if index:
            await button("生成单次二维码").click()
            await page.locator(".matrix").wait_for()
        host.delayed_pair = index in {3, 7}
        if host.delayed_pair:
            # Cancel while the previous status response is still in flight.
            await page.wait_for_timeout(1010)
        await button("取消配对").click()
        assert not await page.locator(".matrix,.pair-form [role=status]").count()
        polls = host.calls.count("pair_status")
        await page.wait_for_timeout(5100)
        assert polls == host.calls.count("pair_status")
        assert not await page.locator(".matrix,.pair-form [role=status]").count()
        assert await button("生成单次二维码").is_visible()
        assert host.calls.count("pair_qr") == host.calls.count("pair_cancel") == index + 1
    assert not await page.locator(".matrix,.pair-form [role=status]").count()
    assert host.calls.count("pair_qr") == 10
    print(
        "pairing cycles: 10 generate, 10 cancel, each observed 5.1s, 0 new polls, QR or countdown"
    )
    host.delayed_pair = True
    await button("生成单次二维码").click()
    await button("取消配对").click()
    await button("生成单次二维码").click()
    await page.locator(".matrix").wait_for()
    await button("取消配对").click()
    await page.wait_for_timeout(200)
    assert host.calls.count("pair_qr") == host.calls.count("pair_cancel") == 12
    host.delayed_pair = False
    print("cancel during creation and immediately start a new request: old grant revoked")
    await button("生成单次二维码").click()
    await page.locator(".matrix").wait_for()
    await nav("设备体检").click()
    await nav("无线配对").click()
    await button("生成单次二维码").click()
    await page.locator(".matrix").wait_for()
    for state in ("false", "true"):
        await page.evaluate(
            f"dispatchEvent(new CustomEvent('naiwa-visibility',{{detail:{state}}}))"
        )
        await page.wait_for_timeout(200)
    await button("生成单次二维码").wait_for()
    assert host.calls.count("pair_qr") == host.calls.count("pair_cancel") == 14
    print("navigation and hide/restore: two additional pairing grants revoked")
    await button("配对码").click()
    await page.locator("input[name=address]").fill("192.0.2.1:39877")
    await page.locator("input[name=code]").fill("000000")
    await button("配对设备").click()
    await page.get_by_role("status").filter(has_text="已连接").wait_for()
    assert not await page.locator("input[name=code]").input_value()
    original = b"\xef\xbb\xbf# unrelated-keep\r\nfoo = 1\r\n"
    (host.temp / "isolated.toml").write_bytes(original)
    await nav("MCP 配置").click()
    await page.locator("pre").filter(has_text="naiwa_phone").wait_for()
    await theme_roundtrip(page)
    for client in ("Claude Code", "Claude Desktop", "DSH", "Cursor", "agy", "Codex"):
        await button(client).click()
        await page.locator("pre").filter(has_text="naiwa_phone").wait_for()
    await button("选择配置文件").click()
    await page.get_by_text("TOML · 合并").wait_for()
    switch = page.get_by_role("switch", name="允许更新已有的同名注册")
    await switch.click()
    await page.get_by_text("选项已更改", exact=False).wait_for()
    assert not await button("写入所选文件").count()
    await button("选择配置文件").click()
    await page.locator("pre").filter(has_text="naiwa_phone").wait_for()
    assert "unrelated" not in await page.locator("pre").inner_text()
    await button("另存配置副本").click()
    await page.get_by_text("已另存配置副本", exact=False).wait_for()
    path = host.temp / "isolated.toml"
    assert path.read_bytes() == original
    assert (host.temp / "fresh-copy.toml").read_bytes().startswith(original)
    await button("选择配置文件").click()
    await button("写入所选文件").click()
    await checkpoint(page, out, "12-config")
    await button("取消").click()
    assert path.read_bytes() == original and "config_write" not in host.calls
    await button("写入所选文件").click()
    await button("确认备份并写入").click()
    await button("回滚上次写入").wait_for()
    assert path.read_bytes() == (host.temp / "fresh-copy.toml").read_bytes()
    assert (host.temp / "isolated.toml.bak").read_bytes() == original
    await button("Cursor").click()
    await button("空白模板").click()
    await page.locator(".code-panel pre").filter(has_text="naiwa_phone").wait_for()
    await button("回滚上次写入").click()
    assert "写入 Codex" in await page.locator(".confirm-write").inner_text()
    assert not await page.locator(".code-panel pre").count()
    await button("取消").click()
    assert path.read_bytes() != original and "config_rollback" not in host.calls
    await page.get_by_text("JSONC · 新建").wait_for()
    await page.locator(".code-panel pre").filter(has_text="naiwa_phone").wait_for()
    await button("回滚上次写入").click()
    await button("确认回滚").click()
    await page.get_by_text("已回滚", exact=False).wait_for()
    assert path.read_bytes() == original
    print(
        "six client previews; temp-only copy, diff, cancel, confirm, .bak and rollback: "
        "BOM/CRLF byte-identical, Codex receipt isolated from Cursor preview"
    )
    await nav("工作台").click()
    await switch_screen()
    await page.locator(".device").nth(1).click()
    await switch_screen()
    assert len((await host.op("status"))["panes"]) == 2
    await button("接管设备").click()
    await button("恢复 demo-2").wait_for()
    await page.locator(".device").first.click()
    await switch_screen()
    await button("恢复 demo-2").click()
    await button("恢复 demo-2").wait_for(state="hidden")
    assert not (await host.op("status"))["handoffs"]
    await button("停止演示").click()
    await page.locator(".lane.done").nth(3).wait_for()
    assert not await page.locator(".pet-dock").count()
    await checkpoint(page, out, "25-team-done")
    await page.locator(".to-compact").click()
    await switch_screen()
    await page.locator(".pet-dock.collapsed").wait_for()
    await page.keyboard.press("Alt+m")
    await page.locator(".pet-row.resting").wait_for()
    await check_pets(page, working=False)
    await page.keyboard.press("Alt+m")
    await page.keyboard.press("Alt+k")
    await page.get_by_text("快捷键与手势").wait_for()
    await page.locator(".capsule-notice").wait_for(state="hidden")
    await checkpoint(page, out, "20-shortcuts")
    await page.keyboard.press("Escape")
    await page.locator(".drawer").wait_for(state="hidden")
    await page.set_viewport_size({"width": 712, "height": 442})
    # Test the bounds with an intentionally mismatched aspect, outside the evidence screenshots.
    await page.locator(".handset-space").evaluate("e=>e.style.setProperty('--ratio','1.77777778')")
    assert not await page.locator(".agent-bar").count()
    n = len(host.events)
    await canvas.click(position={"x": 70, "y": 175})
    await page.wait_for_timeout(220)
    assert len(host.events) == n, "letterbox accepted a touch"
    await page.locator(".handset-space").evaluate("e=>e.style.setProperty('--ratio','0.5625')")
    print("mismatched landscape CSS viewport: letterbox produced no input")
    await page.set_viewport_size({"width": 310, "height": 506})
    await page.keyboard.press("Alt+d")
    await button("连接").click()
    await page.locator(".capsule-notice").wait_for(state="hidden")
    await checkpoint(page, out, "13-narrow")
    region = await page.locator(".drawer-content").bounding_box()
    for selector in (
        ".settings-form .primary.wide",
        ".settings-form section:nth-child(2) .row .soft",
    ):
        control = await page.locator(selector).first.bounding_box()
        assert (
            region["y"] <= control["y"]
            and control["y"] + control["height"] <= region["y"] + region["height"]
        ), (region, control)
    print("310x506 compact: primary and wireless controls fully visible")
    host.wireless_mismatch = True
    await button("停止无线").wait_for()
    stop = await button("停止无线").bounding_box()
    assert stop["y"] + stop["height"] <= region["y"] + region["height"]
    await button("停止无线").click()
    await page.locator(".confirm").get_by_text("取消", exact=True).click()
    assert "stop_wireless" not in host.calls
    await button("停止无线").click()
    await button("确认停止").click()
    await page.locator(".capsule-notice").filter(has_text="无法核实当前无线连接").wait_for()
    assert host.calls.count("stop_wireless") == 1
    assert (await host.op("status"))["panes"]
    host.wireless_mismatch = False
    await button("停止无线").wait_for(state="hidden")
    print("wireless route mismatch: cancel=0 requests, confirm=1 denied, original mirror live")
    await page.keyboard.press("Escape")
    await page.set_viewport_size({"width": 432, "height": 722})
    await page.wait_for_timeout(3100)
    await page.locator(".pet-dock.collapsed").wait_for()
    await checkpoint(page, out, "14-idle")
    assert not await page.locator(".pet-figure,.agent-bar").count()
    # Ordinary permissions auto-run in payments-only mode. Exercise the
    # blocking approval flow with an explicit opt-in on this isolated demo.
    selected = await host.op("approval_mode", mode="strict")
    assert selected["approval_mode"] == "strict"
    try:
        await live_mcp(host, page, out)
    finally:
        restored = await host.op("approval_mode", mode="payments-only")
        assert restored["approval_mode"] == "payments-only"
    await benchmark(host, page, decoder, out)


async def wait_js(page, check, arg=None):
    # Playwright's wait_for_function uses eval, which is intentionally disallowed.
    async with asyncio.timeout(9):
        while not await page.evaluate(check, arg):
            await asyncio.sleep(0.025)


async def click_latency(host, page, canvas, position):
    """Pointer-up to the first animation callback observing the changed synthetic pixels."""
    measured, latency_breakdown = [], []
    for _ in range(16):
        await canvas.evaluate("""el=>{
          const ctx=el.getContext('2d'), sample=probeDetails(el);
          const before=sample();
          window.changeLatency=new Promise(res=>{
            el.addEventListener('pointerup',()=>{
              const origin=performance.now(), drawn=ctx.drawImage;
              let count=0, drawAt=0, readback=0, reads=0, checked=0;
              ctx.drawImage=function(...args){
                const result=Reflect.apply(drawn,this,args);
                count++;
                drawAt=performance.now()-origin;
                return result;
              };
              function check(){
                const start=performance.now();
                if(count===checked && start-origin<=1300) return requestAnimationFrame(check);
                checked=count;
                const changed=Math.abs(before-sample())>12;
                const elapsed=performance.now()-origin;
                readback+=performance.now()-start;
                reads++;
                if(changed||elapsed>1300){
                  delete ctx.drawImage;
                  return res([changed?elapsed:-1,drawAt,readback,reads,count,el.performanceCounters.decodeMs]);
                }
                requestAnimationFrame(check);
              }
              requestAnimationFrame(check)
            },{once:true,capture:true})
          })
        }""")
        await canvas.click(position=position)
        value, *components = await page.evaluate("window.changeLatency")
        latency_breakdown.append(components)
        assert value > 0, "no matching changed video pixel"
        measured.append(round(value, 1))
    assert host.events[-len(measured) :] == ["tap"] * len(measured)
    measured.sort()
    ack = sorted(host.input_acks[-len(measured) :])
    print("loopback input HTTP ms", {"n": len(ack), "p50": ack[7], "p95": ack[15]})
    names = ("lastDrawMs", "readbackMs", "reads", "draws", "lastDecodeMs")
    print(
        "tap medians",
        {key: round(sorted(values)[7], 2) for key, values in zip(names, zip(*latency_breakdown))},
    )
    print(
        "pointerup to changed demo pixel, ms",
        {"n": len(measured), "p50": measured[7], "p95": measured[15], "samples": measured},
    )


async def idle_cost(host):
    async def renderer_time():
        metrics = await host.cdp.send("Performance.getMetrics")
        return next(x["value"] for x in metrics["metrics"] if x["name"] == "TaskDuration")

    # Measure only the new demo child. The renderer uses CDP's cumulative main-thread time.
    try:
        import psutil

        child = psutil.Process(host.pid)
    except ImportError:
        child = None

    def cpu():
        if child is None:
            return 0
        times = child.cpu_times()
        return times.user + times.system

    begin = time.monotonic()
    tasks = await renderer_time()
    busy = cpu()
    await asyncio.sleep(3.0)
    end = cpu()
    duration = time.monotonic() - begin
    print(
        "minimized",
        {
            "s": round(duration, 3),
            "rendererTaskMs": round((await renderer_time() - tasks) * 1000, 2),
            "daemonCpuMs": round(1000 * (end - busy), 2) if child else "not sampled",
        },
    )


async def live_mcp(host, page, out):
    """Make independent HTTP tool calls, including one which really blocks for a human."""
    head = {
        "Authorization": "Bearer " + host.agent,
        "Accept": "application/json, text/event-stream",
    }
    url = host.url + "/mcp"
    rid = 0

    async def rpc(method, params):
        nonlocal rid
        rid += 1
        body = {"jsonrpc": "2.0", "method": method, "params": params}
        if not method.startswith("notifications/"):
            body["id"] = rid
        async with host.http.post(url, headers=head, json=body, allow_redirects=False) as res:
            if method == "initialize":
                head["Mcp-Session-Id"] = res.headers["Mcp-Session-Id"]
                head["Mcp-Protocol-Version"] = "2025-11-25"
            if res.status == 202:
                return
            assert res.status == 200
            result = await res.json()
            return result["result"]

    async def tool(tool_name, **arguments):
        if tool_name == "phone_connect":
            arguments["virtual"] = False
            arguments["profile"] = "detail"  # Join the active high-DPI demo screen.
        return await rpc("tools/call", {"name": tool_name, "arguments": arguments})

    await rpc(
        "initialize",
        {
            "protocolVersion": "2025-11-25",
            "clientInfo": {"name": "cursor", "version": "1"},
            "capabilities": {},
        },
    )
    await rpc("notifications/initialized", {})
    try:
        lease = (await tool("phone_connect", device="demo-1"))["structuredContent"]["session"]
        controls = (await tool("phone_step"))["structuredContent"]["controls"]
        request = asyncio.create_task(
            tool(
                "phone_step",
                session=lease,
                action="click",
                target=next(r["ref"] for r in controls if r["label"] == "Allow camera"),
                wait_ms=0,
            )
        )
        await page.get_by_role("dialog").wait_for()
        assert not request.done()
        await checkpoint(page, out, "15-compact-approval")
        preview = page.get_by_role("button", name="按住看画面")
        count = len(host.events), host.calls.count("decide")
        await preview.hover()
        await page.mouse.down()
        await wait_js(page, "()=>getComputedStyle(document.querySelector('dialog')).opacity==='0'")
        await page.mouse.move(202, 488)
        await page.mouse.up()
        await wait_js(page, "()=>getComputedStyle(document.querySelector('dialog')).opacity==='1'")
        assert count == (len(host.events), host.calls.count("decide")) and not request.done()
        print("press-and-hold review: full picture, background inert, no input or decision")
        await page.get_by_role("button", name="拒绝", exact=True).click()
        assert (await request)["isError"]
        await page.get_by_role("dialog").wait_for(state="hidden")
        controls = (await tool("phone_step"))["structuredContent"]["controls"]
        again = asyncio.create_task(
            tool(
                "phone_step",
                session=lease,
                action="click",
                target=next(r["ref"] for r in controls if r["label"] == "Allow camera"),
                wait_ms=0,
            )
        )
        await page.get_by_role("dialog").get_by_role("button", name="接管", exact=True).click()
        assert (await again)["isError"]
        await page.get_by_role("button", name="允许 Agent 继续").click()
        await page.get_by_role("button", name="接管设备").wait_for()
        lease = (await tool("phone_connect", device="demo-1"))["structuredContent"]["session"]
        result = await tool("phone_handoff", session=lease)
        assert result["structuredContent"]["resume"] == "local_only"
        resume = page.get_by_role("button", name="允许 Agent 继续")
        await resume.wait_for()
        assert (await tool("phone_key", session=lease, name="home"))["isError"]
        await page.locator(".capsule-notice").wait_for(state="hidden")
        await checkpoint(page, out, "16-compact-handoff")
        await resume.click()
        await page.get_by_role("button", name="接管设备").wait_for()
        assert (await tool("phone_key", session=lease, name="home"))["isError"]
        assert (await tool("phone_connect", device="demo-1"))["structuredContent"][
            "session"
        ] != lease
        print(
            "MCP HTTP: review blocked until denial, phone_handoff, local resume, old lease refused"
        )
    finally:
        async with host.http.delete(url, headers=head, allow_redirects=False) as reply:
            assert reply.status == 204


@asynccontextmanager
async def watch_trace_clock(browser):
    """Independent timing witness, only for --frame-trace and its private browser."""
    import psutil

    cdp = await browser.new_browser_cdp_session()
    try:
        processes = (await cdp.send("SystemInfo.getProcessInfo"))["processInfo"]
    finally:
        await cdp.detach()
    # This CDP session belongs to one new headless instance. Do not enumerate
    # any other desktop processes or log process IDs, file paths, or clocks.
    views = [
        psutil.Process(row["id"]) for row in processes if row["type"].lower() in ("renderer", "gpu")
    ]
    assert views
    points = deque(maxlen=3000)
    memory = deque(maxlen=300)
    stop = False

    async def watch():
        prev = time.perf_counter()
        due = prev
        while not stop:
            now = time.perf_counter()
            clock = time.time_ns() / 1e6
            points.append((clock, (now - prev) * 1000))
            prev = now
            if now >= due:
                due = now + 0.2
                try:
                    rss = sum(proc.memory_info().rss for proc in views if proc.is_running())
                    memory.append((clock, rss / 2**20, psutil.virtual_memory().available / 2**20))
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            await asyncio.sleep(0.02)

    def annotate(trace, duration):
        start = trace.pop("startClock")

        def observed(at, span):
            first, last = start + at, start + at + span
            gaps = [gap for t, gap in points if first <= t and t - gap <= last]
            readings = [(r, a) for t, r, a in memory if first - 250 <= t <= last + 250]
            assert gaps and readings, "browser and host observation windows do not overlap"
            resident, available = zip(*readings)
            return {
                "hostTickMaxMs": round(max(gaps), 1),
                "rssSpanMiB": round(max(resident) - min(resident), 1),
                "availableMinMiB": round(min(available)),
            }

        trace["witness"] = observed(0, duration)
        for row in trace["longest"]:
            row.update(observed(row["atMs"], row["gapMs"]))

    task = asyncio.create_task(watch())
    try:
        yield annotate
    finally:
        stop = True
        await task


# Optional, diagnostic-only measurements. No event names, script URLs, video
# pixels or unrelated browser activity are collected. Keep this off the usual
# timing path so the original before/after comparison stays reproducible.
FRAME_TRACE = """
window.startMirrorTrace=(el,start)=>{
  const types=['longtask','long-animation-frame'].filter(t=>PerformanceObserver.supportedEntryTypes.includes(t));
  const events=[], gaps=[], ticks=[], decode=[], submits=[];
  let lastDraw, lastCallback;
  function record(entries) {
    for(const e of entries) if(e.startTime>=start)
      events.push({type:e.entryType, start:e.startTime, end:e.startTime+e.duration,
                   scripts:(e.scripts??[]).reduce((sum,s)=>sum+s.duration,0)});
  }
  const observer=new PerformanceObserver(list=>record(list.getEntries()));
  if(types.length)observer.observe({entryTypes:types});
  const ms=x=>+x.toFixed(1);
  const peak=values=>ms(Math.max(0,...values));
  const overlap=(a,b)=>a.start<b.end&&b.start<a.end;
  return {
    draw(before,now){
      const r=el.performanceCounters;
      decode.push(r.decodeMs);submits.push(now-before);
      if(lastDraw!==undefined&&now-lastDraw>=50)
        gaps.push({start:lastDraw,end:now,decodeMs:ms(r.decodeMs),submitMs:ms(now-before)});
      lastDraw=now;
    },
    tick(now){
      if(lastCallback!==undefined)ticks.push({start:lastCallback,end:now});
      lastCallback=now;
    },
    finish(){
      record(observer.takeRecords());observer.disconnect();
      const span=e=>e.end-e.start;
      return {
        types, startClock:performance.timeOrigin+start, draws:decode.length,
        decodeMaxMs:peak(decode), submitMaxMs:peak(submits),
        rafMaxMs:peak(ticks.map(span)), longTasks:events.filter(e=>e.type==='longtask').length,
        longFrames:events.filter(e=>e.type==='long-animation-frame').length,
        gaps50:gaps.length,
        longest:gaps.sort((a,b)=>span(b)-span(a)).slice(0,6).map(g=>{
          const aligned=events.filter(e=>overlap(g,e));
          return {atMs:ms(g.start-start), gapMs:ms(span(g)),decodeMs:g.decodeMs,submitMs:g.submitMs,
                  rafMs:peak(ticks.filter(t=>overlap(g,t)).map(span)),
                  taskMs:peak(aligned.filter(e=>e.type==='longtask').map(span)),
                  frameMs:peak(aligned.filter(e=>e.type==='long-animation-frame').map(span)),
                  scriptMs:peak(aligned.map(e=>e.scripts))};
        })
      };
    }
  };
};
"""


async def benchmark(host, page, decoder, out, *, steady=False, annotate=None):
    canvas = page.locator("canvas")

    async def sample(mode, width=360, *, hidden=False, reduced=False):
        # No screenshots or pixel reads during the steady-state window.
        await wait_js(page, "()=>document.querySelector('canvas').performanceCounters?.painted>110")
        await page.locator(".drawer-shade").wait_for(state="hidden")
        rect = await canvas.bounding_box()
        await page.mouse.move(rect["x"] + rect["width"] / 2, rect["y"] + 8)
        await page.locator(".capsule.shown").hover()
        await page.locator(".capsule.shown:hover").wait_for()
        await page.wait_for_timeout(200)
        result = await canvas.evaluate(
            """async (el, duration)=>{
          // Browser-only instrumentation on this canvas, forwarding each call exactly once.
          // Timestamps are CPU submission times, not measurements of physical scan-out.
          const ctx=el.getContext('2d'),draw=ctx.drawImage, draws=[], ticks=[];
          const start=el.performanceCounters, t0=performance.now(), lag=[], decode=[], gaps=[];
          const trace=window.startMirrorTrace?.(el,t0);
          let prev=start.painted, prevTick=t0, callbacks=0, isolated=true, motion=true;
          const pets=[...document.querySelectorAll('.pet.working .pet-figure')];
          const animations=pets.map(p=>p.getAnimations()[0]);
          let lastDraw, lastTick;
          ctx.drawImage=function(...args){
            const before=trace&&performance.now();
            const value=Reflect.apply(draw,this,args);
            const t=performance.now();
            trace?.draw(before,t);
            if(lastDraw!==undefined)draws.push(t-lastDraw);
            lastDraw=t;
            return value;
          };
          try {
            await new Promise(resolve=>{
            function tick(now){
              trace?.tick(performance.now());
              const r=el.performanceCounters;
              if(lastTick!==undefined)ticks.push(now-lastTick);
              lastTick=now;
              callbacks++;
              const layer=document.querySelector('.capsule.shown:hover')
              isolated=isolated&&!!layer&&getComputedStyle(layer).backdropFilter==='none'
              motion=motion&&pets.length===4&&animations.every(a=>a?.playState==='running')
              if(prev!==r.painted){
                lag.push(r.lagMs);
                decode.push(r.decodeMs);
                gaps.push(now-prevTick);
                prevTick=now;
                prev=r.painted;
              }
              if(now-t0<duration)requestAnimationFrame(tick);
              else resolve();
            }
            requestAnimationFrame(tick)
            });
          } finally {
            delete ctx.drawImage;
          }
          const end=el.performanceCounters, ms=performance.now()-t0;
          const rate=key=>+((end[key]-start[key])*1000/ms).toFixed(3);
          const p95=a=>+(a.sort((x,y)=>x-y)[Math.floor(a.length*.95)]||0).toFixed(3);
          return {width:end.sourceWidth,height:end.sourceHeight,backing:[el.width,el.height],
            ms:+ms.toFixed(1),frames:end.painted-start.painted,decodedFps:rate('decoded'),paintedFps:rate('painted'),
            lagP95:p95(lag),decodeP95:p95(decode),drawGapP95:p95(draws),draws:draws.length+1,
            rafGapP95:p95(ticks),rafObservationP95:p95(gaps),changedTicks:gaps.length,callbacks,
            isolated,motion,dpr:devicePixelRatio,pet:!!document.querySelector('.pet .naiwa'),activePets:document.querySelectorAll('.pet.working').length,
            trace:trace?.finish(),end}
        }""",
            30000 if steady else 8000,
        )
        end = result.pop("end")
        trace = result.pop("trace", None)
        print(mode, "/ Media", decoder)
        if trace is not None:
            assert trace["draws"] == result["frames"]
            # Include the independent tick which spans the last submitted frame.
            await asyncio.sleep(0.04)
            annotate(trace, result["ms"])
            print("frame trace", trace)
        print("steady", result)
        print("cumulative (including warm-up)", end)
        assert result["width"] == width and result["height"] == width * 16 // 9
        assert result["backing"] == ([720, 1280] if width == 1080 else [360, 640])
        assert result["paintedFps"] >= 58 and result["decodedFps"] >= 58
        assert result["frames"] == result["draws"]
        assert result["activePets"] == (0 if hidden else 4)
        assert result["motion"] == (not hidden and not reduced) and result["pet"] != hidden
        if reduced:
            assert (
                await page.locator(".pet-dock").evaluate(
                    "e=>e.getAnimations({subtree:true}).length"
                )
                == 0
            )
        assert result["dpr"] == 2 and result["isolated"] and end["statsReplies"] > 0
        assert not any(end[k] for k in ("transportDropped", "replaced", "resyncs", "outstanding"))
        assert end["painted"] == end["decoded"] == end["released"]
        assert end["received"] - end["acknowledged"] in (0, 1)
        assert end["queued"] <= 2 and end["maxQueue"] <= 6
        primary = next(s for s in (await host.op("status"))["surfaces"] if s["device"] == "demo-1")
        assert primary["video"]["dropped"] == 0 and primary["video"]["subscribers"] == 1

    async def cleared():
        await wait_js(
            page,
            """()=>{
          const el=document.querySelector('canvas'),s=el.performanceCounters;
          return s&&s.sourceWidth===0&&s.sourceHeight===0&&el.width===1&&el.height===1&&
            s.released===s.decoded&&!s.outstanding&&!s.queued&&
            el.getContext('2d').getImageData(0,0,el.width,el.height).data.every((v,i)=>i%4===3||v===0)
        }""",
        )
        async with asyncio.timeout(4):
            while any(s["video"]["subscribers"] for s in (await host.op("status"))["surfaces"]):
                await asyncio.sleep(0.04)

    async def team(start):
        await page.keyboard.press("Alt+d")
        await page.get_by_role("button", name="动态", exact=True).click()
        label = "多机协作" if start else "停止演示"
        await page.get_by_role("button", name=label, exact=True).click()
        if start:
            await page.locator(".pet.working").nth(3).wait_for()
        else:
            await page.locator(".pet.working").first.wait_for(state="hidden")
            await page.keyboard.press("Escape")
        await page.locator(".drawer").wait_for(state="hidden")

    # Return to the 360p stream for the two baseline samples.
    await page.keyboard.press("Alt+d")
    await page.get_by_role("button", name="连接", exact=True).click()
    await page.get_by_role("button", name="均衡", exact=True).click()
    await page.get_by_role("button", name="应用连接设置", exact=True).click()
    decoder.clear()
    await page.get_by_role("button", name="确认重连", exact=True).click()
    await page.locator(".drawer").wait_for(state="hidden")
    await wait_js(
        page, "()=>document.querySelector('canvas').performanceCounters?.sourceWidth===360"
    )
    await team(True)
    await sample("H.264")
    await team(False)
    await page.evaluate("dispatchEvent(new CustomEvent('naiwa-visibility',{detail:false}))")
    await cleared()
    status = await host.op("status")
    await idle_cost(host)
    assert [s["video"]["frame"] for s in status["surfaces"]] == [
        s["video"]["frame"] for s in (await host.op("status"))["surfaces"]
    ]
    await page.evaluate("dispatchEvent(new CustomEvent('naiwa-visibility',{detail:true}))")
    await page.locator("main[data-playing=true]").wait_for()

    async def quality(codec, detail=False):
        await page.keyboard.press("Alt+d")
        await page.get_by_role("button", name="连接", exact=True).click()
        await page.locator(".advanced summary").click()
        await page.get_by_role("button", name=codec, exact=True).click()
        if detail:
            await page.get_by_role("button", name="清晰", exact=True).click()
        await page.get_by_role("button", name="应用连接设置", exact=True).click()
        decoder.clear()
        await page.get_by_role("button", name="确认重连", exact=True).click()
        await page.locator(".drawer").wait_for(state="hidden")
        await page.locator("main[data-playing=true]").wait_for()
        await team(True)
        await sample(codec + (" detail" if detail else ""), 1080 if detail else 360)
        if detail and codec == "H.264":
            if not steady:
                await checkpoint(page, out, "26-hd-handset")
            # Same session, same codec and quality, active leases, capsule still open.
            await page.keyboard.press("Alt+m")
            await page.locator(".pet-dock.collapsed").wait_for()
            await sample("H.264 detail without dock", 1080, hidden=True)
            await page.keyboard.press("Alt+m")
            await page.locator(".pet.working").nth(3).wait_for()
            await sample("H.264 detail restored", 1080)
            if steady:
                await page.emulate_media(reduced_motion="reduce")
                await sample("H.264 detail reduced", 1080, reduced=True)
                await page.emulate_media(reduced_motion="no-preference")
        await team(False)

    await quality("H.265")
    await quality("H.264", True)
    await quality("H.265", True)
    host.active = False
    await page.locator("main[data-live=false]").wait_for()
    await cleared()
    host.active = True
    await page.locator("main[data-playing=true]").wait_for()
    await page.evaluate("dispatchEvent(new Event('naiwa-close'))")
    await cleared()
    print(
        "minimize, IPC loss, reconnect and close: black canvas, outstanding frames 0, subscriptions 0; idle source stopped"
    )


async def compare_input(host, page):
    """Keep the glass, viewport and target fixed. Only the synthetic source changes."""
    await page.goto(ORIGIN + "/", wait_until="networkidle")
    canvas = page.locator("canvas")

    def button(text):
        return page.get_by_role("button", name=text, exact=True)

    await page.locator("main[data-playing=true]").wait_for()
    for index, width in enumerate((1080, 360, 1080)):
        if index:
            await page.keyboard.press("Alt+d")
            await button("连接").click()
            await button("清晰" if width == 1080 else "均衡").click()
            await button("应用连接设置").click()
            await button("确认重连").click()
            await page.locator(".drawer").wait_for(state="hidden")
        await wait_js(
            page, "w=>document.querySelector('canvas').performanceCounters?.sourceWidth===w", width
        )
        await page.keyboard.press("Alt+d")
        await button("动态").click()
        await button("多机协作").click()
        await page.locator(".pet.working").nth(3).wait_for()
        await button("接管设备").click()
        await button("允许 Agent 继续").wait_for()
        await page.locator(".toast").wait_for(state="hidden")
        await page.locator(".pet.handoff").wait_for()
        rect = await canvas.bounding_box()
        position = {"x": 286 * rect["width"] / 360, "y": 260 * rect["height"] / 640}
        print(
            "compact tap feedback",
            width,
            "x",
            width * 16 // 9,
            "DPR",
            await page.evaluate("devicePixelRatio"),
        )
        await click_latency(host, page, canvas, position)
        assert all(p[2:] == (width, width * 16 // 9) for p in host.points[-16:])
        await button("允许 Agent 继续").click()
        await button("接管设备").wait_for()
        await page.keyboard.press("Alt+d")
        await button("动态").click()
        await button("停止演示").click()
        await page.locator(".pet.working").first.wait_for(state="hidden")
        await page.keyboard.press("Escape")
        await page.locator(".drawer").wait_for(state="hidden")
    await page.evaluate("dispatchEvent(new Event('naiwa-close'))")


async def style_contract(page):
    """Inspect the shipped stylesheet, including inactive media and state selectors."""
    report = await page.evaluate(r"""()=>{
      const root=getComputedStyle(document.documentElement), violations=[];
      const spacing=new Set([0,4,8,12,16,20,24,32]), motion=new Set(['opacity','transform']);
      const optical=/\.(switch|pet-dock|studio-link|capsule|agent-bar|demo-label|secure|readout)\b/;
      const probe=document.createElement('div').style;
      const counts={spacing:0,keyframes:0,transitions:0,blur:0};
      const inspect=rules=>{
        for(const rule of rules){
          if(rule.cssRules)inspect(rule.cssRules);
          const s=rule.style, sel=rule.selectorText;
          if(!s)continue;
          if(rule instanceof CSSKeyframeRule){
            counts.keyframes++;
            for(const name of s)if(!motion.has(name))violations.push(rule.cssText);
            continue;
          }
          if(!sel)continue;
          if(s.backdropFilter && s.backdropFilter!=='none'){
            counts.blur++;
            if(sel!=='.frost')violations.push(sel+' backdrop');
          }
          if(s.transition || s.transitionProperty){
            probe.cssText=s.cssText.replace(/var\((--(?:effect|space)-motion)\)/g,
              (_,name)=>root.getPropertyValue(name));
            const props=probe.transitionProperty.split(',').map(v=>v.trim());
            if(props.some(p=>!motion.has(p)&&p!=='none'&&
              !(['color','background-color'].includes(p)&&s.cssText.includes('var(--effect-motion)'))))
              violations.push(sel+' '+props);
            counts.transitions++;
          }
          for(const prop of s){
            if(!/^(margin|padding|column-gap|row-gap)(-|$)/.test(prop))continue;
            const value=s.getPropertyValue(prop).replace(/var\((--s\d+)\)/g,(_,n)=>root.getPropertyValue(n));
            for(const match of value.matchAll(/(-?[\d.]+)px/g)){
              const n=Number(match[1]);
              counts.spacing++;
              // Signed margins can offset artwork by one grid unit.
              const step=prop.startsWith('margin-')?Math.abs(n):n;
              if(spacing.has(step) || (optical.test(sel)&&[2,6,10].includes(step)))continue;
              // The dock's reserved footprint and the centre of the 3px grabber aren't gaps.
              if(sel.includes('.handset-space:has(.pet-dock)')&&prop==='margin-bottom'&&n===48)continue;
              if(sel==='.splitter::before'&&prop==='margin-left'&&n===-1)continue;
              violations.push(sel+' '+prop+' '+value);
            }
          }
        }
      };
      for(const sheet of document.styleSheets)inspect(sheet.cssRules);
      // Compare the opaque text/surface tokens only. This excludes disabled
      // controls, video pixels and text over translucent material.
      function luminance(name){
        const hex=root.getPropertyValue('--'+name).trim().replace(/^#(.)(.)(.)$/, '#$1$1$2$2$3$3');
        const channels=hex.slice(1).match(/../g).map(value=>parseInt(value,16)/255)
          .map(c=>c<=.04045?c/12.92:((c+.055)/1.055)**2.4);
        return .2126*channels[0]+.7152*channels[1]+.0722*channels[2];
      }
      const minContrast=Math.min(...['fg','body','muted','subtle'].flatMap(fg=>
        ['base','surface','raised','above'].map(bg=>{
          const a=luminance(fg)+.05, b=luminance(bg)+.05;
          return Math.max(a,b)/Math.min(a,b);
        })));
      return {...counts,numeric:root.fontVariantNumeric,minContrast:+minContrast.toFixed(3),violations};
    }""")
    assert report["numeric"] == "tabular-nums" and report["blur"] == 1, report
    assert min(report[k] for k in ("keyframes", "spacing", "transitions")) > 0
    assert report["minContrast"] >= 4.5, report
    assert not report["violations"], report
    print("production CSS", report)


async def pixel_grid(host, page, dpr):
    """One HD source across CSS changes on a real device-pixel grid."""
    canvas = page.locator("canvas")
    expected_size = (int(360 * dpr), int(640 * dpr))
    for width, height, expected in (
        (373, 650, (1080, 1920)),  # fractional height, no double scaling
        (1000, 1746, (1080, 1920)),  # larger than the source
        (432, 722, expected_size),
    ):
        await page.set_viewport_size({"width": width, "height": height})
        await page.wait_for_timeout(200)
        await wait_js(
            page,
            """expected=>{
          const c=document.querySelector('canvas'), m=c.performanceCounters;
          return [devicePixelRatio,c===firstCanvas,m.sourceWidth,m.sourceHeight,c.width,c.height]
            .every((v,i)=>v===expected[i])
        }""",
            [dpr, True, 1080, 1920, *expected],
        )
        assert host.calls.count("video_ticket") == 1
    before = await canvas.evaluate("e=>probeDetails(e)()")
    count = len(host.events)
    rect = await canvas.bounding_box()
    # The window origin can itself lie between DIP boundaries. Click the
    # centre of one source pixel rather than an exclusive pixel edge.
    await page.mouse.click(rect["x"] + 858.5 / 3, rect["y"] + 780.5 / 3)
    await wait_js(page, "v=>Math.abs(probeDetails(firstCanvas)()-v)>12", before)
    assert host.events[count:] == ["tap"]
    assert host.points[-1] == (858, 780, 1080, 1920), host.points
    print("grid", dpr, expected_size, "full on fractions / zoom, source point", host.points[-1])

    await page.mouse.move(rect["x"] + 304, rect["y"] + 288)
    await page.mouse.down()
    try:
        await page.set_viewport_size({"width": 492, "height": 812})
        await wait_js(page, "()=>firstCanvas.getBoundingClientRect().width>380")
    finally:
        await page.mouse.up()
    await page.wait_for_timeout(250)
    assert host.events[count:] == ["tap"], host.events[count:]
    await page.set_viewport_size({"width": 432, "height": 722})
    print("layout changed during press: no tap or false swipe")


async def resize_cycles(host, page):
    """Observe the first expanded frames and retained idle objects on one live stream."""
    await page.goto(ORIGIN + "/", wait_until="networkidle")
    await page.wait_for_selector("main.compact[data-playing=true]")
    await style_contract(page)
    await page.mouse.move(1, 1)
    await page.evaluate("window.firstCanvas=document.querySelector('canvas')")
    tickets = host.calls.count("video_ticket")
    assert tickets == 1
    checkpoints = []
    for i in range(1, 23):
        # Install before the shortcut, not after the viewport has been enlarged.
        await page.evaluate("""()=>{
          const stats=window.resizeProbe={frames:0,covered:0,videoAnimations:0};
          const initial=innerWidth;
          const opaque=el=>el&&!['transparent','rgba(0, 0, 0, 0)'].includes(getComputedStyle(el).backgroundColor);
          function check(){
            if(window.resizeProbe!==stats)return;
            if(innerWidth>initial){
              stats.frames++;
              stats.videoAnimations+=firstCanvas.getAnimations().length;
              if(opaque(document.documentElement)||opaque(document.querySelector('main.studio')))
                stats.covered++;
              if(stats.frames===12)return;
            }
            requestAnimationFrame(check)
          }
          requestAnimationFrame(check)
        }""")
        await page.keyboard.press("Alt+s")
        await wait_js(
            page,
            """()=>window.resizeProbe.frames===12 &&
          !!document.querySelector('main.studio:not(.moving)[data-playing=true]') &&
          !document.documentElement.dataset.resize""",
        )
        assert await page.evaluate("resizeProbe.covered===12 && resizeProbe.videoAnimations===0")
        await page.keyboard.press("Alt+s")
        await wait_js(
            page,
            """()=>innerWidth===432 &&
          !!document.querySelector('main.compact:not(.moving)[data-playing=true]') &&
          !document.documentElement.dataset.resize && !document.getAnimations().length""",
        )
        assert await page.evaluate("""()=>firstCanvas===document.querySelector('canvas') &&
          document.querySelectorAll('canvas').length===1 && !document.querySelector('.pet-figure')""")
        assert host.calls.count("video_ticket") == tickets
        surfaces = (await host.op("status"))["surfaces"]
        assert len(surfaces) == 1 and surfaces[0]["video"]["subscribers"] == 1
        if i not in (2, 12, 22):
            continue
        await page.wait_for_timeout(800)
        # Only in the test profile, between batches. No collections in the app,
        # the frame-rate samples or the Release process measurements.
        await host.cdp.send("HeapProfiler.collectGarbage")
        nodes = await host.cdp.send("Memory.getDOMCounters")
        heap = await host.cdp.send("Runtime.getHeapUsage")
        summary = {**nodes, "usedKiB": round(heap["usedSize"] / 1024)}
        checkpoints.append(summary)
        print("resize idle after", i, summary)
    assert len(host.prepaint) == 22
    assert checkpoints[-1]["documents"] == checkpoints[0]["documents"]
    print("22 round trips: 264/264 covered, same canvas, 1 ticket, 1 subscriber, idle animations=0")
    await pixel_grid(host, page, 2)
    await held_press_flow(host, page)
    await page.evaluate("dispatchEvent(new Event('naiwa-close'))")
    async with asyncio.timeout(4):
        while any(s["video"]["subscribers"] for s in (await host.op("status"))["surfaces"]):
            await asyncio.sleep(0.04)


async def main(channel, quick, out, compare=False, steady=False, cycles=False, trace=False):
    # CDP's emulated DPR alone does not change ResizeObserver's physical grid.
    scales = (1.25, 1.5, 1.75, 2) if cycles else (2,)
    async with async_playwright() as pw:
        for scale in scales:
            await profile(pw, channel, quick, out, compare, steady, cycles, trace, scale)


async def profile(pw, channel, quick, out, compare, steady, cycles, trace, scale):
    out.mkdir(exist_ok=True, parents=True)
    async with daemon() as host:
        browser = await pw.chromium.launch(
            channel=channel,
            headless=True,
            args=[
                # Match the CDP viewport even in the isolated sandbox srcdoc
                # renderer. Chromium otherwise uses half its real width/height.
                f"--force-device-scale-factor={scale}",
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-sync",
                "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
            ],
        )
        print("Chromium", browser.version)
        try:
            context = await browser.new_context(
                viewport={"width": 432, "height": 722},
                locale="zh-CN",
                device_scale_factor=scale,
                service_workers="block",
            )
            await context.grant_permissions(["local-network-access"], origin=ORIGIN)
            await context.route("**/*", assets)
            if scale == 2:
                await check_dragon_artwork(context)
            page = host.page = await context.new_page()
            page.set_default_timeout(7000)
            errors = []

            def error(text):
                errors.append(text)
                print("renderer error", text[:160])

            page.on("pageerror", lambda exc: error(str(exc)))
            page.on("console", lambda msg: error(msg.text) if msg.type == "error" else None)
            await page.expose_binding("probeIPC", host.invoke)
            await page.add_init_script(BRIDGE)
            if cycles:
                await page.add_init_script("localStorage.setItem('naiwa.ui.introduced','1')")
            cdp = await context.new_cdp_session(page)
            host.cdp = cdp
            await cdp.send("Performance.enable")
            decoder = {}

            def media(event):
                for prop in event.get("properties", []):
                    if prop["name"] in {"kVideoDecoderName", "kIsPlatformVideoDecoder"}:
                        decoder[prop["name"]] = prop["value"]

            cdp.on("Media.playerPropertiesChanged", media)
            await cdp.send("Media.enable")
            if trace:
                await page.add_init_script(FRAME_TRACE)
                steady = True
            if steady:
                await page.goto(ORIGIN + "/", wait_until="networkidle")
                await page.wait_for_selector("main[data-playing=true]")
                if trace:
                    async with watch_trace_clock(browser) as annotate:
                        await benchmark(host, page, decoder, out, steady=True, annotate=annotate)
                else:
                    await benchmark(host, page, decoder, out, steady=True)
            elif compare:
                await compare_input(host, page)
            elif cycles and scale != 2:
                await page.goto(ORIGIN + "/", wait_until="networkidle")
                await page.wait_for_selector("main.compact[data-playing=true]")
                await page.evaluate("window.firstCanvas=document.querySelector('canvas')")
                await pixel_grid(host, page, scale)
            elif cycles:
                await resize_cycles(host, page)
            else:
                await exercise(host, page, out, quick, decoder)
            print("Media", decoder)
            # Exercise pagehide while the bridge is still present, then close the blank tab.
            await page.goto("about:blank")
            await page.close()
            await context.close()
            assert not errors
            print("renderer console errors: 0 / page errors: 0 (including context teardown)")
        finally:
            if browser.is_connected():
                await browser.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--channel", default="chrome")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--quick", action="store_true", help="First three states only")
    mode.add_argument(
        "--steady", action="store_true", help="30 seconds per video scene, including reduced motion"
    )
    mode.add_argument(
        "--input-compare", action="store_true", help="Compact input in HD, balanced, then HD again"
    )
    mode.add_argument("--resize-cycles", action="store_true", help="22 live Compact/Studio cycles")
    mode.add_argument(
        "--frame-trace", action="store_true", help="30s scenes and timing of gaps of at least 50 ms"
    )
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()
    asyncio.run(
        main(
            args.channel,
            args.quick,
            args.out,
            args.input_compare,
            args.steady,
            args.resize_cycles,
            args.frame_trace,
        )
    )
