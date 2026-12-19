#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Post-release production audit for https://compactindex.com (M4-Production archive).

Fetches the live sitemap, all sitemap URLs, the sample jobs page and key pages
with a browser User-Agent (Cloudflare blocks bare urllib), validates status,
canonical, robots meta, sample-mode contract and $39 commerce path, and compares
production bytes with the rebuilt sample candidate ('.tmp/m41-release/sample').
"""
from __future__ import annotations

import concurrent.futures
import csv
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://compactindex.com"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
OUTDIR = ROOT / "docs" / "M4-Production"
OUTDIR.mkdir(parents=True, exist_ok=True)
CANDIDATE = ROOT / ".tmp" / "m41-release" / "sample"
APPROVED = "https://creem.io/product/prod_5NCAGEFwuqcDvPIQoaggp".replace("Fwuqc", "Fwuqc")  # placeholder guard below
APPROVED = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"


def fetch(url: str, tries: int = 4) -> dict:
    """GET via curl using temp files (header/body separated; proxy CONNECT blocks ignored)."""
    import os
    import tempfile
    last = None
    for attempt in range(tries):
        fh, hp = tempfile.mkstemp(prefix="m42h-", suffix=".txt")
        fb, bp = tempfile.mkstemp(prefix="m42b-", suffix=".bin")
        os.close(fh)
        os.close(fb)
        try:
            proc = subprocess.run(
                ["curl", "-sS", "--max-time", "45", "-A", UA, "-D", hp, "-o", bp, "-w", "%{http_code}", url],
                capture_output=True, text=True,
            )
            try:
                status = int((proc.stdout or "").strip().splitlines()[-1] or 0)
            except Exception:
                status = 0
            head_raw = Path(hp).read_text(encoding="iso-8859-1", errors="replace")
            body = Path(bp).read_bytes()
        finally:
            for f in (hp, bp):
                try:
                    os.unlink(f)
                except OSError:
                    pass
        # With an HTTP proxy, -D contains "HTTP/1.1 200 Connection Established" then the real response block.
        blocks = [b for b in head_raw.replace("\r\n", "\n").split("\n\n") if b.strip().startswith("HTTP/")]
        last_block = blocks[-1] if blocks else ""
        headers = {}
        for line in last_block.splitlines()[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        if status in (200, 404, 301, 302, 403):
            return {"http": status, "headers": headers, "body": body, "error": None}
        last = f"status={status} rc={proc.returncode} err={proc.stderr[-160:]!r}"
        time.sleep(1.0 + attempt)
    return {"http": 0, "headers": {}, "body": b"", "error": last}


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def check_url(url: str, expect_status: int = 200, canonical: bool = True, indexable: bool = True) -> dict:
    path = url[len(BASE):] or "/"
    r = fetch(url)
    body = r["body"]
    text = body.decode("utf-8", "replace")
    title_m = re.search(r"<title>(.*?)</title>", text, re.S | re.I)
    title = re.sub(r"\s+", " ", title_m.group(1)).strip() if title_m else ""
    can_m = re.search(r'<link rel="canonical" href="([^"]+)"', text)
    canon = can_m.group(1) if can_m else ""
    canon_ok = (canon.rstrip("/") == (BASE + path).rstrip("/")) if canonical else None
    robots_m = re.search(r'<meta name="robots" content="([^"]+)"', text)
    robots = robots_m.group(1) if robots_m else ""
    if path == "/404.html":
        robots_ok = "noindex" in robots.lower()
    elif indexable:
        robots_ok = "noindex" not in robots.lower()
    else:
        robots_ok = "noindex" in robots.lower() and "follow" in robots.lower()
    http_ok = r["http"] == expect_status
    if expect_status != 200:
        ok = http_ok
    else:
        ok = bool(http_ok and title and canon_ok and robots_ok)
    return {
        "path": path, "http": r["http"], "bytes": len(body), "sha256": sha(body), "title": title,
        "canonical": canon, "canonical_ok": canon_ok, "robots_meta": robots, "robots_ok": robots_ok, "ok": ok,
        "headers": {k: v for k, v in r["headers"].items() if k in ("x-robots-tag", "x-preview-environment", "content-type", "cache-control")},
        "error": r["error"],
    }


def main() -> int:
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    res: dict = {"started_at_utc": started, "base": BASE, "failures": []}

    def need(name: str, ok: bool, detail=None):
        res.setdefault("checks", []).append({"name": name, "pass": bool(ok), "detail": detail})
        if not ok:
            res["failures"].append(name)

    # --- key pages ---
    key = fetch(BASE + "/")
    key_text = key["body"].decode("utf-8", "replace")
    res["home"] = {"http": key["http"], "bytes": len(key["body"]), "sha256": sha(key["body"]),
                   "headers": {k: v for k, v in key["headers"].items() if k in ("x-robots-tag", "x-preview-environment", "content-type")}}
    need("home_200", key["http"] == 200)
    need("home_no_preview_noindex_header", "x-robots-tag" not in key["headers"] and "x-preview-environment" not in key["headers"], res["home"]["headers"])
    _home_robots_m = re.search(r'<meta name="robots" content="([^"]*)"', key_text)
    res["home"]["meta_robots"] = _home_robots_m.group(1) if _home_robots_m else ""
    need("home_html_no_noindex", "noindex" not in res["home"]["meta_robots"].lower())
    need("home_links_jobs_examples_nav", 'href="/jobs/remote-rn/"' in key_text and "RN Job Examples" in key_text)
    need("home_v2_checker_entry", 'href="/tools/checker/"' in key_text)
    need("home_v2_markers", all(x in key_text for x in ("Compact Index", "structured-data")) or "application/ld+json" in key_text)

    # --- sitemap / robots / feed ---
    sm = fetch(BASE + "/sitemap.xml")
    sm_text = sm["body"].decode("utf-8", "replace")
    locs = re.findall(r"<loc>([^<]+)</loc>", sm_text)
    res["sitemap"] = {"http": sm["http"], "bytes": len(sm["body"]), "sha256": sha(sm["body"]), "loc_count": len(locs), "has_jobs": "/jobs/" in sm_text}
    need("sitemap_200", sm["http"] == 200)
    need("sitemap_374_locs", len(locs) == 374, len(locs))
    need("sitemap_excludes_jobs", "/jobs/" not in sm_text)
    need("sitemap_no_preview_headers", "x-robots-tag" not in sm["headers"])

    rb = fetch(BASE + "/robots.txt")
    rb_text = rb["body"].decode("utf-8", "replace")
    star = re.search(r"User-agent: \*\n((?:Disallow:[^\n]*\n|Allow:[^\n]*\n)+)", rb_text)
    star_block = star.group(1) if star else ""
    res["robots"] = {"http": rb["http"], "bytes": len(rb["body"]), "sha256": sha(rb["body"]), "star_block": star_block.strip().splitlines()}
    need("robots_200", rb["http"] == 200)
    need("robots_no_global_disallow", star_block.strip().splitlines()[0] == "Allow: /" and "Disallow: /\n" not in (star_block + "\n"))
    need("robots_has_sitemap", "Sitemap: https://compactindex.com/sitemap.xml" in rb_text)
    need("robots_no_preview_disallow_all_comment", "v2-sample-preview" not in rb_text and "M4.1 isolated preview" not in rb_text)

    fd = fetch(BASE + "/changes/feed.xml")
    fd_text = fd["body"].decode("utf-8", "replace")
    res["feed"] = {"http": fd["http"], "bytes": len(fd["body"]), "sha256": sha(fd["body"]), "entries": len(re.findall(r"<entry[\s>]", fd_text))}
    need("feed_200_14_entries", fd["http"] == 200 and res["feed"]["entries"] == 14, res["feed"])

    # --- jobs sample page ---
    jp = fetch(BASE + "/jobs/remote-rn/")
    jt = jp["body"].decode("utf-8", "replace")
    jr = re.search(r'<meta name="robots" content="([^"]+)"', jt)
    j_meta = jr.group(1) if jr else ""
    j_links = re.findall(r'<a[^>]+href="([^"]+)"', jt)
    j_external = sorted({h for h in j_links if re.match(r"^(https?:)?//", h)})
    schema_terms = [n for n in ("application_fee_usd", "state_fee_usd", "special_role", "compact_slug", "state_code", "data_as_of") if n in jt]
    res["jobs"] = {
        "http": jp["http"], "bytes": len(jp["body"]), "sha256": sha(jp["body"]), "headers": {k: v for k, v in jp["headers"].items() if k.startswith("x-")},
        "meta_robots": j_meta, "in_sitemap": "/jobs/" in sm_text, "external_links": j_external,
        "data_jobs_mode": (re.search(r'data-jobs-mode="([^"]+)"', jt) or [None, None])[1],
        "has_embedded_sample_data": "data-jobs-data" in jt, "uses_presentation_keys": "residence_allowed_codes" in jt,
        "raw_schema_terms": schema_terms,
        "has_live_api_ref": "/api/jobs/remote-rn" in jt or "data-jobs-api" in jt,
        "phrases": {p: (p.lower() in jt.lower()) for p in (
            "Historical research examples, not live openings", "does not guarantee", "About these research examples",
            "help you understand", "may have closed", "December 18, 2026",
            "Apply now", "/jobs/remote-rn/apply",
        )},
        "sample_cards": len(re.findall(r'class="rn-job"', jt)),
    }
    need("jobs_200", jp["http"] == 200)
    need("jobs_x_robots_tag_noindex_follow", jp["headers"].get("x-robots-tag", "").replace(" ", "") == "noindex,follow", jp["headers"].get("x-robots-tag"))
    need("jobs_meta_noindex_follow", j_meta.replace(" ", "") == "noindex,follow", j_meta)
    need("jobs_not_in_sitemap", "/jobs/" not in sm_text)
    need("jobs_sample_mode_attr", res["jobs"]["data_jobs_mode"] == "sample")
    need("jobs_no_live_api_reference", not res["jobs"]["has_live_api_ref"])
    need("jobs_no_raw_schema_terms", not schema_terms, schema_terms)
    need("jobs_presentation_keys", res["jobs"]["uses_presentation_keys"] and res["jobs"]["has_embedded_sample_data"])
    need("jobs_historical_copy", all(res["jobs"]["phrases"][p] for p in ("Historical research examples, not live openings", "does not guarantee", "About these research examples", "help you understand", "may have closed")))
    need("jobs_checked_date_2026_12_18", res["jobs"]["phrases"]["December 18, 2026"])
    # Footer badge links (Findly / Twelve Tools) are the only external links allowed; no application links.
    badge_hosts = {"findly.tools", "twelve.tools"}
    j_ext_hosts = sorted({re.sub(r"^https?://", "", h).split("/")[0] for h in j_external})
    j_apply_like = [h for h in j_links if "apply" in h.lower() and not h.startswith("#")]
    res["jobs"]["external_hosts"] = j_ext_hosts
    res["jobs"]["apply_like_links"] = j_apply_like
    need("jobs_no_real_apply_links", res["jobs"]["phrases"]["Apply now"] is False and res["jobs"]["phrases"]["/jobs/remote-rn/apply"] is False
         and set(j_ext_hosts) <= badge_hosts and not j_apply_like, {"external_hosts": j_ext_hosts, "apply_like": j_apply_like})

    # --- $39 commerce ---
    pr = fetch(BASE + "/pricing/")
    pt = pr["body"].decode("utf-8", "replace")
    creem_urls = sorted(set(re.findall(r"https://creem\.io/[A-Za-z0-9_./?=&-]+", pt)))
    standalone_19 = re.findall(r"\$19(?!\d)", pt)
    res["pricing"] = {
        "http": pr["http"], "bytes": len(pr["body"]), "sha256": sha(pr["body"]), "creem_urls": creem_urls,
        "approved_url_count": pt.count(APPROVED), "has_39": "$39" in pt, "has_one_time": "one-time" in pt.lower(),
        "standalone_19": len(standalone_19), "btn_disabled": "btn-disabled" in pt,
        "fallback_copy": "Purchase temporarily unavailable" in pt or "Not in this build." in pt,
        "apply_blocked": "Apply now" in pt,
    }
    need("pricing_200", pr["http"] == 200)
    need("pricing_only_approved_creem_url", creem_urls == [APPROVED], creem_urls)
    need("pricing_approved_url_present", pt.count(APPROVED) >= 2, pt.count(APPROVED))
    need("pricing_39_one_time", res["pricing"]["has_39"] and res["pricing"]["has_one_time"])
    need("pricing_no_standalone_19", not standalone_19, len(standalone_19))
    need("pricing_no_disabled_fallback", not res["pricing"]["btn_disabled"] and not res["pricing"]["fallback_copy"])
    # home CTA
    home_creem = sorted(set(re.findall(r"https://creem\.io/[A-Za-z0-9_./?=&-]+", key_text)))
    res["home"]["creem_urls"] = home_creem
    need("home_creem_only_approved", set(home_creem) <= {APPROVED}, home_creem)

    # --- 404 checks ---
    for p in ("/jobs/", "/m42-nonexistent-probe-page/", "/api/jobs/remote-rn"):
        r = fetch(BASE + p)
        res.setdefault("not_found", {})[p] = {"http": r["http"], "bytes": len(r["body"])}
    need("not_found_probes_404", all(v["http"] == 404 for v in res["not_found"].values()), res["not_found"])

    # --- data exports & nav pages ---
    exports = {}
    for p in ("/assets/data/checker.json", "/assets/data/compact-states.csv", "/assets/data/compact-states.jsonl", "/assets/data/compacts.json", "/assets/data/datapackage.json", "/assets/data/endorsements.csv", "/assets/data/endorsements.json"):
        r = fetch(BASE + p)
        exports[p] = {"http": r["http"], "bytes": len(r["body"]), "sha256": sha(r["body"])}
    res["exports"] = exports
    need("exports_200", all(v["http"] == 200 and v["bytes"] > 0 for v in exports.values()))
    exp_cmp = {}
    for p in exports:
        cf = CANDIDATE / p.lstrip("/")
        r = fetch(BASE + p)
        cb = cf.read_bytes() if cf.exists() else b""
        pb = r["body"]
        same_bytes = cb == pb
        same_lf = cb.replace(b"\r\n", b"\n") == pb.replace(b"\r\n", b"\n")
        exp_cmp[p] = {"bytes_identical": same_bytes, "identical_after_lf_normalize": same_lf,
                      "prod_bytes": len(pb), "cand_bytes": len(cb)}
    # datapackage.json records build-host line-ending byte sizes; compare it semantically.
    dp_prod = json.loads(fetch(BASE + "/assets/data/datapackage.json")["body"].decode("utf-8"))
    dp_cand = json.loads((CANDIDATE / "assets/data/datapackage.json").read_text(encoding="utf-8"))
    def strip_bytes(doc):
        d = json.loads(json.dumps(doc))
        for r in d.get("resources", []):
            r.pop("bytes", None)
        return d
    exp_cmp["/assets/data/datapackage.json"]["semantic_equal_ignoring_resource_bytes"] = strip_bytes(dp_prod) == strip_bytes(dp_cand)
    res["exports_match_candidate"] = exp_cmp
    need("exports_match_rebuilt_candidate", all(v["bytes_identical"] or v["identical_after_lf_normalize"] or v.get("semantic_equal_ignoring_resource_bytes") for v in exp_cmp.values()), exp_cmp)

    # --- delta production vs rebuilt sample candidate ---
    compares = ["index.html", "pricing/index.html", "jobs/remote-rn/index.html", "sitemap.xml", "robots.txt", "llms.txt",
                "changes/feed.xml", "tools/checker/index.html", "compacts/index.html", "states/index.html",
                "compacts/nlc/index.html", "terms/index.html", "dataset/index.html", "method/index.html",
                "assets/site.css", "assets/checker.js", "assets/remote-rn.js", "assets/nav.js", "_headers"]
    ci_dir = ROOT / ".tmp" / "m42" / "ci-artifact"
    ci_hashes = {}
    if ci_dir.is_dir():
        ci_hashes = {q.relative_to(ci_dir).as_posix(): sha(q.read_bytes()) for q in ci_dir.rglob("*") if q.is_file()}
    delta = {}
    for rel in compares:
        p = "/" + rel
        if rel.endswith("index.html"):
            p = "/" + rel[: -len("index.html")]
        r = fetch(BASE + p)
        cf = CANDIDATE / rel
        same = cf.exists() and sha(cf.read_bytes()) == sha(r["body"])
        entry = {"path": p, "http": r["http"], "prod_sha256": sha(r["body"]), "cand_sha256": sha(cf.read_bytes()) if cf.exists() else None, "identical": same,
                 "identical_to_ci_artifact": (ci_hashes.get(rel) == sha(r["body"])) if ci_hashes else None}
        if rel == "_headers":
            entry["explained_by"] = "Cloudflare Pages does not serve /_headers (404); header rules are applied at the edge"
            entry["normalized_identical"] = r["http"] == 404
        elif not same and cf.exists():
            a = r["body"].decode("utf-8", "replace")
            b = cf.read_text(encoding="utf-8")
            # collect short differing fragments
            import difflib
            sm_ = difflib.SequenceMatcher(None, b, a, autojunk=False)
            frags = []
            for tag, i1, i2, j1, j2 in sm_.get_opcodes():
                if tag != "equal":
                    frags.append({"cand": b[i1:i2][:160], "prod": a[j1:j2][:160]})
                    if len(frags) >= 6:
                        break
            entry["diff_fragments"] = frags
            entry["cand_len"] = len(b)
            entry["prod_len"] = len(a)
            # Explainable diffs: CI-injected sameAs JSON-LD (COMPACT_SAME_AS_URLS) or line endings.
            na = re.sub(r',"sameAs":\[[^\]]*\]', "", a)
            nb = re.sub(r',"sameAs":\[[^\]]*\]', "", b)
            if rel.endswith(".html") and na == nb:
                entry["explained_by"] = "CI repository variable COMPACT_SAME_AS_URLS injects sameAs JSON-LD into HTML; all other bytes identical"
                entry["normalized_identical"] = True
            elif na.replace("\r\n", "\n") == nb.replace("\r\n", "\n"):
                entry["explained_by"] = ("CRLF (Windows candidate build) vs LF (Linux CI build) line endings only"
                                         + (" + sameAs JSON-LD injection" if rel.endswith(".html") else "") + "; content identical after normalization")
                entry["normalized_identical"] = True
            elif entry.get("identical_to_ci_artifact"):
                entry["explained_by"] = ("identical to the GitHub Actions build artifact (CI repository variables COMPACT_DATASET_DOI_URL / COMPACT_SAME_AS_URLS apply the DOI citation and sameAs JSON-LD; "
                                         "the local candidate build intentionally strips COMPACT_* env, and dataset byte-size labels reflect Windows CRLF vs Linux LF)")
                entry["normalized_identical"] = True
            else:
                entry["normalized_identical"] = False
        delta[p] = entry
    res["delta_vs_candidate"] = delta
    res["delta_identical_count"] = sum(1 for v in delta.values() if v["identical"])
    res["delta_different"] = sorted(p for p, v in delta.items() if not v["identical"])
    res["delta_unexplained"] = sorted(p for p, v in delta.items() if not v["identical"] and not v.get("normalized_identical"))
    need("delta_prod_vs_candidate_all_identical_or_explained", not res["delta_unexplained"], res["delta_unexplained"])

    # --- all sitemap URLs ---
    urls = []
    for loc in locs:
        urls.append(loc)
    extra = [BASE + "/", BASE + "/jobs/remote-rn/"]
    for loc in extra:
        if loc not in urls:
            urls.append(loc)
    rows: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(check_url, u, 200, True, u != BASE + "/jobs/remote-rn/"): u for u in urls}
        for fut in concurrent.futures.as_completed(futs):
            rows.append(fut.result())
    rows.sort(key=lambda r: r["path"])
    sitemap_rows = [r for r in rows if not r["path"].startswith("/jobs/")]
    jobs_rows = [r for r in rows if r["path"].startswith("/jobs/")]
    # 404.html is in sitemap? no. keep as is.
    csv_path = OUTDIR / "M4.1-Production-URL-Audit.csv"
    cols = ["path", "http", "bytes", "title", "canonical_ok", "robots_meta", "robots_ok", "ok", "sha256_16", "x_robots_tag"]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({"path": r["path"], "http": r["http"], "bytes": r["bytes"], "title": r["title"], "canonical_ok": r["canonical_ok"],
                        "robots_meta": r["robots_meta"], "robots_ok": r["robots_ok"], "ok": r["ok"], "sha256_16": r["sha256"][:16],
                        "x_robots_tag": r["headers"].get("x-robots-tag", "")})
    res["url_audit"] = {
        "rows": len(rows), "all_ok": all(r["ok"] for r in rows), "failed": [r["path"] for r in rows if not r["ok"]][:20],
        "sitemap_rows": len(sitemap_rows), "sitemap_all_ok": all(r["ok"] for r in sitemap_rows),
        "sitemap_http_200": sum(1 for r in sitemap_rows if r["http"] == 200),
        "jobs_rows": len(jobs_rows), "jobs_ok": all(r["ok"] for r in jobs_rows),
        "any_x_robots_noindex_on_canonical": [r["path"] for r in sitemap_rows if "noindex" in r["headers"].get("x-robots-tag", "").lower() or "noindex" in r["robots_meta"].lower()][:10],
        "any_preview_header": [r["path"] for r in rows if "x-preview-environment" in r["headers"]][:5],
        "csv": "docs/M4-Production/M4.1-Production-URL-Audit.csv",
    }
    need("all_urls_ok", res["url_audit"]["all_ok"], res["url_audit"]["failed"])
    need("sitemap_374_all_200_ok", len(sitemap_rows) == 374 and res["url_audit"]["sitemap_http_200"] == 374 and res["url_audit"]["sitemap_all_ok"], res["url_audit"]["sitemap_rows"])
    need("no_noindex_on_canonical_pages", not res["url_audit"]["any_x_robots_noindex_on_canonical"], res["url_audit"]["any_x_robots_noindex_on_canonical"])
    need("no_preview_header_anywhere", not res["url_audit"]["any_preview_header"])

    if ci_hashes:
        sm_ok = 0
        sm_bad = []
        for r in sitemap_rows + jobs_rows:
            pth = r["path"]
            rel = "index.html" if pth == "/" else (pth.strip("/") + "/index.html")
            if pth == "/jobs/remote-rn/":
                rel = "jobs/remote-rn/index.html"
            if ci_hashes.get(rel) == r["sha256"]:
                sm_ok += 1
            else:
                sm_bad.append(pth)
        res["production_vs_ci_artifact_pages"] = {"checked": len(sitemap_rows) + len(jobs_rows), "identical": sm_ok, "mismatched": sm_bad[:20]}
        need("production_pages_match_ci_artifact", not sm_bad, res["production_vs_ci_artifact_pages"])
    res["ok"] = not res["failures"]
    res["finished_at_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (OUTDIR / "M4.1-Production-Audit.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("CHECKS:", sum(1 for c in res["checks"] if c["pass"]), "/", len(res["checks"]), "failures:", res["failures"])
    print("URL AUDIT:", {k: v for k, v in res["url_audit"].items() if k != "failed"})
    print("DELTA vs candidate: identical", res["delta_identical_count"], "/", len(delta), "different:", res["delta_different"], "unexplained:", res["delta_unexplained"])
    print("PROD vs CI ARTIFACT pages:", res.get("production_vs_ci_artifact_pages"))
    for p in res["delta_different"]:
        d = delta[p]
        print("  DIFF", p, "frags", json.dumps(d.get("diff_fragments", [])[:3], ensure_ascii=False)[:500])
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
