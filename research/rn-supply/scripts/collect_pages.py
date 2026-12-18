#!/usr/bin/env python3
"""Fetch official employer job pages listed in sitemaps, store raw HTML (gzip)
and extract structured JobPosting records (JSON-LD + apply entry).

Usage: python collect_pages.py [site ...]
Sites: centene cvs magellan acentra newport uhg
"""
import concurrent.futures as cf
import gzip
import html as htmllib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "evidence", "raw")
PAGES = os.path.join(ROOT, "evidence", "pages")
PARSED = os.path.join(ROOT, "evidence", "parsed")
os.makedirs(PARSED, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

KW = re.compile(
    r"(utilization|case[-_ ]?manag|care[-_ ]?manag|triage|clinical[-_ ]?review|"
    r"concurrent[-_ ]?review|prior[-_ ]?auth|nurse[-_ ]?review|telephonic|appeals)",
    re.I,
)


def load_urls(fn):
    return json.load(open(os.path.join(RAW, fn), encoding="utf-8"))


def candidate_urls(site):
    if site == "centene":
        return [u for u in load_urls("centene-sitemap-urls.json") if "/jobs/" in u and KW.search(urllib.parse.unquote(u))]
    if site == "cvs":
        us = [u for u in load_urls("cvs-sitemap-urls.json") if "/job/" in u and KW.search(urllib.parse.unquote(u))]
        return list(dict.fromkeys(us))
    if site == "magellan":
        return [u for u in load_urls("magellan-sitemap-urls.json") if "/job/" in u and KW.search(urllib.parse.unquote(u))]
    if site == "acentra":
        return load_urls("acentra-sitemap-urls.json")
    if site == "newport":
        return load_urls("newport-sitemap-urls.json")
    if site == "uhg":
        us = load_urls("uhg-sitemap-urls.json")
        return [u for u in us if "/job/" in u and "remote" in u.lower() and KW.search(urllib.parse.unquote(u))]
    raise ValueError(site)


def fetch(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.status, r.geturl(), r.read()
        except urllib.error.HTTPError as e:
            return e.code, url, b""
        except Exception as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise last


def extract_jsonld(html):
    out = []
    for m in re.finditer(r'<script[^>]*type=["\']application/ld(?:\+|&#x2B;|\\u002B)json["\'][^>]*>(.*?)</script>', html, re.S | re.I):
        raw = m.group(1).strip()
        d = None
        for cand in (raw, htmllib.unescape(raw)):
            try:
                d = json.loads(cand)
                break
            except Exception:
                continue
        if isinstance(d, dict) and d.get("@type") == "JobPosting":
            out.append(d)
    if not out:
        m = re.search(r'<script[^>]*id=["\']js-job-posting["\'][^>]*>(.*?)</script>', html, re.S | re.I)
        if m:
            try:
                d = json.loads(htmllib.unescape(m.group(1)).strip())
                if isinstance(d, dict):
                    out.append(d)
            except Exception:
                pass
    return out


def get_apply(site, html):
    if site in ("cvs", "magellan"):
        m = re.search(r'"applyUrl"\s*:\s*"([^"]+)"', html)
        return (m.group(1).replace("\\u0026", "&") if m else None), None
    if site in ("acentra", "newport"):
        m = re.search(r'"apply_url"\s*:\s*"([^"]+)"', html)
        ap = re.search(r'"applyable"\s*:\s*(true|false)', html)
        return (m.group(1) if m else None), (ap.group(1) == "true" if ap else None)
    if site == "centene":
        m = re.search(r'id="js-apply-external"[^>]*href="([^"]+)"', html)
        if not m:
            m = re.search(r'href="([^"]+)"[^>]*id="js-apply-external"', html)
        return (htmllib.unescape(m.group(1)) if m else None), None
    if site == "uhg":
        m = re.search(r'<meta name="search-job-apply-url" content="([^"]+)"', html)
        return (htmllib.unescape(m.group(1)) if m else None), None
    return None, None


def clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def collect_one(site, url):
    if site == "uhg":
        key = url.rstrip("/").split("/")[-1]
    else:
        sid = re.search(r"/(?:job|jobs)/([^/?#]+)", url)
        key = sid.group(1) if sid else re.sub(r"\W+", "_", url)[-40:]
    d = os.path.join(PAGES, site)
    os.makedirs(d, exist_ok=True)
    fn = os.path.join(d, key + ".html.gz")
    if not os.path.exists(fn):
        status, final, body = fetch(url)
        if status == 200 and body:
            with gzip.open(fn, "wb") as fh:
                fh.write(body)
        else:
            return {"site": site, "url": url, "key": key, "http_status": status, "error": "fetch_failed", "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    else:
        status = 200
        body = gzip.open(fn, "rb").read()
    html = body.decode("utf-8", "replace")
    lds = extract_jsonld(html)
    apply_url, applyable = get_apply(site, html)
    rec = {
        "site": site,
        "url": url,
        "key": key,
        "http_status": status,
        "final_url": url,
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "apply_url": apply_url,
        "applyable": applyable,
        "jsonld_count": len(lds),
        "jobposting": lds[0] if lds else None,
        "html_bytes": len(body),
    }
    if lds:
        j = lds[0]
        rec["title"] = j.get("title")
        rec["date_posted"] = j.get("datePosted")
        rec["valid_through"] = j.get("validThrough")
        rec["employment_type"] = j.get("employmentType")
        rec["job_location_type"] = j.get("jobLocationType")
        rec["applicant_location_requirements"] = j.get("applicantLocationRequirements")
        rec["job_location"] = j.get("jobLocation")
        rec["identifier"] = j.get("identifier")
        rec["hiring_org"] = (j.get("hiringOrganization") or {}).get("name")
        rec["description_text"] = clean(j.get("description", ""))
        rec["qualifications_text"] = clean(j.get("qualifications", "") if isinstance(j.get("qualifications"), str) else "")
        rec["responsibilities_text"] = clean(j.get("responsibilities", "") if isinstance(j.get("responsibilities"), str) else "")
        bs = j.get("baseSalary")
        rec["base_salary"] = bs if bs else None
    if site == "centene":
        m = re.search(r"<strong>Date Posted:</strong>\s*<time datetime=\"([^\"]+)\"", html)
        if m:
            rec["date_posted"] = rec.get("date_posted") or m.group(1)
    return rec


def run(site, workers=8):
    urls = candidate_urls(site)
    print(f"[{site}] candidates={len(urls)}", flush=True)
    out = os.path.join(PARSED, site + ".jsonl")
    done = set()
    if os.path.exists(out):
        for line in open(out, encoding="utf-8"):
            try:
                r = json.loads(line)
                done.add(r["url"])
            except Exception:
                pass
    todo = [u for u in urls if u not in done]
    n = 0
    with open(out, "a", encoding="utf-8") as fh, cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(collect_one, site, u): u for u in todo}
        for f in cf.as_completed(futs):
            try:
                rec = f.result()
            except Exception as e:
                rec = {"site": site, "url": futs[f], "error": f"{type(e).__name__}: {e}"}
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            n += 1
            if n % 20 == 0:
                print(f"[{site}] {n}/{len(todo)}", flush=True)
    print(f"[{site}] finished {n} new records", flush=True)


if __name__ == "__main__":
    sites = sys.argv[1:] or ["centene", "cvs", "magellan", "acentra", "newport", "uhg"]
    for s in sites:
        run(s)
