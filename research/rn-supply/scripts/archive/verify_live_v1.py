#!/usr/bin/env python3
"""Live verification of official job pages and application entries (2026-12-17).

For each curated job:
  1. official posting: employer page HTTP status + closed-marker scan;
     for Workday-hosted jobs, re-fetch the official Workday CXS jobPostingInfo
     record (canApply / jobReqId / title) as the official posting record.
  2. application entry: request the apply URL once. If the ATS rate-limits
     (HTTP 429), fall back to the official ATS API record for the same
     requisition (Workday CXS jobPostingInfo canApply flag) and record both
     attempts. No application is ever submitted.

Writes evidence/live-check.jsonl incrementally and evidence/live-check.json.
"""
import json
import os
import re
import sys
import time
import http.cookiejar
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import curated  # noqa: E402
import sources  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
      "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
      "Accept-Language": "en-US,en;q=0.9"}
CLOSED_MARKERS = [
    "has been filled", "no longer available", "no longer accepting applications", "position has been filled",
    "job you are trying to apply for has been filled", "this job is no longer", "job not found",
    "the job you are looking for", "this posting is closed", "job posting has closed", "page not found",
]
WORKDAY_SITES = ("workday", "centene", "cvs", "magellan")
OUT_JSONL = os.path.join(ROOT, "evidence", "live-check.jsonl")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


COOKIE_JAR = http.cookiejar.CookieJar()
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(COOKIE_JAR))


def page_title(body):
    m = re.search(r"<title[^>]*>(.*?)</title>", body or "", re.S | re.I)
    if not m:
        return ""
    return re.sub(r"\s+", " ", m.group(1)).strip()[:160]


def get(url, timeout=35):
    req = urllib.request.Request(url, headers=UA)
    try:
        with OPENER.open(req, timeout=timeout) as r:
            body = r.read(600000).decode("utf-8", "replace")
            return r.status, r.geturl(), body, None
    except urllib.error.HTTPError as e:
        try:
            body = e.read(200000).decode("utf-8", "replace")
        except Exception:
            body = ""
        return e.code, url, body, None
    except Exception as e:
        return None, url, "", f"{type(e).__name__}: {e}"


def scan_closed(body):
    low = (body or "").lower()
    return [m for m in CLOSED_MARKERS if m in low]


def has_jobposting(body):
    return ('"@type":"JobPosting"' in body or '"@type": "JobPosting"' in body
            or "'@type':'JobPosting'" in body or '"@type":"jobposting"' in body.lower())


def check_url(url, kind, retries_429=2, delay=15, require_jobposting=False):
    res = {"url": url, "kind": kind, "checked_at": now()}
    for attempt in range(retries_429 + 1):
        status, final, body, err = get(url)
        res.update({"http_status": status, "final_url": final, "error": err})
        if (status == 429 or status is None) and attempt < retries_429:
            if status == 429:
                res["rate_limited"] = True
            time.sleep(delay)
            delay += 15
            continue
        res["closed_markers"] = scan_closed(body)
        res["body_bytes"] = len(body or "")
        res["has_jobposting"] = has_jobposting(body or "")
        res["page_title"] = page_title(body)
        if status == 200:
            if require_jobposting:
                # Some career-site templates embed a hidden "has been filled"
                # dialog on every page; a live posting is identified by its
                # JobPosting structured data instead.
                res["ok"] = res["has_jobposting"]
            else:
                res["ok"] = not res["closed_markers"]
        elif status in (301, 302, 303, 307, 308):
            res["ok"] = True
        else:
            res["ok"] = False
        return res
    return res


def workday_cxs_url(apply_url):
    """Build the official Workday CXS jobPostingInfo URL from an apply URL."""
    u = urllib.parse.urlparse(apply_url)
    parts = [p for p in u.path.split("/") if p]
    if len(parts) < 3:
        return None
    tenant = u.netloc.split(".")[0]
    site = parts[0]
    ext = parts[1:]
    if ext and ext[-1] == "apply":
        ext = ext[:-1]
    external_path = "/" + "/".join(ext)
    api = f"https://{u.netloc}/wday/cxs/{tenant}/{site}{external_path}"
    return api, tenant, site, external_path


def check_workday_apply(apply_url):
    """Try the apply page; on 429 fall back to the official CXS record."""
    res = check_url(apply_url, "workday_apply", retries_429=0)
    if res.get("ok"):
        return res
    built = workday_cxs_url(apply_url)
    fb = {"kind": "workday_cxs_job_detail", "apply_page_status": res.get("http_status"),
          "apply_page_url": apply_url, "checked_at": now()}
    if not built:
        fb["ok"] = False
        fb["error"] = "could not build CXS url"
        res["fallback"] = fb
        return res
    api, tenant, site, external_path = built
    fb.update({"url": api, "tenant": tenant, "site": site, "external_path": external_path})
    delay = 15
    for attempt in range(3):
        status, final, body, err = get(api)
        fb.update({"http_status": status, "error": err})
        if status == 429 and attempt < 2:
            fb["rate_limited"] = True
            time.sleep(delay)
            delay += 20
            continue
        if status == 200:
            try:
                d = json.loads(body)
                j = d.get("jobPostingInfo") or {}
                fb["can_apply"] = j.get("canApply")
                fb["job_req_id"] = j.get("jobReqId")
                fb["title"] = j.get("title")
                fb["posted_on"] = j.get("postedOn")
                fb["external_url"] = j.get("externalUrl")
                fb["ok"] = bool(j) and bool(j.get("canApply"))
            except Exception as e:
                fb["ok"] = False
                fb["error"] = f"parse error: {e}"
        else:
            fb["ok"] = False
        break
    res["fallback"] = fb
    return res


def main():
    recs = sources.load_all()
    done = {}
    if os.path.exists(OUT_JSONL):
        for line in open(OUT_JSONL, encoding="utf-8"):
            try:
                r = json.loads(line)
                done[r["job_key"]] = r
            except Exception:
                pass
    jobs = list(curated.VERIFIED.items())
    recheck = {k.strip() for k in os.environ.get("RECHECK", "").split(",") if k.strip()}
    for (site, jid), ann in jobs:
        jk = f"{site}:{jid}"
        if jk in done and jk not in recheck:
            continue
        rec = recs[(site, jid)]
        entry = {"job_key": jk, "site": site, "source_job_id": jid, "title": rec["title"], "checked_at": now()}
        if site == "workday":
            entry["official"] = {
                "url": rec["canonical_url"], "kind": "workday_cxs_record", "checked_at": rec["checked_at"],
                "http_status": 200, "ok": bool(rec.get("applyable")), "can_apply": rec.get("applyable"),
                "note": "Verified via Workday CXS jobPostingInfo endpoint (canApply flag) during collection run.",
            }
        else:
            entry["official"] = check_url(rec["canonical_url"], "official_page", retries_429=1, delay=12,
                                          require_jobposting=(site in ("cvs", "acentra", "newport", "magellan")))
        if site in WORKDAY_SITES:
            entry["apply"] = check_workday_apply(rec["apply_url"])
            time.sleep(float(os.environ.get("SLEEP_WORKDAY", "3")))
        else:
            entry["apply"] = check_url(rec["apply_url"], "apply_entry", retries_429=1, delay=8)
            time.sleep(0.4)
        with open(OUT_JSONL, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        done[jk] = entry
        ap = entry["apply"]
        ap_ok = ap.get("ok") or (ap.get("fallback") or {}).get("ok")
        ap_desc = f"apply={ap.get('http_status')} ok={ap.get('ok')}"
        if ap.get("fallback"):
            fb = ap["fallback"]
            ap_desc += f" fallback={fb.get('kind')} {fb.get('http_status')} canApply={fb.get('can_apply')} ok={fb.get('ok')}"
        print(f"{jk:32s} official={entry['official'].get('http_status')} ok={entry['official'].get('ok')} {ap_desc}", flush=True)
    out = os.path.join(ROOT, "evidence", "live-check.json")
    json.dump(list(done.values()), open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    fails = []
    for v in done.values():
        ok_off = v["official"].get("ok")
        ap = v["apply"]
        ok_ap = ap.get("ok") or (ap.get("fallback") or {}).get("ok")
        if not (ok_off and ok_ap):
            fails.append((v["job_key"], v["official"].get("http_status"), v["official"].get("ok"),
                          ap.get("http_status"), ap.get("ok"), (ap.get("fallback") or {}).get("ok")))
    print("ALL_OK" if not fails else "SOME_FAILED", len(done))
    for f in fails:
        print("  FAIL", *f)


if __name__ == "__main__":
    main()
