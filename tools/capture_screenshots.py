#!/usr/bin/env python3
"""Capture 12 full-page screenshots and audit layout/interactions via Chrome CDP.

For six core pages, capture a 1440x900 desktop screenshot and a 390x844 mobile
emulation screenshot (deviceScaleFactor=2, mobile=True), all full-page. The
script also checks horizontal overflow inside the browser, exercises every
1-click preset on the home and checker pages, and writes
.tmp/screenshots/report.json.

Pure Python orchestration; screenshots come from a local Chrome instance over
the DevTools Protocol. No Node.js dependency.
"""

from __future__ import annotations

import base64
import functools
import http.server
import json
import os
import shutil
import socketserver
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "site" / "dist"
OUT_DIR = ROOT / ".tmp" / "screenshots"
PORT = int(os.environ.get("COMPACT_SHOT_CDP_PORT", "9333"))
CDP_URL = f"http://127.0.0.1:{PORT}"

PAGES = [
    {"name": "home", "path": "/", "interactive": True},
    {"name": "compact_nlc", "path": "/compacts/nlc/", "interactive": False},
    {"name": "compact_social_work", "path": "/compacts/social-work/", "interactive": False},
    {"name": "detail_nlc_ca", "path": "/compacts/nlc/california/", "interactive": False},
    {"name": "state_ca", "path": "/states/california/", "interactive": False},
    {"name": "checker", "path": "/tools/checker/", "interactive": True},
]

VIEWPORTS = {
    "desktop": {"width": 1440, "height": 900, "device_scale_factor": 1, "mobile": False},
    "mobile": {"width": 390, "height": 844, "device_scale_factor": 2, "mobile": True},
}

EXPECTED_PRESETS = {
    "tx-ca-nursing": {"type": "no", "terms": ["California", "not an NLC state"]},
    "ny-fl-psypact": {"type": "not-yet", "terms": ["New York", "not yet effective"]},
    "tx-co-counseling": {"type": "no", "terms": ["Texas", "not a member", "Colorado", "still implementing"]},
    "tx-fl-pt": {"type": "no", "terms": ["Florida", "not a PT Compact state"]},
    "ca-tx-medicine": {"type": "no", "terms": ["California", "not a member of IMLC"]},
    "oh-fl-social-work": {"type": "no", "terms": ["Florida", "not a member", "Ohio", "not yet issuing"]},
}


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):  # noqa: N802
        pass


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        # Chrome closes keep-alive sockets abruptly at session end; ignore those resets.
        import sys as _sys
        exc = _sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)

    def handle_error(self, request, client_address):
        # Chrome closes keep-alive sockets abruptly at session end; ignore those resets.
        import sys as _sys
        exc = _sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def start_server(directory: Path) -> tuple[ThreadingServer, threading.Thread, str]:
    handler = functools.partial(QuietHandler, directory=str(directory))
    server = ThreadingServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{port}"


def chrome_binary() -> str | None:
    candidates = [
        shutil.which("chrome"),
        shutil.which("google-chrome"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for path in candidates:
        if path and Path(path).exists():
            return path
    return None


def cdp_available(port: int = PORT) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


class ChromeSession:
    def __init__(self, port: int = PORT):
        self.port = port
        self.proc: subprocess.Popen[bytes] | None = None

    def __enter__(self) -> "ChromeSession":
        if cdp_available(self.port):
            return self
        binary = chrome_binary()
        if not binary:
            raise RuntimeError("Chrome or Edge is required for screenshot capture (CDP).")
        profile = ROOT / ".tmp" / "chrome-shots"
        if profile.exists():
            shutil.rmtree(profile, ignore_errors=True)
        profile.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            [
                binary,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--hide-scrollbars",
                f"--remote-debugging-port={self.port}",
                f"--user-data-dir={profile}",
                "--window-size=1440,900",
                "--force-device-scale-factor=1",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(40):
            time.sleep(0.5)
            if cdp_available(self.port):
                return self
        raise RuntimeError("Chrome started but the DevTools endpoint did not become reachable.")

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=10)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass


class CDP:
    def __init__(self, port: int = PORT):
        import requests
        import websocket  # type: ignore

        tabs = requests.get(f"http://127.0.0.1:{port}/json", timeout=10).json()
        pages = [t for t in tabs if t.get("type") == "page"]
        if not pages:
            raise RuntimeError("No browser page tab available")
        tab = pages[0]
        self.ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=90, suppress_origin=True)
        self.counter = 0
        self.call("Page.enable")
        self.call("Runtime.enable")

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict:
        self.counter += 1
        msg_id = self.counter
        self.ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == msg_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} failed: {msg['error']}")
                return msg.get("result", {})

    def evaluate(self, expression: str, await_promise: bool = False, by_value: bool = True) -> Any:
        res = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": by_value,
                "awaitPromise": await_promise,
            },
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    def set_viewport(self, vp: dict) -> None:
        self.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": vp["width"],
                "height": vp["height"],
                "deviceScaleFactor": vp["device_scale_factor"],
                "mobile": vp["mobile"],
                "screenWidth": vp["width"],
                "screenHeight": vp["height"],
            },
        )
        touch_params = {"enabled": bool(vp["mobile"])}
        if vp["mobile"]:
            touch_params["maxTouchPoints"] = 1
        self.call("Emulation.setTouchEmulationEnabled", touch_params)

    def navigate(self, url: str, expect_path: str, wait_checker: bool = False) -> None:
        self.call("Page.navigate", {"url": url})
        deadline = time.time() + 20
        ready = False
        while time.time() < deadline:
            time.sleep(0.15)
            try:
                state = self.evaluate("JSON.stringify({r:document.readyState,p:location.pathname,cr:document.documentElement.getAttribute('data-checker-ready')||''})")
                info = json.loads(state)
            except Exception:
                continue
            if info.get("r") == "complete" and info.get("p", "").startswith(expect_path):
                ready = True
                break
        if not ready:
            raise RuntimeError(f"Page did not load: {url}")
        if wait_checker:
            deadline = time.time() + 10
            while time.time() < deadline:
                time.sleep(0.1)
                cr = self.evaluate("document.documentElement.getAttribute('data-checker-ready') || ''")
                if cr in {"1", "error"}:
                    break
        time.sleep(0.35)

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass


INTERACTION_JS = r"""
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const form = document.querySelector("[data-checker]");
  if (!form) return { error: "no checker form" };
  const presets = Array.from(document.querySelectorAll("[data-preset]")).map(b => b.getAttribute("data-preset"));
  const results = [];
  for (const id of presets) {
    const btn = document.querySelector('[data-preset="' + id + '"]');
    btn.click();
    let last = null;
    for (let i = 0; i < 40; i++) {
      await sleep(40);
      const box = form.querySelector("[data-checker-result]");
      if (box && box.getAttribute("data-result-type") !== "idle") {
        last = {
          id,
          type: box.getAttribute("data-result-type"),
          verdict: (box.querySelector(".result-verdict") || {}).innerText || "",
          copy: (box.querySelector(".result-copy") || {}).innerText || "",
          links: Array.from(box.querySelectorAll("a")).map(a => a.getAttribute("href")),
          aria: box.getAttribute("aria-live") || ""
        };
        if (last.verdict) break;
      }
    }
    results.push(last || { id, type: "missing", verdict: "", copy: "", links: [] });
  }
  const first = document.querySelector('[data-preset="tx-ca-nursing"]');
  if (first) first.click();
  await sleep(100);
  document.documentElement.style.scrollBehavior = "auto";
  window.scrollTo(0, 0);
  await sleep(80);
  return { results, ready: document.documentElement.getAttribute("data-checker-ready") || "" };
})()
"""

OVERFLOW_JS = r"""
(() => {
  const doc = document.documentElement;
  const body = document.body;
  const inner = window.innerWidth;
  const docScroll = Math.max(doc.scrollWidth, body ? body.scrollWidth : 0);
  const offenders = [];
  if (docScroll > inner + 1) {
    const els = Array.from(document.querySelectorAll("body *"));
    for (const el of els) {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.right > inner + 1) {
        const cs = getComputedStyle(el);
        if (cs.position === "fixed") continue;
        let p = el.parentElement, clipped = false;
        while (p && p !== body) {
          const pcs = getComputedStyle(p);
          if (/(auto|scroll|hidden)/.test(pcs.overflowX + pcs.overflow)) { clipped = true; break; }
          p = p.parentElement;
        }
        if (clipped) continue;
        offenders.push({ tag: el.tagName.toLowerCase(), cls: String(el.className || "").slice(0, 80), right: Math.round(r.right) });
        if (offenders.length >= 8) break;
      }
    }
  }
  return {
    inner_width: inner,
    doc_client_width: doc.clientWidth,
    doc_scroll_width: docScroll,
    body_scroll_width: body ? body.scrollWidth : docScroll,
    overflow: docScroll > inner + 1,
    offenders
  };
})()
"""


def png_dimensions(data: bytes) -> tuple[int, int]:
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return w, h
    return 0, 0


def validate_interactions(raw: list[dict]) -> tuple[list[dict], bool]:
    checked = []
    all_ok = True
    for item in raw:
        exp = EXPECTED_PRESETS.get(item.get("id", ""), {})
        text = (item.get("verdict", "") + " " + item.get("copy", ""))
        terms_ok = all(term.lower() in text.lower() for term in exp.get("terms", []))
        ok = item.get("type") == exp.get("type") and terms_ok and bool(item.get("links"))
        all_ok = all_ok and ok
        checked.append(
            {
                "preset": item.get("id"),
                "result_type": item.get("type"),
                "expected_type": exp.get("type"),
                "verdict": item.get("verdict"),
                "links": item.get("links"),
                "passed": ok,
            }
        )
    return checked, all_ok


def capture() -> dict:
    if not (DIST / "index.html").exists():
        raise RuntimeError("site/dist/index.html is missing. Run python site/build.py first.")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "output_dir": str(OUT_DIR.resolve()),
        "screenshots": [],
        "interactions": {},
        "summary": {},
    }
    server, thread, base_url = start_server(DIST)
    try:
        with ChromeSession(PORT) as _session:
            cdp = CDP(PORT)
            try:
                for vp_name, vp in VIEWPORTS.items():
                    cdp.set_viewport(vp)
                    for page in PAGES:
                        url = base_url + page["path"]
                        cdp.navigate(url, page["path"], wait_checker=page["interactive"])
                        interaction_record = None
                        if page["interactive"]:
                            raw = cdp.evaluate(INTERACTION_JS, await_promise=True, by_value=True)
                            if not isinstance(raw, dict) or "results" not in raw:
                                raise RuntimeError(f"Interaction script failed on {page['name']}: {raw}")
                            checked, ok = validate_interactions(raw["results"])
                            interaction_record = {"preset_checks": checked, "all_passed": ok, "ready": raw.get("ready")}
                            report["interactions"].setdefault(page["name"], {})[vp_name] = {
                                "passed": ok,
                                "checks": [{"preset": c["preset"], "type": c["result_type"], "verdict": c["verdict"], "passed": c["passed"]} for c in checked],
                            }
                        # Always reset scroll before measuring/capturing so sticky headers render once at the top.
                        cdp.evaluate("document.documentElement.style.scrollBehavior='auto'; window.scrollTo(0,0);")
                        time.sleep(0.25)
                        overflow = cdp.evaluate(OVERFLOW_JS)
                        metrics = cdp.call("Page.getLayoutMetrics")
                        css_size = metrics.get("cssContentSize") or metrics.get("contentSize") or {}
                        css_w = int(round(float(css_size.get("width", vp["width"]))))
                        css_h = int(round(float(css_size.get("height", vp["height"]))))
                        shot = cdp.call(
                            "Page.captureScreenshot",
                            {
                                "format": "png",
                                "fromSurface": True,
                                "captureBeyondViewport": True,
                                "clip": {"x": 0, "y": 0, "width": css_w, "height": css_h, "scale": 1},
                            },
                        )
                        png = base64.b64decode(shot["data"])
                        img_w, img_h = png_dimensions(png)
                        filename = f"{page['name']}_{vp_name}.png"
                        out_path = OUT_DIR / filename
                        out_path.write_bytes(png)
                        entry = {
                            "name": f"{page['name']}_{vp_name}",
                            "page": page["name"],
                            "viewport": vp_name,
                            "path": page["path"],
                            "url": url,
                            "file": filename,
                            "absolute_path": str(out_path.resolve()),
                            "viewport_width": vp["width"],
                            "viewport_height": vp["height"],
                            "device_scale_factor": vp["device_scale_factor"],
                            "mobile": vp["mobile"],
                            "css_width": css_w,
                            "css_height": css_h,
                            "image_width": img_w,
                            "image_height": img_h,
                            "bytes": len(png),
                            "overflow": overflow,
                            "interactions_passed": (interaction_record["all_passed"] if interaction_record else None),
                        }
                        report["screenshots"].append(entry)
                        print(
                            f"[SHOT] {filename:<30} {img_w}x{img_h}px ({len(png)//1024} KB) "
                            f"overflow={'YES' if overflow.get('overflow') else 'no'} "
                            f"interactions={'PASS' if (interaction_record and interaction_record['all_passed']) else ('FAIL' if interaction_record else 'n/a')}"
                        )
            finally:
                cdp.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    shots = report["screenshots"]
    overflow_ok = all(not s["overflow"].get("overflow") for s in shots)
    interactions_flat = [v["passed"] for page in report["interactions"].values() for v in page.values()]
    interactions_ok = all(interactions_flat) if interactions_flat else False
    expected_names = [f"{p['name']}_{vp}" for p in PAGES for vp in VIEWPORTS]
    actual_names = [s["name"] for s in shots]
    report["summary"] = {
        "screenshots_expected": len(expected_names),
        "screenshots_captured": len(shots),
        "screenshots_complete": sorted(actual_names) == sorted(expected_names),
        "overflow_checks_passed": overflow_ok,
        "interaction_runs": len(interactions_flat),
        "interactions_all_passed": interactions_ok,
        "all_ok": sorted(actual_names) == sorted(expected_names) and overflow_ok and interactions_ok,
    }
    report_path = OUT_DIR / "report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nReport: {report_path}")
    print(f"Screenshots: {report['summary']['screenshots_captured']}/{report['summary']['screenshots_expected']} | overflow clear: {overflow_ok} | interactions: {interactions_ok}")
    if not report["summary"]["all_ok"]:
        return {"report": report, "ok": False}
    return {"report": report, "ok": True}


def main() -> int:
    try:
        result = capture()
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2
    if not result["ok"]:
        print("[FAIL] Screenshot or interaction audit did not pass. See report.json.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
