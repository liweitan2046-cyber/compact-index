#!/usr/bin/env python3
"""QA-01.1 live re-verification of all curated RN jobs (2026-12-18).

For every job in curated.VERIFIED:
  * official posting: re-fetch the official page (or Workday CXS record) and
    save the raw response under evidence/qa-01.1/official/.
  * application entry: request the apply URL once and keep the ORIGINAL HTTP
    status (including 429) untouched; save the raw response under
    evidence/qa-01.1/apply/.
  * Workday-hosted jobs: additionally fetch the official CXS jobPostingInfo
    record and save it under evidence/qa-01.1/workday-cxs/. A 200 from CXS is
    stored as a separate fallback record and never overwrites the original
    apply-page status.
  * site-specific probes: UHG Taleo jobdetail (identity), NYL Eightfold API,
    Oscar Greenhouse embed URL resolved from the official job page.

No application is submitted and no personal data is entered.
Outputs evidence/qa-01.1/live-check.jsonl, live-check.json, run-meta.json.
"""
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import curated  # noqa: E402
import sources  # noqa: E402

EVID = os.path.join(ROOT, "evidence", "qa-01.1")
OUT_JSONL = os.path.join(EVID, "live-check.jsonl")
WORKDAY_SITES = ("workday", "centene", "cvs", "magellan")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def safe_key(jk):
    return re.sub(r"[^A-Za-z0-9._-]+", "__", jk)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


COOKIE_JAR = http.cookiejar.CookieJar()
OPENER = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(COOKIE_JAR), NoRedirect())


def headers_for(url, accept):
    h = {
        "User-Agent": UA,
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "identity",
    }
    if accept == "json":
        h["Accept"] = "application/json, text/plain, */*"
    else:
        h["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    host = urllib.parse.urlparse(url).netloc.lower()
    if "myworkdayjobs.com" in host:
        h["Origin"] = "https://" + host
        h["Referer"] = "https://" + host + "/"
    return h


def fetch_once(url, accept="html", timeout=35, max_bytes=2_000_000):
    """Single request with manual redirect following; records redirect chain."""
    res = {
        "requested_url": url, "url": url, "final_url": url, "redirects": [],
        "http_status": None, "body": "", "body_bytes": 0, "error": None,
        "fetched_at": now(), "rate_limited": False, "elapsed_ms": 0,
    }
    t0 = time.time()
    cur = url
    for hop in range(9):
        req = urllib.request.Request(cur, headers=headers_for(cur, accept))
        try:
            with OPENER.open(req, timeout=timeout) as r:
                raw = r.read(max_bytes)
                body = raw.decode("utf-8", "replace")
                res.update({"http_status": r.status, "final_url": r.geturl(),
                            "url": cur, "body": body, "body_bytes": len(raw)})
                break
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location") if e.headers else None
            if e.code in (301, 302, 303, 307, 308) and loc:
                nxt = urllib.parse.urljoin(cur, loc)
                res["redirects"].append({"status": e.code, "from": cur, "to": nxt})
                try:
                    e.read(20000)
                except Exception:
                    pass
                cur = nxt
                continue
            try:
                raw = e.read(min(max_bytes, 500000))
            except Exception:
                raw = b""
            body = raw.decode("utf-8", "replace")
            res.update({"http_status": e.code, "final_url": cur, "url": cur,
                        "body": body, "body_bytes": len(raw)})
            if e.code == 429:
                res["rate_limited"] = True
            break
        except Exception as e:
            res.update({"http_status": None, "final_url": cur, "url": cur,
                        "error": f"{type(e).__name__}: {e}"})
            break
    res["elapsed_ms"] = int((time.time() - t0) * 1000)
    return res


def fetch_retry(url, accept="html", retries=2, delays=(5, 10), timeout=20):
    """Retry only transient failures (429 / 5xx / network). Returns result with attempts."""
    attempts = []
    out = None
    for i in range(retries + 1):
        r = fetch_once(url, accept=accept, timeout=timeout)
        attempts.append({"http_status": r["http_status"], "error": r["error"],
                         "final_url": r["final_url"], "fetched_at": r["fetched_at"]})
        out = r
        transient = (r["http_status"] in (429, 500, 502, 503, 504) or r["http_status"] is None)
        if r["http_status"] == 200 or not transient or i >= retries:
            break
        time.sleep(delays[min(i, len(delays) - 1)])
    out["attempts"] = attempts
    return out


def fetch_cxs(url, referer):
    """Workday CXS jobPostingInfo with patient backoff on 429/403/5xx."""
    attempts = []
    out = None
    delays = (20, 35, 50, 65)
    for i in range(5):
        h = headers_for(url, "json")
        if referer:
            h["Referer"] = referer
            h["Origin"] = "https://" + urllib.parse.urlparse(url).netloc
        res = {"requested_url": url, "final_url": url, "redirects": [],
               "http_status": None, "body": "", "body_bytes": 0, "error": None,
               "fetched_at": now(), "rate_limited": False, "elapsed_ms": 0}
        t0 = time.time()
        req = urllib.request.Request(url, headers=h)
        try:
            with OPENER.open(req, timeout=35) as r:
                raw = r.read(1_500_000)
                res.update({"http_status": r.status, "final_url": r.geturl(),
                            "body": raw.decode("utf-8", "replace"), "body_bytes": len(raw)})
        except urllib.error.HTTPError as e:
            try:
                raw = e.read(500000)
            except Exception:
                raw = b""
            res.update({"http_status": e.code, "body": raw.decode("utf-8", "replace"),
                        "body_bytes": len(raw)})
            if e.code in (429, 403):
                res["rate_limited"] = True
        except Exception as e:
            res.update({"http_status": None, "error": f"{type(e).__name__}: {e}"})
        res["elapsed_ms"] = int((time.time() - t0) * 1000)
        attempts.append({"http_status": res["http_status"], "error": res["error"],
                         "fetched_at": res["fetched_at"]})
        out = res
        if res["http_status"] == 200:
            break
        if res["http_status"] in (429, 403, 500, 502, 503, 504) or res["http_status"] is None:
            if i < 4:
                time.sleep(delays[i])
                continue
        break
    out["attempts"] = attempts
    return out


def workday_cxs_url(apply_url):
    u = urllib.parse.urlparse(apply_url)
    parts = [p for p in u.path.split("/") if p]
    if len(parts) < 3:
        return None, None, None, None
    tenant = u.netloc.split(".")[0]
    site = parts[0]
    ext = parts[1:]
    if ext and ext[-1] == "apply":
        ext = ext[:-1]
    external_path = "/" + "/".join(ext)
    api = f"https://{u.netloc}/wday/cxs/{tenant}/{site}{external_path}"
    return api, tenant, site, external_path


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
            tok = m.group(1)
            return f"https://job-boards.greenhouse.io/embed/job_app?for=oscar&token={tok}"
    return ""


def write_body(subdir, key, ext, body):
    d = os.path.join(EVID, subdir)
    os.makedirs(d, exist_ok=True)
    rel = f"evidence/qa-01.1/{subdir}/{key}.{ext}"
    with open(os.path.join(ROOT, rel), "w", encoding="utf-8", errors="replace") as fh:
        fh.write(body or "")
    return rel


def strip_body(d):
    out = dict(d)
    out.pop("body", None)
    return out


def main():
    started_at = now()
    t_start = time.time()
    recs = sources.load_all()
    jobs = list(curated.VERIFIED.items())
    only = {k.strip() for k in os.environ.get("ONLY", "").split(",") if k.strip()}
    os.makedirs(EVID, exist_ok=True)
    done = {}
    if os.path.exists(OUT_JSONL) and not os.environ.get("FRESH"):
        for line in open(OUT_JSONL, encoding="utf-8"):
            try:
                r = json.loads(line)
                done[r["job_key"]] = r
            except Exception:
                pass
    out_fh = open(OUT_JSONL, "a", encoding="utf-8")
    stats = {"requests": 0, "http_429": 0, "network_errors": 0}

    def record_request(res):
        stats["requests"] += 1
        if res.get("http_status") == 429:
            stats["http_429"] += 1
        if res.get("http_status") is None:
            stats["network_errors"] += 1

    for idx, ((site, jid), ann) in enumerate(jobs, 1):
        jk = f"{site}:{jid}"
        if only and jk not in only:
            continue
        if jk in done and not only:
            continue
        rec = recs[(site, jid)]
        sk = safe_key(jk)
        entry = {
            "job_key": jk, "site": site, "source_job_id": jid,
            "title": rec.get("title") or "",
            "canonical_url": rec.get("canonical_url") or "",
            "apply_url": rec.get("apply_url") or "",
            "checked_at": now(),
        }
        print(f"[{idx}/{len(jobs)}] {jk} ...", flush=True)

        # ---------------- official posting ----------------
        if site == "workday":
            # Workday native: official posting record is the CXS jobPostingInfo
            api, tenant, wsite, ext = workday_cxs_url(rec.get("canonical_url") or rec.get("apply_url"))
            if api:
                cxs = fetch_cxs(api, f"https://{urllib.parse.urlparse(api).netloc}/{wsite}")
                record_request(cxs)
                entry["official"] = {
                    "kind": "workday_cxs_record", "url": api, "requested_url": api,
                    "http_status": cxs["http_status"], "final_url": cxs["final_url"],
                    "redirects": cxs["redirects"], "error": cxs["error"],
                    "body_bytes": cxs["body_bytes"], "attempts": cxs["attempts"],
                    "rate_limited": cxs["rate_limited"], "fetched_at": cxs["fetched_at"],
                    "evidence_file": write_body("official", sk, "json", cxs["body"]),
                }
            else:
                entry["official"] = {"kind": "workday_cxs_record", "url": "", "http_status": None,
                                     "error": "could not build CXS url", "body_bytes": 0,
                                     "fetched_at": now(), "evidence_file": ""}
        else:
            off = fetch_retry(rec.get("canonical_url"), accept="html",
                              retries=(1 if site in ("acentra", "newport") else 2), delays=(5, 10))
            record_request(off)
            entry["official"] = {
                "kind": "official_page", "url": rec.get("canonical_url"),
                "requested_url": rec.get("canonical_url"), "http_status": off["http_status"],
                "final_url": off["final_url"], "redirects": off["redirects"],
                "error": off["error"], "body_bytes": off["body_bytes"],
                "attempts": off["attempts"], "rate_limited": off["rate_limited"],
                "fetched_at": off["fetched_at"],
                "evidence_file": write_body("official", sk, "html", off["body"]),
            }
            # site-specific probes derived from the official page
            if site == "uhg":
                meta_apply = extract_uhg_apply(off["body"])
                if meta_apply:
                    entry["resolved_apply_url"] = meta_apply
                # Taleo jobdetail probe for job identity
                m = re.search(r"job=(\d+)", meta_apply or rec.get("apply_url") or "")
                if m:
                    jd_url = f"https://uhg.taleo.net/careersection/10000/jobdetail.ftl?job={m.group(1)}"
                    jd = fetch_retry(jd_url, accept="html", retries=1, delays=(4,))
                    record_request(jd)
                    entry["probes"] = {
                        "uhg_jobdetail": {
                            "url": jd_url, "http_status": jd["http_status"], "final_url": jd["final_url"],
                            "error": jd["error"], "body_bytes": jd["body_bytes"],
                            "fetched_at": jd["fetched_at"],
                            "evidence_file": write_body("apply", sk + "-jobdetail", "html", jd["body"]),
                        }
                    }
            if site == "greenhouse-oscar":
                embed = extract_oscar_embed(off["body"])
                if embed:
                    entry["resolved_apply_url"] = embed

        # ---------------- application entry ----------------
        apply_target = entry.get("resolved_apply_url") or rec.get("apply_url")
        # For Workday-hosted jobs the apply page is requested exactly once; a 429
        # is recorded as-is (no retry) and CXS is fetched as a separate fallback.
        if site in WORKDAY_SITES:
            ap = fetch_once(apply_target, accept="html", timeout=30)
            record_request(ap)
            entry["apply"] = {
                "kind": "workday_apply_page", "url": apply_target,
                "requested_url": apply_target, "http_status": ap["http_status"],
                "final_url": ap["final_url"], "redirects": ap["redirects"],
                "error": ap["error"], "body_bytes": ap["body_bytes"],
                "rate_limited": ap["rate_limited"], "fetched_at": ap["fetched_at"],
                "evidence_file": write_body("apply", sk, "html", ap["body"]),
            }
            api, tenant, wsite, ext = workday_cxs_url(apply_target)
            if site == "workday" and entry["official"].get("kind") == "workday_cxs_record" and api == entry["official"].get("url"):
                # same CXS record already fetched for the official check
                fb = {
                    "kind": "workday_cxs_job_detail", "url": api,
                    "http_status": entry["official"].get("http_status"),
                    "final_url": entry["official"].get("final_url"),
                    "error": entry["official"].get("error"),
                    "body_bytes": entry["official"].get("body_bytes"),
                    "attempts": entry["official"].get("attempts"),
                    "rate_limited": entry["official"].get("rate_limited"),
                    "fetched_at": entry["official"].get("fetched_at"),
                    "evidence_file": entry["official"].get("evidence_file"),
                    "apply_page_http_status": ap["http_status"],
                    "apply_page_url": apply_target,
                }
            elif api:
                cxs = fetch_cxs(api, f"https://{urllib.parse.urlparse(api).netloc}/{wsite}")
                record_request(cxs)
                fb = {
                    "kind": "workday_cxs_job_detail", "url": api,
                    "http_status": cxs["http_status"], "final_url": cxs["final_url"],
                    "redirects": cxs["redirects"], "error": cxs["error"],
                    "body_bytes": cxs["body_bytes"], "attempts": cxs["attempts"],
                    "rate_limited": cxs["rate_limited"], "fetched_at": cxs["fetched_at"],
                    "evidence_file": write_body("workday-cxs", sk, "json", cxs["body"]),
                    "apply_page_http_status": ap["http_status"],
                    "apply_page_url": apply_target,
                }
            else:
                fb = {"kind": "workday_cxs_job_detail", "url": "", "http_status": None,
                      "error": "could not build CXS url", "body_bytes": 0, "fetched_at": now(),
                      "apply_page_http_status": ap["http_status"], "apply_page_url": apply_target,
                      "evidence_file": ""}
            entry["fallback"] = fb
            time.sleep(float(os.environ.get("WORKDAY_GAP", "8")))
        else:
            if site == "greenhouse-oscar":
                ap = fetch_retry(apply_target, accept="html", retries=2, delays=(5, 10))
                record_request(ap)
                entry["apply"] = {
                    "kind": "apply_entry_resolved_embed", "url": apply_target,
                    "requested_url": apply_target, "http_status": ap["http_status"],
                    "final_url": ap["final_url"], "redirects": ap["redirects"],
                    "error": ap["error"], "body_bytes": ap["body_bytes"],
                    "rate_limited": ap["rate_limited"], "fetched_at": ap["fetched_at"],
                    "evidence_file": write_body("apply", sk, "html", ap["body"]),
                }
            elif site == "direct" and jid.startswith("nyl"):
                # apply flow is the same official page; probe Eightfold API for identity
                ap = fetch_retry(apply_target, accept="html", retries=1, delays=(4,))
                record_request(ap)
                entry["apply"] = {
                    "kind": "apply_entry_official_page", "url": apply_target,
                    "requested_url": apply_target, "http_status": ap["http_status"],
                    "final_url": ap["final_url"], "redirects": ap["redirects"],
                    "error": ap["error"], "body_bytes": ap["body_bytes"],
                    "rate_limited": ap["rate_limited"], "fetched_at": ap["fetched_at"],
                    "evidence_file": write_body("apply", sk, "html", ap["body"]),
                }
                raw_id = jid.split("-", 1)[1]
                api_url = f"https://careers.newyorklife.com/api/apply/v2/jobs/{raw_id}?domain=newyorklife.com"
                api_res = fetch_retry(api_url, accept="json", retries=1, delays=(4,))
                record_request(api_res)
                entry.setdefault("probes", {})["nyl_api"] = {
                    "url": api_url, "http_status": api_res["http_status"], "final_url": api_res["final_url"],
                    "error": api_res["error"], "body_bytes": api_res["body_bytes"],
                    "fetched_at": api_res["fetched_at"],
                    "evidence_file": write_body("apply", sk + "-api", "json", api_res["body"]),
                }
            else:
                ap = fetch_retry(apply_target, accept="html",
                                 retries=(1 if site in ("acentra", "newport") else 2), delays=(5, 10))
                record_request(ap)
                entry["apply"] = {
                    "kind": "apply_entry", "url": apply_target,
                    "requested_url": apply_target, "http_status": ap["http_status"],
                    "final_url": ap["final_url"], "redirects": ap["redirects"],
                    "error": ap["error"], "body_bytes": ap["body_bytes"],
                    "rate_limited": ap["rate_limited"], "fetched_at": ap["fetched_at"],
                    "evidence_file": write_body("apply", sk, "html", ap["body"]),
                }
            time.sleep(1.2)

        out_fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        out_fh.flush()
        done[jk] = entry
        off_s = entry["official"].get("http_status")
        ap_s = entry["apply"].get("http_status")
        fb = entry.get("fallback") or {}
        print(f"    official={off_s} apply={ap_s} fallback={fb.get('http_status')} bytes={entry['apply'].get('body_bytes')}", flush=True)

    out_fh.close()
    finished_at = now()
    json.dump(list(done.values()), open(os.path.join(EVID, "live-check.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    meta = {
        "run": "RN-SUPPLY-01.1 incremental re-verification",
        "started_at_utc": started_at,
        "finished_at_utc": finished_at,
        "automation_elapsed_seconds": round(time.time() - t_start, 1),
        "jobs_checked": len(done),
        "requests_issued_this_run": stats["requests"],
        "http_429_responses_this_run": stats["http_429"],
        "network_errors_this_run": stats["network_errors"],
        "workday_gap_seconds": float(os.environ.get("WORKDAY_GAP", "8")),
    }
    json.dump(meta, open(os.path.join(EVID, "run-meta.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print("DONE", len(done), "jobs;", json.dumps(meta), flush=True)


if __name__ == "__main__":
    main()
