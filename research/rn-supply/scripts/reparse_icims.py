#!/usr/bin/env python3
"""Re-parse cached Acentra / Newport iCIMS pages that the first pass skipped.

Those pages were cached before the JSON-LD extractor handled every block;
the saved HTML contains a valid JobPosting JSON-LD. Updates
evidence/parsed/{acentra,newport}.jsonl in place (no network access).
"""
import gzip
import html as htmllib
import json
import os
import re
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARSED = os.path.join(ROOT, "evidence", "parsed")
PAGES = os.path.join(ROOT, "evidence", "pages")


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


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
    for site in ("acentra", "newport"):
        path = os.path.join(PARSED, site + ".jsonl")
        rows = [json.loads(l) for l in open(path, encoding="utf-8")]
        changed = 0
        for r in rows:
            if r.get("jobposting"):
                continue
            k = r.get("key")
            if not k:
                continue
            p = os.path.join(PAGES, site, k + ".html.gz")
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
            desc = htmllib.unescape(d.get("description") or "")
            r["description_text"] = norm(re.sub(r"<[^>]+>", " ", desc))
            r["qualifications_text"] = ""
            r["responsibilities_text"] = ""
            r["checked_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            r["reparsed_note"] = "JSON-LD re-parsed from cached HTML"
            changed += 1
            print("REPARSED", site, k, r["title"])
        with open(path, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(site, "changed", changed)


if __name__ == "__main__":
    main()
