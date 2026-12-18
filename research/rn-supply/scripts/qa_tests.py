#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Negative / regression tests for QA-01.1 verification rules.

Each case builds a synthetic evidence bundle and asserts that the evaluator
blocks it (rejected) or sends it to pending -- never verified. Results are
written to research/rn-supply/test-results.json.
"""
import copy
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import qa_rules  # noqa: E402

NOW = "2026-12-18T01:00:00Z"


def _write_files(root, files):
    for rel, content in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(content or "x")


def centene_bundle(root):
    jid = "1676761"
    canon = "https://jobs.centene.com/us/en/jobs/1676761/clinical-review-nurse-concurrent-review-nicu/"
    apply_url = "https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-TX/Clinical-Review-Nurse---Concurrent-Review-NICU_1676761/apply"
    title = "Clinical Review Nurse - Concurrent Review NICU"
    remote_q = "Fully remote opportunity working Central Time hours."
    lic_q = "Requires an RN Compact License or Texas RN license, with Compact preferred."
    raw_text = f"{title} {remote_q} {lic_q} License/Certification: RN - Registered Nurse - State Licensure and/or Compact State Licensure."
    jp = {
        "@context": "https://schema.org", "@type": "JobPosting", "title": title,
        "identifier": jid, "url": canon, "jobLocationType": "TELECOMMUTE",
        "jobLocation": {"@type": "Place", "name": "Remote-TX"},
        "description": f"<p>{remote_q} {lic_q}</p>",
    }
    official_html = (
        f"<html><head><title>{title}</title></head><body>"
        f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
        f"<p>{remote_q} {lic_q}</p></body></html>"
    )
    apply_html = "<html><head><title></title></head><body>Application shell</body></html>"
    cxs = {
        "jobPostingInfo": {
            "jobReqId": jid, "title": title, "canApply": True,
            "externalUrl": "https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-TX/Clinical-Review-Nurse---Concurrent-Review-NICU_1676761",
            "jobDescription": "<p>" + ("Review inpatient care. " * 20) + "</p>",
        }
    }
    files = {
        "ev/official.html": official_html,
        "ev/apply.html": apply_html,
        "ev/cxs.json": json.dumps(cxs),
        "ev/raw.txt": raw_text,
    }
    _write_files(root, files)
    return {
        "site": "centene", "jid": jid, "employer_id": "centene",
        "rec": {
            "title": title, "canonical_url": canon, "apply_url": apply_url,
            "raw_text": raw_text, "structured": {"jobpostings": [jp], "page_title": title,
                                                  "visible_text": f"{remote_q} {lic_q}"},
        },
        "ann": {
            "role_family": "utilization_review", "remote_quote": remote_q,
            "license_quote": lic_q, "rn_quote": lic_q, "compact_rule": "accepted",
            "specified_licenses": "RN Compact License OR Texas RN license", "conflict": "",
            "location_label": "Remote-TX", "residence_rule": "not_stated",
            "allowed_residence_states": "", "work_timezone": "Central Time",
            "shift_text": "Central Time hours", "weekend_rule": "unclear",
            "required_experience": "2+ years acute care", "preferred_experience": "not stated",
            "specialty": "NICU concurrent review", "travel": "not stated",
            "salary_text": "USD $27.02 - $48.55 per hour", "posted_at": "2026-12-08",
            "expires_at": "", "review_reason": "synthetic positive fixture",
        },
        "official": {"kind": "official_page", "http_status": 200, "final_url": canon,
                     "body": official_html, "error": None, "evidence_file": "ev/official.html"},
        "apply": {"kind": "workday_apply_page", "http_status": 200, "final_url": apply_url,
                  "body": apply_html, "error": None, "evidence_file": "ev/apply.html"},
        "fallback": {"kind": "workday_cxs_job_detail", "http_status": 200, "body": json.dumps(cxs),
                     "error": None, "evidence_file": "ev/cxs.json"},
        "probes": {},
        "evidence_files": ["ev/official.html", "ev/apply.html", "ev/cxs.json", "ev/raw.txt"],
        "evidence_root": root, "now": NOW,
    }


def lever_bundle(root):
    jid = "eae812ab-f23f-437f-bf12-d829fe28a7a7"
    canon = f"https://jobs.lever.co/includedhealth/{jid}"
    apply_url = f"https://jobs.lever.co/includedhealth/{jid}/apply"
    title = "CA Licensed Nurse Care Manager, Adult"
    remote_q = "deliver integrated remote care"
    lic_q = "Must reside in a compact NLC state. Active Compact RN license in good standing."
    raw_text = f"{title} {remote_q} {lic_q} 5+ years of experience in nursing"
    official_html = f"<html><head><title>Included Health - {title}</title></head><body><p>{raw_text}</p></body></html>"
    apply_html = (f"<html><head><title>Included Health - {title}</title></head><body>"
                  f"<form><input type='file' name='resume'><input name='email'><button>Submit application</button></form>"
                  f"<p>{jid}</p></body></html>")
    files = {"ev/official.html": official_html, "ev/apply.html": apply_html, "ev/raw.txt": raw_text}
    _write_files(root, files)
    return {
        "site": "lever", "jid": jid, "employer_id": "includedhealth",
        "rec": {
            "title": title, "canonical_url": canon, "apply_url": apply_url,
            "raw_text": raw_text,
            "structured": {"lever": {"title": title, "workplaceType": "remote",
                                     "location": "Remote", "allLocations": ["Remote"]}},
        },
        "ann": {
            "role_family": "case_management", "remote_quote": remote_q,
            "license_quote": lic_q, "rn_quote": lic_q, "compact_rule": "required",
            "specified_licenses": "Active Compact RN license", "conflict": "",
            "location_label": "Remote", "residence_rule": "restricted_states",
            "allowed_residence_states": "Compact NLC states", "work_timezone": "not stated",
            "shift_text": "not stated", "weekend_rule": "unclear",
            "required_experience": "5+ years nursing", "preferred_experience": "not stated",
            "specialty": "Case management", "travel": "not stated",
            "salary_text": "", "posted_at": "2026-12-10", "expires_at": "",
            "review_reason": "synthetic lever fixture",
        },
        "official": {"kind": "official_page", "http_status": 200, "final_url": canon,
                     "body": official_html, "error": None, "evidence_file": "ev/official.html"},
        "apply": {"kind": "apply_entry", "http_status": 200, "final_url": apply_url,
                  "body": apply_html, "error": None, "evidence_file": "ev/apply.html"},
        "fallback": {},
        "probes": {},
        "evidence_files": ["ev/official.html", "ev/apply.html", "ev/raw.txt"],
        "evidence_root": root, "now": NOW,
    }


def run_all():
    results = []

    def add(cid, name, expected, res, extra_pass=None, note=""):
        ok = res.get("status") in ("pending", "rejected") if expected == "blocked" else res.get("status") == "verified"
        if extra_pass is not None:
            ok = bool(ok and extra_pass)
        results.append({
            "id": cid, "name": name, "expected": expected,
            "actual_status": res.get("status"), "pass": bool(ok),
            "reasons": res.get("reasons", []), "hard_invalid": res.get("hard_invalid", []),
            "checks": res.get("checks", {}), "note": note,
        })

    with tempfile.TemporaryDirectory() as td:
        # sanity: the positive fixture must be verified
        base = centene_bundle(os.path.join(td, "p"))
        res = qa_rules.evaluate_bundle(base)
        results.append({"id": "P00", "name": "positive_control_centene", "expected": "verified",
                        "actual_status": res["status"], "pass": res["status"] == "verified",
                        "reasons": res["reasons"], "hard_invalid": res["hard_invalid"],
                        "checks": res["checks"], "note": "fixture sanity check"})

        # T01 HTTP 200 blank page
        b = copy.deepcopy(centene_bundle(os.path.join(td, "t01")))
        b["official"]["body"] = ""
        b["official"]["final_url"] = b["rec"]["canonical_url"]
        b["apply"]["body"] = ""
        b["fallback"]["body"] = json.dumps({"jobPostingInfo": {}})
        _write_files(os.path.join(td, "t01"), {"ev/official.html": "", "ev/apply.html": "x", "ev/cxs.json": "{}"})
        res = qa_rules.evaluate_bundle(b)
        add("T01", "http_200_blank_page", "blocked", res,
            extra_pass=("official_identity_mismatch" in res["reasons"] or "posting_not_open" in res["reasons"]))

        # T02 HTTP 200 closed job
        b = copy.deepcopy(centene_bundle(os.path.join(td, "t02")))
        closed = "<html><head><title>Job has been filled</title></head><body><h1>This job has been filled</h1></body></html>"
        b["official"]["body"] = closed
        b["official"]["final_url"] = "https://jobs.centene.com/us/en/jobs/1676761/closed/"
        _write_files(os.path.join(td, "t02"), {"ev/official.html": closed})
        res = qa_rules.evaluate_bundle(b)
        add("T02", "http_200_closed_job", "blocked", res,
            extra_pass=("closed_posting" in res["hard_invalid"] and res["status"] == "rejected"))

        # T03 redirect to careers homepage
        b = copy.deepcopy(lever_bundle(os.path.join(td, "t03")))
        b["apply"]["final_url"] = "https://jobs.lever.co/includedhealth"
        b["apply"]["redirects"] = [{"status": 302, "from": b["rec"]["apply_url"], "to": b["apply"]["final_url"]}]
        res = qa_rules.evaluate_bundle(b)
        add("T03", "redirect_to_careers_homepage", "blocked", res,
            extra_pass=(not res["checks"]["apply_entry"]))

        # T04 job ID mismatch
        b = copy.deepcopy(centene_bundle(os.path.join(td, "t04")))
        cxs = json.loads(b["fallback"]["body"])
        cxs["jobPostingInfo"]["jobReqId"] = "9999999"
        cxs["jobPostingInfo"]["externalUrl"] = "https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-TX/Other_9999999"
        b["fallback"]["body"] = json.dumps(cxs)
        b["official"]["final_url"] = "https://jobs.centene.com/us/en/jobs/9999999/other/"
        b["official"]["body"] = b["official"]["body"].replace("1676761", "9999999")
        b["rec"]["structured"]["jobpostings"][0]["url"] = "https://jobs.centene.com/us/en/jobs/9999999/other/"
        b["rec"]["structured"]["jobpostings"][0]["identifier"] = "9999999"
        _write_files(os.path.join(td, "t04"), {"ev/official.html": b["official"]["body"], "ev/cxs.json": json.dumps(cxs)})
        res = qa_rules.evaluate_bundle(b)
        add("T04", "job_id_mismatch", "blocked", res,
            extra_pass=("official_identity_mismatch" in res["reasons"] and "apply_identity_mismatch" in res["reasons"]))

        # T05 canApply=false
        b = copy.deepcopy(centene_bundle(os.path.join(td, "t05")))
        cxs = json.loads(b["fallback"]["body"])
        cxs["jobPostingInfo"]["canApply"] = False
        b["fallback"]["body"] = json.dumps(cxs)
        _write_files(os.path.join(td, "t05"), {"ev/cxs.json": json.dumps(cxs)})
        res = qa_rules.evaluate_bundle(b)
        add("T05", "can_apply_false", "blocked", res,
            extra_pass=(not res["checks"]["apply_entry"] and not res["checks"]["apply_flow"]))

        # T06 429 + fallback cannot confirm (original 429 preserved)
        b = copy.deepcopy(centene_bundle(os.path.join(td, "t06")))
        b["apply"]["http_status"] = 429
        b["apply"]["body"] = "<html><body>Too Many Requests</body></html>"
        b["fallback"]["http_status"] = 429
        b["fallback"]["body"] = "<html><body>Too Many Requests</body></html>"
        _write_files(os.path.join(td, "t06"), {"ev/apply.html": b["apply"]["body"], "ev/cxs.json": b["fallback"]["body"]})
        res = qa_rules.evaluate_bundle(b)
        add("T06", "rate_limited_429_fallback_unconfirmed", "blocked", res,
            extra_pass=(res["details"]["apply"].get("http_status") == 429
                        and "rate_limited_fallback_unconfirmed" in res["reasons"]))

        # T07 missing RN quote evidence
        b = copy.deepcopy(centene_bundle(os.path.join(td, "t07")))
        b["ann"]["rn_quote"] = "This RN sentence is not present in the official page."
        res = qa_rules.evaluate_bundle(b)
        add("T07", "missing_rn_evidence", "blocked", res,
            extra_pass=("missing_rn_evidence" in res["reasons"] and not res["checks"]["rn_evidence"]))

        # T08 missing remote quote evidence
        b = copy.deepcopy(centene_bundle(os.path.join(td, "t08")))
        b["ann"]["remote_quote"] = ""
        b["rec"]["structured"]["jobpostings"][0]["jobLocationType"] = None
        b["rec"]["structured"]["jobpostings"][0]["jobLocation"] = {"@type": "Place", "name": "Texas"}
        b["official"]["body"] = b["official"]["body"].replace("Fully remote opportunity working Central Time hours. ", "")
        _write_files(os.path.join(td, "t08"), {"ev/official.html": b["official"]["body"]})
        res = qa_rules.evaluate_bundle(b)
        add("T08", "missing_remote_evidence", "blocked", res,
            extra_pass=("missing_remote_evidence" in res["reasons"] and not res["checks"]["remote_evidence"]))

        # T09 license condition conflict
        b = copy.deepcopy(centene_bundle(os.path.join(td, "t09")))
        b["ann"]["conflict"] = ("Key Details states 'An active Compact Nursing License is required' while "
                                "License/Certification lists LPN licensure.")
        res = qa_rules.evaluate_bundle(b)
        add("T09", "license_condition_conflict", "blocked", res,
            extra_pass=("license_condition_conflict" in res["reasons"]))

        # T10 duplicate jobs and multi-state duplicate posting
        rows = [
            {"employer_id": "centene", "source_job_id": "1680106", "title": "Clinical Review Nurse",
             "location_label": "Remote-LA", "canonical_url": "https://jobs.centene.com/us/en/jobs/1680106/x/",
             "apply_url": "https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-LA/x_1680106/apply"},
            {"employer_id": "centene", "source_job_id": "1680106", "title": "Clinical Review Nurse",
             "location_label": "Remote-AR", "canonical_url": "https://jobs.centene.com/us/en/jobs/1680106/x/",
             "apply_url": "https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-AR/x_1680106/apply"},
            {"employer_id": "centene", "source_job_id": "9999999", "title": "Clinical Review Nurse",
             "location_label": "Remote-LA", "canonical_url": "https://jobs.centene.com/us/en/jobs/9999999/y/",
             "apply_url": "https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-LA/y_9999999/apply"},
        ]
        flags, groups = qa_rules.check_duplicates(rows)
        dup_ok = (0 in flags and 1 in flags and 2 not in flags)
        results.append({
            "id": "T10", "name": "duplicate_and_multistate_duplicate", "expected": "blocked",
            "actual_status": "duplicate_flagged" if dup_ok else "not_flagged",
            "pass": bool(dup_ok), "reasons": ["duplicate_job"] if dup_ok else [],
            "hard_invalid": [], "checks": {"duplicate_flagged": dup_ok},
            "note": f"flagged={sorted(flags)} groups={list(groups)[:2]}",
        })

        # T11 positive: original 429 preserved while CXS confirms the same job
        b = copy.deepcopy(centene_bundle(os.path.join(td, "t11")))
        b["apply"]["http_status"] = 429
        b["apply"]["body"] = "<html><body>Too Many Requests</body></html>"
        _write_files(os.path.join(td, "t11"), {"ev/apply.html": b["apply"]["body"]})
        res = qa_rules.evaluate_bundle(b)
        results.append({
            "id": "T11", "name": "workday_429_preserved_with_cxs_confirmed", "expected": "verified",
            "actual_status": res["status"], "pass": bool(res["status"] == "verified"
                and res["details"]["apply"].get("http_status") == 429
                and res["details"]["apply"].get("original_rate_limited") is True
                and res["details"]["apply"].get("cxs_canApply") is True),
            "reasons": res["reasons"], "hard_invalid": res["hard_invalid"],
            "checks": res["checks"], "note": "original 429 kept; CXS separate fallback",
        })

    passed = sum(1 for r in results if r["pass"])
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "suite": "RN-SUPPLY-01.1 negative and regression tests",
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "all_passed": passed == len(results),
        "cases": results,
    }
    return out


def main():
    out = run_all()
    p = os.path.join(ROOT, "test-results.json")
    json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"tests: {out['passed']}/{out['total']} passed; all_passed={out['all_passed']}")
    for r in out["cases"]:
        print(f"  {r['id']:4s} {r['name']:44s} {r['actual_status']:20s} pass={r['pass']} reasons={r['reasons']}")
    if not out["all_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
