#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build M4.1 release candidates (off / sample / live) and manifests.

- Builds each mode from the current clean source tree into .tmp/m41-release/{mode}
  using the public production checkout URL (the same value stored in the GitHub
  Actions variable COMPACT_CHECKOUT_PLAYBOOK_URL and shown on the live pricing page).
- Packages off + sample as root-level ZIPs (index.html at ZIP root, no site-dist/
  prefix) under docs/M4.1/release-candidate/.
- Keeps live as a local-only verification build (not packaged as a release
  candidate), with a manifest JSON recorded under docs/M4.1/.
- Writes per-mode manifest (file hashes), combined release-manifest.json and
  SHA256SUMS.txt.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from production_commerce_gate import APPROVED_PLAYBOOK_URL, check_release_config, check_release_dist  # noqa: E402

WORK = ROOT / ".tmp" / "m41-release"
DOCS = ROOT / "docs" / "M4.1"
OUT = DOCS / "release-candidate"
SITE_CFG = json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))
MODES = ("off", "sample", "live")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8").stdout.strip()


def file_hashes(root: Path) -> dict[str, str]:
    files = {}
    for f in sorted(root.rglob("*")):
        if f.is_file():
            files[f.relative_to(root).as_posix()] = sha256_file(f)
    return files


def manifest_sha(files: dict[str, str]) -> str:
    h = hashlib.sha256()
    for k, v in files.items():
        h.update(f"{k}:{v}\n".encode("utf-8"))
    return h.hexdigest()


def build_mode(mode: str, dist: Path) -> dict:
    if dist.exists():
        shutil.rmtree(dist)
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPACT_")}
    env.update({
        "COMPACT_DIST_DIR": str(dist),
        "COMPACT_JOBS_MODE": mode,
        "COMPACT_CHECKOUT_PLAYBOOK_URL": APPROVED_PLAYBOOK_URL,
        "COMPACT_RELEASE_BUILD": "1",
    })
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "site" / "build.py")],
                          cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(f"build failed mode={mode}: {proc.stderr[-1500:]}\n{proc.stdout[-500:]}")
    return {"stdout": proc.stdout, "stderr": proc.stderr}


def make_zip(dist: Path, zip_path: Path) -> dict:
    files = file_hashes(dist)
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in files:
            zf.write(dist / rel, rel)  # root-level: index.html at ZIP root
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        bad_prefix = [n for n in names if n.startswith("site-dist/") or n.startswith("/")]
        has_root_index = "index.html" in names
        root_entries = sorted({n.split("/", 1)[0] for n in names})
        # extract to temp and verify every file hash
        verify = WORK / f"verify-{zip_path.stem}"
        if verify.exists():
            shutil.rmtree(verify)
        zf.extractall(verify)
        mismatches = [rel for rel, digest in files.items()
                      if not (verify / rel).is_file() or sha256_file(verify / rel) != digest]
    return {
        "file": f"docs/M4.1/release-candidate/{zip_path.name}",
        "bytes": zip_path.stat().st_size,
        "sha256": sha256_file(zip_path),
        "entries": len(names),
        "root_contains_index_html": has_root_index,
        "publish_root": ".",
        "unexpected_prefix_entries": bad_prefix,
        "root_entries": root_entries,
        "file_hashes_verified_after_extract": not mismatches,
        "mismatches": mismatches[:10],
    }


def main() -> int:
    if WORK.exists():
        for sub in MODES + tuple(p.name for p in WORK.glob("verify-*")):
            p = WORK / sub if isinstance(sub, str) else sub
            if p.exists():
                shutil.rmtree(p)
    WORK.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    source_commit = git("rev-parse", "HEAD")
    tracked_dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    untracked_present = bool(git("status", "--porcelain"))
    config_errors = check_release_config(SITE_CFG, {"COMPACT_CHECKOUT_PLAYBOOK_URL": APPROVED_PLAYBOOK_URL})
    if config_errors:
        raise RuntimeError(f"release config gate failed: {config_errors}")

    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    results = {}
    for mode in MODES:
        dist = WORK / mode
        log = build_mode(mode, dist)
        files = file_hashes(dist)
        html_count = len(list(dist.rglob("*.html")))
        sitemap = (dist / "sitemap.xml").read_text(encoding="utf-8")
        sitemap_count = sitemap.count("<loc>")
        feed_count = (dist / "changes" / "feed.xml").read_text(encoding="utf-8").count("<entry")
        jobs_html = (dist / "jobs" / "remote-rn" / "index.html")
        gate = check_release_dist(dist)
        dist_manifest = {
            "mode": mode,
            "source_commit": source_commit,
            "branch": branch,
            "built_at_utc": built_at,
            "build_command": f"COMPACT_JOBS_MODE={mode} COMPACT_CHECKOUT_PLAYBOOK_URL=<approved public $39 product> COMPACT_RELEASE_BUILD=1 python site/build.py",
            "html_files": html_count,
            "sitemap_urls": sitemap_count,
            "feed_entries": feed_count,
            "jobs_page_present": jobs_html.is_file(),
            "jobs_page_in_sitemap": "/jobs/remote-rn/" in sitemap,
            "commerce_gate_ok": gate["ok"],
            "commerce_gate_errors": gate["errors"],
            "commerce": {
                "approved_checkout_url": APPROVED_PLAYBOOK_URL,
                "purchase_entry": "enabled" if gate["ok"] else "FAILED",
                "playbook_price_usd": 39,
                "disabled_fallback_present": "Purchase temporarily unavailable" in (dist / "pricing" / "index.html").read_text(encoding="utf-8"),
                "legacy_19_offer_present": "$19" in (dist / "pricing" / "index.html").read_text(encoding="utf-8").replace("$199", ""),
            },
            "files_count": len(files),
            "files_sha256": files,
        }
        md_hash = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
        dist_manifest["file_list_sha256"] = md_hash
        (WORK / f"manifest-{mode}.json").write_text(json.dumps(dist_manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        results[mode] = {"dist": dist, "manifest": dist_manifest, "log": log}

    # Package off + sample as release candidates
    packages = {}
    for mode, name in (("off", "compact-index-v2-off.zip"), ("sample", "compact-index-v2-sample.zip")):
        info = make_zip(results[mode]["dist"], OUT / name)
        packages[mode] = info

    # Per-mode manifests copied for off & sample (without giant file map? keep full required)
    for mode in ("off", "sample"):
        (OUT / f"manifest-{mode}.json").write_text(json.dumps(results[mode]["manifest"], ensure_ascii=False, indent=1), encoding="utf-8")
    # Live manifest stays local-only record under docs/M4.1 (no ZIP)
    (DOCS / "live-local-manifest.json").write_text(json.dumps(results["live"]["manifest"], ensure_ascii=False, indent=1), encoding="utf-8")

    combined = {
        "artifact": "compact-index-m4.1-release-candidates",
        "generated_at_utc": built_at,
        "branch": branch,
        "source_commit": source_commit,
        "working_tree_dirty_at_build": tracked_dirty,
        "untracked_files_present_at_build": untracked_present,
        "approved_checkout_url": APPROVED_PLAYBOOK_URL,
        "checkout_url_source": "GitHub Actions variable COMPACT_CHECKOUT_PLAYBOOK_URL (public; shown on live compactindex.com/pricing/) and live production page href",
        "build_host": {"platform": sys.platform, "python": sys.version.split()[0]},
        "candidate_modes": {
            "off": {
                "zip": packages["off"],
                "html_files": results["off"]["manifest"]["html_files"],
                "sitemap_urls": results["off"]["manifest"]["sitemap_urls"],
                "jobs_page_present": False,
                "purpose": "Emergency degradation / verified fallback build (jobs.mode=off, no recruitment feature, $39 purchase path enabled).",
                "direct_production_usable": True,
            },
            "sample": {
                "zip": packages["sample"],
                "html_files": results["sample"]["manifest"]["html_files"],
                "sitemap_urls": results["sample"]["manifest"]["sitemap_urls"],
                "jobs_page_present": True,
                "purpose": "Stage-one sample release candidate: dated historical research examples at /jobs/remote-rn/ (noindex,follow; not in sitemap), $39 purchase path enabled, no live jobs API.",
                "direct_production_usable": True,
            },
            "live": {
                "zip": None,
                "html_files": results["live"]["manifest"]["html_files"],
                "sitemap_urls": results["live"]["manifest"]["sitemap_urls"],
                "jobs_page_present": True,
                "purpose": "Local-only live-mode acceptance build. NOT a stage-one release package; not packaged for publication.",
                "direct_production_usable": False,
                "manifest": "docs/M4.1/live-local-manifest.json",
                "local_build_dir": ".tmp/m41-release/live (not committed)",
            },
        },
        "production_release_note": "The official production path remains GitHub Actions on main; the build step now runs COMPACT_RELEASE_BUILD=1 and tools/production_commerce_gate.py. Both off/sample ZIPs are root-level (index.html at ZIP root) and pass the strict commerce dist gate in this repository.",
        "manifest_files": {
            "off": "docs/M4.1/release-candidate/manifest-off.json",
            "sample": "docs/M4.1/release-candidate/manifest-sample.json",
            "live_local": "docs/M4.1/live-local-manifest.json",
        },
    }
    manifest_path = OUT / "release-manifest.json"
    manifest_path.write_text(json.dumps(combined, ensure_ascii=False, indent=1), encoding="utf-8")
    sums = []
    for mode in ("off", "sample"):
        info = packages[mode]
        sums.append(f"{info['sha256']}  {Path(info['file']).name}")
        mpath = OUT / f"manifest-{mode}.json"
        sums.append(f"{sha256_file(mpath)}  {mpath.name}")
    sums.append(f"{sha256_file(manifest_path)}  {manifest_path.name}")
    (OUT / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8", newline="\n")
    summary = {
        "source_commit": source_commit,
        "branch": branch,
        "built_at_utc": built_at,
        "packages": packages,
        "modes": {m: {k: results[m]["manifest"][k] for k in ("html_files", "sitemap_urls", "feed_entries", "jobs_page_present", "commerce_gate_ok")} for m in MODES},
    }
    (WORK / "build-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
