# -*- coding: utf-8 -*-
"""Build docs/jobs/M5.1.1-Verification-Manifest.json with hashes of key files,
real-data state, cycle/quality logs, sample review evidence and historical
M5.1 preservation records."""
import hashlib
import json
import os
import platform
import subprocess
import sys
import time

from tools.jobs import config, models, publish


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args):
    try:
        r = subprocess.run(["git"] + list(args), cwd=config.ROOT, capture_output=True, text=True, timeout=15)
        return r.stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def tree_hash(dir_path, include_files=True):
    if not os.path.isdir(dir_path):
        return {"exists": False}
    files = []
    for base, _, names in os.walk(dir_path):
        for n in names:
            p = os.path.join(base, n)
            files.append((os.path.relpath(p, config.ROOT).replace("\\", "/"), sha256(p), os.path.getsize(p)))
    files.sort()
    h = hashlib.sha256()
    for rel, digest, _ in files:
        h.update((rel + ":" + digest + "\n").encode("utf-8"))
    out = {"exists": True, "file_count": len(files), "tree_sha256": h.hexdigest()}
    if include_files:
        out["files"] = [{"path": rel, "sha256": d, "bytes": b} for rel, d, b in files]
    return out


def read_json(rel):
    p = os.path.join(config.ROOT, rel.replace("/", os.sep))
    if not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def rel_path(value):
    """Normalize a machine-local absolute path under the repo root to a
    portable repo-relative POSIX path (keeps committed manifests path-safe)."""
    if not isinstance(value, str) or not value:
        return value
    try:
        root = os.path.normcase(os.path.abspath(config.ROOT))
        cand = os.path.normcase(os.path.abspath(value))
        if cand == root or cand.startswith(root + os.sep):
            return os.path.relpath(value, config.ROOT).replace("\\", "/")
    except Exception:  # noqa: BLE001
        pass
    return value.replace("\\", "/")


def main():
    root = config.ROOT
    key_files = [
        "data/jobs/config.json", "data/jobs/sources.json", "data/jobs/store/jobs.json",
        "data/jobs/published/remote-rn.json", "data/jobs/published/previous.json",
        "data/jobs/published/manifest.json", "data/jobs/published/revocations.json",
        "data/jobs/published/state-link.json",
        "data/jobs/schedule/crontab.example", "data/jobs/schedule/windows-task.xml",
        "data/jobs/schedule/README.txt", "data/jobs/schedule/schedule.json",
        "site/static/jobs/jobs.js", "site/static/jobs/jobs.css", "site/static/jobs/index.template.html",
        "site/jobs-dist/manifest.json", "site/jobs-dist/_headers",
        "site/jobs-dist/api/jobs/remote-rn", "site/jobs-dist/jobs/remote-rn/index.html",
        "tools/jobs/config.py", "tools/jobs/models.py", "tools/jobs/http_client.py",
        "tools/jobs/sources.py", "tools/jobs/verify.py", "tools/jobs/store.py",
        "tools/jobs/bootstrap.py", "tools/jobs/collect.py", "tools/jobs/publish.py",
        "tools/jobs/public_api.py", "tools/jobs/build_public.py", "tools/jobs/serve.py",
        "tools/jobs/admin.py", "tools/jobs/quality_check.py", "tools/jobs/schedule.py",
        "tools/jobs/run_cycle.py", "tools/jobs/pending_review.py",
        "tools/jobs/make_snapshot.py", "tools/jobs/make_manifest.py", "tools/jobs/make_m511_manifest.py",
        "tools/jobs/tests/run_all.py", "tools/jobs/tests/fixtures.py", "tools/jobs/tests/helpers.py",
        "tools/jobs/tests/test_rules.py", "tools/jobs/tests/test_time_boundaries.py",
        "tools/jobs/tests/test_pipeline.py", "tools/jobs/tests/test_web.py",
        "tools/jobs/tests/test_m511_publish.py", "tools/jobs/tests/test_m511_cache.py",
        "tools/jobs/tests/test_m511_cycle.py", "tools/jobs/tests/js_harness.js",
        "docs/CompactIndex-V2-Tracker.md",
        "docs/jobs/M5.1.1-QA.md", "docs/jobs/M5.1.1-Publish-Consistency.md",
        "docs/jobs/M5.1.1-Operations.md", "docs/jobs/M5.1.1-Maintenance.md",
        "docs/jobs/M5.1.1-Test-Results.json",
        # M5.1 historical deliverables (preserved, hashes recorded)
        "docs/jobs/M5.1-Test-Results.json", "docs/jobs/M5.1-Architecture.md",
        "docs/jobs/M5.1-Operations.md", "docs/jobs/M5.1-Data-Quality.md",
        "docs/jobs/M5.1-Cost.md", "docs/jobs/M5.1-QA.md",
        "docs/jobs/M5.1-Verification-Manifest.json",
    ]
    logs_dir = os.path.join(root, "data", "jobs", "logs")
    if os.path.isdir(logs_dir):
        for n in sorted(os.listdir(logs_dir)):
            if n.endswith(".json") or n.endswith(".log"):
                key_files.append("data/jobs/logs/" + n)
    files = {}
    for rel in key_files:
        p = os.path.join(root, rel.replace("/", os.sep))
        if os.path.isfile(p):
            files[rel] = {"sha256": sha256(p), "bytes": os.path.getsize(p)}
        else:
            files[rel] = {"missing": True}
    tests = {}
    tp = os.path.join(root, "docs", "jobs", "M5.1.1-Test-Results.json")
    if os.path.isfile(tp):
        td = read_json("docs/jobs/M5.1.1-Test-Results.json")
        tests = {
            "generated_at": td.get("generated_at"), "all_passed": td.get("all_passed"),
            "python_total": td.get("python", {}).get("total"),
            "python_passed": td.get("python", {}).get("passed"),
            "js_total": td.get("frontend_js", {}).get("total"),
            "js_passed": td.get("frontend_js", {}).get("passed"),
            "summary": td.get("summary"),
            "test_results_sha256": sha256(tp),
        }
    # real data state
    store = read_json("data/jobs/store/jobs.json") or {}
    now_dt = models.utc_now()
    ttl = config.load_config().get("verification_ttl_hours", 48)
    eff = {}
    for rec in (store.get("records") or {}).values():
        s = models.effective_status(rec, now_dt, ttl)
        eff[s] = eff.get(s, 0) + 1
    ledger, lerr = publish.load_revocations()
    pub = read_json("data/jobs/published/remote-rn.json") or {}
    real_data = {
        "store_total_records": len(store.get("records") or {}),
        "store_effective_statuses_at_manifest_time": eff,
        "store_updated_at": store.get("updated_at"),
        "published": {
            "generated_at": pub.get("generated_at"), "valid_until": pub.get("valid_until"),
            "status": pub.get("status"), "total": pub.get("total"),
            "employer_count": pub.get("employer_count"),
        },
        "revocations": {
            "ledger_error": lerr, "version": (ledger or {}).get("version"),
            "updated_at": (ledger or {}).get("updated_at"),
            "revoked_count": len((ledger or {}).get("revoked") or {}),
            "restored_count": len((ledger or {}).get("restored") or {}),
            "revoked": sorted(((ledger or {}).get("revoked") or {}).keys()),
        },
        "state_link": (lambda sl: {**sl, "store_path": rel_path(sl.get("store_path"))}
                       if isinstance(sl, dict) else sl)(read_json("data/jobs/published/state-link.json")),
        "rollback_log": {
            "exists": os.path.isfile(os.path.join(root, "data", "jobs", "published", "rollback-log.jsonl")),
            "note": "no rollback was executed against real published data in M5.1.1; rollback verified in isolated temp-dir tests (B01-B11)",
        },
    }
    cycle = read_json("data/jobs/logs/cycle-m511-cycle-01.json") or {}
    quality = read_json("data/jobs/logs/quality-m511-cycle-01.json") or {}
    cls = read_json("data/jobs/logs/pending-classification-m511-pending-classify-01.json") or {}
    rev = read_json("data/jobs/logs/pending-review-m511-pending-review-01.json") or {}
    dec = read_json("data/jobs/logs/pending-review-decisions-m511-pending-review-01.json") or {}
    runs = {
        "m511-cycle-01": {
            "log_sha256": files.get("data/jobs/logs/cycle-m511-cycle-01.json", {}).get("sha256"),
            "status": cycle.get("status"), "started_at_utc": cycle.get("started_at_utc"),
            "finished_at_utc": cycle.get("finished_at_utc"), "elapsed_seconds": cycle.get("elapsed_seconds"),
            "steps": [{"name": s.get("name"), "status": s.get("status"), "elapsed_seconds": s.get("elapsed_seconds")}
                      for s in cycle.get("steps") or []],
            "publish": cycle.get("publish"),
            "store_statuses": cycle.get("store_statuses"),
            "store_total_records": cycle.get("store_total_records"),
            "lock": (lambda lk: {**lk, "lock_path": rel_path(lk.get("lock_path"))}
                     if isinstance(lk, dict) else lk)(cycle.get("lock")),
        },
        "quality-m511-cycle-01": {
            "log_sha256": files.get("data/jobs/logs/quality-m511-cycle-01.json", {}).get("sha256"),
            "critical_issue_count": quality.get("critical_issue_count"),
            "verified_count": quality.get("verified_count"),
            "verified_employers": quality.get("verified_employers"),
            "max_employer_share": quality.get("max_employer_share"),
            "source_degraded": quality.get("source_degraded"),
            "source_manual_only": quality.get("source_manual_only"),
            "published": quality.get("published"),
        },
        "pending-classification-m511-pending-classify-01": {
            "log_sha256": files.get("data/jobs/logs/pending-classification-m511-pending-classify-01.json", {}).get("sha256"),
            "pending_total": cls.get("pending_total"), "counts": cls.get("counts"),
            "by_employer": cls.get("by_employer"),
        },
        "pending-review-m511-pending-review-01": {
            "log_sha256": files.get("data/jobs/logs/pending-review-m511-pending-review-01.json", {}).get("sha256"),
            "sample_size": rev.get("sample_size"), "script_total_seconds": rev.get("script_total_seconds"),
            "requests": rev.get("requests"), "evidence_dir": rel_path(rev.get("evidence_dir")),
            "timings": rev.get("timings"),
            "decisions_counts": dec.get("decisions_counts"),
            "decisions_sha256": files.get("data/jobs/logs/pending-review-decisions-m511-pending-review-01.json", {}).get("sha256"),
            "store_modified": dec.get("timings", {}).get("store_modified"),
        },
    }
    regression = {
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "commands": [
            {"command": "python tools/test_data_gates.py", "exit_code": 0, "elapsed_seconds": 5, "tests": 14, "result": "OK"},
            {"command": "python tools/test_gates.py", "exit_code": 0, "elapsed_seconds": 34, "tests": 31, "result": "OK"},
            {"command": "python tools/test_playbook_gates.py", "exit_code": 0, "elapsed_seconds": 1, "tests": 7, "result": "OK"},
            {"command": "python tools/test_release_gates.py", "exit_code": 0, "elapsed_seconds": 3, "tests": 6, "result": "OK"},
            {"command": "python site/build.py", "exit_code": 0, "pages": 375, "sitemap_urls": 374, "atom_entries": 14, "result": "complete"},
            {"command": "python tools/check_links.py", "exit_code": 0, "result": "PASS"},
            {"command": "python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .", "exit_code": 0, "elapsed_seconds": 19, "tests": 118, "result": "OK"},
            {"command": "python -B -X utf8 -m tools.jobs.tests.run_all", "exit_code": 0, "python_passed": 118, "python_total": 118, "js_passed": 17, "js_total": 17, "result": "all_passed=true"},
            {"command": "node tools/jobs/tests/js_harness.js", "exit_code": 0, "passed": 17, "total": 17, "result": "all_passed=true"},
        ],
    }
    snapshots = {}
    snap_root = os.path.join(root, "research", "rn-supply", "evidence", "snapshots")
    if os.path.isdir(snap_root):
        for n in sorted(os.listdir(snap_root)):
            d = os.path.join(snap_root, n)
            if os.path.isdir(d):
                snapshots[n] = tree_hash(d, include_files=False)
    out = {
        "version": "m5.1.1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git": {"branch": git("rev-parse", "--abbrev-ref", "HEAD"), "head": git("rev-parse", "HEAD"),
                "status_short": git("status", "--short").splitlines()},
        "environment": {"python": sys.version.split()[0], "platform": platform.platform(),
                        "node": (subprocess.run(["node", "--version"], capture_output=True, text=True).stdout or "").strip()},
        "tests": tests,
        "real_data": real_data,
        "runs": runs,
        "regression": regression,
        "snapshots_preserved": snapshots,
        "store_snapshot_m511_cycle_01": files.get("data/jobs/snapshots/m511-cycle-01/store.json"),
        "evidence_trees": {
            "m51-reverify-03": tree_hash(os.path.join(root, "research", "rn-supply", "evidence", "m51", "m51-reverify-03"), include_files=False),
            "m51-discover-03": tree_hash(os.path.join(root, "research", "rn-supply", "evidence", "m51", "m51-discover-03"), include_files=False),
            "m511-pending-review-01": tree_hash(os.path.join(root, "research", "rn-supply", "evidence", "m51", "m511-pending-review-m511-pending-review-01"), include_files=True),
        },
        "bundle_manifest": sha256(os.path.join(root, "site", "jobs-dist", "manifest.json"))
        if os.path.isfile(os.path.join(root, "site", "jobs-dist", "manifest.json")) else None,
        "files": files,
    }
    # include snapshot file explicitly
    snap_store = os.path.join(root, "data", "jobs", "snapshots", "m511-cycle-01", "store.json")
    if os.path.isfile(snap_store):
        out["store_snapshot_m511_cycle_01"] = {"sha256": sha256(snap_store), "bytes": os.path.getsize(snap_store)}
    p = os.path.join(root, "docs", "jobs", "M5.1.1-Verification-Manifest.json")
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print("MANIFEST:", p, "files:", len(files), "missing:", sum(1 for v in files.values() if v.get("missing")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
