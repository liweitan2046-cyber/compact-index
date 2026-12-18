# -*- coding: utf-8 -*-
"""Internal job store: persistence, state transitions, audit trail, snapshots."""
import copy
import json
import os
import time
from datetime import timedelta

from . import config, models, verify

CHANGE_FIELDS = (
    "title", "canonical_url", "apply_url", "location_label", "posted_at", "expires_at",
    "license_text", "rn_license_evidence", "compact_rule", "compact_preferred",
    "specified_licenses", "remote_evidence", "residence_rule", "allowed_residence_states",
    "work_timezone", "weekend_rule", "salary_text", "status", "content_hash",
)


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def empty_store():
    return {"schema_version": "m5.1", "updated_at": now_iso(), "records": {},
            "meta": {"last_collect_at": "", "last_publish_at": "", "runs": []}}


def load_store(path=None):
    path = path or config.STORE_PATH
    if not os.path.exists(path):
        return empty_store()
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    data.setdefault("records", {})
    data.setdefault("meta", {})
    return data


def save_store(store, path=None):
    path = path or config.STORE_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    store["updated_at"] = now_iso()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(store, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def snapshot_store(run_id, store, root=None):
    root = root or config.SNAPSHOTS_DIR
    d = os.path.join(root, run_id)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "store.json")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(store, fh, ensure_ascii=False, indent=1)
    return p


def append_review(entry, path=None):
    path = path or config.REVIEWS_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def record_change(rec, change):
    rec.setdefault("change_history", []).append(change)


ANN_FIELD_MAP = (
    ("role_family", "role_family"), ("residence_rule", "residence_rule"),
    ("allowed_residence_states", "allowed_residence_states"), ("weekend_rule", "weekend_rule"),
    ("location_label", "location_label"), ("specified_licenses", "specified_licenses"),
    ("work_timezone", "work_timezone"), ("shift_text", "shift_text"),
    ("required_experience", "required_experience"), ("preferred_experience", "preferred_experience"),
    ("specialty", "specialty"), ("travel", "travel"), ("salary_text", "salary_text"),
    ("posted_at", "posted_at"), ("expires_at", "expires_at"),
)


def sync_annotations(rec, ann, ev=None):
    """Copy verified annotation values into the record's public-facing fields."""
    ann = ann or {}
    for rec_f, ann_f in ANN_FIELD_MAP:
        if ann_f in ann and ann.get(ann_f) is not None:
            rec[rec_f] = ann.get(ann_f)
    if "remote_quote" in ann:
        q = (ev or {}).get("details", {}).get("quotes", {}).get("remote", {}).get("evidence") or ann.get("remote_quote") or ""
        rec["remote_evidence"] = q or rec.get("remote_evidence", "")
    if "license_quote" in ann:
        rec["license_text"] = ann.get("license_quote") or rec.get("license_text", "")
    if "rn_quote" in ann or "license_quote" in ann:
        rec["rn_license_evidence"] = ann.get("rn_quote") or ann.get("license_quote") or rec.get("rn_license_evidence", "")
    if "compact_rule" in ann:
        rec["compact_rule"] = ann.get("compact_rule") or rec.get("compact_rule", "")
    if "compact_preferred" in ann:
        rec["compact_preferred"] = bool(ann.get("compact_preferred"))
    if "compact_license_evidence" in ann and ann.get("compact_license_evidence"):
        rec["compact_license_evidence"] = ann.get("compact_license_evidence")
    elif "license_quote" in ann and rec.get("compact_rule") in ("required", "accepted"):
        rec["compact_license_evidence"] = ann.get("license_quote") or rec.get("compact_license_evidence", "")
    if "conflict" in ann:
        rec["conflict"] = ann.get("conflict") or ""
    if "review_reason" in ann and ann.get("review_reason"):
        rec["review_reason"] = ann.get("review_reason")
    if (ev or {}).get("checks", {}).get("remote_evidence"):
        rec["remote_type"] = "fully_remote"
    return rec


def apply_evaluation(rec, ev, now_iso, evidence, cfg, verification_method="live_web", annotations=None):
    """Apply an evaluate_bundle() result to a store record.

    Never trusts a previous status: every transition is derived from `ev` and
    recorded in change_history when the state or key fields change.
    """
    before = {"status": rec.get("status"), "fields": {k: rec.get(k) for k in CHANGE_FIELDS}}
    if annotations is not None:
        sync_annotations(rec, annotations, ev)
    rec["status"] = ev["status"]
    rec["review_reason"] = rec.get("review_reason") or ""
    rec["verification_errors"] = list(ev.get("reasons") or [])
    rec["pending_reason_codes"] = list(ev.get("reasons") or []) if ev["status"] == "pending" else []
    rec["verification_method"] = verification_method
    rec["checks"] = dict(ev.get("checks") or {})
    rec["last_seen_at"] = now_iso
    rec["evidence_path"] = (evidence.get("official") or {}).get("evidence_path") or rec.get("evidence_path") or ""
    rec["evidence_paths"] = evidence.get("paths") or rec.get("evidence_paths") or []
    rec["source_http_status"] = (evidence.get("official") or {}).get("http_status")
    rec["apply_http_status"] = (evidence.get("apply") or {}).get("http_status")
    rec["fallback_http_status"] = (evidence.get("fallback") or {}).get("http_status")
    rec["identity_match"] = bool((ev.get("checks") or {}).get("official_identity")
                                 and (ev.get("checks") or {}).get("apply_identity"))
    rec["application_available"] = bool((ev.get("checks") or {}).get("apply_entry"))
    rec["content_hash"] = (evidence.get("official") or {}).get("content_hash") or rec.get("content_hash") or ""
    rec["evidence_fetched_at"] = (evidence.get("official") or {}).get("fetched_at") or ""
    rec["last_verified_at"] = now_iso if ev["status"] in ("verified", "expired") or (ev.get("checks") or {}).get("official_source") else rec.get("last_verified_at", "")
    if ev["status"] == "verified":
        rec["valid_until"] = models.compute_valid_until(now_iso, rec.get("expires_at"),
                                                        cfg.get("verification_ttl_hours", 48))
    else:
        rec["valid_until"] = rec.get("valid_until") or ""
    rec["derived_compact"] = ev.get("derived")
    rec["evaluation_details"] = {
        "official": (ev.get("details") or {}).get("official"),
        "apply": (ev.get("details") or {}).get("apply"),
        "quotes": (ev.get("details") or {}).get("quotes"),
        "fields": (ev.get("details") or {}).get("fields"),
        "timing": (ev.get("details") or {}).get("timing"),
    }
    after = {"status": rec.get("status"), "fields": {k: rec.get(k) for k in CHANGE_FIELDS}}
    if before["status"] != after["status"]:
        record_change(rec, {"at": now_iso, "type": "status_change",
                            "from": before["status"], "to": after["status"],
                            "reasons": list(ev.get("reasons") or [])})
    diffs = models.diff_fields(before["fields"], after["fields"], CHANGE_FIELDS)
    if diffs:
        record_change(rec, {"at": now_iso, "type": "field_change", "changes": diffs})
    return rec


def manual_action(store, key, action, reason, operator="local-admin", now=None, cfg=None,
                  evidence_note=""):
    """Apply a manual review action; hard rules can never be bypassed.

    Actions: confirm, reject, close, archive, reopen (to pending).
    Returns (ok, message, record_or_none).
    """
    cfg = cfg or config.load_config()
    now = now or models.utc_now()
    now_s = models.iso(now)
    rec = store["records"].get(key)
    if rec is None:
        return False, "record_not_found", None
    if not str(reason or "").strip():
        return False, "reason_required", rec
    before = rec.get("status")
    effective = models.effective_status(rec, now)
    if action == "confirm":
        # hard rules: cannot confirm expired / closed / missing identity / no application
        if rec.get("status") in ("closed", "rejected", "archived"):
            return False, "hard_rule_closed_or_rejected", rec
        if effective == "expired":
            return False, "hard_rule_expired", rec
        if not rec.get("identity_match"):
            return False, "hard_rule_missing_identity", rec
        if not rec.get("application_available"):
            return False, "hard_rule_application_unavailable", rec
        lv_dt = models.parse_utc(rec.get("last_verified_at"))
        ttl_h = (cfg or {}).get("verification_ttl_hours", 48)
        if lv_dt is None or lv_dt > now + timedelta(minutes=5) or now >= lv_dt + timedelta(hours=ttl_h):
            return False, "hard_rule_expired", rec
        if rec.get("expires_at") and models.deadline_utc(rec["expires_at"]) and now >= models.deadline_utc(rec["expires_at"]):
            return False, "hard_rule_employer_deadline_passed", rec
        ev = rec.get("evaluation_details") or {}
        if (ev.get("official") or {}).get("explicit_closed"):
            return False, "hard_rule_official_closed", rec
        if (ev.get("official") or {}).get("expired_official"):
            return False, "hard_rule_official_expired", rec
        if rec.get("status") not in ("pending", "verified"):
            return False, "hard_rule_not_confirmable_state", rec
        rec["status"] = "verified"
        rec["reviewed_at"] = now_s
        rec["review_reason"] = (rec.get("review_reason") or "").strip()
        rec["valid_until"] = models.compute_valid_until(rec.get("last_verified_at") or now_s,
                                                        rec.get("expires_at"),
                                                        cfg.get("verification_ttl_hours", 48))
        rec["pending_reason_codes"] = []
        rec["verification_errors"] = []
        rec["review_override"] = {"operator": operator, "at": now_s, "reason": reason}
        msg = "confirmed"
    elif action == "reject":
        rec["status"] = "rejected"
        rec["reviewed_at"] = now_s
        rec["review_override"] = {"operator": operator, "at": now_s, "reason": reason}
        msg = "rejected"
    elif action == "close":
        rec["status"] = "closed"
        rec["reviewed_at"] = now_s
        rec["review_override"] = {"operator": operator, "at": now_s, "reason": reason}
        msg = "closed"
    elif action == "archive":
        rec["status"] = "archived"
        rec["reviewed_at"] = now_s
        rec["review_override"] = {"operator": operator, "at": now_s, "reason": reason}
        msg = "archived"
    elif action == "reopen":
        if effective == "expired":
            return False, "hard_rule_expired", rec
        rec["status"] = "pending"
        rec["reviewed_at"] = now_s
        rec["review_override"] = {"operator": operator, "at": now_s, "reason": reason}
        msg = "reopened_to_pending"
    else:
        return False, "unknown_action", rec
    rec.setdefault("change_history", []).append({
        "at": now_s, "type": "manual_" + action, "from": before, "to": rec["status"],
        "reason": reason, "operator": operator, "evidence": evidence_note,
    })
    append_review({
        "at": now_s, "job_key": key, "action": action, "operator": operator,
        "before_status": before, "after_status": rec["status"], "reason": reason,
        "evidence": evidence_note or rec.get("evidence_path") or "",
    })
    return True, msg, rec
