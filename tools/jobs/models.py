# -*- coding: utf-8 -*-
"""Data model, enums, time rules and field compliance for M5.1 jobs."""
import hashlib
import re
from datetime import datetime, timedelta, timezone

STATES = ("discovered", "pending", "verified", "expired", "closed", "rejected", "archived")
PUBLIC_STATES = ("verified",)
ROLE_FAMILIES = ("utilization_review", "case_management", "telephone_triage")
REMOTE_TYPES = ("fully_remote",)
COMPACT_RULES = ("required", "accepted", "not_accepted", "unclear")
RESIDENCE_RULES = ("not_stated", "required_in_state", "restricted_to_posting_locations",
                   "restricted_states", "restricted_time_zones")
WEEKEND_RULES = ("required", "explicitly_free", "unclear")

REQUIRED_FIELDS = (
    "employer_id", "employer_name", "source_job_id", "canonical_url", "apply_url",
    "title", "role_family", "remote_type", "remote_evidence", "location_label",
    "residence_rule", "travel", "license_text", "rn_license_evidence",
    "compact_rule", "specified_licenses", "work_timezone", "shift_text",
    "weekend_rule", "required_experience", "preferred_experience", "specialty",
    "salary_text", "posted_at", "first_seen_at", "last_seen_at", "last_verified_at",
    "valid_until", "status", "review_reason", "evidence_path", "source_http_status",
    "apply_http_status", "identity_match", "application_available", "content_hash",
    "verification_method",
)

UNKNOWN_VALUES = ("", "unknown", "not stated", "unclear", "not disclosed", "null", "none")


def utc_now():
    return datetime.now(timezone.utc)


def iso(dt):
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(value):
    """Parse ISO timestamps / dates into aware UTC datetime. Date-only -> 00:00:00Z."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    s = str(value).strip()
    if not s or s.lower() in ("unknown", "unclear", "null", "none"):
        return None
    s2 = s.replace("Z", "+00:00")
    s2 = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s2)
    s2 = s2.replace(" 00:00:00T23:59", "")
    try:
        d = datetime.fromisoformat(s2)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc)
    except Exception:
        pass
    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=timezone.utc)
        except Exception:
            return None
    return None


def deadline_utc(expires_at):
    """Employer deadline in UTC.

    Date-only values have no timezone information; M5.1 uses the conservative
    policy of 00:00:00Z on that date so a job is never shown after the date
    starts anywhere in the world. Explicit timestamps are converted to UTC.
    """
    d = parse_utc(expires_at)
    return d


def is_date_only(value):
    return bool(value) and bool(re.match(r"^\d{4}-\d{2}-\d{2}$", str(value).strip()))


def compute_valid_until(last_verified_at, expires_at, ttl_hours=48):
    """valid_until = min(last_verified_at + TTL, employer deadline)."""
    lv = parse_utc(last_verified_at)
    if lv is None:
        return ""
    base = lv + timedelta(hours=ttl_hours)
    dl = deadline_utc(expires_at)
    if dl is not None and dl < base:
        base = dl
    return iso(base)


def effective_status(rec, now=None, ttl_hours=48):
    """Status computed from stored evidence + current time (never trusted blindly)."""
    now = now or utc_now()
    st = rec.get("status")
    if st in ("rejected", "closed", "archived", "discovered", "pending", "expired"):
        return st
    if st != "verified":
        return "pending"
    vu = parse_utc(rec.get("valid_until"))
    if vu is None or now >= vu:
        return "expired"
    dl = deadline_utc(rec.get("expires_at"))
    if dl is not None and now >= dl:
        return "expired"
    lv = parse_utc(rec.get("last_verified_at"))
    if lv is None or lv > now + timedelta(minutes=5) or now >= lv + timedelta(hours=ttl_hours):
        return "expired"
    return "verified"


def norm_text(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def content_hash(text):
    return hashlib.sha256(norm_text(text).encode("utf-8")).hexdigest()


def job_key(employer_id, source_job_id):
    return f"{employer_id}:{source_job_id}"


def split_key(key):
    emp, _, jid = str(key).partition(":")
    return emp, jid


def is_unknown(value):
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return False
    return str(value).strip().lower() in UNKNOWN_VALUES


def is_https_url(url):
    return bool(url) and str(url).startswith("https://") and " " not in str(url)


def field_compliance(rec, cfg=None):
    """Return list of compliance errors for an internal record."""
    errors = []
    for f in REQUIRED_FIELDS:
        if f not in rec:
            errors.append(f"missing_field:{f}")
    for f in ("employer_id", "employer_name", "source_job_id", "title", "canonical_url",
              "apply_url", "role_family", "remote_type", "remote_evidence", "location_label",
              "license_text", "rn_license_evidence", "specified_licenses",
              "posted_at", "first_seen_at", "last_seen_at", "last_verified_at",
              "valid_until", "status", "review_reason", "evidence_path"):
        # "compact_rule" is validated against COMPACT_RULES below; its "unclear" value is a
        # legitimate classification (not missing data) and must remain publishable.
        if is_unknown(rec.get(f)):
            errors.append(f"empty_field:{f}")
    if rec.get("role_family") not in ROLE_FAMILIES:
        errors.append("enum:role_family")
    if rec.get("remote_type") not in REMOTE_TYPES:
        errors.append("enum:remote_type")
    if rec.get("compact_rule") not in COMPACT_RULES:
        errors.append("enum:compact_rule")
    if rec.get("residence_rule") not in RESIDENCE_RULES:
        errors.append("enum:residence_rule")
    if rec.get("weekend_rule") not in WEEKEND_RULES:
        errors.append("enum:weekend_rule")
    if rec.get("status") not in STATES:
        errors.append("enum:status")
    if not isinstance(rec.get("compact_preferred"), bool):
        errors.append("type:compact_preferred")
    if not isinstance(rec.get("identity_match"), bool):
        errors.append("type:identity_match")
    if not isinstance(rec.get("application_available"), bool):
        errors.append("type:application_available")
    if rec.get("residence_rule") in ("required_in_state", "restricted_states"):
        if is_unknown(rec.get("allowed_residence_states")):
            errors.append("cross:allowed_residence_states_missing")
    if rec.get("residence_rule") == "not_stated" and not is_unknown(rec.get("allowed_residence_states")):
        errors.append("cross:allowed_residence_states_unexpected")
    if rec.get("residence_rule") == "restricted_time_zones" and not is_unknown(rec.get("allowed_residence_states")):
        errors.append("cross:allowed_residence_states_unexpected_tz")
    if rec.get("compact_rule") in ("required", "accepted") and is_unknown(rec.get("compact_license_evidence")):
        errors.append("cross:compact_evidence_missing")
    if rec.get("compact_preferred") and rec.get("compact_rule") == "not_accepted":
        errors.append("cross:compact_preferred_with_not_accepted")
    if not is_https_url(rec.get("canonical_url")):
        errors.append("url:canonical_url")
    if not is_https_url(rec.get("apply_url")):
        errors.append("url:apply_url")
    pd = parse_utc(rec.get("posted_at"))
    lv = parse_utc(rec.get("last_verified_at"))
    if pd is None:
        errors.append("date:posted_at_invalid")
    if lv is None:
        errors.append("date:last_verified_at_invalid")
    if pd and lv and pd > lv + timedelta(days=1):
        errors.append("cross:posted_after_verified")
    exp = rec.get("expires_at")
    if exp:
        ed = parse_utc(exp)
        if ed is None:
            errors.append("date:expires_at_invalid")
        elif pd and ed < pd:
            errors.append("cross:expires_before_posted")
    if rec.get("status") == "verified":
        vu = parse_utc(rec.get("valid_until"))
        if vu is None:
            errors.append("date:valid_until_invalid")
        else:
            expected = compute_valid_until(rec.get("last_verified_at"), rec.get("expires_at"),
                                           (cfg or {}).get("verification_ttl_hours", 48))
            if expected and vu != parse_utc(expected):
                errors.append("cross:valid_until_mismatch")
        if rec.get("identity_match") is not True:
            errors.append("cross:verified_without_identity")
        if rec.get("application_available") is not True:
            errors.append("cross:verified_without_application")
    if not isinstance(rec.get("change_history"), list):
        errors.append("type:change_history")
    return sorted(set(errors))


def new_record(employer_id, employer_name, source_job_id, title, canonical_url, apply_url,
               role_family, source_site_key, now_iso, evidence_path="", posted_at="",
               expires_at="", location_label="", raw_location=""):
    """Create a discovered record; every non-public field has an explicit default."""
    return {
        "employer_id": employer_id, "employer_name": employer_name,
        "source_job_id": str(source_job_id), "canonical_url": canonical_url or "",
        "apply_url": apply_url or "", "title": title or "", "role_family": role_family or "",
        "remote_type": "", "remote_evidence": "", "location_label": location_label or "",
        "residence_rule": "", "allowed_residence_states": "", "patient_states": "unknown",
        "travel": "unknown", "license_text": "", "rn_license_evidence": "",
        "compact_rule": "", "compact_preferred": False, "compact_license_evidence": "",
        "specified_licenses": "", "conflict": "", "work_timezone": "unknown",
        "shift_text": "unknown", "weekend_rule": "", "required_experience": "unknown",
        "preferred_experience": "unknown", "specialty": "unknown", "salary_text": "unknown",
        "posted_at": posted_at or "", "expires_at": expires_at or "",
        "first_seen_at": now_iso, "last_seen_at": now_iso, "last_verified_at": "",
        "valid_until": "", "status": "discovered", "review_reason": "",
        "evidence_path": evidence_path or "", "evidence_paths": [],
        "source_http_status": None, "apply_http_status": None, "fallback_http_status": None,
        "identity_match": False, "application_available": False, "content_hash": "",
        "verification_method": "", "verification_errors": [], "reviewed_at": "",
        "change_history": [], "source_site_key": source_site_key,
        "pending_reason_codes": [], "raw_location": raw_location or "",
        "allowed_hosts": [],
    }


def diff_fields(old, new, fields):
    """Return {field: [old, new]} for fields whose values changed."""
    out = {}
    for f in fields:
        a = old.get(f)
        b = new.get(f)
        if isinstance(a, list) or isinstance(b, list):
            if (a or []) != (b or []):
                out[f] = [a, b]
        elif (a if a is not None else "") != (b if b is not None else ""):
            out[f] = [a, b]
    return out
