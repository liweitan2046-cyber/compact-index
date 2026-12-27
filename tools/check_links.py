#!/usr/bin/env python3
"""Pure-Python internal/external link and asset checker for site/dist.

Scans href, src, data-href and form action attributes in every HTML page plus
sitemap.xml URLs. Checks:
  - internal page links resolve to built HTML files
  - static assets exist
  - fragment anchors exist in the target HTML
  - external links are https and limited to official commission/license hosts
    plus valid https hosts configured for checkout, entity/archive links or DOI

Configured hosts are read from environment variables and data/site.json:
  - checkout: COMPACT_CHECKOUT_PLAYBOOK_URL, COMPACT_CHECKOUT_ALERTS_URL,
    COMPACT_B2B_INQUIRY_URL; monetization paid_products[].checkout_url and
    b2b_data.inquiry_url in data/site.json
  - entity/DOI: COMPACT_SAME_AS_URLS (comma-separated), COMPACT_DATASET_DOI_URL;
    entity_links.same_as and entity_links.doi in data/site.json

Only absolute https:// URLs with a hostname containing "." and no embedded
credentials are accepted; impostor/forbidden domains are always rejected.
Every audit call computes its own allowed-host set without mutating module
constants, so tests can call run_audit() repeatedly in one process.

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
SITE_JSON = ROOT / "data" / "site.json"
SITE_URL = "https://compactindex.com"
OWN_HOST = "compactindex.com"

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
    "bhec.texas.gov": "TX BHEC",
}
CHECKOUT_ENV_VARS = (
    "COMPACT_CHECKOUT_PLAYBOOK_URL",
    "COMPACT_CHECKOUT_ALERTS_URL",
    "COMPACT_B2B_INQUIRY_URL",
)
SAME_AS_ENV = "COMPACT_SAME_AS_URLS"
DOI_ENV = "COMPACT_DATASET_DOI_URL"

# Baseline module constants; run_audit() never mutates these.
# youtube-nocookie.com: own-channel embeds; only the exact own-channel URL below is allowed on youtube.com.
OWN_YOUTUBE_CHANNEL_URL = "https://www.youtube.com/@CompactIndex"
ALLOWED_EXTERNAL_HOSTS = set(OFFICIAL_HOSTS) | {"creativecommons.org", "twelve.tools", "findly.tools", "youtube-nocookie.com"}
FORBIDDEN_HOST_FRAGMENTS = (
    "imlcc.org", "wikipedia.org", "reddit.com", "facebook.com", "twitter.com",
    "x.com", "linkedin.com", "youtube.com", "instagram.com", "tiktok.com",
    "medium.com", "indeed.com", "glassdoor.com", "blogspot.com", "wordpress.com",
)
# Reader-facing pages must not link to raw collection endpoints/scripts.
MACHINE_ENDPOINT_FRAGMENTS = ("/wp-content/themes/", "map.php?map.js")


def normalize_host(host: str) -> str:
    host = (host or "").strip().lower()
    return host[4:] if host.startswith("www.") else host


def _is_forbidden_host(host: str) -> bool:
    return any(host == frag or host.endswith("." + frag) for frag in FORBIDDEN_HOST_FRAGMENTS)


def valid_configured_host(value: object) -> str | None:
    """Return normalized host for a valid configured https URL, else None."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw or any(ch.isspace() for ch in raw):
        return None
    try:
        parsed = urlparse(raw)
        _ = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        return None
    if parsed.username or parsed.password:
        return None
    host = normalize_host(parsed.hostname or "")
    if "." not in host or host.startswith(".") or host.endswith("."):
        return None
    if _is_forbidden_host(host) and raw != "https://www.youtube.com/@CompactIndex":
        return None
    return host


def classify_same_as_host(host: str) -> str:
    if host == "doi.org":
        return "DOI"
    if host == "github.com":
        return "Archive"
    return "Entity"


def configured_host_sources(site_json: Path | None = None) -> dict[str, str]:
    """Map configured external host -> source label (Checkout/Entity/Archive/DOI)."""
    sources: dict[str, str] = {}

    def add(value: object, label: str) -> None:
        host = valid_configured_host(value)
        if host and host not in sources:
            sources[host] = label

    def add_same_as(value: object) -> None:
        host = valid_configured_host(value)
        if host and host not in sources:
            sources[host] = classify_same_as_host(host)

    config_path = site_json or SITE_JSON
    try:
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    if isinstance(cfg, dict):
        monetization = cfg.get("monetization") if isinstance(cfg.get("monetization"), dict) else {}
        products = monetization.get("paid_products")
        if isinstance(products, list):
            for product in products:
                if isinstance(product, dict):
                    add(product.get("checkout_url"), "Checkout")
        b2b = monetization.get("b2b_data")
        if isinstance(b2b, dict):
            add(b2b.get("inquiry_url"), "Checkout")
        entity = cfg.get("entity_links") if isinstance(cfg.get("entity_links"), dict) else {}
        same_as = entity.get("same_as")
        if isinstance(same_as, list):
            for url in same_as:
                add_same_as(url)
        add(entity.get("doi"), "DOI")

    for var in CHECKOUT_ENV_VARS:
        add(os.environ.get(var, ""), "Checkout")
    env_same_as = os.environ.get(SAME_AS_ENV, "")
    for item in env_same_as.split(","):
        add_same_as(item)
    add(os.environ.get(DOI_ENV, ""), "DOI")
    return sources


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


def run_audit(dist: Path | None = None, *, emit: bool = True) -> tuple[int, dict[str, Any]]:
    dist_path = Path(dist) if dist is not None else DIST
    if not (dist_path / "index.html").exists():
        if emit:
            print("ERROR: site/dist is missing. Run python site/build.py first.", file=sys.stderr)
        return 2, {"ok": False, "error": "missing_dist", "bad_external": []}

    configured = configured_host_sources()
    allowed_hosts = set(ALLOWED_EXTERNAL_HOSTS) | set(configured)
    host_labels = {**configured, **OFFICIAL_HOSTS}

    html_files = sorted(dist_path.rglob("*.html"))
    rels = [str(p.relative_to(dist_path)).replace("\\", "/") for p in html_files]
    parsed: dict[str, LinkParser] = {}
    for p in html_files:
        parsed[str(p.relative_to(dist_path)).replace("\\", "/")] = parse_html(p)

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
            host = normalize_host(parsed_url.hostname or "")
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
                    if target_rel is None or not (dist_path / target_rel).is_file():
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
                if any(frag in raw.lower() for frag in MACHINE_ENDPOINT_FRAGMENTS):
                    bad_external.append(f"{rel}: machine collection endpoint {raw}")
                if raw != OWN_YOUTUBE_CHANNEL_URL:
                    if host not in allowed_hosts:
                        bad_external.append(f"{rel}: disallowed external host {host!r} ({raw})")
                    if _is_forbidden_host(host):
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
            target_path = dist_path / target_rel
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
    sm_path = dist_path / "sitemap.xml"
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
                if target_rel is None or not (dist_path / target_rel).is_file() or not target_rel.endswith(".html"):
                    sitemap_errors.append(f"sitemap URL has no local HTML file: {el.text}")
                if "?" in el.text:
                    sitemap_errors.append(f"sitemap URL has query string: {el.text}")
    else:
        sitemap_errors.append("sitemap.xml missing")

    ok = not (dead_internal or missing_assets or invalid_anchors or bad_external or sitemap_errors)
    report: dict[str, Any] = {
        "ok": ok,
        "html_pages": len(rels),
        "internal_links": internal_count,
        "internal_unique_targets": len(internal_unique),
        "assets_checked": asset_count,
        "fragment_anchors": anchor_count,
        "sitemap_urls": sitemap_checked,
        "external_links": external_count,
        "external_unique_urls": len(external_urls),
        "dead_internal": dead_internal,
        "missing_assets": missing_assets,
        "invalid_anchors": invalid_anchors,
        "bad_external": bad_external,
        "sitemap_errors": sitemap_errors,
        "external_by_host": dict(external_by_host),
        "external_pages": {h: len(p) for h, p in external_pages.items()},
        "configured_hosts": configured,
        "host_labels": {h: host_labels.get(h, "CC license") for h in sorted(external_by_host)},
    }

    if emit:
        print("Compact Index link and asset audit")
        print(f"HTML pages scanned: {len(rels)}")
        print(f"Internal links checked: {internal_count} (unique targets: {len(internal_unique)})")
        print(f"Static asset references checked: {asset_count}")
        print(f"Fragment anchors checked: {anchor_count}")
        print(f"Sitemap URLs checked: {sitemap_checked}")
        print(f"External links checked: {external_count} (unique URLs: {len(external_urls)})")
        for host in sorted(external_by_host):
            label = host_labels.get(host, "CC license")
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
        print("RESULT: " + ("PASS" if ok else "FAIL"))

    return (0 if ok else 1), report


def main(dist: Path | None = None) -> int:
    code, _ = run_audit(dist, emit=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
