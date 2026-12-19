#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the isolated M5.2 preview directory (branch v2-m52-live-preview).

Preview-only additions (never part of a production/main build):
  - jobs mode live, so /jobs/remote-rn/ calls the same-origin Pages Function
    /api/jobs/remote-rn; no static job data is embedded or shipped.
  - global preview isolation headers: X-Robots-Tag: noindex, nofollow and
    X-Preview-Environment: m52-v2-m52-live-preview on /*.
  - meta robots noindex, nofollow added to every HTML page except
    /jobs/remote-rn/, which keeps its own `noindex,follow` meta contract.
  - preview robots.txt Disallow: /.
  - no snapshot, KV values, store, evidence, logs, or credentials in dist.

The deployed functions directory (functions/) is bundled separately by
wrangler pages deploy. Output directory: .tmp/m52/preview-dist.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / ".tmp" / "m52" / "preview-dist"
MANIFEST = ROOT / ".tmp" / "m52" / "preview-build.json"
BRANCH = "v2-m52-live-preview"
APPROVED_URL = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(OUT))
    ap.add_argument("--manifest", default=str(MANIFEST))
    args = ap.parse_args(argv)
    out = Path(args.out_dir)
    if out.exists():
        shutil.rmtree(out)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("COMPACT_")}
    env.update({
        "COMPACT_JOBS_MODE": "live",
        "COMPACT_DIST_DIR": str(out),
        "COMPACT_CHECKOUT_PLAYBOOK_URL": APPROVED_URL,
    })
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "site" / "build.py")],
                          cwd=str(ROOT), env=env, capture_output=True, text=True,
                          encoding="utf-8", timeout=300)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout[-4000:] + "\n" + proc.stderr[-4000:])
        print(f"preview build failed rc={proc.returncode}", file=sys.stderr)
        return proc.returncode or 1

    # 1. global preview isolation headers
    headers_path = out / "_headers"
    headers = headers_path.read_text(encoding="utf-8")
    if not headers.startswith("/*\n"):
        raise SystemExit("unexpected _headers layout")
    first, sep, rest = headers.partition("\n\n")
    if "X-Robots-Tag: noindex" in first:
        raise SystemExit("source _headers already has global noindex")
    first = first.replace(
        "/*\n  X-Content-Type-Options: nosniff\n",
        "/*\n"
        "  X-Robots-Tag: noindex, nofollow\n"
        f"  X-Preview-Environment: m52-{BRANCH}\n"
        "  X-Preview-Isolation: noindex,nofollow,preview-only\n"
        "  X-Content-Type-Options: nosniff\n",
        1,
    )
    if "X-Preview-Environment" not in first:
        raise SystemExit("failed to inject preview headers")
    headers_path.write_text(first + sep + rest, encoding="utf-8", newline="\n")

    # 2. meta robots for every HTML except /jobs/remote-rn/
    html_files = sorted(out.rglob("*.html"))
    patched = 0
    jobs_rel = Path("jobs") / "remote-rn" / "index.html"
    robots_meta = '<meta name="robots" content="noindex, nofollow">'
    for f in html_files:
        rel = f.relative_to(out)
        if rel == jobs_rel:
            continue
        text = f.read_text(encoding="utf-8")
        if re.search(r'<meta\s+name="robots"\s+content="[^"]*"[^>]*>', text, flags=re.I):
            text = re.sub(r'<meta\s+name="robots"\s+content="[^"]*"[^>]*>', robots_meta, text, count=1, flags=re.I)
        else:
            if "</head>" not in text:
                raise SystemExit(f"missing </head> in {rel}")
            text = text.replace("</head>", "  " + robots_meta + "\n</head>", 1)
        f.write_text(text, encoding="utf-8", newline="\n")
        patched += 1

    # 3b. the build itself now writes _routes.json from the shared contract
    # (tools/production_commerce_gate.routes_config); verify, never rewrite.
    functions_dir = ROOT / "functions"
    middleware = [p for p in functions_dir.rglob("_middleware.*")] if functions_dir.is_dir() else []
    if middleware:
        raise SystemExit("global middleware is forbidden for M5.2 preview")
    api_function = functions_dir / "api" / "jobs" / "remote-rn.js"
    if not api_function.is_file():
        raise SystemExit("functions/api/jobs/remote-rn.js missing")
    sys.path.insert(0, str(ROOT / "tools"))
    from production_commerce_gate import routes_config  # noqa: E402
    routes_path = out / "_routes.json"
    if not routes_path.is_file():
        raise SystemExit("build output missing _routes.json")
    routes = json.loads(routes_path.read_text(encoding="utf-8"))
    if routes != routes_config("live"):
        raise SystemExit(f"live _routes.json diverged from shared contract: {routes!r}")

    # 3. preview robots.txt
    (out / "robots.txt").write_text(
        "# M5.2 isolated preview environment (v2-m52-live-preview). Not production.\n"
        "# Preview must not be indexed. Production robots.txt is unchanged.\n"
        "User-agent: *\nDisallow: /\n",
        encoding="utf-8", newline="\n",
    )

    jobs_page = out / jobs_rel
    if not jobs_page.is_file():
        raise SystemExit("jobs/remote-rn/index.html missing from live build")
    jobs_html = jobs_page.read_text(encoding="utf-8")
    if '<meta name="robots" content="noindex,follow">' not in jobs_html:
        raise SystemExit("jobs page lost noindex,follow meta")
    if 'data-jobs-api="/api/jobs/remote-rn"' not in jobs_html:
        raise SystemExit("jobs page missing live API container")
    if "data-jobs-data" in jobs_html:
        raise SystemExit("live jobs page must not embed static job data")
    sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
    sitemap_urls = len(re.findall(r"<loc>", sitemap))
    if sitemap_urls != 374 or "/jobs/" in sitemap:
        raise SystemExit(f"sitemap boundary broken: urls={sitemap_urls}")
    feed = out / "changes" / "feed.xml"
    feed_entries = len(re.findall(r"<entry>", feed.read_text(encoding="utf-8"))) if feed.is_file() else 0
    home = (out / "index.html").read_text(encoding="utf-8")
    if 'data-jobs-mode="live"' not in home:
        raise SystemExit("home page missing live jobs block")
    if APPROVED_URL not in home or APPROVED_URL not in (out / "pricing" / "index.html").read_text(encoding="utf-8"):
        raise SystemExit("approved $39 checkout URL missing")

    # forbidden internal artifacts must never be in the preview dist
    forbidden_names = {"jobs.json", "revocations.json", "reviews.jsonl", "run.lock",
                       "remote-rn.active", "remote-rn.json", "remote-rn.previous"}
    slipped = [str(p.relative_to(out)) for p in out.rglob("*") if p.is_file() and p.name in forbidden_names]
    if slipped:
        raise SystemExit(f"forbidden internal artifact in preview dist: {slipped}")

    files = {p.relative_to(out).as_posix(): sha256_file(p) for p in sorted(out.rglob("*")) if p.is_file()}
    manifest = {
        "environment": "cloudflare-pages-preview",
        "branch": BRANCH,
        "built_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "jobs_mode": "live",
        "html_files": len(html_files),
        "meta_robots_patched": patched,
        "jobs_page_meta_robots": "noindex,follow",
        "global_header_rule": {
            "path": "/*",
            "X-Robots-Tag": "noindex, nofollow",
            "X-Preview-Environment": f"m52-{BRANCH}",
            "X-Preview-Isolation": "noindex,nofollow,preview-only",
        },
        "robots_txt": "User-agent: * / Disallow: /",
        "sitemap_urls": sitemap_urls,
        "sitemap_contains_jobs": "/jobs/" in sitemap,
        "atom_entries": feed_entries,
        "files_count": len(files),
        "files_sha256": files,
        "preview_manifest_sha256": hashlib.sha256(
            json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest(),
    }
    mp = Path(args.manifest)
    mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: manifest[k] for k in (
        "branch", "jobs_mode", "html_files", "meta_robots_patched", "sitemap_urls",
        "atom_entries", "files_count", "preview_manifest_sha256")}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
