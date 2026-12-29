# SPDX-License-Identifier: Apache-2.0
"""Exercise the desktop journal budget entirely in memory."""

import json

from naiwa.audit import _preview, render


def test_many_permits_do_not_hide_unconfirmed_or_blocked_execution():
    allowed = dict(
        utc="2026-01-01T00:00:00.000+00:00",
        tool="phone_step",
        action="click",
        outcome="ready",
        risk="permission",
        decision="allowed",
        ms=7,
    )
    rows = [dict(allowed, i=i) for i in range(1, 8193)]
    rows[15].update(outcome="denied", decision="denied")
    rows[16].update(outcome="unknown", decision="none", risk="none")
    rows[17].update(outcome="blocked")
    rows[18].update(tool="desktop_takeover", action="handoff", outcome="handoff", decision="none")
    rows[19].update(tool="desktop_resume", action="resume", outcome="resumed", decision="none")
    assert [r["i"] for r in _preview(rows, limit=7)] == [1, 16, 17, 18, 19, 20, 8192]
    html = render("0" * 16, rows, desktop=True)
    assert html.count("<tr class=") == 4096
    assert len(json.dumps({"html": html}).encode()) < 4 * 1024 * 1024
    assert '<td class="outcome" title="unknown">结果待核对</td>' in html
    assert '<td class="outcome" title="blocked">已拦截</td>' in html
    assert html.index("已拒绝") < html.index("结果待核对") < html.index("已拦截")
    assert html.index("已拦截") < html.index("人工接管") < html.index("已恢复")


def test_waiting_for_refresh_precedes_ordinary_observations():
    rows = [dict(i=i, outcome="observed", decision="none") for i in range(1, 10)]
    rows[1]["outcome"] = "refreshing"
    assert [r["i"] for r in _preview(rows, limit=3)] == [1, 2, 9]
