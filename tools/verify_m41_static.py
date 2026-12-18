#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M4.1 static audit over the three fresh builds in .tmp/m41-release/{off,sample,live}."""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from production_commerce_gate import APPROVED_PLAYBOOK_URL, check_release_dist  # noqa: E402

WORK = ROOT / ".tmp" / "m41-release"
M0ZIP = ROOT / ".tmp" / "v2" / "M0" / "snapshot" / "production-site-dist-run50002354189.zip"
M4ZIP = ROOT / "docs" / "M4" / "release-candidate" / "compact-index-m4-candidate.zip"
OUT = WORK / "static-audit.json"


def locs(xml: str) -> list[str]:
    return re.findall(r"<loc>(.*?)</loc>", xml)


def visible(html: str) -> str:
    html = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S | re.I)
    import html as h
    return re.sub(r"\s+", " ", h.unescape(re.sub(r"<[^>]+>", " ", html)))


def main() -> int:
    audit: dict = {"checks": [], "modes": {}}

    def check(cid: str, ok: bool, detail=None, severity: str = "P0") -> None:
        audit["checks"].append({"id": cid, "ok": bool(ok), "detail": detail, "severity": severity})

    rows = list(csv.DictReader((ROOT / "docs" / "M4" / "M4-URL-Audit.csv").open(encoding="utf-8")))
    baseline_urls = [r["url"] for r in rows if r["in_sitemap"] == "yes"]
    m4_urls = locs(zipfile.ZipFile(M4ZIP).read("site-dist/sitemap.xml").decode("utf-8"))
    m0_urls = locs(zipfile.ZipFile(M0ZIP).read("sitemap.xml").decode("utf-8")) if M0ZIP.exists() else []
    check("STATIC-01", len(baseline_urls) == 374 and sorted(baseline_urls) == sorted(m4_urls), {"baseline": len(baseline_urls), "m4": len(m4_urls)})
    if m0_urls:
        check("STATIC-02", sorted(m0_urls) == sorted(baseline_urls), {"m0": len(m0_urls)})

    m4_data = {}
    with zipfile.ZipFile(M4ZIP) as z:
        for n in z.namelist():
            if n.startswith("site-dist/assets/data/"):
                m4_data[n[len("site-dist/"):]] = hashlib.sha256(z.read(n)).hexdigest()

    published = json.loads((ROOT / "data/jobs/published/remote-rn.json").read_text(encoding="utf-8"))
    live_titles = [j["title"] for j in published.get("jobs", [])]
    live_ids = [str(j["source_job_id"]) for j in published.get("jobs", [])]
    samples_payload = json.loads((ROOT / "data/jobs/samples.json").read_text(encoding="utf-8"))
    sample_date = samples_payload["sample_date"]
    sample_titles = [s["title"] for s in samples_payload["samples"]]

    for mode in ("off", "sample", "live"):
        dist = WORK / mode
        htmls = sorted(dist.rglob("*.html"))
        sitemap = (dist / "sitemap.xml").read_text(encoding="utf-8")
        sm_urls = locs(sitemap)
        feed = (dist / "changes" / "feed.xml").read_text(encoding="utf-8")
        pricing = (dist / "pricing" / "index.html").read_text(encoding="utf-8")
        home = (dist / "index.html").read_text(encoding="utf-8")
        headers = (dist / "_headers").read_text(encoding="utf-8")
        jobs_path = dist / "jobs" / "remote-rn" / "index.html"
        gate = check_release_dist(dist)
        all_html = {f.relative_to(dist).as_posix(): f.read_text(encoding="utf-8", errors="replace") for f in htmls}
        noindex_pages = sorted(rel for rel, t in all_html.items() if re.search(r'<meta name="robots" content="[^"]*noindex', t))
        canon_bad = []
        for rel, t in all_html.items():
            if rel in ("404.html",):
                continue
            exp_path = "/" if rel == "index.html" else "/" + rel[:-len("index.html")]
            m = re.search(r'<link rel="canonical" href="([^"]+)"', t)
            if not m or m.group(1) != "https://compactindex.com" + exp_path:
                canon_bad.append((rel, m.group(1) if m else None))
        data_hashes = {f"assets/data/{p.name}": hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((dist / "assets" / "data").iterdir()) if p.is_file()}
        data_same_as_m4 = {k: (v == m4_data.get(k)) for k, v in data_hashes.items()}
        mode_info = {
            "html_files": len(htmls),
            "sitemap_urls": len(sm_urls),
            "sitemap_url_set_equals_baseline": sorted(sm_urls) == sorted(baseline_urls),
            "sitemap_excludes_jobs": "/jobs/remote-rn/" not in sm_urls and "/jobs/" not in sm_urls,
            "feed_entries": feed.count("<entry"),
            "jobs_page_present": jobs_path.is_file(),
            "commerce_gate": gate,
            "pricing_disabled_text": "Purchase temporarily unavailable" in pricing,
            "pricing_approved_link": f'href="{APPROVED_PLAYBOOK_URL}"' in pricing,
            "home_approved_link": f'href="{APPROVED_PLAYBOOK_URL}"' in home,
            "standalone_19_text_any_page": [rel for rel, t in all_html.items() if re.search(r"\$19(?!\d)", t)],
            "noindex_pages": noindex_pages,
            "non_jobs_noindex_pages": [p for p in noindex_pages if p not in ("jobs/remote-rn/index.html", "404.html")],
            "canonical_mismatches": canon_bad,
            "exports_match_m4": data_same_as_m4,
            "headers_global_noindex": bool(re.search(r"^/\*\s*\n((?:  [^\n]*\n)*?)  X-Robots-Tag: noindex", headers, flags=re.M)),
            "jobs_links_home": len(re.findall(r'href="/jobs/remote-rn/"', home)),
        }
        mode_info["live_posting_titles_leaked_any_html"] = []
        mode_info["live_source_ids_leaked_any_html"] = []
        if jobs_path.is_file():
            jt = jobs_path.read_text(encoding="utf-8")
            v = visible(jt)
            mode_info["jobs"] = {
                "robots_meta": re.findall(r'<meta name="robots" content="([^"]+)"', jt),
                "headers_rule_noindex": "/jobs/remote-rn/" in headers and "X-Robots-Tag: noindex, follow" in headers,
                "api_refs": len(re.findall(r"/api/jobs/remote-rn|data-jobs-api", jt)),
                "embedded_jobs_data": "data-jobs-data" in jt,
                "apply_or_canonical_external_hrefs": sorted(set(h for h in re.findall(r'href="([^"]+)"', jt) if h.startswith("http") and "compactindex.com" not in h and "findly.tools" not in h and "twelve.tools" not in h)),
                "sample_phrase_not_live_openings": "not live openings" in v,
                "sample_phrase_guarantee": "does not guarantee" in v,
                "sample_phrase_understand_requirements": "help you understand how employers describe" in v,
                "sample_phrase_may_have_closed": "may have closed" in v,
                "live_claims_hiring_now": bool(re.search(r"hiring now|apply now|guaranteed open", v, re.I)),
                "sample_cards_checked_date_present": "December 18, 2026" in v if mode == "sample" else None,
                "sample_titles_present": [t for t in sample_titles if t.split(" (")[0][:20] in v] if mode == "sample" else None,
                "live_titles_leaked": [t for t in live_titles if t in v] if jobs_path.exists() else [],
            }
            # scan every html file for live posting leakage
            allowed_titles = set(sample_titles) if mode == "sample" else set()
            leaked_titles = sorted({t for t in live_titles
                                    if not any(t == at or t in at or at in t for at in allowed_titles)
                                    and any(t in t2 for t2 in all_html.values())})
            mode_info["live_posting_titles_leaked_any_html"] = leaked_titles
            sample_ids = {str(s["source_job_id"]) for s in samples_payload["samples"]}
            allowed_ids = sample_ids if mode == "sample" else set()
            mode_info["live_source_ids_leaked_any_html"] = sorted({i for i in live_ids if i not in allowed_ids and any(f"Job ID {i}" in t2 for t2 in all_html.values())})
        audit["modes"][mode] = mode_info

    off, sample, live = audit["modes"]["off"], audit["modes"]["sample"], audit["modes"]["live"]
    check("STATIC-03", (off["html_files"], sample["html_files"], live["html_files"]) == (375, 376, 376), {m: audit["modes"][m]["html_files"] for m in ("off", "sample", "live")})
    check("STATIC-04", all(audit["modes"][m]["sitemap_urls"] == 374 and audit["modes"][m]["sitemap_url_set_equals_baseline"] for m in ("off", "sample", "live")), {m: audit["modes"][m]["sitemap_url_set_equals_baseline"] for m in ("off", "sample", "live")})
    check("STATIC-05", all(audit["modes"][m]["sitemap_excludes_jobs"] for m in ("off", "sample", "live")))
    check("STATIC-06", all(audit["modes"][m]["feed_entries"] == 14 for m in ("off", "sample", "live")), {m: audit["modes"][m]["feed_entries"] for m in ("off", "sample", "live")})
    check("STATIC-07", off["jobs_page_present"] is False and off["jobs_links_home"] == 0)
    check("STATIC-08", sample["jobs_page_present"] is True and live["jobs_page_present"] is True)
    check("STATIC-09", all(audit["modes"][m]["commerce_gate"]["ok"] for m in ("off", "sample", "live")))
    check("STATIC-10", all(audit["modes"][m]["non_jobs_noindex_pages"] == [] for m in ("off", "sample", "live")), {m: audit["modes"][m]["non_jobs_noindex_pages"] for m in ("off", "sample", "live")})
    check("STATIC-11", all(not audit["modes"][m]["headers_global_noindex"] for m in ("off", "sample", "live")))
    check("STATIC-12", all(len(audit["modes"][m]["canonical_mismatches"]) == 0 for m in ("off", "sample", "live")), {m: audit["modes"][m]["canonical_mismatches"][:3] for m in ("off", "sample", "live")})
    check("STATIC-13", all(not audit["modes"][m]["standalone_19_text_any_page"] for m in ("off", "sample", "live")))
    check("STATIC-14", all(audit["modes"][m]["pricing_approved_link"] and audit["modes"][m]["home_approved_link"] and not audit["modes"][m]["pricing_disabled_text"] for m in ("off", "sample", "live")))
    check("STATIC-15", all(all(v.values()) for m in ("off", "sample", "live") for k, v in []), "n/a")
    exports_ok = all(all(audit["modes"][m]["exports_match_m4"].values()) for m in ("off", "sample", "live"))
    check("STATIC-15", exports_ok, {m: audit["modes"][m]["exports_match_m4"] for m in ("off", "sample", "live")})
    sj, lj = sample["jobs"], live["jobs"]
    check("STATIC-16", sj["robots_meta"] == ["noindex,follow"] and sj["headers_rule_noindex"] and sj["api_refs"] == 0, sj)
    check("STATIC-17", sj["embedded_jobs_data"] and sj["apply_or_canonical_external_hrefs"] == [], sj["apply_or_canonical_external_hrefs"])
    check("STATIC-18", sj["sample_phrase_not_live_openings"] and sj["sample_phrase_guarantee"] and sj["sample_phrase_understand_requirements"] and sj["sample_phrase_may_have_closed"] and sj["sample_cards_checked_date_present"] and not sj["live_claims_hiring_now"], sj)
    check("STATIC-19", lj["embedded_jobs_data"] is False and lj["api_refs"] >= 1 and lj["robots_meta"] == ["noindex,follow"], {k: lj[k] for k in ("embedded_jobs_data", "api_refs", "robots_meta")})
    leaked = [t for m in ("off", "sample", "live") for t in audit["modes"][m]["live_posting_titles_leaked_any_html"]]
    check("STATIC-20", not leaked, leaked[:5])
    # sample-specific entries
    sdist = WORK / "sample"
    home = (sdist / "index.html").read_text(encoding="utf-8")
    nlc = (sdist / "compacts/nlc/index.html").read_text(encoding="utf-8")
    texas = (sdist / "states/texas/index.html").read_text(encoding="utf-8")
    detail = (sdist / "compacts/nlc/california/index.html").read_text(encoding="utf-8")
    check("STATIC-21", "RN Job Examples" in home and 'href="/jobs/remote-rn/"' in home and "research examples" in home.lower() or "research example" in home.lower())
    check("STATIC-22", all('href="/jobs/remote-rn/"' in h and "RN Job Examples" in h for h in (nlc, texas, detail)))
    # sample date accuracy
    check("STATIC-23", sample_date == "2026-12-18" and "December 18, 2026" in visible((sdist / "jobs/remote-rn/index.html").read_text(encoding="utf-8")), sample_date)

    audit["summary"] = {"total": len(audit["checks"]), "passed": sum(1 for c in audit["checks"] if c["ok"]), "failed": [c["id"] for c in audit["checks"] if not c["ok"]]}
    OUT.write_text(json.dumps(audit, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(audit["summary"], ensure_ascii=False))
    for c in audit["checks"]:
        if not c["ok"]:
            print("FAIL", c["id"], json.dumps(c["detail"], ensure_ascii=False)[:400])
    return 0 if not audit["summary"]["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
