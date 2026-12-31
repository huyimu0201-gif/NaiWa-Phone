# SPDX-License-Identifier: Apache-2.0
"""Run the built Studio in an isolated offline demo. Optionally alternate two dist folders."""

import argparse
import asyncio
import json
from pathlib import Path

import probe_desktop as probe
from playwright.async_api import async_playwright

SCROLL = """async (el,count) => {
  const next = () => new Promise(resolve=>requestAnimationFrame(resolve))
  const canvas = document.querySelector('canvas')
  const frames = () => canvas.performanceCounters?.painted || 0
  const before = frames(), times = [], positions = []
  el.scrollTop = 0
  await next()
  const start = await next()
  let last = start, travel = 0, prev = 0
  for(let i=1;i<=count;i++){
    el.scrollTop = 48 * (90 - Math.abs(90 - i % 180))
    const t = await next()
    times.push(t-last)
    positions.push(el.scrollTop)
    travel += Math.abs(el.scrollTop-prev)
    prev=el.scrollTop
    last=t
  }
  times.sort((a,b)=>a-b)
  const p = q=>times[Math.ceil(count*q)-1]
  return {rows:el.children.length, distance:travel, positions:new Set(positions).size,
    count, painted:frames()-before, fps:Math.round(count*10000/(last-start))/10,
    p50:p(.5), p95:p(.95), max:times.at(-1), over25:times.filter(t=>t>25).length}
}"""


async def drag(page, dy):
    grip = page.locator(".drawer-inner .pull")
    box = await grip.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x, y + dy, steps=4)
    delta = (await grip.bounding_box())["y"] - box["y"]
    await page.evaluate(
        """y => {
      const grip = document.querySelector('.pull')
      window.positions = []
      grip.addEventListener('lostpointercapture',()=>{
        const sample = () => {
          if(!grip.isConnected || positions.length>35)return
          positions.push(Math.round(grip.getBoundingClientRect().top-y))
          requestAnimationFrame(sample)
        }
        requestAnimationFrame(sample)
      },{once:true})
    }""",
        box["y"],
    )
    await page.mouse.up()
    await page.wait_for_timeout(550)
    return {"held": round(delta), "release": await page.evaluate("positions")}


async def run(browser, host, folder, check, out, frames):
    probe.ASSETS = folder
    context = await browser.new_context(viewport={"width": 432, "height": 722}, locale="zh-CN")
    await context.grant_permissions(["local-network-access"], origin=probe.ORIGIN)
    await context.route("**/*", probe.assets)
    page = host.page = await context.new_page()
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)

    async def ipc(source, body):
        op = body["op"]
        response = await host.invoke(source, body)
        if op == "apps" and response.get("apps"):
            response["apps"] = [
                dict(name=f"应用 {i}", package=f"example.app{i}") for i in range(600)
            ]
        return response

    await page.expose_binding("probeIPC", ipc)
    await page.add_init_script(
        probe.BRIDGE
        + "\nif(location.origin==='https://tauri.localhost')localStorage.setItem('naiwa.ui.introduced','1')"
    )
    await page.goto(probe.ORIGIN + "/")
    await page.wait_for_selector("main[data-playing=true]")
    await page.evaluate("window.originalCanvas=document.querySelector('canvas')")
    await page.keyboard.press("Alt+d")
    await page.wait_for_selector(".app-row")
    await page.wait_for_timeout(650)
    cdp = await context.new_cdp_session(page)
    await cdp.send("Performance.enable")

    async def metrics():
        return {
            m["name"]: m["value"] for m in (await cdp.send("Performance.getMetrics"))["metrics"]
        }

    before = await metrics()
    sample = await page.locator(".app-results").evaluate(SCROLL, frames)
    after = await metrics()
    for metric in ("LayoutCount", "RecalcStyleCount", "TaskDuration", "ScriptDuration"):
        sample[metric] = round(after[metric] - before[metric], 4)
    print(folder, sample, flush=True)
    assert sample["rows"] == 600 and sample["distance"] == 48 * frames and sample["painted"] > 0
    if check:
        short = await drag(page, 32)
        long = await drag(page, 96)
        print("32px", short, "96px", long, flush=True)
        await page.wait_for_selector(".drawer", state="detached")
        if check == "verify":
            assert abs(short["held"] - 32) <= 1 and abs(long["held"] - 96) <= 1
            assert short["release"] and 0 < short["release"][0] <= 33
            assert abs(short["release"][-1]) <= 1 and min(long["release"]) >= 94
            await inspect(page, host, out)
    await page.goto("about:blank")
    await context.close()
    assert not errors, errors
    return sample


async def inspect(page, host, out):
    await page.keyboard.press("Alt+k")
    await page.locator(".drawer-keys").wait_for()
    await page.wait_for_timeout(350)
    await page.keyboard.press("Escape")
    target = await page.evaluate("""() => {
      const target = document.elementFromPoint(224,445)
      return target.closest('.drawer-shade') ? 'shield' : target.tagName
    }""")
    assert target == "shield", target
    await page.keyboard.press("Alt+k")
    await page.wait_for_timeout(380)
    assert await page.locator(".drawer-keys:not([inert]) .drawer-inner:not([inert])").count() == 1
    await page.keyboard.press("Escape")
    await page.locator(".drawer").wait_for(state="detached")
    assert not host.events
    await page.keyboard.press("Alt+s")
    await page.wait_for_selector(".studio[data-playing=true]")
    await page.wait_for_timeout(520)
    await probe.layout_flow(host, page)
    await page.locator(".theme-trigger").click()
    await page.locator(".theme-popover [data-theme-choice=crystal]").click()
    await page.wait_for_selector("html[data-theme=crystal]")
    await page.keyboard.press("Escape")
    await page.locator(".theme-popover").wait_for(state="detached")
    await page.locator(".island-trigger").click()
    await page.emulate_media(reduced_motion="reduce")
    await page.wait_for_selector("main.reduce")
    await page.wait_for_timeout(100)
    active = await page.evaluate("""document.getAnimations().map(a=>[a.effect.target.className,
        a.animationName || a.transitionProperty || 'script', a.playState,a.currentTime,a.effect.getTiming().duration])""")
    assert not active, active
    await page.keyboard.press("Escape")
    await page.locator(".island-popover").wait_for(state="detached")
    assert await page.locator(".island-trigger").evaluate("e=>document.activeElement===e")
    await page.keyboard.press("Alt+k")
    await page.wait_for_selector(".drawer-keys")
    active = await page.evaluate(
        "document.getAnimations().map(a=>[a.effect.target.className,a.playState])"
    )
    assert not active, active
    await page.keyboard.press("Escape")
    await page.locator(".drawer").wait_for(state="detached")
    await page.wait_for_timeout(300)
    await page.emulate_media(reduced_motion="no-preference")
    await page.wait_for_selector("main:not(.reduce)")
    await page.wait_for_timeout(45)
    active = await page.evaluate(
        "document.getAnimations().map(a=>a.animationName||a.transitionProperty||'script')"
    )
    assert not active, active
    print("shielded close, interrupted reopen, live reduced motion and focus passed")

    for w, h, theme in [
        (1680, 980, "crystal"),
        (900, 600, "crystal"),
        (390, 844, "crystal"),
        (320, 640, "obsidian"),
        (390, 844, "obsidian"),
        (1320, 852, "obsidian"),
    ]:
        await page.set_viewport_size({"width": w, "height": h})
        await page.wait_for_timeout(340)
        for trigger, popup in [
            (".theme-trigger", ".theme-popover"),
            (".island-trigger", ".island-popover"),
        ]:
            await page.locator(trigger).click()
            await page.locator(popup).wait_for()
            await page.wait_for_timeout(300)
            box = await page.locator(popup).bounding_box()
            assert (
                box["x"] >= 0
                and box["x"] + box["width"] <= w + 1
                and box["y"] + box["height"] <= h + 1
            ), (w, box)
            if popup == ".theme-popover":
                await page.locator(f".theme-popover [data-theme-choice={theme}]").click()
            await page.keyboard.press("Escape")
            await page.locator(popup).wait_for(state="detached")
        await page.mouse.move(1, 1)
        await page.wait_for_timeout(290)
        assert await page.evaluate("document.querySelector('canvas')===originalCanvas")
        assert await page.locator("html").get_attribute("data-theme") == theme
        if out:
            await probe.checkpoint(page, out, f"{theme}-{w}")
        box = await page.locator(".handset").bounding_box()
        assert box["width"] >= 210 and box["x"] >= 0 and box["x"] + box["width"] <= w, (w, box)
    for name in ["guide", "settings", "audit", "overview"]:
        await page.locator(f".sidebar [data-guide={name}]").click()
        await page.wait_for_selector(f"main[data-page={name}]")
    await page.wait_for_selector("main[data-playing=true]")
    assert await page.evaluate("document.querySelector('canvas')===originalCanvas")
    await page.get_by_role("button", name="多机协作", exact=True).click()
    await page.locator(".lane").nth(3).wait_for()
    await page.keyboard.press("Alt+s")
    await page.wait_for_selector(".compact .agent-bar")
    await page.wait_for_timeout(550)
    before = (len(host.events), host.calls.count("intercept"))
    for delta in (90, -90):
        bar = page.locator(".agent-bar")
        box = await bar.bounding_box()
        x, y = box["x"] + 35, box["y"] + box["height"] / 2
        await page.mouse.move(x, y)
        await page.mouse.down()
        await page.mouse.move(x, y + delta, steps=6)
        actual = (await bar.bounding_box())["y"] - box["y"]
        assert abs(actual - delta) < 2, (actual, delta)
        await page.mouse.up()
        await page.wait_for_timeout(420)
        end = await bar.bounding_box()
        assert (end["y"] > 360) == (delta > 0), end
    assert before == (len(host.events), host.calls.count("intercept"))
    print("viewport, themes, page changes, compact drag and device input isolation passed")


async def main(args):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=[
                "--disable-background-networking",
                "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
            ],
        )
        print(browser.version)
        results = []
        for _ in range(args.runs):
            for folder in args.dist:
                async with probe.daemon() as host:
                    sample = await run(browser, host, folder, args.check, args.out, args.frames)
                    results.append({"dist": str(folder), **sample})
                    if args.out:
                        (args.out / "scroll.json").write_text(json.dumps(results, indent=2))
        await browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, nargs="+", default=[probe.ASSETS])
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--frames", type=int, default=90, help="Use 1800 for 30 seconds at 60 Hz")
    parser.add_argument("--check", choices=["baseline", "verify"])
    parser.add_argument("--out", type=Path)
    options = parser.parse_args()
    if options.frames < 1 or options.runs < 1:
        parser.error("frames and runs must be positive")
    if options.out:
        options.out.mkdir(parents=True, exist_ok=True)
    asyncio.run(main(options))
