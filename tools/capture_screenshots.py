#!/usr/bin/env python3
"""Capture 18 full-page screenshots and audit layout/interactions via Chrome CDP.

For each configured page, capture a 1440x900 desktop screenshot and a 390x844
mobile emulation screenshot (deviceScaleFactor=2, mobile=True), all full-page.
The script also checks horizontal overflow inside the browser, exercises every
1-click preset on the home and checker pages, audits desktop data tables on all
table pages (including detail_nlc_ca, detail_counseling_tx and the two
California path-selector detail pages), and writes a report.json.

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
OUT_DIR = Path(os.environ.get("COMPACT_SHOT_OUT_DIR", str(ROOT / ".tmp" / "screenshots")))
PORT = int(os.environ.get("COMPACT_SHOT_CDP_PORT", "9333"))
CDP_URL = f"http://127.0.0.1:{PORT}"

PAGES = [
    {"name": "home", "path": "/", "interactive": True},
    {"name": "compact_nlc", "path": "/compacts/nlc/", "interactive": False},
    {"name": "compact_social_work", "path": "/compacts/social-work/", "interactive": False},
    {"name": "detail_nlc_ca", "path": "/compacts/nlc/california/", "interactive": False},
    {"name": "detail_counseling_tx", "path": "/compacts/counseling/texas/", "interactive": False},
    {"name": "detail_counseling_ca", "path": "/compacts/counseling/california/", "interactive": False},
    {"name": "detail_social_work_ca", "path": "/compacts/social-work/california/", "interactive": False},
    {"name": "detail_imlc_ca", "path": "/compacts/imlc/california/", "interactive": False},
    {"name": "state_ca", "path": "/states/california/", "interactive": False},
    {"name": "pricing", "path": "/pricing/", "interactive": False},
    {"name": "terms", "path": "/terms/", "interactive": False},
    {"name": "guide_ca_rn", "path": "/guides/california-rn-endorsement/", "interactive": False},
    {"name": "checker", "path": "/tools/checker/", "interactive": True},
    {
        "name": "checker_tx_ca_counseling",
        "path": "/tools/checker/?compact=counseling&home=TX&target=CA",
        "expect_path": "/tools/checker/",
        "wait_checker": True,
        "interactive": False,
        "expect_result": {
            "type": "no",
            "terms": [
                "Texas is not a member of the Counseling Compact",
                "Compare California LPCC application paths",
                "Path A and Path B",
                "bbs.ca.gov/applicants/lpcc",
            ],
            "forbid_terms": [".pdf", "/lcsw", "/pdf/forms"],
        },
    },
    {
        "name": "checker_oh_ca_social_work",
        "path": "/tools/checker/?compact=social-work&home=OH&target=CA",
        "expect_path": "/tools/checker/",
        "wait_checker": True,
        "interactive": False,
        "expect_result": {
            "type": "no",
            "terms": [
                "No pathway yet — California is not a member, and Ohio is not yet issuing",
                "Compare California LCSW application paths",
                "Path A and Path B",
                "bbs.ca.gov/applicants/lcsw",
            ],
            "forbid_terms": [".pdf", "/lpcc", "/pdf/forms"],
        },
    },
    {
        "name": "checker_ca_tx_counseling",
        "path": "/tools/checker/?compact=counseling&home=CA&target=TX",
        "expect_path": "/tools/checker/",
        "wait_checker": True,
        "interactive": False,
        "expect_result": {
            "type": "no",
            "terms": ["does not offer licensure by endorsement for LPCs", "bhec.texas.gov"],
        },
    },
    {
        "name": "checker_tx_ca_nursing",
        "path": "/tools/checker/?compact=nlc&home=TX&target=CA",
        "expect_path": "/tools/checker/",
        "wait_checker": True,
        "interactive": False,
        "expect_result": {
            "type": "no",
            "terms": ["California is not an NLC state", "rn.ca.gov"],
        },
    },
    {
        "name": "checker_same_state",
        "path": "/tools/checker/?compact=nlc&home=TX&target=TX",
        "expect_path": "/tools/checker/",
        "wait_checker": True,
        "interactive": False,
        "expect_result": {
            "type": "same_state",
            "terms": ["Same state selected"],
        },
    },
]

VIEWPORTS = {
    "desktop": {"width": 1440, "height": 900, "device_scale_factor": 1, "mobile": False},
    "mobile": {"width": 390, "height": 844, "device_scale_factor": 2, "mobile": True},
}

EXPECTED_PRESETS = {
    "tx-ca-nursing": {"type": "no", "terms": ["California", "not an NLC state"]},
    "ny-fl-psypact": {"type": "not-yet", "terms": ["New York", "not yet effective"]},
    "tx-co-counseling": {"type": "no", "terms": ["Texas is not a member of the Counseling Compact and does not offer licensure by endorsement for LPCs", "Colorado has enacted the Counseling Compact but is not yet issuing"]},
    "tx-fl-nursing": {"type": "yes", "terms": ["Texas", "Florida", "compact pathway may be available", "multistate license"]},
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
        exc = sys.exc_info()[1]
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
        profile = ROOT / ".tmp" / f"chrome-shots-{os.getpid()}-{int(time.time())}"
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

IMLC_SCENARIO_JS = r"""
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const form = document.querySelector("[data-checker]");
  if (!form) return { error: "no checker form" };
  const cSel = form.querySelector("[data-checker-compact]");
  const hSel = form.querySelector("[data-checker-home]");
  const tSel = form.querySelector("[data-checker-target]");
  const box = form.querySelector("[data-checker-result]");
  if (!cSel || !hSel || !tSel || !box) return { error: "missing checker controls" };
  const scenarios = [
    { id: "imlc-hi-tx", compact: "imlc", home: "HI", target: "TX" },
    { id: "imlc-tx-hi", compact: "imlc", home: "TX", target: "HI" }
  ];
  const results = [];
  for (const sc of scenarios) {
    cSel.value = sc.compact;
    hSel.value = sc.home;
    tSel.value = sc.target;
    form.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
    await sleep(140);
    results.push({
      id: sc.id,
      compact: cSel.value,
      home: hSel.value,
      target: tSel.value,
      type: box.getAttribute("data-result-type") || "",
      verdict: (box.querySelector(".result-verdict") || {}).innerText || "",
      copy: (box.querySelector(".result-copy") || {}).innerText || "",
      note: (box.querySelector(".result-note") || {}).innerText || "",
      links: Array.from(box.querySelectorAll("a")).map(a => a.getAttribute("href"))
    });
  }
  const first = document.querySelector('[data-preset="tx-ca-nursing"]');
  if (first) first.click();
  await sleep(100);
  document.documentElement.style.scrollBehavior = "auto";
  window.scrollTo(0, 0);
  await sleep(60);
  return { results };
})()
"""

DEEP_LINK_JS = r"""
(() => {
  const box = document.querySelector("[data-checker-result]");
  if (!box) return { error: "no result container" };
  return {
    type: box.getAttribute("data-result-type") || "",
    text: box.innerText || "",
    links: Array.from(box.querySelectorAll("a")).map(a => a.getAttribute("href") || ""),
    html: box.innerHTML || ""
  };
})()
"""


STYLE_CHECK_JS = r"""
(() => {
  function parseColor(bg) {
    const m = String(bg || "").match(/rgba?\(([^)]+)\)/i);
    if (!m) return null;
    const parts = m[1].split(",").map(x => parseFloat(x.trim()));
    if (parts.length < 3 || parts.some(x => Number.isNaN(x))) return null;
    const a = parts.length >= 4 ? parts[3] : 1;
    return { r: parts[0], g: parts[1], b: parts[2], a: a, raw: bg };
  }
  const checks = [];
  const legend = document.querySelector('.map-legend [class*="sw-pending"]');
  if (legend) {
    const cs = getComputedStyle(legend);
    checks.push({
      kind: "map_legend_pending",
      selector: '.map-legend .sw-pending_legislation',
      className: String(legend.className || ""),
      backgroundColor: cs.backgroundColor,
      color: parseColor(cs.backgroundColor)
    });
  }
  const seg = document.querySelector('.stacked-bar [class*="seg-pending"]');
  if (seg) {
    const cs = getComputedStyle(seg);
    checks.push({
      kind: "home_bar_pending",
      selector: '.stacked-bar .seg-pending_legislation',
      className: String(seg.className || ""),
      backgroundColor: cs.backgroundColor,
      color: parseColor(cs.backgroundColor)
    });
  }
  return checks;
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


HOME_MOBILE_METRICS_JS = r"""
(() => {
  const form = document.querySelector("[data-checker]");
  const h1 = document.querySelector("h1");
  const submit = form ? form.querySelector('button[type="submit"]') : null;
  const rect = (el) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { top: Math.round(r.top * 10) / 10, bottom: Math.round(r.bottom * 10) / 10, height: Math.round(r.height * 10) / 10 };
  };
  const submitRect = rect(submit);
  const formRect = rect(form);
  return {
    viewport_height: window.innerHeight,
    scroll_y: Math.round(window.scrollY || 0),
    h1: rect(h1),
    checker_form: formRect,
    checker_form_top: formRect ? formRect.top : null,
    submit: submitRect,
    submit_bottom: submitRect ? submitRect.bottom : null,
    first_screen_ok: !!(submitRect && submitRect.bottom <= window.innerHeight)
  };
})()
"""


TABLE_AUDIT_JS = r"""
(() => {
  const tables = Array.from(document.querySelectorAll(".data-table"));
  const result = {
    tables: tables.length,
    cell_notes_checked: 0,
    cells_checked: 0,
    cell_note_violations: [],
    boundary_violations: [],
    scroll_checks: [],
    scroll_violations: []
  };
  for (const table of tables) {
    for (const note of Array.from(table.querySelectorAll(".cell-note"))) {
      result.cell_notes_checked += 1;
      const ws = getComputedStyle(note).whiteSpace;
      if (ws !== "normal") {
        if (result.cell_note_violations.length < 10) {
          result.cell_note_violations.push({
            text: String(note.textContent || "").trim().slice(0, 60),
            whiteSpace: ws
          });
        }
      }
    }
    for (const td of Array.from(table.querySelectorAll("td"))) {
      const tdRect = td.getBoundingClientRect();
      if (tdRect.width <= 0) continue;
      result.cells_checked += 1;
      for (const el of Array.from(td.querySelectorAll("*"))) {
        const r = el.getBoundingClientRect();
        if (r.width === 0 && r.height === 0) continue;
        if (r.right > tdRect.right + 2) {
          if (result.boundary_violations.length < 10) {
            result.boundary_violations.push({
              tag: el.tagName.toLowerCase(),
              cls: String(el.className || "").slice(0, 80),
              text: String(el.textContent || "").trim().slice(0, 60),
              right: Math.round(r.right * 10) / 10,
              td_right: Math.round(tdRect.right * 10) / 10,
              excess: Math.round((r.right - tdRect.right) * 10) / 10
            });
          }
        }
      }
    }
  }
  for (const sc of Array.from(document.querySelectorAll(".table-scroll"))) {
    const sw = sc.scrollWidth, cw = sc.clientWidth;
    const panel = sc.closest(".table-panel") || sc.parentElement;
    const heading = panel ? (panel.querySelector("h2, h3") || {}).textContent || "" : "";
    const item = {
      heading: String(heading).trim().slice(0, 80),
      scroll_width: sw,
      client_width: cw
    };
    result.scroll_checks.push(item);
    if (sw > cw + 1) {
      if (result.scroll_violations.length < 10) {
        result.scroll_violations.push(item);
      }
    }
  }
  return result;
})()
"""


def png_dimensions(data: bytes) -> tuple[int, int]:
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return w, h
    return 0, 0


def validate_table_audit(raw: dict | None, page_name: str) -> dict | None:
    if not isinstance(raw, dict):
        return None
    tables = int(raw.get("tables", 0))
    if tables <= 0:
        return None
    note_bad = raw.get("cell_note_violations") or []
    boundary_bad = raw.get("boundary_violations") or []
    scroll_bad = raw.get("scroll_violations") or []
    scroll_checks = raw.get("scroll_checks") or []
    entry = {
        "page": page_name,
        "viewport": "desktop",
        "width": 1440,
        "tables": tables,
        "cells_checked": int(raw.get("cells_checked", 0)),
        "cell_notes_checked": int(raw.get("cell_notes_checked", 0)),
        "cell_note_white_space_normal": len(note_bad) == 0,
        "cell_note_violations": note_bad,
        "td_child_inside_boundary": len(boundary_bad) == 0,
        "boundary_violations": boundary_bad,
        "table_scroll_within_viewport": len(scroll_bad) == 0,
        "scroll_checks": scroll_checks,
        "scroll_violations": scroll_bad,
        "passed": len(note_bad) == 0 and len(boundary_bad) == 0 and len(scroll_bad) == 0,
    }
    return entry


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


EXPECTED_IMLC_SCENARIOS = {
    "imlc-hi-tx": {
        "type_not": "yes",
        "terms": ["hawaii", "non-spl", "cannot serve as state of principal license", "letter of qualification"],
        "links": ["/compacts/imlc/hawaii/", "/compacts/imlc/texas/", "/compacts/imlc/"],
    },
    "imlc-tx-hi": {
        "type": "yes",
        "terms": ["hawaii", "cannot serve as your state of principal license", "state of principal license", "letter of qualification"],
        "links": ["/compacts/imlc/texas/", "/compacts/imlc/hawaii/", "/compacts/imlc/"],
    },
}


def validate_imlc_scenarios(raw: list[dict]) -> tuple[list[dict], bool]:
    checked = []
    all_ok = True
    for item in raw:
        sid = item.get("id", "")
        exp = EXPECTED_IMLC_SCENARIOS.get(sid, {})
        text = " ".join(str(item.get(k, "")) for k in ("verdict", "copy", "note"))
        lower = text.lower()
        terms_ok = all(term.lower() in lower for term in exp.get("terms", []))
        if "type_not" in exp:
            type_ok = item.get("type") != exp["type_not"] and item.get("type") in ("no", "not-yet")
            expected_type = "not yes (no / not-yet)"
        else:
            type_ok = item.get("type") == exp.get("type")
            expected_type = exp.get("type")
        links = item.get("links") or []
        links_ok = all(link in links for link in exp.get("links", []))
        ok = bool(exp) and type_ok and terms_ok and links_ok
        all_ok = all_ok and ok
        checked.append(
            {
                "scenario": sid,
                "type": item.get("type"),
                "expected_type": expected_type,
                "verdict": item.get("verdict"),
                "copy": item.get("copy"),
                "note": item.get("note"),
                "links": links,
                "terms_ok": terms_ok,
                "links_ok": links_ok,
                "passed": ok,
            }
        )
    return checked, all_ok and len(raw) == len(EXPECTED_IMLC_SCENARIOS)


def validate_style_checks(raw_checks: list[dict]) -> tuple[list[dict], bool]:
    checked = []
    all_ok = True
    for item in raw_checks or []:
        color = item.get("color") or {}
        r = float(color.get("r", 0))
        g = float(color.get("g", 0))
        b = float(color.get("b", 0))
        a = float(color.get("a", 0))
        non_transparent = a > 0
        not_white = not (r >= 245 and g >= 245 and b >= 245)
        is_pending_purple = abs(r - 79) <= 1 and abs(g - 70) <= 1 and abs(b - 229) <= 1 and a == 1
        ok = non_transparent and not_white and is_pending_purple
        all_ok = all_ok and ok
        checked.append(
            {
                "kind": item.get("kind"),
                "selector": item.get("selector"),
                "className": item.get("className"),
                "backgroundColor": item.get("backgroundColor"),
                "non_transparent": non_transparent,
                "not_white": not_white,
                "is_pending_purple": is_pending_purple,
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
        "imlc_scenarios": [],
        "style_checks": [],
        "table_audit": [],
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
                        cdp.navigate(url, page.get("expect_path", page["path"]), wait_checker=page.get("wait_checker", page["interactive"]))
                        if page.get("expect_result"):
                            deep_raw = cdp.evaluate(DEEP_LINK_JS) or {}
                            deep_text = (str(deep_raw.get("text", "")) + " " + " ".join(deep_raw.get("links", []))).lower()
                            exp = page["expect_result"]
                            terms_ok = all(term.lower() in deep_text for term in exp.get("terms", []))
                            forbid_hits = [term for term in exp.get("forbid_terms", []) if term.lower() in deep_text]
                            forbid_ok = not forbid_hits
                            deep_ok = deep_raw.get("type") == exp.get("type") and terms_ok and forbid_ok
                            report.setdefault("deep_links", []).append({
                                "page": page["name"],
                                "viewport": vp_name,
                                "path": page["path"],
                                "result_type": deep_raw.get("type"),
                                "expected_type": exp.get("type"),
                                "links": deep_raw.get("links", []),
                                "text": deep_raw.get("text", ""),
                                "terms_ok": terms_ok,
                                "forbid_terms": exp.get("forbid_terms", []),
                                "forbid_hits": forbid_hits,
                                "forbid_ok": forbid_ok,
                                "passed": deep_ok,
                            })
                        style_checked, style_ok = validate_style_checks(cdp.evaluate(STYLE_CHECK_JS) or [])
                        if style_checked:
                            report["style_checks"].append(
                                {"page": page["name"], "viewport": vp_name, "checks": style_checked, "passed": style_ok}
                            )
                        home_mobile_metrics = None
                        if page["name"] == "home" and vp_name == "mobile":
                            home_mobile_metrics = cdp.evaluate(HOME_MOBILE_METRICS_JS)
                            report["home_mobile_metrics"] = home_mobile_metrics
                        interaction_record = None
                        if page["interactive"]:
                            raw = cdp.evaluate(INTERACTION_JS, await_promise=True, by_value=True)
                            if not isinstance(raw, dict) or "results" not in raw:
                                raise RuntimeError(f"Interaction script failed on {page['name']}: {raw}")
                            checked, ok = validate_interactions(raw["results"])
                            imlc_raw = cdp.evaluate(IMLC_SCENARIO_JS, await_promise=True, by_value=True)
                            if not isinstance(imlc_raw, dict) or "results" not in imlc_raw:
                                raise RuntimeError(f"IMLC scenario script failed on {page['name']}: {imlc_raw}")
                            imlc_checked, imlc_ok = validate_imlc_scenarios(imlc_raw["results"])
                            for item in imlc_checked:
                                entry = {"page": page["name"], "viewport": vp_name}
                                entry.update(item)
                                report["imlc_scenarios"].append(entry)
                            interaction_record = {
                                "preset_checks": checked,
                                "imlc_checks": imlc_checked,
                                "all_passed": ok and imlc_ok,
                                "ready": raw.get("ready"),
                            }
                            report["interactions"].setdefault(page["name"], {})[vp_name] = {
                                "passed": ok and imlc_ok,
                                "checks": [{"preset": c["preset"], "type": c["result_type"], "verdict": c["verdict"], "passed": c["passed"]} for c in checked],
                                "imlc_passed": imlc_ok,
                                "imlc_scenarios": [
                                    {
                                        "scenario": c["scenario"],
                                        "type": c["type"],
                                        "expected_type": c["expected_type"],
                                        "verdict": c["verdict"],
                                        "links": c["links"],
                                        "passed": c["passed"],
                                    }
                                    for c in imlc_checked
                                ],
                            }
                        # Always reset scroll before measuring/capturing so sticky headers render once at the top.
                        cdp.evaluate("document.documentElement.style.scrollBehavior='auto'; window.scrollTo(0,0);")
                        time.sleep(0.25)
                        overflow = cdp.evaluate(OVERFLOW_JS)
                        table_audit = None
                        if vp_name == "desktop":
                            table_audit = validate_table_audit(cdp.evaluate(TABLE_AUDIT_JS), page["name"])
                            if table_audit is not None:
                                report["table_audit"].append(table_audit)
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
                            "table_audit_passed": (table_audit["passed"] if table_audit else None),
                            "interactions_passed": (interaction_record["all_passed"] if interaction_record else None),
                            "home_mobile_metrics": home_mobile_metrics,
                        }
                        report["screenshots"].append(entry)
                        print(
                            f"[SHOT] {filename:<30} {img_w}x{img_h}px ({len(png)//1024} KB) "
                            f"overflow={'YES' if overflow.get('overflow') else 'no'} "
                            f"table_audit={'PASS' if (table_audit and table_audit['passed']) else ('FAIL' if table_audit else 'n/a')} "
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
    imlc_flat = [s["passed"] for s in report["imlc_scenarios"]]
    imlc_ok = bool(imlc_flat) and all(imlc_flat) and len(imlc_flat) == len(EXPECTED_IMLC_SCENARIOS) * sum(1 for p in PAGES if p["interactive"]) * len(VIEWPORTS)
    style_flat = [c["passed"] for block in report["style_checks"] for c in block["checks"]]
    legend_kinds = {c["kind"] for block in report["style_checks"] for c in block["checks"]}
    style_ok = bool(style_flat) and all(style_flat) and "map_legend_pending" in legend_kinds
    expected_names = [f"{p['name']}_{vp}" for p in PAGES for vp in VIEWPORTS]
    actual_names = [s["name"] for s in shots]
    table_audits = report["table_audit"]
    audited_pages = {a["page"] for a in table_audits}
    required_table_pages = {
        "compact_nlc", "compact_social_work", "detail_nlc_ca", "detail_counseling_tx",
        "detail_counseling_ca", "detail_social_work_ca", "detail_imlc_ca", "state_ca",
        "pricing", "checker",
    }
    table_audit_ok = (
        bool(table_audits)
        and all(a["passed"] for a in table_audits)
        and required_table_pages <= audited_pages
        and any(a["page"] == "state_ca" and a["tables"] > 0 and a["cell_notes_checked"] > 0 for a in table_audits)
        and any(a["page"] == "detail_nlc_ca" and a["tables"] > 0 for a in table_audits)
        and any(a["page"] == "detail_counseling_tx" and a["tables"] > 0 for a in table_audits)
        and any(a["page"] == "detail_counseling_ca" and a["tables"] > 0 for a in table_audits)
        and any(a["page"] == "detail_social_work_ca" and a["tables"] > 0 for a in table_audits)
    )
    table_notes_checked = sum(a["cell_notes_checked"] for a in table_audits)
    table_cells_checked = sum(a["cells_checked"] for a in table_audits)
    home_metrics = report.get("home_mobile_metrics") or {}
    home_first_screen_ok = bool(home_metrics.get("first_screen_ok"))
    deep_links = report.get("deep_links", [])
    deep_links_ok = bool(deep_links) and all(d["passed"] for d in deep_links) and len(deep_links) == 5 * len(VIEWPORTS)
    report["summary"] = {
        "screenshots_expected": len(expected_names),
        "screenshots_captured": len(shots),
        "screenshots_complete": sorted(actual_names) == sorted(expected_names),
        "overflow_checks_passed": overflow_ok,
        "table_audits_run": len(table_audits),
        "table_audit_pages": sorted(audited_pages),
        "table_cells_checked": table_cells_checked,
        "table_cell_notes_checked": table_notes_checked,
        "table_audit_all_passed": table_audit_ok,
        "interaction_runs": len(interactions_flat),
        "interactions_all_passed": interactions_ok,
        "imlc_scenarios_checked": len(imlc_flat),
        "imlc_scenarios_all_passed": imlc_ok,
        "style_checks_checked": len(style_flat),
        "style_checks_all_passed": style_ok,
        "style_checks_kinds": sorted(legend_kinds),
        "home_mobile_checker_form_top": home_metrics.get("checker_form_top"),
        "home_mobile_submit_bottom": home_metrics.get("submit_bottom"),
        "home_mobile_first_screen_ok": home_first_screen_ok,
        "deep_links_checked": len(deep_links),
        "deep_links_all_passed": deep_links_ok,
        "all_ok": sorted(actual_names) == sorted(expected_names) and overflow_ok and table_audit_ok and interactions_ok and imlc_ok and style_ok and home_first_screen_ok and deep_links_ok,
    }
    report_path = OUT_DIR / "report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nReport: {report_path}")
    print(f"Screenshots: {report['summary']['screenshots_captured']}/{report['summary']['screenshots_expected']} | overflow clear: {overflow_ok} | table audit: {table_audit_ok} ({len(table_audits)} pages, {table_notes_checked} notes, {table_cells_checked} cells) | interactions: {interactions_ok} | IMLC DOM scenarios: {imlc_ok} ({len(imlc_flat)}) | style checks: {style_ok} ({len(style_flat)}) | home 390 first screen: {home_first_screen_ok} (form top {home_metrics.get('checker_form_top')}, submit bottom {home_metrics.get('submit_bottom')})")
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
