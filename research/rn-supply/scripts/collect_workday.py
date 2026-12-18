#!/usr/bin/env python3
"""Fetch selected Workday job details (CXS API) with polite pacing.
Saves raw JSON under evidence/raw/workday/ and parsed records to evidence/parsed/workday.jsonl.
"""
import json
import os
import re
import time
import urllib.request
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "evidence", "raw", "workday")
os.makedirs(RAW, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
      "Accept": "application/json"}

TARGETS = [
    ("elevancehealth", "elevancehealth", "ANT", "/job/GA-ATLANTA-740-W-PEACHTREE-ST-NW/Telephonic-Nurse-Case-Manager-II_JR214567"),
    ("elevancehealth", "elevancehealth", "ANT", "/job/GA-ATLANTA-740-W-PEACHTREE-ST-NW/Telephonic-Nurse-Case-Manager-II_JR210266-1"),
    ("elevancehealth", "elevancehealth", "ANT", "/job/OH-SEVEN-HILLS-6000-LOMBARDO-CENTER-STE-200/Telephonic-Nurse-Care-Manager-II_JR213722"),
    ("elevancehealth", "elevancehealth", "ANT", "/job/WA-SEATTLE-705-5TH-AVE-S-STE-300/Transitions-of-Care-RN--Carebridge-100--Virtual--Bilingual-Preferred_JR212506"),
    ("elevancehealth", "elevancehealth", "ANT", "/job/CA-WOODLAND-HILLS-21215-BURBANK-BLVD/Med-Mgmt-Nurse--US-_JR213546-1"),
    ("elevancehealth", "elevancehealth", "ANT", "/job/IN-INDIANAPOLIS-220-VIRGINIA-AVE/Med-Mgmt-Nurse--US-_JR213408-1"),
    ("highmarkhealth", "highmarkhealth", "highmark", "/job/PA-Working-at-Home---Pennsylvania/Case-Manager-RN--Remote-_J289852"),
]

HOSTS = {
    "elevancehealth": "elevancehealth.wd1.myworkdayjobs.com",
    "highmarkhealth": "highmarkhealth.wd1.myworkdayjobs.com",
}


def clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def main():
    out = os.path.join(ROOT, "evidence", "parsed", "workday.jsonl")
    existing = set()
    if os.path.exists(out):
        for line in open(out, encoding="utf-8"):
            try:
                existing.add(json.loads(line)["external_path"])
            except Exception:
                pass
    for tenant, cxs, site, path in TARGETS:
        if path in existing:
            continue
        url = f"https://{HOSTS[tenant]}/wday/cxs/{cxs}/{site}{path}"
        rec = {"site": "workday", "tenant": tenant, "external_path": path, "api_url": url}
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers=UA)
                with urllib.request.urlopen(req, timeout=35) as r:
                    d = json.loads(r.read().decode("utf-8", "replace"))
                rec["http_status"] = 200
                rec["fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                j = d.get("jobPostingInfo", {})
                rec["title"] = j.get("title")
                rec["location"] = j.get("location")
                rec["additional_locations"] = j.get("additionalLocations")
                rec["posted_on"] = j.get("postedOn")
                rec["start_date"] = j.get("startDate")
                rec["time_type"] = j.get("timeType")
                rec["can_apply"] = j.get("canApply")
                rec["external_url"] = j.get("externalUrl")
                rec["job_req_id"] = j.get("jobReqId")
                rec["description_text"] = clean(j.get("jobDescription", ""))
                rec["description_html"] = j.get("jobDescription", "")
                with open(os.path.join(RAW, f"{tenant}__{j.get('jobReqId') or path.split('_')[-1]}.json"), "w", encoding="utf-8") as fh:
                    json.dump({"fetched_at": rec["fetched_at"], "api_url": url, "response": d}, fh, ensure_ascii=False)
                print("OK", tenant, rec["title"], "|", rec["location"], "| start", rec["start_date"], "| canApply", rec["can_apply"])
                break
            except urllib.error.HTTPError as e:
                rec["http_status"] = e.code
                print("HTTP", e.code, tenant, path[:60], "retry", attempt)
                time.sleep(20 * (attempt + 1))
            except Exception as e:
                rec["error"] = str(e)
                print("ERR", tenant, path[:60], e)
                time.sleep(10)
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        time.sleep(8)


if __name__ == "__main__":
    main()
