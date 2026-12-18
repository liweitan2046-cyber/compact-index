#!/usr/bin/env python3
"""Re-parse saved UHG job pages whose JSON-LD was skipped by the first pass.

The first pass unescaped HTML entities inside the JSON-LD block before
json.loads(), which broke blocks containing &quot; in the description. This
script re-parses those saved pages (raw JSON first), restores the JobPosting
fields and stores the full visible page text (the JSON-LD description is
truncated for these pages) into evidence/parsed/uhg.jsonl.
"""
import gzip
import html as htmllib
import json
import os
import re
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARSED = os.path.join(ROOT, "evidence", "parsed", "uhg.jsonl")
PAGES = os.path.join(ROOT, "evidence", "pages", "uhg")


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def visible_text(page):
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return norm(htmllib.unescape(t))


def extract_jobposting(page):
    for m in re.finditer(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', page, re.S | re.I):
        raw = m.group(1).strip()
        for cand in (raw, htmllib.unescape(raw)):
            try:
                d = json.loads(cand)
            except Exception:
                continue
            if isinstance(d, dict) and d.get("@type") == "JobPosting":
                return d
    return None


def main():
    rows = [json.loads(l) for l in open(PARSED, encoding="utf-8")]
    changed = 0
    for r in rows:
        if r.get("jobposting"):
            continue
        k = r.get("key")
        if not k:
            continue
        p = os.path.join(PAGES, k + ".html.gz")
        if not os.path.exists(p):
            continue
        page = gzip.open(p, "rt", encoding="utf-8", errors="replace").read()
        d = extract_jobposting(page)
        if not d:
            continue
        r["jobposting"] = d
        r["title"] = d.get("title") or r.get("title")
        r["date_posted"] = d.get("datePosted")
        r["valid_through"] = d.get("validThrough")
        r["job_location_type"] = d.get("jobLocationType")
        r["job_location"] = d.get("jobLocation")
        r["hiring_org"] = d.get("hiringOrganization")
        r["description_text"] = visible_text(page)
        r["qualifications_text"] = ""
        r["responsibilities_text"] = ""
        m = re.search(r'<meta[^>]*name=["\']search-job-apply-url["\'][^>]*content=["\']([^"\']+)["\']', page, re.I)
        if m:
            r["apply_url"] = htmllib.unescape(m.group(1))
        r["checked_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        r["reparsed_note"] = "JSON-LD re-parsed with raw-first strategy; description_text replaced by full visible page text"
        changed += 1
        print("REPARSED", k, r["title"], "| apply:", r.get("apply_url"))
    with open(PARSED, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("changed", changed, "of", len(rows))


if __name__ == "__main__":
    main()
