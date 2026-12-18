#!/usr/bin/env python3
"""Reproduce the M1 screenshot set and browser audit through Chrome CDP.

Inputs
------
* ``site/dist``                 - default build (jobs mode ``off``)
* ``.tmp/m1-baseline-dist``     - pre-M1 build used for performance comparison
* ``.tmp/m1-preview/{sample,live,error}`` - optional job-mode preview builds.
  When missing they are generated with ``site/build.py`` using the
  ``COMPACT_DIST_DIR`` / ``COMPACT_JOBS_MODE`` / ``COMPACT_JOBS_DATA_DIR``
  overrides (``error`` points at an empty jobs data directory).

Outputs
-------
* ``docs/M1/screenshots/*.png`` - the M1 deliverable screenshots
* ``docs/M1/M1-Browser-Audit.json`` - viewport, navigation, checker, no-JS,
  keyboard and performance measurements collected in the same session.

Usage::

    python -B -X utf8 tools/capture_m1_screenshots.py
"""

from __future__ import annotations

import base64
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from capture_screenshots import CDP, ChromeSession, start_server  # noqa: E402

SHOTS = ROOT / "docs" / "M1" / "screenshots"
PREVIEW = ROOT / ".tmp" / "m1-preview"
BASELINE = ROOT / ".tmp" / "m1-baseline-dist"
DEFAULT_DIST = ROOT / "site" / "dist"
AUDIT_OUT = ROOT / "docs" / "M1" / "M1-Browser-Audit.json"
CDP_PORT = int(os.environ.get("COMPACT_M1_CDP_PORT", "9341"))

VIEWPORTS = {
    "desktop": {"width": 1440, "height": 900, "device_scale_factor": 1, "mobile": False},
    "laptop": {"width": 1280, "height": 800, "device_scale_factor": 1, "mobile": False},
    "tablet": {"width": 768, "height": 1024, "device_scale_factor": 1, "mobile": True},
    "mobile": {"width": 390, "height": 844, "device_scale_factor": 2, "mobile": True},
    "mobile-small": {"width": 360, "height": 800, "device_scale_factor": 2, "mobile": True},
}

PERF_INIT_JS = r"""
window.__m1 = { lcp: 0, lcp_el: "", cls: 0, fcp: 0 };
try {
  new PerformanceObserver((list) => {
    for (const e of list.getEntries()) {
      if (e.startTime > window.__m1.lcp) {
        window.__m1.lcp = e.startTime;
        const el = e.element;
        window.__m1.lcp_el = el ? (el.tagName.toLowerCase() + (el.className ? "." + String(el.className).split(" ")[0] : "")) : "";
      }
    }
  }).observe({ type: "largest-contentful-paint", buffered: true });
} catch (e) {}
try {
  new PerformanceObserver((list) => {
    for (const e of list.getEntries()) {
      if (!e.hadRecentInput) window.__m1.cls += e.value;
    }
  }).observe({ type: "layout-shift", buffered: true });
} catch (e) {}
try {
  new PerformanceObserver((list) => {
    for (const e of list.getEntries()) {
      if (e.name === "first-contentful-paint") window.__m1.fcp = e.startTime;
    }
  }).observe({ type: "paint", buffered: true });
} catch (e) {}
"""

OVERFLOW_JS = r"""
(() => {
  const doc = document.documentElement;
  const offenders = [];
  for (const el of Array.from(document.querySelectorAll("body *"))) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    if (r.right > window.innerWidth + 1) {
      let p = el.parentElement, clipped = false;
      while (p) {
        const pcs = getComputedStyle(p);
        if (/(auto|scroll|hidden)/.test(pcs.overflowX + pcs.overflow)) { clipped = true; break; }
        p = p.parentElement;
      }
      if (clipped) continue;
      offenders.push({ tag: el.tagName.toLowerCase(), cls: String(el.className || "").slice(0, 60), right: Math.round(r.right) });
      if (offenders.length >= 6) break;
    }
  }
  return JSON.stringify({
    inner_width: window.innerWidth,
    doc_client_width: doc.clientWidth,
    doc_scroll_width: doc.scrollWidth,
    body_scroll_width: document.body ? document.body.scrollWidth : doc.scrollWidth,
    overflow: doc.scrollWidth > window.innerWidth + 1,
    offenders
  });
})()
"""


def run_build(dist: Path, mode: str | None = None, data_dir: Path | None = None) -> None:
    env = dict(os.environ)
    env["COMPACT_DIST_DIR"] = str(dist)
    if mode is not None:
        env["COMPACT_JOBS_MODE"] = mode
    if data_dir is not None:
        env["COMPACT_JOBS_DATA_DIR"] = str(data_dir)
    env["PYTHONUTF8"] = "1"
    subprocess.run([sys.executable, "-B", str(ROOT / "site" / "build.py")], cwd=str(ROOT), env=env, check=True, stdout=subprocess.DEVNULL)


def ensure_previews() -> None:
    empty = PREVIEW / "emptyjobs"
    empty.mkdir(parents=True, exist_ok=True)
    for mode in ("off", "sample", "live", "error"):
        dist = PREVIEW / mode
        if (dist / "index.html").exists():
            continue
        if mode == "error":
            run_build(dist, mode="live", data_dir=empty)
        else:
            run_build(dist, mode=mode)


def shot_png(cdp: CDP, path: Path) -> None:
    data = cdp.call("Page.captureScreenshot", {"format": "png", "fromSurface": True})
    path.write_bytes(base64.b64decode(data["data"]))


def full_shot(cdp: CDP, path: Path) -> dict:
    metrics = cdp.call("Page.getLayoutMetrics")
    css = metrics.get("cssContentSize") or metrics["contentSize"]
    width = int(round(css["width"]))
    height = int(round(css["height"]))
    data = cdp.call(
        "Page.captureScreenshot",
        {
            "format": "png",
            "fromSurface": True,
            "captureBeyondViewport": True,
            "clip": {"x": 0, "y": 0, "width": width, "height": height, "scale": 1},
        },
    )
    path.write_bytes(base64.b64decode(data["data"]))
    return {"width": width, "height": height}


def clip_shot(cdp: CDP, path: Path, y: float, height: float, width: float | None = None) -> dict:
    vp = json.loads(cdp.evaluate("JSON.stringify({w: window.innerWidth})"))
    w = width or vp["w"]
    data = cdp.call(
        "Page.captureScreenshot",
        {
            "format": "png",
            "fromSurface": True,
            "captureBeyondViewport": True,
            "clip": {"x": 0, "y": max(0.0, y), "width": w, "height": max(10.0, height), "scale": 1},
        },
    )
    path.write_bytes(base64.b64decode(data["data"]))
    return {"y": round(y, 1), "height": round(height, 1), "width": w}


def wait(seconds: float) -> None:
    time.sleep(seconds)


def goto(cdp: CDP, base: str, path: str, expect: str | None = None) -> None:
    cdp.navigate(base + path, expect or "/", wait_checker="compact=" in path)
    wait(0.25)


def capture_default(cdp: CDP, base: str) -> dict:
    out: dict = {"screenshots": {}, "full_pages": {}}
    goto(cdp, base, "/")
    for name, vp in VIEWPORTS.items():
        cdp.set_viewport(vp)
        goto(cdp, base, "/")
        wait(0.35)
        target = SHOTS / f"after-{name}.png"
        shot_png(cdp, target)
        out["screenshots"][target.name] = vp
        full = full_shot(cdp, SHOTS / f"after-{name}-full.png")
        out["full_pages"][name] = full

    # Mobile navigation open state
    cdp.set_viewport(VIEWPORTS["mobile"])
    goto(cdp, base, "/")
    cdp.evaluate("document.querySelector('.nav-toggle').click()")
    wait(0.3)
    shot_png(cdp, SHOTS / "mobile-navigation.png")

    # Section close-ups (desktop)
    cdp.set_viewport(VIEWPORTS["desktop"])
    goto(cdp, base, "/")
    wait(0.3)
    sections = {
        "sec-hero.png": (".home-hero", 0, 60),
        "sec-professions.png": ("#professions", 40, 40),
        "sec-explore.png": ("#explore", 40, 40),
        "sec-changes.png": ("#changes", 40, 40),
        "sec-guides.png": ("#guides", 40, 40),
        "sec-playbook.png": ("#playbook", 40, 40),
        "sec-faq.png": ("#faq", 40, 40),
        "sec-trust.png": (".home-trust-section", 40, 40),
        "sec-footer.png": (".site-footer", 0, 0),
    }
    for filename, (selector, pad_top, pad_bottom) in sections.items():
        info = json.loads(
            cdp.evaluate(
                "(() => { const el = document.querySelector(%s); if (!el) return 'null';"
                " const r = el.getBoundingClientRect();"
                " return JSON.stringify({top: r.top + window.scrollY, height: r.height}); })()" % json.dumps(selector)
            )
        )
        if not info:
            continue
        clip_shot(cdp, SHOTS / filename, info["top"] - pad_top, info["height"] + pad_top + pad_bottom)

    # jobs-off: the gap between #explore and #changes with the section absent
    bounds = json.loads(
        cdp.evaluate(
            """(() => {
                const a = document.querySelector("#explore").getBoundingClientRect();
                const b = document.querySelector("#changes").getBoundingClientRect();
                return JSON.stringify({aBottom: a.bottom + window.scrollY, bTop: b.top + window.scrollY});
            })()"""
        )
    )
    y = bounds["aBottom"] - 260
    h = bounds["bTop"] - bounds["aBottom"] + 520
    out["jobs_off_clip"] = clip_shot(cdp, SHOTS / "jobs-off.png", y, h)
    out["jobs_off_gap_px"] = round(bounds["bTop"] - bounds["aBottom"], 1)

    # Checker deep link result on the dedicated checker page
    cdp.set_viewport(VIEWPORTS["desktop"])
    goto(cdp, base, "/tools/checker/?compact=nlc&home=TX&target=CA")
    wait(0.4)
    cdp.evaluate("document.querySelector('[data-checker-result]').scrollIntoView({block:'center'}); window.scrollBy(0, 120);")
    wait(0.25)
    shot_png(cdp, SHOTS / "checker-result.png")

    # Home inline result (JS-driven submit keeps the user on the home page)
    goto(cdp, base, "/")
    cdp.evaluate(
        """(() => {
            const form = document.querySelector("[data-checker]");
            form.querySelector('[name="compact"]').value = "nlc";
            form.querySelector('[name="home"]').value = "TX";
            form.querySelector('[name="target"]').value = "CA";
            form.querySelector('button[type="submit"]').click();
        })()"""
    )
    wait(0.6)
    cdp.evaluate("window.scrollTo(0, 0)")
    wait(0.2)
    shot_png(cdp, SHOTS / "home-checker-result.png")
    return out


def capture_jobs(cdp: CDP, mode: str, filename: str) -> dict:
    base_dir = PREVIEW / mode
    srv, _th, base = start_server(base_dir)
    try:
        cdp.set_viewport(VIEWPORTS["desktop"])
        goto(cdp, base, "/")
        info = json.loads(
            cdp.evaluate(
                """(() => {
                    const s = document.querySelector("#rn-examples");
                    if (!s) return JSON.stringify({missing: true});
                    const r = s.getBoundingClientRect();
                    return JSON.stringify({
                        mode: s.getAttribute("data-jobs-mode"),
                        top: r.top + window.scrollY,
                        height: r.height,
                        cards: s.querySelectorAll(".job-row").length,
                        notice: ((s.querySelector(".jobs-notice") || {}).innerText || "").trim()
                    });
                })()"""
            )
        )
        if info.get("missing"):
            return info
        clip = clip_shot(cdp, SHOTS / filename, info["top"] - 30, info["height"] + 60)
        info["clip"] = clip
        return info
    finally:
        srv.shutdown()
        srv.server_close()


def audit_viewports(cdp: CDP, base: str) -> dict:
    pages = [
        "/",
        "/tools/checker/",
        "/tools/checker/?compact=nlc&home=TX&target=CA",
        "/compacts/nlc/",
        "/compacts/social-work/",
        "/states/california/",
        "/changes/",
        "/guides/california-rn-endorsement/",
        "/pricing/",
        "/terms/",
    ]
    results: dict = {}
    for name, vp in VIEWPORTS.items():
        cdp.set_viewport(vp)
        rows = {}
        for path in pages:
            goto(cdp, base, path)
            wait(0.2)
            rows[path] = json.loads(cdp.evaluate(OVERFLOW_JS))
        results[name] = {"viewport": vp, "pages": rows}
    return results


def audit_mobile_nav(cdp: CDP, base: str) -> dict:
    cdp.set_viewport(VIEWPORTS["mobile"])
    goto(cdp, base, "/")
    result: dict = {}
    result["before"] = json.loads(
        cdp.evaluate(
            """(() => {
                const t = document.querySelector(".nav-toggle");
                const n = document.querySelector("#primary-nav");
                return JSON.stringify({
                    toggle_display: getComputedStyle(t).display,
                    toggle_hidden_attr: t.hasAttribute("hidden"),
                    expanded: t.getAttribute("aria-expanded"),
                    nav_display: getComputedStyle(n).display,
                    html_class: document.documentElement.className
                });
            })()"""
        )
    )
    cdp.evaluate("document.querySelector('.nav-toggle').click()")
    wait(0.25)
    result["open"] = json.loads(
        cdp.evaluate(
            """(() => {
                const t = document.querySelector(".nav-toggle");
                const n = document.querySelector("#primary-nav");
                const links = Array.from(n.querySelectorAll("a"));
                return JSON.stringify({
                    expanded: t.getAttribute("aria-expanded"),
                    label: t.getAttribute("aria-label"),
                    nav_display: getComputedStyle(n).display,
                    links: links.length,
                    focused: document.activeElement ? document.activeElement.textContent.trim() : "",
                    focused_in_nav: !!(document.activeElement && document.activeElement.closest("#primary-nav"))
                });
            })()"""
        )
    )
    cdp.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
    cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
    wait(0.25)
    result["after_escape"] = json.loads(
        cdp.evaluate(
            """(() => {
                const t = document.querySelector(".nav-toggle");
                const n = document.querySelector("#primary-nav");
                return JSON.stringify({
                    expanded: t.getAttribute("aria-expanded"),
                    nav_display: getComputedStyle(n).display,
                    focus_on_toggle: document.activeElement === t,
                    focused: document.activeElement ? (document.activeElement.className || document.activeElement.tagName) : ""
                });
            })()"""
        )
    )
    # Resize to desktop closes an open menu
    cdp.evaluate("document.querySelector('.nav-toggle').click()")
    wait(0.15)
    cdp.set_viewport(VIEWPORTS["desktop"])
    wait(0.3)
    result["after_resize_desktop"] = json.loads(
        cdp.evaluate(
            """(() => {
                const t = document.querySelector(".nav-toggle");
                const n = document.querySelector("#primary-nav");
                return JSON.stringify({
                    expanded: t.getAttribute("aria-expanded"),
                    toggle_display: getComputedStyle(t).display,
                    nav_display: getComputedStyle(n).display
                });
            })()"""
        )
    )
    return result


def audit_no_js(cdp: CDP, base: str) -> dict:
    cdp.set_viewport(VIEWPORTS["desktop"])
    cdp.call("Emulation.setScriptExecutionDisabled", {"value": True})
    try:
        cdp.call("Page.navigate", {"url": base + "/"})
        wait(1.2)
        result = json.loads(
            cdp.evaluate(
                """(() => {
                    const t = document.querySelector(".nav-toggle");
                    const n = document.querySelector("#primary-nav");
                    const form = document.querySelector("[data-checker]");
                    return JSON.stringify({
                        html_class: document.documentElement.className,
                        toggle_display: t ? getComputedStyle(t).display : "missing",
                        nav_display: n ? getComputedStyle(n).display : "missing",
                        nav_links: n ? n.querySelectorAll("a").length : 0,
                        form_action: form ? form.getAttribute("action") : "",
                        form_method: form ? (form.getAttribute("method") || "get").toUpperCase() : "",
                        form_fields: form ? Array.from(form.querySelectorAll("select")).map(s => s.name) : [],
                        dir_rows: document.querySelectorAll(".dir-row").length,
                        h1: (document.querySelector("h1") || {}).innerText || "",
                        details_count: document.querySelectorAll("details").length
                    });
                })()"""
            )
        )
        return result
    finally:
        cdp.call("Emulation.setScriptExecutionDisabled", {"value": False})


def audit_checker(cdp: CDP, base: str) -> dict:
    cdp.set_viewport(VIEWPORTS["desktop"])
    result: dict = {}
    goto(cdp, base, "/tools/checker/?compact=nlc&home=TX&target=CA")
    result["deep_link"] = json.loads(
        cdp.evaluate(
            """(() => {
                const box = document.querySelector("[data-checker-result]");
                const form = document.querySelector("[data-checker]");
                return JSON.stringify({
                    url: location.pathname + location.search,
                    compact: form.querySelector("[data-checker-compact]").value,
                    home: form.querySelector("[data-checker-home]").value,
                    target: form.querySelector("[data-checker-target]").value,
                    type: box.getAttribute("data-result-type"),
                    verdict: ((box.querySelector(".result-verdict") || {}).innerText || "").trim(),
                    links: Array.from(box.querySelectorAll("a")).map(a => a.getAttribute("href")),
                    ready: document.documentElement.getAttribute("data-checker-ready")
                });
            })()"""
        )
    )
    result["presets"] = json.loads(
        cdp.evaluate(
            """(async () => {
                const sleep = ms => new Promise(r => setTimeout(r, ms));
                const form = document.querySelector("[data-checker]");
                const box = form.querySelector("[data-checker-result]");
                const out = [];
                for (const btn of Array.from(document.querySelectorAll("[data-preset]"))) {
                    btn.click();
                    let last = null;
                    for (let i = 0; i < 50; i++) {
                        await sleep(40);
                        if (box.getAttribute("data-result-type") !== "idle") {
                            last = {
                                id: btn.getAttribute("data-preset"),
                                type: box.getAttribute("data-result-type"),
                                verdict: ((box.querySelector(".result-verdict") || {}).innerText || "").trim()
                            };
                            if (last.verdict) break;
                        }
                    }
                    out.push(last || { id: btn.getAttribute("data-preset"), type: "missing", verdict: "" });
                }
                return JSON.stringify(out);
            })()""",
            await_promise=True,
        )
    )
    result["preset_layout"] = json.loads(
        cdp.evaluate(
            """(() => {
                const direct = Array.from(document.querySelectorAll(".preset-row:not(.preset-row-extra) [data-preset]")).map(b => b.getAttribute("data-preset"));
                const more = document.querySelector("details.preset-more");
                return JSON.stringify({
                    direct_visible: direct,
                    more_present: !!more,
                    more_summary: more ? more.querySelector("summary").innerText.trim() : "",
                    more_closed: more ? !more.open : null,
                    more_buttons: more ? Array.from(more.querySelectorAll("[data-preset]")).map(b => b.getAttribute("data-preset")) : []
                });
            })()"""
        )
    )
    goto(cdp, base, "/")
    result["home_form"] = json.loads(
        cdp.evaluate(
            """(() => {
                const form = document.querySelector("[data-checker]");
                const h2 = document.querySelector("#rn-examples h2");
                return JSON.stringify({
                    action: form.getAttribute("action"),
                    method: (form.getAttribute("method") || "get").toUpperCase(),
                    fields: Array.from(form.querySelectorAll("select")).map(s => s.name),
                    submit_label: (form.querySelector('button[type="submit"]') || {}).innerText || "",
                    first_label: (form.querySelector("label") || {}).innerText || "",
                    h2_rn_present: !!h2,
                    details_preset_more: !!document.querySelector("details.preset-more")
                });
            })()"""
        )
    )
    # Submit the home form like a real user and confirm the GET result page
    cdp.evaluate(
        """(() => {
            const form = document.querySelector("[data-checker]");
            form.querySelector('[name="compact"]').value = "nlc";
            form.querySelector('[name="home"]').value = "TX";
            form.querySelector('[name="target"]').value = "CA";
            form.querySelector('button[type="submit"]').click();
        })()"""
    )
    deadline = time.time() + 10
    while time.time() < deadline:
        wait(0.2)
        state = json.loads(cdp.evaluate("JSON.stringify({p: location.pathname, s: location.search, r: document.documentElement.getAttribute('data-checker-ready') || ''})"))
        if state["p"].startswith("/tools/checker") and state["r"] in {"1", "error"}:
            break
    result["home_submit"] = json.loads(
        cdp.evaluate(
            """(() => {
                const box = document.querySelector("[data-checker-result]");
                return JSON.stringify({
                    url: location.pathname + location.search,
                    type: box ? box.getAttribute("data-result-type") : "",
                    verdict: box ? ((box.querySelector(".result-verdict") || {}).innerText || "").trim() : ""
                });
            })()"""
        )
    )
    return result


def audit_keyboard(cdp: CDP, base: str) -> dict:
    cdp.set_viewport(VIEWPORTS["desktop"])
    goto(cdp, base, "/")
    cdp.evaluate("document.activeElement && document.activeElement.blur && document.activeElement.blur(); window.scrollTo(0,0);")
    sequence = []
    for _ in range(12):
        cdp.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9})
        cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9})
        wait(0.08)
        sequence.append(
            json.loads(
                cdp.evaluate(
                    """(() => {
                        const a = document.activeElement;
                        if (!a || a === document.body) return JSON.stringify({tag: "body", text: "", href: ""});
                        return JSON.stringify({
                            tag: a.tagName.toLowerCase(),
                            cls: String(a.className || "").slice(0, 40),
                            text: (a.innerText || a.getAttribute("aria-label") || "").trim().slice(0, 40),
                            href: a.getAttribute("href") || ""
                        });
                    })()"""
                )
            )
        )
    return {"sequence": sequence}


def measure_perf(cdp: CDP, base: str, viewport: dict, runs: int = 3, throttled: bool = False) -> dict:
    cdp.set_viewport(viewport)
    cdp.call("Network.enable")
    cdp.call("Network.setCacheDisabled", {"cacheDisabled": True})
    if throttled:
        cdp.call(
            "Network.emulateNetworkConditions",
            {"offline": False, "latency": 150, "downloadThroughput": 1_600_000 / 8, "uploadThroughput": 750_000 / 8, "connectionType": "cellular4g"},
        )
        cdp.call("Emulation.setCPUThrottlingRate", {"rate": 4})
    script_id = cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": PERF_INIT_JS})["identifier"]
    samples = []
    try:
        for _ in range(runs):
            cdp.call("Page.navigate", {"url": base + "/"})
            deadline = time.time() + 25
            while time.time() < deadline:
                wait(0.2)
                try:
                    ready = cdp.evaluate("document.readyState")
                except Exception:
                    continue
                if ready == "complete":
                    break
            wait(1.5)
            sample = json.loads(
                cdp.evaluate(
                    """(() => {
                        const nav = performance.getEntriesByType("navigation")[0] || {};
                        const res = performance.getEntriesByType("resource");
                        const transfer = res.reduce((n, r) => n + (r.transferSize || 0), 0) + (nav.transferSize || 0);
                        return JSON.stringify({
                            lcp_ms: Math.round((window.__m1.lcp || 0) * 10) / 10,
                            lcp_el: window.__m1.lcp_el || "",
                            cls: Math.round((window.__m1.cls || 0) * 10000) / 10000,
                            fcp_ms: Math.round((window.__m1.fcp || 0) * 10) / 10,
                            dom_content_loaded_ms: Math.round(nav.domContentLoadedEventEnd || 0),
                            load_ms: Math.round(nav.loadEventEnd || 0),
                            transfer_bytes: transfer,
                            resources: res.length
                        });
                    })()"""
                )
            )
            samples.append(sample)
    finally:
        cdp.call("Page.removeScriptToEvaluateOnNewDocument", {"identifier": script_id})
        if throttled:
            cdp.call("Emulation.setCPUThrottlingRate", {"rate": 1})
            cdp.call(
                "Network.emulateNetworkConditions",
                {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1, "connectionType": "none"},
            )
        cdp.call("Network.setCacheDisabled", {"cacheDisabled": False})
        cdp.call("Network.disable")

    def med(key: str) -> float:
        return statistics.median([s[key] for s in samples])

    return {
        "runs": samples,
        "median": {k: med(k) for k in ("lcp_ms", "cls", "fcp_ms", "dom_content_loaded_ms", "load_ms", "transfer_bytes")},
        "lcp_element": samples[-1]["lcp_el"] if samples else "",
        "throttled": throttled,
        "viewport": viewport,
    }


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    ensure_previews()
    audit: dict = {}
    with ChromeSession(CDP_PORT):
        cdp = CDP(CDP_PORT)
        try:
            srv, _th, base = start_server(DEFAULT_DIST)
            try:
                audit["capture"] = capture_default(cdp, base)
                audit["viewports"] = audit_viewports(cdp, base)
                audit["mobile_nav"] = audit_mobile_nav(cdp, base)
                audit["no_js"] = audit_no_js(cdp, base)
                audit["checker"] = audit_checker(cdp, base)
                audit["keyboard"] = audit_keyboard(cdp, base)
                audit["perf_after_desktop"] = measure_perf(cdp, base, VIEWPORTS["desktop"])
                audit["perf_after_mobile"] = measure_perf(cdp, base, VIEWPORTS["mobile"])
                audit["perf_after_desktop_throttled"] = measure_perf(cdp, base, VIEWPORTS["desktop"], throttled=True)
                audit["perf_after_mobile_throttled"] = measure_perf(cdp, base, VIEWPORTS["mobile"], throttled=True)
            finally:
                srv.shutdown()
                srv.server_close()

            if BASELINE.exists():
                srv, _th, base = start_server(BASELINE)
                try:
                    audit["perf_before_desktop"] = measure_perf(cdp, base, VIEWPORTS["desktop"])
                    audit["perf_before_mobile"] = measure_perf(cdp, base, VIEWPORTS["mobile"])
                    audit["perf_before_desktop_throttled"] = measure_perf(cdp, base, VIEWPORTS["desktop"], throttled=True)
                    audit["perf_before_mobile_throttled"] = measure_perf(cdp, base, VIEWPORTS["mobile"], throttled=True)
                finally:
                    srv.shutdown()
                    srv.server_close()

            audit["jobs"] = {}
            for mode, filename in (("off", "jobs-off.png"), ("sample", "jobs-sample.png"), ("live", "jobs-live-local.png"), ("error", "jobs-error.png")):
                if mode == "off":
                    audit["jobs"]["off"] = {"cards": 0, "notice": "", "section_present": False, "gap_px": audit["capture"].get("jobs_off_gap_px")}
                    continue
                audit["jobs"][mode] = capture_jobs(cdp, mode, filename)
        finally:
            cdp.close()
    AUDIT_OUT.write_text(json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"audit": str(AUDIT_OUT), "shots": sorted(p.name for p in SHOTS.glob("*.png"))}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
