#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Create the isolated M4.1 Cloudflare Pages preview directory from the sample build.

Preview-only differences vs the sample release candidate:
  - _headers: add `X-Robots-Tag: noindex, nofollow` to the global `/*` rule
  - robots.txt: Disallow: / (preview environment must not be indexed)
HTML, assets and sitemap are byte-identical to the sample build so the preview
validates the actual candidate output. Preview files are NEVER put in the
candidate ZIPs and are not part of the production build.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / ".tmp" / "m41-release" / "sample"
OUT = ROOT / ".tmp" / "m41-preview" / "site"
MANIFEST = ROOT / ".tmp" / "m41-evidence" / "preview-build.json"
BRANCH = "v2-sample-preview"


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(SRC, OUT)
    headers = (OUT / "_headers").read_text(encoding="utf-8")
    if not headers.startswith("/*\n"):
        raise SystemExit("unexpected _headers layout")
    if "X-Robots-Tag: noindex" in headers.split("\n\n")[0]:
        raise SystemExit("global noindex already present in source headers")
    headers = headers.replace(
        "/*\n  X-Content-Type-Options: nosniff\n",
        "/*\n  X-Robots-Tag: noindex, nofollow\n  X-Preview-Environment: m41-v2-sample-preview\n  X-Content-Type-Options: nosniff\n",
        1,
    )
    (OUT / "_headers").write_text(headers, encoding="utf-8", newline="\n")
    (OUT / "robots.txt").write_text(
        "# M4.1 isolated preview environment (v2-sample-preview). Not production.\n"
        "# Preview must not be indexed; production robots.txt is unchanged.\n"
        "User-agent: *\n"
        "Disallow: /\n",
        encoding="utf-8", newline="\n",
    )
    preview_files = {}
    src_files = {}
    changed = []
    for f in sorted(OUT.rglob("*")):
        if f.is_file():
            rel = f.relative_to(OUT).as_posix()
            preview_files[rel] = sha256(f)
            s = SRC / rel
            sf = sha256(s) if s.exists() else None
            src_files[rel] = sf
            if sf != preview_files[rel]:
                changed.append(rel)
    # sanity: only _headers and robots.txt differ; sitemap has no /jobs/
    if sorted(changed) != ["_headers", "robots.txt"]:
        raise SystemExit(f"unexpected preview diffs: {changed}")
    if "X-Robots-Tag: noindex, nofollow" not in headers.split("\n\n")[0]:
        raise SystemExit("global preview noindex header missing")
    if not (OUT / "index.html").is_file() or not (OUT / "jobs" / "remote-rn" / "index.html").is_file():
        raise SystemExit("preview HTML missing")
    manifest = {
        "environment": "cloudflare-pages-preview",
        "suggested_branch": BRANCH,
        "built_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_dist": ".tmp/m41-release/sample",
        "html_files": len(list(OUT.rglob("*.html"))),
        "sitemap_urls": (OUT / "sitemap.xml").read_text(encoding="utf-8").count("<loc>"),
        "preview_only_changes": changed,
        "global_header_rule": "/* -> X-Robots-Tag: noindex, nofollow; X-Preview-Environment: m41-v2-sample-preview",
        "preview_robots_txt": "User-agent: * / Disallow: /",
        "sitemap_contains_jobs": "/jobs/" in (OUT / "sitemap.xml").read_text(encoding="utf-8"),
        "files_count": len(preview_files),
        "files_sha256": preview_files,
        "preview_manifest_sha256": hashlib.sha256(json.dumps(preview_files, sort_keys=True).encode()).hexdigest(),
    }
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: manifest[k] for k in ("environment", "suggested_branch", "html_files", "sitemap_urls", "preview_only_changes", "files_count", "preview_manifest_sha256")}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
