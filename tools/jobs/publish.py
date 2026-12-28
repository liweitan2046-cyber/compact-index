# -*- coding: utf-8 -*-
"""Safe public data publishing with live-state consistency and safe rollback.

M5.1.1 additions:
  * `revocations.json` ledger records every withdrawal/restore with a version.
  * `state-link.json` links a published directory to the authoritative store so
    the read path can verify current state even when a rebuild has not run yet.
  * `evaluate_public_jobs()` intersects a published snapshot with the latest
    trusted store state + revocation ledger + current time (fail-safe: an
    unreadable store yields "unavailable", never stale jobs).
  * `rollback()` never restores old JSON blindly: it re-validates the target
    snapshot, filters it through current trusted state and recomputes counts,
    valid_until and status before an atomic switch; failures keep current data.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import timedelta

from . import config, models, residence

PUBLIC_FILENAME = "remote-rn.json"
PREVIOUS_FILENAME = "previous.json"
CANDIDATE_FILENAME = "remote-rn.candidate.json"
MANIFEST_FILENAME = "manifest.json"
ROLLBACK_LOG = "rollback-log.jsonl"
REVOCATIONS_FILENAME = "revocations.json"
STATE_LINK_FILENAME = "state-link.json"


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def clean_text(value, limit=400):
    s = models.norm_text(value)
    s = re.sub(r"<[^>]*>", " ", s)
    s = re.sub(r"[\x00-\x1f\x7f]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


def short_license_evidence(text, limit=220):
    s = clean_text(text, limit=1000)
    if len(s) <= limit:
        return s
    cut = s[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut + "..."


def public_job(rec):
    """Whitelist-only projection of an internal verified record."""
    res = residence.parse_residence(
        rec.get("allowed_residence_states", ""),
        rec.get("residence_rule", "not_stated"),
    )
    return {
        "employer_id": rec.get("employer_id", ""),
        "employer_name": clean_text(rec.get("employer_name", ""), 120),
        "source_job_id": str(rec.get("source_job_id", "")),
        "title": clean_text(rec.get("title", ""), 200),
        "role_family": rec.get("role_family", ""),
        "canonical_url": rec.get("canonical_url", ""),
        "apply_url": rec.get("apply_url", ""),
        "remote_type": rec.get("remote_type", ""),
        "compact_rule": rec.get("compact_rule", ""),
        "compact_preferred": bool(rec.get("compact_preferred")),
        "license_evidence_short": short_license_evidence(rec.get("license_text", "")),
        "specified_licenses": clean_text(rec.get("specified_licenses", ""), 240),
        "residence_rule": rec.get("residence_rule", ""),
        "allowed_residence_states": clean_text(rec.get("allowed_residence_states", ""), 240),
        "work_timezone": clean_text(rec.get("work_timezone", "unknown"), 120),
        "shift_text": clean_text(rec.get("shift_text", "unknown"), 240),
        "weekend_rule": rec.get("weekend_rule", ""),
        "required_experience": clean_text(rec.get("required_experience", "unknown"), 240),
        "preferred_experience": clean_text(rec.get("preferred_experience", "unknown"), 240),
        "specialty": clean_text(rec.get("specialty", "unknown"), 160),
        "travel": clean_text(rec.get("travel", "unknown"), 160),
        "salary_text": clean_text(rec.get("salary_text", "unknown"), 160),
        "posted_at": rec.get("posted_at", ""),
        "expires_at": rec.get("expires_at") or "",
        "last_verified_at": rec.get("last_verified_at", ""),
        "valid_until": rec.get("valid_until", ""),
        # M2 business fields (explicit, public-safe projections only):
        # original posting location label (never a residence requirement),
        # short evidence quotes proving remote work and RN qualification, the
        # employer-stated service area, and a boolean conflict flag (the raw
        # internal conflict notes stay private).
        "location_label": clean_text(rec.get("location_label", ""), 120),
        "remote_evidence_short": short_license_evidence(rec.get("remote_evidence", ""), 200),
        "rn_evidence_short": short_license_evidence(rec.get("rn_license_evidence") or rec.get("license_text") or "", 200),
        "patient_states": clean_text(rec.get("patient_states", "unknown"), 160),
        "compact_conflict": bool(str(rec.get("conflict") or "").strip()),
        # M2.3: structured residence wording computed in the data layer so the
        # browser never has to guess residence restrictions from raw prose.
        "residence_scope": res["residence_scope"],
        "allowed_residence_state_codes": res["allowed_residence_state_codes"],
        "excluded_residence_state_codes": res["excluded_residence_state_codes"],
        "residence_restrictions_text": res["residence_restrictions_text"],
        "residence_evidence": res["residence_evidence"],
        "residence_parse_status": res["residence_parse_status"],
    }


def _atomic_write_text(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _atomic_write_json(path, obj, indent=1):
    _atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=indent))


# ---------------------------------------------------------------------------
# Revocation ledger
# ---------------------------------------------------------------------------
def load_revocations(out_dir=None):
    """Return (data, error). error is None, 'missing' or 'invalid:<msg>'."""
    out_dir = out_dir or config.PUBLISHED_DIR
    p = os.path.join(out_dir, REVOCATIONS_FILENAME)
    if not os.path.exists(p):
        return {"version": 0, "updated_at": "", "revoked": {}, "restored": {}}, "missing"
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        if not isinstance(d, dict) or not isinstance(d.get("revoked", {}), dict):
            return None, "invalid:shape"
        d.setdefault("revoked", {})
        d.setdefault("restored", {})
        d.setdefault("version", 0)
        return d, None
    except Exception as e:  # noqa: BLE001
        return None, f"invalid:{e}"


def _ledger_key(job):
    return models.job_key(job.get("employer_id"), job.get("source_job_id"))


def update_revocations(out_dir, store, now=None, reason=""):
    """Synchronise the revocation ledger with current trusted store state.

    Records a revoke event for any previously published / previously revoked /
    formerly verified record that is no longer effectively verified, and a
    restore event when a re-verified record has a newer last_verified_at than
    the revoke event.  Returns the ledger dict and whether it changed.
    """
    out_dir = out_dir or config.PUBLISHED_DIR
    os.makedirs(out_dir, exist_ok=True)
    now_s = models.iso(now or models.utc_now())
    ledger, err = load_revocations(out_dir)
    if ledger is None:
        ledger = {"version": 0, "updated_at": "", "revoked": {}, "restored": {}}
    revoked = dict(ledger.get("revoked") or {})
    restored = dict(ledger.get("restored") or {})
    recs = store.get("records") or {}
    published_keys = set()
    pub_path = os.path.join(out_dir, PUBLIC_FILENAME)
    if os.path.isfile(pub_path):
        try:
            with open(pub_path, encoding="utf-8") as fh:
                pub = json.load(fh)
            published_keys = {_ledger_key(j) for j in (pub.get("jobs") or [])}
        except Exception:  # noqa: BLE001 - corrupted published file must not block revocations
            published_keys = set()
    changed = False
    # 1) restore records that were re-verified after the revoke timestamp
    for key in list(revoked.keys()):
        rec = recs.get(key)
        if not rec:
            continue
        lv = models.parse_utc(rec.get("last_verified_at"))
        rv = models.parse_utc((revoked.get(key) or {}).get("at"))
        if rec.get("status") == "verified" and lv is not None and rv is not None and lv > rv:
            revoked.pop(key, None)
            restored[key] = {"at": now_s, "reason": "reverified_after_revoke",
                             "last_verified_at": rec.get("last_verified_at")}
            changed = True
    # 2) revoke records that are no longer effectively verified
    for key, rec in recs.items():
        st = rec.get("status")
        if st == "verified":
            continue
        if st == "discovered":
            continue
        if st == "pending" and not rec.get("last_verified_at"):
            continue  # never-verified new discovery, never public
        if st == "rejected" and not rec.get("last_verified_at") and key not in published_keys:
            continue  # never-verified rejected discovery
        if key in revoked:
            continue
        revoked[key] = {"at": now_s, "status": st, "reason": reason or "status_not_verified"}
        changed = True
    if changed:
        ledger = {"version": int(ledger.get("version") or 0) + 1, "updated_at": now_s,
                  "revoked": revoked, "restored": restored}
        _atomic_write_json(os.path.join(out_dir, REVOCATIONS_FILENAME), ledger)
    return ledger, changed


def _revoked_active(ledger, key, store_rec=None):
    """True if the latest ledger state says this job must not be public."""
    rev = (ledger or {}).get("revoked", {}).get(key)
    if not rev:
        return False
    if store_rec and store_rec.get("status") == "verified":
        lv = models.parse_utc(store_rec.get("last_verified_at"))
        rv = models.parse_utc(rev.get("at"))
        if lv is not None and rv is not None and lv > rv:
            return False
    return True


# ---------------------------------------------------------------------------
# Store resolution (live state)
# ---------------------------------------------------------------------------
def _norm_path(p):
    return os.path.normcase(os.path.normpath(os.path.abspath(p)))


def resolve_store_path(out_dir, store_path=None):
    """Locate the authoritative store for a published directory.

    Returns None for isolated legacy/test directories (no live store link).
    """
    if store_path:
        return store_path
    out_dir = out_dir or config.PUBLISHED_DIR
    link = os.path.join(out_dir, STATE_LINK_FILENAME)
    if os.path.isfile(link):
        try:
            with open(link, encoding="utf-8") as fh:
                sp = (json.load(fh) or {}).get("store_path") or ""
            if sp:
                return sp
        except Exception:  # noqa: BLE001 - corrupt link -> fail safe live mode below
            return os.path.join(out_dir, "__corrupt_state_link__")
    sib = os.path.join(os.path.dirname(os.path.abspath(out_dir)), "store", "jobs.json")
    if os.path.isfile(sib):
        return sib
    alt = os.path.join(out_dir, "store.json")
    if os.path.isfile(alt):
        return alt
    if _norm_path(out_dir) == _norm_path(config.PUBLISHED_DIR):
        return config.STORE_PATH
    return None


def write_state_link(out_dir, store_path):
    if not store_path:
        return
    _atomic_write_json(os.path.join(out_dir, STATE_LINK_FILENAME),
                       {"store_path": os.path.abspath(store_path), "updated_at": now_iso()})


def _load_store_file(path):
    if not path or not os.path.isfile(path):
        return None, "store_missing"
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        if not isinstance(d, dict) or not isinstance(d.get("records"), dict):
            return None, "store_invalid_shape"
        return d, None
    except Exception as e:  # noqa: BLE001
        return None, f"store_invalid:{e}"


# ---------------------------------------------------------------------------
# Public payload build / validation
# ---------------------------------------------------------------------------
def build_public_payload(store, now=None, cfg=None, generated_at=None, degraded=False, out_dir=None):
    cfg = cfg or config.load_config()
    now = now or models.utc_now()
    generated_at = generated_at or now_iso()
    ttl = cfg.get("verification_ttl_hours", 48)
    ledger = None
    if out_dir:
        ledger, _err = load_revocations(out_dir)
    jobs, skipped = [], []
    for key, rec in sorted(store.get("records", {}).items()):
        eff = models.effective_status(rec, now, ttl)
        if eff != "verified":
            continue
        errors = models.field_compliance(rec, cfg)
        if errors:
            skipped.append({"job_key": key, "errors": errors})
            continue
        hosts = rec.get("allowed_hosts") or {}
        if not verify_host_ok(rec.get("canonical_url"), hosts.get("official")):
            skipped.append({"job_key": key, "errors": ["canonical_host_not_allowed"]})
            continue
        if not verify_host_ok(rec.get("apply_url"), hosts.get("apply")):
            skipped.append({"job_key": key, "errors": ["apply_host_not_allowed"]})
            continue
        if ledger and _revoked_active(ledger, key, rec):
            skipped.append({"job_key": key, "errors": ["revoked_in_ledger"]})
            continue
        pj = public_job(rec)
        lv = models.parse_utc(rec.get("last_verified_at"))
        vu_s = models.compute_valid_until(rec.get("last_verified_at"), rec.get("expires_at"), ttl)
        vu = models.parse_utc(vu_s)
        if lv is None or vu is None or now >= vu or now >= lv + timedelta(hours=ttl):
            continue
        pj["valid_until"] = vu_s
        jobs.append(pj)
    jobs.sort(key=lambda j: (j.get("posted_at") or "", j.get("employer_name") or "", j.get("source_job_id") or ""), reverse=True)
    valid_untils = [j["valid_until"] for j in jobs if j.get("valid_until")]
    top_valid = min(valid_untils) if valid_untils else ""
    employers = sorted({j["employer_id"] for j in jobs})
    if jobs:
        status = "degraded" if degraded else "ok"
    else:
        status = "degraded" if degraded else "empty"
    payload = {
        "generated_at": generated_at,
        "valid_until": top_valid,
        "status": status,
        "total": len(jobs),
        "employer_count": len(employers),
        "jobs": jobs,
    }
    return payload, skipped


def verify_host_ok(url, hosts):
    import urllib.parse
    try:
        u = urllib.parse.urlparse(url or "")
    except Exception:
        return False
    if u.scheme != "https" or not u.netloc:
        return False
    h = u.netloc.lower()
    for a in hosts or []:
        a = a.lower()
        if h == a or h.endswith("." + a):
            return True
    return False


def validate_payload(payload, cfg=None):
    cfg = cfg or config.load_config()
    errors = []
    for k in ("generated_at", "valid_until", "status", "total", "employer_count", "jobs"):
        if k not in payload:
            errors.append(f"missing_top_key:{k}")
    if errors:
        return errors
    if payload["status"] not in ("ok", "empty", "degraded"):
        errors.append("invalid_status")
    jobs = payload["jobs"]
    if not isinstance(jobs, list):
        return errors + ["jobs_not_list"]
    if payload["total"] != len(jobs):
        errors.append("total_mismatch")
    if payload["employer_count"] != len({j.get("employer_id") for j in jobs}):
        errors.append("employer_count_mismatch")
    allowed = set(cfg.get("public_fields") or [])
    forbidden = set(cfg.get("forbidden_public_keys") or [])
    seen = set()
    for j in jobs:
        keys = set(j.keys())
        extra = keys - allowed
        if extra:
            errors.append(f"non_whitelist_fields:{sorted(extra)}")
        leaked = keys & forbidden
        if leaked:
            errors.append(f"forbidden_fields:{sorted(leaked)}")
        key = (j.get("employer_id"), j.get("source_job_id"))
        if key in seen:
            errors.append(f"duplicate_job:{key}")
        seen.add(key)
        for f in ("title", "employer_name", "source_job_id", "canonical_url", "apply_url", "valid_until", "last_verified_at"):
            if not str(j.get(f, "")).strip():
                errors.append(f"empty_public_field:{f}:{key}")
        for f in ("canonical_url", "apply_url"):
            if not str(j.get(f, "")).startswith("https://"):
                errors.append(f"non_https_url:{f}:{key}")
        if j.get("residence_parse_status") not in ("parsed", "not_stated", "ambiguous"):
            errors.append(f"invalid_residence_parse_status:{key}")
        if j.get("residence_scope") not in ("not_stated", "all_us_except", "nlc_states", "nlc_states_except", "listed_states", "unknown"):
            errors.append(f"invalid_residence_scope:{key}")
        for f in ("allowed_residence_state_codes", "excluded_residence_state_codes"):
            val = j.get(f)
            if not isinstance(val, list) or any(not isinstance(c, str) or c not in residence.STATE_NAMES for c in val):
                errors.append(f"invalid_state_codes:{f}:{key}")
        for f, v in j.items():
            if isinstance(v, str):
                low = v.lower()
                if "<script" in low or "javascript:" in low or "onerror=" in low:
                    errors.append(f"unsafe_text:{f}:{key}")
    return errors


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def publish(store, now=None, out_dir=None, cfg=None, generated_at=None, degraded=False, store_path=None):
    cfg = cfg or config.load_config()
    out_dir = out_dir or config.PUBLISHED_DIR
    now = now or models.utc_now()
    os.makedirs(out_dir, exist_ok=True)
    # keep the revocation ledger current before building the snapshot
    try:
        update_revocations(out_dir, store, now=now, reason="publish_sync")
    except Exception:  # noqa: BLE001 - ledger update failure must not bypass validation
        pass
    payload, skipped = build_public_payload(store, now=now, cfg=cfg, generated_at=generated_at,
                                            degraded=degraded, out_dir=out_dir)
    errors = validate_payload(payload, cfg)
    if errors:
        return {"ok": False, "errors": errors, "payload": payload, "skipped": skipped}
    cand_path = os.path.join(out_dir, CANDIDATE_FILENAME)
    cur_path = os.path.join(out_dir, PUBLIC_FILENAME)
    prev_path = os.path.join(out_dir, PREVIOUS_FILENAME)
    tmp_path = cand_path + f".{os.getpid()}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    os.replace(tmp_path, cand_path)
    try:
        with open(cand_path, encoding="utf-8") as fh:
            reread = json.load(fh)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "errors": [f"candidate_read_failed:{e}"], "payload": payload, "skipped": skipped}
    errors2 = validate_payload(reread, cfg)
    if errors2:
        return {"ok": False, "errors": errors2, "payload": payload, "skipped": skipped}
    if os.path.exists(cur_path):
        with open(cur_path, "rb") as src, open(prev_path, "wb") as dst:
            dst.write(src.read())
    os.replace(cand_path, cur_path)
    if store_path is None and _norm_path(out_dir) == _norm_path(config.PUBLISHED_DIR):
        store_path = config.STORE_PATH
    if store_path:
        write_state_link(out_dir, store_path)
    manifest = {
        "version": cfg.get("version", "m5.1"),
        "published_at": generated_at or now_iso(),
        "generated_at": payload["generated_at"],
        "valid_until": payload["valid_until"],
        "status": payload["status"],
        "total": payload["total"],
        "employer_count": payload["employer_count"],
        "sha256": _sha256_file(cur_path),
        "bytes": os.path.getsize(cur_path),
        "skipped": skipped,
    }
    _atomic_write_json(os.path.join(out_dir, MANIFEST_FILENAME), manifest, indent=2)
    return {"ok": True, "errors": [], "payload": payload, "skipped": skipped, "manifest": manifest}


# ---------------------------------------------------------------------------
# Read-time evaluation (used by public_api and rollback)
# ---------------------------------------------------------------------------
def evaluate_public_jobs(jobs_in, out_dir, now, cfg, store=None, store_path=None):
    """Filter snapshot jobs through current trusted state and the clock.

    Returns (jobs, info, filtered). info keys: live, store_path, store_ok,
    ledger_ok, degraded, reasons.
    """
    cfg = cfg or config.load_config()
    ttl = cfg.get("verification_ttl_hours", 48)
    out_dir = out_dir or config.PUBLISHED_DIR
    info = {"live": False, "store_path": "", "store_ok": True, "ledger_ok": True,
            "degraded": False, "reasons": []}
    filtered = []
    ledger, lerr = load_revocations(out_dir)
    if lerr and lerr.startswith("invalid"):
        info["ledger_ok"] = False
        info["degraded"] = True
        info["reasons"].append("revocations_unreadable")
        ledger = None
    sp = resolve_store_path(out_dir, store_path)
    if sp:
        info["live"] = True
        info["store_path"] = sp
        if store is None:
            store, serr = _load_store_file(sp)
            if store is None:
                info["store_ok"] = False
                info["reasons"].append(serr or "store_unavailable")
                return [], info, filtered
        recs = store.get("records") or {}
        allowed = set(cfg.get("public_fields") or [])
        out = []
        for j in jobs_in or []:
            key = _ledger_key(j)
            rec = recs.get(key)
            if not isinstance(rec, dict):
                filtered.append({"job_key": key, "reason": "not_in_live_store"})
                continue
            eff = models.effective_status(rec, now, ttl)
            if eff != "verified":
                filtered.append({"job_key": key, "reason": f"live_status_{eff}"})
                continue
            ferrs = models.field_compliance(rec, cfg)
            if ferrs:
                filtered.append({"job_key": key, "reason": "field_compliance", "errors": ferrs})
                continue
            hosts = rec.get("allowed_hosts") or {}
            if not verify_host_ok(rec.get("canonical_url"), hosts.get("official")):
                filtered.append({"job_key": key, "reason": "canonical_host_not_allowed"})
                continue
            if not verify_host_ok(rec.get("apply_url"), hosts.get("apply")):
                filtered.append({"job_key": key, "reason": "apply_host_not_allowed"})
                continue
            if ledger and _revoked_active(ledger, key, rec):
                filtered.append({"job_key": key, "reason": "revoked_in_ledger"})
                continue
            lv = models.parse_utc(rec.get("last_verified_at"))
            vu_s = models.compute_valid_until(rec.get("last_verified_at"), rec.get("expires_at"), ttl)
            vu = models.parse_utc(vu_s)
            if lv is None or vu is None or now >= vu or now >= lv + timedelta(hours=ttl):
                filtered.append({"job_key": key, "reason": "expired_at_read_time"})
                continue
            pj = public_job(rec)
            pj["valid_until"] = vu_s
            # whitelist re-projection
            out.append({k: pj.get(k) for k in (cfg.get("public_fields") or []) if k in allowed})
        out.sort(key=lambda j: (j.get("posted_at") or "", j.get("employer_name") or "", j.get("source_job_id") or ""), reverse=True)
        return out, info, filtered
    # legacy isolated mode (no live store available): published snapshot + clock + ledger
    allowed = set(cfg.get("public_fields") or [])
    out = []
    for j in jobs_in or []:
        key = _ledger_key(j)
        if ledger and _revoked_active(ledger, key, None):
            filtered.append({"job_key": key, "reason": "revoked_in_ledger"})
            continue
        vu = models.parse_utc(j.get("valid_until"))
        lv = models.parse_utc(j.get("last_verified_at"))
        if vu is None or now >= vu:
            filtered.append({"job_key": key, "reason": "expired_valid_until"})
            continue
        if lv is None or now >= lv + timedelta(hours=ttl):
            filtered.append({"job_key": key, "reason": "expired_ttl"})
            continue
        out.append({k: j.get(k) for k in (cfg.get("public_fields") or []) if k in allowed})
    out.sort(key=lambda j: (j.get("posted_at") or "", j.get("employer_name") or "", j.get("source_job_id") or ""), reverse=True)
    return out, info, filtered


def rollback(out_dir=None, cfg=None, now=None, store=None, store_path=None):
    """Safe public-data rollback filtered through the latest trusted state.

    Never restores old JSON blindly; target snapshot is validated, every job is
    re-checked against current store state / revocation ledger / clock, counts
    and valid_until are recomputed, and the switch is atomic. Failures leave the
    current safe version untouched.
    """
    cfg = cfg or config.load_config()
    out_dir = out_dir or config.PUBLISHED_DIR
    now = now or models.utc_now()
    cur_path = os.path.join(out_dir, PUBLIC_FILENAME)
    prev_path = os.path.join(out_dir, PREVIOUS_FILENAME)
    if not os.path.exists(prev_path):
        return {"ok": False, "error": "no_previous_version"}
    try:
        with open(prev_path, encoding="utf-8") as fh:
            prev = json.load(fh)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": "previous_corrupt", "detail": str(e)}
    errors = validate_payload(prev, cfg)
    if errors:
        return {"ok": False, "error": "previous_invalid", "errors": errors}
    jobs, info, filtered = evaluate_public_jobs(prev.get("jobs") or [], out_dir, now, cfg,
                                                store=store, store_path=store_path)
    if info.get("live") and not info.get("store_ok"):
        return {"ok": False, "error": "store_unavailable_for_rollback", "reasons": info.get("reasons")}
    valid_untils = [j["valid_until"] for j in jobs if j.get("valid_until")]
    employers = sorted({j.get("employer_id") for j in jobs})
    status = "ok" if jobs else "empty"
    if jobs and info.get("degraded"):
        status = "degraded"
    payload = {
        "generated_at": now_iso(),
        "valid_until": min(valid_untils) if valid_untils else "",
        "status": status,
        "total": len(jobs),
        "employer_count": len(employers),
        "jobs": jobs,
    }
    errs2 = validate_payload(payload, cfg)
    if errs2:
        return {"ok": False, "error": "rollback_validation_failed", "errors": errs2}
    before = {}
    if os.path.exists(cur_path):
        try:
            with open(cur_path, encoding="utf-8") as fh:
                b = json.load(fh)
            before = {"generated_at": b.get("generated_at"), "total": b.get("total")}
            with open(cur_path, "rb") as src, open(os.path.join(out_dir, "before-rollback.json"), "wb") as dst:
                dst.write(src.read())
        except Exception:  # noqa: BLE001
            before = {"generated_at": None, "total": None}
    try:
        tmp = cur_path + f".rollback.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, cur_path)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": "rollback_write_failed", "detail": str(e)}
    entry = {
        "at": now_iso(), "action": "rollback",
        "target_previous_generated_at": prev.get("generated_at"),
        "target_total": prev.get("total"),
        "before_generated_at": before.get("generated_at"),
        "before_total": before.get("total"),
        "restored_total": payload["total"],
        "restored_employer_count": payload["employer_count"],
        "restored_keys": [models.job_key(j.get("employer_id"), j.get("source_job_id")) for j in jobs],
        "filtered": filtered,
        "live_store_checked": bool(info.get("live")),
        "store_path": info.get("store_path", ""),
        "sha256": _sha256_file(cur_path),
    }
    try:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, ROLLBACK_LOG), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 - log failure must not undo safe switch
        pass
    # refresh manifest so the published metadata matches the rolled-back file
    try:
        _atomic_write_json(os.path.join(out_dir, MANIFEST_FILENAME), {
            "version": cfg.get("version", "m5.1"),
            "published_at": now_iso(),
            "generated_at": payload["generated_at"],
            "valid_until": payload["valid_until"],
            "status": payload["status"],
            "total": payload["total"],
            "employer_count": payload["employer_count"],
            "sha256": entry["sha256"],
            "bytes": os.path.getsize(cur_path),
            "rollback": True,
        }, indent=2)
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "entry": entry, "payload": payload, "filtered": filtered}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Safe public data rollback (filters through latest trusted state)")
    ap.add_argument("--rollback", action="store_true", help="roll back to previous.json through live-state filtering")
    ap.add_argument("--now", default="", help="override current UTC time (ISO8601) for testing")
    args = ap.parse_args(argv)
    if not args.rollback:
        ap.error("--rollback is required")
    now = models.parse_utc(args.now) if args.now else None
    res = rollback(now=now)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
