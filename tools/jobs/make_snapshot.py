# -*- coding: utf-8 -*-
"""Create an independent M5.1 supply snapshot from the current store.

Preserves prior snapshots (2026-12-17, 2026-12-18) untouched and writes a new
directory under research/rn-supply/evidence/snapshots/<label>/ with CSV/JSON
exports and a sha256 manifest.

Usage: python -m tools.jobs.make_snapshot [--label 2026-12-18-m51] [--now ISO]
"""
import argparse
import csv
import hashlib
import json
import os
import sys

from tools.jobs import config, models, store as store_mod

SNAP_ROOT = os.path.join(config.ROOT, "research", "rn-supply", "evidence", "snapshots")

VERIFIED_COLS = [
    "job_key", "employer_id", "employer_name", "source_job_id", "title", "role_family",
    "canonical_url", "apply_url", "remote_type", "remote_evidence", "location_label",
    "residence_rule", "allowed_residence_states", "work_timezone", "shift_text",
    "weekend_rule", "license_text", "rn_license_evidence", "compact_rule",
    "compact_preferred", "compact_license_evidence", "specified_licenses", "conflict",
    "required_experience", "preferred_experience", "specialty", "travel", "salary_text",
    "posted_at", "expires_at", "first_seen_at", "last_seen_at", "last_verified_at",
    "valid_until", "status", "evidence_path", "source_http_status", "apply_http_status",
    "fallback_http_status", "identity_match", "application_available",
    "verification_method", "review_reason", "pending_reason_codes",
]


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def make_snapshot(label="2026-12-18-m51", now=None):
    now = now or models.utc_now()
    now_s = models.iso(now)
    cfg = config.load_config()
    store = store_mod.load_store()
    out = os.path.join(SNAP_ROOT, label)
    os.makedirs(out, exist_ok=True)
    buckets = {"verified": [], "pending": [], "expired": [], "closed": [], "rejected": [], "archived": [], "discovered": []}
    for key, rec in sorted(store["records"].items()):
        eff = models.effective_status(rec, now, cfg.get("verification_ttl_hours", 48))
        row = {c: rec.get(c, "") for c in VERIFIED_COLS}
        row["job_key"] = key
        if isinstance(row["pending_reason_codes"], (list, dict)):
            row["pending_reason_codes"] = ";".join(map(str, row["pending_reason_codes"]))
        row["effective_status"] = eff
        buckets.setdefault(eff, []).append(row)
    written = []

    def write_csv(name, rows):
        p = os.path.join(out, name)
        cols = VERIFIED_COLS + ["effective_status"]
        with open(p, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow(r)
        written.append(p)
        return len(rows)

    counts = {}
    counts["verified"] = write_csv("verified-jobs.csv", buckets.get("verified", []))
    for b in ("pending", "expired", "closed", "rejected", "archived", "discovered"):
        if buckets.get(b):
            counts[b] = write_csv(f"{b}-jobs.csv", buckets[b])
    store_copy = os.path.join(out, "store.json")
    with open(store_copy, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(store, fh, ensure_ascii=False, indent=1)
    written.append(store_copy)
    employers = sorted({r["employer_id"] for r in buckets.get("verified", [])})
    summary = {
        "label": label, "generated_at": now_s,
        "store_total_records": len(store["records"]),
        "effective_counts": {k: len(v) for k, v in buckets.items() if v},
        "verified_count": counts["verified"], "verified_employers": len(employers),
        "employers": employers,
        "verification_ttl_hours": cfg.get("verification_ttl_hours", 48),
        "store_updated_at": store.get("updated_at"),
        "meta": store.get("meta"),
    }
    sp = os.path.join(out, "summary.json")
    with open(sp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=1)
    written.append(sp)
    manifest = {
        "label": label, "generated_at": now_s, "files": {},
        "note": "M5.1 independent snapshot; earlier 2026-12-17 and 2026-12-18 snapshots are preserved untouched.",
    }
    for p in sorted(written):
        manifest["files"][os.path.basename(p)] = {"sha256": _sha256(p), "bytes": os.path.getsize(p)}
    mp = os.path.join(out, "manifest.json")
    with open(mp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    return {"dir": out, "summary": summary, "manifest": manifest}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Create M5.1 independent supply snapshot")
    ap.add_argument("--label", default="2026-12-18-m51")
    ap.add_argument("--now", default="")
    args = ap.parse_args(argv)
    now = models.parse_utc(args.now) if args.now else None
    res = make_snapshot(args.label, now=now)
    print(json.dumps({"dir": res["dir"], "summary": res["summary"]}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
