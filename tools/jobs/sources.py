# -*- coding: utf-8 -*-
"""Public source fetchers (Workday CXS, Greenhouse, Lever, Ashby, official pages).

Only public, unauthenticated endpoints are used. No captcha/login/rate-limit
bypass is attempted; transient 429/5xx responses are retried with bounded
backoff, while deterministic HTTP 403 responses are recorded as-is (status,
body and attempt) and never retried.
"""
import json
import os
import re
import time
import urllib.parse

from . import http_client

WORKDAY_GAP = 5.0


def sleep_gap(seconds=None):
    time.sleep(WORKDAY_GAP if seconds is None else seconds)


def workday_cxs_url(any_url):
    """Build the CXS job detail URL from a Workday job/apply URL."""
    u = urllib.parse.urlparse(any_url or "")
    parts = [p for p in u.path.split("/") if p]
    if len(parts) < 3 or not u.netloc:
        return None
    tenant = u.netloc.split(".")[0]
    site = parts[0]
    ext = parts[1:]
    if ext and ext[-1] == "apply":
        ext = ext[:-1]
    external_path = "/" + "/".join(ext)
    api = f"https://{u.netloc}/wday/cxs/{tenant}/{site}{external_path}"
    return api, tenant, site, external_path


def workday_list_url(host, tenant, site):
    return f"https://{host}/wday/cxs/{tenant}/{site}/jobs"


def fetch_cxs_detail(host, tenant, site, external_path, stats=None, retries=3,
                     delays=(15, 30, 45), sleep_ok=True):
    url = f"https://{host}/wday/cxs/{tenant}/{site}{external_path}"
    attempts = []
    out = None
    for i in range(retries + 1):
        r = http_client.fetch_once(url, accept="json", timeout=35,
                                   opener=None)
        if stats is not None:
            stats.record(r)
        attempts.append({"http_status": r["http_status"], "error": r["error"],
                         "fetched_at": r["fetched_at"]})
        out = r
        if r["http_status"] == 200:
            break
        # Retry transient failures only (matches http_client.fetch_retry).
        # HTTP 403 is deterministic: keep it as-is, never retry/sleep.
        transient = (r["http_status"] in (429, 500, 502, 503, 504)
                     or r["http_status"] is None)
        if transient and i < retries:
            if sleep_ok:
                time.sleep(delays[min(i, len(delays) - 1)])
            continue
        break
    out["attempts"] = attempts
    try:
        out["json"] = json.loads(out.get("body") or "null")
    except Exception:
        out["json"] = None
    return out


def fetch_workday_list(host, tenant, site, stats=None, limit=20, offset=0, search_text="",
                       sleep_ok=True):
    url = workday_list_url(host, tenant, site)
    payload = json.dumps({"appliedFacets": {}, "limit": limit, "offset": offset,
                          "searchText": search_text}).encode("utf-8")
    attempts = []
    out = None
    for i in range(3):
        r = http_client.fetch_once(url, accept="json", method="POST", data=payload,
                                   timeout=35)
        if stats is not None:
            stats.record(r)
        attempts.append({"http_status": r["http_status"], "error": r["error"],
                         "fetched_at": r["fetched_at"]})
        out = r
        if r["http_status"] == 200:
            break
        # Retry transient failures only; HTTP 403 is kept as-is without retry/sleep.
        transient = (r["http_status"] in (429, 500, 502, 503, 504)
                     or r["http_status"] is None)
        if transient and i < 2:
            if sleep_ok:
                time.sleep(15 * (i + 1))
            continue
        break
    out["attempts"] = attempts
    try:
        out["json"] = json.loads(out.get("body") or "null")
    except Exception:
        out["json"] = None
    return out


def fetch_greenhouse(slug, stats=None):
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    r = http_client.fetch_retry(url, accept="json", retries=1, delays=(5,), timeout=35)
    if stats is not None:
        stats.record(r)
    try:
        r["json"] = json.loads(r.get("body") or "null")
    except Exception:
        r["json"] = None
    return r


def fetch_lever(slug, stats=None):
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    r = http_client.fetch_retry(url, accept="json", retries=1, delays=(5,), timeout=35)
    if stats is not None:
        stats.record(r)
    try:
        r["json"] = json.loads(r.get("body") or "null")
    except Exception:
        r["json"] = None
    return r


def fetch_ashby(slug, stats=None):
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    r = http_client.fetch_retry(url, accept="json", retries=1, delays=(5,), timeout=35)
    if stats is not None:
        stats.record(r)
    try:
        r["json"] = json.loads(r.get("body") or "null")
    except Exception:
        r["json"] = None
    return r


def fetch_page(url, stats=None, retries=2, delays=(5, 10), timeout=30):
    r = http_client.fetch_retry(url, accept="html", retries=retries, delays=delays, timeout=timeout)
    if stats is not None:
        stats.record(r)
    return r


def extract_uhg_apply(body):
    m = re.search(r'<meta[^>]+name=["\']search-job-apply-url["\'][^>]+content=["\']([^"\']+)["\']', body or "", re.I)
    if not m:
        m = re.search(r'<meta[^>]+content=["\']([^"\']*jobapply\.ftl[^"\']+)["\'][^>]+name=["\']search-job-apply-url["\']', body or "", re.I)
    return m.group(1) if m else ""


def extract_oscar_embed(body):
    pats = [
        r'https://job-boards\.greenhouse\.io/embed/job_app\?for=oscar(?:&amp;|&)token=(\d+)',
        r'https?://job-boards\.greenhouse\.io/embed/job_app\?[^"\'\\\s<>]*token=(\d+)',
    ]
    for p in pats:
        m = re.search(p, body or "")
        if m:
            return f"https://job-boards.greenhouse.io/embed/job_app?for=oscar&token={m.group(1)}"
    return ""


def save_evidence(run_dir, subdir, key, ext, body):
    """Save a raw response under evidence/m51/<run_id>/<subdir>/ and return repo-relative path."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "__", key)
    d = os.path.join(run_dir, subdir)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"{safe}.{ext}")
    with open(p, "w", encoding="utf-8", errors="replace") as fh:
        fh.write(body or "")
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    rel = os.path.relpath(p, root)
    return rel.replace("\\", "/")


def allowed_hosts_for_source(src, jid=""):
    """Compute allowed official/apply hosts for a source."""
    fetch = src.get("fetch") or {}
    mode = fetch.get("mode")
    off, app = [], []
    url = src.get("official_careers_url") or ""
    host = urllib.parse.urlparse(url).netloc.lower()
    if mode in ("workday_phenom", "workday_native"):
        wd = fetch.get("workday") or {}
        app = [wd.get("host")]
        if mode == "workday_native":
            off = [wd.get("host")]
        else:
            off = [host] if host else []
            if host.startswith("www."):
                off.append(host[4:])
            # Newly discovered Workday postings on the CXS host must pass the
            # official-source whitelist while legacy Phenom URLs stay allowed.
            if wd.get("host"):
                off.append(wd["host"])
    elif mode == "official_taleo":
        off = ["careers.unitedhealthgroup.com"]
        app = ["uhg.taleo.net"]
    elif mode == "official_icims":
        off = [host] if host else []
        app = []
    elif mode == "greenhouse":
        off = ["boards-api.greenhouse.io", "job-boards.greenhouse.io", host] if host else ["boards-api.greenhouse.io", "job-boards.greenhouse.io"]
        off += list(src.get("official_hosts") or [])
        app = ["job-boards.greenhouse.io"]
    elif mode == "lever":
        off = ["api.lever.co", "jobs.lever.co"]
        app = ["jobs.lever.co"]
    elif mode == "ashby":
        off = ["api.ashbyhq.com", "jobs.ashbyhq.com"]
        app = ["jobs.ashbyhq.com"]
    elif mode == "direct_official":
        off = [host] if host else []
        app = [host] if host else []
    return {"official": sorted(set(h for h in off if h)), "apply": sorted(set(h for h in app if h))}
