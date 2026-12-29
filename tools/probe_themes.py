# SPDX-License-Identifier: Apache-2.0
"""Check settled renderer frames and theme pixels with an isolated offline demo."""

import asyncio

from playwright.async_api import async_playwright
from probe_desktop import BRIDGE, ORIGIN, ROOT, assets, daemon, theme_roundtrip

OUT = ROOT / "dist" / "rc050" / "themes"
THEMES = ("obsidian", "clay", "crystal", "parchment")
TRACE = """
if (location.protocol === 'https:') {
  localStorage.setItem('naiwa.ui.introduced', '1');
  const dispatch = window.requestAnimationFrame.bind(window);
  window.framesMeasured = [0, 0];
  window.requestAnimationFrame = callback => {
    framesMeasured[0]++;
    return dispatch(time => { framesMeasured[1]++; callback(time) });
  };
}
"""


async def capture(page, theme, view):
    await page.mouse.move(3, 3)
    await page.wait_for_timeout(2400 if view in ("island", "compact") else 1000)
    await page.evaluate("window.framesMeasured = [0, 0]")
    await page.wait_for_timeout(1500)
    result = await page.evaluate("""() => ({
        frames: framesMeasured,
        theme: document.documentElement.dataset.theme,
        animations: document.getAnimations().filter(a=>a.playState==='running').length
    })""")
    print(theme, view, result)
    await page.screenshot(path=OUT / f"{theme}-{view}.png")
    assert result == {"frames": [0, 0], "theme": theme, "animations": 0}, result


async def exercise(page, host):
    await page.goto(ORIGIN + "/")
    await page.locator("main[data-playing=true]").wait_for()
    for theme in THEMES:
        await page.get_by_test_id("theme-trigger").click()
        await page.get_by_test_id("theme-popover").locator(f'[data-theme-choice="{theme}"]').click()
        await page.keyboard.press("Escape")
        await capture(page, theme, "overview")
        # Simulate native hide while the browser tab itself is still visible.
        await page.evaluate("""() => {
            window.dispatchEvent(new CustomEvent("naiwa-visibility", {detail:false}))
            document.dispatchEvent(new Event("visibilitychange"))
        }""")
        await page.locator("main[data-playing=false]").wait_for()
        await capture(page, theme, "hidden")
        await page.evaluate(
            "window.dispatchEvent(new CustomEvent('naiwa-visibility',{detail:true}))"
        )
        await page.locator("main[data-playing=true]").wait_for()
        await page.locator(".island-trigger").click()
        await page.get_by_test_id("island-popover").wait_for()
        await capture(page, theme, "island")
        await page.keyboard.press("Escape")
        for view in ("config", "playbooks", "guide", "pair", "audit", "settings", "overview"):
            await page.locator(f'button[data-guide="{view}"]').first.click()
            await page.locator(f'main[data-page="{view}"]').wait_for()
            if view == "config":
                await page.get_by_text("离线演示不检查", exact=False).wait_for()
                for _ in range(5 if theme == THEMES[0] else 1):
                    await theme_roundtrip(page)
            elif view == "pair":
                await page.get_by_text("Companion", exact=True).first.click()
            elif view == "audit":
                cells = page.get_by_test_id("activity-heatmap-audit").locator(".heat-cell")
                assert await cells.count() == 30
                await cells.first.click()
                await page.locator(".heat-cell.is-selected").first.wait_for()
            elif view == "overview":
                await page.locator("main[data-playing=true]").wait_for()
                break
            await capture(page, theme, view)
        await page.locator(".to-compact").click()
        await page.locator("main.compact:not(.moving)").wait_for()
        await capture(page, theme, "compact")
        await page.keyboard.press("Alt+s")
        await page.locator("main.studio:not(.moving)").wait_for()
    # Real daemon, trusted button click, and a separate pending review revoked by F8.
    target = {"device": "demo-1", "virtual": False}
    for allow in (True, False):
        assert (await host.op("rehearse", scenario="review", **target))["started"]
        dialog = page.get_by_test_id("approval-island")
        await dialog.wait_for()
        count = host.calls.count("decide")
        if allow:
            approve = dialog.get_by_role("button", name="复核并允许")
            await approve.hover()
            await page.screenshot(path=OUT / "review.png")
            await approve.click()
        else:
            await page.keyboard.press("F8")
        await dialog.wait_for(state="hidden")
        state = await host.op("status")
        assert not state["pending"] and (target["device"] in state["handoffs"]) is (not allow)
        assert host.calls.count("decide") == count + int(allow)
        assert (await host.op("rehearse", scenario="stop"))["started"]
        print("approved once" if allow else "F8 stopped pending action")
    forbidden = {"config_apply", "config_write", "config_rollback", "input"}
    assert not forbidden.intersection(host.calls)
    assert not any(op.startswith("mcp_") for op in host.calls)


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw, daemon() as host:
        browser = await pw.chromium.launch(
            channel="msedge",
            args=[
                "--disable-background-networking",
                "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
            ],
        )
        try:
            context = await browser.new_context(
                viewport={"width": 1320, "height": 852}, locale="zh-CN", service_workers="block"
            )
            await context.grant_permissions(["local-network-access"], origin=ORIGIN)
            await context.route("**/*", assets)
            host.info["studio"] = True
            page = host.page = await context.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            await page.expose_binding("probeIPC", host.invoke)
            await page.add_init_script(BRIDGE + TRACE)
            await exercise(page, host)
            await page.goto("about:blank")
            assert not errors, errors
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
