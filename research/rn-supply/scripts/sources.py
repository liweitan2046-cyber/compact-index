# -*- coding: utf-8 -*-
"""Load saved raw records for every verified job into a uniform shape."""
import html
import json
import os
import re
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "evidence", "raw")
PARSED = os.path.join(ROOT, "evidence", "parsed")


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def plain_html(s):
    s = s or ""
    # Greenhouse content is HTML-escaped once
    if "&lt;" in s and "<" not in s[:200]:
        s = html.unescape(s)
    s = html.unescape(s)
    return norm(re.sub(r"<[^>]+>", " ", s))


def _load_jsonl(path):
    out = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            r = json.loads(line)
            out[str(r.get("key"))] = r
    return out


def load_all():
    recs = {}
    for site in ["centene", "cvs", "uhg", "acentra", "newport", "magellan"]:
        for k, r in _load_jsonl(os.path.join(PARSED, site + ".jsonl")).items():
            text = norm(" ".join([r.get("description_text") or "", r.get("qualifications_text") or "", r.get("responsibilities_text") or ""]))
            recs[(site, k)] = {
                "site": site, "id": k, "title": r.get("title"),
                "canonical_url": r.get("url"), "apply_url": r.get("apply_url"),
                "posted_at": r.get("date_posted"), "expires_at": r.get("valid_through"),
                "location": r.get("job_location"), "text": text,
                "checked_at": r.get("checked_at"), "applyable": r.get("applyable"),
                "http_status": r.get("http_status"),
            }
    # Workday
    wp = os.path.join(PARSED, "workday.jsonl")
    if os.path.exists(wp):
        for line in open(wp, encoding="utf-8"):
            r = json.loads(line)
            if r.get("http_status") != 200:
                continue
            req = r.get("job_req_id")
            ext = r.get("external_url") or ""
            recs[("workday", req)] = {
                "site": "workday", "id": req, "title": r.get("title"),
                "canonical_url": ext, "apply_url": (ext + "/apply") if ext else "",
                "posted_at": r.get("start_date"), "expires_at": None,
                "location": r.get("location"), "text": r.get("description_text") or "",
                "checked_at": r.get("fetched_at"), "applyable": r.get("can_apply"),
                "http_status": 200, "tenant": r.get("tenant"),
            }
    # Lever (Included Health)
    lp = os.path.join(RAW, "lever-raw__includedhealth.json")
    if os.path.exists(lp):
        for j in json.load(open(lp, encoding="utf-8"))["postings"]:
            lists = " ".join(plain_html(l.get("content", "")) for l in j.get("lists", []))
            text = norm(plain_html(j.get("description", "")) + " " + lists + " " + plain_html(j.get("additionalPlain", "")))
            created = j.get("createdAt")
            ts = datetime.fromtimestamp(created / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if created else None
            recs[("lever", j["id"])] = {
                "site": "lever", "id": j["id"], "title": j.get("text"),
                "canonical_url": j.get("hostedUrl"), "apply_url": j.get("applyUrl") or (j.get("hostedUrl", "") + "/apply"),
                "posted_at": ts, "expires_at": None, "location": (j.get("categories") or {}).get("location"),
                "text": text, "checked_at": None, "applyable": True, "http_status": 200,
            }
    # Greenhouse (Oscar, Point C)
    for slug in ["oscar", "pointc"]:
        gp = os.path.join(RAW, f"greenhouse__{slug}.json")
        if not os.path.exists(gp):
            continue
        for j in json.load(open(gp, encoding="utf-8"))["jobs"]:
            text = plain_html(j.get("content", ""))
            upd = (j.get("updated_at") or "")[:10] or None
            recs[(f"greenhouse-{slug}", str(j["id"]))] = {
                "site": f"greenhouse-{slug}", "id": str(j["id"]), "title": j.get("title"),
                "canonical_url": j.get("url"), "apply_url": j.get("url"),
                "posted_at": upd, "expires_at": None, "location": j.get("location"),
                "text": text, "checked_at": None, "applyable": True, "http_status": 200,
            }
    # Direct
    for k, r in _load_jsonl(os.path.join(PARSED, "direct.jsonl")).items():
        recs[("direct", k)] = {
            "site": "direct", "id": k, "title": r.get("title"),
            "canonical_url": r.get("canonical_url"), "apply_url": r.get("apply_url"),
            "posted_at": r.get("date_posted"), "expires_at": r.get("valid_through"),
            "location": r.get("job_location"), "text": r.get("description_text") or "",
            "checked_at": None, "applyable": True, "http_status": 200,
        }
    return recs


if __name__ == "__main__":
    r = load_all()
    print(len(r), "records")
    for k in list(r)[:3]:
        print(k, r[k]["title"], len(r[k]["text"]))
