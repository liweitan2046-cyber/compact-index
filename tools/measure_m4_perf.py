#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M4 A19 performance measurement: cold-cache x3 median, production before vs
candidate after, desktop 1440x900 and mobile 390x844.

Same headless Chrome binary and network for before (https://compactindex.com)
and after (local candidate preview via tools.serve_m13).  Cache is cleared and
disabled before every run; LCP / CLS / long tasks are observed in-page.

Outputs: .tmp/m4-evidence/perf.json
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

from capture_screenshots import CDP, ChromeSession  # noqa: E402
from capture_m13 import start_srv, stop_srv  # noqa: E402

PREVIEW = ROOT / ".tmp" / "m4-preview"
DATA_DIR = ROOT / "data" / "jobs"
EVID = ROOT / ".tmp" / "m4-evidence"
CDP_PORT = int(os.environ.get("COMPACT_M4_PERF_PORT", "9347"))
PROD = "https://compactindex.com"

INIT_JS = r"""
window.__m4 = { lcp: 0, cls: 0, longTasks: 0, longTaskCount: 0 };
try {
  new PerformanceObserver(function(list) {
    for (const e of list.getEntries()) window.__m4.lcp = Math.max(window.__m4.lcp, e.startTime || 0);
  }).observe({ type: 'largest-contentful-paint', buffered: true });
} catch (e) {}
try {
  new PerformanceObserver(function(list) {
    for (const e of list.getEntries()) {
      if (e.hadRecentInput) continue;
      window.__m4.cls += e.value || 0;
    }
  }).observe({ type: 'layout-shift', buffered: true });
} catch (e) {}
try {
  new PerformanceObserver(function(list) {
    for (const e of list.getEntries()) { window.__m4.longTasks += e.duration || 0; window.__m4.longTaskCount += 1; }
  }).observe({ type: 'longtask', buffered: true });
} catch (e) {}
"""

METRICS_JS = r"""
(() => {
  const nav = performance.getEntriesByType('navigation')[0] || {};
  const paints = {};
  for (const p of performance.getEntriesByType('paint')) paints[p.name] = p.startTime;
  const res = performance.getEntriesByType('resource').map(e => ({
    name: e.name, initiatorType: e.initiatorType,
    transferSize: e.transferSize || 0, encodedBodySize: e.encodedBodySize || 0, decodedBodySize: e.decodedBodySize || 0
  }));
  let origin = location.origin;
  const tp = res.filter(r => { try { return new URL(r.name).origin !== origin; } catch (e) { return true; } });
  const sum = (arr, f) => arr.reduce((a, r) => a + (f(r) || 0), 0);
  const js = res.filter(r => r.initiatorType === 'script' || /\.js(\?|$)/.test(r.name));
  const css = res.filter(r => r.initiatorType === 'link' || /\.css(\?|$)/.test(r.name));
  const img = res.filter(r => r.initiatorType === 'img' || /\.(png|jpg|jpeg|svg|webp)(\?|$)/.test(r.name));
  return JSON.stringify({
    ttfb_ms: Math.round(nav.responseStart || 0),
    fcp_ms: Math.round(paints['first-contentful-paint'] || 0),
    lcp_ms: Math.round((window.__m4 && window.__m4.lcp) || 0),
    cls: Math.round(((window.__m4 && window.__m4.cls) || 0) * 1000) / 1000,
    dcl_ms: Math.round(nav.domContentLoadedEventEnd || 0),
    load_ms: Math.round(nav.loadEventEnd || 0),
    requests: 1 + res.length,
    html_bytes: nav.encodedBodySize || nav.transferSize || 0,
    transfer_bytes: (nav.transferSize || 0) + sum(res, r => r.transferSize),
    encoded_bytes: (nav.encodedBodySize || 0) + sum(res, r => r.encodedBodySize),
    js_bytes: sum(js, r => r.encodedBodySize || r.transferSize),
    css_bytes: sum(css, r => r.encodedBodySize || r.transferSize),
    img_bytes: sum(img, r => r.encodedBodySize || r.transferSize),
    third_party_requests: tp.length,
    third_party_bytes: sum(tp, r => r.encodedBodySize),
    long_tasks_ms: Math.round((window.__m4 && window.__m4.longTasks) || 0),
    long_task_count: (window.__m4 && window.__m4.longTaskCount) || 0,
    resources: res.length
  });
})()
"""


def measure(cdp: CDP, url: str, vp: dict, runs: int = 3, settle_ms: int = 1800) -> dict:
    cdp.set_viewport(vp)
    rows = []
    for _ in range(runs):
        try:
            cdp.call("Network.setCacheDisabled", {"cacheDisabled": True})
            cdp.call("Network.clearBrowserCache")
        except Exception:
            pass
        cdp.call("Page.navigate", {"url": url})
        deadline = time.time() + 30
        while time.time() < deadline:
            time.sleep(0.2)
            try:
                if cdp.evaluate("document.readyState") == "complete":
                    break
            except Exception:
                continue
        time.sleep(settle_ms / 1000.0)
        try:
            m = json.loads(cdp.evaluate(METRICS_JS))
        except Exception as exc:
            m = {"error": str(exc)}
        rows.append(m)
    keys = ["ttfb_ms", "fcp_ms", "lcp_ms", "cls", "dcl_ms", "load_ms", "requests", "html_bytes", "transfer_bytes",
            "encoded_bytes", "js_bytes", "css_bytes", "img_bytes", "third_party_requests", "third_party_bytes",
            "long_tasks_ms", "long_task_count"]
    med = {}
    for k in keys:
        vals = [r[k] for r in rows if isinstance(r.get(k), (int, float))]
        med[k] = round(statistics.median(vals), 3) if vals else None
    return {"url": url, "runs": rows, "median": med}


def main() -> int:
    EVID.mkdir(parents=True, exist_ok=True)
    started = time.time()
    servers = {}
    for key, dist, mode in [("off", PREVIEW / "off", None), ("sample", PREVIEW / "sample", "sample"), ("live", PREVIEW / "live", "live")]:
        srv, th, base = start_srv(dist, data_dir=DATA_DIR if mode else None, default_mode="normal")
        servers[key] = (srv, base)
    bases = {k: v[1] for k, v in servers.items()}
    desktop = {"width": 1440, "height": 900, "device_scale_factor": 1, "mobile": False}
    mobile = {"width": 390, "height": 844, "device_scale_factor": 2, "mobile": True}
    results = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "desktop": {}, "mobile": {}}
    try:
        with ChromeSession(CDP_PORT):
            cdp = CDP(CDP_PORT)
            cdp.call("Network.enable")
            cdp.call("Page.enable")
            cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": INIT_JS})
            try:
                cdp.call("Page.bringToFront")
            except Exception:
                pass

            off_pages = ["/", "/tools/checker/", "/compacts/nlc/", "/compacts/nlc/texas/", "/states/",
                         "/guides/california-rn-endorsement/", "/pricing/"]
            print("[perf] desktop before/after static pages ...", flush=True)
            for p in off_pages:
                key = f"off{p}"
                results["desktop"][f"before:{p}"] = measure(cdp, PROD + p, desktop)
                results["desktop"][f"after:{p}"] = measure(cdp, bases["off"] + p, desktop)
                print("  ", p, results["desktop"][f"before:{p}"]["median"]["lcp_ms"], "->", results["desktop"][f"after:{p}"]["median"]["lcp_ms"], flush=True)

            print("[perf] desktop jobs sample/live + live home ...", flush=True)
            results["desktop"]["after-sample:/jobs/remote-rn/"] = measure(cdp, bases["sample"] + "/jobs/remote-rn/", desktop)
            results["desktop"]["after-live:/jobs/remote-rn/"] = measure(cdp, bases["live"] + "/jobs/remote-rn/", desktop)
            results["desktop"]["after-live:/"] = measure(cdp, bases["live"] + "/", desktop)
            results["desktop"]["after-sample:/tools/checker/"] = measure(cdp, bases["sample"] + "/tools/checker/", desktop)

            print("[perf] mobile ...", flush=True)
            for p in ["/", "/compacts/nlc/texas/"]:
                results["mobile"][f"before:{p}"] = measure(cdp, PROD + p, mobile)
                results["mobile"][f"after:{p}"] = measure(cdp, bases["off"] + p, mobile)
            results["mobile"]["after-sample:/jobs/remote-rn/"] = measure(cdp, bases["sample"] + "/jobs/remote-rn/", mobile)
            results["mobile"]["after-live:/jobs/remote-rn/"] = measure(cdp, bases["live"] + "/jobs/remote-rn/", mobile)
            results["mobile"]["after-live:/"] = measure(cdp, bases["live"] + "/", mobile)
            print("[perf] done", flush=True)
    finally:
        for srv, _base in servers.values():
            stop_srv(srv)
    results["duration_s"] = round(time.time() - started, 1)
    (EVID / "perf.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[perf] saved duration={results['duration_s']}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
