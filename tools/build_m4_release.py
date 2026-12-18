#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the M4 release-candidate bundle + checksum manifest.

Packages the default (production-config) candidate build ``.tmp/m4-preview/off``
(the same content as ``site/dist`` built from ``data/site.json`` with
``jobs.mode=off``), records source commit and data snapshot hashes, and
writes ``docs/M4/release-candidate/`` artifacts.  No deployment is performed.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREVIEW = ROOT / ".tmp" / "m4-preview"
DOCS = ROOT / "docs" / "M4"
OUT = DOCS / "release-candidate"
EVID = ROOT / ".tmp" / "m4-evidence"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args) -> str:
    return subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8").stdout.strip()


def manifest_of(root: Path) -> tuple[str, dict]:
    files = {}
    for f in sorted(root.rglob("*")):
        if f.is_file():
            files[str(f.relative_to(root)).replace("\\", "/")] = sha256_file(f)
    h = hashlib.sha256()
    for k, v in files.items():
        h.update(f"{k}:{v}\n".encode("utf-8"))
    return h.hexdigest(), files


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    EVID.mkdir(parents=True, exist_ok=True)
    dist = PREVIEW / "off"
    manifest_sha, files = manifest_of(dist)

    zip_path = OUT / "compact-index-m4-candidate.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel, _digest in files.items():
            zf.write(dist / rel, "site-dist/" + rel)
    zip_sha = sha256_file(zip_path)

    def data_hash(rel: str) -> str | None:
        p = ROOT / rel
        return sha256_file(p) if p.is_file() else None

    manifest = {
        "artifact": "compact-index-m4-candidate",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "candidate": {
            "branch": "feature/v2-release-candidate",
            "source_commit": git("rev-parse", "HEAD"),
            "m3_remote_commit": git("rev-parse", "origin/feature/v2-policy-jobs-integration"),
            "previous_production_commit": "9ba97a3",
            "origin_main": git("rev-parse", "origin/main"),
            "working_tree_dirty": bool(git("status", "--porcelain")),
            "note": "Source commit is the M4 code commit; docs/evidence commit follows separately and does not change build output.",
        },
        "build": {
            "command": "python -B -X utf8 site/build.py  (COMPACT_DIST_DIR=.tmp/m4-preview/off, default data/site.json)",
            "mode": "off",
            "jobs_mode_config": json.loads((ROOT / "data/site.json").read_text(encoding="utf-8"))["jobs"]["mode"],
            "html_pages": len(list(dist.rglob("*.html"))),
            "sitemap_urls": (dist / "sitemap.xml").read_text(encoding="utf-8").count("<loc>"),
            "feed_entries": (dist / "changes/feed.xml").read_text(encoding="utf-8").count("<entry"),
            "files": len(files),
            "manifest_sha256": manifest_sha,
            "files_sha256": files,
        },
        "modes_verified": {
            "off": {"html": 375, "sitemap": 374},
            "sample": {"html": 376, "sitemap": 374},
            "live": {"html": 376, "sitemap": 374},
        },
        "data_snapshot_sha256": {
            "data/compacts.json": data_hash("data/compacts.json"),
            "data/compact-states.json": data_hash("data/compact-states.json"),
            "data/endorsements.json": data_hash("data/endorsements.json"),
            "data/states.json": data_hash("data/states.json"),
            "data/changes.json": data_hash("data/changes.json"),
            "data/site.json": data_hash("data/site.json"),
            "data/jobs/samples.json": data_hash("data/jobs/samples.json"),
            "data/jobs/sources.json": data_hash("data/jobs/sources.json"),
            "data/jobs/published/remote-rn.json": data_hash("data/jobs/published/remote-rn.json"),
            "data/jobs/published/revocations.json": data_hash("data/jobs/published/revocations.json"),
            "data/jobs/store/jobs.json": data_hash("data/jobs/store/jobs.json"),
        },
        "protection_checklist": [
            "data/site.json jobs.mode remains off",
            "$39 State-to-State Licensure Playbook unchanged (price_usd 39, one-time, live)",
            "Compact Change Alerts remains $99 annual not_offered_at_launch; no $19 product or reminder page",
            "no production deployment, no DNS change, no merge to main, no production payment change",
            "jobs scheduler not enabled; jobs publish data files not bundled in dist",
            "12 Twelve Tools / Findly footer attribution preserved (link gate PASS)",
        ],
        "artifact": {"file": zip_path.name, "bytes": zip_path.stat().st_size, "sha256": zip_sha},
        "rollback": {
            "previous_static_version": "origin/main 9ba97a3 (see M4-Rollback.md; local rebuild manifest in .tmp/m4-evidence/rollback.json)",
            "instructions": "docs/M4/M4-Rollback.md",
        },
    }
    manifest_path = OUT / "release-manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    sums = [
        f"{zip_sha}  {zip_path.name}",
        f"{sha256_file(manifest_path)}  {manifest_path.name}",
    ]
    (OUT / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")

    # Self-verify: extract and compare every file hash against manifest
    verify_dir = EVID / "release-verify"
    if verify_dir.exists():
        import shutil
        shutil.move(str(verify_dir), str(EVID / f"release-verify-{int(datetime.now().timestamp())}"))
    verify_dir.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(verify_dir)
    root = verify_dir / "site-dist"
    ok = True
    mismatches = []
    for rel, digest in files.items():
        f = root / rel
        if not f.is_file() or sha256_file(f) != digest:
            ok = False
            mismatches.append(rel)
    result = {"verified": ok, "files": len(files), "mismatches": mismatches[:10], "zip_sha256": zip_sha,
              "manifest_sha256": sha256_file(manifest_path), "source_commit": manifest["candidate"]["source_commit"]}
    (EVID / "release-bundle.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("verified", "files", "zip_sha256", "manifest_sha256", "source_commit")}, ensure_ascii=False, indent=1))
    print("zip_bytes", zip_path.stat().st_size)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
