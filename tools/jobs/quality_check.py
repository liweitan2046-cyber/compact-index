# -*- coding: utf-8 -*-
"""Full data quality check (M5.1 section 7) with structured log output.

Usage: python -m tools.jobs.quality_check [--now ISO] [--run-id ID]
Writes data/jobs/logs/quality-<run_id>.json. Exit code 1 on critical issues.
"""
import argparse
import json
import os
import sys
import time

from . import config, models, publish, store as store_mod, verify


def run_check(now=None, run_id=None):
    cfg = config.load_config()
    now = now or models.utc_now()
    now_s = models.iso(now)
    run_id = run_id or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    store = store_mod.load_store()
    ttl = cfg.get("verification_ttl_hours", 48)
    issues = []
    eff_counts = {}
    rows = []
    verified = []
    for key, rec in sorted(store["records"].items()):
        eff = models.effective_status(rec, now, ttl)
        eff_counts[eff] = eff_counts.get(eff, 0) + 1
        if eff == "verified":
            verified.append(rec)
            errs = models.field_compliance(rec, cfg)
            if errs:
                issues.append({"job_key": key, "type": "field_compliance", "errors": errs})
            ep = rec.get("evidence_path") or ""
            if not ep or not os.path.exists(os.path.join(config.ROOT, ep)):
                issues.append({"job_key": key, "type": "evidence_missing", "path": ep})
            lv = models.parse_utc(rec.get("last_verified_at"))
            if lv is None or lv > now:
                issues.append({"job_key": key, "type": "invalid_last_verified_at"})
        rows.append({"job_key": key, "stored": rec.get("status"), "effective": eff,
                     "employer_id": rec.get("employer_id"),
                     "compact_rule": rec.get("compact_rule"),
                     "compact_preferred": rec.get("compact_preferred"),
                     "last_verified_at": rec.get("last_verified_at"),
                     "valid_until": rec.get("valid_until")})
    # duplicate check over active (non-rejected/archived) records
    active = [r for r in store["records"].values()
              if models.effective_status(r, now, ttl) in ("verified", "pending")]
    flags, groups = verify.check_duplicates(active)
    for i in sorted(flags):
        issues.append({"job_key": models.job_key(active[i]["employer_id"], active[i]["source_job_id"]),
                       "type": "duplicate_job", "matched_by": flags[i]})
    # published payload consistency
    payload, skipped = publish.build_public_payload(store, now=now, cfg=cfg)
    pub_path = os.path.join(config.PUBLISHED_DIR, publish.PUBLIC_FILENAME)
    pub_state = {"exists": os.path.exists(pub_path), "total": None, "matches_store": None}
    if pub_state["exists"]:
        try:
            with open(pub_path, encoding="utf-8") as fh:
                pub = json.load(fh)
            pub_state["total"] = pub.get("total")
            # read-time API filters by now, so compare through public_api
            from . import public_api
            code, headers, resp = public_api.public_response(config.PUBLISHED_DIR, now=now, cfg=cfg)
            pub_state["api_total"] = resp.get("total")
            pub_state["api_status"] = resp.get("status")
            store_keys = {models.job_key(j["employer_id"], j["source_job_id"]) for j in payload["jobs"]}
            api_keys = {models.job_key(j["employer_id"], j["source_job_id"]) for j in resp.get("jobs") or []}
            pub_state["matches_store"] = store_keys == api_keys
            if store_keys != api_keys:
                issues.append({"type": "published_store_mismatch",
                               "store_only": sorted(store_keys - api_keys),
                               "api_only": sorted(api_keys - store_keys)})
        except Exception as e:  # noqa: BLE001
            issues.append({"type": "published_read_error", "error": str(e)})
    # source health
    try:
        sources_map, _ = config.load_sources()
    except Exception:  # noqa: BLE001
        sources_map = {}
    bad_sources = [{"employer_id": eid, "consecutive_failures": s.get("consecutive_failures"),
                    "last_error": s.get("last_error")}
                   for eid, s in sources_map.items()
                   if int(s.get("consecutive_failures") or 0) >= 3 and s.get("status") != "manual_only"]
    for s in bad_sources:
        issues.append({"type": "source_degraded", **s})
    # known manual-only sources (captcha/TLS blocked, human verification only) are a
    # permanent, documented condition, not a transient cycle degradation; report them
    # separately so they never force every published payload into "degraded".
    manual_only_sources = [{"employer_id": eid, "consecutive_failures": s.get("consecutive_failures"),
                            "last_error": s.get("last_error")}
                           for eid, s in sources_map.items() if s.get("status") == "manual_only"]
    for s in manual_only_sources:
        issues.append({"type": "source_manual_only", **s})
    employers = {}
    for rec in verified:
        employers[rec["employer_id"]] = employers.get(rec["employer_id"], 0) + 1
    max_share = round(max(employers.values()) / len(verified), 4) if verified and employers else 0.0
    report = {
        "run_id": run_id, "checked_at": now_s, "store_total_records": len(store["records"]),
        "effective_counts": eff_counts, "verified_count": len(verified),
        "verified_employers": len(employers), "employer_breakdown": employers,
        "max_employer_share": max_share,
        "published": pub_state,
        "skipped_by_publish": skipped,
        "source_degraded": bad_sources,
        "source_manual_only": manual_only_sources,
        "issues": issues,
        "critical_issue_count": len([i for i in issues if i.get("type") in (
            "field_compliance", "evidence_missing", "duplicate_job", "published_store_mismatch",
            "invalid_last_verified_at", "published_read_error")]),
        "rows": rows,
    }
    os.makedirs(config.LOGS_DIR, exist_ok=True)
    out_path = os.path.join(config.LOGS_DIR, f"quality-{run_id}.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)
    report["log_path"] = out_path
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description="Full jobs data quality check")
    ap.add_argument("--now", default="")
    ap.add_argument("--run-id", default="")
    args = ap.parse_args(argv)
    now = models.parse_utc(args.now) if args.now else None
    rep = run_check(now=now, run_id=args.run_id or None)
    print(f"QUALITY {rep['run_id']} at {rep['checked_at']}: records={rep['store_total_records']} "
          f"verified={rep['verified_count']} employers={rep['verified_employers']} "
          f"max_share={rep['max_employer_share']} issues={len(rep['issues'])} "
          f"critical={rep['critical_issue_count']}")
    print("LOG:", rep["log_path"])
    return 0 if rep["critical_issue_count"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
