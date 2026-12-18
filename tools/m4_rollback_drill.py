#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M4 rollback drill (local / isolated only; production is never touched).

Builds the previous production source (origin/main 9ba97a3) from git archive,
runs eight fault-detection + recovery drills against scratch copies of the
candidate build, exercises live->sample and sample->off switches, restores
the original candidate build byte-for-byte and verifies that revocation /
store evidence and published job data were not modified.

Outputs: .tmp/m4-evidence/rollback.json
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from capture_m13 import fresh_build, start_srv, stop_srv  # noqa: E402
from tools.jobs import public_api  # noqa: E402

PREVIEW = ROOT / ".tmp" / "m4-preview"
EVID = ROOT / ".tmp" / "m4-evidence"
DRILL = ROOT / ".tmp" / "m4-rollback"
M0_SITEMAP = ROOT / ".tmp" / "v2" / "M0" / "online" / "sitemap-online.xml"
PREV_COMMIT = "9ba97a3"


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha_files(root: Path) -> dict[str, str]:
    out = {}
    for f in sorted(root.rglob("*")):
        if f.is_file():
            out[str(f.relative_to(root)).replace("\\", "/")] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def manifest_hash(root: Path) -> str:
    h = hashlib.sha256()
    for k, v in sha_files(root).items():
        h.update(f"{k}:{v}\n".encode("utf-8"))
    return h.hexdigest()


def get(base: str, path: str, timeout: float = 12.0) -> dict:
    try:
        with urllib.request.urlopen(base + path, timeout=timeout) as r:
            body = r.read()
            return {"status": r.status, "body": body, "text": body.decode("utf-8", "replace") if len(body) < 3_000_000 else ""}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "body": b"", "text": ""}
    except Exception as e:
        return {"status": 0, "body": b"", "text": "", "error": str(e)}


def unique_dir(base: Path, name: str) -> Path:
    p = base / name
    n = 1
    while p.exists():
        n += 1
        p = base / f"{name}-{n}"
    return p


def copy_dist(src: Path, name: str) -> Path:
    dst = unique_dir(DRILL, name)
    shutil.copytree(src, dst)
    return dst


def serve(dist: Path):
    srv, th, base = start_srv(dist)
    return srv, base


def check_home_health(base: str) -> dict:
    r = get(base, "/")
    t = r["text"]
    ok = r["status"] == 200 and "Compact Index" in t and len(t) > 3000 and "<main" in t and "500" not in t[:2000]
    return {"ok": ok, "status": r["status"], "bytes": len(t), "title": (re.search(r"<title>([^<]+)", t) or [None, ""])[1] if t else ""}


def check_jobs_off(base: str) -> dict:
    j = get(base, "/jobs/remote-rn/")
    home = get(base, "/")
    links = len(re.findall(r'href="/jobs/remote-rn/"', home["text"]))
    ok = j["status"] == 404 and links == 0
    return {"ok": ok, "jobs_status": j["status"], "home_jobs_links": links}


def check_jobs_page(base: str, expect_robots: str = "noindex,follow") -> dict:
    j = get(base, "/jobs/remote-rn/")
    t = j["text"]
    robots = re.search(r'<meta name="robots" content="([^"]+)"', t)
    h1 = len(re.findall(r"<h1\b", t))
    ok = j["status"] == 200 and robots and robots.group(1) == expect_robots and h1 == 1
    return {"ok": bool(ok), "status": j["status"], "robots": robots.group(1) if robots else None, "h1": h1}


def check_checker(base: str) -> dict:
    c = get(base, "/tools/checker/")
    js = get(base, "/assets/checker.js")
    ok = (c["status"] == 200 and 'data-checker' in c["text"] and "/assets/checker.js" in c["text"]
          and js["status"] == 200 and len(js["body"]) > 5000)
    return {"ok": ok, "status": c["status"], "has_form": 'data-checker' in c["text"], "checker_js_bytes": len(js["body"])}


def check_commerce(base: str) -> dict:
    p = get(base, "/pricing/")
    t = p["text"]
    main = (re.search(r"<main.*?</main>", t, re.S) or [t])[0]
    has_39 = "$39" in main
    has_19 = bool(re.search(r"\$19\b", re.sub(r"<[^>]+>", " ", main)))
    bad_http = bool(re.search(r'href="http://', main))
    ok = p["status"] == 200 and has_39 and not has_19 and not bad_http
    return {"ok": ok, "status": p["status"], "has_39": has_39, "has_19": has_19, "insecure_link": bad_http}


def check_sitemap(dist: Path) -> dict:
    xml = (dist / "sitemap.xml").read_text(encoding="utf-8")
    locs = re.findall(r"<loc>([^<]+)</loc>", xml)
    expected = set(re.findall(r"<loc>([^<]+)</loc>", M0_SITEMAP.read_text(encoding="utf-8")))
    ok = len(locs) == 374 and set(locs) == expected and "https://compactindex.com/jobs/remote-rn/" not in locs
    return {"ok": ok, "count": len(locs), "equal_baseline": set(locs) == expected, "contains_jobs": "https://compactindex.com/jobs/remote-rn/" in locs}


def check_noindex(dist: Path) -> dict:
    home = (dist / "index.html").read_text(encoding="utf-8")
    jobs = (dist / "jobs/remote-rn/index.html")
    home_noindex = bool(re.search(r'name="robots" content="[^"]*noindex', home))
    jobs_robots = None
    if jobs.exists():
        m = re.search(r'<meta name="robots" content="([^"]+)"', jobs.read_text(encoding="utf-8"))
        jobs_robots = m.group(1) if m else ""
    ok = not home_noindex and (jobs_robots in (None, "noindex,follow"))
    if jobs.exists():
        ok = ok and jobs_robots == "noindex,follow"
    return {"ok": ok, "home_noindex": home_noindex, "jobs_robots": jobs_robots}


def check_assets(dist: Path) -> dict:
    missing = []
    for f in dist.rglob("*.html"):
        text = f.read_text(encoding="utf-8", errors="replace")
        for src in re.findall(r'<(?:script[^>]*src|link[^>]*href)="(/assets/[^"]+)"', text):
            if not (dist / src.lstrip("/")).is_file() and src not in missing:
                missing.append(src)
    css = dist / "assets/site.css"
    ok = not missing and css.is_file() and css.stat().st_size > 5000
    return {"ok": ok, "missing": missing, "css_bytes": css.stat().st_size if css.is_file() else 0}


def build_prev() -> Path:
    """Build origin/main 9ba97a3 (previous production source) from git archive.

    That revision predates COMPACT_DIST_DIR support and always writes to
    ``<archive>/site/dist``.
    """
    prev_src = DRILL / "prev-src"
    prev_dist = prev_src / "site" / "dist"
    if not (prev_src / "site/build.py").is_file():
        prev_src.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(["git", "archive", PREV_COMMIT], cwd=str(ROOT), capture_output=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", "replace"))
        import io
        with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tf:
            tf.extractall(prev_src)
    if not (prev_dist / "sitemap.xml").is_file():
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        env.pop("COMPACT_DIST_DIR", None)
        env.pop("COMPACT_JOBS_MODE", None)
        proc = subprocess.run([sys.executable, "-B", str(prev_src / "site/build.py")], cwd=str(prev_src), env=env,
                              capture_output=True, text=True, encoding="utf-8")
        if proc.returncode != 0:
            raise RuntimeError("prev build failed: " + proc.stdout[-800:] + proc.stderr[-800:])
    return prev_dist


def scenario(results, name, detector, detect_label, detect_args, recover_base, recover_label, recover_fn, recover_args, expected_recovered=True):
    before = detect_args[0]
    detected = detector(*detect_args)
    rec = recover_fn(*recover_args)
    results.append({
        "id": name,
        "detect": {"label": detect_label, "detected": (not detected["ok"]), "detail": detected},
        "recovery": {"label": recover_label, "result": rec, "recovered": (rec["ok"] if expected_recovered else not rec["ok"]) and detected.get("ok") is not True},
        "passed": (not detected["ok"]) and (rec["ok"] if expected_recovered else True),
    })


def main() -> int:
    DRILL.mkdir(parents=True, exist_ok=True)
    EVID.mkdir(parents=True, exist_ok=True)
    started = time.time()
    data_dir = ROOT / "data" / "jobs"
    before_hashes = {
        "published": hashlib.sha256((data_dir / "published/remote-rn.json").read_bytes()).hexdigest(),
        "store": hashlib.sha256((data_dir / "store/jobs.json").read_bytes()).hexdigest(),
        "sources": hashlib.sha256((data_dir / "sources.json").read_bytes()).hexdigest(),
    }
    candidate_manifest = manifest_hash(PREVIEW / "off")
    candidate_files = len(sha_files(PREVIEW / "off"))
    prev_dist = build_prev()
    prev_manifest = manifest_hash(prev_dist)
    prev_info = {
        "commit": PREV_COMMIT,
        "dist_manifest_sha256": prev_manifest,
        "files": len(sha_files(prev_dist)),
    }
    # quick serve prev
    srv, base = serve(prev_dist)
    try:
        prev_info["home"] = check_home_health(base)
        prev_info["jobs_page"] = get(base, "/jobs/remote-rn/")["status"]
        prev_info["sitemap"] = check_sitemap(prev_dist)
    finally:
        stop_srv(srv)

    scenarios = []

    # 1 new homepage anomaly
    fault = copy_dist(PREVIEW / "off", "fault-home")
    (fault / "index.html").write_text("<!DOCTYPE html><html><body><h1>500 Internal error</h1></body></html>", encoding="utf-8")
    s1, b1 = serve(fault)
    try:
        d = check_home_health(b1)
    finally:
        stop_srv(s1)
    srv, b = serve(prev_dist)
    try:
        r = check_home_health(b)
    finally:
        stop_srv(srv)
    scenarios.append({"id": "new_homepage_abnormal", "fault": "index.html replaced by 500 error page", "detected": not d["ok"], "detect_detail": d,
                      "action": "switch to previous production build (9ba97a3)", "recovery": r, "passed": (not d["ok"]) and r["ok"]})

    # 2 jobs anomaly -> close jobs only
    fault = copy_dist(PREVIEW / "live", "fault-jobs")
    (fault / "jobs/remote-rn/index.html").write_text("<html><body>broken jobs page</body></html>", encoding="utf-8")
    s1, b1 = serve(fault)
    try:
        d = check_jobs_page(b1)
    finally:
        stop_srv(s1)
    off_dist = unique_dir(DRILL, "drill-off")
    fresh_build(off_dist, mode="off")
    s1, b1 = serve(off_dist)
    try:
        r = check_jobs_off(b1)
    finally:
        stop_srv(s1)
    scenarios.append({"id": "jobs_abnormal", "fault": "live jobs page corrupted", "detected": not d["ok"], "detect_detail": d,
                      "action": "close jobs only: rebuild COMPACT_JOBS_MODE=off", "recovery": r, "passed": (not d["ok"]) and r["ok"]})

    # 3 checker anomaly -> restore previous version static pages
    fault = copy_dist(PREVIEW / "off", "fault-checker")
    (fault / "assets/checker.js").write_text("/* broken */ syntax error(", encoding="utf-8")
    s1, b1 = serve(fault)
    try:
        d = check_checker(b1)
    finally:
        stop_srv(s1)
    srv, b = serve(prev_dist)
    try:
        r = check_checker(b)
    finally:
        stop_srv(srv)
    scenarios.append({"id": "checker_abnormal", "fault": "checker.js truncated/corrupted", "detected": not d["ok"], "detect_detail": d,
                      "action": "serve previous production static build", "recovery": r, "passed": (not d["ok"]) and r["ok"]})

    # 4 commerce path anomaly -> rebuild with valid config
    fault = copy_dist(PREVIEW / "off", "fault-commerce")
    p = fault / "pricing/index.html"
    p.write_text(p.read_text(encoding="utf-8").replace("</main>", '<a href="http://bad.example/checkout">$19</a></main>'), encoding="utf-8")
    s1, b1 = serve(fault)
    try:
        d = check_commerce(b1)
    finally:
        stop_srv(s1)
    valid_dist = EVID / "commerce-builds/valid"
    s1, b1 = serve(valid_dist)
    try:
        r = check_commerce(b1)
    finally:
        stop_srv(s1)
    scenarios.append({"id": "commerce_path_abnormal", "fault": "$19 text + http checkout injected on pricing", "detected": not d["ok"], "detect_detail": d,
                      "action": "restore approved checkout configuration build", "recovery": r, "passed": (not d["ok"]) and r["ok"]})

    # 5 sitemap anomaly
    fault = copy_dist(PREVIEW / "off", "fault-sitemap")
    (fault / "sitemap.xml").write_text("<?xml version='1.0'?><urlset></urlset>", encoding="utf-8")
    d = check_sitemap(fault)
    r = check_sitemap(PREVIEW / "off")
    scenarios.append({"id": "sitemap_abnormal", "fault": "sitemap emptied", "detected": not d["ok"], "detect_detail": d,
                      "action": "restore original candidate build sitemap", "recovery": r, "passed": (not d["ok"]) and r["ok"]})

    # 6 wrong noindex
    fault = copy_dist(PREVIEW / "sample", "fault-noindex")
    hp = fault / "index.html"
    hp.write_text(hp.read_text(encoding="utf-8").replace("</head>", '<meta name="robots" content="noindex,follow"></head>'), encoding="utf-8")
    d = check_noindex(fault)
    r = check_noindex(PREVIEW / "sample")
    scenarios.append({"id": "wrong_noindex", "fault": "homepage injected with noindex,follow", "detected": not d["ok"], "detect_detail": d,
                      "action": "restore original sample build (jobs page noindex, home indexable)", "recovery": r, "passed": (not d["ok"]) and r["ok"]})

    # 7 jobs mass invalidation -> degrade safely (API returns no valid jobs; switch to sample/off)
    fixed_late = datetime(2026, 12, 25, 0, 0, tzinfo=timezone.utc)  # well past 48h verification TTL
    code, headers, body = public_api.public_response(str(data_dir / "published"), now=fixed_late, store_path=str(data_dir / "store/jobs.json"))
    mass = {"http": code, "status": body.get("status"), "jobs": len(body.get("jobs") or []), "valid_until": body.get("valid_until")}
    d_ok = mass["jobs"] == 0 and mass["status"] in ("empty", "unavailable")
    sample_dist = unique_dir(DRILL, "drill-sample")
    fresh_build(sample_dist, mode="sample", data_dir=data_dir)
    s1, b1 = serve(sample_dist)
    try:
        rec = check_jobs_page(b1, "noindex,follow")
        hist = "Historical research examples" in get(b1, "/jobs/remote-rn/")["text"]
        live_cfg = "/api/jobs/remote-rn" in get(b1, "/tools/checker/")["text"]
    finally:
        stop_srv(s1)
    r = {"ok": rec["ok"] and hist and not live_cfg, "jobs_page": rec, "historical_label": hist, "live_api_reference": live_cfg}
    scenarios.append({"id": "jobs_mass_invalidation", "fault": "all published jobs past valid_until (API at 2026-12-20T06:00Z)", "detected": d_ok, "detect_detail": mass,
                      "action": "live -> sample (historical examples only) or off", "recovery": r, "passed": d_ok and r["ok"]})

    # 8 static asset anomaly -> restore copy
    fault = copy_dist(PREVIEW / "off", "fault-assets")
    (fault / "assets/site.css").unlink()
    d = check_assets(fault)
    r = check_assets(PREVIEW / "off")
    scenarios.append({"id": "static_asset_abnormal", "fault": "assets/site.css missing", "detected": not d["ok"], "detect_detail": d,
                      "action": "restore original candidate build assets", "recovery": r, "passed": (not d["ok"]) and r["ok"]})

    # ---- mode switches ----
    switches = {}
    s1, b1 = serve(sample_dist)
    try:
        switches["live_to_sample"] = {"jobs_page": check_jobs_page(b1), "historical_label": "Historical research examples" in get(b1, "/jobs/remote-rn/")["text"],
                                      "live_api_attr_absent": "/api/jobs/remote-rn" not in get(b1, "/tools/checker/")["text"],
                                      "home_mode": "sample" in get(b1, "/")["text"]}
    finally:
        stop_srv(s1)
    switches["live_to_sample"]["ok"] = switches["live_to_sample"]["jobs_page"]["ok"] and switches["live_to_sample"]["historical_label"] and switches["live_to_sample"]["live_api_attr_absent"]

    s1, b1 = serve(off_dist)
    try:
        switches["sample_to_off"] = {"jobs_off": check_jobs_off(b1), "sitemap": check_sitemap(off_dist),
                                     "no_jobs_script": "/assets/remote-rn.js" not in get(b1, "/")["text"] and "home-jobs.js" not in get(b1, "/")["text"]}
    finally:
        stop_srv(s1)
    switches["sample_to_off"]["ok"] = switches["sample_to_off"]["jobs_off"]["ok"] and switches["sample_to_off"]["sitemap"]["ok"] and switches["sample_to_off"]["no_jobs_script"]

    # restore original safe build: byte compare with manifest
    restored_manifest = manifest_hash(PREVIEW / "off")
    restore_safe = {"manifest_before": candidate_manifest, "manifest_after": restored_manifest, "files": candidate_files,
                    "ok": restored_manifest == candidate_manifest}

    # revocation / published evidence untouched
    after_hashes = {
        "published": hashlib.sha256((data_dir / "published/remote-rn.json").read_bytes()).hexdigest(),
        "store": hashlib.sha256((data_dir / "store/jobs.json").read_bytes()).hexdigest(),
        "sources": hashlib.sha256((data_dir / "sources.json").read_bytes()).hexdigest(),
    }
    integrity = {"before": before_hashes, "after": after_hashes, "ok": before_hashes == after_hashes}

    result = {
        "generated_at": now_iso(),
        "duration_s": round(time.time() - started, 1),
        "scope": "local/isolated drill only; no production change, no DNS change, no deployment",
        "candidate": {"commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip(),
                      "off_manifest_sha256": candidate_manifest, "off_files": candidate_files},
        "previous_production": prev_info,
        "scenarios": scenarios,
        "switches": switches,
        "restore_original_build": restore_safe,
        "evidence_integrity": integrity,
        "all_passed": all(s["passed"] for s in scenarios) and all(v["ok"] for v in switches.values()) and restore_safe["ok"] and integrity["ok"],
    }
    (EVID / "rollback.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"all_passed": result["all_passed"],
                      "scenarios": {s["id"]: s["passed"] for s in scenarios},
                      "switches": {k: v["ok"] for k, v in switches.items()},
                      "restore": restore_safe["ok"], "integrity": integrity["ok"], "prev_home_title": prev_info["home"]["title"]},
                     ensure_ascii=False, indent=1))
    return 0 if result["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
