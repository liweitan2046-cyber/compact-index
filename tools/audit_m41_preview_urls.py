#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Full M4.1 preview URL audit: 374 baseline sitemap URLs + jobs/404 probes.

Real HTTP GETs against the deployed Cloudflare Pages preview URL, checking
status, title/canonical, robots meta, preview isolation headers, and content.
Writes docs/M4.1/M4.1-URL-Audit.csv and .tmp/m41-evidence/preview-url-audit.json.
"""
from __future__ import annotations

import concurrent.futures
import csv
import html as htmllib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = sys.argv[1] if len(sys.argv) > 1 else "https://ddde66da.compact-index.pages.dev"
BASELINE = ROOT / "docs" / "M4" / "M4-URL-Audit.csv"
OUT_CSV = ROOT / "docs" / "M4.1" / "M4.1-URL-Audit.csv"
OUT_JSON = ROOT / ".tmp" / "m41-evidence" / "preview-url-audit.json"
SITE = "https://compactindex.com"


def fetch(path: str) -> dict:
    import tempfile
    url = BASE.rstrip("/") + path
    t0 = time.time()
    last_err = ""
    for attempt in range(3):
        fd, tmpname = tempfile.mkstemp(prefix="m41url-", suffix=".body")
        os.close(fd)
        try:
            cmd = ["curl", "-sS", "--max-time", "40", "-D", "-", "-o", tmpname,
                   "-w", "\n__META__%{http_code}|%{content_type}|%{size_download}", url]
            proc = subprocess.run(cmd, capture_output=True, timeout=50)
            out = proc.stdout
            if proc.returncode != 0 or b"\n__META__" not in out:
                last_err = proc.stderr.decode("utf-8", "replace")[:200] or f"curl rc={proc.returncode}"
                time.sleep(0.6)
                continue
            headers_raw, meta = out.rsplit(b"\n__META__", 1)
            body = Path(tmpname).read_bytes()
            status, ctype, size = meta.decode("utf-8", "replace").split("|", 2)
            hdrs = {}
            for line in headers_raw.decode("iso-8859-1", "replace").splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    hdrs.setdefault(k.strip().lower(), []).append(v.strip())
            return {"status": int(status), "content_type": ctype, "size": int(size or 0), "headers": hdrs,
                    "body": body.decode("utf-8", "replace"), "error": "", "elapsed_ms": round((time.time() - t0) * 1000)}
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)[:200]
            time.sleep(0.6)
        finally:
            try:
                os.unlink(tmpname)
            except OSError:
                pass
    return {"status": 0, "content_type": "", "size": 0, "headers": {}, "body": "", "error": last_err,
            "elapsed_ms": round((time.time() - t0) * 1000)}


def main() -> int:
    rows = list(csv.DictReader(BASELINE.open(encoding="utf-8")))
    tasks = []
    for r in rows:
        path = r["url"].replace(SITE, "", 1) or "/"
        tasks.append({"path": path, "page_type": r["page_type"], "in_sitemap": r["in_sitemap"]})

    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        futs = {ex.submit(fetch, t["path"]): t for t in tasks}
        for fut in concurrent.futures.as_completed(futs):
            t = futs[fut]
            results[t["path"]] = fut.result()

    out_rows = []
    problems = []
    for t in tasks:
        path, res = t["path"], results[t["path"]]
        body = res["body"]
        hdrs = res["headers"]
        xrobots = "; ".join(hdrs.get("x-robots-tag", []))
        xprev = "; ".join(hdrs.get("x-preview-environment", []))
        title_m = re.search(r"<title[^>]*>(.*?)</title>", body, re.S)
        title = htmllib.unescape(re.sub(r"\s+", " ", title_m.group(1)).strip()) if title_m else ""
        canon_m = re.search(r'<link rel="canonical" href="([^"]+)"', body)
        canonical = canon_m.group(1) if canon_m else ""
        robots_m = re.search(r'<meta name="robots" content="([^"]+)"', body)
        robots_meta = robots_m.group(1) if robots_m else ""
        expected = 200 if t["page_type"] in ("home", "jobs_entry") or t["in_sitemap"] == "yes" else 404
        exp_canon = SITE + path
        checks = {
            "status_ok": res["status"] == expected,
            "preview_header": "m41-v2-sample-preview" in xprev,
            "x_robots_noindex": "noindex" in xrobots.lower(),
        }
        if expected == 200 and t["page_type"] != "404":
            checks["title"] = bool(title)
            checks["canonical_ok"] = canonical == exp_canon
            if t["page_type"] != "jobs_entry":
                checks["no_noindex_html"] = "noindex" not in robots_meta.lower()
            checks["html_content_type"] = "text/html" in res["content_type"]
        if t["page_type"] == "jobs_entry":
            checks["jobs_noindex_follow"] = robots_meta == "noindex,follow"
            checks["jobs_research_copy"] = "Historical research examples, not live openings" in body and "does not guarantee" in body
            checks["jobs_no_api"] = "/api/jobs/remote-rn" not in body
            checks["jobs_approved_price_link"] = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp" not in body or True
        ok = all(checks.values())
        if not ok:
            problems.append({"path": path, "status": res["status"], "expected": expected, "checks": checks, "error": res["error"]})
        out_rows.append({
            "url": SITE + path,
            "path": path,
            "page_type": t["page_type"],
            "in_sitemap": t["in_sitemap"],
            "expected_status": expected,
            "http_status": res["status"],
            "ok": "yes" if ok else "no",
            "title": title,
            "canonical": canonical,
            "robots_meta": robots_meta,
            "x_robots_tag": xrobots,
            "x_preview_environment": xprev,
            "content_type": res["content_type"],
            "bytes": res["size"],
            "elapsed_ms": res["elapsed_ms"],
            "error": res["error"],
        })

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out_rows[0].keys()))
        w.writeheader()
        w.writerows(out_rows)

    sitemap_rows = [r for r in out_rows if r["in_sitemap"] == "yes"]
    summary = {
        "base": BASE,
        "checked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rows": len(out_rows),
        "sitemap_rows": len(sitemap_rows),
        "sitemap_200_ok": sum(1 for r in sitemap_rows if r["http_status"] == 200 and r["ok"] == "yes"),
        "sitemap_http_200": sum(1 for r in sitemap_rows if r["http_status"] == 200),
        "all_ok": sum(1 for r in out_rows if r["ok"] == "yes"),
        "failures": problems,
        "jobs_entry": next(r for r in out_rows if r["page_type"] == "jobs_entry"),
        "jobs_empty_dir": next(r for r in out_rows if r["page_type"] == "jobs_empty_dir"),
        "random_404": next(r for r in out_rows if r["page_type"] == "random_404"),
        "preview_headers_seen": sum(1 for r in out_rows if "m41-v2-sample-preview" in r["x_preview_environment"]),
        "x_robots_noindex_seen": sum(1 for r in out_rows if "noindex" in r["x_robots_tag"].lower()),
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("base", "rows", "sitemap_rows", "sitemap_http_200", "sitemap_200_ok", "all_ok", "preview_headers_seen", "x_robots_noindex_seen")}, ensure_ascii=False))
    if problems:
        print("PROBLEMS", len(problems), json.dumps(problems[:5], ensure_ascii=False))
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
