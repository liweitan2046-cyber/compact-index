#!/usr/bin/env python3
"""Submit sitemap URLs to IndexNow after deploy. Non-blocking by design:
callers use `|| true`; a failed ping must never fail a good deploy.

URL source order:
1. local site/dist/sitemap.xml (or an optional second CLI argument path)
2. remote https://compactindex.com/sitemap.xml, only when the local file is absent

Incremental mode:
    python tools/indexnow.py --since-ref <git-ref>
only submits URLs whose pages (or shared site source inputs) changed between
<git-ref> and HEAD. If the ref is empty/invalid or changes touch site source
files that affect every page, it falls back to the full sitemap. Use `--all`
to force a full submission.

Usage:
    python tools/indexnow.py [limit] [local_sitemap_path] [--since-ref REF | --all] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

HOST = "compactindex.com"
KEY = "488156f249584bc58f30da2368bcb2d9"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LOCAL_SITEMAP = ROOT / "site" / "dist" / "sitemap.xml"
REMOTE_SITEMAP_URL = f"https://{HOST}/sitemap.xml"
ZERO_SHA = "0" * 40


def sitemap_source(local_path: Path | str = DEFAULT_LOCAL_SITEMAP) -> tuple[str, str]:
    """Return (source, location) without network access: local file wins."""
    path = Path(local_path)
    if path.is_file():
        return "local", str(path)
    return "remote", REMOTE_SITEMAP_URL


def parse_sitemap_urls(xml_text: str, limit: int) -> list[str]:
    return re.findall(r"<loc>([^<]+)</loc>", xml_text)[:limit]


def load_urls(limit: int, local_path: Path | str = DEFAULT_LOCAL_SITEMAP) -> tuple[list[str], str]:
    source, location = sitemap_source(local_path)
    if source == "local":
        xml = Path(location).read_text(encoding="utf-8", errors="replace")
    else:
        req = urllib.request.Request(location, headers={"User-Agent": "Mozilla/5.0"})
        xml = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    return parse_sitemap_urls(xml, limit), source


def changed_files_since(ref: str, cwd: Path | str = ROOT) -> list[str] | None:
    """Return repo-relative paths changed between ref and HEAD, or None on failure."""
    ref = (ref or "").strip()
    if not ref or set(ref) == {"0"}:
        return None
    try:
        proc = subprocess.run(
            ["git", "diff", "--name-only", ref, "HEAD"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return [line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()]


def _url_path(url: str) -> str:
    match = re.match(r"^https?://[^/]+(/.*)?$", url.strip())
    if not match:
        return "/"
    return match.group(1) or "/"


def _dist_html_to_url_path(rel: str) -> str | None:
    if not rel.endswith(".html"):
        return None
    inner = rel[len("site/dist/"):]
    if inner == "index.html":
        return "/"
    if inner.endswith("/index.html"):
        return "/" + inner[: -len("index.html")]
    return "/" + inner[:-5]


# Pages that render data published through the public JSON/CSV exports.
JOBS_REMOTE_RN_PATHS = frozenset({
    "/jobs/remote-rn/",
    "/jobs/remote-rn/utilization-review/",
    "/jobs/remote-rn/case-management/",
    "/jobs/remote-rn/triage/",
})
CHANGES_AFFECTED_PATHS = frozenset({"/", "/changes/", "/dataset/"})
ENDORSEMENT_STATE_PATHS = frozenset({
    "/states/california/",
    "/states/new-york/",
    "/states/florida/",
    "/states/illinois/",
    "/states/massachusetts/",
    "/states/texas/",
})
GUIDE_PATHS = frozenset({
    "/guides/",
    "/guides/california-rn-endorsement/",
    "/guides/new-york-rn-endorsement/",
    "/guides/illinois-rn-license-endorsement/",
    "/guides/massachusetts-rn-license-endorsement/",
    "/guides/texas-lpc-license-requirements/",
    "/guides/social-work-compact-2027-timeline/",
})
ENDORSEMENT_AFFECTED_PATHS = ENDORSEMENT_STATE_PATHS | GUIDE_PATHS | frozenset({"/dataset/", "/pricing/"})
# Files that feed the site build but never change published page content.
NON_CONTENT_PREFIXES = (
    "docs/",
    "marketing/",
    "distribution/",
    "research/",
    ".github/",
    "tools/jobs/tests/",
)
NON_CONTENT_EXACT = frozenset({
    "README.md",
    "requirements-ci.txt",
    "wrangler.toml",
    "tools/run_ci_gates.py",
    "tools/indexnow.py",
})


def changed_url_paths(changed_files: list[str]) -> set[str] | None:
    """Map changed repo files to sitemap URL paths.

    Returns None when every URL should be submitted (shared inputs such as
    site/build.py, site/static/**, data/compact-states.json, data/site.json or
    tools/jobs/edge_render.js changed), otherwise a (possibly empty) set of
    affected URL paths. Pure docs/tests/CI/marketing changes map to an empty set
    so no submission is made. `site/dist/*.html` paths are still accepted for
    compatibility with explicit dist snapshots.
    """
    affected: set[str] = set()
    full = False
    for raw in changed_files:
        rel = raw.replace("\\", "/")
        if rel.startswith("./"):
            rel = rel[2:]
        if not rel:
            continue
        if rel in NON_CONTENT_EXACT or rel.startswith(NON_CONTENT_PREFIXES) or rel.startswith("tools/test_"):
            continue
        if rel.startswith("tools/"):
            if rel == "tools/jobs/edge_render.js":
                affected |= JOBS_REMOTE_RN_PATHS
                continue
            continue
        if rel.startswith("site/dist/"):
            url_path = _dist_html_to_url_path(rel)
            if url_path:
                affected.add(url_path)
            continue
        if rel == "data/changes.json":
            affected |= CHANGES_AFFECTED_PATHS
            continue
        if rel == "data/endorsements.json":
            affected |= ENDORSEMENT_AFFECTED_PATHS
            continue
        if rel.startswith("functions/jobs/remote-rn/"):
            affected |= JOBS_REMOTE_RN_PATHS
            continue
        if rel.startswith("site/") or rel.startswith("data/") or rel.startswith("functions/"):
            # Shared inputs: build.py/static assets/us_map geometry, compact
            # definitions, site config, or unknown data exports can change
            # rendered content site-wide; fall back to the full sitemap.
            full = True
            continue
        # Everything else (unknown docs/config) cannot change rendered pages.
    if full:
        return None
    return affected


def select_incremental_urls(urls: list[str], changed_files: list[str]) -> list[str]:
    affected = changed_url_paths(changed_files)
    if affected is None:
        return list(urls)
    if not affected:
        return []
    return [url for url in urls if _url_path(url) in affected]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Submit sitemap URLs to IndexNow.")
    parser.add_argument("limit", nargs="?", type=int, default=1000)
    parser.add_argument("sitemap", nargs="?", default=None)
    parser.add_argument("--since-ref", dest="since_ref", default=None,
                        help="Only submit URLs changed since this git ref (auto-falls back to full).")
    parser.add_argument("--all", dest="force_all", action="store_true",
                        help="Submit the full sitemap (ignore --since-ref).")
    parser.add_argument("--dry-run", action="store_true", help="Print selected URLs without posting.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    limit = args.limit
    local_path = Path(args.sitemap) if args.sitemap else DEFAULT_LOCAL_SITEMAP
    try:
        urls, source = load_urls(limit, local_path)
    except Exception as exc:  # non-blocking for deploy callers
        print(f"IndexNow: sitemap load failed ({exc})", file=sys.stderr)
        return 1

    mode = "full"
    if args.since_ref and not args.force_all:
        changed = changed_files_since(args.since_ref)
        if changed is None:
            print(f"IndexNow: cannot resolve --since-ref {args.since_ref!r}; submitting full sitemap")
        else:
            affected = changed_url_paths(changed)
            if affected is not None:
                affected_urls = [url for url in urls if _url_path(url) in affected]
                urls = affected_urls if affected else []
                mode = "incremental"

    if not urls:
        print(f"IndexNow: source={source} mode={mode} 0 URLs changed; skipping submission")
        return 0
    if args.dry_run:
        print(f"IndexNow: source={source} mode={mode} dry-run {len(urls)} URLs")
        for url in urls:
            print(url)
        return 0

    payload = {"host": HOST, "key": KEY,
               "keyLocation": f"https://{HOST}/{KEY}.txt", "urlList": urls}
    post = urllib.request.Request(
        "https://api.indexnow.org/indexnow",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(post, timeout=60) as resp:
            print(f"IndexNow: source={source} mode={mode} {len(urls)} URLs -> HTTP {resp.status}")
            return 0 if resp.status in (200, 202) else 1
    except urllib.error.HTTPError as e:
        print(f"IndexNow: source={source} mode={mode} {len(urls)} URLs -> HTTP {e.code} {e.read()[:200]!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
