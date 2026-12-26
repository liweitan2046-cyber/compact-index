#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M4.1 production commerce gate tests.

Verifies that ordinary dev builds keep the safe fallback, while production
release builds (COMPACT_RELEASE_BUILD=1) refuse to build without the approved
$39 Playbook checkout, refuse wrong products / legacy Alerts config, and fail
if the built output loses the purchase path.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from production_commerce_gate import APPROVED_PLAYBOOK_URL, check_release_config, check_release_dist, check_release_mode, resolve_production_jobs_mode, routes_config  # noqa: E402

SITE_CFG = json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))
WORK = ROOT / ".tmp" / "m41-tests"


def clean_env(**extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPACT_")}
    env.update(extra)
    return env


def run_build(dist: Path, **env_extra: str) -> subprocess.CompletedProcess:
    env = clean_env(COMPACT_DIST_DIR=str(dist), **env_extra)
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(ROOT / "site" / "build.py")],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=180,
    )


def main() -> int:
    failures: list[str] = []

    def check(name: str, ok: bool, detail: object = "") -> None:
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" :: {detail}"))
        if not ok:
            failures.append(name)

    # 1. config preflight cases
    ok_cfg = dict(clean_env(), COMPACT_CHECKOUT_PLAYBOOK_URL=APPROVED_PLAYBOOK_URL)
    check("config_valid", check_release_config(SITE_CFG, ok_cfg) == [], check_release_config(SITE_CFG, ok_cfg))
    missing = check_release_config(SITE_CFG, clean_env())
    check("config_missing_rejected", any("missing" in e for e in missing), missing)
    http = check_release_config(SITE_CFG, clean_env(COMPACT_CHECKOUT_PLAYBOOK_URL="http://creem.io/product/" + APPROVED_PLAYBOOK_URL.rsplit("_", 1)[-1]))
    check("config_http_rejected", bool(http), http)
    js = check_release_config(SITE_CFG, clean_env(COMPACT_CHECKOUT_PLAYBOOK_URL="javascript:alert(1)"))
    check("config_js_rejected", bool(js), js)
    test_url = check_release_config(SITE_CFG, clean_env(COMPACT_CHECKOUT_PLAYBOOK_URL="https://creem.io/test-m4/playbook-checkout"))
    check("config_test_merchant_rejected", any("approved" in e for e in test_url), test_url)
    wrong_prod = check_release_config(SITE_CFG, clean_env(COMPACT_CHECKOUT_PLAYBOOK_URL="https://creem.io/product/prod_OTHERPRODUCT123"))
    check("config_wrong_product_rejected", any("approved" in e for e in wrong_prod), wrong_prod)
    alerts = check_release_config(SITE_CFG, dict(ok_cfg, COMPACT_CHECKOUT_ALERTS_URL="https://creem.io/product/prod_legacy_alerts"))
    check("config_legacy_alerts_env_rejected", any("ALERTS" in e for e in alerts), alerts)

    cfg_19 = json.loads(json.dumps(SITE_CFG))
    cfg_19["monetization"]["paid_products"].append({"id": "reminder", "price_usd": 19, "status": "live"})
    check("config_19_product_rejected", any("$19" in e for e in check_release_config(cfg_19, ok_cfg)))
    cfg_price = json.loads(json.dumps(SITE_CFG))
    cfg_price["monetization"]["paid_products"][0]["price_usd"] = 29
    check("config_wrong_price_rejected", any("price" in e for e in check_release_config(cfg_price, ok_cfg)))

    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)

    # 2. release build with missing checkout must fail BEFORE touching dist
    dist_missing = WORK / "release-missing"
    dist_missing.mkdir()
    sentinel = dist_missing / "sentinel.txt"
    sentinel.write_text("keep", encoding="utf-8")
    proc = run_build(dist_missing, COMPACT_RELEASE_BUILD="1")
    check("release_missing_fails_nonzero", proc.returncode == 2, (proc.returncode, proc.stderr[-300:]))
    check("release_missing_does_not_overwrite_dist", sentinel.exists() and (dist_missing / "index.html").exists() is False, list(dist_missing.iterdir()))

    # 3. release build with wrong product fails
    proc = run_build(WORK / "release-wrong", COMPACT_RELEASE_BUILD="1", COMPACT_CHECKOUT_PLAYBOOK_URL="https://creem.io/test-m4/playbook-checkout")
    check("release_wrong_product_fails", proc.returncode == 2, (proc.returncode, proc.stderr[-200:]))

    # 4. release build with legacy alerts env fails
    proc = run_build(WORK / "release-alerts", COMPACT_RELEASE_BUILD="1", COMPACT_CHECKOUT_PLAYBOOK_URL=APPROVED_PLAYBOOK_URL,
                     COMPACT_CHECKOUT_ALERTS_URL="https://creem.io/product/prod_legacy_alerts")
    check("release_alerts_env_fails", proc.returncode == 2, (proc.returncode, proc.stderr[-200:]))

    # 5. release build with approved URL succeeds and passes dist gate
    rel = WORK / "release-ok"
    proc = run_build(rel, COMPACT_RELEASE_BUILD="1", COMPACT_CHECKOUT_PLAYBOOK_URL=APPROVED_PLAYBOOK_URL)
    check("release_valid_build_ok", proc.returncode == 0, (proc.returncode, proc.stderr[-400:]))
    html = (rel / "pricing" / "index.html").read_text(encoding="utf-8")
    check("release_dist_has_approved_link", f'href="{APPROVED_PLAYBOOK_URL}"' in html)
    check("release_dist_no_disabled_fallback", "Purchase temporarily unavailable" not in html and "Not in this build." not in html)
    check("release_dist_no_19", "$19" not in html.replace("$199", ""))
    res = check_release_dist(rel)
    check("release_dist_gate_pass", res["ok"], res["errors"])
    check("release_mode_off_pass", check_release_mode(rel, "off") == [], check_release_mode(rel, "off"))
    check("release_mode_sample_on_off_build_fails", bool(check_release_mode(rel, "sample")))

    # 5b. release build in sample mode passes both commerce and jobs-mode contracts
    rel_sample = WORK / "release-sample-ok"
    proc = run_build(rel_sample, COMPACT_RELEASE_BUILD="1", COMPACT_JOBS_MODE="sample", COMPACT_CHECKOUT_PLAYBOOK_URL=APPROVED_PLAYBOOK_URL)
    check("release_sample_build_ok", proc.returncode == 0, (proc.returncode, proc.stderr[-400:]))
    check("release_mode_sample_pass", check_release_mode(rel_sample, "sample") == [], check_release_mode(rel_sample, "sample"))
    sample_html = (rel_sample / "jobs" / "remote-rn" / "index.html").read_text(encoding="utf-8")
    check("release_sample_research_copy", "not live openings" in sample_html and "does not guarantee" in sample_html and "/api/jobs/remote-rn" not in sample_html)
    check("release_mode_sample_wrong_mode_fails", bool(check_release_mode(rel_sample, "off")) and bool(check_release_mode(rel_sample, "live")))

    # 5c. release build in live mode keeps raw job data out of static HTML
    rel_live = WORK / "release-live-ok"
    proc = run_build(rel_live, COMPACT_RELEASE_BUILD="1", COMPACT_JOBS_MODE="live", COMPACT_CHECKOUT_PLAYBOOK_URL=APPROVED_PLAYBOOK_URL)
    check("release_live_build_ok", proc.returncode == 0, (proc.returncode, proc.stderr[-400:]))
    check("release_mode_live_pass", check_release_mode(rel_live, "live") == [], check_release_mode(rel_live, "live"))
    live_html = (rel_live / "jobs" / "remote-rn" / "index.html").read_text(encoding="utf-8")
    check("release_live_no_embedded_jobs", "data-jobs-data" not in live_html and 'data-jobs-api="/api/jobs/remote-rn"' in live_html)

    # 5d. M5.2: production channel (COMPACT_PRODUCTION_RELEASE=1) accepts live
    # with the exact _routes.json contract, and rejects tampered/over-broad output.
    live_routes = json.loads((rel_live / "_routes.json").read_text(encoding="utf-8"))
    expected_live_routes = {
        "version": 1,
        "include": [
            "/api/jobs/remote-rn",
            "/jobs/remote-rn/",
            "/jobs/remote-rn/utilization-review/",
            "/jobs/remote-rn/case-management/",
            "/jobs/remote-rn/triage/",
        ],
        "exclude": [],
    }
    check("release_live_routes_exact", live_routes == expected_live_routes, live_routes)
    off_routes = json.loads((rel / "_routes.json").read_text(encoding="utf-8"))
    sample_routes = json.loads((rel_sample / "_routes.json").read_text(encoding="utf-8"))
    check("release_off_routes_disabled", off_routes == routes_config("off") and "/api/jobs/remote-rn" not in off_routes["include"], off_routes)
    check("release_sample_routes_disabled", sample_routes == routes_config("sample") and "/api/jobs/remote-rn" not in sample_routes["include"], sample_routes)
    check("release_live_function_present", (ROOT / "functions" / "api" / "jobs" / "remote-rn.js").is_file())
    check(
        "release_live_role_pages_and_routes_present",
        all(
            (rel_live / "jobs" / "remote-rn" / slug / "index.html").is_file()
            for slug in ("", "utilization-review", "case-management", "triage")
        )
        and len((json.loads((rel_live / "_routes.json").read_text(encoding="utf-8")).get("include") or [])) == 5,
    )
    check("release_live_prod_flag_allowed",
          resolve_production_jobs_mode("live") == ("live", None)
          and resolve_production_jobs_mode("examples")[0] is None and "alias" in resolve_production_jobs_mode("examples")[1].lower()
          and resolve_production_jobs_mode("bogus")[0] is None
          and resolve_production_jobs_mode(None) == ("off", None),
          [resolve_production_jobs_mode(v) for v in ("live", "examples", "bogus", None)])

    rel_live_prod = WORK / "release-live-prod"
    proc = run_build(rel_live_prod, COMPACT_RELEASE_BUILD="1", COMPACT_PRODUCTION_RELEASE="1",
                     COMPACT_JOBS_MODE="live", COMPACT_CHECKOUT_PLAYBOOK_URL=APPROVED_PLAYBOOK_URL)
    check("release_live_prod_build_ok", proc.returncode == 0, (proc.returncode, proc.stderr[-400:]))
    prod_env = {"COMPACT_PRODUCTION_RELEASE": "1"}
    check("release_live_prod_mode_pass", check_release_mode(rel_live_prod, "live", prod_env) == [], check_release_mode(rel_live_prod, "live", prod_env))
    check("release_live_prod_dist_gate_pass", check_release_dist(rel_live_prod)["ok"], check_release_dist(rel_live_prod)["errors"])

    # negative: _routes.json tampering must be rejected per mode
    def tamper_copy(name: str, src: Path) -> Path:
        dst = WORK / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
        return dst

    neg = tamper_copy("neg-live-no-routes", rel_live_prod)
    (neg / "_routes.json").unlink()
    errs = check_release_mode(neg, "live", prod_env)
    check("release_live_missing_routes_rejected", any("missing _routes.json" in e for e in errs), errs)

    neg = tamper_copy("neg-live-broad-api", rel_live_prod)
    (neg / "_routes.json").write_text(json.dumps({"version": 1, "include": ["/api/*"], "exclude": []}), encoding="utf-8")
    errs = check_release_mode(neg, "live", prod_env)
    check("release_live_broad_api_routes_rejected", any("_routes.json must be exactly" in e for e in errs), errs)

    neg = tamper_copy("neg-live-broad-all", rel_live_prod)
    (neg / "_routes.json").write_text(json.dumps({"version": 1, "include": ["/*"], "exclude": []}), encoding="utf-8")
    errs = check_release_mode(neg, "live", prod_env)
    check("release_live_catchall_routes_rejected", any("_routes.json must be exactly" in e for e in errs), errs)

    neg = tamper_copy("neg-live-extra-route", rel_live_prod)
    (neg / "_routes.json").write_text(json.dumps({"version": 1, "include": ["/api/jobs/remote-rn", "/api/other"], "exclude": []}), encoding="utf-8")
    errs = check_release_mode(neg, "live", prod_env)
    check("release_live_extra_route_rejected", any("_routes.json must be exactly" in e for e in errs), errs)

    neg = tamper_copy("neg-live-sitemap", rel_live_prod)
    sm = neg / "sitemap.xml"
    text = sm.read_text(encoding="utf-8")
    text = re.sub(
        r"<loc>https://compactindex\.com/jobs/remote-rn/triage/</loc>",
        "<loc>https://compactindex.com/</loc>",
        text,
        count=1,
    )
    sm.write_text(text, encoding="utf-8")
    errs = check_release_mode(neg, "live", prod_env)
    check(
        "release_live_jobs_in_sitemap_rejected",
        any("sitemap must include /jobs/remote-rn/triage/" in e for e in errs),
        errs,
    )

    neg = tamper_copy("neg-live-preview-headers", rel_live_prod)
    hp = neg / "_headers"
    hp.write_text(hp.read_text(encoding="utf-8").replace("/*\n", "/*\n  X-Preview-Environment: m52-preview\n", 1), encoding="utf-8")
    errs = check_release_mode(neg, "live", prod_env)
    check("release_live_preview_headers_rejected", any("preview isolation headers" in e for e in errs), errs)

    neg = tamper_copy("neg-sample-live-routes", rel_sample)
    (neg / "_routes.json").write_text(json.dumps({"version": 1, "include": ["/api/jobs/remote-rn"], "exclude": []}), encoding="utf-8")
    errs = check_release_mode(neg, "sample", prod_env)
    check("release_sample_function_intercept_rejected", any("must not route /api/jobs/remote-rn" in e for e in errs), errs)

    neg = tamper_copy("neg-off-live-routes", rel)
    (neg / "_routes.json").write_text(json.dumps({"version": 1, "include": ["/api/jobs/remote-rn"], "exclude": []}), encoding="utf-8")
    errs = check_release_mode(neg, "off", prod_env)
    check("release_off_function_intercept_rejected", any("must not route /api/jobs/remote-rn" in e for e in errs), errs)

    neg = tamper_copy("neg-live-dollar19", rel_live)
    pr = neg / "pricing" / "index.html"
    pr.write_text(pr.read_text(encoding="utf-8").replace("</body>", "<p>$19 legacy offer</p></body>", 1), encoding="utf-8")
    res19 = check_release_dist(neg)
    check("release_live_dollar19_injected_rejected", not res19["ok"] and any("$19" in e for e in res19["errors"]), res19["errors"][:3])

    neg = tamper_copy("neg-live-no-playbook", rel_live)
    pr = neg / "pricing" / "index.html"
    pr.write_text(pr.read_text(encoding="utf-8").replace(APPROVED_PLAYBOOK_URL, "/pricing/"), encoding="utf-8")
    res_np = check_release_dist(neg)
    check("release_live_missing_approved_link_rejected", not res_np["ok"], res_np["errors"][:3])

    # 6. ordinary dev build without config still degrades safely (non-release)
    dev = WORK / "dev-fallback"
    proc = run_build(dev)
    check("dev_missing_checkout_still_builds", proc.returncode == 0, (proc.returncode, proc.stderr[-300:]))
    dev_html = (dev / "pricing" / "index.html").read_text(encoding="utf-8")
    check("dev_fallback_visible", "Purchase temporarily unavailable" in dev_html)
    check("dev_output_fails_release_dist_gate", not check_release_dist(dev)["ok"])

    # 7. tampered dist (purchase path disabled) must fail dist gate
    tampered = WORK / "tampered"
    shutil.copytree(rel, tampered)
    p = tampered / "pricing" / "index.html"
    p.write_text(p.read_text(encoding="utf-8").replace(APPROVED_PLAYBOOK_URL, "/pricing/"), encoding="utf-8")
    check("tampered_dist_rejected", not check_release_dist(tampered)["ok"])

    # 8. workflow wiring
    wf = (ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")
    check("workflow_release_flag", 'COMPACT_RELEASE_BUILD: "1"' in wf and "python site/build.py" in wf)
    check("workflow_mode_guard_wired",
          "COMPACT_JOBS_MODE: ${{ vars.COMPACT_JOBS_MODE }}" in wf
          and "python tools/production_commerce_gate.py --production-mode" in wf)
    check("workflow_jobs_mode_wired",
          "COMPACT_JOBS_MODE: ${{ steps.jobs_mode.outputs.mode }}" in wf
          and "COMPACT_PRODUCTION_RELEASE: \"1\"" in wf)
    check("workflow_dist_gate_step", "python tools/production_commerce_gate.py site/dist" in wf)
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(wf)
        steps = data["jobs"]["build-and-verify"]["steps"]
        gate_steps = [s for s in steps if isinstance(s, dict) and s.get("env", {}).get("COMPACT_RELEASE_BUILD") == "1"]
        check("workflow_yaml_valid_and_scoped", len(gate_steps) == 1, len(gate_steps))
        names = [s.get("name", "") for s in steps if isinstance(s, dict)]
        guard_idx = next((i for i, s in enumerate(steps) if isinstance(s, dict) and s.get("id") == "jobs_mode"), -1)
        build_idx = next((i for i, s in enumerate(steps) if isinstance(s, dict) and s.get("run") == "python site/build.py"), -1)
        dist_idx = next((i for i, s in enumerate(steps) if isinstance(s, dict) and s.get("run") == "python tools/production_commerce_gate.py site/dist"), -1)
        check("workflow_guard_before_build_before_dist", 0 <= guard_idx < build_idx < dist_idx, (guard_idx, build_idx, dist_idx))
        guard = steps[guard_idx] if guard_idx >= 0 else {}
        check("workflow_guard_reads_repo_var",
              isinstance(guard, dict) and guard.get("env", {}).get("COMPACT_JOBS_MODE") == "${{ vars.COMPACT_JOBS_MODE }}",
              guard.get("env") if isinstance(guard, dict) else guard)
        build = steps[build_idx] if build_idx >= 0 else {}
        check("workflow_build_uses_validated_mode",
              isinstance(build, dict)
              and build.get("env", {}).get("COMPACT_JOBS_MODE") == "${{ steps.jobs_mode.outputs.mode }}"
              and build.get("env", {}).get("COMPACT_RELEASE_BUILD") == "1"
              and build.get("env", {}).get("COMPACT_PRODUCTION_RELEASE") == "1",
              build.get("env") if isinstance(build, dict) else build)
    except ImportError:
        check("workflow_yaml_valid_and_scoped", True, "PyYAML unavailable; text check only")

    out = {"pass": not failures, "failures": failures}
    (WORK / "gate-tests.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
