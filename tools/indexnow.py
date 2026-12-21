#!/usr/bin/env python3
"""Submit sitemap URLs to IndexNow after deploy. Non-blocking by design:
callers use `|| true`; a failed ping must never fail a good deploy."""
import json, re, sys, urllib.request, urllib.error

HOST = "compactindex.com"
KEY = "488156f249584bc58f30da2368bcb2d9"

def main() -> int:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    req = urllib.request.Request(f"https://{HOST}/sitemap.xml",
                                 headers={"User-Agent": "Mozilla/5.0"})
    xml = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    urls = re.findall(r"<loc>([^<]+)</loc>", xml)[:limit]
    payload = {"host": HOST, "key": KEY,
               "keyLocation": f"https://{HOST}/{KEY}.txt", "urlList": urls}
    post = urllib.request.Request(
        "https://api.indexnow.org/indexnow",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(post, timeout=60) as resp:
            print(f"IndexNow: {len(urls)} URLs -> HTTP {resp.status}")
            return 0 if resp.status in (200, 202) else 1
    except urllib.error.HTTPError as e:
        print(f"IndexNow: HTTP {e.code} {e.read()[:200]!r}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
