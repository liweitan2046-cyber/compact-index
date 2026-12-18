# -*- coding: utf-8 -*-
"""Build docs/jobs/M5.1-Verification-Manifest.json with hashes of key files."""
import hashlib
import json
import os
import platform
import subprocess
import sys
import time

from tools.jobs import config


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


def tree_hash(dir_path):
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
    return {"exists": True, "file_count": len(files), "tree_sha256": h.hexdigest(),
            "files": [{"path": rel, "sha256": d, "bytes": b} for rel, d, b in files]}


def main():
    root = config.ROOT
    key_files = [
        "data/jobs/config.json", "data/jobs/sources.json", "data/jobs/store/jobs.json",
        "data/jobs/published/remote-rn.json", "data/jobs/published/manifest.json",
        "site/static/jobs/jobs.js", "site/static/jobs/jobs.css", "site/static/jobs/index.template.html",
        "tools/jobs/config.py", "tools/jobs/models.py", "tools/jobs/http_client.py",
        "tools/jobs/sources.py", "tools/jobs/verify.py", "tools/jobs/store.py",
        "tools/jobs/bootstrap.py", "tools/jobs/collect.py", "tools/jobs/publish.py",
        "tools/jobs/public_api.py", "tools/jobs/build_public.py", "tools/jobs/serve.py",
        "tools/jobs/admin.py", "tools/jobs/quality_check.py", "tools/jobs/schedule.py",
        "tools/jobs/make_snapshot.py", "tools/jobs/make_manifest.py",
        "tools/jobs/tests/run_all.py", "tools/jobs/tests/fixtures.py", "tools/jobs/tests/helpers.py",
        "tools/jobs/tests/test_rules.py", "tools/jobs/tests/test_time_boundaries.py",
        "tools/jobs/tests/test_pipeline.py", "tools/jobs/tests/test_web.py", "tools/jobs/tests/js_harness.js",
        "docs/jobs/M5.1-Test-Results.json", "docs/jobs/M5.1-Architecture.md",
        "docs/jobs/M5.1-Operations.md", "docs/jobs/M5.1-Data-Quality.md", "docs/jobs/M5.1-Cost.md",
        "docs/jobs/M5.1-QA.md",
    ]
    # include every collect/quality log present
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
    tp = os.path.join(root, "docs", "jobs", "M5.1-Test-Results.json")
    if os.path.isfile(tp):
        with open(tp, encoding="utf-8") as fh:
            td = json.load(fh)
        tests = {
            "generated_at": td.get("generated_at"), "all_passed": td.get("all_passed"),
            "python_total": td.get("python", {}).get("total"),
            "python_passed": td.get("python", {}).get("passed"),
            "js_total": td.get("frontend_js", {}).get("total"),
            "js_passed": td.get("frontend_js", {}).get("passed"),
            "test_results_sha256": sha256(tp),
        }
    snapshots = {}
    snap_root = os.path.join(root, "research", "rn-supply", "evidence", "snapshots")
    if os.path.isdir(snap_root):
        for n in sorted(os.listdir(snap_root)):
            d = os.path.join(snap_root, n)
            if os.path.isdir(d):
                mp = os.path.join(d, "manifest.json")
                snapshots[n] = {"manifest_sha256": sha256(mp) if os.path.isfile(mp) else None,
                                "has_manifest": os.path.isfile(mp)}
    runs = {}
    for rid in ("m51-reverify-03", "m51-discover-01", "m51-discover-03", "m51-discover-04", "m51-discover-05"):
        lp = os.path.join(logs_dir, f"collect-{rid}.json") if os.path.isdir(logs_dir) else ""
        if lp and os.path.isfile(lp):
            with open(lp, encoding="utf-8") as fh:
                ld = json.load(fh)
            runs[rid] = {"sha256": sha256(lp), "mode": ld.get("mode"), "elapsed_seconds": ld.get("elapsed_seconds"),
                         "now_utc": ld.get("now_utc"), "verification_counts": ld.get("verification_counts"),
                         "discovery": ld.get("discovery"), "store_statuses": ld.get("store_statuses"),
                         "requests": ld.get("requests")}
    out = {
        "version": "m5.1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git": {"branch": git("rev-parse", "--abbrev-ref", "HEAD"), "head": git("rev-parse", "HEAD"),
                "status_short": git("status", "--short").splitlines()},
        "environment": {"python": sys.version.split()[0], "platform": platform.platform(),
                        "node": (subprocess.run(["node", "--version"], capture_output=True, text=True).stdout or "").strip()},
        "tests": tests,
        "runs": runs,
        "snapshots": snapshots,
        "evidence_trees": {
            "m51-reverify-03": tree_hash(os.path.join(root, "research", "rn-supply", "evidence", "m51", "m51-reverify-03")),
            "m51-discover-01": tree_hash(os.path.join(root, "research", "rn-supply", "evidence", "m51", "m51-discover-01")),
            "m51-discover-03": tree_hash(os.path.join(root, "research", "rn-supply", "evidence", "m51", "m51-discover-03")),
            "m51-discover-04": tree_hash(os.path.join(root, "research", "rn-supply", "evidence", "m51", "m51-discover-04")),
            "m51-discover-05": tree_hash(os.path.join(root, "research", "rn-supply", "evidence", "m51", "m51-discover-05")),
        },
        "schedule": {
            "schedule_json": sha256(os.path.join(root, "data", "jobs", "schedule", "schedule.json"))
            if os.path.isfile(os.path.join(root, "data", "jobs", "schedule", "schedule.json")) else None,
        },
        "bundle_manifest": sha256(os.path.join(root, "site", "jobs-dist", "manifest.json"))
        if os.path.isfile(os.path.join(root, "site", "jobs-dist", "manifest.json")) else None,
        "files": files,
    }
    p = os.path.join(root, "docs", "jobs", "M5.1-Verification-Manifest.json")
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print("MANIFEST:", p, "files:", len(files), "missing:", sum(1 for v in files.values() if v.get("missing")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
