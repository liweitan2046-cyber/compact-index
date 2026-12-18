#!/usr/bin/env python3
"""Probe public ATS job-board APIs (Greenhouse, Lever, Ashby) for candidate
remote RN roles: Utilization Review, Case Management, Telephone/Nurse Triage.

Read-only. Saves raw API responses under evidence/raw/ and prints a summary.
"""
import concurrent.futures as cf
import json
import os
import re
import sys
import time
import urllib.request
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "evidence", "raw")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CompactIndexResearch/1.0"}

GH = """pointc oscar cloverhealth tia twochairs wellthy mavenclinic omadahealth zocdoc bayada
cerebral springhealth lyrahealth hims ro brightline solv wheel steadymd circlemedical
agilonhealth alignmenthealth carbonhealth growtherapy swordhealth parable brightside
frontierhealth donefirst ahead equip eatsmart virta levelshealth newfound kindbody canopy
medallion cityblock somatus stridehealth landmarkhealth vively healthpilot covera
includedhealth letsgetchecked everlywell sword tempus flatironhealth oliveai
hingehealth swordhealth himsandhers pelvicrehab womenhealth""".split()

LEVER = """includedhealth aledade letsgetchecked virta brightline springhealth
headway growtherapy talkiatry alma vesta medely shiftkey wheel solv
pointc oscar cloverhealth twochairs wellthy mavenclinic omadahealth""".split()

ASHBY = """talkiatry headway alma vesta shiftkey medely growtherapy springhealth
pointc oscar cloverhealth tia twochairs wellthy mavenclinic omadahealth""".split()

KW = re.compile(
    r"(utilization review|utilization management|utilization review nurse|"
    r"case manag|care manag|telephone triage|nurse triage|triage rn|triage nurse|"
    r"clinical review nurse|clinical review|concurrent review|prior auth|"
    r"registered nurse|\brn\b|nurse consultant|nurse reviewer|medical review nurse)",
    re.I,
)
EXCL = re.compile(r"(nurse practitioner|\bnp\b|psychiatric|pmhnp|lpn|lvn|veterinarian|dental|pharmacy tech)", re.I)


def get(url, timeout=35):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def fetch(kind, slug):
    try:
        if kind == "greenhouse":
            url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
            data = json.loads(get(url))
            jobs = data.get("jobs", [])
            out = []
            for j in jobs:
                out.append({
                    "id": str(j.get("id")),
                    "title": j.get("title", ""),
                    "location": (j.get("location") or {}).get("name", ""),
                    "url": j.get("absolute_url", ""),
                    "updated_at": j.get("updated_at"),
                    "content": j.get("content", "") or "",
                })
        elif kind == "lever":
            url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
            data = json.loads(get(url))
            out = []
            for j in data:
                out.append({
                    "id": str(j.get("id")),
                    "title": j.get("text", ""),
                    "location": (j.get("categories") or {}).get("location", ""),
                    "url": j.get("hostedUrl", ""),
                    "updated_at": str(j.get("createdAt")),
                    "content": (j.get("descriptionPlain") or "") + "\n" + "\n".join(
                        (l.get("text") or "") for l in (j.get("lists") or [])
                    ),
                })
        elif kind == "ashby":
            url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
            data = json.loads(get(url))
            jobs = data.get("jobs", [])
            out = []
            for j in jobs:
                out.append({
                    "id": str(j.get("id")),
                    "title": j.get("title", ""),
                    "location": j.get("location", ""),
                    "url": j.get("jobUrl", ""),
                    "updated_at": j.get("publishedAt"),
                    "content": j.get("descriptionPlain", "") or j.get("descriptionHtml", "") or "",
                })
        else:
            return kind, slug, "badkind", [], None
        return kind, slug, "ok", out, url
    except urllib.error.HTTPError as e:
        return kind, slug, f"http {e.code}", [], None
    except Exception as e:
        return kind, slug, f"err {type(e).__name__}", [], None


def main():
    targets = [("greenhouse", s) for s in GH] + [("lever", s) for s in LEVER] + [("ashby", s) for s in ASHBY]
    # dedupe by (kind, slug)
    targets = list(dict.fromkeys(targets))
    results = []
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(fetch, k, s) for k, s in targets]
        for f in cf.as_completed(futs):
            results.append(f.result())
    summary = []
    for kind, slug, status, jobs, url in sorted(results, key=lambda x: (x[0], x[1])):
        if status != "ok":
            summary.append({"kind": kind, "slug": slug, "status": status, "jobs": 0, "matches": 0})
            continue
        fn = os.path.join(RAW, f"{kind}__{slug}.json")
        with open(fn, "w", encoding="utf-8") as fh:
            json.dump({"fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "url": url, "jobs": jobs}, fh)
        matches = []
        for j in jobs:
            text = j["title"] + "\n" + j["location"] + "\n" + re.sub(r"<[^>]+>", " ", j["content"])
            if KW.search(j["title"]) and not EXCL.search(j["title"]):
                matches.append({"id": j["id"], "title": j["title"], "location": j["location"], "url": j["url"]})
        summary.append({"kind": kind, "slug": slug, "status": status, "jobs": len(jobs), "matches": len(matches), "match_list": matches})
    with open(os.path.join(ROOT, "evidence", "board-probe-summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    for s in summary:
        if s["status"] == "ok":
            print(f"{s['kind']:11s} {s['slug']:18s} jobs={s['jobs']:4d} matches={s['matches']:3d}")
    print("---- non-ok ----")
    for s in summary:
        if s["status"] != "ok":
            print(f"{s['kind']:11s} {s['slug']:18s} {s['status']}")


if __name__ == "__main__":
    main()
