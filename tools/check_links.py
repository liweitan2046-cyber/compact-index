#!/usr/bin/env python3
"""Pure-Python internal/external link and asset checker for site/dist.

Scans href, src, data-href and form action attributes in every HTML page plus
sitemap.xml URLs. Checks:
  - internal page links resolve to built HTML files
  - static assets exist
  - fragment anchors exist in the target HTML
  - external links are https and limited to official commission/license hosts

Exit code 0 only when dead internal links, missing assets, invalid anchors and
disallowed external links are all zero.
"""

from __future__ import annotations

import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "site" / "dist"
SITE_URL = "https://compactindex.org"
OWN_HOST = "compactindex.org"

OFFICIAL_HOSTS = {
    "nursecompact.com": "NLC",
    "psypact.gov": "PSYPACT",
    "counselingcompact.gov": "Counseling Compact",
    "swcompact.org": "Social Work Compact",
    "ptcompact.org": "PT Compact",
    "imlcc.com": "IMLC",
    "rn.ca.gov": "CA BRN",
    "bbs.ca.gov": "CA BBS",
    "psychology.ca.gov": "CA Psychology",
    "ptbc.ca.gov": "CA PTBC",
    "mbc.ca.gov": "CA MBC",
    "op.nysed.gov": "NYSED",
    "floridasmentalhealthprofessions.gov": "FL Mental Health",
    "floridasphysicaltherapy.gov": "FL PT",
    "idfpr.illinois.gov": "IL IDFPR",
    "mass.gov": "MA Mass.gov",
}
CHECKOUT_ENV_VARS = (
    "COMPACT_CHECKOUT_PLAYBOOK_URL",
    "COMPACT_CHECKOUT_ALERTS_URL",
    "COMPACT_B2B_INQUIRY_URL",
)


def _checkout_hosts() -> set[str]:
    hosts: set[str] = set()
    for var in CHECKOUT_ENV_VARS:
        value = os.environ.get(var, "").strip()
        if not value:
            continue
        parsed = urlparse(value)
        if parsed.scheme.lower() == "https" and parsed.hostname:
            host = parsed.hostname.lower()
            if host.startswith("www."):
                host = host[4:]
            hosts.add(host)
    return hosts


ALLOWED_EXTERNAL_HOSTS = set(OFFICIAL_HOSTS) | {"creativecommons.org"}
FORBIDDEN_HOST_FRAGMENTS = (
    "imlcc.org", "wikipedia.org", "reddit.com", "facebook.com", "twitter.com",
    "x.com", "linkedin.com", "youtube.com", "instagram.com", "tiktok.com",
    "medium.com", "indeed.com", "glassdoor.com", "blogspot.com", "wordpress.com",
)


class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.links: list[dict[str, str]] = []
        self.base_href: str | None = None

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs = {k.lower(): (v if v is not None else "") for k, v in attrs_list}
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        if tag == "a" and attrs.get("name"):
            self.ids.add(attrs["name"])
        if tag == "base" and attrs.get("href"):
            self.base_href = attrs["href"]
        for attr in ("href", "src", "data-href", "action"):
            val = attrs.get(attr)
            if val is not None and val.strip() != "":
                self.links.append({"tag": tag, "attr": attr, "value": val.strip()})

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


def parse_html(path: Path) -> LinkParser:
    parser = LinkParser()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    return parser


def resolve_internal(path_part: str) -> str | None:
    """Map a root-relative URL path to a file relative to dist, or None."""
    path = path_part or "/"
    if not path.startswith("/"):
        return None
    cleaned = path.lstrip("/")
    if cleaned == "":
        return "index.html"
    if path.endswith("/"):
        return cleaned + "index.html"
    return cleaned


def main() -> int:
    if not (DIST / "index.html").exists():
        print("ERROR: site/dist is missing. Run python site/build.py first.", file=sys.stderr)
        return 2
    checkout_hosts = _checkout_hosts()
    for host in checkout_hosts:
        OFFICIAL_HOSTS.setdefault(host, "Checkout")
    ALLOWED_EXTERNAL_HOSTS.update(checkout_hosts)
    html_files = sorted(DIST.rglob("*.html"))
    rels = [str(p.relative_to(DIST)).replace("\\", "/") for p in html_files]
    parsed: dict[str, LinkParser] = {}
    for p in html_files:
        parsed[str(p.relative_to(DIST)).replace("\\", "/")] = parse_html(p)

    dead_internal: list[str] = []
    missing_assets: list[str] = []
    invalid_anchors: list[str] = []
    bad_external: list[str] = []
    internal_count = 0
    asset_count = 0
    anchor_count = 0
    external_count = 0
    external_urls: Counter[str] = Counter()
    external_by_host: Counter[str] = Counter()
    external_pages: dict[str, set[str]] = {}
    internal_unique: set[str] = set()

    for rel, parser in parsed.items():
        if parser.base_href:
            dead_internal.append(f"{rel}: unexpected <base href={parser.base_href}>")
        for link in parser.links:
            raw = link["value"]
            tag, attr = link["tag"], link["attr"]
            parsed_url = urlparse(raw)
            # Pure fragment
            if raw.startswith("#"):
                anchor_count += 1
                frag = parsed_url.fragment
                if frag and frag not in parser.ids:
                    invalid_anchors.append(f"{rel}: #{frag} missing on same page")
                continue
            scheme = parsed_url.scheme.lower()
            host = (parsed_url.hostname or "").lower()
            if host.startswith("www."):
                host = host[4:]
            if scheme in ("mailto", "tel", "data", "javascript"):
                continue
            if scheme in ("http", "https"):
                if scheme != "https":
                    bad_external.append(f"{rel}: non-https URL {raw}")
                    external_count += 1
                    continue
                if host == OWN_HOST:
                    # Absolute self URL (canonical, sitemap-like) -> internal file + anchor
                    internal_count += 1
                    internal_unique.add(raw)
                    target_rel = resolve_internal(parsed_url.path)
                    if target_rel is None or not (DIST / target_rel).is_file():
                        dead_internal.append(f"{rel}: own URL does not resolve: {raw}")
                        continue
                    if parsed_url.fragment:
                        anchor_count += 1
                        if parsed_url.fragment not in parsed.get(target_rel, LinkParser()).ids:
                            invalid_anchors.append(f"{rel}: {raw} anchor missing in {target_rel}")
                    continue
                external_count += 1
                external_urls[raw] += 1
                external_by_host[host] += 1
                external_pages.setdefault(host, set()).add(rel)
                if host not in ALLOWED_EXTERNAL_HOSTS:
                    bad_external.append(f"{rel}: disallowed external host {host!r} ({raw})")
                if any(host == f or host.endswith("." + f) for f in FORBIDDEN_HOST_FRAGMENTS):
                    bad_external.append(f"{rel}: forbidden external domain {host!r} ({raw})")
                continue
            if scheme:
                bad_external.append(f"{rel}: unsupported URL scheme {scheme!r} ({raw})")
                continue
            # Relative / root-relative internal links
            if not raw.startswith("/"):
                # All internal links in this static build are root-relative; flag relative links for consistency.
                dead_internal.append(f"{rel}: non-root-relative internal link {raw!r}")
                continue
            path = parsed_url.path
            target_rel = resolve_internal(path)
            if target_rel is None:
                dead_internal.append(f"{rel}: cannot resolve {raw!r}")
                continue
            target_path = DIST / target_rel
            is_asset = path.startswith("/assets/") or bool(re.search(r"\.[a-zA-Z0-9]{1,6}$", path))
            if is_asset:
                asset_count += 1
                if not target_path.is_file():
                    missing_assets.append(f"{rel}: missing asset {raw} (expected {target_rel})")
                continue
            internal_count += 1
            internal_unique.add(raw)
            if not target_path.is_file():
                dead_internal.append(f"{rel}: dead link {raw} (expected {target_rel})")
                continue
            if parsed_url.fragment:
                anchor_count += 1
                target_parser = parsed.get(target_rel)
                if target_parser is None or parsed_url.fragment not in target_parser.ids:
                    invalid_anchors.append(f"{rel}: {raw} anchor #{parsed_url.fragment} missing in {target_rel}")

    # Sitemap URLs
    sitemap_checked = 0
    sitemap_errors: list[str] = []
    sm_path = DIST / "sitemap.xml"
    if sm_path.exists():
        root = ET.parse(sm_path).getroot()
        for el in root.iter():
            if el.tag.endswith("loc") and el.text:
                sitemap_checked += 1
                u = urlparse(el.text.strip())
                if u.scheme != "https" or (u.hostname or "").lower() != OWN_HOST:
                    sitemap_errors.append(f"sitemap non-own URL: {el.text}")
                    continue
                target_rel = resolve_internal(u.path)
                if target_rel is None or not (DIST / target_rel).is_file() or not target_rel.endswith(".html"):
                    sitemap_errors.append(f"sitemap URL has no local HTML file: {el.text}")
                if "?" in el.text:
                    sitemap_errors.append(f"sitemap URL has query string: {el.text}")
    else:
        sitemap_errors.append("sitemap.xml missing")

    print("Compact Index link and asset audit")
    print(f"HTML pages scanned: {len(rels)}")
    print(f"Internal links checked: {internal_count} (unique targets: {len(internal_unique)})")
    print(f"Static asset references checked: {asset_count}")
    print(f"Fragment anchors checked: {anchor_count}")
    print(f"Sitemap URLs checked: {sitemap_checked}")
    print(f"External links checked: {external_count} (unique URLs: {len(external_urls)})")
    for host in sorted(external_by_host):
        label = OFFICIAL_HOSTS.get(host, "CC license")
        print(f"  external host {host:<24} links={external_by_host[host]:>3} pages={len(external_pages.get(host, set())):>3} [{label}]")
    print("")
    print(f"Dead internal links: {len(dead_internal)}")
    print(f"Missing static assets: {len(missing_assets)}")
    print(f"Invalid anchors: {len(invalid_anchors)}")
    print(f"Disallowed or non-https external links: {len(bad_external)}")
    print(f"Sitemap errors: {len(sitemap_errors)}")
    for label, items in (
        ("DEAD INTERNAL", dead_internal),
        ("MISSING ASSET", missing_assets),
        ("INVALID ANCHOR", invalid_anchors),
        ("BAD EXTERNAL", bad_external),
        ("SITEMAP", sitemap_errors),
    ):
        for item in items[:20]:
            print(f"  [{label}] {item}", file=sys.stderr)
    ok = not (dead_internal or missing_assets or invalid_anchors or bad_external or sitemap_errors)
    print("RESULT: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
