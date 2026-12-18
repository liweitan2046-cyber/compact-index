#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M4.1 automated release gate (A01-A21).

Expectations are hard-coded independent baselines (M0 374 URLs, 15,606 checker
combinations and type counts, 38 jobs / 10 employers, $39 product, 7 exports /
26 endorsement records, 375/376/376 HTML + 374 sitemap, etc.) and never read
from the candidate's own build metadata.  Actual values are read from the
evidence files produced by the independent audit tools under
``.tmp/m4-evidence`` and re-checked where cheap.

Outputs Rows: 编号 / 对象 / 预期 / 实际 / 状态 PASS|FAIL|BLOCKED|NOT TESTED /
严重等级 / 证据路径 / 耗时 / 失败原因 into
``.tmp/m4-evidence/test-m4-release.json``.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import subprocess
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVID = ROOT / ".tmp" / "m4-evidence"
DOCS = ROOT / "docs" / "M4"
PREVIEW = ROOT / ".tmp" / "m4-preview"
BASELINE = ROOT / "tools" / "baseline" / "checker-m0-policy-baseline.tsv"

EXPECTED = {
    "m0_urls": 374,
    "html": {"off": 375, "sample": 376, "live": 376},
    "sitemap": 374,
    "checker": {"combinations": 15606, "same_state": 306, "cross_state": 15300, "compacts": 6, "states": 51,
                "yes": 6522, "no": 4504, "not_yet": 4274},
    "checker_sample_entries": 2550,
    "checker_live_states": 16,
    "jobs": {"total": 38, "employers": 10, "revoked": 7},
    "exports": 7,
    "endorsements": 26,
    "baseline_sha256": "e7b42ea8e138d338c462359699c3fa3624048057300797f1b6fc768f144a1b85",
}

rows: list[dict] = []


def load(name: str) -> dict:
    p = EVID / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def row(check_id, obj, expected, actual, ok, severity="P0", evidence="", reason="", status=None, duration=0.0):
    st = status or ("PASS" if ok else "FAIL")
    rows.append({
        "id": check_id, "object": obj, "expected": expected, "actual": actual, "status": st,
        "severity": severity, "evidence": evidence, "duration_s": round(duration, 2),
        "failure_reason": reason if st in ("FAIL", "BLOCKED", "NOT TESTED") else "",
    })


def run_timed(check_id, obj, expected, fn, severity="P0", evidence=""):
    t0 = time.time()
    try:
        ok, actual, reason = fn()
    except Exception as exc:
        ok, actual, reason = False, {"exception": str(exc)}, str(exc)
    row(check_id, obj, expected, actual, ok, severity, evidence, reason, duration=time.time() - t0)


def main() -> int:
    started = time.time()
    site = load("site-audit.json")
    checks = load("checks.json")
    browser = load("browser-audit.json")
    rollback = load("rollback.json")
    perf = load("perf.json")
    checker = load("checker-regression.json")
    bundle = load("release-bundle.json")

    def bc(cid):
        for c in browser.get("checks", []):
            if c["id"] == cid:
                return c
        return {"ok": False, "detail": "missing"}

    # ---- A01 URL audit ---------------------------------------------------
    def a01():
        csv_path = DOCS / "M4-URL-Audit.csv"
        if not csv_path.exists():
            return False, {"rows": 0}, "M4-URL-Audit.csv missing"
        rws = list(csv.DictReader(csv_path.open(encoding="utf-8")))
        sitemap_rows = [r for r in rws if r["in_sitemap"] == "yes"]
        bad_status = [r["url"] for r in sitemap_rows if any(r[f"{m}_status"] != "200" for m in ("off", "sample", "live"))]
        not_200_prod = [r["url"] for r in sitemap_rows if r["prod_live_status"] != "200"]
        removed = sum(int(r["links_removed_vs_m0"] or 0) for r in sitemap_rows)
        unapproved = [r["url"] for r in sitemap_rows if r["added_links_approved"].startswith("no")]
        soft = [r["url"] for r in sitemap_rows if r["soft404"] == "yes"]
        template_bad = [r["url"] for r in sitemap_rows if r["template_ok"] != "yes"]
        missing_internal = sum(int(r["missing_internal_links"] or 0) for r in sitemap_rows)
        extra = {r["page_type"]: r for r in rws if r["in_sitemap"] == "no"}
        actual = {
            "rows": len(rws), "sitemap_rows": len(sitemap_rows), "bad_candidate_status": len(bad_status),
            "prod_live_not_200": len(not_200_prod), "removed_links": removed, "unapproved_added_pages": len(unapproved),
            "soft404": len(soft), "template_bad": len(template_bad), "missing_internal_links": missing_internal,
            "jobs_entry": {m: extra["jobs_entry"].get(f"{m}_status") for m in ("off", "sample", "live")},
            "jobs_entry_sample_robots": extra["jobs_entry"].get("sample_robots"),
            "jobs_empty_dir": {m: extra["jobs_empty_dir"].get(f"{m}_status") for m in ("off", "sample", "live")},
            "random_404": {m: extra["random_404"].get(f"{m}_status") for m in ("off", "sample", "live")},
        }
        ok = (len(rws) == 377 and len(sitemap_rows) == 374 and not bad_status and not not_200_prod and removed == 0
              and not unapproved and not soft and not template_bad and missing_internal == 0
              and actual["jobs_entry"] == {"off": "404", "sample": "200", "live": "200"}
              and actual["jobs_entry_sample_robots"] == "noindex,follow"
              and all(v == "404" for v in actual["jobs_empty_dir"].values())
              and all(v == "404" for v in actual["random_404"].values()))
        return ok, actual, "URL audit invariants failed"
    run_timed("A01", "374 sitemap URLs + jobs entry + empty /jobs/ + random 404 across off/sample/live + read-only production", "374/374 200, jobs page off 404 & sample/live 200 noindex,follow, /jobs/ and random path 404, 0 removed/unapproved links", a01, "P0", "docs/M4/M4-URL-Audit.csv; .tmp/m4-evidence/site-audit.json")

    def a01_prod():
        base = site.get("baseline", {}).get("prod_live", {})
        ok = base.get("status_200") == 374 and base.get("sitemap_bytes_same_as_m0") is True and base.get("robots_bytes_same_as_m0") is True and base.get("feed_bytes_same_as_m0") is True
        return ok, base, "production baseline differs from M0 archive"
    run_timed("A01-PROD", "Current production read-only baseline vs M0 archive", "374/374 200; sitemap/robots/feed byte-identical to M0", a01_prod, "P1", ".tmp/m4-evidence/site-audit.json")

    # ---- A02-A07 checker core -------------------------------------------
    def checker_js():
        proc = subprocess.run(["node", "tools/test_m3_js.js"], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=60)
        out = proc.stdout.strip().splitlines()
        summary = {}
        try:
            summary = json.loads(proc.stdout)
        except Exception:
            pass
        passed = summary.get("passed")
        total = summary.get("total")
        ok = proc.returncode == 0 and passed == 23 and total == 23 and summary.get("failed") == 0
        return ok, {"exit": proc.returncode, "passed": passed, "total": total, "failed": summary.get("failed")}, f"test_m3_js exit {proc.returncode}"
    run_timed("A02-JS", "Checker JS contract suite (jobs trust, NLC yes/no/not-yet, unified anchors, stale response)", "node tools/test_m3_js.js exit 0, all cases passed", checker_js, "P0", ".tmp/m4-evidence/browser-audit.json; tools/test_m3_js.js")

    def checker_matrix():
        c = checker
        tot = c.get("totals", {})
        base = c.get("baseline", {})
        jobs = c.get("jobs_entries", {})
        expected_ok = (tot.get("combinations") == 15606 and tot.get("same_state") == 306 and tot.get("cross_state") == 15300
                       and tot.get("yes") == 6522 and tot.get("no") == 4504 and tot.get("not_yet") == 4274
                       and base.get("unexpected_changes") == 0 and base.get("conclusion_diffs") == 0
                       and base.get("original_link_diffs") == 0 and base.get("policy_text_diffs") == 0
                       and base.get("policy_type_diffs") == 0
                       and c.get("failure_counts") == {} and c.get("pass") is True)
        actual = {"totals": tot, "baseline": {k: base.get(k) for k in ("cases_compared", "missing_in_baseline", "extra_in_candidate", "policy_type_diffs", "policy_text_diffs", "original_link_diffs", "unexpected_changes", "conclusion_diffs", "sample_diffs")},
                  "failure_counts": c.get("failure_counts"), "jobs_sample_entries": jobs.get("sample_actual_entries"),
                  "jobs_sample_expected": jobs.get("sample_expected_entries"),
                  "jobs_live_states": jobs.get("live_states_tested"),
                  "jobs_mismatches": jobs.get("live_mismatches"), "jobs_sample_mismatches": jobs.get("sample_mismatches"), "pass": c.get("pass")}
        ok = (expected_ok and actual["jobs_sample_entries"] == 2550 and actual["jobs_sample_expected"] == 2550
              and actual["jobs_live_states"] == 16 and actual["jobs_mismatches"] == 0 and actual["jobs_sample_mismatches"] == 0)
        return ok, actual, "checker regression mismatch"
    run_timed("A02-MATRIX", "15,606 state-pair × compact matrix in off/sample/live × 16 API states vs M0 baseline", "15606 combos; yes 6522 / no 4504 / not-yet 4274 / same-state 306; baseline diffs 0; sample entries 2550; live states 16; mismatches 0", checker_matrix, "P0", "docs/M4/M4-Checker-Regression.json")

    def baseline_file():
        raw = BASELINE.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        lines = raw.decode("utf-8").strip().splitlines()
        ok = sha == EXPECTED["baseline_sha256"] and len(lines) == 15607
        return ok, {"sha256": sha, "lines": len(lines)}, "baseline file changed"
    run_timed("A01-BASE", "Archived M0 checker baseline TSV integrity", f"15607 lines, sha256 {EXPECTED['baseline_sha256']}", baseline_file, "P0", "tools/baseline/checker-m0-policy-baseline.tsv")

    for cid in ["A02_sample_checker_yes", "A02_sample_checker_no", "A02_sample_checker_not-yet", "A03_sample_copy_boundaries",
                "A04_reset_clears_entry", "A05_non_nlc_no_entry", "A02_get_deeplink", "A06_reload_restores", "A06_back_restores",
                "A02_invalid_params_safe", "A02_nojs_fallback", "A08_live_checker_valid", "A08_live_checker_unavailable"]:
        c = bc(cid)
        run_timed(cid, "Browser checker flow: " + cid, "browser assertion PASS", lambda c=c: (c["ok"], c["detail"], "browser assertion failed"), "P0" if not cid.startswith("A06") else "P1", ".tmp/m4-evidence/browser-audit.json")

    # ---- A08-A12 jobs ----------------------------------------------------
    def jobs_data():
        j = checks.get("jobs", {})
        p = j.get("published", {})
        api = j.get("api", {})
        st = j.get("store", {}).get("revocation_ledger", {})
        sm = j.get("samples", {})
        ok = (p.get("keys_exact") is True and p.get("status") == "ok" and p.get("total") == 38 and p.get("employer_count") == 10
              and p.get("jobs_len") == 38 and p.get("distinct_employers") == 10 and p.get("urls_https") is True
              and not p.get("leaked_private_keys") and not p.get("missing_required")
              and p.get("duplicate_source_job_ids") is False
              and api.get("normal", {}).get("status") == "ok" and api.get("normal", {}).get("jobs") == 38
              and api.get("mode_empty", {}).get("status") == "empty" and api.get("mode_empty", {}).get("jobs") == 0
              and api.get("mode_error", {}).get("http") == 503 and api.get("expired_before_first_valid", {}).get("jobs") == 0
              and st.get("present") is True and st.get("revoked") == 7 and not st.get("revoked_in_public_payload")
              and sm.get("count") == 3 and sm.get("sample_date") == "2026-12-18" and sm.get("sample_page_has_historical_label") is True
              and sm.get("sample_page_has_apply_or_api") is False and sm.get("embedded_private_keys") is False)
        actual = {"published": {k: p.get(k) for k in ("status", "total", "employer_count", "distinct_employers", "jobs_len", "urls_https", "leaked_private_keys", "missing_required")},
                  "api": {k: {kk: v.get(kk) for kk in ("http", "status", "jobs", "cache_control")} for k, v in api.items()},
                  "revocations": st, "samples": {k: sm.get(k) for k in ("sample_date", "count", "overlap_with_live_ids", "sample_page_has_apply_or_api", "embedded_private_keys")}}
        return ok, actual, "jobs payload/API/revocation/sample contract failed"
    run_timed("A08-A12", "Jobs public payload, API states, revocation ledger, sample/live separation", "38 jobs / 10 employers, https urls, public fields only, ok/empty/503/unavailable, 7 revoked excluded, sample 3 historical labelled with no apply/API", jobs_data, "P0", ".tmp/m4-evidence/checks.json")

    for cid in ["A08_off_home_no_jobs", "A09_sample_home", "A10_live_home_api_ok", "A09_jobs_sample_page", "A10_jobs_live_page", "A10_jobs_error_no_stale"]:
        c = bc(cid)
        run_timed(cid, "Browser jobs behaviour: " + cid, "browser assertion PASS", lambda c=c: (c["ok"], c["detail"], "browser assertion failed"), "P0", ".tmp/m4-evidence/browser-audit.json")

    # ---- A13-A14 SEO -------------------------------------------------
    def seo():
        cand = site.get("candidate", {})
        seo_d = cand.get("seo", {})
        issues = []
        for m in ("off", "sample", "live"):
            s = seo_d.get(m, {})
            if s.get("html_files") != EXPECTED["html"][m]:
                issues.append(f"{m}:html")
            if s.get("sitemap_urls") != 374 or not s.get("sitemap_loc_set_matches_paths"):
                issues.append(f"{m}:sitemap")
            for k in ("duplicate_titles", "duplicate_descriptions", "h1_not_1", "canonical_not_self", "missing_description", "missing_title", "jsonld_parse_errors", "jobposting_pages", "sitemap_noindex_overlap", "missing_internal_links", "lastmod_future", "og_twitter_missing", "images_missing_alt", "pages_not_in_sitemap_except_expected"):
                if s.get(k):
                    issues.append(f"{m}:{k}:{len(s[k])}")
            if s.get("sitemap_has_jobs_page"):
                issues.append(f"{m}:jobs_in_sitemap")
            if s.get("robots_disallow_jobs") or not s.get("robots_allow_root"):
                issues.append(f"{m}:robots")
            if s.get("feed_entries") != 14:
                issues.append(f"{m}:feed")
            if s.get("dataset_pages") != ["/dataset/"]:
                issues.append(f"{m}:dataset")
            if m == "off":
                if s.get("noindex_pages") != ["/404.html"] or s.get("llms_has_jobs_section"):
                    issues.append("off:noindex_or_llms")
            else:
                if "/jobs/remote-rn/" not in s.get("noindex_pages", []) or not s.get("llms_has_jobs_section"):
                    issues.append(f"{m}:jobs_noindex_or_llms")
            if s.get("external_script_hosts"):
                issues.append(f"{m}:ext_scripts")
        mode_diff = site.get("mode_diff", {})
        if any(mode_diff.get(k) for k in ("title", "desc", "canonical", "robots")):
            issues.append("mode_head_diff")
        cmp_ = site.get("compare", {})
        # Only approved homepage title/description redesign may differ from M0.
        td = [x["url"] for x in cmp_.get("title_diff", [])]
        dd = [x["url"] for x in cmp_.get("desc_diff", [])]
        if td != ["https://compactindex.com/"] or dd != ["https://compactindex.com/"]:
            issues.append(f"m0_head_diffs:title={td},desc={dd}")
        if cmp_.get("robots_diff") or cmp_.get("links_removed") or cmp_.get("unapproved_added"):
            issues.append("m0_robots_links")
        actual = {"issues": issues, "mode_diff": {k: len(v) for k, v in mode_diff.items()},
                  "sitemap_off_sample_live": {m: seo_d.get(m, {}).get("sitemap_urls") for m in ("off", "sample", "live")},
                  "lastmod_changed": {m: seo_d.get(m, {}).get("lastmod_changed_vs_m0") for m in ("off", "sample", "live")},
                  "title_diff_vs_m0": td, "desc_diff_vs_m0": dd,
                  "jobposting_any": any(seo_d.get(m, {}).get("jobposting_pages") for m in ("off", "sample", "live"))}
        return not issues, actual, "; ".join(issues)
    run_timed("A13-A14", "SEO/GEO for 375/376/376 pages: title/meta/canonical/robots/H1/JSON-LD/OG/sitemap/robots/feed/llms/lastmod", "374 URL set preserved, unique title/desc, canonical self, single H1, no JobPosting, jobs page noindex,follow outside sitemap, robots allows /jobs/, Dataset only /dataset/, feed 14, no future lastmod, only approved homepage head diff vs M0", seo, "P0", ".tmp/m4-evidence/site-audit.json; docs/M4/M4-SEO-Audit.md")

    # ---- A15-A16 commerce ------------------------------------------------
    def commerce():
        c = checks.get("commerce", {})
        p = c.get("products", {})
        b = c.get("builds", {})
        pm = c.get("pricing_modes", {})
        cf = c.get("checker_free", {})
        ok = (p.get("playbook", {}).get("price_usd") == 39 and p.get("playbook", {}).get("billing") == "one-time" and p.get("playbook", {}).get("status") == "live"
              and p.get("alerts", {}).get("status") == "not_offered_at_launch"
              and b.get("valid", {}).get("has_39_text") and not b.get("valid", {}).get("has_19_text")
              and b.get("valid", {}).get("has_external_checkout_link") and not b.get("valid", {}).get("alerts_test_link_present")
              and b.get("missing", {}).get("disabled_placeholder") and not b.get("missing", {}).get("has_external_checkout_link")
              and b.get("invalid_http", {}).get("disabled_placeholder") and b.get("invalid_js", {}).get("disabled_placeholder")
              and not b.get("alerts_env_only", {}).get("alerts_test_link_present")
              and all(pm.get(m, {}).get("has_39") and not pm.get(m, {}).get("has_19") for m in ("off", "sample", "live"))
              and all(cf.get(m, {}).get("form_present") and not cf.get(m, {}).get("paywall_words") for m in ("off", "sample", "live"))
              and c.get("exports_all_same_after_newline_normalization") is True and c.get("exports_count") == 7
              and c.get("endorsements", {}).get("count_field") == 26 and c.get("endorsements", {}).get("records_len") == 26
              and c.get("endorsements", {}).get("state_level_records_claim") == 26)
        actual = {"products": p, "builds_ok": {k: {"valid_cta": v.get("has_external_checkout_link"), "has_19": v.get("has_19_text"), "disabled": v.get("disabled_placeholder")} for k, v in b.items()},
                  "pricing_modes": {m: {"has_39": pm.get(m, {}).get("has_39"), "has_19": pm.get(m, {}).get("has_19")} for m in ("off", "sample", "live")},
                  "exports": c.get("exports_summary"), "endorsements": c.get("endorsements"), "checker_free": {m: cf.get(m, {}).get("paywall_words") for m in ("off", "sample", "live")}}
        return ok, actual, "commerce protection failed"
    run_timed("A15-A16", "Commerce protection: $39 Playbook, no $19/old Alerts, valid/missing/invalid config, free checker, 7 data exports + 26 endorsement records", "$39 one-time unchanged; no $19 entry; valid URL active; missing/invalid disabled; alerts env ignored; checker free in all modes; 7 exports & 26 records preserved (LF-normalized; datapackage bytes platform note)", commerce, "P0", ".tmp/m4-evidence/checks.json; docs/M4/M4-Commerce-QA.md")

    def no_dollar19():
        hits = []
        for mode in ("off", "sample", "live"):
            for f in (PREVIEW / mode).rglob("*.html"):
                t = re.sub(r"<[^>]+>", " ", f.read_text(encoding="utf-8", errors="replace"))
                if re.search(r"\$19\b", t):
                    hits.append(f"{mode}:{f.relative_to(PREVIEW / mode)}")
        return not hits, {"dollar19_pages": hits[:10]}, "unexpected $19 mention"
    run_timed("A16-19", "No $19 offer/reminder text in any candidate page (HTML text)", "0 pages containing $19", no_dollar19, "P0", ".tmp/m4-preview")

    # ---- A17 privacy -----------------------------------------------------
    def privacy():
        p = checks.get("privacy", {})
        counts = p.get("finding_counts", {})
        hits = {m: counts.get(m, {}) for m in ("off", "sample", "live")}
        ext_scripts = p.get("external_scripts", {})
        disc = p.get("disclosure_pages", {})
        forms = p.get("forms", {})

        def form_is_get(tag: str) -> bool:
            # HTML default form method is GET; an explicit method must be get.
            m = re.search(r'\bmethod\s*=\s*["\']?([A-Za-z]+)', tag)
            return (m.group(1).lower() == "get") if m else True

        all_forms = [f for m in ("off", "sample", "live") for f in forms.get(m, [])]
        ok = (all(not v for v in hits.values())
              and all(not v for v in ext_scripts.values())
              and disc.get("terms/index.html", {}).get("Remote RN job listings") is True
              and disc.get("terms/index.html", {}).get("Job listing search and browser storage") is True
              and disc.get("terms/index.html", {}).get("compact-rn-jobs-view") is True
              and disc.get("terms/index.html", {}).get("/api/jobs/remote-rn") is True
              and disc.get("terms/index.html", {}).get("Cloudflare Web Analytics") is True
              and bool(all_forms) and all(form_is_get(f["tag"]) for f in all_forms))
        actual = {"privacy_findings": hits, "external_scripts": {m: len(v) for m, v in ext_scripts.items()},
                  "forms_total": len(all_forms),
                  "forms_non_get": [f["tag"][:120] for f in all_forms if not form_is_get(f["tag"])],
                  "forms_sample": [f["tag"][:90] for f in forms.get("sample", [])], "disclosures": disc}
        return ok, actual, "privacy scan/disclosure failed"
    run_timed("A17", "Privacy/compliance: no secrets/private paths/evidence in dist, no external scripts, GET-only forms, disclosures present", "0 forbidden findings; no third-party scripts; terms/privacy/method/dataset disclosures complete", privacy, "P0", ".tmp/m4-evidence/checks.json; docs/M4/M4-Privacy-Compliance.md")

    # ---- A18 accessibility -----------------------------------------------
    def a11y():
        a = checks.get("accessibility", {})
        issues = []
        for m in ("off", "sample", "live"):
            s = a.get(m, {})
            for k in ("pages_missing_lang", "pages_without_skip_link", "pages_without_main", "pages_without_h1", "pages_with_multiple_h1", "unlabeled_controls", "img_missing_alt", "missing_aria_live", "empty_buttons"):
                if s.get(k):
                    issues.append(f"{m}:{k}:{len(s[k])}")
        css = a.get("css", {})
        if not css.get("checker_noscript_present"):
            issues.append("noscript_missing")
        for cid in ["A18_tab_skip_link", "A18_focus_visible", "A18_mobile_nav_escape", "A18_zoom_200_overflow"]:
            if not bc(cid)["ok"]:
                issues.append(cid)
        actual = {"issues": issues, "css": {k: css.get(k) for k in ("focus_contrast_on_white", "focus_contrast_on_dark_teal_deep", "footer_focus_contrast_on_deep", "prefers_reduced_motion", "outline_none_rules", "checker_noscript_present")},
                  "browser": {cid: bc(cid)["ok"] for cid in ("A18_tab_skip_link", "A18_focus_visible", "A18_mobile_nav_escape", "A18_zoom_200_overflow")}}
        return not issues, actual, "; ".join(issues)
    run_timed("A18", "Accessibility static + browser keyboard (skip link, Tab focus visible, Escape returns focus, 200% zoom), labels, aria-live, alt, reduced motion, no-JS note", "0 unlabeled controls / missing alt / multi-H1; skip link first; Escape returns focus; 0 overflow at 720x450; noscript notice present", a11y, "P1", ".tmp/m4-evidence/checks.json; .tmp/m4-evidence/browser-audit.json; docs/M4/M4-Accessibility.md")

    def perf_gate():
        d = perf.get("desktop", {})
        m = perf.get("mobile", {})
        after_mobile = {k: v["median"] for k, v in m.items() if k.startswith("after")}
        after_desktop = {k: v["median"] for k, v in d.items() if k.startswith("after")}
        lcp_bad_m = [k for k, v in after_mobile.items() if (v.get("lcp_ms") or 0) > 2500]
        cls_bad = [k for k, v in list(after_mobile.items()) + list(after_desktop.items()) if (v.get("cls") or 0) > 0.1]
        # jobs loading must not block checker: compare sample checker DCL vs off checker
        off_checker = d.get("after:/tools/checker/", {}).get("median", {})
        sample_checker = d.get("after-sample:/tools/checker/", {}).get("median", {})
        blocking = (sample_checker.get("dcl_ms") or 0) - (off_checker.get("dcl_ms") or 0) > 500
        ok = not lcp_bad_m and not cls_bad and not blocking and bool(after_mobile)
        actual = {"mobile_after": {k: {"lcp_ms": v.get("lcp_ms"), "cls": v.get("cls"), "fcp_ms": v.get("fcp_ms"), "ttfb_ms": v.get("ttfb_ms"), "requests": v.get("requests")} for k, v in after_mobile.items()},
                  "desktop_after": {k: {"lcp_ms": v.get("lcp_ms"), "cls": v.get("cls"), "fcp_ms": v.get("fcp_ms"), "ttfb_ms": v.get("ttfb_ms")} for k, v in after_desktop.items()},
                  "lcp_over_2500_mobile": lcp_bad_m, "cls_over_0_1": cls_bad, "jobs_block_checker": blocking,
                  "checker_dcl_off_vs_sample": [off_checker.get("dcl_ms"), sample_checker.get("dcl_ms")]}
        return ok, actual, "performance target or jobs non-blocking failed"
    run_timed("A19", "Lab performance cold-cache median of 3: mobile LCP<=2500ms, CLS<=0.1, jobs load not blocking checker", "mobile LCP<=2500ms, CLS<=0.1, DCL delta <=500ms", perf_gate, "P1", ".tmp/m4-evidence/perf.json; docs/M4/M4-Performance.md")

    row("A19-INP", "Real-user INP field data", "field INP available", "no real-user field data collected", False, "P2", "docs/M4/M4-Performance.md", "Real-user INP not measurable without production traffic/RUM; lab metrics recorded instead.", status="NOT TESTED")
    row("A20-REAL-DEVICE", "Physical iOS Safari / Android Chrome devices and real screen readers", "真机与读屏实测", "only headless Chrome CDP emulation (6 viewports, 210 page-viewport combos, 200% zoom) and static a11y checks executed", False, "P2", "docs/M4/M4-Accessibility.md; docs/M4/M4-QA.md", "No physical devices/screen readers in this environment; requires station owner execution.", status="NOT TESTED")
    row("A21", "5 real user comprehension sessions (5-second purpose, find checker, find RN comparison, no misread of official/qualification/historical jobs)", "5 real participants executed; no fabricated result", "heuristic expert review done; 5-person task script prepared in docs/M4/M4-User-Test.md; 0 real participants", False, "P1", "docs/M4/M4-User-Test.md", "Pending station owner execution; A21 is NOT claimed passed.", status="BLOCKED")

    # ---- release bundle + rollback ---------------------------------------
    def bundle_check():
        meta = bundle
        zip_path = DOCS / "release-candidate" / "compact-index-m4-candidate.zip"
        sums = (DOCS / "release-candidate" / "SHA256SUMS.txt").read_text(encoding="utf-8") if (DOCS / "release-candidate" / "SHA256SUMS.txt").exists() else ""
        actual_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest() if zip_path.exists() else None
        ok = (meta.get("verified") is True and meta.get("mismatches") == [] and actual_sha == meta.get("zip_sha256")
              and f"{actual_sha}  compact-index-m4-candidate.zip" in sums and meta.get("files", 0) > 300)
        actual = {"zip_sha256": actual_sha, "manifest_files": meta.get("files"), "verified": meta.get("verified"),
                  "source_commit": meta.get("source_commit"), "in_sha256sums": actual_sha in sums if actual_sha else False}
        return ok, actual, "release bundle checksum/extraction mismatch"
    run_timed("REL", "Release candidate bundle + SHA256SUMS + per-file manifest verification", "zip exists, SHA256 matches SHA256SUMS, extracted files match manifest 100%", bundle_check, "P0", "docs/M4/release-candidate/")

    def rb():
        ok = (rollback.get("all_passed") is True and len(rollback.get("scenarios", [])) == 8
              and all(s.get("passed") for s in rollback.get("scenarios", []))
              and rollback.get("restore_original_build", {}).get("ok") is True
              and rollback.get("evidence_integrity", {}).get("ok") is True
              and all(v.get("ok") for v in rollback.get("switches", {}).values()))
        actual = {"all_passed": rollback.get("all_passed"), "scenarios": len(rollback.get("scenarios", [])),
                  "restore": rollback.get("restore_original_build", {}).get("ok"),
                  "integrity": rollback.get("evidence_integrity", {}).get("ok"),
                  "switches": {k: v.get("ok") for k, v in rollback.get("switches", {}).items()}}
        return ok, actual, "rollback drill failed"
    run_timed("ROLLBACK", "Rollback drill: 8 fault scenarios + live->sample + sample->off + restore original build + revocation integrity", "all_passed true, 8/8 scenarios, restore byte-identical, data/store untouched", rb, "P0", ".tmp/m4-evidence/rollback.json; docs/M4/M4-Rollback.md")

    def overflow():
        of = browser.get("overflow_matrix", {})
        tested = sum(len(pages) for mode in of.get("matrix", {}).values() for pages in mode.values())
        over = [p for mode in of.get("matrix", {}).values() for pages in mode.values() for p, d in pages.items() if d.get("overflow")]
        z_bad = [p for p, d in of.get("zoom", {}).items() if d.get("overflow")]
        ok = tested >= 210 and not over and not z_bad
        return ok, {"tested": tested, "overflows": over[:8], "zoom_overflows": z_bad, "screenshots": len(browser.get("screenshots", []))}, "overflow found"
    run_timed("A20", "6 viewports x 12 pages x 3 modes overflow matrix + 200% zoom equivalent + screenshots", "0 horizontal overflow across >=210 combos, 0 zoom overflow, >=20 real screenshots", overflow, "P1", "docs/M4/screenshots/; .tmp/m4-evidence/browser-audit.json")

    # aggregate
    counts = {"PASS": 0, "FAIL": 0, "BLOCKED": 0, "NOT TESTED": 0}
    for r in rows:
        counts[r["status"]] += 1
    p0_fail = [r["id"] for r in rows if r["status"] == "FAIL" and r["severity"] == "P0"]
    result = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "duration_s": round(time.time() - started, 1),
        "gate": "M4.1 automated release gate",
        "expectations_baseline": "independent hard-coded baselines (M0 archive, data contract, product config)",
        "summary": {"total": len(rows), "status_counts": counts, "p0_failures": p0_fail, "self_test_pass": not p0_fail},
        "rows": rows,
    }
    (EVID / "test-m4-release.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"summary": result["summary"], "duration_s": result["duration_s"], "fails": [r["id"] for r in rows if r["status"] == "FAIL"]}, ensure_ascii=False, indent=1))
    return 0 if not p0_fail else 1


if __name__ == "__main__":
    sys.exit(main())
