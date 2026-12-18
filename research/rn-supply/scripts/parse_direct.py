#!/usr/bin/env python3
"""Parse the three direct-employer pages (Imagine360, New York Life, CorVel)
from saved raw HTML into evidence/parsed/direct.jsonl."""
import html
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "evidence", "raw")
OUT = os.path.join(ROOT, "evidence", "parsed", "direct.jsonl")


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def ld_jobposting(h):
    for s in re.findall(r'<script[^>]*ld\+json[^>]*>(.*?)</script>', h, re.S | re.I):
        try:
            d = json.loads(html.unescape(s).strip())
            if isinstance(d, dict) and d.get("@type") == "JobPosting":
                return d
        except Exception:
            pass
    return None


def rec_ld(key, h, employer):
    d = ld_jobposting(h)
    if not d:
        return None
    return {
        "site": "direct",
        "key": key,
        "employer_name": employer,
        "title": d.get("title"),
        "date_posted": d.get("datePosted"),
        "valid_through": d.get("validThrough"),
        "job_location_type": d.get("jobLocationType"),
        "job_location": d.get("jobLocation"),
        "base_salary": d.get("baseSalary"),
        "canonical_url": d.get("url"),
        "description_text": clean(d.get("description", "")),
        "qualifications_text": clean(d.get("qualifications", "") if isinstance(d.get("qualifications"), str) else ""),
        "responsibilities_text": clean(d.get("responsibilities", "") if isinstance(d.get("responsibilities"), str) else ""),
        "apply_url": d.get("url"),
        "applyable": True,
        "http_status": 200,
    }


def main():
    recs = []
    # Imagine360
    h = open(os.path.join(RAW, "direct-imagine360.html"), encoding="utf-8").read()
    r = rec_ld("imagine360-1919284", h, "Imagine360")
    if r:
        r["employer_id"] = "imagine360"
        r["apply_url"] = "https://imagine360.isolvedhire.com/jobs/1919284.html"
        recs.append(r)
    # New York Life
    h = open(os.path.join(RAW, "direct-newyorklife.html"), encoding="utf-8").read()
    r = rec_ld("nyl-44702261", h, "New York Life")
    if r:
        r["employer_id"] = "new-york-life"
        r["apply_url"] = r["canonical_url"]
        recs.append(r)
    # CorVel (UltiPro embedded JSON)
    h = open(os.path.join(RAW, "direct-corvel.html"), encoding="utf-8").read()
    m = re.search(r'new US\.Opportunity\.CandidateOpportunityDetail\((\{.*?\})\);</script>', h, re.S)
    if not m:
        m = re.search(r'new US\.Opportunity\.CandidateOpportunityDetail\((\{.*?\})\)', h, re.S)
    obj = json.loads(m.group(1)) if m else {}
    desc_html = obj.get("Description", "")
    rec = {
        "site": "direct",
        "key": "corvel-" + (obj.get("RequisitionNumber") or "TELEP012169"),
        "employer_id": "corvel",
        "employer_name": "CorVel",
        "title": obj.get("Title"),
        "date_posted": obj.get("PostedDate"),
        "valid_through": None,
        "job_location_type": "TELECOMMUTE",
        "job_location": obj.get("Locations"),
        "base_salary": None,
        "canonical_url": "https://recruiting2.ultipro.com/COR1025CVEL/JobBoard/661856a2-40b3-49f9-ab1e-9845cfac508d/OpportunityDetail?opportunityId=c01e4216-0611-46cd-ac35-a61a5ff7b703",
        "description_text": clean(desc_html),
        "qualifications_text": "",
        "responsibilities_text": "",
        "apply_url": "https://recruiting2.ultipro.com/COR1025CVEL/JobBoard/661856a2-40b3-49f9-ab1e-9845cfac508d/OpportunityApply?opportunityId=c01e4216-0611-46cd-ac35-a61a5ff7b703",
        "applyable": True,
        "http_status": 200,
        "requisition_number": obj.get("RequisitionNumber"),
    }
    recs.append(rec)
    with open(OUT, "w", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    for r in recs:
        print(r["key"], "|", r["title"], "|", r["date_posted"], "|", len(r["description_text"]))


if __name__ == "__main__":
    main()
