# SPDX-License-Identifier: Apache-2.0
"""Capture the production renderer with the local demo bridge. No real devices or files."""

import asyncio
from hashlib import sha256

from audit_release import leaks, local_identifiers
from playwright.async_api import async_playwright
from probe_desktop import BRIDGE, ORIGIN, ROOT, assets, checkpoint, daemon, wait_js

DEST = ROOT / "docs/screenshots/phase3b"

# A regression anywhere in the cascade, including a modal, should fail this check.
LAYERS = """() => {
  const box = e => e.getBoundingClientRect();
  const mirror = box(document.querySelector('[data-testid="mirror"]'));
  const overlap = (r, v) => r.width && r.height && r.left < v.right && r.top < v.bottom
      && v.left < r.right && v.top < r.bottom;
  const bad = [...document.querySelectorAll('main *')].filter(e=>
      getComputedStyle(e).backdropFilter!=='none' &&
      (!e.matches('.studio-tools,.system-keys,.pet-dock,.island-shell,.preview-foot-dock') ||
       overlap(box(e), mirror)));
  const ring=document.querySelector('.guide-ring');
  if (ring){
    const target=document.querySelector('[data-guide="'+ring.dataset.point+'"]');
    const r=box(ring), t=box(target), note=box(document.querySelector('.guide-note'));
    if (!t.width || Math.abs(t.x-r.x-4)>1 || Math.abs(t.y-r.y-4)>1 ||
        t.y<0 || t.bottom>innerHeight || overlap(r,note))bad.push(ring);
  }
  return bad.map(e=>e.className);
}"""


async def exercise(page, host, first_frame, dest):
    devices = (await host.op("devices"))["devices"]
    assert [(row["device"], row["physical"]) for row in devices] == [
        (f"demo-{i}", f"sample-{i}") for i in range(1, 5)
    ], "capture requires four synthetic devices"
    markers = (*local_identifiers(None), str(ROOT).encode(), str(host.temp).encode())

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    async def choose_theme(name):
        await page.get_by_test_id("theme-trigger").click()
        await page.get_by_test_id("theme-popover").locator(f'[data-theme-choice="{name}"]').click()
        await page.keyboard.press("Escape")

    async def layers():
        errors = await page.evaluate(LAYERS)
        assert not errors, errors

    async def capture(name, scene=None, *, hover=False):
        if scene:
            await wait_js(
                page,
                "s=>document.querySelector('.guide-art')?.dataset.scene===s && "
                "document.querySelector('.guide-art').width>0",
                scene,
            )
        if not hover:
            await page.mouse.move(2, 2)
        # Let the live readout collect a full undisturbed interval between
        # Chrome's high-DPI PNG readbacks. No changes to the measured values.
        if page.viewport_size["width"] > 900:
            await page.wait_for_timeout(1750)
        visible = await page.locator("body").inner_text()
        assert not leaks(visible.encode(), markers), f"sensitive text in {name}"
        await checkpoint(page, dest, name)
        await layers()
        assert await page.evaluate("""() => firstVideo===document.querySelector('canvas') &&
            firstIsland===document.querySelector('.capsule') &&
            !firstVideo.getAnimations().length && !document.querySelector('.compact .toast')""")
        if scene:
            assert await page.evaluate("""() => document.querySelectorAll('.guide-art').length===1 &&
                getComputedStyle(document.querySelector('.guide-note')).backdropFilter==='none'""")

    async def state(name):
        await page.locator(f'.capsule[data-state="{name}"]').wait_for(state="attached")

    async def rehearse(name):
        extra = {} if name == "stop" else {"device": "demo-1", "virtual": False}
        reply = await host.op("rehearse", scenario=name, **extra)
        assert "error" not in reply, reply
        await page.evaluate(
            "dispatchEvent(new CustomEvent('naiwa-peer',{detail:{device:'demo-1'}}))"
        )

    await page.goto(ORIGIN + "/", wait_until="domcontentloaded")
    await state("connecting")
    await page.evaluate("""() => {
      window.firstVideo=document.querySelector('[data-testid=mirror]');
      window.firstIsland=document.querySelector('.capsule')
    }""")
    await capture("12-connecting")
    first_frame.set()
    await state("connected")
    await capture("13-connected")
    await state("idle")
    await wait_js(page, "()=>!document.getAnimations().length")
    await capture("14-quiet")
    await capture("08-compact")
    assert await page.evaluate("""() => ['.pet-dock','.edge-tab','.capsule-origin'].every(s=>
        getComputedStyle(document.querySelector(s)).opacity==='0')""")
    assert not await page.evaluate(
        "performance.getEntriesByType('resource').some(e=>e.name.includes('guide-'))"
    )
    assert await page.evaluate("document.documentElement.dataset.theme==='obsidian'")
    await page.mouse.move(45, 152)
    await page.wait_for_timeout(180)
    await state("idle")
    await page.mouse.move(216, 23)
    await state("controls")
    await page.mouse.move(216, 44)
    await capture("15-controls", hover=True)
    await button("设备与支付保护").click()
    await state("protection")
    await capture("16-protection", hover=True)
    await page.mouse.move(204, 325)
    await state("idle")
    await page.keyboard.press("Alt+s")
    await page.locator(".guide-dialog[open]").wait_for()
    await page.wait_for_timeout(640)
    await capture("17-welcome", "welcome")
    assert await page.evaluate(
        "performance.getEntriesByType('resource').filter(e=>e.name.includes('guide-')).length===1"
    )
    await page.keyboard.press("Escape")
    await page.locator(".guide-dialog").wait_for(state="detached")
    await page.wait_for_timeout(1000)
    await capture("18-dark")
    assert await page.locator(".devices").evaluate("e=>e.scrollHeight<=e.clientHeight+1")
    await choose_theme("crystal")
    await wait_js(page, "()=>document.documentElement.dataset.theme==='crystal'")
    await capture("19-light")
    await choose_theme("obsidian")
    await button("多机协作").click()
    await page.locator(".lane").nth(3).wait_for()
    await page.wait_for_timeout(1200)
    sample = await page.evaluate("""async () => {
      const video=window.firstVideo, start=video.performanceCounters, t=performance.now();
      await new Promise(resolve=>setTimeout(resolve,2000));
      const end=video.performanceCounters, duration=performance.now()-t;
      const delta=Object.fromEntries(['decoded','painted','released','transportDropped','replaced','resyncs']
        .map(k=>[k,end[k]-start[k]]));
      return {...delta,fps:(1000*delta.painted/duration).toFixed(2),outstanding:end.outstanding};
    }""")
    print("Studio demo, 2 s sample", sample)
    assert await page.locator(".lane .pet-figure").count() == 4
    await capture("20-team")
    await capture("02-graphite")
    await choose_theme("crystal")
    await wait_js(page, "()=>document.documentElement.dataset.theme==='crystal'")
    assert await page.locator(".lane .pet-figure").count() == 4
    await capture("01-light")
    await choose_theme("obsidian")
    await wait_js(page, "()=>document.documentElement.dataset.theme==='obsidian'")
    await page.keyboard.press("Alt+s")
    await state("agent")
    await capture("21-agent")
    await rehearse("review")
    await state("approval")
    await page.locator("dialog:modal .review-actions .primary:enabled").wait_for()
    await capture("22-approval")
    count = (len(host.events), host.calls.count("decide"))
    await button("按住看画面").hover()
    await page.mouse.down()
    await wait_js(page, "()=>getComputedStyle(document.querySelector('dialog')).opacity==='0'")
    await page.mouse.move(206, 520)
    await page.mouse.up()
    await wait_js(page, "()=>getComputedStyle(document.querySelector('dialog')).opacity==='1'")
    await button("复核并允许").hover()
    await capture("23-confirm")
    await page.keyboard.press("F8")
    await state("handoff")
    await capture("24-handoff")
    auth = await host.op("status")
    assert auth["handoffs"] == ["demo-1"] and not auth["pending"]
    assert count == (len(host.events), host.calls.count("decide"))
    await button("允许 Agent 继续").click()
    await state("agent")
    await rehearse("stop")
    await state("idle")
    await page.keyboard.press("Alt+s")
    await page.locator("main.studio:not(.moving)").wait_for()
    await choose_theme("crystal")
    await button("帮助与新手教程").click()
    await capture("03-welcome", "welcome")
    for i, name in enumerate(("mirror", "local", "cloud", "dev"), 25):
        await page.locator(f'[data-path="{name}"]').click()
        await capture(f"{i:02}-{name}", name)
        await capture(f"{i - 21:02}-{name}", name)
        if name == "mirror":
            await button("无线扫码").click()
            await page.locator('[data-point="pair"]').wait_for()
            await page.wait_for_timeout(440)
            await layers()
        if name == "local":
            await button("PowerShell 预览").click()
            await page.get_by_label("目标客户端").select_option("cursor")
            await (
                page.locator(".route-snippet pre").get_by_text("config cursor --source").wait_for()
            )
            await button("手动设置").click()
            await page.get_by_text("重启客户端，请它只调用 phone_list_devices").wait_for()
        if name == "cloud":
            await button("直连云端 Muse").click()
            await page.locator('[data-point="settings"]').wait_for()
            await capture("29-direct", name)
            await capture("09-direct", name)
        if name == "dev":
            await page.locator(".route-tools summary").click()
            assert await page.locator(".route-list code").count() == 15
            break
        await button("重选").click()
    await page.keyboard.press("ArrowRight")
    await page.locator('[data-point="handoff"]').wait_for()
    await capture("30-tour", "dev")
    await capture("10-handoff", "dev")
    await page.set_viewport_size({"width": 900, "height": 600})
    for _ in range(4):
        for item in await page.locator(".tour-tip").all():
            await item.click()
            await page.wait_for_timeout(410)
            await layers()
        if await button("完成").count():
            break
        await button("下一步").click()
    await page.evaluate("window.oldArt=document.querySelector('.guide-art')")
    await button("完成").click()
    await page.locator(".guide-dialog").wait_for(state="detached")
    assert await page.evaluate("""() => !oldArt.width && !oldArt.height && !oldArt.isConnected &&
        firstVideo===document.querySelector('canvas') && document.querySelectorAll('canvas').length===1""")
    assert host.calls.count("video_ticket") == 1
    assert not set(host.calls).intersection(
        {"input", "config_write", "config_apply", "config_rollback"}
    )
    print("Four routes, anchors, same video and island, one subscription, released art: OK")
    await page.set_viewport_size({"width": 1320, "height": 852})
    await button("偏好设置").click()
    await button("跟随系统").click()
    for mode, theme in [("dark", "obsidian"), ("light", "crystal"), ("dark", "obsidian")]:
        await page.emulate_media(color_scheme=mode)
        await wait_js(page, "t=>document.documentElement.dataset.theme===t", theme)
    await button("重新打开新手教程").click()
    await page.locator('[data-path="cloud"]').click()
    await capture("31-dark-guide", "cloud")
    await capture("11-graphite-note", "cloud")
    await page.emulate_media(reduced_motion="reduce")
    await button("直连云端 Muse").click()
    await button("已装 MuseLink").click()
    await page.wait_for_timeout(100)
    await wait_js(page, "()=>!document.getAnimations().length")
    await page.locator(".guide-skip").click()
    await page.keyboard.press("Alt+s")
    await page.locator("main.compact").wait_for()
    await page.mouse.move(216, 23)
    await state("controls")
    await button("设备与支付保护").click()
    assert await page.evaluate("!document.getAnimations().length")
    await page.mouse.move(204, 325)
    await state("idle")
    await page.emulate_media(reduced_motion="no-preference")
    await page.evaluate("dispatchEvent(new CustomEvent('naiwa-visibility',{detail:false}))")
    await wait_js(
        page,
        """()=>firstVideo.width===1 && firstVideo.height===1 &&
        !document.getAnimations().length && !document.querySelector('.guide-art,.pet-dock')""",
    )
    await page.evaluate("dispatchEvent(new CustomEvent('naiwa-visibility',{detail:true}))")
    await page.locator("main[data-playing=true]").wait_for()
    await page.keyboard.press("Alt+s")
    await page.locator("main.studio:not(.moving)").wait_for()
    assert not await page.locator(".guide-dialog").count()
    print("F8, approval isolation, live system theme, reduced motion, minimize and restore: OK")


async def main(dest=DEST):
    dest.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw, daemon() as host:
        browser = await pw.chromium.launch(
            channel="chrome",
            headless=True,
            args=[
                "--disable-background-networking",
                "--disable-sync",
                "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
            ],
        )
        try:
            context = await browser.new_context(
                viewport={"width": 432, "height": 722},
                device_scale_factor=1.5,
                locale="zh-CN",
                service_workers="block",
            )
            await context.grant_permissions(["local-network-access"], origin=ORIGIN)
            await context.route("**/*", assets)
            page = host.page = await context.new_page()
            page.set_default_timeout(10000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            # Hold the first subscription only long enough to record the connecting UI.
            first_frame = asyncio.Event()

            async def invoke(source, body):
                if body["op"] == "video_ticket":
                    await asyncio.wait_for(first_frame.wait(), timeout=18)
                return await host.invoke(source, body)

            await page.expose_binding("probeIPC", invoke)
            await page.add_init_script(BRIDGE)
            await exercise(page, host, first_frame, dest)
            await page.goto("about:blank")
            assert not errors, errors
        finally:
            await browser.close()
    (dest / "SHA256SUMS.sha256").write_text(
        "".join(
            f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted(dest.glob("*.png"))
        ),
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    asyncio.run(main())
