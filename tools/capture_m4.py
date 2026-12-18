#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M4 real-browser acceptance, screenshots and accessibility interaction checks.

Uses headless Chrome over CDP against the local same-origin preview server
(.tmp/m4-preview/{off,sample,live} + error mode).  Read-only production
homepage screenshot uses https://compactindex.com/ (no clicks, no mutations).

Outputs:
  docs/M4/screenshots/*.png
  .tmp/m4-evidence/browser-audit.json
"""
from __future__ import annotations

import base64
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

from capture_screenshots import CDP, ChromeSession  # noqa: E402
from capture_m1_screenshots import OVERFLOW_JS, shot_png, wait  # noqa: E402
from capture_m13 import start_srv, stop_srv  # noqa: E402
from tools import serve_m13  # noqa: E402

PREVIEW = ROOT / ".tmp" / "m4-preview"
DATA_DIR = ROOT / "data" / "jobs"
SHOTS = ROOT / "docs" / "M4" / "screenshots"
EVID = ROOT / ".tmp" / "m4-evidence"
CDP_PORT = int(os.environ.get("COMPACT_M4_CDP_PORT", "9346"))

VIEWPORTS = {
    "desktop": {"width": 1440, "height": 900, "device_scale_factor": 1, "mobile": False},
    "laptop": {"width": 1280, "height": 720, "device_scale_factor": 1, "mobile": False},
    "tablet": {"width": 768, "height": 1024, "device_scale_factor": 1, "mobile": True},
    "mobile": {"width": 390, "height": 844, "device_scale_factor": 2, "mobile": True},
    "mobile-small": {"width": 360, "height": 800, "device_scale_factor": 2, "mobile": True},
    "small-320": {"width": 320, "height": 800, "device_scale_factor": 1, "mobile": True},
}

OVERFLOW_PAGES = [
    "/", "/tools/checker/", "/compacts/", "/compacts/nlc/", "/compacts/nlc/texas/",
    "/compacts/nlc/massachusetts/", "/states/", "/states/texas/", "/guides/california-rn-endorsement/",
    "/jobs/remote-rn/", "/pricing/", "/dataset/",
]


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict] = []
        self.screenshots: list[dict] = []

    def check(self, cid: str, ok: bool, detail, severity: str = "P0", note: str = "") -> None:
        self.checks.append({"id": cid, "ok": bool(ok), "detail": detail, "severity": severity, "note": note})

    def shot(self, cdp: CDP, name: str, full: bool = False) -> None:
        path = SHOTS / name
        if full:
            metrics = cdp.call("Page.getLayoutMetrics")
            css = metrics.get("cssContentSize") or metrics["contentSize"]
            data = cdp.call("Page.captureScreenshot", {
                "format": "png", "fromSurface": True, "captureBeyondViewport": True,
                "clip": {"x": 0, "y": 0, "width": int(round(css["width"])), "height": int(round(css["height"])), "scale": 1}})
        else:
            data = cdp.call("Page.captureScreenshot", {"format": "png", "fromSurface": True})
        path.write_bytes(base64.b64decode(data["data"]))
        self.screenshots.append({"name": name, "bytes": path.stat().st_size})


def goto(cdp: CDP, base: str, path: str, wait_checker: bool = False, settle: float = 0.45) -> None:
    cdp.call("Page.navigate", {"url": base + path})
    deadline = time.time() + 20
    while time.time() < deadline:
        time.sleep(0.15)
        try:
            info = json.loads(cdp.evaluate("JSON.stringify({r:document.readyState,p:location.pathname})"))
        except Exception:
            continue
        if info.get("r") == "complete" and info.get("p", "").startswith(path.split("?")[0]):
            break
    if wait_checker:
        deadline = time.time() + 8
        while time.time() < deadline:
            if cdp.evaluate("document.documentElement.getAttribute('data-checker-ready')") in ("1", "error"):
                break
            time.sleep(0.1)
    time.sleep(settle)


SUBMIT_JS = r"""
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const form = document.querySelector('[data-checker]');
  if (!form) return {error: 'no-checker'};
  const set = (sel, v) => { const el = form.querySelector(sel); el.value = v; el.dispatchEvent(new Event('change', {bubbles: true})); };
  set('[data-checker-compact]', __COMPACT__); set('[data-checker-home]', __HOME__); set('[data-checker-target]', __TARGET__);
  form.querySelector('button[type="submit"]').click();
  const box = form.querySelector('[data-checker-result]');
  for (let i = 0; i < 100; i++) {
    await sleep(50);
    if (!box.hidden && box.getAttribute('data-result-type') !== 'idle' && (box.innerText || '').trim()) break;
  }
  await sleep(__SETTLE__);
  const jobs = box.querySelectorAll('.result-jobs');
  const jl = jobs.length ? jobs[0] : null;
  const anchors = jl ? Array.from(jl.querySelectorAll('a')).map(a => ({href:a.getAttribute('href'), text:(a.innerText||'').replace(/\s+/g,' ').trim()})) : [];
  const allAnchors = Array.from(box.querySelectorAll('a')).map(a => ({href:a.getAttribute('href'), text:(a.innerText||'').replace(/\s+/g,' ').trim(), inJobs: !!a.closest('.result-jobs')}));
  return {
    type: box.getAttribute('data-result-type'),
    hidden: box.hidden,
    verdict: ((box.querySelector('.result-verdict')||{}).innerText||'').replace(/\s+/g,' ').trim(),
    containerContext: box.getAttribute('data-jobs-context'),
    jobsCount: jobs.length,
    jobsKind: jl ? jl.getAttribute('data-jobs-kind') : null,
    jobsMode: jl ? jl.getAttribute('data-jobs-context') : null,
    jobsText: jl ? (jl.innerText||'').replace(/\s+/g,' ').trim().slice(0,400) : '',
    jobsAnchors: anchors,
    allAnchors,
    text: (box.innerText||'').replace(/\s+/g,' ').trim().slice(0,600),
    search: location.search,
    path: location.pathname
  };
})()
"""


def submit(cdp: CDP, compact: str, home: str, target: str, settle_ms: int = 500) -> dict:
    js = (SUBMIT_JS.replace("__COMPACT__", json.dumps(compact)).replace("__HOME__", json.dumps(home))
          .replace("__TARGET__", json.dumps(target)).replace("__SETTLE__", str(settle_ms)))
    try:
        res = cdp.evaluate(js, await_promise=True)
        if isinstance(res, dict):
            return res
        return json.loads(res)
    except Exception as exc:
        return {"error": str(exc)}


def scroll_result(cdp: CDP) -> None:
    try:
        cdp.evaluate("document.querySelector('[data-checker-result]').scrollIntoView({block:'start'}); window.scrollBy(0,-90);")
        time.sleep(0.25)
    except Exception:
        pass


def keyboard_checks(cdp: CDP, base_sample: str, audit: Audit) -> None:
    cdp.set_viewport(VIEWPORTS["desktop"])
    goto(cdp, base_sample, "/")
    cdp.evaluate("document.body.focus(); document.activeElement && document.activeElement.blur(); window.scrollTo(0,0);")
    seq = []
    for i in range(7):
        cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9, "nativeVirtualKeyCode": 9})
        cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9, "nativeVirtualKeyCode": 9})
        time.sleep(0.12)
        info = json.loads(cdp.evaluate("""(() => {
          const el = document.activeElement;
          if (!el) return JSON.stringify({tag:null});
          const cs = getComputedStyle(el);
          const r = el.getBoundingClientRect();
          return JSON.stringify({tag: el.tagName.toLowerCase(), cls: String(el.className||'').slice(0,50), text: (el.innerText||el.getAttribute('aria-label')||'').replace(/\\s+/g,' ').trim().slice(0,40),
            href: el.getAttribute('href'), outlineStyle: cs.outlineStyle, outlineWidth: cs.outlineWidth, outlineColor: cs.outlineColor, visible: r.width>0 && r.height>0});
        })()"""))
        seq.append(info)
    first = seq[0] if seq else {}
    audit.check("A18_tab_skip_link", first.get("cls", "").startswith("skip-link") or first.get("text", "").lower().startswith("skip"),
                {"first": first, "sequence": seq}, "P1")
    focus_ok = all((s.get("outlineStyle") not in (None, "none") and s.get("outlineWidth") not in (None, "0px")) for s in seq[1:] if s.get("tag"))
    audit.check("A18_focus_visible", focus_ok, {"sequence": seq[1:]}, "P1")

    # mobile nav: open, aria-expanded true, Escape closes and returns focus
    cdp.set_viewport(VIEWPORTS["mobile"])
    goto(cdp, base_sample, "/")
    state0 = json.loads(cdp.evaluate("""JSON.stringify({hidden: document.querySelector('.nav-toggle').hidden, expanded: document.querySelector('.nav-toggle').getAttribute('aria-expanded')})"""))
    cdp.evaluate("document.querySelector('.nav-toggle').click()")
    time.sleep(0.25)
    state1 = json.loads(cdp.evaluate("""JSON.stringify({expanded: document.querySelector('.nav-toggle').getAttribute('aria-expanded'), navOpen: document.getElementById('primary-nav').classList.contains('is-open'), active: document.activeElement ? document.activeElement.tagName + ':' + (document.activeElement.innerText||'').trim().slice(0,25) : null})"""))
    cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27, "nativeVirtualKeyCode": 27})
    cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27, "nativeVirtualKeyCode": 27})
    time.sleep(0.25)
    state2 = json.loads(cdp.evaluate("""JSON.stringify({expanded: document.querySelector('.nav-toggle').getAttribute('aria-expanded'), navOpen: document.getElementById('primary-nav').classList.contains('is-open'), focusReturned: document.activeElement === document.querySelector('.nav-toggle')})"""))
    audit.check("A18_mobile_nav_escape", state0.get("hidden") is False and state1.get("expanded") == "true" and state2.get("expanded") == "false" and state2.get("focusReturned") is True,
                {"initial": state0, "opened": state1, "after_escape": state2}, "P1")


def overflow_matrix(cdp: CDP, bases: dict, audit: Audit) -> dict:
    out = {}
    for mode in ("sample", "live", "off"):
        base = bases[mode]
        res = {}
        for name, vp in VIEWPORTS.items():
            cdp.set_viewport(vp)
            pages = {}
            for path in OVERFLOW_PAGES:
                if path == "/jobs/remote-rn/" and mode == "off":
                    continue
                goto(cdp, base, path, wait_checker="compact=" in path, settle=0.25)
                try:
                    pages[path] = json.loads(cdp.evaluate(OVERFLOW_JS))
                except Exception as exc:
                    pages[path] = {"error": str(exc)}
            bad = {p: d for p, d in pages.items() if d.get("overflow")}
            res[name] = pages
        out[mode] = res
    total = 0
    bad_all = []
    for mode, vps in out.items():
        for vpname, pages in vps.items():
            for p, d in pages.items():
                total += 1
                if d.get("overflow"):
                    bad_all.append({"mode": mode, "viewport": vpname, "page": p, "offenders": d.get("offenders")})
    audit.check("A20_overflow_matrix", not bad_all, {"tested": total, "overflows": bad_all[:12]}, "P0")

    # 200% zoom equivalent: 720x450 CSS viewport on desktop layout
    zoom = {}
    cdp.set_viewport({"width": 720, "height": 450, "device_scale_factor": 1, "mobile": False})
    for path in ("/", "/tools/checker/", "/jobs/remote-rn/", "/pricing/"):
        goto(cdp, bases["sample"], path, wait_checker="compact=" in path, settle=0.3)
        d = json.loads(cdp.evaluate(OVERFLOW_JS))
        zoom[path] = d
    zoom_bad = [p for p, d in zoom.items() if d.get("overflow")]
    audit.check("A18_zoom_200_overflow", not zoom_bad, {"viewports": zoom, "overflow_pages": zoom_bad}, "P1")
    return {"matrix": out, "zoom": zoom}


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    EVID.mkdir(parents=True, exist_ok=True)
    started = time.time()
    audit = Audit()
    servers = {}

    def add(key, dist, data_dir=None, default_mode="normal"):
        srv, th, base = start_srv(dist, data_dir=data_dir, default_mode=default_mode)
        servers[key] = (srv, base)
        return base

    bases = {
        "off": add("off", PREVIEW / "off"),
        "sample": add("sample", PREVIEW / "sample", DATA_DIR),
        "live": add("live", PREVIEW / "live", DATA_DIR),
        "error": add("error", PREVIEW / "live", DATA_DIR, "error"),
    }
    try:
        with ChromeSession(CDP_PORT):
            cdp = CDP(CDP_PORT)
            cdp.call("Network.enable")
            try:
                cdp.call("Page.bringToFront")
            except Exception:
                pass

            # ---------- production before screenshot (read-only) ----------
            cdp.set_viewport(VIEWPORTS["desktop"])
            prod_ok = False
            try:
                cdp.call("Page.navigate", {"url": "https://compactindex.com/"})
                deadline = time.time() + 25
                while time.time() < deadline:
                    time.sleep(0.3)
                    if cdp.evaluate("document.readyState") == "complete":
                        break
                time.sleep(0.8)
                if cdp.evaluate("location.hostname") == "compactindex.com":
                    audit.shot(cdp, "homepage-before-production-desktop.png")
                    prod_ok = True
            except Exception as exc:
                audit.check("A20_prod_before_shot", False, str(exc), "P2", "production screenshot unavailable; M0 baseline remains")
            if prod_ok:
                audit.check("A20_prod_before_shot", True, {"host": "compactindex.com"}, "P2")

            # ---------- homepage modes ----------
            for mode_key, name in [("off", "home-mode-off-desktop.png"), ("sample", "home-mode-sample-desktop.png"), ("live", "home-mode-live-desktop.png")]:
                cdp.set_viewport(VIEWPORTS["desktop"])
                goto(cdp, bases[mode_key], "/", settle=0.6)
                audit.shot(cdp, name)
                off_home = cdp.evaluate("JSON.stringify({jobsLinks: document.querySelectorAll('a[href=\"/jobs/remote-rn/\"]').length, mode: (document.querySelector('[data-jobs-mode]')||{}).getAttribute ? document.querySelector('[data-jobs-mode]').getAttribute('data-jobs-mode') : null})")
                info = json.loads(off_home)
                if mode_key == "off":
                    audit.check("A08_off_home_no_jobs", info["jobsLinks"] == 0 and info["mode"] is None, info, "P0")
                elif mode_key == "sample":
                    audit.check("A09_sample_home", info["jobsLinks"] >= 1 and info["mode"] == "sample", info, "P0")
                else:
                    audit.check("A10_live_home_api_ok", info["jobsLinks"] >= 1 and info["mode"] == "live", info, "P0")
            audit.shot(cdp, "home-after-candidate-desktop.png")

            # ---------- checker sample three outcomes ----------
            cdp.set_viewport(VIEWPORTS["desktop"])
            resp = {}
            for cid, pair, fname, label in [
                ("yes", ("nlc", "TX", "FL"), "checker-sample-yes.png", "Compare example RN job requirements"),
                ("no", ("nlc", "AL", "AK"), "checker-sample-no.png", "See how example employers state license requirements"),
            ]:
                goto(cdp, bases["sample"], "/tools/checker/", wait_checker=True)
                r = submit(cdp, *pair)
                resp[cid] = r
                time.sleep(0.4)
                scroll_result(cdp)
                audit.shot(cdp, fname)
                ok = (r.get("type") == cid and r.get("jobsCount") == 1 and r.get("jobsKind") == cid and r.get("jobsMode") == "sample"
                      and any(label in a["text"] for a in r.get("jobsAnchors", [])) and r.get("containerContext") == "sample"
                      and any(a["href"] == "/jobs/remote-rn/" for a in r.get("jobsAnchors", [])))
                audit.check(f"A02_sample_checker_{cid}", ok and r.get("type") == cid, {k: r.get(k) for k in ("type", "jobsCount", "jobsKind", "jobsMode", "jobsAnchors", "containerContext", "jobsText")}, "P0")
            # not-yet
            goto(cdp, bases["sample"], "/tools/checker/", wait_checker=True)
            r = submit(cdp, "nlc", "AL", "DC")
            resp["not-yet"] = r
            time.sleep(0.4)
            scroll_result(cdp)
            audit.shot(cdp, "checker-sample-not-yet.png")
            ok = (r.get("type") == "not-yet" and r.get("jobsCount") == 1 and r.get("jobsKind") == "not-yet" and r.get("jobsMode") == "sample"
                  and any("See how example employers state license requirements" in a["text"] for a in r.get("jobsAnchors", [])))
            audit.check("A02_sample_checker_not-yet", ok, {k: r.get(k) for k in ("type", "jobsCount", "jobsKind", "jobsMode", "jobsAnchors")}, "P0")
            audit.check("A03_sample_copy_boundaries",
                        all("historical research examples" in resp[k].get("jobsText", "").lower() for k in ("yes", "no", "not-yet"))
                        and not any(w in " ".join(resp[k].get("jobsText", "").lower() for k in resp) for w in ("you qualify", "you are eligible", "legally authorized", "guaranteed")),
                        {k: resp[k].get("jobsText", "")[:220] for k in resp}, "P0")

            # reset clears result; compact switch to non-NLC removes jobs entry
            cdp.evaluate("document.querySelector('[data-checker-reset]').click()")
            time.sleep(0.5)
            after_reset = json.loads(cdp.evaluate("""JSON.stringify({type: document.querySelector('[data-checker-result]').getAttribute('data-result-type'), hidden: document.querySelector('[data-checker-result]').hidden, jobs: document.querySelectorAll('.result-jobs').length, search: location.search, ctx: document.querySelector('[data-checker-result]').getAttribute('data-jobs-context')})"""))
            audit.check("A04_reset_clears_entry", after_reset["hidden"] is True or after_reset["jobs"] == 0, after_reset, "P0")
            r = submit(cdp, "counseling", "TX", "FL")
            audit.check("A05_non_nlc_no_entry", r.get("type") in ("yes", "no", "not-yet") and r.get("jobsCount") == 0, {k: r.get(k) for k in ("type", "jobsCount", "containerContext")}, "P0")

            # GET deep link restores result; invalid params safe; reload & back
            goto(cdp, bases["sample"], "/tools/checker/?compact=nlc&home=TX&target=FL", wait_checker=True, settle=0.8)
            deep = json.loads(cdp.evaluate("""JSON.stringify({type: document.querySelector('[data-checker-result]').getAttribute('data-result-type'), jobs: document.querySelectorAll('.result-jobs').length, hidden: document.querySelector('[data-checker-result]').hidden, home: document.querySelector('[data-checker-home]').value, target: document.querySelector('[data-checker-target]').value})"""))
            audit.check("A02_get_deeplink", deep["type"] == "yes" and deep["jobs"] == 1 and deep["home"] == "TX" and deep["target"] == "FL", deep, "P0")
            cdp.call("Page.reload")
            time.sleep(1.0)
            reloaded = json.loads(cdp.evaluate("""JSON.stringify({type: document.querySelector('[data-checker-result]') ? document.querySelector('[data-checker-result]').getAttribute('data-result-type') : null, jobs: document.querySelectorAll('.result-jobs').length, home: (document.querySelector('[data-checker-home]')||{}).value})"""))
            audit.check("A06_reload_restores", reloaded["type"] == "yes" and reloaded["jobs"] == 1 and reloaded["home"] == "TX", reloaded, "P1")
            goto(cdp, bases["sample"], "/jobs/remote-rn/", settle=0.6)
            cdp.evaluate("history.back()")
            time.sleep(1.2)
            back = json.loads(cdp.evaluate("""JSON.stringify({path: location.pathname, search: location.search, type: document.querySelector('[data-checker-result]') ? document.querySelector('[data-checker-result]').getAttribute('data-result-type') : null, jobs: document.querySelectorAll('.result-jobs').length})"""))
            audit.check("A06_back_restores", back["path"] == "/tools/checker/" and back["type"] == "yes" and back["jobs"] == 1, back, "P1")
            goto(cdp, bases["sample"], "/tools/checker/?compact=nlc&home=ZZ&target=FL", wait_checker=True, settle=0.7)
            invalid = json.loads(cdp.evaluate("""JSON.stringify({type: document.querySelector('[data-checker-result]').getAttribute('data-result-type'), hidden: document.querySelector('[data-checker-result]').hidden, jobs: document.querySelectorAll('.result-jobs').length, text: (document.querySelector('[data-checker-result]').innerText||'').replace(/\\s+/g,' ').trim().slice(0,160)})"""))
            audit.check("A02_invalid_params_safe", invalid["jobs"] == 0 and invalid["type"] in ("idle", "error", "invalid", "no"), invalid, "P1")

            # ---------- live checker success and unavailable ----------
            cdp.set_viewport(VIEWPORTS["desktop"])
            goto(cdp, bases["live"], "/tools/checker/", wait_checker=True)
            r = submit(cdp, "nlc", "TX", "FL", settle_ms=1400)
            time.sleep(0.4)
            scroll_result(cdp)
            audit.shot(cdp, "checker-live-result.png")
            ok = (r.get("type") == "yes" and r.get("jobsCount") == 1 and r.get("jobsMode") == "live"
                  and r.get("containerContext") == "live" and any("Compare remote RN job requirements" in a["text"] for a in r.get("jobsAnchors", [])))
            audit.check("A08_live_checker_valid", ok, {k: r.get(k) for k in ("type", "jobsCount", "jobsMode", "containerContext", "jobsAnchors", "jobsText")}, "P0")

            goto(cdp, bases["error"], "/tools/checker/", wait_checker=True)
            r = submit(cdp, "nlc", "TX", "FL", settle_ms=900)
            time.sleep(0.3)
            scroll_result(cdp)
            audit.shot(cdp, "checker-live-unavailable.png")
            policy_links = [a for a in r.get("allAnchors", []) if not a.get("inJobs")]
            ok = (r.get("type") == "yes" and r.get("jobsCount") == 0 and r.get("containerContext") == "unavailable"
                  and len(policy_links) >= 1)
            audit.check("A08_live_checker_unavailable", ok, {k: r.get(k) for k in ("type", "jobsCount", "containerContext", "jobsText")} | {"policy_links": len(policy_links)}, "P0")

            # ---------- policy pages screenshots ----------
            cdp.set_viewport(VIEWPORTS["desktop"])
            for path, fname in [
                ("/compacts/nlc/", "nlc-overview.png"),
                ("/compacts/nlc/texas/", "nlc-detail-active.png"),
                ("/compacts/nlc/massachusetts/", "nlc-detail-implementing.png"),
                ("/compacts/nlc/michigan/", "nlc-detail-pending.png"),
                ("/compacts/nlc/california/", "nlc-detail-not-member.png"),
                ("/states/", "states-index.png"),
                ("/states/texas/", "state-profile-texas.png"),
                ("/guides/california-rn-endorsement/", "california-guide.png"),
                ("/pricing/", "pricing.png"),
            ]:
                goto(cdp, bases["sample"], path, settle=0.45)
                audit.shot(cdp, fname)
            audit.check("A20_policy_screenshots", True, {"count": 9}, "P2")

            # ---------- jobs pages sample / live / error ----------
            cdp.set_viewport(VIEWPORTS["desktop"])
            goto(cdp, bases["sample"], "/jobs/remote-rn/", settle=0.8)
            audit.shot(cdp, "jobs-sample-desktop.png")
            sample_cards = json.loads(cdp.evaluate("JSON.stringify({cards: document.querySelectorAll('article.rn-job').length, historical: /Historical research examples/i.test(document.body.innerText), liveBtn: !!document.querySelector('[data-jobs-browser]'), applyLinks: document.querySelectorAll('a[data-external]').length})"))
            audit.check("A09_jobs_sample_page", sample_cards["cards"] >= 3 and sample_cards["historical"] and sample_cards["applyLinks"] == 0, sample_cards, "P0")
            goto(cdp, bases["live"], "/jobs/remote-rn/", settle=1.6)
            audit.shot(cdp, "jobs-live-desktop.png")
            live_cards = json.loads(cdp.evaluate("JSON.stringify({cards: document.querySelectorAll('article.rn-job').length, external: document.querySelectorAll('a[data-external]').length, status: (document.querySelector('[data-jobs-state]')||{}).innerText || '', liveRoot: !!document.querySelector('[data-jobs-browser]'), bodyHas38: /38/.test(document.body.innerText)})"))
            audit.check("A10_jobs_live_page", live_cards["cards"] >= 1 and live_cards["external"] >= 1, live_cards, "P0")
            goto(cdp, bases["error"], "/jobs/remote-rn/", settle=1.4)
            audit.shot(cdp, "jobs-error.png")
            err_state = json.loads(cdp.evaluate("JSON.stringify({cards: document.querySelectorAll('article.rn-job').length, external: document.querySelectorAll('a[data-external]').length, text: (document.querySelector('[data-jobs-state]') ? document.querySelector('[data-jobs-state]').innerText : document.body.innerText).replace(/\\s+/g,' ').slice(0,300)})"))
            audit.check("A10_jobs_error_no_stale", err_state["external"] == 0 and err_state["cards"] == 0, err_state, "P0")

            # ---------- mobile screenshots ----------
            cdp.set_viewport(VIEWPORTS["mobile"])
            goto(cdp, bases["sample"], "/", settle=0.6)
            audit.shot(cdp, "home-mobile.png")
            goto(cdp, bases["sample"], "/tools/checker/", wait_checker=True)
            submit(cdp, "nlc", "TX", "FL")
            time.sleep(0.4)
            scroll_result(cdp)
            audit.shot(cdp, "checker-mobile.png")
            goto(cdp, bases["sample"], "/jobs/remote-rn/", settle=0.8)
            audit.shot(cdp, "jobs-mobile.png")
            goto(cdp, bases["sample"], "/compacts/nlc/texas/", settle=0.5)
            audit.shot(cdp, "nlc-detail-mobile.png")
            audit.check("A20_mobile_screenshots", True, {"count": 4}, "P2")

            # ---------- no-JS fallback path ----------
            try:
                cdp.set_viewport(VIEWPORTS["desktop"])
                cdp.call("Emulation.setScriptExecutionDisabled", {"value": True})
                cdp.call("Page.navigate", {"url": bases["sample"] + "/tools/checker/"})
                time.sleep(1.3)
                cdp.call("Emulation.setScriptExecutionDisabled", {"value": False})
                nojs = json.loads(cdp.evaluate("""JSON.stringify({
                  noscriptText: (document.querySelector('.checker-noscript') ? document.querySelector('.checker-noscript').innerText : ''),
                  formPresent: !!document.querySelector('[data-checker]') && !!document.querySelector('[data-checker-home]') && !!document.querySelector('[data-checker-target]'),
                  labels: Array.from(document.querySelectorAll('[data-checker] label')).length,
                  resultHidden: (document.querySelector('[data-checker-result]') || {}).hidden,
                  mainText: (document.querySelector('main') || document.body).innerText.slice(0,160)
                })"""))
                cdp.call("Page.navigate", {"url": bases["sample"] + "/compacts/nlc/texas/"})
                time.sleep(1.0)
                nojs_policy = json.loads(cdp.evaluate("JSON.stringify({h1: (document.querySelector('h1')||{}).innerText || '', tables: document.querySelectorAll('table').length, links: document.querySelectorAll('a').length})"))
                audit.check("A02_nojs_fallback",
                            "JavaScript is off" in nojs["noscriptText"] and nojs["formPresent"] and nojs["labels"] >= 3 and nojs["resultHidden"] is True
                            and len(nojs_policy["h1"]) > 0 and nojs_policy["tables"] >= 1,
                            {"checker": nojs, "policy_page": nojs_policy}, "P1")
            except Exception as exc:
                audit.check("A02_nojs_fallback", False, {"error": str(exc)}, "P1")

            # ---------- accessibility interactions ----------
            keyboard_checks(cdp, bases["sample"], audit)

            # back/forward + keyboard done; overflow matrix
            cdp.set_viewport(VIEWPORTS["desktop"])
            overflow = overflow_matrix(cdp, bases, audit)
    finally:
        for srv, _base in servers.values():
            stop_srv(srv)

    result = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "duration_s": round(time.time() - started, 1),
        "viewport": {k: v for k, v in VIEWPORTS.items()},
        "screenshots": audit.screenshots,
        "checks": audit.checks,
        "passed": sum(1 for c in audit.checks if c["ok"]),
        "failed": [c for c in audit.checks if not c["ok"]],
        "overflow_matrix": overflow,
    }
    (EVID / "browser-audit.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[browser] checks={len(audit.checks)} passed={result['passed']} failed={len(result['failed'])} shots={len(audit.screenshots)} dur={result['duration_s']}s")
    for f in result["failed"]:
        print("[FAIL]", f["id"], json.dumps(f["detail"], ensure_ascii=False)[:400])
    return 0 if not result["failed"] else 1


if __name__ == "__main__":
    sys.exit(main())
