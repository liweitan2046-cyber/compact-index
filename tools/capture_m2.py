#!/usr/bin/env python3
"""M2 real-browser capture and interaction audit for /jobs/remote-rn/.

Builds the site in off / sample / live modes into .tmp/m2-preview, serves it
through tools.serve_m13 (same-origin M5.1.1 read-time API) and drives real
headless Chrome over CDP. Produces:

  docs/M2/screenshots/*.png        (>= 20 required screenshots)
  docs/M2/M2-Layout-Metrics.json   (viewports, overflow matrix, touch targets)
  .tmp/m2-browser-audit.json       (raw interaction / state audit)

No page is mocked: every job comes from the real API backed by data/jobs.
Test-only fixtures (short refresh interval, near-expiry clock, closed job,
slow first API response) are clearly recorded in the audit and never change
production configuration.

Usage:
    python -B -X utf8 tools/capture_m2.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

from capture_screenshots import CDP, ChromeSession  # noqa: E402
from capture_m1_screenshots import OVERFLOW_JS, clip_shot, full_shot, goto, shot_png, wait  # noqa: E402
from capture_m13 import clip_selector, fresh_build, start_srv, stop_srv  # noqa: E402
from tools import serve_m13  # noqa: E402
from tools.jobs import config as jobs_config, models as jobs_models, publish as jobs_publish, store as jobs_store  # noqa: E402

DOCS = ROOT / "docs" / "M2"
SHOTS = DOCS / "screenshots"
PREVIEW = ROOT / ".tmp" / "m2-preview"
FIXTURES = ROOT / ".tmp" / "m2-fixtures"
DATA_DIR = ROOT / "data" / "jobs"
AUDIT_OUT = ROOT / ".tmp" / "m2-browser-audit.json"
METRICS_OUT = DOCS / "M2-Layout-Metrics.json"
CDP_PORT = int(os.environ.get("COMPACT_M2_CDP_PORT", "9344"))

VIEWPORTS = {
    "desktop": {"width": 1440, "height": 900, "device_scale_factor": 1, "mobile": False},
    "laptop": {"width": 1280, "height": 800, "device_scale_factor": 1, "mobile": False},
    "tablet": {"width": 768, "height": 1024, "device_scale_factor": 1, "mobile": True},
    "mobile": {"width": 390, "height": 844, "device_scale_factor": 2, "mobile": True},
    "mobile-small": {"width": 360, "height": 800, "device_scale_factor": 2, "mobile": True},
    "small-320": {"width": 320, "height": 700, "device_scale_factor": 2, "mobile": True},
}

READ_PAGE_JS = r"""
(() => {
  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
  const cards = Array.from(document.querySelectorAll('.rn-job'));
  const state = document.querySelector('[data-jobs-state]');
  const form = document.querySelector('[data-jobs-filters]');
  const toggle = document.querySelector('[data-jobs-filter-toggle]');
  const toolbar = document.querySelector('.jobs-toolbar');
  const first = cards[0] || null;
  const firstDetail = first ? first.querySelector('[data-job-detail]') : null;
  const firstToggle = first ? first.querySelector('[data-job-toggle]') : null;
  return JSON.stringify({
    cards: cards.length,
    count: txt(document.querySelector('[data-jobs-count]')),
    summary: txt(document.querySelector('[data-jobs-summary]')),
    state: state ? state.getAttribute('data-state') : null,
    stateHidden: state ? state.hidden : null,
    stateTitle: txt(state ? state.querySelector('.jobs-state-title') : null),
    stateBody: txt(state ? state.querySelector('.jobs-state-body') : null),
    chips: Array.from(document.querySelectorAll('.rn-chip')).map(c => txt(c)),
    activeHidden: document.querySelector('[data-jobs-active]') ? document.querySelector('[data-jobs-active]').hidden : null,
    badge: txt(document.querySelector('[data-jobs-filter-badge]')),
    url: location.pathname + location.search,
    filterDisplay: form ? getComputedStyle(form).display : null,
    toggleDisplay: toggle ? getComputedStyle(toggle).display : null,
    toggleAria: toggle ? toggle.getAttribute('aria-expanded') : null,
    toolbarVisible: toolbar ? getComputedStyle(toolbar).display !== 'none' : null,
    searchValue: document.querySelector('[data-jobs-search]') ? document.querySelector('[data-jobs-search]').value : null,
    sortValue: document.querySelector('[data-jobs-sort]') ? document.querySelector('[data-jobs-sort]').value : null,
    apiRequests: performance.getEntriesByType('resource').filter(e => e.name.indexOf('/api/jobs/remote-rn') !== -1).length,
    scrollY: window.scrollY,
    overflow: document.documentElement.scrollWidth - window.innerWidth,
    firstId: first ? first.getAttribute('data-job-id') : null,
    firstTitle: first ? txt(first.querySelector('.rn-job-title')) : null,
    firstText: first ? txt(first).slice(0, 420) : null,
    ids: cards.map(c => c.getAttribute('data-job-id')),
    expanded: firstDetail ? !firstDetail.hidden : null,
    toggleText: firstToggle ? txt(firstToggle) : null,
    detailBlocks: firstDetail ? firstDetail.querySelectorAll('h4').length : 0,
    questions: firstDetail ? firstDetail.querySelectorAll('.rn-question').length : 0,
    externalLinks: Array.from(document.querySelectorAll('a[data-external]')).map(a => a.getAttribute('href')),
    noscriptVisible: Array.from(document.querySelectorAll('noscript')).some(n => n.offsetHeight > 0 || (n.parentElement && n.parentElement.querySelector('.jobs-noscript'))),
    noscriptText: txt(document.querySelector('.jobs-noscript')) || txt(document.querySelector('noscript')),
    scriptSrcs: Array.from(document.querySelectorAll('script[src]')).map(s => s.getAttribute('src'))
  });
})()
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_page(cdp: CDP) -> dict:
    return json.loads(cdp.evaluate(READ_PAGE_JS))


def wait_for(cdp: CDP, predicate, timeout: float = 15.0, interval: float = 0.2):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            last = read_page(cdp)
        except Exception:
            last = None
        if last is not None and predicate(last):
            return last
        time.sleep(interval)
    return last


def scroll_to(cdp: CDP, y: int) -> None:
    cdp.evaluate("window.scrollTo({top: %d, left: 0, behavior: 'instant'})" % int(y))


def scroll_to_selector(cdp: CDP, selector: str, offset: int = -14) -> None:
    cdp.evaluate(
        "(() => { const el = document.querySelector(%s); if (!el) return;"
        " const top = el.getBoundingClientRect().top + window.scrollY + (%d);"
        " window.scrollTo({top: Math.max(0, top), left: 0, behavior: 'instant'}); })()" % (json.dumps(selector), int(offset))
    )


def real_click(cdp: CDP, selector: str, center: bool = True) -> None:
    """Trusted mouse click on the first match (gives clipboard user activation)."""
    cdp.call("Page.bringToFront")
    expr = (
        "(() => { const el = document.querySelector(%s); if (!el) return 'null';"
        " el.scrollIntoView({block: 'center', behavior: 'instant'});"
        " const r = el.getBoundingClientRect();"
        " return JSON.stringify({x: r.left + r.width / 2, y: r.top + r.height / 2}); })()" % json.dumps(selector)
    )
    info = json.loads(cdp.evaluate(expr))
    if not info:
        raise RuntimeError("real_click: element not found: " + selector)
    time.sleep(0.25)
    info = json.loads(cdp.evaluate(expr))
    cdp.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": info["x"], "y": info["y"], "button": "left", "clickCount": 1})
    cdp.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": info["x"], "y": info["y"], "button": "left", "clickCount": 1})


def make_expiry_data(seconds_to_expiry: int = 11) -> Path:
    root = FIXTURES / "expiry"
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    (root / "store").mkdir(parents=True, exist_ok=True)
    shutil.copytree(DATA_DIR / "published", root / "published", dirs_exist_ok=True)
    store = json.loads((DATA_DIR / "store" / "jobs.json").read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    lv = now - timedelta(hours=48) + timedelta(seconds=seconds_to_expiry)
    lv_s = lv.strftime("%Y-%m-%dT%H:%M:%SZ")
    vu_s = (lv + timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for rec in store["records"].values():
        if rec.get("status") == "verified":
            rec["last_verified_at"] = lv_s
            rec["valid_until"] = vu_s
    store_path = root / "store" / "jobs.json"
    jobs_store.save_store(store, str(store_path))
    pub = jobs_publish.publish(store, now=now, out_dir=str(root / "published"), cfg=jobs_config.load_config(),
                               generated_at=lv_s, store_path=str(store_path))
    if not pub.get("ok"):
        raise RuntimeError(f"expiry fixture publish failed: {pub}")
    return root


def make_closed_data() -> Path:
    root = FIXTURES / "closed"
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    (root / "store").mkdir(parents=True, exist_ok=True)
    shutil.copytree(DATA_DIR / "published", root / "published", dirs_exist_ok=True)
    shutil.copy2(DATA_DIR / "store" / "jobs.json", root / "store" / "jobs.json")
    return root


def make_live_fast() -> Path:
    dst = PREVIEW / "live-fast"
    if dst.exists():
        # Archive by rename instead of a bulk delete (mirrors fresh_build()).
        archive = PREVIEW / "archive"
        archive.mkdir(parents=True, exist_ok=True)
        target = archive / ("live-fast-" + time.strftime("%Y%m%d-%H%M%S"))
        n = 1
        while target.exists():
            n += 1
            target = archive / ("live-fast-" + time.strftime("%Y%m%d-%H%M%S") + f"-{n}")
        os.rename(dst, target)
    shutil.copytree(PREVIEW / "live", dst)
    index = dst / "jobs" / "remote-rn" / "index.html"
    text = index.read_text(encoding="utf-8")
    if 'data-jobs-refresh-minutes="5"' not in text:
        raise RuntimeError("live-fast: refresh attribute not found")
    index.write_text(text.replace('data-jobs-refresh-minutes="5"', 'data-jobs-refresh-minutes="0.05"', 1), encoding="utf-8")
    return dst


def start_slow_server(dist: Path, data_dir: Path, hang_seconds: float = 13.0):
    state = {"count": 0}
    base_handler = serve_m13.make_handler(dist, data_dir=data_dir, fixed_now=None, default_mode="normal")

    class SlowHandler(base_handler):
        def _api(self, qs, head_only=False):
            state["count"] += 1
            if state["count"] == 1:
                time.sleep(hang_seconds)
            return super()._api(qs, head_only=head_only)

    from http.server import ThreadingHTTPServer

    srv = ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)
    srv.daemon_threads = True
    srv.handle_error = lambda *a, **k: None
    import threading

    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, th, f"http://127.0.0.1:{srv.server_address[1]}", state


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    PREVIEW.mkdir(parents=True, exist_ok=True)
    FIXTURES.mkdir(parents=True, exist_ok=True)

    fresh_build(PREVIEW / "off", mode="off")
    fresh_build(PREVIEW / "sample", mode="sample", data_dir=DATA_DIR)
    fresh_build(PREVIEW / "live", mode="live", data_dir=DATA_DIR)
    make_live_fast()
    expiry_data = make_expiry_data(11)
    closed_data = make_closed_data()

    servers = {}

    def add_srv(key, dist, data_dir=None, default_mode="normal"):
        srv, th, base = start_srv(dist, data_dir=data_dir, default_mode=default_mode)
        servers[key] = (srv, base)
        return base

    base_live = add_srv("live", PREVIEW / "live", DATA_DIR)
    base_sample = add_srv("sample", PREVIEW / "sample", DATA_DIR)
    base_off = add_srv("off", PREVIEW / "off", None)
    base_error = add_srv("error", PREVIEW / "live", DATA_DIR, default_mode="error")
    base_empty = add_srv("empty", PREVIEW / "live", DATA_DIR, default_mode="empty")
    base_expiry = add_srv("expiry", PREVIEW / "live", expiry_data)
    base_closed = add_srv("closed", PREVIEW / "live", closed_data)
    base_fast = add_srv("fast", PREVIEW / "live-fast", DATA_DIR)
    slow_srv, slow_th, base_slow, slow_state = start_slow_server(PREVIEW / "live", DATA_DIR)
    servers["slow"] = (slow_srv, base_slow)

    audit = {
        "generated_at": now_iso(),
        "cdp_port": CDP_PORT,
        "bases": {"live": base_live, "sample": base_sample, "off": base_off, "error": base_error,
                  "empty": base_empty, "expiry": base_expiry, "closed": base_closed, "fast": base_fast, "slow": base_slow},
        "fixtures": {
            "live_fast": "copy of live dist with data-jobs-refresh-minutes=0.05 (3s) to exercise the interval timer; production HTML keeps 5 minutes",
            "expiry": "copy of data/jobs with verified last_verified_at moved so the 48h TTL expires ~11s after page load",
            "closed": "copy of data/jobs; one verified job is marked closed in the store after the page loads",
            "slow": "local handler sleeps 13s on the first /api/jobs/remote-rn request; production timeout is 10s",
        },
        "screenshots": {},
    }
    metrics = {"generated_at": audit["generated_at"], "viewports": {}, "overflow_matrix": {}, "touch_targets": {}, "screenshots": {}}
    shots_taken = []

    def snap(cdp: CDP, name: str, full: bool = False):
        path = SHOTS / name
        if full:
            info = full_shot(cdp, path)
            metrics["screenshots"][name] = info
        else:
            shot_png(cdp, path)
            metrics["screenshots"][name] = {"viewport": cdp.evaluate("JSON.stringify({w:window.innerWidth,h:window.innerHeight})")}
        shots_taken.append(name)
        audit["screenshots"][name] = {"bytes": path.stat().st_size}

    try:
        with ChromeSession(CDP_PORT):
            cdp = CDP(CDP_PORT)
            cdp.call("Network.enable")
            try:
                cdp.call("Browser.grantPermissions", {"origin": base_live, "permissions": ["clipboardReadWrite", "clipboardSanitizedWrite"]})
            except Exception as exc:  # noqa: BLE001
                audit["clipboard_permission_error"] = str(exc)

            # =============================================================
            # 1. Desktop live: layout, screenshots, expand/collapse, copy
            # =============================================================
            cdp.set_viewport(VIEWPORTS["desktop"])
            goto(cdp, base_live, "/jobs/remote-rn/")
            live = wait_for(cdp, lambda p: p["cards"] == 38 and p["stateHidden"] is True)
            audit["live_initial"] = live
            audit["live_initial"]["nlc_config_check"] = json.loads(cdp.evaluate(
                "JSON.stringify({checks: document.querySelectorAll('input[data-filter]').length, options: Array.from(document.querySelectorAll('input[data-filter]')).map(i=>i.getAttribute('data-filter')+':'+i.value).slice(0,60)})"))
            snap(cdp, "desktop-first-screen.png")
            snap(cdp, "desktop-full.png", full=True)
            # jobs-live: browser area after scrolling to the list top
            scroll_to_selector(cdp, "[data-jobs-browser]", -16)
            wait(0.3)
            snap(cdp, "jobs-live.png")
            scroll_to(cdp, 0)
            wait(0.2)

            # expand / collapse first card
            cdp.evaluate("document.querySelector('.rn-job-toggle').click()")
            wait(0.25)
            exp = read_page(cdp)
            scroll_to_selector(cdp, ".rn-job", -14)
            wait(0.25)
            snap(cdp, "job-expanded.png")
            # license evidence clip
            clip_selector(cdp, SHOTS / "license-evidence.png", ".rn-job .rn-detail-block:nth-of-type(1)", 12, 12)
            shots_taken.append("license-evidence.png")
            metrics["screenshots"]["license-evidence.png"] = {"clip": True}
            audit["screenshots"]["license-evidence.png"] = {"bytes": (SHOTS / "license-evidence.png").stat().st_size}
            # copy question with a real (trusted) mouse click so the clipboard API is allowed
            real_click(cdp, ".rn-job [data-copy-question]")
            time.sleep(0.9)
            copy_info = {"question": cdp.evaluate("document.querySelector('.rn-job [data-job-detail] .rn-question-text').textContent")}
            copy_info.update(json.loads(cdp.evaluate(
                r"""(() => {
                  const det = document.querySelector('.rn-job [data-job-detail]');
                  const status = det.querySelector('[data-copy-status]');
                  const fb = det.querySelector('[data-copy-fallback]');
                  const btn = det.querySelector('[data-copy-question]');
                  return JSON.stringify({
                    status: status ? status.textContent : null,
                    fallbackHidden: fb ? fb.hidden : null,
                    buttonText: btn ? btn.textContent : null,
                    liveRegion: status ? status.getAttribute('aria-live') : null
                  });
                })()"""
            )))
            try:
                copy_info["clipboardReadBack"] = cdp.evaluate("navigator.clipboard.readText().then(t => t).catch(e => 'ERR ' + e)", await_promise=True)
            except Exception as exc:  # noqa: BLE001
                copy_info["clipboardReadBack"] = "ERR " + str(exc)
            copy_info["clipboardMatchesQuestion"] = copy_info.get("clipboardReadBack") == copy_info["question"]
            clip_selector(cdp, SHOTS / "employer-question.png", ".rn-job .rn-questions-wrap", 12, 16)
            shots_taken.append("employer-question.png")
            metrics["screenshots"]["employer-question.png"] = {"clip": True}
            audit["screenshots"]["employer-question.png"] = {"bytes": (SHOTS / "employer-question.png").stat().st_size}
            # fallback path when the clipboard API is unavailable: manual selection textarea
            cdp.evaluate(
                "(() => { try { Object.defineProperty(navigator, 'clipboard', {value: {writeText: function () { return Promise.reject(new Error('denied')); }}, configurable: true}); } catch (e) {} document.execCommand = function () { return false; }; })()")
            cdp.evaluate("document.querySelectorAll('.rn-job [data-copy-question]')[1].click()")
            time.sleep(0.6)
            copy_info["fallback"] = json.loads(cdp.evaluate(
                r"""(() => {
                  const det = document.querySelector('.rn-job [data-job-detail]');
                  const status = det.querySelector('[data-copy-status]');
                  const fb = det.querySelector('[data-copy-fallback]');
                  return JSON.stringify({
                    status: status ? status.textContent : null,
                    fallbackHidden: fb ? fb.hidden : null,
                    fallbackValue: fb ? fb.value : null,
                    fallbackFocused: fb ? document.activeElement === fb : null,
                    fallbackSelected: fb ? (fb.selectionStart === 0 && fb.selectionEnd === fb.value.length && fb.value.length > 0) : null,
                    fallbackReadonly: fb ? fb.readOnly : null
                  });
                })()"""
            ))
            audit["copy_question"] = copy_info
            # collapse again
            cdp.evaluate("document.querySelector('.rn-job-toggle').click()")
            wait(0.2)
            collapsed = read_page(cdp)
            audit["expand_collapse"] = {
                "expanded": exp["expanded"], "expandedBlocks": exp["detailBlocks"], "expandedQuestions": exp["questions"],
                "toggleTextExpanded": exp["toggleText"], "collapsed": collapsed["expanded"] is False,
                "toggleTextCollapsed": collapsed["toggleText"], "ariaAfterCollapse": cdp.evaluate("document.querySelector('.rn-job-toggle').getAttribute('aria-expanded')"),
                "externalRel": cdp.evaluate("JSON.stringify(Array.from(document.querySelectorAll('a[data-external]')).slice(0,4).map(a=>a.getAttribute('rel')))"),
                "externalHttps": cdp.evaluate("Array.from(document.querySelectorAll('a[data-external]')).every(a=>/^https:\\/\\//.test(a.getAttribute('href')))"),
            }

            # =============================================================
            # 2. Filters, search, sort, no-results, clear
            # =============================================================
            scroll_to(cdp, 0)
            cdp.evaluate("""(() => { const b = document.querySelector('input[data-filter="license"][value="accepted"]'); b.click(); })()""")
            f1 = wait_for(cdp, lambda p: p["cards"] == 21)
            audit["filter_license_accepted"] = f1
            # weekend required + accepted (AND across groups)
            cdp.evaluate("""(() => { const b = document.querySelector('input[data-filter="weekend"][value="required"]'); b.click(); })()""")
            f2 = wait_for(cdp, lambda p: p["cards"] < 21 and p["chips"].__len__() == 2)
            audit["filter_accepted_and_weekend"] = f2
            # timezone central via first row (AND across groups, nonzero result)
            cdp.evaluate("""(() => { const b = document.querySelector('input[data-filter="tz"][value="central"]'); b.click(); })()""")
            f3 = wait_for(cdp, lambda p: len(p["chips"]) == 3 and p["cards"] > 0)
            audit["filter_combination"] = f3
            scroll_to(cdp, 0)
            wait(0.2)
            snap(cdp, "filter-combination.png")
            # remove one chip (weekend)
            cdp.evaluate("""(() => { const chip = Array.from(document.querySelectorAll('.rn-chip')).find(c => c.textContent.indexOf('Weekends required') !== -1); chip.querySelector('.rn-chip-x').click(); })()""")
            f4 = wait_for(cdp, lambda p: len(p["chips"]) == 2)
            audit["filter_remove_chip"] = f4
            # clear all
            cdp.evaluate("document.querySelector('[data-jobs-clear-all]').click()")
            f5 = wait_for(cdp, lambda p: p["cards"] == 38 and p["chips"] == [])
            audit["filter_clear_all"] = f5
            # more-filters group: role category + state select on real data
            cdp.evaluate("document.querySelector('[data-jobs-more]').open = true")
            cdp.evaluate("""(() => { const b = document.querySelector('input[data-filter="role"][value="case_management"]'); b.click(); })()""")
            f5b = wait_for(cdp, lambda p: p["cards"] == 21 and len(p["chips"]) == 1)
            audit["filter_role_case_management"] = {"cards": f5b["cards"], "count": f5b["count"], "chips": f5b["chips"]}
            cdp.evaluate("""(() => { const s = document.querySelector('[data-filter-state]'); s.value = 'LA'; s.dispatchEvent(new Event('change', {bubbles: true})); })()""")
            f5c = wait_for(cdp, lambda p: len(p["chips"]) == 2)
            audit["filter_role_and_state_LA"] = {"cards": f5c["cards"], "count": f5c["count"], "chips": f5c["chips"], "url": f5c["url"]}
            cdp.evaluate("document.querySelector('[data-jobs-clear-all]').click()")
            wait_for(cdp, lambda p: p["cards"] == 38 and p["chips"] == [])
            cdp.evaluate("document.querySelector('[data-jobs-more]').open = false")
            # search triage
            cdp.evaluate("""(() => { const s = document.querySelector('[data-jobs-search]'); s.value = 'triage'; s.dispatchEvent(new Event('input', {bubbles: true})); })()""")
            f6 = wait_for(cdp, lambda p: p["cards"] < 38 and p["searchValue"] == "triage")
            audit["search_triage"] = f6
            # search nonsense -> no results
            cdp.evaluate("""(() => { const s = document.querySelector('[data-jobs-search]'); s.value = 'zzzz-nope'; s.dispatchEvent(new Event('input', {bubbles: true})); })()""")
            f7 = wait_for(cdp, lambda p: p["state"] == "no-results" and p["stateHidden"] is False)
            audit["no_results"] = f7
            scroll_to(cdp, 0)
            wait(0.2)
            snap(cdp, "no-results.png")
            cdp.evaluate("document.querySelector('[data-jobs-clear-filters]').click()")
            f8 = wait_for(cdp, lambda p: p["cards"] == 38 and p["state"] == "ok")
            audit["no_results_recovered"] = f8
            # sort posted
            cdp.evaluate("""(() => { const s = document.querySelector('[data-jobs-sort]'); s.value = 'posted'; s.dispatchEvent(new Event('change', {bubbles: true})); })()""")
            f9 = wait_for(cdp, lambda p: p["sortValue"] == "posted" and "sort=posted" in p["url"])
            audit["sort_posted"] = {"firstId": f9["firstId"], "firstTitle": f9["firstTitle"], "url": f9["url"], "count": f9["count"]}
            audit["sort_verified_first"] = {"firstId": live["firstId"], "firstTitle": live["firstTitle"]}
            cdp.evaluate("""(() => { const s = document.querySelector('[data-jobs-sort]'); s.value = 'verified'; s.dispatchEvent(new Event('change', {bubbles: true})); })()""")
            wait_for(cdp, lambda p: p["sortValue"] == "verified")

            # =============================================================
            # 3. History, back/forward, scroll restore, invalid URL params
            # =============================================================
            scroll_to(cdp, 0)
            cdp.evaluate("""(() => { const b = document.querySelector('input[data-filter="license"][value="accepted"]'); b.click(); })()""")
            wait_for(cdp, lambda p: p["cards"] == 21)
            scroll_to(cdp, 380)
            wait(0.35)
            cdp.evaluate("""(() => { const b = document.querySelector('input[data-filter="weekend"][value="required"]'); b.click(); })()""")
            hb = wait_for(cdp, lambda p: len(p["chips"]) == 2)
            audit["history_before_back"] = {"url": hb["url"], "cards": hb["cards"], "scrollY": hb["scrollY"], "chips": hb["chips"]}
            cdp.evaluate("history.back()")
            time.sleep(0.8)
            back = read_page(cdp)
            audit["history_after_back"] = {"url": back["url"], "cards": back["cards"], "scrollY": back["scrollY"], "chips": back["chips"]}
            cdp.evaluate("history.forward()")
            time.sleep(0.8)
            fwd = read_page(cdp)
            audit["history_after_forward"] = {"url": fwd["url"], "cards": fwd["cards"], "scrollY": fwd["scrollY"], "chips": fwd["chips"]}
            # invalid URL params ignored safely
            goto(cdp, base_live, "/jobs/remote-rn/?license=hacked&state=zz&sort=evil&q=")
            invalid = wait_for(cdp, lambda p: p["cards"] == 38)
            audit["invalid_url_params"] = {"cards": invalid["cards"], "chips": invalid["chips"], "url": invalid["url"], "count": invalid["count"]}
            # return-to-page view restore: filter + scroll saved on pagehide, reload restores
            goto(cdp, base_live, "/jobs/remote-rn/?license=accepted")
            wait_for(cdp, lambda p: p["cards"] == 21)
            scroll_to(cdp, 320)
            wait(0.35)
            cdp.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide', {persisted: false}))")
            time.sleep(0.2)
            goto(cdp, base_live, "/")
            wait(0.3)
            goto(cdp, base_live, "/jobs/remote-rn/?license=accepted")
            restored = wait_for(cdp, lambda p: p["cards"] == 21)
            time.sleep(0.5)
            restored = read_page(cdp)
            audit["view_restore_after_return"] = {"url": restored["url"], "cards": restored["cards"], "scrollY": restored["scrollY"], "chips": restored["chips"]}
            scroll_to(cdp, 0)

            # =============================================================
            # 4. Viewport matrix, screenshots, overflow
            # =============================================================
            vp_shots = {"desktop": "desktop-first-screen.png", "laptop": "laptop.png", "tablet": "tablet.png",
                        "mobile": "mobile-first-screen.png", "mobile-small": "mobile-small.png"}
            for name, vp in VIEWPORTS.items():
                cdp.set_viewport(vp)
                goto(cdp, base_live, "/jobs/remote-rn/")
                p = wait_for(cdp, lambda x: x["cards"] == 38)
                scroll_to(cdp, 0)
                time.sleep(0.3)
                ov = json.loads(cdp.evaluate(OVERFLOW_JS))
                metrics["overflow_matrix"][f"live-{name}"] = ov
                metrics["viewports"][name] = {
                    "width": vp["width"], "height": vp["height"],
                    "overflow": ov["overflow"], "doc_scroll_width": ov["doc_scroll_width"], "inner_width": ov["inner_width"],
                    "filterDisplay": p["filterDisplay"], "toggleDisplay": p["toggleDisplay"],
                    "cards": p["cards"], "h1": cdp.evaluate("document.querySelector('h1').getBoundingClientRect().height"),
                    "firstCard": cdp.evaluate("JSON.stringify((()=>{const c=document.querySelector('.rn-job'); if(!c) return null; const r=c.getBoundingClientRect(); return {width:Math.round(r.width),height:Math.round(r.height)};})())"),
                }
                if name in vp_shots:
                    snap(cdp, vp_shots[name])
                if name == "desktop":
                    snap(cdp, "desktop-full.png", full=True)
                if name == "mobile":
                    snap(cdp, "mobile-full.png", full=True)
                    # mobile filter panel open + screenshot + touch targets
                    cdp.evaluate("document.querySelector('[data-jobs-filter-toggle]').click()")
                    time.sleep(0.35)
                    ov_open = json.loads(cdp.evaluate(OVERFLOW_JS))
                    metrics["overflow_matrix"]["mobile-filter-open"] = ov_open
                    snap(cdp, "mobile-filter.png")
                    audit["mobile_filter"] = {
                        "display": cdp.evaluate("getComputedStyle(document.querySelector('[data-jobs-filters]')).display"),
                        "aria": cdp.evaluate("document.querySelector('[data-jobs-filter-toggle]').getAttribute('aria-expanded')"),
                        "overflow": ov_open["overflow"],
                    }
                    # touch target audit for visible controls
                    touch = json.loads(cdp.evaluate(
                        r"""(() => {
                          const sel = ['[data-jobs-filter-toggle]', '[data-jobs-search]', '[data-jobs-sort]', '[data-jobs-clear-all]',
                            '[data-jobs-filter-done]', '.rn-check', '.rn-more > summary', '.rn-job-toggle', '.rn-copy', '.rn-chip-x',
                            '.rn-clear-inline', '[data-jobs-retry]', '.jobs-state-actions .btn'];
                          const out = [];
                          sel.forEach(s => {
                            Array.from(document.querySelectorAll(s)).forEach(el => {
                              const r = el.getBoundingClientRect();
                              if (r.width === 0 && r.height === 0) return;
                              if (getComputedStyle(el).display === 'none' || getComputedStyle(el).visibility === 'hidden') return;
                              out.push({sel: s, tag: el.tagName.toLowerCase(), h: Math.round(r.height), w: Math.round(r.width), text: (el.textContent || '').trim().slice(0, 28)});
                            });
                          });
                          return JSON.stringify(out);
                        })()"""
                    ))
                    small = [t for t in touch if t["h"] < 44]
                    audit["mobile_touch_targets"] = {"checked": len(touch), "below44": small}
                    metrics["touch_targets"]["mobile-filter-open"] = {"checked": len(touch), "below44": small}
                    # select one filter inside open panel, verify count updates, close with Show results
                    cdp.evaluate("""(() => { const b = document.querySelector('input[data-filter="license"][value="required"]'); b.click(); })()""")
                    mf = wait_for(cdp, lambda p: p["cards"] == 4)
                    audit["mobile_filter_selected"] = {"cards": mf["cards"], "count": mf["count"], "badge": mf["badge"], "overflow": mf["overflow"]}
                    cdp.evaluate("document.querySelector('[data-jobs-filter-done]').click()")
                    time.sleep(0.3)
                    audit["mobile_filter_closed"] = {
                        "display": cdp.evaluate("getComputedStyle(document.querySelector('[data-jobs-filters]')).display"),
                        "aria": cdp.evaluate("document.querySelector('[data-jobs-filter-toggle]').getAttribute('aria-expanded')"),
                        "cards": read_page(cdp)["cards"],
                    }
                    # reopen and Escape closes + focus returns
                    cdp.evaluate("document.querySelector('[data-jobs-filter-toggle]').click()")
                    time.sleep(0.25)
                    cdp.evaluate("document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}))")
                    time.sleep(0.25)
                    audit["mobile_escape"] = {
                        "display": cdp.evaluate("getComputedStyle(document.querySelector('[data-jobs-filters]')).display"),
                        "aria": cdp.evaluate("document.querySelector('[data-jobs-filter-toggle]').getAttribute('aria-expanded')"),
                        "focusOnToggle": cdp.evaluate("document.activeElement === document.querySelector('[data-jobs-filter-toggle]')"),
                    }
                    # clear filter and expand first card on mobile
                    cdp.evaluate("document.querySelector('[data-jobs-clear-all]').click()")
                    wait_for(cdp, lambda p: p["cards"] == 38)
                    cdp.evaluate("document.querySelector('.rn-job-toggle').click()")
                    time.sleep(0.35)
                    ov_exp = json.loads(cdp.evaluate(OVERFLOW_JS))
                    metrics["overflow_matrix"]["mobile-card-expanded"] = ov_exp
                    audit["mobile_expanded"] = {
                        "overflow": ov_exp["overflow"],
                        "expanded": read_page(cdp)["expanded"],
                        "detailVisible": cdp.evaluate("!document.querySelector('.rn-job [data-job-detail]').hidden"),
                        "nextStepsVisible": cdp.evaluate("document.querySelector('.rn-job [data-job-detail] .rn-actions') !== null"),
                    }
                    # keyboard focus visible check
                    scroll_to(cdp, 0)
                    cdp.evaluate("document.querySelector('.rn-job-toggle').focus()")
                    cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9})
                    cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9})
                    time.sleep(0.2)
                    audit["keyboard_focus"] = json.loads(cdp.evaluate(
                        "JSON.stringify({tag: document.activeElement.tagName, cls: document.activeElement.className, outline: getComputedStyle(document.activeElement).outlineStyle, width: getComputedStyle(document.activeElement).outlineWidth})"))
                    # mobile overflow for filter open states at 360 and 320
                    for small_name in ("mobile-small", "small-320"):
                        cdp.set_viewport(VIEWPORTS[small_name])
                        goto(cdp, base_live, "/jobs/remote-rn/")
                        wait_for(cdp, lambda x: x["cards"] == 38)
                        cdp.evaluate("document.querySelector('[data-jobs-filter-toggle]').click()")
                        time.sleep(0.3)
                        ov_s = json.loads(cdp.evaluate(OVERFLOW_JS))
                        metrics["overflow_matrix"][f"{small_name}-filter-open"] = ov_s
                        cdp.evaluate("document.querySelector('[data-jobs-filter-toggle]').click()")
                if name == "small-320":
                    ov320 = json.loads(cdp.evaluate(OVERFLOW_JS))
                    metrics["overflow_matrix"]["live-small-320"] = ov320
            cdp.set_viewport(VIEWPORTS["desktop"])

            # =============================================================
            # 5. Homepage live jobs entry (same API / same first items)
            # =============================================================
            goto(cdp, base_live, "/")
            home = json.loads(cdp.evaluate(
                r"""(() => {
                  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
                  const rows = Array.from(document.querySelectorAll('[data-jobs-live-list] .job-row'));
                  const sec = document.querySelector('#rn-examples');
                  return JSON.stringify({
                    mode: sec ? sec.getAttribute('data-jobs-mode') : null,
                    api: (document.querySelector('[data-jobs-live]') || {}).getAttribute ? document.querySelector('[data-jobs-live]').getAttribute('data-jobs-api') : null,
                    timeout: document.querySelector('[data-jobs-live]') ? document.querySelector('[data-jobs-live]').getAttribute('data-jobs-timeout-ms') : null,
                    cards: rows.length,
                    ids: rows.map(r => r.getAttribute('data-job-id')),
                    titles: rows.map(r => txt(r.querySelector('h3'))),
                    employers: rows.map(r => txt(r.querySelector('.job-employer'))),
                    link: sec ? (sec.querySelector('a[href="/jobs/remote-rn/"]') ? '/jobs/remote-rn/' : null) : null,
                    nav: !!document.querySelector('.main-nav a[href="/jobs/remote-rn/"]'),
                    overflow: document.documentElement.scrollWidth - window.innerWidth
                  });
                })()"""
            ))
            home["subsetOfLivePage"] = all(i in live["ids"] for i in home["ids"])
            audit["homepage_live_jobs"] = home
            clip_selector(cdp, SHOTS / "homepage-jobs-entry.png", "#rn-examples", 14, 18)
            shots_taken.append("homepage-jobs-entry.png")
            metrics["screenshots"]["homepage-jobs-entry.png"] = {"clip": True}
            audit["screenshots"]["homepage-jobs-entry.png"] = {"bytes": (SHOTS / "homepage-jobs-entry.png").stat().st_size}
            # homepage with JS blocked for jobs script only: no unconfirmed jobs
            cdp.call("Network.setBlockedURLs", {"urls": ["*home-jobs.js*"]})
            goto(cdp, base_live, "/")
            wait(0.6)
            audit["homepage_js_blocked"] = json.loads(cdp.evaluate(
                "JSON.stringify({rows: document.querySelectorAll('[data-jobs-live-list] .job-row').length, api: document.querySelector('[data-jobs-live]') ? document.querySelector('[data-jobs-live]').getAttribute('data-jobs-api') : null, status: (document.querySelector('[data-jobs-live-status]') || {}).textContent || ''})"))
            cdp.call("Network.setBlockedURLs", {"urls": []})

            # =============================================================
            # 6. Sample mode: static cards, JS filtering, no API, no-JS
            # =============================================================
            goto(cdp, base_sample, "/jobs/remote-rn/")
            sample = wait_for(cdp, lambda p: p["cards"] == 3)
            audit["sample_initial"] = sample
            scroll_to(cdp, 0)
            snap(cdp, "jobs-sample.png")
            sample_expand = None
            cdp.evaluate("document.querySelector('.rn-job-toggle').click()")
            time.sleep(0.3)
            sample_expand = json.loads(cdp.evaluate(
                r"""(() => {
                  const det = document.querySelector('.rn-job [data-job-detail]');
                  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
                  return JSON.stringify({
                    expanded: det ? !det.hidden : null,
                    blocks: det ? det.querySelectorAll('h4').length : 0,
                    hasExternal: det ? det.querySelectorAll('a[data-external]').length : 0,
                    text: txt(det).slice(0, 500),
                    apiRequests: performance.getEntriesByType('resource').filter(e => e.name.indexOf('/api/') !== -1).length
                  });
                })()"""
            ))
            audit["sample_expanded"] = sample_expand
            cdp.evaluate("document.querySelector('.rn-job-toggle').click()")
            # sample filter works without network
            cdp.evaluate("""(() => { const b = document.querySelector('input[data-filter="license"][value="unclear"]'); if (b) b.click(); })()""")
            time.sleep(0.3)
            audit["sample_filter"] = read_page(cdp)
            cdp.evaluate("document.querySelector('[data-jobs-clear-all]').click()")
            time.sleep(0.2)
            # sample no-JS: static cards stay readable
            cdp.call("Emulation.setScriptExecutionDisabled", {"value": True})
            goto(cdp, base_sample, "/jobs/remote-rn/")
            wait(0.4)
            snap(cdp, "sample-no-js.png")
            cdp.call("Emulation.setScriptExecutionDisabled", {"value": False})
            wait(0.2)
            audit["sample_no_js"] = json.loads(cdp.evaluate(
                r"""(() => {
                  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
                  const cards = Array.from(document.querySelectorAll('.rn-job'));
                  return JSON.stringify({
                    cards: cards.length,
                    firstText: cards.length ? txt(cards[0]).slice(0, 300) : '',
                    noscriptText: txt(document.querySelector('.jobs-footnote')) || Array.from(document.querySelectorAll('noscript')).map(n => txt(n)).join(' ').slice(0, 200),
                    staticSummary: txt(document.querySelector('[data-jobs-summary]')),
                    toggleCount: document.querySelectorAll('.rn-job-toggle').length,
                    hasLinks: document.querySelectorAll('.rn-job a').length
                  });
                })()"""
            ))

            # =============================================================
            # 7. Live no-JS and blocked JS
            # =============================================================
            cdp.call("Emulation.setScriptExecutionDisabled", {"value": True})
            goto(cdp, base_live, "/jobs/remote-rn/")
            wait(0.4)
            snap(cdp, "jobs-no-js.png")
            cdp.call("Emulation.setScriptExecutionDisabled", {"value": False})
            wait(0.3)
            audit["live_no_js"] = json.loads(cdp.evaluate(
                r"""(() => {
                  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
                  const cards = document.querySelectorAll('.rn-job').length;
                  const ns = document.querySelector('.jobs-noscript');
                  return JSON.stringify({
                    cards: cards,
                    noscriptVisible: ns ? ns.offsetHeight > 0 : false,
                    noscriptText: txt(ns).slice(0, 260),
                    summary: txt(document.querySelector('[data-jobs-summary]')),
                    stateHidden: document.querySelector('[data-jobs-state]') ? document.querySelector('[data-jobs-state]').hidden : null,
                    externalLinks: document.querySelectorAll('.rn-job a').length,
                    methodVisible: !!document.querySelector('.jobs-method')
                  });
                })()"""
            ))
            cdp.call("Network.setBlockedURLs", {"urls": ["*remote-rn.js*"]})
            goto(cdp, base_live, "/jobs/remote-rn/")
            wait(0.8)
            audit["js_blocked_remote_rn"] = read_page(cdp)
            cdp.call("Network.setBlockedURLs", {"urls": ["*jobs-validity.js*"]})
            goto(cdp, base_live, "/jobs/remote-rn/")
            wait(0.8)
            audit["js_blocked_core"] = read_page(cdp)
            cdp.call("Network.setBlockedURLs", {"urls": []})

            # =============================================================
            # 8. Off mode: no entry, no requests, no jobs page
            # =============================================================
            goto(cdp, base_off, "/")
            wait(0.4)
            audit["off_mode"] = json.loads(cdp.evaluate(
                "JSON.stringify({jobsLinks: document.querySelectorAll('a[href^=\"/jobs\"]').length, scripts: Array.from(document.querySelectorAll('script[src]')).map(s=>s.getAttribute('src')).filter(s=>s.indexOf('jobs')!==-1), api: performance.getEntriesByType('resource').filter(e=>e.name.indexOf('/api/')!==-1).length})"))
            # off /jobs/remote-rn/ is a 404 page
            cdp.navigate(base_off + "/jobs/remote-rn/", "/jobs/remote-rn/")
            wait(0.3)
            audit["off_jobs_page"] = json.loads(cdp.evaluate("JSON.stringify({title: document.title, cards: document.querySelectorAll('.rn-job').length, bodyStart: (document.body.innerText || '').replace(/\\s+/g,' ').slice(0, 120)})"))

            # =============================================================
            # 9. Empty supply state
            # =============================================================
            goto(cdp, base_empty, "/jobs/remote-rn/")
            empty = wait_for(cdp, lambda p: p["state"] == "empty" and p["stateHidden"] is False)
            audit["empty_supply"] = empty
            scroll_to(cdp, 0)
            wait(0.2)
            snap(cdp, "empty-supply.png")

            # =============================================================
            # 10. API 503 / network error and recovery
            # =============================================================
            goto(cdp, base_error, "/jobs/remote-rn/")
            err503 = wait_for(cdp, lambda p: p["state"] == "unavailable" and p["stateHidden"] is False)
            audit["api_503"] = err503
            scroll_to(cdp, 0)
            wait(0.2)
            snap(cdp, "network-error.png")
            # real network failure while a loaded page is open: old jobs must disappear
            goto(cdp, base_live, "/jobs/remote-rn/")
            wait_for(cdp, lambda p: p["cards"] == 38)
            cdp.call("Network.emulateNetworkConditions", {"offline": True, "latency": 0, "downloadThroughput": 0, "uploadThroughput": 0})
            cdp.evaluate("window.dispatchEvent(new Event('online'))")
            offline = wait_for(cdp, lambda p: p["state"] == "unavailable" and p["cards"] == 0, timeout=12)
            audit["network_offline"] = offline
            scroll_to(cdp, 0)
            wait(0.2)
            snap(cdp, "network-error-offline.png")
            cdp.call("Network.emulateNetworkConditions", {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
            # Chrome may fire its own online event; if not, dispatch one. Either way
            # the page must re-request and recover without stale postings.
            cdp.evaluate("window.dispatchEvent(new Event('online'))")
            recovered = wait_for(cdp, lambda p: p["cards"] == 38 and p["state"] == "ok", timeout=12)
            audit["network_recovered"] = {"cards": recovered["cards"], "state": recovered["state"], "summary": recovered["summary"]}

            # =============================================================
            # 11. Request timeout (10s real) + retry recovers
            # =============================================================
            goto(cdp, base_slow, "/jobs/remote-rn/")
            loading = wait_for(cdp, lambda p: p["state"] == "loading", timeout=5)
            t0 = time.time()
            timed_out = wait_for(cdp, lambda p: p["state"] == "timeout" and p["stateHidden"] is False, timeout=18)
            elapsed = round(time.time() - t0, 2)
            audit["request_timeout"] = {"loadingState": loading["state"] if loading else None, "state": timed_out["state"],
                                        "title": timed_out["stateTitle"], "body": timed_out["stateBody"], "cards": timed_out["cards"],
                                        "elapsed_seconds": elapsed, "requests_seen_by_server": slow_state["count"]}
            scroll_to(cdp, 0)
            wait(0.2)
            snap(cdp, "request-timeout.png")
            cdp.evaluate("document.querySelector('[data-jobs-retry]').click()")
            retry = wait_for(cdp, lambda p: p["cards"] == 38 and p["state"] == "ok", timeout=10)
            audit["request_timeout_retry"] = {"cards": retry["cards"], "state": retry["state"], "requests_seen_by_server": slow_state["count"],
                                              "summary": retry["summary"]}

            # =============================================================
            # 12. Expiry while page is open (48h TTL boundary)
            # =============================================================
            # Regenerate the near-expiry fixture immediately before navigating so the
            # remaining TTL is measured from this page load, not from script start.
            make_expiry_data(12)
            goto(cdp, base_expiry, "/jobs/remote-rn/")
            t_exp = time.time()
            exp_initial = wait_for(cdp, lambda p: p["cards"] == 38, timeout=6)
            if exp_initial["cards"] != 38:
                raise RuntimeError(f"expiry fixture did not load 38 jobs: {exp_initial['cards']} state={exp_initial['state']} title={exp_initial['stateTitle']}")
            expired = wait_for(cdp, lambda p: p["cards"] == 0 and p["state"] == "empty" and p["stateHidden"] is False, timeout=20)
            audit["open_page_expiry"] = {"initialCards": exp_initial["cards"], "finalCards": expired["cards"],
                                         "state": expired["state"], "title": expired["stateTitle"], "body": expired["stateBody"],
                                         "elapsed_seconds": round(time.time() - t_exp, 2), "apiRequests": expired["apiRequests"]}
            scroll_to(cdp, 0)
            wait(0.2)
            snap(cdp, "expiry-removed.png")

            # =============================================================
            # 13. Official close withdrawn on next refresh (online event)
            # =============================================================
            goto(cdp, base_closed, "/jobs/remote-rn/")
            cl_initial = wait_for(cdp, lambda p: p["cards"] == 38)
            target_id = cl_initial["firstId"]
            store_path = closed_data / "store" / "jobs.json"
            store = json.loads(store_path.read_text(encoding="utf-8"))
            closed_key = None
            for k, rec in store["records"].items():
                if str(rec.get("source_job_id")) == str(target_id) and rec.get("status") == "verified":
                    rec["status"] = "closed"
                    rec["review_reason"] = "m2 browser audit: employer closed posting"
                    closed_key = k
                    break
            store["updated_at"] = now_iso()
            store_path.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
            time.sleep(0.3)
            cdp.evaluate("window.dispatchEvent(new Event('online'))")
            closed = wait_for(cdp, lambda p: p["cards"] == 37 and target_id not in p["ids"], timeout=12)
            audit["official_close_refresh"] = {"closedJobId": target_id, "storeKey": closed_key, "cardsBefore": cl_initial["cards"],
                                               "cardsAfter": closed["cards"], "stillPresent": target_id in closed["ids"],
                                               "count": closed["count"]}

            # =============================================================
            # 14. Shortened refresh interval (test fixture) fires timer
            # =============================================================
            goto(cdp, base_fast, "/jobs/remote-rn/")
            fast0 = wait_for(cdp, lambda p: p["cards"] == 38)
            time.sleep(4.2)
            fast1 = read_page(cdp)
            audit["interval_refresh_fixture"] = {"initialApiRequests": fast0["apiRequests"], "after4sApiRequests": fast1["apiRequests"],
                                                 "cards": fast1["cards"], "refreshAttr": cdp.evaluate("document.querySelector('[data-jobs-browser]').getAttribute('data-jobs-refresh-minutes')")}

            # =============================================================
            # 15. Overflow matrix: sample at all viewports + home mobile
            # =============================================================
            for name, vp in VIEWPORTS.items():
                cdp.set_viewport(vp)
                goto(cdp, base_sample, "/jobs/remote-rn/")
                wait_for(cdp, lambda x: x["cards"] == 3)
                ov = json.loads(cdp.evaluate(OVERFLOW_JS))
                metrics["overflow_matrix"][f"sample-{name}"] = ov
            cdp.set_viewport(VIEWPORTS["mobile"])
            goto(cdp, base_live, "/")
            wait_for(cdp, lambda x: False, timeout=2.5)
            metrics["overflow_matrix"]["home-live-mobile"] = json.loads(cdp.evaluate(OVERFLOW_JS))
            cdp.set_viewport(VIEWPORTS["small-320"])
            goto(cdp, base_live, "/")
            wait_for(cdp, lambda x: False, timeout=2.5)
            metrics["overflow_matrix"]["home-live-320"] = json.loads(cdp.evaluate(OVERFLOW_JS))

            cdp.close()
    finally:
        for key, (srv, _base) in servers.items():
            stop_srv(srv)

    audit["screenshots_taken"] = sorted(set(shots_taken))
    audit["overflow_any"] = any(v.get("overflow") for v in metrics["overflow_matrix"].values())
    AUDIT_OUT.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    metrics["screenshots_count"] = len(set(shots_taken))
    METRICS_OUT.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "screenshots": len(set(shots_taken)),
        "overflow_any": audit["overflow_any"],
        "live_cards": audit["live_initial"]["cards"],
        "sample_cards": audit["sample_initial"]["cards"],
        "timeout": audit["request_timeout"],
        "expiry": audit["open_page_expiry"],
        "close_refresh": audit["official_close_refresh"],
        "audit": str(AUDIT_OUT),
        "metrics": str(METRICS_OUT),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
