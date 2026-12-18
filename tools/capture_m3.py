#!/usr/bin/env python3
"""M3 real-browser verification and screenshot capture (headless Chrome via CDP).

Builds the site in off / sample / live modes under .tmp/m3-preview, serves it
with the local same-origin jobs API (normal / error / delayed / timeout) and a
short-TTL expiry fixture, then drives Chrome to verify:

  * checker contextual RN job entry (sample + live), reset / switch clearing,
    non-NLC / same-state / invalid-param suppression, back/forward/refresh,
    live error and 10s timeout states, stale async response ignored after reset;
  * jobs page reverse links, job -> policy -> browser back restore of query,
    filters, sort, scroll and expanded card, expired role removal and no stale
    restore, live feed failure state;
  * NLC overview, 51-state detail notes across the four statuses, states index,
    state profile details, California RN guide, method, dataset, terms, pricing;
  * six-viewport horizontal overflow matrix;
  * required M3 screenshots into docs/M3/screenshots/.

Outputs:
  .tmp/m3-browser-audit.json
  .tmp/m3-browser-metrics.json
  docs/M3/screenshots/*.png

Usage: python -B -X utf8 tools/capture_m3.py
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
from capture_m1_screenshots import OVERFLOW_JS, shot_png  # noqa: E402
from capture_m13 import fresh_build, start_srv, stop_srv  # noqa: E402
from tools import serve_m13  # noqa: E402

DATA_DIR = ROOT / "data" / "jobs"
SHOTS = ROOT / "docs" / "M3" / "screenshots"
PREVIEW = ROOT / ".tmp" / "m3-preview"
FIXTURES = ROOT / ".tmp" / "m3-fixtures"
AUDIT_OUT = ROOT / ".tmp" / "m3-browser-audit.json"
METRICS_OUT = ROOT / ".tmp" / "m3-browser-metrics.json"
CDP_PORT = int(os.environ.get("COMPACT_M3_CDP_PORT", "9345"))

VIEWPORTS = {
    "desktop": {"width": 1440, "height": 900, "device_scale_factor": 1, "mobile": False},
    "laptop": {"width": 1280, "height": 800, "device_scale_factor": 1, "mobile": False},
    "tablet": {"width": 768, "height": 1024, "device_scale_factor": 1, "mobile": True},
    "mobile": {"width": 390, "height": 844, "device_scale_factor": 2, "mobile": True},
    "mobile-small": {"width": 360, "height": 800, "device_scale_factor": 2, "mobile": True},
    "small-320": {"width": 320, "height": 700, "device_scale_factor": 2, "mobile": True},
}

OVERFLOW_PAGES = [
    "/",
    "/tools/checker/?compact=nlc&home=TX&target=FL",
    "/compacts/nlc/",
    "/compacts/nlc/texas/",
    "/compacts/nlc/california/",
    "/states/",
    "/states/texas/",
    "/guides/california-rn-endorsement/",
    "/jobs/remote-rn/",
    "/method/",
    "/terms/",
    "/pricing/",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return (0, 0)
    return (int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big"))


# ---------------------------------------------------------------------------
# Fixtures / servers
# ---------------------------------------------------------------------------
def make_expiry_data(seconds_to_expiry: int = 14) -> Path:
    from tools.jobs import config as jobs_config, models, publish as jobs_publish, store as jobs_store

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


def start_delayed_server(dist: Path, data_dir: Path, delay_seconds: float, first_n: int = 1,
                         default_mode: str = "normal"):
    """Local server whose first N /api/jobs/remote-rn requests sleep then answer normally."""
    from http.server import ThreadingHTTPServer
    import threading

    base_handler = serve_m13.make_handler(dist, data_dir=data_dir, default_mode=default_mode)
    state = {"count": 0}

    class DelayedHandler(base_handler):
        def _api(self, qs, head_only=False):
            state["count"] += 1
            if state["count"] <= first_n:
                time.sleep(delay_seconds)
            return super()._api(qs, head_only=head_only)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), DelayedHandler)
    srv.daemon_threads = True
    srv.handle_error = lambda *a, **k: None
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, th, f"http://127.0.0.1:{srv.server_address[1]}", state


# ---------------------------------------------------------------------------
# JS probes
# ---------------------------------------------------------------------------
CHECKER_JS = r"""
(() => {
  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
  const box = document.querySelector('[data-checker-result]');
  const cfgEl = document.querySelector('[data-checker-jobs]');
  const rj = box ? box.querySelector('.result-jobs') : null;
  let order = null;
  if (box && rj) {
    const links = box.querySelector('.result-links');
    if (links) {
      const pos = links.compareDocumentPosition(rj);
      order = { linksBeforeJobs: !!(pos & Node.DOCUMENT_POSITION_FOLLOWING), afterLinks: !!(links.compareDocumentPosition(rj) & Node.DOCUMENT_POSITION_FOLLOWING) };
    }
  }
  let banned = [];
  if (box) {
    const t = box.innerHTML || '';
    ['You qualify for these jobs', 'You can legally work in this state', 'These jobs are available to you'].forEach(s => { if (t.indexOf(s) !== -1) banned.push(s); });
  }
  return JSON.stringify({
    path: location.pathname, search: location.search,
    compact: (document.querySelector('[data-checker-compact]') || {}).value || '',
    home: (document.querySelector('[data-checker-home]') || {}).value || '',
    target: (document.querySelector('[data-checker-target]') || {}).value || '',
    resultType: box ? box.getAttribute('data-result-type') : null,
    resultHidden: box ? !!box.hidden : null,
    jobsContextAttr: box ? box.getAttribute('data-jobs-context') : null,
    resultJobs: rj ? {
      mode: rj.getAttribute('data-jobs-context'),
      title: txt(rj.querySelector('.result-jobs-title')),
      copy: txt(rj.querySelector('.result-jobs-copy')),
      note: txt(rj.querySelector('.result-jobs-note')),
      linkText: txt(rj.querySelector('.result-jobs-link a')),
      href: rj.querySelector('.result-jobs-link a') ? rj.querySelector('.result-jobs-link a').getAttribute('href') : null
    } : null,
    resultJobCount: box ? box.querySelectorAll('.result-jobs').length : 0,
    verdict: txt(box ? box.querySelector('.result-verdict') : null),
    cfgMode: cfgEl ? cfgEl.getAttribute('data-jobs-mode') : null,
    hasCfg: !!cfgEl,
    cfgPage: cfgEl ? (() => { try { return JSON.parse(cfgEl.textContent || '{}').page || null; } catch (e) { return 'ERR'; } })() : null,
    jobScripts: Array.from(document.querySelectorAll('script[src]')).map(s => s.getAttribute('src')).filter(s => /jobs|remote-rn/.test(s)),
    mainJobsLinks: Array.from(document.querySelectorAll('main a[href*="/jobs/"]')).map(a => a.getAttribute('href')),
    bodyJobsLinks: Array.from(document.querySelectorAll('a[href*="/jobs/"]')).length,
    hasReset: !!document.querySelector('[data-checker-reset]'),
    hintText: txt(document.querySelector('[data-checker-hint]')),
    initialHintHidden: (() => { const h = document.querySelector('[data-checker-hint]'); return h ? !!h.hidden : null; })(),
    order: order,
    bannedInResult: banned,
    hasHomeExamples: !!document.querySelector('#rn-examples')
  });
})()
"""

JOB_PAGE_JS = r"""
(() => {
  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
  const state = document.querySelector('[data-jobs-state]');
  const cards = Array.from(document.querySelectorAll('.rn-job'));
  const expanded = [];
  cards.forEach(c => { const d = c.querySelector('[data-job-detail]'); if (d && !d.hidden) expanded.push(d.id); });
  let stored = null;
  try { stored = sessionStorage.getItem('compact-rn-jobs-view'); } catch (e) { /* ignore */ }
  return JSON.stringify({
    path: location.pathname, search: location.search, url: location.pathname + location.search,
    scrollY: Math.round(window.scrollY || 0),
    mode: (document.querySelector('[data-jobs-browser]') || { getAttribute: () => null }).getAttribute('data-jobs-mode'),
    cards: cards.length,
    titles: cards.map(c => txt(c.querySelector('.rn-job-title'))),
    countText: txt(document.querySelector('[data-jobs-count]')),
    summaryText: txt(document.querySelector('[data-jobs-summary]')),
    stateHidden: state ? !!state.hidden : null,
    stateKind: state ? state.getAttribute('data-state') : null,
    stateTitle: state ? txt(state.querySelector('.jobs-state-title')) : null,
    stateBody: state ? txt(state.querySelector('.jobs-state-body')) : null,
    searchValue: (document.querySelector('[data-jobs-search]') || { value: '' }).value || '',
    sortValue: (document.querySelector('[data-jobs-sort]') || { value: '' }).value || '',
    checked: Array.from(document.querySelectorAll('input[data-filter]:checked')).map(i => i.getAttribute('data-filter') + ':' + i.value),
    expanded: expanded,
    stored: stored,
    externalLinks: Array.from(document.querySelectorAll('a[data-external]')).map(a => ({ href: a.getAttribute('href'), text: txt(a) })),
    detailsCount: document.querySelectorAll('[data-job-detail]').length,
    bodyHasApply: /View employer posting|Open application/.test(document.body.innerText || ''),
    bodyHasExampleTitle: /Clinical Review Nurse - Concurrent Review NICU|Case Manager RN \(Remote\)/.test(document.body.innerText || '')
  });
})()
"""

CARD_READ_JS = r"""
((needle) => {
  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
  const cards = Array.from(document.querySelectorAll('.rn-job'));
  const c = cards.find(x => txt(x.querySelector('.rn-job-title')).indexOf(needle) !== -1);
  if (!c) return JSON.stringify({ found: false });
  const d = c.querySelector('[data-job-detail]');
  return JSON.stringify({
    found: true,
    title: txt(c.querySelector('.rn-job-title')),
    detailId: d ? d.id : null,
    expanded: d ? !d.hidden : null,
    toggleText: txt(c.querySelector('.rn-job-toggle')),
    links: Array.from((d || c).querySelectorAll('.rn-next-links a')).map(a => ({ href: a.getAttribute('href'), text: txt(a) })),
    notes: Array.from((d || c).querySelectorAll('.rn-detail-note')).map(t => txt(t)),
    nextText: txt((d || c).querySelector('.rn-next-links')),
    external: Array.from((d || c).querySelectorAll('a[data-external]')).map(a => a.getAttribute('href'))
  });
})
"""

PAGE_JS = r"""
(() => {
  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
  const ctx = {};
  document.querySelectorAll('[data-jobs-context]').forEach(el => {
    const k = el.getAttribute('data-jobs-context');
    (ctx[k] = ctx[k] || []).push({
      tag: el.tagName.toLowerCase(),
      cls: String(el.className || ''),
      text: (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 4000),
      hrefs: Array.from(el.querySelectorAll('a')).map(a => a.getAttribute('href')),
      linkTexts: Array.from(el.querySelectorAll('a')).map(a => (a.textContent || '').replace(/\s+/g, ' ').trim())
    });
  });
  const ld = [];
  document.querySelectorAll('script[type="application/ld+json"]').forEach(s => {
    try {
      const d = JSON.parse(s.textContent || '{}');
      const g = d['@graph'] || [d];
      g.forEach(x => { if (x && x['@type']) ld.push(x['@type']); });
    } catch (e) { ld.push('ERR'); }
  });
  return JSON.stringify({
    path: location.pathname, title: document.title,
    canonical: (document.querySelector('link[rel="canonical"]') || {}).href || '',
    robots: (document.querySelector('meta[name="robots"]') || {}).content || '',
    h1: txt(document.querySelector('h1')),
    jobsContexts: ctx,
    jobsLinks: Array.from(document.querySelectorAll('main a[href^="/jobs/"]')).map(a => a.getAttribute('href')),
    allJobsLinks: Array.from(document.querySelectorAll('a[href^="/jobs/"]')).map(a => a.getAttribute('href')),
    jobPostingLd: ld.indexOf('JobPosting') !== -1,
    ldTypes: ld,
    homeExamples: (() => {
      const el = document.querySelector('#rn-examples');
      if (!el) return { exists: false };
      return { exists: true, mode: el.getAttribute('data-jobs-mode'),
        links: Array.from(el.querySelectorAll('a')).map(a => a.getAttribute('href')),
        text: (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 500) };
    })(),
    text: (document.body ? document.body.innerText : '').replace(/\s+/g, ' ').slice(0, 30000)
  });
})()
"""

TERMS_JS = r"""
(() => {
  const txt = el => el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '';
  const hs = Array.from(document.querySelectorAll('main h3')).map(h => txt(h));
  const mainTxt = txt(document.querySelector('main'));
  return JSON.stringify({
    h3: hs,
    hasJobsUseHeading: hs.some(h => h === 'Remote RN job listings'),
    hasPrivacyHeading: hs.some(h => h === 'Job listing search and browser storage'),
    hasSessionKey: mainTxt.indexOf('compact-rn-jobs-view') !== -1,
    hasApiPath: mainTxt.indexOf('/api/jobs/remote-rn') !== -1,
    hasSampleNote: mainTxt.indexOf('dated historical research examples, not live openings') !== -1,
    hasCloudflare: mainTxt.indexOf('Cloudflare Web Analytics') !== -1,
    hasNoDataClaim: /we collect no (personal )?data/i.test(mainTxt),
    textLen: mainTxt.length
  });
})()
"""


def ev_json(cdp: CDP, js: str, arg: str | None = None):
    expr = js
    if arg is not None:
        expr = f"({js})({json.dumps(arg)})"
    return json.loads(cdp.evaluate(expr))


def checker_state(cdp: CDP) -> dict:
    return ev_json(cdp, CHECKER_JS)


def jobs_state(cdp: CDP) -> dict:
    return ev_json(cdp, JOB_PAGE_JS)


def page_state(cdp: CDP) -> dict:
    return ev_json(cdp, PAGE_JS)


def card_read(cdp: CDP, needle: str) -> dict:
    return ev_json(cdp, CARD_READ_JS, needle)


# ---------------------------------------------------------------------------
# Browser driving helpers
# ---------------------------------------------------------------------------
def wait_until(fn, timeout: float = 12.0, interval: float = 0.15):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            last = fn()
        except Exception:
            last = None
        if last:
            return last
        time.sleep(interval)
    return last


def goto(cdp: CDP, base: str, path: str, timeout: float = 15.0) -> None:
    """Navigate to base+path; wait for the new document (sentinel avoids reading the old one)."""
    expect_path = path.split("?")[0]
    try:
        cdp.evaluate("window.__m3OldDoc = 1")
    except Exception:
        pass
    cdp.call("Page.navigate", {"url": base + path})
    deadline = time.time() + timeout
    ok = False
    while time.time() < deadline:
        time.sleep(0.12)
        try:
            info = json.loads(cdp.evaluate(
                "JSON.stringify({old: typeof window.__m3OldDoc !== 'undefined', ready: document.readyState,"
                " p: location.pathname, href: location.href})"))
        except Exception:
            continue
        if not info.get("old") and info.get("ready") == "complete" and info.get("p", "").startswith(expect_path):
            ok = True
            break
    if not ok:
        raise RuntimeError(f"goto failed: {base + path}")
    time.sleep(0.2)


def reload_page(cdp: CDP, timeout: float = 12.0) -> None:
    cdp.evaluate("window.__m3OldDoc = 1")
    cdp.call("Page.reload", {"ignoreCache": True})
    wait_until(lambda: not json.loads(cdp.evaluate("JSON.stringify(typeof window.__m3OldDoc !== 'undefined')")) and
               json.loads(cdp.evaluate("JSON.stringify(document.readyState === 'complete')")), timeout, 0.12)


def wait_path(cdp: CDP, prefix: str, timeout: float = 10.0) -> bool:
    def _ok():
        p = json.loads(cdp.evaluate("JSON.stringify({p: location.pathname, r: document.readyState})"))
        return p.get("r") == "complete" and str(p.get("p", "")).startswith(prefix)
    return bool(wait_until(_ok, timeout, 0.12))


def scroll_sel(cdp: CDP, selector: str, block: str = "center", pause: float = 0.3) -> None:
    cdp.evaluate(
        "(() => { const el = document.querySelector(%s); if (!el) return;"
        " el.scrollIntoView({block: %s, inline: 'nearest', behavior: 'instant'}); })()"
        % (json.dumps(selector), json.dumps(block)))
    time.sleep(pause)


def scroll_y(cdp: CDP, y: int) -> None:
    cdp.evaluate("window.scrollTo({top: %d, left: 0, behavior: 'instant'})" % int(y))
    time.sleep(0.2)


def dom_click(cdp: CDP, selector: str) -> None:
    cdp.evaluate("(() => { const el = document.querySelector(%s); if (el) el.click(); })()" % json.dumps(selector))
    time.sleep(0.2)


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict] = []
        self.screenshots: dict = {}

    def check(self, cid: str, ok: bool, detail=None) -> None:
        rec = {"id": cid, "ok": bool(ok), "detail": detail}
        self.checks.append(rec)
        if not ok:
            print("FAIL", cid, json.dumps(detail, ensure_ascii=False)[:600])

    def snap(self, cdp: CDP, name: str) -> None:
        p = SHOTS / name
        shot_png(cdp, p)
        w, h = png_size(p)
        self.screenshots[name] = {"bytes": p.stat().st_size, "width": w, "height": h}


# ---------------------------------------------------------------------------
# Checker scenarios
# ---------------------------------------------------------------------------
def wait_checker(cdp: CDP, pred, timeout: float = 8.0) -> dict:
    res = wait_until(lambda: (lambda s: s if pred(s) else None)(checker_state(cdp)), timeout, 0.12)
    return res or checker_state(cdp)


def sample_checker_suite(cdp: CDP, base_sample: str, audit: Audit) -> None:
    cdp.set_viewport(VIEWPORTS["desktop"])
    goto(cdp, base_sample, "/tools/checker/?compact=nlc&home=TX&target=FL")
    st = wait_checker(cdp, lambda s: s["resultType"] == "yes" and s["jobsContextAttr"] == "sample")
    rj = st.get("resultJobs") or {}
    audit.check("C01_sample_nlc_entry", st["resultType"] == "yes" and rj.get("mode") == "sample"
                and rj.get("title") == "RN Job Examples"
                and "Historical research examples" in (rj.get("copy") or "")
                and "Examples checked" in (rj.get("copy") or "")
                and rj.get("href") == "/jobs/remote-rn/"
                and "Compare example RN job requirements" in (rj.get("linkText") or "")
                and "license rule, not an employer hiring decision" in (rj.get("note") or "")
                and st.get("resultJobCount") == 1
                and (st.get("order") or {}).get("linksBeforeJobs") is True
                and not st.get("bannedInResult")
                and st.get("cfgMode") == "sample" and st.get("cfgPage") == "/jobs/remote-rn/", st)
    scroll_sel(cdp, "[data-checker-result]", "center")
    audit.snap(cdp, "checker-nlc-result.png")

    # homepage uses the same checker entry
    goto(cdp, base_sample, "/?compact=nlc&home=TX&target=FL")
    hs = wait_checker(cdp, lambda s: s["resultType"] == "yes" and s["jobsContextAttr"] == "sample")
    hrj = hs.get("resultJobs") or {}
    audit.check("C01b_home_checker_same_entry", hrj.get("title") == "RN Job Examples"
                and hrj.get("href") == "/jobs/remote-rn/" and hs.get("hasHomeExamples") is True, hs)

    # non-NLC / same state / NLC to non-member / incomplete / invalid
    cases = [
        ("C02a_non_nlc", "/tools/checker/?compact=counseling&home=TX&target=CA", "no"),
        ("C02b_same_state", "/tools/checker/?compact=nlc&home=TX&target=TX", "same_state"),
        ("C02c_nlc_to_nonmember", "/tools/checker/?compact=nlc&home=TX&target=CA", "no"),
        ("C02d_nlc_to_implementing", "/tools/checker/?compact=nlc&home=TX&target=MA", None),
        ("C02e_pending_target", "/tools/checker/?compact=nlc&home=TX&target=MI", None),
    ]
    verdicts = {}
    for cid, path, rtype in cases:
        goto(cdp, base_sample, path)
        s = checker_state(cdp)
        ok = s.get("resultJobCount", 1) == 0 and s.get("jobsContextAttr") == "" and not s.get("resultJobs")
        if rtype:
            ok = ok and s.get("resultType") == rtype
        else:
            ok = ok and s.get("resultType") != "yes"
        verdicts[cid] = {"resultType": s.get("resultType"), "verdict": s.get("verdict"), "jobsContext": s.get("jobsContextAttr")}
        audit.check(cid, ok, {"state": {k: s.get(k) for k in ("resultType", "verdict", "jobsContextAttr", "resultJobCount", "resultJobs")}})

    goto(cdp, base_sample, "/tools/checker/?compact=nlc&home=TX&target=CA")
    scroll_sel(cdp, "[data-checker-result]", "center")
    audit.snap(cdp, "checker-non-nlc.png")

    goto(cdp, base_sample, "/tools/checker/?compact=nlc&home=TX")
    s = checker_state(cdp)
    audit.check("C02f_incomplete_no_context", s.get("resultJobCount") == 0 and s.get("jobsContextAttr") == "" and
                (s.get("resultHidden") is True or s.get("resultType") != "yes"), s)

    goto(cdp, base_sample, "/tools/checker/?compact=nlc&home=ZZ&target=FL")
    s = checker_state(cdp)
    audit.check("C02g_invalid_param_no_context", s.get("resultJobCount") == 0 and s.get("jobsContextAttr") == "" and
                s.get("resultType") != "yes", s)

    # reset button clears result, context, fields and query
    goto(cdp, base_sample, "/tools/checker/?compact=nlc&home=TX&target=FL")
    wait_checker(cdp, lambda s: s["jobsContextAttr"] == "sample")
    dom_click(cdp, "[data-checker-reset]")
    time.sleep(0.25)
    s = checker_state(cdp)
    audit.check("C03_reset_clears_all",
                s.get("compact") == "" and s.get("home") == "" and s.get("target") == ""
                and s.get("resultHidden") is True and s.get("resultType") == "idle"
                and s.get("resultJobCount") == 0 and s.get("jobsContextAttr") == "" and s.get("search") == ""
                and "Choose a profession" in (s.get("hintText") or "") and s.get("hasReset") is True, s)
    scroll_sel(cdp, ".checker-card", "start")
    audit.snap(cdp, "checker-reset.png")

    # submit valid again, then switch profession / state -> old entry cleared
    def _set(sel_val: dict):
        js = """(() => { const f=document.querySelector('[data-checker]');
          const c=f.querySelector('[data-checker-compact]'), h=f.querySelector('[data-checker-home]'), t=f.querySelector('[data-checker-target]');
          %s
          f.querySelector('button[type="submit"]').click(); })()"""
        lines = []
        for key, val in sel_val.items():
            lines.append(f"{key}.value = {json.dumps(val)};")
        cdp.evaluate(js % " ".join(lines))
        time.sleep(0.25)

    _set({"c": "nlc", "h": "TX", "t": "FL"})
    s1 = checker_state(cdp)
    audit.check("C04a_resubmit_sets_context", s1.get("resultType") == "yes" and s1.get("jobsContextAttr") == "sample", s1)
    _set({"c": "counseling", "h": "TX", "t": "CA"})
    s2 = checker_state(cdp)
    audit.check("C04b_switch_profession_clears", s2.get("resultJobCount") == 0 and s2.get("jobsContextAttr") == "", s2)
    _set({"c": "nlc", "h": "TX", "t": "FL"})
    s3 = checker_state(cdp)
    _set({"t": "CA"})
    s4 = checker_state(cdp)
    audit.check("C04c_switch_target_nonmember_clears", s3.get("jobsContextAttr") == "sample" and s4.get("resultJobCount") == 0 and s4.get("jobsContextAttr") == "", {"before": s3.get("jobsContextAttr"), "after": s4.get("jobsContextAttr"), "afterType": s4.get("resultType")})
    _set({"t": "FL"})
    s5 = checker_state(cdp)
    _set({"h": "CA"})
    s6 = checker_state(cdp)
    audit.check("C04d_switch_home_nonmember_clears", s5.get("jobsContextAttr") == "sample" and s6.get("resultJobCount") == 0 and s6.get("jobsContextAttr") == "" and s6.get("resultType") != "yes", {"before": s5.get("jobsContextAttr"), "after": s6.get("jobsContextAttr"), "afterType": s6.get("resultType")})

    # back / forward / refresh across checker -> jobs page -> back
    goto(cdp, base_sample, "/tools/checker/?compact=nlc&home=TX&target=FL")
    wait_checker(cdp, lambda s: s["resultType"] == "yes" and s["jobsContextAttr"] == "sample")
    cdp.evaluate("location.assign('/jobs/remote-rn/')")
    ok_jobs = wait_path(cdp, "/jobs/")
    time.sleep(0.2)
    cdp.evaluate("history.back()")
    ok_back = wait_path(cdp, "/tools/checker/")
    sb = wait_checker(cdp, lambda s: s["resultType"] == "yes" and s["jobsContextAttr"] == "sample", 6)
    cdp.evaluate("history.forward()")
    ok_fwd = wait_path(cdp, "/jobs/")
    time.sleep(0.2)
    cdp.evaluate("history.back()")
    ok_back2 = wait_path(cdp, "/tools/checker/")
    sb2 = wait_checker(cdp, lambda s: s["resultType"] == "yes" and s["jobsContextAttr"] == "sample", 6)
    reload_page(cdp)
    time.sleep(0.3)
    sr = wait_checker(cdp, lambda s: s["resultType"] == "yes" and s["jobsContextAttr"] == "sample", 6)
    audit.check("C05_back_forward_refresh_restore",
                ok_jobs and ok_back and ok_fwd and ok_back2
                and sb.get("jobsContextAttr") == "sample" and sb.get("resultType") == "yes"
                and sb2.get("jobsContextAttr") == "sample" and sb2.get("resultType") == "yes"
                and sr.get("jobsContextAttr") == "sample" and sr.get("resultType") == "yes"
                and (sr.get("resultJobs") or {}).get("href") == "/jobs/remote-rn/",
                {"back": sb.get("jobsContextAttr"), "back2": sb2.get("jobsContextAttr"), "reload": sr.get("jobsContextAttr")})
    audit.sample_checker_verdicts = verdicts

    # mobile screenshot of the NLC result entry
    cdp.set_viewport(VIEWPORTS["mobile"])
    goto(cdp, base_sample, "/tools/checker/?compact=nlc&home=TX&target=FL")
    wait_checker(cdp, lambda s: s["resultType"] == "yes" and s["jobsContextAttr"] == "sample")
    scroll_sel(cdp, "[data-checker-result]", "center")
    audit.snap(cdp, "checker-mobile.png")
    cdp.set_viewport(VIEWPORTS["desktop"])


def off_checker_suite(cdp: CDP, base_off: str, audit: Audit) -> None:
    cdp.set_viewport(VIEWPORTS["desktop"])
    goto(cdp, base_off, "/tools/checker/?compact=nlc&home=TX&target=FL")
    s = checker_state(cdp)
    audit.check("C07_off_checker_no_jobs_entry", s.get("resultType") == "yes" and s.get("resultJobCount") == 0
                and s.get("jobsContextAttr") == "" and s.get("hasCfg") is False and not s.get("jobScripts")
                and s.get("bodyJobsLinks") == 0, s)
    goto(cdp, base_off, "/")
    h = page_state(cdp)
    audit.check("C07b_off_home_no_jobs_links", len(h.get("allJobsLinks") or []) == 0 and "compact" not in (h.get("jobsContexts") or {}), {"allJobsLinks": h.get("allJobsLinks"), "contexts": list((h.get("jobsContexts") or {}).keys())})


def live_checker_suite(cdp: CDP, bases: dict, audit: Audit) -> None:
    cdp.set_viewport(VIEWPORTS["desktop"])
    # live success
    goto(cdp, bases["live"], "/tools/checker/?compact=nlc&home=TX&target=FL")
    st = wait_checker(cdp, lambda s: s["jobsContextAttr"] in ("live", "unavailable"), 12)
    rj = st.get("resultJobs") or {}
    audit.check("C08_live_success_entry", st.get("resultType") == "yes" and st.get("jobsContextAttr") == "live"
                and st.get("resultJobCount") == 1 and rj.get("mode") == "live"
                and rj.get("title") == "Remote RN job requirements"
                and "Check how employers describe license requirements, residency restrictions and schedules." == rj.get("copy")
                and rj.get("href") == "/jobs/remote-rn/"
                and "Compare remote RN job requirements" in (rj.get("linkText") or "")
                and (st.get("order") or {}).get("linksBeforeJobs") is True
                and not st.get("bannedInResult")
                and "/assets/jobs-validity.js" in (st.get("jobScripts") or []), st)
    scroll_sel(cdp, "[data-checker-result]", "center")
    audit.snap(cdp, "checker-live-result.png")

    # live error: result kept, entry unavailable / absent
    goto(cdp, bases["error"], "/tools/checker/?compact=nlc&home=TX&target=FL")
    se = wait_checker(cdp, lambda s: s["jobsContextAttr"] == "unavailable", 12)
    audit.check("C09_live_error_keeps_policy_result", se.get("resultType") == "yes" and se.get("jobsContextAttr") == "unavailable"
                and se.get("resultJobCount") == 0 and not se.get("resultJobs")
                and "compact pathway may be available" in (se.get("verdict") or ""), se)
    scroll_sel(cdp, "[data-checker-result]", "center")
    audit.snap(cdp, "checker-live-unavailable.png")

    # live timeout: pending -> unavailable after ~10s, stays absent after late payload
    goto(cdp, bases["timeout"], "/tools/checker/?compact=nlc&home=TX&target=FL")
    t0 = time.time()
    pending_seen = wait_until(lambda: checker_state(cdp).get("jobsContextAttr") == "pending", 2.5, 0.05) is not None
    time.sleep(0.3)
    stt = checker_state(cdp)
    pending_attr = stt.get("jobsContextAttr")
    st_timeout = wait_checker(cdp, lambda s: s["jobsContextAttr"] == "unavailable", 15)
    elapsed = round(time.time() - t0, 2)
    time.sleep(2.6)
    st_after = checker_state(cdp)
    audit.check("C10_live_timeout_unavailable_no_late_entry",
                pending_attr == "pending" and st_timeout.get("jobsContextAttr") == "unavailable"
                and st_timeout.get("resultType") == "yes" and st_timeout.get("resultJobCount") == 0
                and st_after.get("jobsContextAttr") == "unavailable" and st_after.get("resultJobCount") == 0
                and 9.0 <= elapsed <= 14.0,
                {"pending_attr": pending_attr, "pending_seen": pending_seen, "elapsed_s": elapsed,
                 "timeout_attr": st_timeout.get("jobsContextAttr"), "after_attr": st_after.get("jobsContextAttr"),
                 "timeout_result_type": st_timeout.get("resultType")})

    # delayed success arriving after reset: must not re-attach stale entry
    goto(cdp, bases["delayed"], "/tools/checker/?compact=nlc&home=TX&target=FL")
    sp = wait_checker(cdp, lambda s: s["jobsContextAttr"] == "pending", 3)
    time.sleep(0.4)
    dom_click(cdp, "[data-checker-reset]")
    time.sleep(0.2)
    sr = checker_state(cdp)
    time.sleep(4.6)
    sa = checker_state(cdp)
    audit.check("C11_stale_async_after_reset_ignored",
                sp.get("jobsContextAttr") == "pending"
                and sr.get("resultHidden") is True and sr.get("resultJobCount") == 0 and sr.get("jobsContextAttr") == ""
                and sa.get("resultHidden") is True and sa.get("resultJobCount") == 0 and sa.get("jobsContextAttr") == ""
                and sa.get("resultType") == "idle",
                {"pending": sp.get("jobsContextAttr"), "after_reset": sr.get("jobsContextAttr"),
                 "after_delayed_response": sa.get("jobsContextAttr"), "after_type": sa.get("resultType")})


# ---------------------------------------------------------------------------
# Jobs page scenarios
# ---------------------------------------------------------------------------
def sample_jobs_suite(cdp: CDP, base_sample: str, audit: Audit) -> dict:
    cdp.set_viewport(VIEWPORTS["desktop"])
    goto(cdp, base_sample, "/jobs/remote-rn/")
    j0 = wait_until(lambda: (lambda s: s if s["cards"] == 3 else None)(jobs_state(cdp)), 8)
    audit.check("J01_sample_jobs_page", j0 is not None and j0.get("mode") == "sample"
                and j0.get("countText") and len(j0.get("titles") or []) == 3, j0)
    audit.check("J01b_sample_no_external_links", j0 is not None and not j0.get("externalLinks") and j0.get("bodyHasApply") is False, j0)
    out = {"initial": j0}

    # reverse link checks in each card
    details = {}
    for needle in ["Case Manager RN (Remote)", "Concurrent Review NICU", "Louisiana license required"]:
        dom_click_card = cdp.evaluate(
            "((needle) => { const cards=Array.from(document.querySelectorAll('.rn-job'));"
            " const txt=el=>el?(el.innerText||el.textContent||'').trim():'';"
            " const c=cards.find(x=>txt(x.querySelector('.rn-job-title')).indexOf(needle)!==-1);"
            " const btn=c?c.querySelector('.rn-job-toggle'):null; if(btn&&btn.getAttribute('aria-expanded')!=='true') btn.click();"
            " return !!btn; })(%s)" % json.dumps(needle))
        time.sleep(0.35)
        details[needle] = card_read(cdp, needle)
        details[needle]["clicked"] = dom_click_card
    out["details"] = details
    ninu = details["Concurrent Review NICU"]
    ninu_links = {l["text"]: l["href"] for l in ninu.get("links", [])}
    mag = details["Louisiana license required"]
    mag_links = {l["text"]: l["href"] for l in mag.get("links", [])}
    tex = [l for l in ninu.get("links", []) if l["href"] == "/states/texas/"]
    lou = [l for l in mag.get("links", []) if l["href"] == "/states/louisiana/"]
    audit.check("J02_reverse_policy_links",
                ninu.get("expanded") is True and ninu_links.get("How listings are checked") == "/method/#jobs-data"
                and ninu_links.get("Check NLC rules") == "/compacts/nlc/"
                and ninu_links.get("Open the license checker") == "/tools/checker/?compact=nlc"
                and len(tex) == 1 and tex[0]["text"] == "Read Texas licensing rules (license wording)"
                and any("separate from any residence restriction" in n for n in ninu.get("notes", []))
                and len([l for l in mag.get("links", []) if l["href"] == "/states/louisiana/"]) == 1
                and len(mag.get("links", [])) == 4
                and any("separate from any residence restriction" in n for n in mag.get("notes", [])),
                {"nicuLinks": ninu.get("links"), "nicuNotes": ninu.get("notes"), "magellanLinks": mag.get("links")})

    # scroll to the NICU detail links for jobs-to-policy screenshot
    cdp.evaluate("""(() => { const cards=Array.from(document.querySelectorAll('.rn-job'));
      const txt=el=>el?(el.innerText||el.textContent||'').trim():'';
      const c=cards.find(x=>txt(x.querySelector('.rn-job-title')).indexOf('Concurrent Review NICU')!==-1);
      if (c) c.querySelector('.rn-actions').scrollIntoView({block:'center', behavior:'instant'}); })()""")
    time.sleep(0.3)
    audit.snap(cdp, "jobs-to-policy.png")

    # J03 job -> policy -> back restore
    # Clear any view saved by the earlier reverse-link walk on a different page
    # (pagehide would rewrite storage if we cleared on the jobs page itself).
    goto(cdp, base_sample, "/pricing/")
    cdp.evaluate("sessionStorage.clear()")
    goto(cdp, base_sample, "/jobs/remote-rn/")
    wait_until(lambda: (lambda s: s if s["cards"] == 3 else None)(jobs_state(cdp)), 8)
    jr = jobs_state(cdp)
    # fresh page starts with no expanded card
    cdp.evaluate("""(() => { document.querySelectorAll('.rn-job-toggle[aria-expanded="true"]').forEach(b => b.click()); })()""")
    time.sleep(0.3)
    cdp.evaluate("sessionStorage.clear()")
    cdp.evaluate("""(() => { const el=document.querySelector('input[data-filter="license"][value="accepted"]'); if (el) el.click(); })()""")
    time.sleep(0.35)
    cdp.evaluate("""(() => { const s=document.querySelector('[data-jobs-sort]'); s.value='posted'; s.dispatchEvent(new Event('change',{bubbles:true})); })()""")
    time.sleep(0.35)
    jf = wait_until(lambda: (lambda s: s if s["cards"] == 2 and "license=accepted" in s["search"] and "sort=posted" in s["search"] else None)(jobs_state(cdp)), 5)
    # expand NICU card and scroll actions into view
    cdp.evaluate("""(() => { const cards=Array.from(document.querySelectorAll('.rn-job'));
      const txt=el=>el?(el.innerText||el.textContent||'').trim():'';
      const c=cards.find(x=>txt(x.querySelector('.rn-job-title')).indexOf('Concurrent Review NICU')!==-1);
      if (c) { const b=c.querySelector('.rn-job-toggle'); if (b && b.getAttribute('aria-expanded')!=='true') b.click(); } })()""")
    time.sleep(0.35)
    cdp.evaluate("""(() => { const cards=Array.from(document.querySelectorAll('.rn-job'));
      const txt=el=>el?(el.innerText||el.textContent||'').trim():'';
      const c=cards.find(x=>txt(x.querySelector('.rn-job-title')).indexOf('Concurrent Review NICU')!==-1);
      if (c) c.querySelector('.rn-actions').scrollIntoView({block:'center', behavior:'instant'}); })()""")
    time.sleep(0.35)
    jb = jobs_state(cdp)
    saved = {"url": jb["url"], "search": jb["search"], "scrollY": jb["scrollY"], "expanded": jb["expanded"],
             "sort": jb["sortValue"], "checked": jb["checked"], "stored": jb["stored"]}
    save_scroll = cdp.evaluate("Math.round(window.scrollY)")
    # click the Texas reverse link
    navigated = cdp.evaluate("""(() => { const cards=Array.from(document.querySelectorAll('.rn-job'));
      const txt=el=>el?(el.innerText||el.textContent||'').trim():'';
      const c=cards.find(x=>txt(x.querySelector('.rn-job-title')).indexOf('Concurrent Review NICU')!==-1);
      const a=c?Array.from(c.querySelectorAll('.rn-next-links a')).find(x=>x.getAttribute('href')==='/states/texas/'):null;
      if(!a) return false; a.click(); return true; })()""")
    ok_policy = wait_path(cdp, "/states/texas/", 10)
    time.sleep(0.35)
    pstate = page_state(cdp)
    audit.check("J03a_job_to_policy_landed", navigated is True and ok_policy and pstate.get("path") == "/states/texas/"
                and "Texas" in (pstate.get("h1") or ""), {"navigated": navigated, "h1": pstate.get("h1"), "path": pstate.get("path")})
    scroll_y(cdp, 0)
    audit.snap(cdp, "jobs-landed-policy.png")

    cdp.evaluate("history.back()")
    ok_back = wait_path(cdp, "/jobs/remote-rn/", 10)
    jback = wait_until(lambda: (lambda s: s if s["cards"] == 2 and len(s["expanded"]) == 1 else None)(jobs_state(cdp)), 8)
    if jback is None:
        jback = jobs_state(cdp)
    delta = abs((jback.get("scrollY") or 0) - saved["scrollY"])
    restored_ok = (ok_back and jback.get("url") == saved["url"]
                   and jback.get("searchValue") == ""
                   and "license:accepted" in (jback.get("checked") or [])
                   and jback.get("sortValue") == "posted"
                   and len(jback.get("expanded") or []) == 1
                   and jback.get("expanded") == saved["expanded"]
                   and jback.get("viewportScrollY") is None)
    # scroll restore: allow small rounding but expect close to the saved position
    restored_ok = restored_ok and delta <= 120
    # make sure the expanded card detail is visible and has apply/policy link
    det = cdp.evaluate("""(() => { const d=document.querySelector('.rn-job [data-job-detail]:not([hidden])');
      if(!d) return JSON.stringify({ok:false});
      const a=Array.from(d.querySelectorAll('.rn-next-links a')).map(x=>x.getAttribute('href'));
      const r=d.getBoundingClientRect();
      return JSON.stringify({ok:true, links:a, top: Math.round(r.top), visible: r.top < window.innerHeight && r.bottom > 0}); })()""")
    det = json.loads(det)
    restored_ok = restored_ok and det.get("ok") is True and "/states/texas/" in (det.get("links") or [])
    audit.check("J03b_back_restores_view", restored_ok,
                {"saved": saved, "back": {k: jback.get(k) for k in ("url", "scrollY", "searchValue", "sortValue", "checked", "expanded", "stored")},
                 "delta_scroll": delta, "detail": det, "back_nav": ok_back})
    out["restore"] = {"saved": saved, "restored": {k: jback.get(k) for k in ("url", "scrollY", "sortValue", "checked", "expanded")}, "scroll_delta": delta, "detail": det}
    scroll_sel(cdp, ".rn-job [data-job-detail]:not([hidden]) .rn-next-links", "center")
    audit.snap(cdp, "jobs-return-restored.png")
    return out


def sample_policy_pages_suite(cdp: CDP, base_sample: str, base_off: str, audit: Audit) -> dict:
    cdp.set_viewport(VIEWPORTS["desktop"])
    out: dict = {}

    # --- NLC overview ---
    goto(cdp, base_sample, "/compacts/nlc/")
    s = page_state(cdp)
    band = (s["jobsContexts"].get("compact") or [{}])[0]
    audit.check("P01_nlc_compact_band", len(s["jobsContexts"].get("compact") or []) == 1
                and band.get("hrefs") and "/jobs/remote-rn/" in band["hrefs"]
                and "/method/#jobs-data" in band["hrefs"]
                and "Compare example RN job requirements" in " ".join(band.get("linkTexts") or [])
                and any("Employer job postings can add their own license" in t for t in [band.get("text", "")])
                and "Remote work does not mean a role accepts nurses from every state" in (band.get("text") or ""), band)
    pos = json.loads(cdp.evaluate("""(() => { const b=document.querySelector('#rn-job-requirements'), cta=document.querySelector('.cta-band');
      if(!b||!cta) return JSON.stringify({b:!!b,cta:!!cta});
      return JSON.stringify({bTop: Math.round(b.getBoundingClientRect().top+window.scrollY), ctaBottom: Math.round(cta.getBoundingClientRect().bottom+window.scrollY),
        afterCta: !!(cta.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)}); })()"""))
    audit.check("P01b_band_after_cta", pos.get("afterCta") is True and pos.get("bTop", 0) >= pos.get("ctaBottom", 0) - 2, pos)
    scroll_sel(cdp, "#rn-job-requirements", "center")
    audit.snap(cdp, "nlc-overview.png")
    out["nlc_overview"] = {"band": band, "position": pos}

    # other five compacts have no jobs entry
    others = {}
    for slug in ["imlc", "psypact", "counseling", "social-work", "pt-compact", "telemedicine"]:
        try:
            goto(cdp, base_sample, f"/compacts/{slug}/")
        except Exception as exc:  # noqa: BLE001
            others[slug] = {"goto_error": str(exc)}
            continue
        ps = page_state(cdp)
        others[slug] = {"contexts": list((ps.get("jobsContexts") or {}).keys()), "jobsLinks": ps.get("jobsLinks")}
    audit.check("P01c_other_compacts_no_entry", all(not v.get("contexts") and not v.get("jobsLinks") and not v.get("goto_error") for v in others.values()), others)
    out["other_compacts"] = others

    # --- NLC detail pages across four statuses ---
    detail_cases = [
        ("active", "texas", "Texas", "Texas is an active NLC state. That is a license rule, not an employer hiring decision.", ["not yet issuing"]),
        ("implementing", "massachusetts", "Massachusetts", "Massachusetts has enacted the NLC but is not yet issuing multistate licenses. That status is separate from any employer's hiring requirements.", ["is an active NLC state"]),
        ("pending", "michigan", "Michigan", "NLC legislation is pending in Michigan. Compact status is separate from any employer's hiring requirements.", ["is an active NLC state", "not yet issuing"]),
        ("inactive", "california", "California", "California is not an NLC state, so the compact pathway does not apply here. Employer postings may still add their own license, residency and schedule conditions.", ["is an active NLC state", "is not yet issuing"]),
    ]
    det_out = {}
    for kind, slug, name, lead, forbid in detail_cases:
        goto(cdp, base_sample, f"/compacts/nlc/{slug}/")
        ps = page_state(cdp)
        notes = ps["jobsContexts"].get("detail") or []
        note = notes[0] if notes else {}
        t = note.get("text") or ""
        pos = json.loads(cdp.evaluate("""(() => { const n=document.querySelector('.detail-context-jobs'), l=document.querySelector('.detail-layout');
          if(!n||!l) return JSON.stringify({n:!!n,l:!!l});
          return JSON.stringify({noteTop: Math.round(n.getBoundingClientRect().top+window.scrollY), layoutBottom: Math.round(l.getBoundingClientRect().bottom+window.scrollY),
            afterLayout: !!(l.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING)}); })()"""))
        ok = (len(notes) == 1 and note.get("tag") == "p" and lead in t
              and "Remote work does not mean a role accepts applicants from every state" in t
              and "/jobs/remote-rn/" in (note.get("hrefs") or [])
              and any("Compare example RN job requirements" in x for x in (note.get("linkTexts") or []))
              and "Checking employer requirements is separate from license status." in t
              and not any(f in t for f in forbid)
              and pos.get("afterLayout") is True and pos.get("noteTop", 0) >= pos.get("layoutBottom", 0) - 2)
        audit.check(f"P02_nlc_detail_{kind}", ok, {"note": note, "position": pos})
        det_out[kind] = {"slug": slug, "note": note, "position": pos}
        scroll_sel(cdp, ".detail-context-jobs", "center")
        fname = {"active": "nlc-state-active.png", "inactive": "nlc-state-inactive.png",
                 "implementing": "nlc-state-implementing.png", "pending": "nlc-state-pending.png"}[kind]
        audit.snap(cdp, fname)
    out["nlc_details"] = det_out

    # --- states index ---
    goto(cdp, base_sample, "/states/")
    ps = page_state(cdp)
    bands = ps["jobsContexts"].get("states-index") or []
    band = bands[0] if bands else {}
    pos = json.loads(cdp.evaluate("""(() => { const b=document.querySelector('[data-jobs-context="states-index"]'), t=document.querySelector('main table');
      if(!b||!t) return JSON.stringify({b:!!b,t:!!t});
      return JSON.stringify({bandTop: Math.round(b.getBoundingClientRect().top+window.scrollY), tableBottom: Math.round(t.getBoundingClientRect().bottom+window.scrollY),
        afterTable: !!(t.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING), links: b.querySelectorAll('a[href="/jobs/remote-rn/"]').length}); })()"""))
    audit.check("P03_states_index_band", len(bands) == 1 and band.get("hrefs") == ["/jobs/remote-rn/"]
                and "Nursing roles:" in (band.get("text") or "")
                and any("Compare example RN job requirements" in x for x in (band.get("linkTexts") or []))
                and "separate from compact status data" in (band.get("text") or "")
                and pos.get("afterTable") is True and pos.get("links") == 1, {"band": band, "position": pos})
    out["states_index"] = {"band": band, "position": pos}

    # --- state profile (desktop + mobile) ---
    goto(cdp, base_sample, "/states/texas/")
    ps = page_state(cdp)
    details = ps["jobsContexts"].get("state") or []
    det = details[0] if details else {}
    info = json.loads(cdp.evaluate("""(() => { const d=document.querySelector('details.state-jobs-details'), sum=d?d.querySelector('summary'):null, s=document.querySelector('.state-summary-grid');
      if(!d) return JSON.stringify({found:false});
      const before={open:d.open, top:Math.round(d.getBoundingClientRect().top+window.scrollY), sum:(sum?sum.textContent:'').trim(), afterSummary: !!(s && (s.compareDocumentPosition(d) & Node.DOCUMENT_POSITION_FOLLOWING))};
      d.open = true;
      before.openAfter = d.open;
      return JSON.stringify(Object.assign({found:true}, before)); })()"""))
    audit.check("P04_state_profile_details", len(details) == 1 and det.get("tag") == "details"
                and det.get("hrefs") == ["/jobs/remote-rn/"]
                and any("Compare example RN job requirements" in x for x in (det.get("linkTexts") or []))
                and "Remote RN roles and Texas compact status" in (det.get("text") or "")
                and "Employer postings may add their own conditions" in (det.get("text") or "")
                and info.get("found") is True and info.get("open") is False and info.get("afterSummary") is True, {"detail": det, "dom": info})
    scroll_sel(cdp, "details.state-jobs-details", "center")
    audit.snap(cdp, "state-profile.png")
    cdp.set_viewport(VIEWPORTS["mobile"])
    goto(cdp, base_sample, "/states/texas/")
    cdp.evaluate("document.querySelector('details.state-jobs-details').open = true")
    scroll_sel(cdp, "details.state-jobs-details", "center")
    audit.snap(cdp, "mobile-state-profile.png")
    cdp.set_viewport(VIEWPORTS["desktop"])
    out["state_profile"] = {"detail": det, "dom": info}

    # --- California RN guide ---
    goto(cdp, base_sample, "/guides/california-rn-endorsement/")
    ps = page_state(cdp)
    guides = ps["jobsContexts"].get("guide") or []
    band = guides[0] if guides else {}
    ginfo = json.loads(cdp.evaluate("""(() => { const b=document.querySelector('#after-california-license'), sc=document.querySelector('#scope'), cta=document.querySelector('.cta-band');
      if(!b||!sc) return JSON.stringify({b:!!b, sc:!!sc, cta:!!cta});
      const y=el=>Math.round(el.getBoundingClientRect().top+window.scrollY);
      return JSON.stringify({afterScope: !!(sc.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING),
        beforeCta: cta ? !!(b.compareDocumentPosition(cta) & Node.DOCUMENT_POSITION_FOLLOWING) : null,
        bTop:y(b), scBottom: Math.round(sc.getBoundingClientRect().bottom+window.scrollY), ctaTop: cta?y(cta):null,
        hrefs: Array.from(b.querySelectorAll('a')).map(a=>a.getAttribute('href')),
        text: (b.innerText||'').replace(/\\s+/g,' ').trim().slice(0,900),
        price39: /\\$39/.test(document.querySelector('main').innerText||''),
        price19: /\\$19(?!\\d)/.test(document.querySelector('main').innerText||'')}); })()"""))
    audit.check("P05_california_guide_section", len(guides) == 1
                and all(h in (ginfo.get("hrefs") or []) for h in ["/compacts/nlc/", "/compacts/nlc/california/", "/tools/checker/?compact=nlc", "/jobs/remote-rn/"])
                and "After the California RN license: compact rules" in (ginfo.get("text") or "")
                and "Comparing remote RN roles?" in (ginfo.get("text") or "")
                and "$39 Playbook covers license steps, not employer hiring decisions." in (ginfo.get("text") or "")
                and ginfo.get("afterScope") is True and ginfo.get("beforeCta") is not False
                and ginfo.get("price39") is True and ginfo.get("price19") is False
                and (ginfo.get("scBottom", 1e9) <= ginfo.get("bTop", -1) + 40), {"band": band, "dom": {k: ginfo.get(k) for k in ("afterScope", "beforeCta", "hrefs", "price39", "price19", "bTop", "scBottom", "ctaTop")}})
    scroll_sel(cdp, "#after-california-license", "center")
    audit.snap(cdp, "california-rn-guide.png")
    out["california_guide"] = {"band": band, "dom": {k: ginfo.get(k) for k in ("afterScope", "beforeCta", "hrefs", "price39", "price19")}}

    # --- method ---
    goto(cdp, base_sample, "/method/")
    ps = page_state(cdp)
    ms = ps["jobsContexts"].get("method") or []
    band = ms[0] if ms else {}
    minfo = json.loads(cdp.evaluate("""(() => { const s=document.querySelector('#jobs-data'); if(!s) return JSON.stringify({found:false});
      const lis=Array.from(s.querySelectorAll('li')).map(li=>(li.innerText||'').replace(/\\s+/g,' ').trim());
      return JSON.stringify({found:true, liCount: lis.length, li: lis, text:(s.innerText||'').replace(/\\s+/g,' ').trim().slice(0,1600)}); })()"""))
    audit.check("P06_method_jobs_data", len(ms) == 1 and minfo.get("found") is True and minfo.get("liCount", 0) >= 8
                and "Remote RN job listings are a separate data type" in (ps.get("text") or "")
                and "Policy counts, the changes feed and the open dataset cover state-compact policy records only" in (ps.get("text") or "")
                and "Employment listings are not counted as policy records and are not mixed into the dataset" in (ps.get("text") or "")
                and "/jobs/remote-rn/" in (band.get("hrefs") or []), {"band": band, "liCount": minfo.get("liCount"), "li": minfo.get("li")})
    scroll_sel(cdp, "#jobs-data", "start")
    audit.snap(cdp, "method.png")
    out["method"] = {"band": band, "li": minfo.get("li")}

    # --- dataset ---
    goto(cdp, base_sample, "/dataset/")
    ps = page_state(cdp)
    ds_txt = ps.get("text") or ""
    audit.check("P07_dataset_separation", "The open dataset covers state-compact policy records and verified state board records only." in ds_txt
                and "separate type of employment research" in ds_txt
                and "not included in the CC BY 4.0 state-compact compilation" in ds_txt
                and ps.get("jobPostingLd") is False, {"hasNote": "The open dataset covers" in ds_txt, "ld": ps.get("ldTypes")})

    # --- terms ---
    goto(cdp, base_sample, "/terms/")
    ts = ev_json(cdp, TERMS_JS)
    audit.check("P08_terms_privacy_consistency", ts.get("hasJobsUseHeading") and ts.get("hasPrivacyHeading")
                and ts.get("hasSessionKey") and ts.get("hasApiPath") and ts.get("hasSampleNote")
                and ts.get("hasCloudflare") and not ts.get("hasNoDataClaim"), ts)
    out["terms"] = ts

    # --- pricing ---
    goto(cdp, base_sample, "/pricing/")
    ps = page_state(cdp)
    ptxt = ps.get("text") or ""
    audit.check("P09_pricing_39_not_19", "$39" in ptxt and not __import__("re").search(r"\$19(?!\d)", ptxt)
                and ps.get("jobPostingLd") is False, {"has39": "$39" in ptxt, "has19": bool(__import__("re").search(r"\$19(?!\d)", ptxt))})
    scroll_y(cdp, 0)
    audit.snap(cdp, "pricing.png")

    # --- off mode: policy pages have no jobs context or links ---
    goto(cdp, base_off, "/compacts/nlc/")
    o = page_state(cdp)
    audit.check("P10_off_compact_no_context", len(o.get("jobsLinks") or []) == 0 and not o.get("jobsContexts"), {"contexts": list((o.get("jobsContexts") or {}).keys()), "links": o.get("jobsLinks")})
    goto(cdp, base_off, "/states/texas/")
    o2 = page_state(cdp)
    audit.check("P10b_off_state_no_details", len(o2.get("jobsLinks") or []) == 0 and not o2.get("jobsContexts"), {"contexts": list((o2.get("jobsContexts") or {}).keys()), "links": o2.get("jobsLinks")})
    goto(cdp, base_off, "/guides/california-rn-endorsement/")
    o3 = page_state(cdp)
    audit.check("P10c_off_guide_no_context", "guide" not in (o3.get("jobsContexts") or {}) and len(o3.get("jobsLinks") or []) == 0, {"contexts": list((o3.get("jobsContexts") or {}).keys())})
    goto(cdp, base_off, "/method/")
    o4 = page_state(cdp)
    audit.check("P10d_off_method_no_context", "method" not in (o4.get("jobsContexts") or {}) and len(o4.get("jobsLinks") or []) == 0, {"contexts": list((o4.get("jobsContexts") or {}).keys())})
    return out


def mode_consistency_suite(cdp: CDP, bases: dict, audit: Audit) -> dict:
    cdp.set_viewport(VIEWPORTS["desktop"])
    out = {}
    for mode, key in (("off", "off"), ("sample", "sample"), ("live", "live")):
        base = bases[key]
        goto(cdp, base, "/compacts/nlc/")
        c = page_state(cdp)
        compact_band = (c["jobsContexts"].get("compact") or [{}])[0]
        goto(cdp, base, "/")
        h = page_state(cdp)
        home_ex = h.get("homeExamples") or {}
        goto(cdp, base, "/states/texas/")
        st = page_state(cdp)
        detail = (st["jobsContexts"].get("state") or [{}])[0]
        out[mode] = {
            "compact_band": bool(compact_band.get("text")),
            "compact_link": compact_band.get("linkTexts"),
            "home_examples": home_ex,
            "state_details": bool(detail.get("text")),
            "state_link": detail.get("linkTexts"),
            "pages_all_jobs_links": {"compact": c.get("allJobsLinks"), "home": h.get("allJobsLinks"), "state": st.get("allJobsLinks")},
        }
    ok = True
    # off: no entry anywhere, no jobs links on these pages
    for k in ("compact", "home", "state"):
        ok = ok and not (out["off"].get("pages_all_jobs_links", {}).get(k) or [])
    ok = ok and out["off"]["compact_band"] is False and out["off"]["state_details"] is False
    ok = ok and (out["off"].get("home_examples") or {}).get("exists") is False
    # sample / live: entries present, labels mode-specific
    for mode in ("sample", "live"):
        ok = ok and out[mode]["compact_band"] is True and out[mode]["state_details"] is True
        he = out[mode].get("home_examples") or {}
        ok = ok and he.get("exists") is True and he.get("mode") == mode and bool(he.get("links"))
        ok = ok and bool(out[mode].get("pages_all_jobs_links", {}).get("home"))
    ok = ok and any("Compare example RN job requirements" in x for x in (out["sample"].get("compact_link") or []))
    ok = ok and any("Compare remote RN job requirements" in x for x in (out["live"].get("compact_link") or []))
    ok = ok and any("Compare example RN job requirements" in x for x in (out["sample"].get("state_link") or []))
    ok = ok and any("Compare remote RN job requirements" in x for x in (out["live"].get("state_link") or []))
    ok = ok and "example" in (out["sample"]["home_examples"].get("text") or "").lower()
    ok = ok and "example" not in (out["live"]["home_examples"].get("text") or "").lower()
    audit.check("MODE_three_mode_consistency", ok, out)

    # live jobs page loads 38 real verified roles
    goto(cdp, bases["live"], "/jobs/remote-rn/")
    lj = wait_until(lambda: (lambda s: s if s["cards"] == 38 else None)(jobs_state(cdp)), 12)
    if lj is None:
        lj = jobs_state(cdp)
    audit.check("MODE_live_jobs_38", lj.get("cards") == 38 and lj.get("mode") == "live"
                and lj.get("stateHidden") is True and bool(lj.get("externalLinks")), {k: lj.get(k) for k in ("cards", "mode", "stateHidden", "countText", "externalLinks")})
    out["live_jobs"] = {k: lj.get(k) for k in ("cards", "mode", "countText", "summaryText", "stateHidden", "externalLinks")}
    # live contract-level: no session search leaks into external hrefs
    leaks = cdp.evaluate("Array.from(document.querySelectorAll('a[data-external]')).every(a => !/[?&](q|license|sort|residence)=/.test(a.getAttribute('href')||''))")
    audit.check("MODE_external_links_no_filter_leak", leaks is True, None)
    return out


def live_jobs_failure_and_expiry_suite(cdp: CDP, bases: dict, audit: Audit) -> dict:
    cdp.set_viewport(VIEWPORTS["desktop"])
    out = {}

    # API error -> unavailable state, no cards / external apply links
    goto(cdp, bases["error"], "/jobs/remote-rn/")
    err = wait_until(lambda: (lambda s: s if (s["stateHidden"] is False and s["cards"] == 0 and s["stateTitle"]) else None)(jobs_state(cdp)), 12)
    if err is None:
        err = jobs_state(cdp)
    audit.check("J04_live_feed_error_state", err.get("stateHidden") is False and err.get("cards") == 0
                and err.get("stateKind") in ("unavailable", "http", "network", "error")
                and bool(err.get("stateTitle")) and not err.get("externalLinks")
                and not err.get("bodyHasApply") and err.get("detailsCount") == 0, err)
    scroll_sel(cdp, "[data-jobs-state]", "center")
    audit.snap(cdp, "jobs-unavailable.png")
    out["error_state"] = {k: err.get(k) for k in ("stateKind", "stateTitle", "stateBody", "cards", "stateHidden")}

    # expiry fixture: live roles removed automatically, no stale detail/apply link can be restored
    goto(cdp, bases["expiry"], "/jobs/remote-rn/")
    first = wait_until(lambda: (lambda s: s if s["cards"] >= 1 else None)(jobs_state(cdp)), 8)
    if first is None:
        first = jobs_state(cdp)
    first_title = (first.get("titles") or [""])[0]
    cdp.evaluate("document.querySelector('.rn-job-toggle').click()")
    time.sleep(0.3)
    opened = card_read(cdp, first_title[:30])
    # capture a screenshot of the expired/empty state once TTL passes
    t0 = time.time()
    removed = wait_until(lambda: (lambda s: s if s["cards"] == 0 and s["stateKind"] == "empty" else None)(jobs_state(cdp)), 25, 0.25)
    elapsed = round(time.time() - t0, 2)
    after = jobs_state(cdp)
    audit.check("J05_expiry_removes_jobs_and_actions", opened.get("expanded") is True and bool(opened.get("external"))
                and removed is not None and after.get("cards") == 0 and after.get("stateHidden") is False
                and "No recently verified openings." in (after.get("stateTitle") or "")
                and not after.get("externalLinks") and after.get("detailsCount") == 0
                and not after.get("bodyHasApply"), {"firstTitle": first_title, "opened_external": opened.get("external"),
                                                    "elapsed_s": elapsed, "after": {k: after.get(k) for k in ("cards", "stateTitle", "stateKind", "externalLinks", "detailsCount")}})
    scroll_sel(cdp, "[data-jobs-state]", "center")
    audit.snap(cdp, "jobs-expired-removed.png")

    # seed a stale stored view pointing at the expired card's detail id and reload
    stale_id = opened.get("detailId")
    cdp.evaluate("((id) => { try { sessionStorage.setItem('compact-rn-jobs-view', JSON.stringify({search:'', scrollY:300, at:Date.now(), expanded:[id]})); } catch(e){} })(%s)" % json.dumps(stale_id))
    reload_page(cdp)
    stale = wait_until(lambda: (lambda s: s if (s["cards"] == 0 and s["stateKind"] == "empty" and s["stateHidden"] is False) else None)(jobs_state(cdp)), 10)
    if stale is None:
        stale = jobs_state(cdp)
    audit.check("J06_stale_expired_view_not_restored",
                stale.get("cards") == 0 and stale.get("detailsCount") == 0 and stale.get("expanded") == []
                and not stale.get("externalLinks") and not stale.get("bodyHasApply")
                and not stale.get("bodyHasExampleTitle")
                and "No recently verified openings." in (stale.get("stateTitle") or ""),
                {k: stale.get(k) for k in ("cards", "detailsCount", "expanded", "externalLinks", "stateTitle", "bodyHasApply", "stored")})
    out["expiry"] = {"first_title": first_title, "elapsed_s": elapsed, "after": {k: after.get(k) for k in ("cards", "stateTitle", "stateKind")},
                     "stale": {k: stale.get(k) for k in ("cards", "detailsCount", "expanded", "stateTitle")}}
    return out


def overflow_matrix_suite(cdp: CDP, base_sample: str, audit: Audit) -> dict:
    matrix: dict = {}
    for vp_name, vp in VIEWPORTS.items():
        cdp.set_viewport(vp)
        matrix[vp_name] = {}
        for path in OVERFLOW_PAGES:
            goto(cdp, base_sample, path)
            if path.startswith("/jobs/"):
                wait_until(lambda: jobs_state(cdp).get("cards") == 3, 6)
            elif path.startswith("/tools/checker"):
                wait_checker(cdp, lambda s: s["resultType"] == "yes" and s["jobsContextAttr"] == "sample", 4)
            time.sleep(0.1)
            ov = json.loads(cdp.evaluate(OVERFLOW_JS))
            matrix[vp_name][path] = {"overflow": bool(ov.get("overflow")), "inner_width": ov.get("inner_width"),
                                     "doc_scroll_width": ov.get("doc_scroll_width"), "offenders": ov.get("offenders")}
    bad = []
    for vp, pages in matrix.items():
        for path, v in pages.items():
            if v["overflow"] or v["doc_scroll_width"] > v["inner_width"] + 1:
                bad.append({"viewport": vp, "path": path, "info": v})
    audit.check("VIEW_overflow_matrix_zero", len(bad) == 0, {"offenders": bad[:6], "cells": sum(len(p) for p in matrix.values())})
    cdp.set_viewport(VIEWPORTS["desktop"])
    return matrix


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    PREVIEW.mkdir(parents=True, exist_ok=True)
    FIXTURES.mkdir(parents=True, exist_ok=True)
    audit = Audit()
    metrics: dict = {"generated_at": now_iso(), "cdp_port": CDP_PORT}
    started = time.time()

    print("[build] off / sample / live ...")
    fresh_build(PREVIEW / "off", mode="off")
    fresh_build(PREVIEW / "sample", mode="sample", data_dir=DATA_DIR)
    fresh_build(PREVIEW / "live", mode="live", data_dir=DATA_DIR)

    servers: dict = {}

    def add(key: str, dist: Path, data_dir: Path | None = None, default_mode: str = "normal"):
        srv, th, base = start_srv(dist, data_dir=data_dir, default_mode=default_mode)
        servers[key] = (srv, base)
        return base

    bases = {
        "off": add("off", PREVIEW / "off"),
        "sample": add("sample", PREVIEW / "sample", DATA_DIR),
        "live": add("live", PREVIEW / "live", DATA_DIR),
        "error": add("error", PREVIEW / "live", DATA_DIR, default_mode="error"),
    }
    timeout_srv, timeout_th, timeout_base, timeout_state = start_delayed_server(PREVIEW / "live", DATA_DIR, 12.0, 1)
    servers["timeout"] = (timeout_srv, timeout_base)
    delayed_srv, delayed_th, delayed_base, delayed_state = start_delayed_server(PREVIEW / "live", DATA_DIR, 4.0, 1)
    servers["delayed"] = (delayed_srv, delayed_base)
    bases["timeout"] = timeout_base
    bases["delayed"] = delayed_base
    audit.bases = {k: v for k, v in bases.items()}
    print("[servers]", json.dumps(audit.bases))

    try:
        with ChromeSession(CDP_PORT):
            cdp = CDP(CDP_PORT)
            cdp.call("Network.enable")
            try:
                cdp.call("Page.bringToFront")
            except Exception:
                pass

            print("[browser] sample checker ...")
            sample_checker_suite(cdp, bases["sample"], audit)
            print("[browser] off checker ...")
            off_checker_suite(cdp, bases["off"], audit)
            print("[browser] live checker error/timeout ...")
            live_checker_suite(cdp, bases, audit)
            print("[browser] sample jobs ...")
            audit.jobs_sample = sample_jobs_suite(cdp, bases["sample"], audit)
            print("[browser] policy pages ...")
            audit.policy_pages = sample_policy_pages_suite(cdp, bases["sample"], bases["off"], audit)
            print("[browser] mode consistency ...")
            audit.mode_consistency = mode_consistency_suite(cdp, bases, audit)
            print("[browser] live failure / expiry ...")
            # Build the expiry fixture immediately before use: its 48h TTL is based on real time.
            expiry_data = make_expiry_data(seconds_to_expiry=16)
            exp_srv, _exp_th, exp_base = start_srv(PREVIEW / "live", data_dir=expiry_data)
            servers["expiry"] = (exp_srv, exp_base)
            bases["expiry"] = exp_base
            audit.bases = {k: v for k, v in bases.items()}
            audit.live_failure = live_jobs_failure_and_expiry_suite(cdp, bases, audit)
            print("[browser] overflow matrix ...")
            metrics["overflow_matrix"] = overflow_matrix_suite(cdp, bases["sample"], audit)
            print("[browser] done")
    finally:
        for key, (srv, _base) in servers.items():
            stop_srv(srv)

    failed = [c["id"] for c in audit.checks if not c["ok"]]
    result = {
        "generated_at": now_iso(),
        "duration_s": round(time.time() - started, 1),
        "cdp_port": CDP_PORT,
        "bases": audit.bases,
        "fixtures": {
            "expiry": "copy of data/jobs with verified last_verified_at moved so the 48h TTL expires ~14s after fixture creation",
            "timeout": "local handler sleeps 12s on the first /api/jobs/remote-rn request; production timeout is 10s",
            "delayed": "local handler sleeps 4s on the first /api/jobs/remote-rn request then answers normally (stale response after reset)",
            "error": "local same-origin API returns 503 status=unavailable",
        },
        "checks": audit.checks,
        "passed": sum(1 for c in audit.checks if c["ok"]),
        "failed": failed,
        "screenshots": audit.screenshots,
        "sample_checker_verdicts": getattr(audit, "sample_checker_verdicts", {}),
        "jobs_sample": getattr(audit, "jobs_sample", {}),
        "policy_pages": getattr(audit, "policy_pages", {}),
        "mode_consistency": getattr(audit, "mode_consistency", {}),
        "live_failure": getattr(audit, "live_failure", {}),
    }
    AUDIT_OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    METRICS_OUT.write_text(json.dumps({"generated_at": result["generated_at"], "viewports": VIEWPORTS,
                                       "overflow_matrix": metrics.get("overflow_matrix", {}),
                                       "screenshots": audit.screenshots}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[done] checks={len(audit.checks)} passed={result['passed']} failed={len(failed)} duration={result['duration_s']}s")
    if failed:
        print("[failed]", ", ".join(failed))
        return 1
    print("[ok] screenshots:", len(audit.screenshots))
    return 0


if __name__ == "__main__":
    sys.exit(main())
