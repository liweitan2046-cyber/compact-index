#!/usr/bin/env python3
"""Submit sitemap URLs to IndexNow after deploy. Non-blocking by design:
callers use `|| true`; a failed ping must never fail a good deploy.

URL source order:
1. local site/dist/sitemap.xml (or an optional second CLI argument path)
2. remote https://compactindex.com/sitemap.xml, only when the local file is absent

Usage:
    python tools/indexnow.py [limit] [local_sitemap_path]
"""
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

HOST = "compactindex.com"
KEY = "488156f249584bc58f30da2368bcb2d9"
DEFAULT_LOCAL_SITEMAP = Path(__file__).resolve().parent.parent / "site" / "dist" / "sitemap.xml"
REMOTE_SITEMAP_URL = f"https://{HOST}/sitemap.xml"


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


def main() -> int:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    local_path = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_LOCAL_SITEMAP
    try:
        urls, source = load_urls(limit, local_path)
    except Exception as exc:  # non-blocking for deploy callers
        print(f"IndexNow: sitemap load failed ({exc})", file=sys.stderr)
        return 1
    payload = {"host": HOST, "key": KEY,
               "keyLocation": f"https://{HOST}/{KEY}.txt", "urlList": urls}
    post = urllib.request.Request(
        "https://api.indexnow.org/indexnow",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(post, timeout=60) as resp:
            print(f"IndexNow: source={source} {len(urls)} URLs -> HTTP {resp.status}")
            return 0 if resp.status in (200, 202) else 1
    except urllib.error.HTTPError as e:
        print(f"IndexNow: source={source} {len(urls)} URLs -> HTTP {e.code} {e.read()[:200]!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
