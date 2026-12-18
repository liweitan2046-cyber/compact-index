# -*- coding: utf-8 -*-
"""Store/record helpers for offline M5.1 tests."""
import copy
from datetime import timedelta

from tools.jobs import models

T0 = "2026-12-18T01:00:00Z"


def make_record(jid="1676761", employer_id="centene", employer_name="Centene",
                lv=T0, expires_at="", status="verified", title=None, posted_at="2026-12-08",
                now=None, ttl_hours=48, **overrides):
    lv_dt = models.parse_utc(lv)
    now_s = now or lv
    rec = {
        "employer_id": employer_id, "employer_name": employer_name,
        "source_job_id": str(jid),
        "canonical_url": f"https://jobs.centene.com/us/en/jobs/{jid}/clinical-review-nurse/",
        "apply_url": (f"https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-TX/"
                      f"Clinical-Review-Nurse_{jid}/apply"),
        "title": title or "Clinical Review Nurse - Concurrent Review NICU",
        "role_family": "utilization_review",
        "remote_type": "fully_remote", "remote_evidence": "Fully remote opportunity working Central Time hours.",
        "location_label": "Remote-TX", "residence_rule": "not_stated",
        "allowed_residence_states": "unknown", "patient_states": "unknown", "travel": "unknown",
        "license_text": "Requires an RN Compact License or Texas RN license.",
        "rn_license_evidence": "Requires an RN Compact License or Texas RN license.",
        "compact_rule": "accepted", "compact_preferred": False,
        "compact_license_evidence": "Requires an RN Compact License or Texas RN license.",
        "specified_licenses": "RN Compact License OR Texas RN license", "conflict": "",
        "work_timezone": "Central Time", "shift_text": "not stated", "weekend_rule": "unclear",
        "required_experience": "2+ years acute care", "preferred_experience": "not stated",
        "specialty": "NICU concurrent review", "salary_text": "USD $27.02 - $48.55 per hour",
        "posted_at": posted_at, "expires_at": expires_at,
        "first_seen_at": lv, "last_seen_at": lv, "last_verified_at": lv,
        "valid_until": models.compute_valid_until(lv, expires_at, ttl_hours),
        "status": status, "review_reason": "synthetic verified fixture",
        "evidence_path": "research/rn-supply/evidence/m51/synthetic/official.html",
        "evidence_paths": [], "source_http_status": 200, "apply_http_status": 200,
        "fallback_http_status": None, "identity_match": True, "application_available": True,
        "content_hash": "synthetichash", "verification_method": "live_web",
        "verification_errors": [], "pending_reason_codes": [], "change_history": [],
        "allowed_hosts": {"official": ["jobs.centene.com"],
                          "apply": ["centene.wd5.myworkdayjobs.com"]},
        "derived_compact": {"compact_rule": "accepted", "compact_preferred": False, "compact_conflict": False},
        "evaluation_details": {"official": {"explicit_closed": False, "expired_official": False},
                               "apply": {}},
    }
    rec.update(overrides)
    if status == "verified" and "valid_until" not in overrides:
        rec["valid_until"] = models.compute_valid_until(rec.get("last_verified_at"), rec.get("expires_at"), ttl_hours)
    return rec


def make_store(*records):
    store = {"schema_version": "m5.1", "updated_at": T0, "records": {}, "meta": {}}
    for r in records:
        store["records"][models.job_key(r["employer_id"], r["source_job_id"])] = copy.deepcopy(r)
    return store


def iso_after(base, seconds=0, hours=0, minutes=0, days=0):
    return models.iso(models.parse_utc(base) + timedelta(seconds=seconds, hours=hours, minutes=minutes, days=days))
