#!/usr/bin/env python3
"""Screen parsed job pages into candidate RN roles in the three target families:
utilization review, case management, telephone/nurse triage.

Outputs evidence/screened-candidates.json with evidence snippets.
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARSED = os.path.join(ROOT, "evidence", "parsed")

FAMILY = [
    ("telephone_triage", re.compile(r"(triage|telephonic\s+(clinical|nurse|care)|nurse\s+line|telephone\s+nurse)", re.I)),
    ("utilization_review", re.compile(r"(utilization\s+(review|management|mgmt)|clinical\s+review|concurrent\s+review|prior\s+authorization|prior\s+auth|appeals|clinical\s+reviewer|utilization\s+review\s+clinician)", re.I)),
    ("case_management", re.compile(r"(case\s+manag|care\s+manag|care\s+coordinator|care\s+manager|case\s+manager)", re.I)),
]

EXCL_TITLE = re.compile(
    r"(director|vice\s+president|\bvp\b|supervisor|nurse\s+manager|clinical\s+manager|"
    r"manager\s*,|medical\s+director|physician|pharmacist|therapist|social\s+worker|lcsw|lpc\b|"
    r"psychiatr|\bnp\b|nurse\s+practitioner|advanced\s+practice|lpn|lvn|assessor|evaluator|"
    r"coordinator\s*[-–]|analyst|associate|representative|recruiter|coder|coding|trainer|"
    r"educator|engineer|scientist|architect|accountant|finance|marketing|sales|implementation|"
    r"strategy|compliance|paralegal|attorney|housekeeper|cook|driver|technician|assistant|"
    r"receptionist|scheduler|planner|facilitator|counselor|program\s+manager|product|"
    r"operations|account|data\b|software|clinical\s+pharmacist|grievance\s*&\s*appeals\s+coordinator)",
    re.I,
)

RN_TITLE = re.compile(r"(\brn\b|registered\s+nurse|nurse)", re.I)
FAMILY_TITLE = re.compile(
    r"(utilization|case\s+manag|care\s+manag|triage|clinical\s+review|concurrent\s+review|"
    r"prior\s+auth|telephonic|clinical\s+reviewer|care\s+coordinator)",
    re.I,
)

REMOTE_TXT = re.compile(r"(fully\s+remote|100%\s+remote|remote\s+(position|role|opportunity|work|in\b|within)|"
                        r"work\s+(from\s+home|at\s+home)|remote\s*[-–/]|telecommut|virtual\s+(position|role)|"
                        r"this\s+is\s+a\s+remote|remote\s+job|location[:\s]+remote)", re.I)
ONSITE_TXT = re.compile(r"(field\s+based|in\s+the\s+field|field\s+visits?|home\s+visits?|mileage|"
                        r"in[- ]person|on[- ]?site|onsite|hybrid|travel\s+(required|up\s+to|to)|"
                        r"reliable\s+transportation|drive\s+to|commute)", re.I)
LICENSE_TXT = re.compile(r"(compact|nurse\s+licensure\s+compact|nlc\b|active\s+.{0,40}rn\s+licen|"
                         r"rn\s+licen[sc]e\s+(in|required)|registered\s+nurse\s+licen|unencumbered\s+licen|"
                         r"current\s+.{0,30}licen[sc]e|state\s+licen[sc]e)", re.I)


def snippets(text, rx, n=3, w=220):
    out = []
    for m in rx.finditer(text or ""):
        out.append(text[max(0, m.start() - w // 2):m.end() + w // 2].strip())
        if len(out) >= n:
            break
    return out


def loc_names(loc):
    if isinstance(loc, dict):
        loc = [loc]
    out = []
    for p in loc or []:
        if not isinstance(p, dict):
            continue
        nm = p.get("name") or ""
        a = p.get("address") or {}
        parts = [nm, a.get("addressLocality"), a.get("addressRegion")]
        out.append(", ".join([x for x in parts if x]))
    return out


def main():
    out = []
    for site in ["centene", "cvs", "magellan", "acentra", "newport", "uhg"]:
        fn = os.path.join(PARSED, site + ".jsonl")
        if not os.path.exists(fn):
            continue
        for line in open(fn, encoding="utf-8"):
            r = json.loads(line)
            title = r.get("title") or ""
            if not title:
                continue
            if EXCL_TITLE.search(title) or not FAMILY_TITLE.search(title):
                continue
            # Case manager / care manager are allowed even though 'manager' appears
            text = " ".join([r.get("description_text") or "", r.get("qualifications_text") or "", r.get("responsibilities_text") or ""])
            fam = None
            for name, rx in FAMILY:
                if rx.search(title) or (name == "telephone_triage" and rx.search(text[:1500])):
                    fam = name
                    break
            if fam is None:
                continue
            locs = loc_names(r.get("job_location"))
            is_remote_structured = (r.get("job_location_type") or "").upper() == "TELECOMMUTE" or any("remote" in x.lower() for x in locs)
            rem_hits = snippets(title + ". " + text, REMOTE_TXT, n=3)
            on_hits = snippets(text, ONSITE_TXT, n=3)
            lic_hits = snippets(text, LICENSE_TXT, n=4, w=260)
            out.append({
                "site": site,
                "id": r["key"],
                "url": r["url"],
                "title": title,
                "family": fam,
                "date_posted": r.get("date_posted"),
                "employment_type": r.get("employment_type"),
                "locations": locs,
                "remote_structured": is_remote_structured,
                "remote_hits": rem_hits,
                "onsite_hits": on_hits,
                "license_hits": lic_hits,
                "apply_url": r.get("apply_url"),
                "applyable": r.get("applyable"),
                "http_status": r.get("http_status"),
                "desc_len": len(text),
                "rn_mention": bool(RN_TITLE.search(title) or re.search(r"\b(registered nurse|RN)\b", text[:3000])),
                "text_head": text[:1200],
            })
    with open(os.path.join(ROOT, "evidence", "screened-candidates.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    from collections import Counter
    print("total candidates", len(out))
    print(Counter((x["site"], x["family"]) for x in out))
    for x in out:
        flag = "REM" if (x["remote_structured"] or x["remote_hits"]) else "---"
        on = "FIELD" if x["onsite_hits"] else ""
        print(f"{flag:3s} {on:5s} {x['site']:8s} {x['id']:14s} {x['title'][:75]}")


if __name__ == "__main__":
    main()
