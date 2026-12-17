#!/usr/bin/env python3
"""Fetch and archive official Compact Index sources into .tmp/raw/.

Every archived file is a plain-text rendering of the official source: HTML pages
are reduced to visible (and expandable) DOM text, PDFs are text-extracted, and
plain-text datasets are stored as fetched. A manifest records HTTP status, final
URL, archive length and SHA-256 for each raw file.

Some official pages (PSYPACT's Cloudflare-protected site and its embedded
Venngage map, plus the Social Work Compact's embedded Datawrapper map) require a
real browser session. This script can drive a local Chrome instance through the
Chrome DevTools Protocol (CDP) on port 9222. If Chrome is not already listening,
it launches a non-headless Chrome with an isolated profile under .tmp/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from curl_cffi import requests
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / ".tmp" / "raw"
MANIFEST_PATH = RAW_DIR / "manifest.json"
CDP_PORT = int(os.environ.get("COMPACT_CDP_PORT", "9222"))

# ---------------------------------------------------------------------------
# Source catalog. One entry per archived raw_file used by data/*.json.
# `url` is the canonical official URL recorded in the manifest. `fetch_url`
# is only set when the canonical page embeds a third-party-rendered frame or
# dataset that must be read separately (PSYPACT map, SW map).
# ---------------------------------------------------------------------------
SOURCES: list[dict[str, Any]] = [
    # Nurse Licensure Compact (NLC)
    {"compact": "nlc", "raw_file": "nlc_home.txt", "url": "https://nursecompact.com/", "kind": "html", "method": "http"},
    {"compact": "nlc", "raw_file": "nlc_map.txt", "url": "https://nursecompact.com/maps/NewNurseCompactData.txt", "kind": "text", "method": "http"},
    {"compact": "nlc", "raw_file": "nlc_map_pdf.txt", "url": "https://nursecompact.com/files/NLC_Map.pdf", "kind": "pdf", "method": "http"},
    {"compact": "nlc", "raw_file": "nlc_apply.txt", "url": "https://nursecompact.com/how-it-works/applying-for-licensure.page", "kind": "html", "method": "http"},
    {"compact": "nlc", "raw_file": "nlc_faq.txt", "url": "https://nursecompact.com/FAQs.page", "kind": "html", "method": "http"},
    {"compact": "nlc", "raw_file": "nlc_about.txt", "url": "https://nursecompact.com/about.page", "kind": "html", "method": "http"},
    {"compact": "nlc", "raw_file": "nlc_commission.txt", "url": "https://nursecompact.com/about/commission.page", "kind": "html", "method": "http"},

    # PSYPACT (psypact.org redirects to psypact.gov behind a Cloudflare challenge)
    {"compact": "psypact", "raw_file": "psypact_home.txt", "url": "https://psypact.gov/", "kind": "html", "method": "cdp"},
    {"compact": "psypact", "raw_file": "psypact_about.txt", "url": "https://psypact.gov/page/About", "kind": "html", "method": "cdp"},
    {"compact": "psypact", "raw_file": "psypact_map.txt", "url": "https://psypact.gov/page/psypactmap", "kind": "html", "method": "cdp"},
    {
        "compact": "psypact",
        "raw_file": "psypact_map_infographic.txt",
        "url": "https://psypact.gov/page/psypactmap",
        "fetch_url": "https://infograph.venngage.com/pe/peHiumNqj4U?border=false",
        "kind": "html",
        "method": "cdp",
        "note": "Rendered text of the Venngage infographic embedded in the official PSYPACT Map/States page.",
    },
    {"compact": "psypact", "raw_file": "psypact_fees.txt", "url": "https://psypact.gov/page/fees", "kind": "html", "method": "cdp"},
    {"compact": "psypact", "raw_file": "psypact_appfaq.txt", "url": "https://psypact.gov/page/Application_FAQs", "kind": "html", "method": "cdp"},
    {"compact": "psypact", "raw_file": "psypact_renewals.txt", "url": "https://psypact.gov/page/PSYPACTRenewals", "kind": "html", "method": "cdp"},
    {"compact": "psypact", "raw_file": "psypact_telepsych.txt", "url": "https://psypact.gov/page/telepsychology", "kind": "html", "method": "cdp"},
    {"compact": "psypact", "raw_file": "psypact_temp.txt", "url": "https://psypact.gov/page/temporarypractice", "kind": "html", "method": "cdp"},
    {"compact": "psypact", "raw_file": "psypact_stateleg.txt", "url": "https://psypact.gov/page/statelegislation", "kind": "html", "method": "cdp"},

    # Counseling Compact
    {"compact": "counseling", "raw_file": "counseling_home.txt", "url": "https://counselingcompact.gov/", "kind": "html", "method": "http"},
    {"compact": "counseling", "raw_file": "counseling_map.txt", "url": "https://counselingcompact.gov/map/", "kind": "html", "method": "http"},
    {"compact": "counseling", "raw_file": "counseling_fees.txt", "url": "https://counselingcompact.gov/fees/", "kind": "html", "method": "http"},
    {"compact": "counseling", "raw_file": "counseling_faq.txt", "url": "https://counselingcompact.gov/faq-2/", "kind": "html", "method": "http"},
    {"compact": "counseling", "raw_file": "counseling_news.txt", "url": "https://counselingcompact.gov/news/", "kind": "html", "method": "http"},

    # Social Work Licensure Compact
    {"compact": "social-work", "raw_file": "sw_home.txt", "url": "https://swcompact.org/", "kind": "html", "method": "http"},
    {"compact": "social-work", "raw_file": "sw_map.txt", "url": "https://swcompact.org/compact-map/", "kind": "html", "method": "http"},
    {
        "compact": "social-work",
        "raw_file": "sw_compact_map_data.csv",
        "url": "https://swcompact.org/compact-map/",
        "kind": "text",
        "method": "datawrapper",
        "note": "Current dataset.csv behind the official Compact Map's embedded Datawrapper chart (chart EOrL2).",
    },
    {"compact": "social-work", "raw_file": "sw_jurisdictions.txt", "url": "https://swcompact.org/compact-jurisdictions/", "kind": "html", "method": "http"},
    {"compact": "social-work", "raw_file": "sw_commission.txt", "url": "https://swcompact.org/compact-commission/", "kind": "html", "method": "http"},
    {
        "compact": "social-work",
        "raw_file": "sw_news_35_states.txt",
        "url": "https://swcompact.org/2026/07/07/social-work-compact-enacted-in-35-states/",
        "kind": "html",
        "method": "http",
    },

    # Physical Therapy Compact
    {"compact": "pt", "raw_file": "pt_home.txt", "url": "https://ptcompact.org/", "kind": "html", "method": "http"},
    {"compact": "pt", "raw_file": "pt_map.txt", "url": "https://ptcompact.org/compact-map/", "kind": "html", "method": "http"},
    {"compact": "pt", "raw_file": "pt_process.txt", "url": "https://ptcompact.org/process-and-requirements/", "kind": "html", "method": "http"},
    {"compact": "pt", "raw_file": "pt_about.txt", "url": "https://ptcompact.org/about/", "kind": "html", "method": "http"},

    # Interstate Medical Licensure Compact (official site is imlcc.com, not imlcc.org)
    {"compact": "imlc", "raw_file": "imlc_home.txt", "url": "https://imlcc.com/", "kind": "html", "method": "http"},
    {"compact": "imlc", "raw_file": "imlc_apply.txt", "url": "https://imlcc.com/apply/", "kind": "html", "method": "http"},
    {"compact": "imlc", "raw_file": "imlc_cost.txt", "url": "https://imlcc.com/what-does-it-cost/", "kind": "html", "method": "http"},
    {
        "compact": "imlc",
        "raw_file": "imlc_map_js.txt",
        "url": "https://imlcc.com/wp-content/themes/thrive-skeleton-theme/extras/map/map.php?map.js",
        "kind": "text",
        "method": "http",
        "note": "State-by-state status data loaded by the official IMLC participation map.",
    },

    # -----------------------------------------------------------------------
    # Task 03: official state board licensure-by-endorsement / single-state
    # licensure pages for high-demand non-active states (CA, NY, FL, IL, MA).
    # Only official state government and state board domains are used.
    # -----------------------------------------------------------------------
    # California
    {"compact": "endorsement-ca", "raw_file": "endorse_ca_nlc.txt", "url": "https://www.rn.ca.gov/applicants/lic-end.shtml", "kind": "html", "method": "http"},
    {"compact": "endorsement-ca", "raw_file": "endorse_ca_nlc_fee.txt", "url": "https://www.rn.ca.gov/consumers/fees.shtml", "kind": "html", "method": "http"},
    {"compact": "endorsement-ca", "raw_file": "endorse_ca_psypact.txt", "url": "https://psychology.ca.gov/applicants/out_of_state_app.html", "kind": "html", "method": "http"},
    {"compact": "endorsement-ca", "raw_file": "endorse_ca_psypact_fee.txt", "url": "https://psychology.ca.gov/applicants/feeschedule_2026.html", "kind": "html", "method": "http"},
    {"compact": "endorsement-ca", "raw_file": "endorse_ca_counseling.txt", "url": "https://www.bbs.ca.gov/pdf/forms/lpc/lpc_app_oos_path_b.pdf", "kind": "pdf", "method": "http"},
    {"compact": "endorsement-ca", "raw_file": "endorse_ca_social-work.txt", "url": "https://www.bbs.ca.gov/pdf/forms/lcs/lcsapp_oos.pdf", "kind": "pdf", "method": "http"},
    {"compact": "endorsement-ca", "raw_file": "endorse_ca_bbs_lpcc.txt", "url": "https://www.bbs.ca.gov/applicants/lpcc", "kind": "html", "method": "http", "note": "Official California BBS LPCC page; out-of-state section lists Path A and Path B application forms."},
    {"compact": "endorsement-ca", "raw_file": "endorse_ca_bbs_lcsw.txt", "url": "https://www.bbs.ca.gov/applicants/lcsw", "kind": "html", "method": "http", "note": "Official California BBS LCSW page; out-of-state section lists Path A and Path B application forms."},
    {"compact": "endorsement-ca", "raw_file": "endorse_ca_bbs_fee.txt", "url": "https://www.bbs.ca.gov/pdf/publications/fee_reduction_faqs.pdf", "kind": "pdf", "method": "http", "note": "Official BBS temporary fee reduction FAQ effective July 1, 2026; shared by the California counseling and social work endorsement records."},
    {"compact": "endorsement-ca", "raw_file": "endorse_ca_pt.txt", "url": "https://ptbc.ca.gov/applicants/endorsement/fees.shtml", "kind": "html", "method": "http"},
    {"compact": "endorsement-ca", "raw_file": "endorse_ca_imlc.txt", "url": "https://www.mbc.ca.gov/Licensing/Physicians-and-Surgeons/Apply/Physicians-and-Surgeons-License/Fees.aspx", "kind": "html", "method": "http"},

    # New York (NYSED pages use a certificate chain that needs a real browser session)
    {"compact": "endorsement-ny", "raw_file": "endorse_ny_nlc.txt", "url": "https://www.op.nysed.gov/professions/registered-professional-nursing/endorsement-nursing-licenses", "kind": "html", "method": "cdp"},
    {"compact": "endorsement-ny", "raw_file": "endorse_ny_psypact.txt", "url": "https://www.op.nysed.gov/professions/psychology/license-requirements", "kind": "html", "method": "cdp"},
    {"compact": "endorsement-ny", "raw_file": "endorse_ny_counseling.txt", "url": "https://www.op.nysed.gov/professions/mental-health-counselors/license-requirements", "kind": "html", "method": "cdp"},
    {"compact": "endorsement-ny", "raw_file": "endorse_ny_social-work.txt", "url": "https://www.op.nysed.gov/professions/licensed-clinical-social-worker/license-requirements", "kind": "html", "method": "cdp"},
    {"compact": "endorsement-ny", "raw_file": "endorse_ny_pt.txt", "url": "https://www.op.nysed.gov/professions/physical-therapists/license-requirements", "kind": "html", "method": "cdp"},
    {"compact": "endorsement-ny", "raw_file": "endorse_ny_imlc.txt", "url": "https://www.op.nysed.gov/professions/physicians/license-requirements", "kind": "html", "method": "cdp"},

    # Florida
    {"compact": "endorsement-fl", "raw_file": "endorse_fl_counseling.txt", "url": "https://floridasmentalhealthprofessions.gov/licensed-mental-health-counselor/", "kind": "html", "method": "http"},
    {"compact": "endorsement-fl", "raw_file": "endorse_fl_social-work.txt", "url": "https://floridasmentalhealthprofessions.gov/licensed-clinical-social-worker/", "kind": "html", "method": "http"},
    {"compact": "endorsement-fl", "raw_file": "endorse_fl_pt.txt", "url": "https://floridasphysicaltherapy.gov/physical-therapist/", "kind": "html", "method": "http"},

    # Illinois
    {"compact": "endorsement-il", "raw_file": "endorse_il_nlc.txt", "url": "https://idfpr.illinois.gov/content/dam/soi/en/web/idfpr/forms/online/-041-registered-nurse-user-guide.pdf", "kind": "pdf", "method": "http"},
    {"compact": "endorsement-il", "raw_file": "endorse_il_counseling.txt", "url": "https://idfpr.illinois.gov/content/dam/soi/en/web/idfpr/renewals/apply/forms/pc.pdf", "kind": "pdf", "method": "http"},
    {"compact": "endorsement-il", "raw_file": "endorse_il_social-work.txt", "url": "https://idfpr.illinois.gov/content/dam/soi/en/web/idfpr/renewals/apply/forms/sw.pdf", "kind": "pdf", "method": "http"},
    {"compact": "endorsement-il", "raw_file": "endorse_il_pt.txt", "url": "https://idfpr.illinois.gov/content/dam/soi/en/web/idfpr/core/dpr/070-qualifications-for-licensure.pdf", "kind": "pdf", "method": "http"},

    # Massachusetts
    {"compact": "endorsement-ma", "raw_file": "endorse_ma_nlc.txt", "url": "https://www.mass.gov/how-to/apply-for-a-nursing-license-by-reciprocity", "kind": "html", "method": "http"},
    {"compact": "endorsement-ma", "raw_file": "endorse_ma_psypact.txt", "url": "https://www.mass.gov/doc/py-board-application-checklist-and-forms-2022-update/download", "kind": "pdf", "method": "http"},
    {"compact": "endorsement-ma", "raw_file": "endorse_ma_psypact_fee.txt", "url": "https://www.mass.gov/info-details/fees-and-license-renewal-schedules-for-psychologists", "kind": "html", "method": "http"},
    {"compact": "endorsement-ma", "raw_file": "endorse_ma_counseling.txt", "url": "https://www.mass.gov/info-details/fees-and-license-renewal-schedules-for-allied-mental-health", "kind": "html", "method": "http"},
    {"compact": "endorsement-ma", "raw_file": "endorse_ma_social-work.txt", "url": "https://www.mass.gov/info-details/fees-and-license-renewal-schedules-for-social-workers", "kind": "html", "method": "http"},
    {"compact": "endorsement-ma", "raw_file": "endorse_ma_pt.txt", "url": "https://www.mass.gov/info-details/fees-and-license-renewal-schedules-for-allied-health-professionals", "kind": "html", "method": "http"},
    {"compact": "endorsement-ma", "raw_file": "endorse_ma_imlc.txt", "url": "https://www.mass.gov/how-to/apply-for-my-physician-full-license", "kind": "html", "method": "http"},

    # Texas (BHEC publishes that Texas does not offer licensure by endorsement for LPCs)
    {"compact": "endorsement-tx", "raw_file": "endorse_tx_counseling.txt", "url": "https://bhec.texas.gov/texas-state-board-of-examiners-of-professional-counselors/applying-for-an-lpc-license/licensed-in-another-jurisdiction/", "kind": "html", "method": "http"},
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
    "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4",
    "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
}


def html_to_text(html: str) -> str:
    """Convert an HTML string to line-oriented plain text without breaking
    punctuation inside inline elements (e.g. ``<strong>$40</strong>,``).

    Hidden accordions remain in the DOM and are intentionally included, because
    official FAQ answers are often collapsed until a user clicks them.
    """
    from bs4 import NavigableString, Tag

    soup = BeautifulSoup(html, "lxml")

    def render(node: Any) -> str:
        if isinstance(node, NavigableString):
            return str(node)
        if not isinstance(node, Tag):
            return ""
        name = (node.name or "").lower()
        if name in {"script", "style", "noscript", "svg"}:
            return ""
        inner = "".join(render(child) for child in node.children)
        if name in BLOCK_TAGS:
            return "\n" + inner + "\n"
        return inner

    lines = [" ".join(line.split()) for line in render(soup).splitlines()]
    return "\n".join(line for line in lines if line).strip() + "\n"


def pdf_to_text(content: bytes, tmp_path: Path) -> str:
    tmp_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path.write_bytes(content)
    try:
        reader = PdfReader(str(tmp_path))
        pages = []
        for i, page in enumerate(reader.pages, 1):
            pages.append(f"--- PAGE {i} ---\n" + (page.extract_text() or ""))
        return "\n".join(pages).strip() + "\n"
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass


def http_get(url: str, timeout: int = 45) -> tuple[int, str, str, str, bytes]:
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            resp = requests.get(
                url,
                impersonate="chrome",
                timeout=timeout,
                allow_redirects=True,
                headers={"Accept": "text/html,application/xhtml+xml,application/json,text/plain,*/*;q=0.8"},
            )
            return resp.status_code, resp.url, resp.headers.get("content-type", ""), resp.text, resp.content
        except Exception as exc:  # network hiccup
            last_error = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"HTTP fetch failed for {url}: {last_error}")


# ---------------------------------------------------------------------------
# Minimal Chrome DevTools Protocol client (websocket-client is a dev-only pip
# dependency; it is not imported at module import time).
# ---------------------------------------------------------------------------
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


def cdp_available(port: int = CDP_PORT) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


class ChromeSession:
    def __init__(self, port: int = CDP_PORT):
        self.port = port
        self.proc: subprocess.Popen[bytes] | None = None

    def __enter__(self) -> "ChromeSession":
        if cdp_available(self.port):
            return self
        binary = chrome_binary()
        if not binary:
            raise RuntimeError(
                "Chrome/Edge is required for PSYPACT's Cloudflare-protected pages and "
                "rendered infographic frames. Install Chrome or start it with "
                f"--remote-debugging-port={self.port}."
            )
        profile = ROOT / ".tmp" / "chrome-profile"
        profile.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            [
                binary,
                f"--remote-debugging-port={self.port}",
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled",
                "--window-size=1280,900",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(30):
            time.sleep(1)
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


def cdp_fetch(url: str, port: int = CDP_PORT, wait_ready: int = 45) -> dict[str, Any]:
    """Navigate a real Chrome tab and return final DOM HTML plus metadata."""
    import json as _json
    import websocket  # type: ignore

    tabs = requests.get(f"http://127.0.0.1:{port}/json", timeout=10).json()
    pages = [t for t in tabs if t.get("type") == "page" and not str(t.get("url", "")).startswith("chrome://")]
    if not pages:
        raise RuntimeError("No debuggable page tab found in Chrome.")
    tab = pages[0]
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=50, suppress_origin=True)
    counter = 0

    def call(method: str, params: dict | None = None) -> dict:
        nonlocal counter
        counter += 1
        msg_id = counter
        ws.send(_json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        while True:
            msg = _json.loads(ws.recv())
            if msg.get("id") == msg_id:
                return msg

    try:
        call("Page.enable")
        call("Runtime.enable")
        call("Page.navigate", {"url": url})
        deadline = time.time() + wait_ready
        info = {"url": url, "title": "", "text": ""}
        stable = 0
        while time.time() < deadline:
            time.sleep(1.2)
            try:
                res = call(
                    "Runtime.evaluate",
                    {
                        "expression": "JSON.stringify({u:location.href,t:document.title,txt:document.body?document.body.innerText:'',ready:document.readyState})",
                        "returnByValue": True,
                    },
                )
                data = _json.loads(res.get("result", {}).get("result", {}).get("value") or "{}")
            except Exception:
                continue
            title = data.get("t", "")
            text = data.get("txt", "")
            info = {"url": data.get("u", url), "title": title, "text": text}
            blocked = any(marker in title for marker in ("Just a moment", "请稍候", "Attention Required"))
            if not blocked and data.get("ready") == "complete" and len(text) > 250:
                stable += 1
                if stable >= 2:
                    break
            else:
                stable = 0
        res = call("Runtime.evaluate", {"expression": "document.documentElement.outerHTML", "returnByValue": True})
        html = res.get("result", {}).get("result", {}).get("value") or ""
        if len(html) < 500:
            raise RuntimeError(f"CDP returned an unexpectedly short DOM for {url}")
        return {"status": 200, "final_url": info.get("url", url), "content_type": "text/html; browser DOM", "html": html}
    finally:
        ws.close()


def resolve_datawrapper_csv(map_page_url: str) -> tuple[str, str]:
    """Return (current dataset.csv URL, chart version) for the SW Compact map."""
    _, _, _, _, map_content = http_get(map_page_url)
    map_html = map_content.decode("utf-8", errors="replace")
    m = re.search(r"datawrapper\.dwcdn\.net/([A-Za-z0-9]+)/(\d+)/", map_html)
    if not m:
        m = re.search(r'datawrapper-chart-([A-Za-z0-9]+)', map_html)
        if not m:
            raise RuntimeError("Could not find the Datawrapper chart ID in the SW Compact map page.")
        chart_id = m.group(1)
        base = f"https://datawrapper.dwcdn.net/{chart_id}/1/"
    else:
        chart_id, version = m.group(1), m.group(2)
        base = f"https://datawrapper.dwcdn.net/{chart_id}/{version}/"
    # The iframe URL may itself be an old version whose HTML JS-redirects to the current one.
    for _ in range(4):
        status, final_url, ctype, text, content = http_get(base)
        if "dataset.csv" in final_url or "text/csv" in ctype:
            base = final_url
            break
        # Prefer redirects embedded in the fetched HTML over the request URL itself.
        mm = re.search(r"datawrapper\.dwcdn\.net/([A-Za-z0-9]+)/(\d+)/", text[:2000])
        if mm:
            candidate = f"https://datawrapper.dwcdn.net/{mm.group(1)}/{mm.group(2)}/"
            if candidate != base:
                base = candidate
                continue
        break
    version_match = re.search(r"/([A-Za-z0-9]+)/(\d+)/?$", base)
    version = version_match.group(2) if version_match else "current"
    csv_url = base.rstrip("/") + "/dataset.csv"
    return csv_url, version


def fetch_one(source: dict[str, Any], session: ChromeSession) -> tuple[dict[str, Any], bytes]:
    raw_file = source["raw_file"]
    method = source.get("method", "http")
    kind = source.get("kind", "html")
    url = source["url"]
    fetch_url = source.get("fetch_url", url)
    extra: dict[str, Any] = {}

    if method == "cdp":
        result = cdp_fetch(fetch_url, session.port)
        status = result["status"]
        final_url = result["final_url"]
        ctype = result["content_type"]
        content = result["html"].encode("utf-8")
        text = html_to_text(result["html"])
    elif method == "datawrapper":
        csv_url, version = resolve_datawrapper_csv(url)
        fetch_url = csv_url
        status, final_url, ctype, text, content = http_get(csv_url)
        extra["chart_version"] = version
    else:
        status, final_url, ctype, text, content = http_get(fetch_url)
        if kind == "html":
            text = html_to_text(text)
        elif kind == "pdf":
            text = pdf_to_text(content, ROOT / ".tmp" / "_download.pdf")

    raw_bytes = text.encode("utf-8")
    meta: dict[str, Any] = {
        "compact": source["compact"],
        "url": url,
        "fetch_url": fetch_url,
        "final_url": final_url,
        "http_status": status,
        "content_type": ctype,
        "method": method,
        "kind": kind,
        "fetched_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "text_length": len(text),
        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
    }
    if source.get("note"):
        meta["note"] = source["note"]
    meta.update(extra)
    return meta, raw_bytes


def fetch_all(only: list[str] | None = None, verbose: bool = True) -> dict[str, dict[str, Any]]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict[str, Any]] = {}
    if MANIFEST_PATH.exists():
        try:
            old = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            manifest = old.get("files", {})
        except Exception:
            manifest = {}

    selected = [s for s in SOURCES if not only or s["raw_file"] in only]
    with ChromeSession() as session:
        for source in selected:
            try:
                meta, raw_bytes = fetch_one(source, session)
            except Exception as exc:
                print(f"[FAIL] {source['raw_file']}: {exc}", file=sys.stderr)
                raise
            (RAW_DIR / source["raw_file"]).write_bytes(raw_bytes)
            manifest[source["raw_file"]] = meta
            if verbose:
                print(
                    f"[OK] {source['raw_file']:<32} status={meta['http_status']} "
                    f"len={meta['text_length']:>6} final={meta['final_url']}"
                )

    # Keep only entries that still exist on disk and were produced from known sources.
    known = {s["raw_file"] for s in SOURCES}
    manifest = {k: v for k, v in manifest.items() if k in known and (RAW_DIR / k).exists()}
    payload = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "raw_dir": ".tmp/raw",
        "source_count": len(manifest),
        "files": {k: manifest[k] for k in sorted(manifest)},
    }
    MANIFEST_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload["files"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch official compact sources into .tmp/raw/")
    parser.add_argument("--only", nargs="*", help="Archive only these raw_file names")
    args = parser.parse_args()
    files = fetch_all(only=args.only)
    print(f"Archived {len(files)} official sources into {RAW_DIR}")
    print(f"Manifest: {MANIFEST_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
