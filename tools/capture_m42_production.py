#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M4-Production real-browser verification + screenshots against https://compactindex.com.

Derived from tools/capture_m41.py (preview capture). Uses headless Chrome over CDP
against the live production domain after the stage-one sample release.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from capture_screenshots import CDP, ChromeSession  # noqa: E402

BASE = os.environ.get("COMPACT_M42_BASE", "https://compactindex.com")
SHOTS = ROOT / "docs" / "M4-Production" / "screenshots"
EVID = ROOT / ".tmp" / "m42" / "production-browser.json"
CDP_PORT = int(os.environ.get("COMPACT_M42_CDP_PORT", "9381"))
APPROVED = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"

VIEWPORTS = {
    "desktop": {"width": 1440, "height": 900, "device_scale_factor": 1, "mobile": False},
    "laptop": {"width": 1280, "height": 720, "device_scale_factor": 1, "mobile": False},
    "mobile": {"width": 390, "height": 844, "device_scale_factor": 2, "mobile": True},
    "mobile-small": {"width": 360, "height": 800, "device_scale_factor": 2, "mobile": True},
}

CORE_PAGES = [
    ("home", "/"),
    ("compacts", "/compacts/"),
    ("compacts-nlc", "/compacts/nlc/"),
    ("compacts-nlc-california", "/compacts/nlc/california/"),
    ("compacts-counseling-california", "/compacts/counseling/california/"),
    ("states", "/states/"),
    ("states-california", "/states/california/"),
    ("states-texas", "/states/texas/"),
    ("checker", "/tools/checker/"),
    ("jobs", "/jobs/remote-rn/"),
    ("pricing", "/pricing/"),
    ("method", "/method/"),
    ("guide-ca-rn", "/guides/california-rn-endorsement/"),
    ("terms", "/terms/"),
    ("dataset", "/dataset/"),
    ("changes", "/changes/"),
    ("brandpack", "/brandpack/"),
]

INIT_SCRIPT = r"""
window.__m42errors = [];
window.addEventListener('error', function (e) {
  window.__m42errors.push('error: ' + (e.message || e.type) + ' @ ' + (e.filename || '') + ':' + (e.lineno || ''));
}, true);
window.addEventListener('unhandledrejection', function (e) {
  window.__m42errors.push('unhandledrejection: ' + String(e.reason));
});
(function () {
  var oe = console.error;
  console.error = function () {
    var args = Array.prototype.slice.call(arguments).map(function (a) {
      try { return typeof a === 'string' ? a : JSON.stringify(a); } catch (_) { return String(a); }
    });
    window.__m42errors.push('console.error: ' + args.join(' '));
    return oe.apply(console, arguments);
  };
})();
"""

PAGE_INFO_JS = r"""(() => {
  const res = performance.getEntriesByType('resource').map(r => ({n: r.name, s: r.responseStatus || 0, t: r.transferSize || 0, init: r.initiatorType || ''}));
  const same = res.filter(r => r.n.startsWith(location.origin));
  const failed = same.filter(r => r.s >= 400 || (r.s === 0 && r.t === 0));
  const links = Array.from(document.querySelectorAll('link[rel="stylesheet"]')).map(l => l.getAttribute('href'));
  const scripts = Array.from(document.querySelectorAll('script[src]')).map(s => s.getAttribute('src'));
  const cs = document.body ? getComputedStyle(document.body) : {fontFamily: '', backgroundColor: '', color: ''};
  const h1s = Array.from(document.querySelectorAll('h1')).map(h => (h.innerText || '').trim());
  return JSON.stringify({
    url: location.href, title: document.title, h1: h1s, h1Count: h1s.length,
    stylesheets: links, sheetsLoaded: document.styleSheets.length, bodyFont: cs.fontFamily, bodyBg: cs.backgroundColor, bodyColor: cs.color,
    scripts: scripts, resources: res.length, sameOriginResources: same.length, failedResources: failed,
    errors: window.__m42errors || [],
    overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
    innerWidth: window.innerWidth, scrollWidth: document.documentElement.scrollWidth,
    docHeight: document.documentElement.scrollHeight,
    htmlClass: document.documentElement.className
  });
})()"""

SUBMIT_JS = r"""
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const form = document.querySelector('[data-checker]');
  if (!form) return {error: 'no-checker'};
  const set = (sel, v) => { const el = form.querySelector(sel); el.value = v; el.dispatchEvent(new Event('change', {bubbles: true})); };
  set('[data-checker-compact]', __COMPACT__); set('[data-checker-home]', __HOME__); set('[data-checker-target]', __TARGET__);
  form.querySelector('button[type="submit"]').click();
  const box = form.querySelector('[data-checker-result]');
  for (let i = 0; i < 120; i++) {
    await sleep(50);
    if (!box.hidden && box.getAttribute('data-result-type') !== 'idle' && (box.innerText || '').trim()) break;
  }
  await sleep(450);
  const jobs = box.querySelectorAll('.result-jobs');
  const jl = jobs.length ? jobs[0] : null;
  const anchors = Array.from(box.querySelectorAll('a')).map(a => ({href: a.getAttribute('href'), text: (a.innerText || '').replace(/\s+/g, ' ').trim()}));
  return JSON.stringify({
    type: box.getAttribute('data-result-type'), hidden: box.hidden,
    verdict: ((box.querySelector('.result-verdict') || {}).innerText || '').replace(/\s+/g, ' ').trim(),
    jobsCount: jobs.length,
    jobsText: jl ? (jl.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 400) : '',
    anchors: anchors.filter(a => a.href && (a.href.includes('/jobs/remote-rn/') || a.href.startsWith('http'))).slice(0, 10),
    allText: (box.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 500),
    search: location.search
  });
})()
"""


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict] = []
        self.shots: list[dict] = []

    def check(self, cid: str, ok: bool, detail=None, severity: str = "P0") -> None:
        self.checks.append({"id": cid, "ok": bool(ok), "detail": detail, "severity": severity})
        if not ok:
            print("FAIL", cid, json.dumps(detail, ensure_ascii=False)[:300])

    def shot(self, cdp: CDP, name: str, full: bool = False) -> None:
        if full:
            metrics = cdp.call("Page.getLayoutMetrics")
            css = metrics.get("cssContentSize") or metrics["contentSize"]
            params = {"format": "jpeg", "quality": 72, "fromSurface": True, "captureBeyondViewport": True,
                      "clip": {"x": 0, "y": 0, "width": int(round(css["width"])), "height": int(round(css["height"])), "scale": 1}}
        else:
            params = {"format": "jpeg", "quality": 74, "fromSurface": True}
        data = cdp.call("Page.captureScreenshot", params)
        path = SHOTS / name
        path.write_bytes(base64.b64decode(data["data"]))
        self.shots.append({"name": name, "bytes": path.stat().st_size, "full": full})


def goto(cdp: CDP, path: str, settle: float = 0.55, expect: str | None = None) -> dict:
    cdp.call("Page.navigate", {"url": BASE + path})
    target = expect or path.split("?")[0]
    deadline = time.time() + 30
    while time.time() < deadline:
        time.sleep(0.15)
        try:
            state = cdp.evaluate("JSON.stringify({r:document.readyState, p:location.pathname})")
            if not state:
                continue
            info = json.loads(state)
            p = info.get("p", "")
            if info.get("r") == "complete" and ((target == "/" and p == "/") or p == target):
                break
        except Exception:
            continue
    time.sleep(settle)
    info = json.loads(cdp.evaluate(PAGE_INFO_JS))
    return info


def submit(cdp: CDP, compact: str, home: str, target: str) -> dict:
    js = (SUBMIT_JS.replace("__COMPACT__", json.dumps(compact)).replace("__HOME__", json.dumps(home))
          .replace("__TARGET__", json.dumps(target)))
    try:
        return json.loads(cdp.evaluate(js, await_promise=True))
    except Exception as exc:
        return {"error": str(exc)}


def wait_jobs_js(cdp: CDP, timeout: float = 8.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        try:
            s = cdp.evaluate("""JSON.stringify({
              cards: document.querySelectorAll('[data-jobs-list] .rn-job').length,
              toggles: document.querySelectorAll('[data-job-toggle]').length,
              count: (document.querySelector('[data-jobs-count]')||{}).innerText||'',
              summary: (document.querySelector('[data-jobs-summary]')||{}).innerText||'',
              state: (document.querySelector('[data-jobs-state]')||{}).dataset ? document.querySelector('[data-jobs-state]').dataset.state : '',
              errors: window.__m42errors||[]
            })""")
            last = json.loads(s)
            if last.get("cards", 0) > 0 and last.get("toggles", 0) > 0:
                return last
        except Exception:
            pass
        time.sleep(0.25)
    return last


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    EVID.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    audit = Audit()
    data: dict = {"base": BASE, "pages": {}, "interactions": {}, "nojs": {}, "viewports": {}}

    with ChromeSession(CDP_PORT):
        cdp = CDP(CDP_PORT)
        cdp.call("Network.enable")
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": INIT_SCRIPT})

        # ---------- 1. core pages at desktop ----------
        cdp.set_viewport(VIEWPORTS["desktop"])
        for name, path in CORE_PAGES:
            info = goto(cdp, path, settle=0.7 if name in ("home", "jobs", "checker") else 0.45)
            data["pages"][name] = info
            ok = (info["h1Count"] == 1 and info["sheetsLoaded"] >= 1 and not info["failedResources"]
                  and not info["errors"] and not info["overflow"])
            audit.check(f"B_PAGE_{name}", ok, {k: info[k] for k in ("url", "h1", "sheetsLoaded", "failedResources", "errors", "overflow")})

        # ---------- 2. asset status explicitly (HTTP) ----------
        import subprocess
        assets = ["/assets/site.css", "/assets/checker.js", "/assets/nav.js", "/assets/remote-rn.js",
                  "/assets/jobs-validity.js", "/assets/home-jobs.js", "/assets/favicon.svg", "/assets/og-default.png",
                  "/assets/data/checker.json", "/assets/data/compacts.json", "/_headers"]
        import tempfile
        asset_res = {}
        for a in assets:
            fd, tmpname = tempfile.mkstemp(prefix="m41asset-", suffix=".bin")
            os.close(fd)
            try:
                proc = subprocess.run(["curl", "-sS", "-o", tmpname, "-D", "-", "-w", "\\nSTATUS:%{http_code}|%{content_type}|%{size_download}", "--max-time", "30", BASE + a],
                                      capture_output=True, text=True, timeout=40)
                actual = Path(tmpname).stat().st_size
            finally:
                try:
                    os.unlink(tmpname)
                except OSError:
                    pass
            lines = proc.stdout.splitlines()
            meta = next((l for l in reversed(lines) if l.startswith("STATUS:")), "STATUS:0||0").split(":")[1].split("|")
            hdrs = {l.split(":", 1)[0].strip().lower(): l.split(":", 1)[1].strip() for l in lines if ":" in l and not l.startswith("STATUS:")}
            asset_res[a] = {"status": int(meta[0] or 0), "content_type": meta[1], "bytes": actual,
                            "x_preview": hdrs.get("x-preview-environment", ""), "x_robots": hdrs.get("x-robots-tag", "")}
        data["assets"] = asset_res
        public_assets = {k: v for k, v in asset_res.items() if k != "/_headers"}
        audit.check("B_ASSETS_ALL_200", all(v["status"] == 200 and v["bytes"] > 0 for v in public_assets.values())
                    and asset_res["/_headers"]["status"] == 404, asset_res)

        # ---------- 3. 404 ----------
        r404 = goto(cdp, "/m42-browser-404-check/", settle=0.4)
        text404 = cdp.evaluate("(document.body.innerText||'').replace(/\\s+/g,' ').slice(0,400)")
        data["pages"]["404"] = {"info": r404, "text": text404}
        audit.check("B_PAGE_404", ("404" in text404 or "not found" in text404.lower()) and not r404["errors"], {"text": text404[:160], "errors": r404["errors"]})

        # ---------- 4. checker interactions (desktop) ----------
        goto(cdp, "/tools/checker/", settle=0.6)
        # wait for checker ready
        deadline = time.time() + 8
        while time.time() < deadline:
            if cdp.evaluate("document.documentElement.getAttribute('data-checker-ready')") in ("1", "error"):
                break
            time.sleep(0.15)
        r_nurse = submit(cdp, "nlc", "TX", "FL")
        r_ca = submit(cdp, "nlc", "CA", "TX")
        r_psy = submit(cdp, "psypact", "TX", "CA")
        data["interactions"]["checker"] = {"nurse_tx_fl": r_nurse, "ca_tx": r_ca, "non_nursing_psypact": r_psy}
        audit.check("B_CHECKER_nurse_yes", r_nurse.get("type") == "yes" and r_nurse.get("jobsCount", 0) == 1
                    and any(a["href"] == "/jobs/remote-rn/" for a in r_nurse.get("anchors", []))
                    and "historical research examples" in r_nurse.get("jobsText", "").lower(),
                    {k: r_nurse.get(k) for k in ("type", "jobsCount", "jobsText", "anchors", "search")})
        audit.check("B_CHECKER_ca_cross_state", r_ca.get("type") in ("yes", "no", "not-yet") and bool(r_ca.get("verdict"))
                    and r_ca.get("jobsCount", 0) == 1, {k: r_ca.get(k) for k in ("type", "verdict", "jobsCount", "jobsText")})
        audit.check("B_CHECKER_non_nursing", r_psy.get("type") in ("yes", "no", "not-yet") and bool(r_psy.get("verdict")),
                    {k: r_psy.get(k) for k in ("type", "verdict", "allText")})
        # reset clears
        cdp.evaluate("document.querySelector('[data-checker-reset]') && document.querySelector('[data-checker-reset]').click()")
        time.sleep(0.4)
        reset_state = json.loads(cdp.evaluate("""JSON.stringify({hidden: document.querySelector('[data-checker-result]').hidden, type: document.querySelector('[data-checker-result]').getAttribute('data-result-type'), jobs: document.querySelectorAll('.result-jobs').length})"""))
        data["interactions"]["checker"]["reset"] = reset_state
        audit.check("B_CHECKER_reset", reset_state["hidden"] is True or reset_state["jobs"] == 0, reset_state)

        # ---------- 5. jobs interactions (desktop) ----------
        goto(cdp, "/jobs/remote-rn/", settle=0.6)
        js0 = wait_jobs_js(cdp)
        data["interactions"]["jobs_initial"] = js0
        audit.check("B_JOBS_render", js0.get("cards") == 3 and js0.get("toggles") == 3, js0)
        ext_links = json.loads(cdp.evaluate("""JSON.stringify(Array.from(document.querySelectorAll('[data-jobs-list] a[href]')).map(a=>a.getAttribute('href')).filter(h=>h.startsWith('http')||h.startsWith('//')))"""))
        data["interactions"]["jobs_list_external_links"] = ext_links
        list_text = cdp.evaluate("(document.querySelector('[data-jobs-list]')||{}).innerText||''")
        audit.check("B_JOBS_no_application_links", ext_links == [] and "Open application" not in list_text and "Apply now" not in list_text, {"external": ext_links, "apply_words": "Apply now" in list_text})
        html_meta = json.loads(cdp.evaluate("""JSON.stringify({robotsMeta: (document.querySelector('meta[name=robots]')||{}).content||'', summary: (document.querySelector('[data-jobs-summary]')||{}).innerText||'', firstCard: (document.querySelector('.rn-job')||{}).innerText||''})"""))
        data["interactions"]["jobs_copy"] = html_meta
        audit.check("B_JOBS_copy", "noindex,follow" in html_meta["robotsMeta"] and "not live openings" in html_meta["summary"] and "may have closed" in html_meta["summary"] and "does not guarantee" in (cdp.evaluate("(document.querySelector('.jobs-method')||{}).innerText||''")), html_meta["summary"])
        # expand the Centene card (so it stays visible after filtering to Centene)
        cdp.evaluate("(() => { const c=Array.from(document.querySelectorAll('[data-jobs-list] .rn-job')).find(x=>x.innerText.includes('Centene')); c.querySelector('[data-job-toggle]').click(); })()")
        time.sleep(0.35)
        exp = json.loads(cdp.evaluate("""(() => {
          const c=Array.from(document.querySelectorAll('[data-jobs-list] .rn-job')).find(x=>x.innerText.includes('Centene'));
          const t=c.querySelector('[data-job-toggle]'); const d=c.querySelector('[data-job-detail]');
          return JSON.stringify({expanded: t.getAttribute('aria-expanded'), label: t.innerText, detailVisible: !d.hidden, detailLen: (d.innerText||'').length,
            detailExternalLinks: Array.from(d.querySelectorAll('a[href]')).map(a=>a.getAttribute('href')).filter(h=>h.startsWith('http')||h.startsWith('//'))});
        })()"""))
        data["interactions"]["jobs_expand"] = exp
        audit.check("B_JOBS_expand", exp["expanded"] == "true" and exp["detailVisible"] and exp["detailLen"] > 50 and exp["label"] == "Hide requirements" and exp["detailExternalLinks"] == [], exp)
        # search filter
        cdp.evaluate("(() => { const el=document.querySelector('[data-jobs-search]'); el.value='Centene'; el.dispatchEvent(new Event('input',{bubbles:true})); })()")
        time.sleep(0.45)
        srch = json.loads(cdp.evaluate("""JSON.stringify({cards: document.querySelectorAll('[data-jobs-list] .rn-job').length, count: (document.querySelector('[data-jobs-count]')||{}).innerText||'', url: location.search})"""))
        data["interactions"]["jobs_search"] = srch
        audit.check("B_JOBS_search", srch["cards"] == 1 and "1 of 3" in srch["count"] and "centene" in srch["url"].lower(), srch)
        # navigate away then back -> restore filter + expanded
        cdp.call("Page.navigate", {"url": BASE + "/pricing/"})
        time.sleep(1.2)
        cdp.evaluate("history.back()")
        time.sleep(1.6)
        jsb = wait_jobs_js(cdp)
        restored = json.loads(cdp.evaluate("""JSON.stringify({search: (document.querySelector('[data-jobs-search]')||{}).value||'', cards: document.querySelectorAll('[data-jobs-list] .rn-job').length, expanded: document.querySelector('[data-job-toggle]') ? document.querySelector('[data-job-toggle]').getAttribute('aria-expanded') : null, url: location.search, count: (document.querySelector('[data-jobs-count]')||{}).innerText||''})"""))
        restored["js"] = jsb
        data["interactions"]["jobs_restore"] = restored
        audit.check("B_JOBS_return_restore", restored["search"] == "Centene" and restored["cards"] == 1 and restored["expanded"] == "true" and "centene" in restored["url"].lower(), restored)
        # clear all
        cdp.evaluate("(() => { const el=document.querySelector('[data-jobs-clear-all]'); if (el && !el.hidden) el.click(); else { const s=document.querySelector('[data-jobs-search]'); s.value=''; s.dispatchEvent(new Event('input',{bubbles:true})); } })()")
        time.sleep(0.45)
        cleared = json.loads(cdp.evaluate("""JSON.stringify({cards: document.querySelectorAll('[data-jobs-list] .rn-job').length, search: (document.querySelector('[data-jobs-search]')||{}).value||''})"""))
        data["interactions"]["jobs_clear"] = cleared
        audit.check("B_JOBS_clear", cleared["cards"] == 3 and cleared["search"] == "", cleared)
        # state filter (exercises presentation-level residence keys in the embedded sample payload)
        st = json.loads(cdp.evaluate("""(async () => {
          const sel = document.querySelector('[data-filter-state]');
          sel.value = 'LA'; sel.dispatchEvent(new Event('change', {bubbles: true}));
          await new Promise(r => setTimeout(r, 150));
          const vis = Array.from(document.querySelectorAll('[data-jobs-list] .rn-job')).filter(c => !c.hidden && getComputedStyle(c).display !== 'none');
          const out = {cards: vis.length, titles: vis.map(c => (c.innerText||'').slice(0, 60)), count: (document.querySelector('[data-jobs-count]')||{}).innerText||''};
          const clr = document.querySelector('[data-jobs-clear-all]');
          if (clr && !clr.hidden) clr.click();
          sel.value = ''; sel.dispatchEvent(new Event('change', {bubbles: true}));
          await new Promise(r => setTimeout(r, 150));
          out.after = document.querySelectorAll('[data-jobs-list] .rn-job').length;
          return JSON.stringify(out);
        })()""", await_promise=True))
        data["interactions"]["jobs_state_filter"] = st
        audit.check("B_JOBS_state_filter_LA", st["cards"] == 1 and "louisiana" in " ".join(st["titles"]).lower() and "1 of 3" in st["count"] and st["after"] == 3, st)

        # ---------- 6. pricing / policy links / mobile nav ----------
        goto(cdp, "/pricing/", settle=0.5)
        price = json.loads(cdp.evaluate("""JSON.stringify({
          links: Array.from(document.querySelectorAll('a[href*="creem.io"]')).map(a=>({href:a.href, text:(a.innerText||'').trim(), target:a.target, rel:a.rel})),
          disabled: Array.from(document.querySelectorAll('.btn-disabled, [aria-disabled="true"]')).map(e=>(e.innerText||'').trim()),
          text: (document.body.innerText||'').replace(/\\s+/g,' ').slice(0,120),
          has19: /\\$19(?!\\d)/.test(document.body.innerText||''),
          has39: (document.body.innerText||'').includes('$39')
        })"""))
        data["interactions"]["pricing"] = price
        audit.check("B_PRICING_39", len(price["links"]) >= 1 and all(l["href"] == APPROVED and l["target"] == "_blank" and "noopener" in l["rel"] for l in price["links"])
                    and not price["disabled"] and not price["has19"] and price["has39"], price)
        # official sources on state & compact page
        goto(cdp, "/states/california/", settle=0.4)
        official = json.loads(cdp.evaluate("""JSON.stringify({officialLinks: Array.from(document.querySelectorAll('a[href^="http"]')).filter(a=>!a.href.includes('compactindex.com')&&!a.href.includes('creem.io')&&!a.href.includes('findly')&&!a.href.includes('twelve.tools')).map(a=>a.href).slice(0,12), compactLinks: Array.from(document.querySelectorAll('a[href^="/compacts/"]')).map(a=>a.getAttribute('href')).slice(0,8)})"""))
        data["interactions"]["state_official_links"] = official
        audit.check("B_STATE_bidirectional", len(official["officialLinks"]) >= 1 and any(h.startswith("/compacts/") for h in official["compactLinks"]), {k: v[:4] for k, v in official.items()})
        goto(cdp, "/compacts/nlc/", settle=0.4)
        bidir = json.loads(cdp.evaluate("""JSON.stringify({stateLinks: Array.from(document.querySelectorAll('a[href^="/states/"]')).map(a=>a.getAttribute('href')).length, detailLinks: Array.from(document.querySelectorAll('a[href^="/compacts/nlc/"]')).map(a=>a.getAttribute('href')).length, officialLinks: Array.from(document.querySelectorAll('a[href^="http"]')).map(a=>a.href).filter(h=>!h.includes('compactindex.com')&&!h.includes('findly')&&!h.includes('twelve.tools')).length})"""))
        data["interactions"]["compact_bidirectional"] = bidir
        audit.check("B_COMPACT_bidirectional", bidir["detailLinks"] >= 50 and bidir["officialLinks"] >= 1 and bidir["stateLinks"] >= 1, bidir)

        # mobile menu
        cdp.set_viewport(VIEWPORTS["mobile"])
        goto(cdp, "/", settle=0.5)
        menu0 = json.loads(cdp.evaluate("""JSON.stringify({hidden: document.querySelector('.nav-toggle').hidden, expanded: document.querySelector('.nav-toggle').getAttribute('aria-expanded')})"""))
        cdp.evaluate("document.querySelector('.nav-toggle').click()")
        time.sleep(0.35)
        menu1 = json.loads(cdp.evaluate("""JSON.stringify({expanded: document.querySelector('.nav-toggle').getAttribute('aria-expanded'), navOpen: document.getElementById('primary-nav').classList.contains('is-open'), visibleLinks: Array.from(document.querySelectorAll('#primary-nav a')).filter(a=>a.getBoundingClientRect().height>0).length})"""))
        cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27, "nativeVirtualKeyCode": 27})
        cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27, "nativeVirtualKeyCode": 27})
        time.sleep(0.3)
        menu2 = json.loads(cdp.evaluate("""JSON.stringify({expanded: document.querySelector('.nav-toggle').getAttribute('aria-expanded'), navOpen: document.getElementById('primary-nav').classList.contains('is-open'), focusReturned: document.activeElement === document.querySelector('.nav-toggle')})"""))
        data["interactions"]["mobile_menu"] = {"initial": menu0, "opened": menu1, "closed": menu2}
        audit.check("B_MOBILE_MENU", menu0["hidden"] is False and menu1["expanded"] == "true" and menu1["visibleLinks"] >= 5 and menu2["expanded"] == "false" and menu2["focusReturned"] is True, data["interactions"]["mobile_menu"])
        # mobile jobs filter toggle
        goto(cdp, "/jobs/remote-rn/", settle=0.6)
        wait_jobs_js(cdp)
        cdp.evaluate("(() => { const b=document.querySelector('[data-jobs-filter-toggle]'); if (b && b.offsetParent!==null) b.click(); })()")
        time.sleep(0.35)
        mf = json.loads(cdp.evaluate("""JSON.stringify({expanded: document.querySelector('[data-jobs-filter-toggle]').getAttribute('aria-expanded'), formOpen: document.querySelector('[data-jobs-filters]').classList.contains('is-open')})"""))
        data["interactions"]["mobile_jobs_filter"] = mf
        audit.check("B_MOBILE_JOBS_FILTER", mf["formOpen"] or mf["expanded"] == "true", mf)

        # ---------- 7. no-JS fallback ----------
        cdp.set_viewport(VIEWPORTS["desktop"])
        cdp.call("Emulation.setScriptExecutionDisabled", {"value": True})
        for name, path in [("home", "/"), ("checker", "/tools/checker/"), ("jobs", "/jobs/remote-rn/"), ("pricing", "/pricing/")]:
            try:
                cdp.call("Page.navigate", {"url": BASE + path})
                deadline = time.time() + 20
                while time.time() < deadline:
                    time.sleep(0.25)
                    try:
                        if cdp.evaluate("document.readyState") == "complete":
                            break
                    except Exception:
                        pass
                    if time.time() > deadline - 19:
                        break
                time.sleep(0.5)
                txt = cdp.evaluate("(document.body.innerText||'').replace(/\\s+/g,' ').slice(0,2000)")
                checks = {
                    "len": len(txt),
                    "has_h1": cdp.evaluate("document.querySelectorAll('h1').length"),
                    "css_loaded": cdp.evaluate("document.styleSheets.length"),
                }
                if name == "home":
                    checks["ok"] = len(txt) > 200 and checks["has_h1"] == 1 and checks["css_loaded"] >= 1
                elif name == "checker":
                    checks["form_present"] = cdp.evaluate("!!document.querySelector('[data-checker]')")
                    checks["ok"] = checks["form_present"] and "License" in txt
                elif name == "jobs":
                    checks["static_cards"] = cdp.evaluate("document.querySelectorAll('[data-jobs-list] .rn-job').length")
                    checks["no_api"] = "/api/jobs/remote-rn" not in (cdp.evaluate("document.documentElement.outerHTML") or "")
                    checks["ok"] = checks["static_cards"] == 3 and checks["no_api"] and "Historical research examples" in txt
                else:
                    checks["ok"] = "$39" in txt and "creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp" in (cdp.evaluate("document.documentElement.outerHTML") or "")
                data["nojs"][name] = checks
                audit.check(f"B_NOJS_{name}", bool(checks.get("ok")), checks)
            except Exception as exc:
                data["nojs"][name] = {"error": str(exc)}
                audit.check(f"B_NOJS_{name}", False, str(exc))
        cdp.call("Emulation.setScriptExecutionDisabled", {"value": False})

        # ---------- 8. screenshot matrix ----------
        def cap(vp_name: str, suffix: str = "") -> None:
            cdp.set_viewport(VIEWPORTS[vp_name])

        def fresh_jobs() -> None:
            goto(cdp, "/", settle=0.25)
            cdp.evaluate("try{sessionStorage.removeItem('compact-rn-jobs-view')}catch(e){}; window.scrollTo(0,0);")
            goto(cdp, "/jobs/remote-rn/", settle=0.6)
            wait_jobs_js(cdp)
            cdp.evaluate("window.scrollTo(0,0)")

        for vp_name in VIEWPORTS:
            cap(vp_name)
            # 1 home hero + full
            goto(cdp, "/", settle=0.6)
            audit.shot(cdp, f"01-home-{vp_name}.jpg")
            if vp_name in ("desktop", "mobile"):
                info = goto(cdp, "/", settle=0.6)
                audit.shot(cdp, f"02-home-full-{vp_name}.jpg", full=True)
            # 3 compacts directory
            goto(cdp, "/compacts/", settle=0.45)
            audit.shot(cdp, f"03-compacts-{vp_name}.jpg")
            # 4 checker nurse result
            goto(cdp, "/tools/checker/", settle=0.4)
            deadline = time.time() + 8
            while time.time() < deadline:
                if cdp.evaluate("document.documentElement.getAttribute('data-checker-ready')") in ("1", "error"):
                    break
                time.sleep(0.15)
            submit(cdp, "nlc", "TX", "FL")
            cdp.evaluate("document.querySelector('[data-checker-result]').scrollIntoView({block:'start'}); window.scrollBy(0,-80);")
            time.sleep(0.3)
            audit.shot(cdp, f"04-checker-nlc-{vp_name}.jpg")
            # 5 CA cross-state result
            goto(cdp, "/tools/checker/", settle=0.4)
            deadline = time.time() + 8
            while time.time() < deadline:
                if cdp.evaluate("document.documentElement.getAttribute('data-checker-ready')") in ("1", "error"):
                    break
                time.sleep(0.15)
            submit(cdp, "nlc", "CA", "TX")
            cdp.evaluate("document.querySelector('[data-checker-result]').scrollIntoView({block:'start'}); window.scrollBy(0,-80);")
            time.sleep(0.3)
            audit.shot(cdp, f"05-checker-ca-{vp_name}.jpg")
            # 6 non-nursing result
            goto(cdp, "/tools/checker/", settle=0.4)
            deadline = time.time() + 8
            while time.time() < deadline:
                if cdp.evaluate("document.documentElement.getAttribute('data-checker-ready')") in ("1", "error"):
                    break
                time.sleep(0.15)
            submit(cdp, "psypact", "TX", "CA")
            cdp.evaluate("document.querySelector('[data-checker-result]').scrollIntoView({block:'start'}); window.scrollBy(0,-80);")
            time.sleep(0.3)
            audit.shot(cdp, f"06-checker-non-nursing-{vp_name}.jpg")
            # 7 NLC state detail
            goto(cdp, "/compacts/nlc/california/", settle=0.45)
            audit.shot(cdp, f"07-nlc-state-detail-{vp_name}.jpg")
            # 8 state page
            goto(cdp, "/states/california/", settle=0.45)
            audit.shot(cdp, f"08-state-page-{vp_name}.jpg")
            # 9 jobs list
            fresh_jobs()
            audit.shot(cdp, f"09-jobs-list-{vp_name}.jpg")
            if vp_name in ("desktop", "mobile"):
                fresh_jobs()
                audit.shot(cdp, f"10-jobs-full-{vp_name}.jpg", full=True)
            # 10 jobs expanded + filter (filter to Centene first, then expand that card)
            fresh_jobs()
            cdp.evaluate("(() => { const el=document.querySelector('[data-jobs-search]'); el.value='Centene'; el.dispatchEvent(new Event('input',{bubbles:true})); })()")
            time.sleep(0.5)
            cdp.evaluate("document.querySelector('[data-job-toggle]').click()")
            time.sleep(0.4)
            cdp.evaluate("window.scrollTo(0,0)")
            audit.shot(cdp, f"11-jobs-expanded-filter-{vp_name}.jpg")
            # 11 pricing
            goto(cdp, "/pricing/", settle=0.5)
            audit.shot(cdp, f"12-pricing-{vp_name}.jpg")
            # 12 method
            goto(cdp, "/method/", settle=0.45)
            audit.shot(cdp, f"13-method-{vp_name}.jpg")
            # mobile menu open
            if vp_name in ("mobile", "mobile-small"):
                goto(cdp, "/", settle=0.5)
                cdp.evaluate("document.querySelector('.nav-toggle').click()")
                time.sleep(0.35)
                audit.shot(cdp, f"14-mobile-menu-{vp_name}.jpg")
        # extras desktop
        cap("desktop")
        goto(cdp, "/guides/california-rn-endorsement/", settle=0.45)
        audit.shot(cdp, "15-guide-ca-rn-desktop.jpg")
        goto(cdp, "/terms/", settle=0.45)
        audit.shot(cdp, "16-terms-desktop.jpg")
        goto(cdp, "/jobs/remote-rn/", settle=0.5)
        fresh_jobs()
        audit.shot(cdp, "17-jobs-laptop.jpg")
        goto(cdp, "/m42-browser-404-check/", settle=0.35)
        audit.shot(cdp, "18-404-desktop.jpg")

        data["viewports"] = {k: {kk: vv for kk, vv in v.items() if kk in ("width", "height")} for k, v in VIEWPORTS.items()}

    data["checks"] = audit.checks
    data["screenshots"] = audit.shots
    summary = {
        "base": BASE,
        "elapsed_s": round(time.time() - started, 1),
        "checks_total": len(audit.checks),
        "checks_passed": sum(1 for c in audit.checks if c["ok"]),
        "checks_failed": [c["id"] for c in audit.checks if not c["ok"]],
        "screenshots": len(audit.shots),
        "screenshots_total_bytes": sum(s["bytes"] for s in audit.shots),
    }
    data["summary"] = summary
    EVID.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if not summary["checks_failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
