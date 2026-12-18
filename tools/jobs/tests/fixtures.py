# -*- coding: utf-8 -*-
"""Synthetic evidence bundle fixtures for M5.1 rule tests (no network)."""
import copy
import json
import os

NOW = "2026-12-18T01:00:00Z"
TTL = 48


def write_files(root, files):
    for rel, content in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content if content is not None else "x")


def base_config():
    return {"verification_ttl_hours": TTL, "clock_skew_seconds": 300}


def centene_bundle(root, now=NOW):
    """Positive control: Centene Workday posting, fully remote, Compact accepted."""
    jid = "1676761"
    canon = "https://jobs.centene.com/us/en/jobs/1676761/clinical-review-nurse-concurrent-review-nicu/"
    apply_url = ("https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-TX/"
                 "Clinical-Review-Nurse---Concurrent-Review-NICU_1676761/apply")
    title = "Clinical Review Nurse - Concurrent Review NICU"
    remote_q = "Fully remote opportunity working Central Time hours."
    lic_q = "Requires an RN Compact License or Texas RN license."
    raw_text = (f"{title} {remote_q} {lic_q} "
                "License/Certification: RN - Registered Nurse - State Licensure and/or Compact State Licensure.")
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
            "externalUrl": ("https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-TX/"
                            "Clinical-Review-Nurse---Concurrent-Review-NICU_1676761"),
            "jobDescription": "<p>" + ("Review inpatient care. " * 20) + "</p>",
        }
    }
    files = {
        "ev/official.html": official_html,
        "ev/apply.html": apply_html,
        "ev/cxs.json": json.dumps(cxs),
        "ev/raw.txt": raw_text,
    }
    write_files(root, files)
    return {
        "site": "centene", "jid": jid, "employer_id": "centene",
        "rec": {
            "title": title, "canonical_url": canon, "apply_url": apply_url,
            "current_text": f"{title} {remote_q} {lic_q}",
            "structured": {"jobpostings": [jp], "page_title": title,
                           "visible_text": f"{remote_q} {lic_q}"},
            "allowed_hosts": {"official": ["jobs.centene.com"],
                              "apply": ["centene.wd5.myworkdayjobs.com"]},
        },
        "ann": {
            "role_family": "utilization_review", "remote_quote": remote_q,
            "license_quote": lic_q, "rn_quote": lic_q, "compact_rule": "accepted",
            "compact_preferred": False,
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
                     "body": official_html, "error": None, "fetched_at": now,
                     "evidence_file": "ev/official.html"},
        "apply": {"kind": "workday_apply_page", "http_status": 200, "final_url": apply_url,
                  "body": apply_html, "error": None, "fetched_at": now,
                  "evidence_file": "ev/apply.html"},
        "fallback": {"kind": "workday_cxs_job_detail", "http_status": 200,
                     "body": json.dumps(cxs), "error": None, "fetched_at": now,
                     "evidence_file": "ev/cxs.json"},
        "probes": {},
        "evidence_files": ["ev/official.html", "ev/apply.html", "ev/cxs.json", "ev/raw.txt"],
        "evidence_root": root, "now": now, "last_verified_at": now,
        "require_last_verified": True, "config": base_config(), "resolved_apply_url": "",
    }


def lever_bundle(root, now=NOW):
    jid = "eae812ab-f23f-437f-bf12-d829fe28a7a7"
    canon = f"https://jobs.lever.co/includedhealth/{jid}"
    apply_url = f"https://jobs.lever.co/includedhealth/{jid}/apply"
    title = "CA Licensed Nurse Care Manager, Adult"
    remote_q = "Deliver integrated remote care as a telehealth nurse."
    lic_q = "Active Compact RN license in good standing is required."
    raw_text = f"{title} {remote_q} {lic_q} 5+ years of experience in nursing"
    official_html = (
        f"<html><head><title>Included Health - {title}</title></head><body><p>{raw_text}</p></body></html>")
    apply_html = (
        f"<html><head><title>Included Health - {title}</title></head><body>"
        f"<form><input type='file' name='resume'><input name='email'>"
        f"<button>Submit application</button></form><p>{jid}</p></body></html>")
    files = {"ev/official.html": official_html, "ev/apply.html": apply_html, "ev/raw.txt": raw_text}
    write_files(root, files)
    return {
        "site": "lever", "jid": jid, "employer_id": "includedhealth",
        "rec": {
            "title": title, "canonical_url": canon, "apply_url": apply_url,
            "current_text": raw_text,
            "structured": {"lever": {"title": title, "workplaceType": "remote",
                                     "location": "Remote", "allLocations": ["Remote"]}},
            "allowed_hosts": {"official": ["jobs.lever.co", "api.lever.co"], "apply": ["jobs.lever.co"]},
        },
        "ann": {
            "role_family": "case_management", "remote_quote": remote_q,
            "license_quote": lic_q, "rn_quote": lic_q, "compact_rule": "required",
            "compact_preferred": False,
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
                     "body": official_html, "error": None, "fetched_at": now,
                     "evidence_file": "ev/official.html"},
        "apply": {"kind": "apply_entry", "http_status": 200, "final_url": apply_url,
                  "body": apply_html, "error": None, "fetched_at": now,
                  "evidence_file": "ev/apply.html"},
        "fallback": {}, "probes": {},
        "evidence_files": ["ev/official.html", "ev/apply.html", "ev/raw.txt"],
        "evidence_root": root, "now": now, "last_verified_at": now,
        "require_last_verified": True, "config": base_config(), "resolved_apply_url": "",
    }


def clone(b):
    return copy.deepcopy(b)


def rewrite_official(b, html_body, root, kind=None, final_url=None):
    """Replace official body and keep the evidence file in sync."""
    b["official"]["body"] = html_body
    if kind:
        b["official"]["kind"] = kind
    if final_url:
        b["official"]["final_url"] = final_url
    rel = b["official"]["evidence_file"]
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(html_body or "x")
    b["rec"].pop("current_text", None)
    b["rec"].pop("structured", None)
    return b


def rewrite_apply(b, html_body, root, status=None, final_url=None):
    b["apply"]["body"] = html_body
    if status is not None:
        b["apply"]["http_status"] = status
    if final_url is not None:
        b["apply"]["final_url"] = final_url
    rel = b["apply"]["evidence_file"]
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(html_body or "x")
    return b


def rewrite_fallback(b, cxs_dict, root, status=None):
    body = json.dumps(cxs_dict) if not isinstance(cxs_dict, str) else cxs_dict
    b["fallback"]["body"] = body
    if status is not None:
        b["fallback"]["http_status"] = status
    rel = b["fallback"]["evidence_file"]
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(body or "x")
    return b
