#!/usr/bin/env python3
"""Hard structural, SEO, content and reverse-validation gates for site/dist.

Pure Python standard library only (unittest + html.parser + xml.etree). Run
after building the site:

    python site/build.py
    python tools/test_gates.py
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "site" / "dist"
DATA_DIR = ROOT / "data"

SITE_URL = "https://compactindex.com"
STATUSES = ("active", "implementing", "pending_legislation", "not_member")

STATES = json.loads((DATA_DIR / "states.json").read_text(encoding="utf-8"))["states"]
COMPACTS = json.loads((DATA_DIR / "compacts.json").read_text(encoding="utf-8"))["compacts"]
RECORDS = json.loads((DATA_DIR / "compact-states.json").read_text(encoding="utf-8"))["records"]
CHANGES = json.loads((DATA_DIR / "changes.json").read_text(encoding="utf-8"))["changes"]
STATE_BY_CODE = {s["code"]: s for s in STATES}
COMPACT_BY_SLUG = {c["slug"]: c for c in COMPACTS}
RECORD_BY = {(r["compact_slug"], r["state_code"]): r for r in RECORDS}

ALLOWED_BOTS = [
    "Googlebot", "Bingbot", "OAI-SearchBot", "ChatGPT-User", "PerplexityBot",
    "Claude-SearchBot", "Claude-User", "GPTBot", "ClaudeBot", "CCBot",
    "Google-Extended", "Applebot-Extended", "*",
]
BLOCKED_BOTS = ["Bytespider", "Diffbot", "Omgilibot"]

JOBS_RELS = (
    "jobs/remote-rn/index.html",
    "jobs/remote-rn/utilization-review/index.html",
    "jobs/remote-rn/case-management/index.html",
    "jobs/remote-rn/triage/index.html",
)
ROLE_JOB_RELS = JOBS_RELS[1:]
JOB_SHELL_REL = "jobs/remote-rn/_job-shell.html"
THANKS_REL = "thanks/index.html"

FORBIDDEN = re.compile(
    r"\b(coverage|gap|gaps|scraping|scrape|scraper|unverified|unverified_by_script|"
    r"search volume|kd|cpc|internal|raw_file|raw file|manifest|verbatim|"
    r"absence_from_official_list|evidence_kind|explicit_state_entry|official_table_row)\b",
    re.IGNORECASE,
)
CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
# Built from fragments so the forbidden address never appears literally in source.
PERSONAL_EMAIL = "liweitan" + "2046" + "@gmail.com"
PUBLIC_EXTERNAL_HOSTS = {
    "compactindex.com", "nursecompact.com", "psypact.gov", "counselingcompact.gov",
    "swcompact.org", "ptcompact.org", "imlcc.com", "creativecommons.org",
    "rn.ca.gov", "bbs.ca.gov", "psychology.ca.gov", "ptbc.ca.gov", "mbc.ca.gov",
    "op.nysed.gov", "floridasmentalhealthprofessions.gov", "floridasphysicaltherapy.gov",
    "idfpr.illinois.gov", "mass.gov", "bhec.texas.gov",
    "twelve.tools", "findly.tools",
    # Own-channel video embeds only (youtube-nocookie iframe src); youtube.com links stay forbidden.
    "youtube-nocookie.com",
}
CHECKOUT_ENV_VARS = (
    "COMPACT_CHECKOUT_PLAYBOOK_URL",
    "COMPACT_CHECKOUT_ALERTS_URL",
    "COMPACT_B2B_INQUIRY_URL",
)
SAME_AS_ENV = "COMPACT_SAME_AS_URLS"
DOI_ENV = "COMPACT_DATASET_DOI_URL"
FORBIDDEN_EXTERNAL_FRAGMENTS = (
    "imlcc.org", "wikipedia.org", "reddit.com", "facebook.com", "twitter.com",
    "x.com", "linkedin.com", "youtube.com", "instagram.com", "tiktok.com",
    "medium.com", "indeed.com", "glassdoor.com", "blogspot.com", "wordpress.com",
)


def normalize_host(host: str) -> str:
    host = (host or "").strip().lower()
    return host[4:] if host.startswith("www.") else host


def valid_configured_host(value: object) -> str | None:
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
    if any(host == frag or host.endswith("." + frag) for frag in FORBIDDEN_EXTERNAL_FRAGMENTS):
        return None
    return host


def configured_external_hosts(site_json: Path | None = None) -> set[str]:
    """Valid https hosts configured for checkout, entity/archive links and DOI."""
    hosts: set[str] = set()

    def add(value: object) -> None:
        host = valid_configured_host(value)
        if host:
            hosts.add(host)

    config_path = site_json or (DATA_DIR / "site.json")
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
                    add(product.get("checkout_url"))
        b2b = monetization.get("b2b_data")
        if isinstance(b2b, dict):
            add(b2b.get("inquiry_url"))
        entity = cfg.get("entity_links") if isinstance(cfg.get("entity_links"), dict) else {}
        same_as = entity.get("same_as")
        if isinstance(same_as, list):
            for url in same_as:
                add(url)
        add(entity.get("doi"))

    for var in CHECKOUT_ENV_VARS:
        add(os.environ.get(var, ""))
    for item in os.environ.get(SAME_AS_ENV, "").split(","):
        add(item)
    add(os.environ.get(DOI_ENV, ""))
    return hosts


def configured_checkout_urls() -> dict[str, str | None]:
    """Resolve the three checkout URLs the same way build.py does (env overrides site.json)."""
    site_dir = str(ROOT / "site")
    if site_dir not in sys.path:
        sys.path.insert(0, site_dir)
    import build as site_build  # type: ignore
    return site_build.checkout_urls()


def is_allowed_external_host(host: str) -> bool:
    host = normalize_host(host)
    if any(host == frag or host.endswith("." + frag) for frag in FORBIDDEN_EXTERNAL_FRAGMENTS):
        return False
    return host in (PUBLIC_EXTERNAL_HOSTS | configured_external_hosts())


class GateError(AssertionError):
    pass


def html_unescape(text: str) -> str:
    import html as _html
    return _html.unescape(text)


# ---------------------------------------------------------------------------
# HTML parser
# ---------------------------------------------------------------------------
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, set[str], dict[str, str]]] = []
        self.html_lang = ""
        self.h1_count = 0
        self.head_title = ""
        self._title_buf: list[str] | None = None
        self._in_head = False
        self.metas: dict[str, str] = {}
        self.meta_props: dict[str, str] = {}
        self.canonical = ""
        self.stylesheets: list[str] = []
        self.links: list[dict[str, str]] = []
        self.svg_count = 0
        self.in_svg = 0
        self.svg_anchors = 0
        self.interactive_svgs: list[list[str]] = []
        self._current_svg_groups: list[str] | None = None
        self.tables: list[dict[str, Any]] = []
        self._table_stack: list[dict[str, Any]] = []
        self.tfoot_count = 0
        self.footnote_in_scroll = 0
        self.jsonld_raw: list[str] = []
        self.jsonld: list[Any] = []
        self._ld_buf: list[str] | None = None
        self.scripts: list[str] = []
        self.form_checkers = 0
        self.images_without_alt = 0
        self.ids: set[str] = set()

    def _classes(self, attrs: dict[str, str]) -> set[str]:
        return set((attrs.get("class") or "").split())

    def _inside_class(self, cls: str) -> bool:
        return any(cls in classes for _, classes, _ in self.stack)

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs = {k.lower(): (v if v is not None else "") for k, v in attrs_list}
        classes = self._classes(attrs)
        if tag == "html":
            self.html_lang = attrs.get("lang", "")
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag == "head":
            self._in_head = True
        if tag == "title" and self._in_head:
            self._title_buf = []
        if tag == "h1":
            self.h1_count += 1
        if tag == "meta":
            if "name" in attrs:
                self.metas[attrs["name"].lower()] = attrs.get("content", "")
            if "property" in attrs:
                self.meta_props[attrs["property"].lower()] = attrs.get("content", "")
            if attrs.get("charset"):
                self.metas["charset"] = attrs.get("charset", "")
        if tag == "link":
            rel = attrs.get("rel", "").lower()
            href = attrs.get("href", "")
            if "canonical" in rel:
                self.canonical = href
            if "stylesheet" in rel:
                self.stylesheets.append(href)
            self.links.append({"tag": "link", "rel": rel, "href": href})
        if tag in ("a", "area") and self.in_svg > 0:
            self.svg_anchors += 1
        if tag == "a":
            href = attrs.get("href", "")
            self.links.append({"tag": "a", "href": href})
        if tag == "img":
            src = attrs.get("src", "")
            self.links.append({"tag": "img", "href": src})
            if "alt" not in attrs:
                self.images_without_alt += 1
        if tag == "script":
            if attrs.get("src"):
                self.scripts.append(attrs["src"])
                self.links.append({"tag": "script", "href": attrs["src"]})
            if attrs.get("type", "").lower() == "application/ld+json":
                self._ld_buf = []
        if tag == "svg":
            self.svg_count += 1
            self.in_svg += 1
            self._current_svg_groups = []
        if self.in_svg > 0 and tag == "g":
            if attrs.get("role", "").lower() == "link" and attrs.get("tabindex") == "0" and "data-href" in attrs:
                href = attrs.get("data-href", "")
                self.links.append({"tag": "g", "href": href})
                if self._current_svg_groups is not None:
                    self._current_svg_groups.append(href)
        if "data-href" in attrs and tag != "g":
            self.links.append({"tag": tag, "href": attrs.get("data-href", "")})
        if tag == "form" and "data-checker" in attrs:
            self.form_checkers += 1
        if tag == "table":
            table = {
                "in_scroll": self._inside_class("table-scroll"),
                "in_tbody": False,
                "tbody_rows": 0,
                "head_rows": 0,
                "has_tfoot": False,
                "in_thead": False,
                "classes": sorted(classes),
            }
            self.tables.append(table)
            self._table_stack.append(table)
        if tag == "thead" and self._table_stack:
            self._table_stack[-1]["in_thead"] = True
        if tag == "tbody" and self._table_stack:
            self._table_stack[-1]["in_tbody"] = True
        if tag == "tfoot":
            self.tfoot_count += 1
            if self._table_stack:
                self._table_stack[-1]["has_tfoot"] = True
        if tag == "tr" and self._table_stack:
            tbl = self._table_stack[-1]
            if tbl["in_tbody"]:
                tbl["tbody_rows"] += 1
            elif tbl["in_thead"]:
                tbl["head_rows"] += 1
        if "table-footnote" in classes and (self._inside_class("table-scroll") or self._table_stack):
            self.footnote_in_scroll += 1
        if tag not in VOID_TAGS:
            self.stack.append((tag, classes, attrs))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title" and self._title_buf is not None:
            self.head_title = " ".join("".join(self._title_buf).split())
            self._title_buf = None
        if tag == "script" and self._ld_buf is not None:
            raw = "".join(self._ld_buf).strip()
            self.jsonld_raw.append(raw)
            try:
                self.jsonld.append(json.loads(raw))
            except Exception as exc:
                raise GateError(f"invalid JSON-LD: {exc}") from exc
            self._ld_buf = None
        if tag == "thead" and self._table_stack:
            self._table_stack[-1]["in_thead"] = False
        if tag == "tbody" and self._table_stack:
            self._table_stack[-1]["in_tbody"] = False
        if tag == "table" and self._table_stack:
            self._table_stack.pop()
        if tag == "head":
            self._in_head = False
        if tag == "svg" and self.in_svg > 0:
            self.in_svg -= 1
            if self.in_svg == 0 and self._current_svg_groups is not None:
                self.interactive_svgs.append(self._current_svg_groups)
                self._current_svg_groups = None
        # Pop stack to matching tag
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data: str) -> None:
        if self._title_buf is not None:
            self._title_buf.append(data)
        if self._ld_buf is not None:
            self._ld_buf.append(data)


def parse_page(path: Path) -> PageParser:
    parser = PageParser()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    return parser


def page_types(page: PageParser) -> set[str]:
    types: set[str] = set()

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            t = obj.get("@type")
            if isinstance(t, str):
                types.add(t)
            elif isinstance(t, list):
                types.update(x for x in t if isinstance(x, str))
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    for block in page.jsonld:
        walk(block)
    return types


# ---------------------------------------------------------------------------
# Validators (also used by reverse tests)
# ---------------------------------------------------------------------------
def validate_page_contract(page: PageParser, rel: str) -> None:
    if page.h1_count != 1:
        raise GateError(f"{rel}: expected exactly one h1, found {page.h1_count}")
    if not page.head_title.strip():
        raise GateError(f"{rel}: missing <title>")
    if not page.metas.get("description", "").strip():
        raise GateError(f"{rel}: missing meta description")
    if page.metas.get("referrer", "") != "strict-origin-when-cross-origin":
        raise GateError(f"{rel}: meta referrer must be strict-origin-when-cross-origin")
    if page.canonical != f"{SITE_URL}/{'' if rel == 'index.html' else rel[:-len('index.html')]}":
        # canonical for 404.html etc has no trailing slash; handle explicitly
        expected = SITE_URL + "/" + ("" if rel == "index.html" else rel[:-len("index.html")]) if rel.endswith("index.html") else SITE_URL + "/" + rel
        if rel == "index.html":
            expected = SITE_URL + "/"
        if page.canonical != expected:
            raise GateError(f"{rel}: canonical mismatch {page.canonical!r} != {expected!r}")
    if page.html_lang.lower() != "en-us":
        raise GateError(f"{rel}: html lang must be en-US")
    if page.svg_anchors > 0:
        raise GateError(f"{rel}: found {page.svg_anchors} <a> inside <svg>; SVG navigation must use <g role=link data-href>")
    if page.tfoot_count > 0:
        raise GateError(f"{rel}: <tfoot> found; footnotes must sit outside tables")
    if page.footnote_in_scroll > 0:
        raise GateError(f"{rel}: table footnote nested inside table or .table-scroll")
    for tbl in page.tables:
        if not tbl["in_scroll"]:
            raise GateError(f"{rel}: table not wrapped in .table-scroll")
    if page.images_without_alt > 0:
        raise GateError(f"{rel}: {page.images_without_alt} img tags without alt")
    for prop in ("og:title", "og:description", "og:url", "og:type"):
        if not page.meta_props.get(prop):
            raise GateError(f"{rel}: missing Open Graph property {prop}")
    if page.meta_props.get("og:url") != page.canonical:
        raise GateError(f"{rel}: og:url does not equal canonical")
    if not page.jsonld:
        raise GateError(f"{rel}: no JSON-LD block")
    for block in page.jsonld:
        if block.get("@context") != "https://schema.org":
            raise GateError(f"{rel}: JSON-LD @context is not schema.org")
    for s in page.stylesheets:
        if not s.startswith("/assets/"):
            raise GateError(f"{rel}: unexpected stylesheet link {s}")


def scan_disallowed(text: str) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    for m in FORBIDDEN.finditer(text):
        hits.append({"kind": "term", "match": m.group(0), "context": text[max(0, m.start() - 50):m.end() + 50].replace("\n", " ")})
    for m in CJK.finditer(text):
        hits.append({"kind": "cjk", "match": m.group(0), "context": text[max(0, m.start() - 40):m.end() + 40].replace("\n", " ")})
    return hits


def validate_content_text(text: str, label: str) -> None:
    hits = scan_disallowed(text)
    if hits:
        sample = "; ".join(f"{h['kind']}={h['match']!r}" for h in hits[:4])
        raise GateError(f"{label}: disallowed public text: {sample}")


def parse_robots(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    groups: list[dict[str, Any]] = []
    sitemaps: list[str] = []
    current: dict[str, Any] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise GateError(f"robots.txt: malformed line {line!r}")
        key, value = line.split(":", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "sitemap":
            sitemaps.append(value)
        elif key == "user-agent":
            if current is None or current["rules"]:
                current = {"agents": [], "rules": []}
                groups.append(current)
            current["agents"].append(value)
        elif key in {"allow", "disallow"}:
            if current is None:
                raise GateError("robots.txt: rule before any user-agent")
            current["rules"].append((key, value))
    return groups, sitemaps


def detect_jobs_mode() -> str:
    """Infer the jobs build mode that produced DIST (off / sample / live)."""
    home = DIST / "index.html"
    if not home.is_file():
        return "off"
    try:
        text = home.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "off"
    if 'data-jobs-mode="live"' in text:
        return "live"
    if 'data-jobs-mode="sample"' in text:
        return "sample"
    return "off"


def validate_robots(text: str, jobs_mode: str | None = None) -> None:
    groups, sitemaps = parse_robots(text)
    if jobs_mode is None:
        jobs_mode = detect_jobs_mode()
    # The dynamic jobs sitemap is only served by the live Pages Function and
    # must only be advertised by live builds.
    expected_sitemaps = [SITE_URL + "/sitemap.xml"]
    if jobs_mode == "live":
        expected_sitemaps.append(SITE_URL + "/jobs/remote-rn/sitemap.xml")
    if sitemaps != expected_sitemaps:
        raise GateError(f"robots.txt: sitemap directives wrong for jobs_mode={jobs_mode}: {sitemaps}")
    for bot in ALLOWED_BOTS:
        matches = [g for g in groups if bot in g["agents"]]
        if len(matches) != 1:
            raise GateError(f"robots.txt: expected one group for {bot}, found {len(matches)}")
        rules = matches[0]["rules"]
        for required in (("allow", "/"), ("disallow", "/cdn-cgi/")):
            if required not in rules:
                raise GateError(f"robots.txt: {bot} missing rule {required[0]}: {required[1]}")
        if ("disallow", "/*?*") in rules:
            raise GateError(f"robots.txt: {bot} still blocks every query URL; allow tool-state query parameters")
        for required in (
            ("disallow", "/*?utm_*"),
            ("disallow", "/*?fbclid="),
            ("disallow", "/*?gclid="),
            ("disallow", "/*?mc_cid="),
            ("disallow", "/*?mc_eid="),
        ):
            if required not in rules:
                raise GateError(f"robots.txt: {bot} missing tracking-parameter rule {required[1]}")
    for bot in BLOCKED_BOTS:
        matches = [g for g in groups if bot in g["agents"]]
        if len(matches) != 1:
            raise GateError(f"robots.txt: expected one block group for {bot}")
        if matches[0]["rules"] != [("disallow", "/")]:
            raise GateError(f"robots.txt: {bot} must be fully disallowed, got {matches[0]['rules']}")


def parse_headers(text: str) -> dict[str, dict[str, str]]:
    blocks: dict[str, dict[str, str]] = {}
    current: str | None = None
    for raw in text.splitlines():
        if not raw.strip():
            current = None
            continue
        if raw.lstrip().startswith("#"):
            continue
        if not raw.startswith((" ", "\t")):
            current = raw.strip()
            blocks.setdefault(current, {})
        elif current is not None and ":" in raw:
            k, v = raw.strip().split(":", 1)
            blocks[current][k.strip().lower()] = v.strip()
    return blocks


def validate_headers(text: str) -> None:
    blocks = parse_headers(text)
    global_headers = blocks.get("/*", {})
    if global_headers.get("x-content-type-options", "").lower() != "nosniff":
        raise GateError("_headers: /* missing X-Content-Type-Options: nosniff")
    if global_headers.get("referrer-policy", "").lower() != "strict-origin-when-cross-origin":
        raise GateError("_headers: /* missing Referrer-Policy: strict-origin-when-cross-origin")
    if global_headers.get("x-frame-options", "").lower() != "sameorigin":
        raise GateError("_headers: /* missing X-Frame-Options: SAMEORIGIN")
    if global_headers.get("strict-transport-security", "") != "max-age=31536000; includeSubDomains":
        raise GateError("_headers: /* missing Strict-Transport-Security: max-age=31536000; includeSubDomains")
    if global_headers.get("permissions-policy", "") != "camera=(), microphone=(), geolocation=(), payment=()":
        raise GateError("_headers: /* missing restrictive Permissions-Policy")
    csp = global_headers.get("content-security-policy", "")
    for directive in (
        "default-src 'self'",
        "script-src 'self' https://static.cloudflareinsights.com",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:", "font-src 'self'",
        "connect-src 'self' https://cloudflareinsights.com",
        "frame-src https://www.youtube-nocookie.com", "object-src 'none'",
        "base-uri 'self'", "frame-ancestors 'self'",
    ):
        if directive not in csp:
            raise GateError(f"_headers: /* CSP missing {directive!r}")
    script_src_tokens: list[str] = []
    script_src_directives = 0
    for raw_directive in csp.split(";"):
        parts = raw_directive.split()
        if parts and parts[0].lower() == "script-src":
            script_src_directives += 1
            script_src_tokens.extend(parts[1:])
    if script_src_directives == 0:
        raise GateError("_headers: /* CSP missing script-src directive")
    bad_script_tokens = [
        tok for tok in script_src_tokens
        if tok.lower() in ("'unsafe-inline'", "'unsafe-eval'")
    ]
    if bad_script_tokens or "unsafe-eval" in csp:
        raise GateError("_headers: /* CSP script-src must not allow inline scripts or unsafe-eval")
    data_headers = blocks.get("/assets/data/*", {})
    if data_headers.get("x-robots-tag", "").lower() != "noindex, nofollow":
        raise GateError("_headers: /assets/data/* missing X-Robots-Tag: noindex, nofollow")
    funnel_headers = blocks.get("/assets/funnel.js", {})
    if funnel_headers.get("cache-control", "") != "public, max-age=3600":
        raise GateError("_headers: /assets/funnel.js missing Cache-Control: public, max-age=3600")
    thumbs_headers = blocks.get("/assets/video-thumbs/*", {})
    if thumbs_headers.get("cache-control", "") != "public, max-age=86400":
        raise GateError("_headers: /assets/video-thumbs/* missing Cache-Control: public, max-age=86400")


# ---------------------------------------------------------------------------
# Expected routes
# ---------------------------------------------------------------------------
def expected_rels() -> set[str]:
    rels = {
        "index.html", "404.html",
        "compacts/index.html",
        "states/index.html",
        "tools/checker/index.html",
        "changes/index.html",
        "pricing/index.html",
        "guides/california-rn-endorsement/index.html",
        "guides/new-york-rn-endorsement/index.html",
        "guides/social-work-compact-2027-timeline/index.html",
        "guides/index.html",
        "guides/texas-lpc-license-requirements/index.html",
        "guides/illinois-rn-license-endorsement/index.html",
        "guides/massachusetts-rn-license-endorsement/index.html",
        "dataset/index.html",
        "method/index.html",
        "terms/index.html",
        "brandpack/index.html",
    }
    for c in COMPACTS:
        rels.add(f"compacts/{c['slug']}/index.html")
    for s in STATES:
        rels.add(f"states/{s['slug']}/index.html")
    for c in COMPACTS:
        for s in STATES:
            rels.add(f"compacts/{c['slug']}/{s['slug']}/index.html")
    return rels


def _is_no_endorsement(rec: dict[str, Any]) -> bool:
    return rec.get("route_type") == "independent_application_no_endorsement"


def simulate_checker_result(compact: dict[str, Any], home: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
    """Pure-Python mirror of site/static/checker.js buildResult() classification.

    Production direction logic is additionally executed directly by
    test_31_production_checker_js_regression via node.
    """
    if home["code"] == target["code"]:
        return {"type": "same_state", "branch": "same-state"}
    if _is_no_endorsement(target):
        return {
            "type": "no",
            "branch": "target-lpc-no-endorsement",
            "endorsement_url": target.get("endorsement_url") or "",
            "copy_marker": "does not offer licensure by endorsement",
        }
    if _is_no_endorsement(home):
        target_url = target.get("endorsement_url") or f"/compacts/{compact['slug']}/{target['state_slug']}/"
        return {
            "type": "no",
            "branch": "home-lpc-no-endorsement",
            "target_url": target_url,
            "copy_marker": "does not offer licensure by endorsement",
        }
    if compact["slug"] == "imlc" and home["status"] == "active" and home.get("special_role") == "non_spl_member":
        return {"type": "no", "branch": "imlc-non-spl-home"}
    if home["status"] == "active" and target["status"] == "active":
        return {
            "type": "yes",
            "branch": "active-active",
            "target_non_spl": target.get("special_role") == "non_spl_member",
        }
    if target["status"] == "not_member" and home["status"] != "active":
        return {"type": "no", "branch": "target-not-member-home-not-active"}
    if target["status"] == "not_member":
        return {"type": "no", "branch": "target-not-member"}
    if home["status"] != "active":
        if home["status"] in ("implementing", "pending_legislation"):
            return {"type": "not-yet", "branch": "home-not-yet"}
        return {"type": "no", "branch": "home-not-member"}
    if target["status"] == "implementing":
        return {"type": "not-yet", "branch": "target-implementing"}
    return {"type": "not-yet", "branch": "target-pending"}


def validate_route_type_page(e: dict[str, Any], raw: str, text: str) -> None:
    """Single validator for route_type -> reader-facing pathway rendering."""
    rt = e.get("route_type")
    rel = f"{e['compact_slug']}/{e['state_code']}"
    if rt == "independent_application_no_endorsement":
        if "License by Endorsement Path" in raw:
            raise GateError(f"{rel}: no-endorsement route rendered as License by Endorsement Path")
        if "by endorsement instead" in text.lower():
            raise GateError(f"{rel}: no-endorsement route instructs an endorsement application")
        if "Verified state licensing board and application requirements" not in raw:
            raise GateError(f"{rel}: no-endorsement route missing independent application panel")
    elif rt == "endorsement":
        if "License by Endorsement Path" not in raw and "Current Single-State Licensure Path" not in raw:
            raise GateError(f"{rel}: endorsement route missing endorsement pathway heading")
        if "Verified state licensing board and endorsement fees" not in raw:
            raise GateError(f"{rel}: endorsement route missing endorsement fee panel")
    elif rt == "single_state_application":
        if "License by Endorsement Path" in raw:
            raise GateError(f"{rel}: single_state_application rendered as License by Endorsement Path")
        if "Verified state licensing board and state application requirements" not in raw:
            raise GateError(f"{rel}: single_state_application missing state application panel")
        if "Verified state licensing board and endorsement fees" in raw:
            raise GateError(f"{rel}: single_state_application labelled as endorsement fees")
        if "apply for a single-state license by endorsement" in text.lower():
            raise GateError(f"{rel}: single_state_application tells all applicants to apply by endorsement")
        prov = e.get("endorsement_provision")
        if prov:
            if prov.get("label") not in text:
                raise GateError(f"{rel}: conditional endorsement provision label missing")
            if prov.get("summary") not in text:
                raise GateError(f"{rel}: conditional endorsement provision summary missing")
        elif "Conditional licensure by endorsement" in raw:
            raise GateError(f"{rel}: unverified conditional endorsement block rendered")
    else:
        raise GateError(f"{rel}: unknown route_type {rt!r}")


class SiteGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not (DIST / "index.html").exists():
            raise RuntimeError("site/dist is missing; run python site/build.py before tests")
        cls.rels = expected_rels()
        cls.actual_html = sorted(str(p.relative_to(DIST)).replace("\\", "/") for p in DIST.rglob("*.html"))
        # Optional jobs page: present only in sample/live builds (indexable; in sitemap).
        cls.extra_html = [rel for rel in cls.actual_html if rel not in cls.rels]
        allowed_extra = set(JOBS_RELS) | {THANKS_REL, JOB_SHELL_REL}
        if not set(cls.extra_html) <= allowed_extra or THANKS_REL not in cls.extra_html:
            raise AssertionError(f"unexpected non-canonical HTML pages in dist: {cls.extra_html}")
        cls.pages: dict[str, PageParser] = {rel: parse_page(DIST / rel) for rel in sorted(cls.rels)}

    # 1. Routes, counts, files
    def test_01_route_matrix_and_required_files(self) -> None:
        self.assertEqual(len(self.rels), 381)
        # 381 canonical pages; a sample/live build adds the 4 optional jobs pages.
        self.assertEqual(len(self.actual_html) - len(self.extra_html), 381)
        self.assertEqual(set(self.actual_html) - set(self.extra_html), self.rels)
        self.assertTrue(set(self.extra_html) <= (set(JOBS_RELS) | {THANKS_REL, JOB_SHELL_REL}))
        # exact component counts
        self.assertEqual(sum(1 for r in self.acts if r.startswith("compacts/") and r.count("/") == 3 and r.endswith("/index.html") and r.split("/")[1] in COMPACT_BY_SLUG), 306)
        self.assertEqual(sum(1 for r in self.actual_html if r.startswith("states/") and r.count("/") == 2), 51)
        self.assertEqual(sum(1 for r in self.actual_html if r.startswith("compacts/") and r.count("/") == 2), 6)
        for rel in (
            "sitemap.xml", "changes/feed.xml", "robots.txt", "llms.txt", "llms-full.txt", "_headers",
            "assets/site.css", "assets/checker.js", "assets/favicon.svg",
            "assets/data/compact-states.csv", "assets/data/compact-states.jsonl",
            "assets/data/compacts.json", "assets/data/checker.json", "assets/data/datapackage.json",
            "assets/data/endorsements.csv", "assets/data/endorsements.json",
        ):
            path = DIST / rel
            self.assertTrue(path.exists(), f"missing {rel}")
            self.assertGreater(path.stat().st_size, 0, f"empty {rel}")
        self.assertGreater((DIST / "assets/site.css").stat().st_size, 5000)
        self.assertGreater((DIST / "assets/checker.js").stat().st_size, 5000)
        self.assertGreater((DIST / "llms-full.txt").stat().st_size, 5000)
        self.assertNotIn("llms-full.txt", (DIST / "sitemap.xml").read_text(encoding="utf-8"))

    @property
    def acts(self):  # tiny helper for readability
        return self.actual_html

    # 2. HTML contract: h1, title, meta, canonical, OG, JSON-LD, SVG safety
    def test_02_html_contract_titles_jsonld_and_svg_safety(self) -> None:
        titles: list[str] = []
        descs: list[str] = []
        type_map: dict[str, set[str]] = {}
        for rel in sorted(self.rels):
            page = self.pages[rel]
            try:
                validate_page_contract(page, rel)
            except GateError as exc:
                self.fail(str(exc))
            titles.append(page.head_title)
            descs.append(page.metas.get("description", ""))
            types = page_types(page)
            type_map[rel] = types
            if rel == "404.html":
                self.assertIn("noindex", page.metas.get("robots", "").lower())
                self.assertIn("WebPage", types)
            else:
                self.assertNotIn("noindex", page.metas.get("robots", "").lower(), rel)
                self.assertIn("WebPage", types, rel)
            if rel not in ("index.html", "404.html"):
                self.assertIn("BreadcrumbList", types, rel)
            if rel.endswith("index.html") and rel.count("/") == 3 and rel.startswith("compacts/"):
                url_match = re.match(r"^compacts/([^/]+)/([^/]+)/index\.html$", rel)
                if url_match and url_match.group(2) not in COMPACT_BY_SLUG and url_match.group(2) != "index.html":
                    pass
        self.assertEqual(len(set(titles)), 381, "all HTML titles must be unique")
        self.assertEqual(len(set(descs)), 381, "all meta descriptions must be unique")
        self.assertEqual(len(self.actual_html) - len(self.extra_html), len(self.pages))
        # Required schema page types
        self.assertTrue({"WebSite", "Organization", "FAQPage"} <= type_map["index.html"])
        self.assertIn("Dataset", type_map["dataset/index.html"])
        self.assertIn("WebApplication", type_map["tools/checker/index.html"])
        self.assertIn("FAQPage", type_map["pricing/index.html"])
        self.assertIn("FAQPage", type_map["method/index.html"])
        self.assertIn("FAQPage", type_map["tools/checker/index.html"])
        faq_pages = sorted(rel for rel, types in type_map.items() if "FAQPage" in types)
        self.assertEqual(
            faq_pages,
            ["index.html", "method/index.html", "pricing/index.html", "tools/checker/index.html"],
            "FAQPage schema must stay limited to core Q&A pages",
        )
        # Detail, compact and state templates no longer emit FAQPage schema or year-stacked titles.
        for rel in ("compacts/nlc/california/index.html", "compacts/nlc/index.html", "states/california/index.html"):
            self.assertNotIn("FAQPage", type_map[rel], f"{rel}: FAQPage should be removed")
        for c in COMPACTS:
            for st in STATES:
                rel = f"compacts/{c['slug']}/{st['slug']}/index.html"
                detail_desc = self.pages[rel].metas.get("description", "")
                self.assertLessEqual(len(detail_desc), 160, f"{rel}: meta description {len(detail_desc)} chars > 160")
                self.assertNotIn("(20", self.pages[rel].head_title or "", f"{rel}: detail title should not carry a year")
        # JSON-LD block count on home is one graph containing the nodes
        for rel in self.actual_html:
            page = parse_page(DIST / rel)
            if page.svg_count:
                self.assertEqual(page.svg_anchors, 0, f"{rel}: anchor inside svg")
            self.assertEqual(page.tfoot_count, 0, rel)
            for tbl in page.tables:
                self.assertTrue(tbl["in_scroll"], f"{rel}: table outside .table-scroll")

    # 3. SVG maps + static tables + pricing/detail content requirements
    def test_03_maps_tables_and_key_page_content(self) -> None:
        state_by_slug = {s["slug"]: s for s in STATES}
        total_map_states = 0
        for c in COMPACTS:
            slug = c["slug"]
            rel = f"compacts/{slug}/index.html"
            page = self.pages[rel]
            self.assertEqual(page.svg_count, 1, f"{rel}: expected one interactive SVG map")
            map_groups = page.interactive_svgs[0] if page.interactive_svgs else []
            self.assertEqual(len(map_groups), 51, f"{rel}: expected 51 interactive <g> states, found {len(map_groups)}")
            self.assertEqual(len(set(map_groups)), 51)
            expected_hrefs = {f"/compacts/{slug}/{s['slug']}/" for s in STATES}
            self.assertEqual(set(map_groups), expected_hrefs)
            total_map_states += len(map_groups)
            # Static table 51 rows, all in .table-scroll
            row_counts = [t["tbody_rows"] for t in page.tables]
            self.assertIn(51, row_counts, f"{rel}: no static 51-row table; got {row_counts}")
            self.assertGreaterEqual(page.tables[[t["tbody_rows"] for t in page.tables].index(51)]["head_rows"], 1)
        self.assertEqual(total_map_states, 306)
        # State pages: 6-row table
        for s in STATES:
            rel = f"states/{s['slug']}/index.html"
            page = self.pages[rel]
            self.assertIn(6, [t["tbody_rows"] for t in page.tables], f"{rel}: expected static 6-row table")
            self.assertIn("Active", page.head_title + (DIST / rel).read_text(encoding="utf-8"))
        # Pricing static table + checkout wording adapts to configured state
        pricing_text = (DIST / "pricing/index.html").read_text(encoding="utf-8")
        if configured_checkout_urls().get("playbook"):
            self.assertIn("Available now", pricing_text)
            self.assertNotIn("early access", pricing_text.lower())
        else:
            self.assertIn("Purchase temporarily unavailable", pricing_text)
        for retired in (
            "Early Access Preview",
            "Checkout opens soon",
            "Preview terms",
            "One-time guide preview",
            "Billing preview",
            "What “preview” means",
        ):
            self.assertNotIn(retired, pricing_text, f"retired preview copy still on /pricing/: {retired}")
        self.assertIn("$39", pricing_text)
        self.assertIn("$199", pricing_text)
        self.assertIn("Board fees are separate. This guide does not determine eligibility or guarantee approval.", pricing_text)
        self.assertIn("14-day refund policy", pricing_text)
        self.assertIn("Supported Scope &amp; Exclusions", pricing_text)
        self.assertIn("Executable Action Checklist", pricing_text)
        self.assertNotIn("$99/year", pricing_text)
        self.assertNotIn("Subscribe to Alerts", pricing_text)
        self.assertNotIn("$49/year", pricing_text)
        self.assertNotIn("$49/yr", pricing_text)
        self.assertNotIn("$49 annual", pricing_text)
        checkout = configured_checkout_urls()
        if checkout.get("playbook"):
            self.assertRegex(
                pricing_text,
                r'<a[^>]+href="https://[^"]+"[^>]*target="_blank"[^>]*rel="noopener"',
                "configured pricing page must render external checkout links",
            )
            self.assertNotIn("<form", pricing_text.lower(), "configured pricing must not contain payment forms")
        else:
            self.assertIn("Purchase temporarily unavailable", pricing_text)
            self.assertIn('aria-disabled="true"', pricing_text)
        self.assertIn("table-scroll", pricing_text)
        self.assertGreaterEqual(max(t["tbody_rows"] for t in self.pages["pricing/index.html"].tables), 5)
        self.assertNotIn("<form", pricing_text.lower(), "pricing preview must not contain payment forms")
        # Checker pages have form + six presets
        for rel in ("index.html", "tools/checker/index.html"):
            page = self.pages[rel]
            raw = (DIST / rel).read_text(encoding="utf-8")
            self.assertEqual(page.form_checkers, 1, rel)
            self.assertEqual(raw.count("data-preset="), 6, rel)
            self.assertIn("data-checker-result", raw, rel)
        # Compact pages BLUF + fee/definition modules
        for c in COMPACTS:
            raw = (DIST / f"compacts/{c['slug']}/index.html").read_text(encoding="utf-8")
            self.assertIn(c["territories_note"], raw, f"{c['slug']}: territory note missing")
            self.assertIn("Core requirements", raw)
            self.assertIn("Official fees", raw)

    # 4. Social Work implementing discipline + non-member licensing content discipline
    def test_04_social_work_and_nonmember_content_discipline(self) -> None:
        sw = (DIST / "compacts/social-work/index.html").read_text(encoding="utf-8")
        self.assertIn("Enacted — Not Yet Issuing Multistate Licenses", sw)
        self.assertIn('<div class="n">0</div><div class="l">Active</div>', sw)
        self.assertNotIn("Active compact", sw)
        self.assertNotIn("is active in 35", sw)
        sw_records = [r for r in RECORDS if r["compact_slug"] == "social-work"]
        for r in sw_records:
            if r["status"] == "implementing":
                raw = (DIST / f"compacts/social-work/{r['state_slug']}/index.html").read_text(encoding="utf-8")
                self.assertTrue(
                    ("Enacted — Not Yet Issuing" in raw) or ("Enacted, not yet issuing" in raw),
                    f"SW implementing state {r['state_slug']} lacks explicit not-yet-issuing wording",
                )
        endorsements = json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))["records"]
        verified = {(e["compact_slug"], e["state_code"]): e for e in endorsements}
        not_members = [r for r in RECORDS if r["status"] == "not_member"]
        self.assertEqual(len(not_members), 46)
        # (a) Texas LPC counseling: verified no-endorsement independent application template.
        tx = verified[("counseling", "TX")]
        raw = (DIST / "compacts/counseling/texas/index.html").read_text(encoding="utf-8")
        text = html_unescape(raw)
        self.assertNotIn("License by Endorsement Path", raw)
        self.assertNotIn("by endorsement instead", text)
        self.assertIn("Applying for a Texas LPC license from another state", text)
        self.assertIn("Texas does not offer licensure by endorsement", text)
        self.assertIn("Review Texas LPC requirements", text)
        self.assertIn(tx["endorsement_url"], text)
        self.assertIn("bhec.texas.gov", text)
        self.assertIn("Verified state licensing board and application requirements", raw)
        self.assertIn("Not published", text)
        self.assertNotIn("Get the Playbook", text)
        # (b) 17 verified non-member records are classified by route_type, never one blanket
        #     "License by Endorsement Path" label.
        # (c) 30 unverified non-member pages use the neutral independent requirements template.
        verified_count = 0
        neutral_count = 0
        route_counts: Counter[str] = Counter()
        for r in not_members:
            key = (r["compact_slug"], r["state_code"])
            if key == ("counseling", "TX"):
                continue
            rel = f"compacts/{r['compact_slug']}/{r['state_slug']}/index.html"
            raw = (DIST / rel).read_text(encoding="utf-8")
            text = html_unescape(raw)
            e = verified.get(key)
            if e:
                verified_count += 1
                route_counts[e["route_type"]] += 1
                validate_route_type_page(e, raw, text)
                self.assertIn(e["board_name"], text, rel)
                self.assertIn(e["board_url"], text, rel)
                self.assertIn(e["endorsement_url"], text, rel)
                self.assertNotIn("Independent State Licensing Requirements", raw, rel)
                if e["route_type"] == "endorsement":
                    self.assertIn("License by Endorsement Path", raw, rel)
                    self.assertIn("Verified state licensing board and endorsement fees", raw, rel)
                else:
                    self.assertEqual(e["route_type"], "single_state_application", rel)
                    self.assertIn("State License Application", raw, rel)
                    self.assertIn("Verified state licensing board and state application requirements", raw, rel)
                    self.assertNotIn("License by Endorsement Path", raw, rel)
                    if e.get("endorsement_provision"):
                        self.assertIn(e["endorsement_provision"]["label"], text, rel)
                        self.assertIn(e["endorsement_provision"]["summary"], text, rel)
                    else:
                        self.assertNotIn("Conditional licensure by endorsement", raw, rel)
            else:
                neutral_count += 1
                self.assertNotIn("License by Endorsement Path", raw, rel)
                self.assertNotIn("State License Application", raw, rel)
                self.assertNotIn("apply for a single-state license by endorsement", text.lower(), rel)
                self.assertNotIn("Get the Playbook", text, rel)
                self.assertIn("Independent State Licensing Requirements", raw, rel)
                self.assertIn(
                    "State-level application details for this pair have not yet been individually archived on this page.",
                    text,
                    rel,
                )
                self.assertIn("state licensing board's independent application requirements", text, rel)
        self.assertEqual(verified_count, 16)
        self.assertEqual(neutral_count, 29)
        self.assertEqual(route_counts["endorsement"], 8)
        self.assertEqual(route_counts["single_state_application"], 8)
        # Pending and active detail pages carry their distinct wording
        pending = [r for r in RECORDS if r["status"] == "pending_legislation"]
        for r in pending:
            raw = (DIST / f"compacts/{r['compact_slug']}/{r['state_slug']}/index.html").read_text(encoding="utf-8")
            self.assertIn("Pending Legislation", raw, f"pending wording missing on {r['compact_slug']}/{r['state_slug']}")

    # 5. robots.txt, _headers, sitemap, feed
    def test_05_robots_headers_sitemap_and_feed(self) -> None:
        robots = (DIST / "robots.txt").read_text(encoding="utf-8")
        validate_robots(robots)
        self.assertGreaterEqual(len(parse_robots(robots)[0]), len(ALLOWED_BOTS) + len(BLOCKED_BOTS))
        validate_headers((DIST / "_headers").read_text(encoding="utf-8"))
        # sitemap
        tree = ET.parse(DIST / "sitemap.xml")
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs = [el.text or "" for el in tree.findall(".//s:url/s:loc", ns)]
        jobs_in_sitemap = any((DIST / rel).exists() for rel in JOBS_RELS)
        expected_count = 384 if jobs_in_sitemap else 380
        self.assertEqual(len(locs), expected_count)
        self.assertEqual(len(set(locs)), expected_count)
        canonical_rels = self.rels - {"404.html"}
        expected_locs = {SITE_URL + "/" + ("" if rel == "index.html" else rel[:-len("index.html")]) for rel in canonical_rels}
        if jobs_in_sitemap:
            for rel in JOBS_RELS:
                expected_locs.add(SITE_URL + "/" + rel[:-len("index.html")])
        self.assertEqual(set(locs), expected_locs)
        for loc in locs:
            self.assertTrue(loc.startswith(SITE_URL + "/"), loc)
            self.assertNotIn("?", loc)
            self.assertNotIn("/assets/data", loc)
            self.assertNotIn("404", loc)
            rel_path = loc[len(SITE_URL) + 1:]
            rel_file = "index.html" if rel_path == "" else rel_path.rstrip("/") + "/index.html"
            self.assertTrue((DIST / rel_file).exists(), f"sitemap URL {loc} has no local file {rel_file}")
        # feed
        atom = {"a": "http://www.w3.org/2005/Atom"}
        feed = ET.parse(DIST / "changes/feed.xml").getroot()
        self.assertEqual(feed.tag, "{http://www.w3.org/2005/Atom}feed")
        entries = feed.findall("a:entry", atom)
        self.assertEqual(len(entries), len(CHANGES))
        self.assertEqual(len({ch["id"] for ch in CHANGES}), len(CHANGES))
        titles = {ch["title"] for ch in CHANGES}
        for entry in entries:
            for tag in ("id", "title", "updated", "summary", "content", "link"):
                self.assertIsNotNone(entry.find(f"a:{tag}", atom), f"feed entry missing {tag}")
            entry_title = entry.find("a:title", atom).text or ""
            self.assertTrue(
                any(entry_title == title or entry_title.startswith(title + " (Scheduled") for title in titles),
                f"unexpected Atom entry title: {entry_title!r}",
            )
        feed_updated = feed.find("a:updated", atom).text or ""
        as_of = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))["data_as_of"]
        self.assertLessEqual(feed_updated[:10], as_of, feed_updated)
        confirmed_dates = [ch["date"] for ch in CHANGES if ch["date"] <= as_of]
        self.assertGreaterEqual(feed_updated, max(confirmed_dates))
        # llms.txt
        llms = (DIST / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("# Compact Index", llms)
        self.assertIn("https://compactindex.com/dataset/", llms)
        self.assertIn("CC BY 4.0", llms)
        self.assertIn("imlcc.com", llms)
        self.assertIn("$39", llms)
        self.assertIn("Atom feed", llms)
        self.assertNotIn("$99/year", llms)
        self.assertNotIn("$49/year", llms)
        self.assertNotIn("$49/yr", llms)
        self.assertNotIn("$49 annual", llms)
        for c in COMPACTS:
            self.assertIn(f"https://compactindex.com/compacts/{c['slug']}/", llms)

    # 6. Content discipline scan + external links
    def test_06_zero_cjk_jargon_or_impostor_domains(self) -> None:
        scan_suffixes = {".html", ".txt", ".xml", ".json", ".csv", ".jsonl", ".js"}
        scanned = 0
        for path in sorted(DIST.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix.lower() not in scan_suffixes and path.name != "_headers":
                continue
            rel = str(path.relative_to(DIST)).replace("\\", "/")
            text = path.read_text(encoding="utf-8", errors="replace")
            try:
                validate_content_text(text, rel)
            except GateError as exc:
                self.fail(str(exc))
            if re.search(r"https?://(?:www\.)?imlcc\.org", text, re.IGNORECASE):
                self.fail(f"{rel}: contains an imlcc.org URL")
            scanned += 1
        self.assertGreater(scanned, 370)
        # External links in HTML href/src/data-href
        external_hosts: Counter[str] = Counter()
        allowed_external_hosts = PUBLIC_EXTERNAL_HOSTS | configured_external_hosts()
        for rel in self.actual_html:
            page = self.pages.get(rel) or parse_page(DIST / rel)
            for link in page.links:
                href = link.get("href", "")
                if not href or href.startswith(("#", "/", "data:")):
                    continue
                parsed = urlparse(href)
                if parsed.scheme in ("http", "https"):
                    host = normalize_host(parsed.hostname or "")
                    external_hosts[host] += 1
                    self.assertEqual(parsed.scheme, "https", f"{rel}: non-https external link {href}")
                    if href != "https://www.youtube.com/@CompactIndex":
                        self.assertTrue(
                            not any(host == frag or host.endswith("." + frag) for frag in FORBIDDEN_EXTERNAL_FRAGMENTS),
                            f"{rel}: forbidden external domain {host} ({href})",
                        )
                        self.assertIn(host, allowed_external_hosts, f"{rel}: disallowed external host {host} ({href})")
                    self.assertNotEqual(host, "imlcc.org", f"{rel}: link to impostor imlcc.org")
        self.assertGreater(external_hosts["imlcc.com"], 0)
        self.assertGreater(external_hosts["creativecommons.org"], 0)
        for bad in ("wikipedia.org", "reddit.com", "facebook.com", "x.com", "twitter.com", "linkedin.com", "medium.com"):
            self.assertNotIn(bad, external_hosts)

    # 7. Public data exports
    def test_07_public_data_exports(self) -> None:
        data_dir = DIST / "assets" / "data"
        # CSV
        csv_text = (data_dir / "compact-states.csv").read_text(encoding="utf-8")
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual(len(rows), 306)
        expected_fields = [
            "compact_slug", "compact_name", "compact_short_name", "state_code", "state_slug", "state_name",
            "status", "status_label", "special_role", "enacted_date", "effective_date", "state_fee_usd",
            "note", "source_url", "official_quote", "checked_at",
            "state_fee_breakdown", "bill_number", "official_map_date",
        ]
        self.assertEqual(list(rows[0].keys()), expected_fields)
        self.assertTrue(any(r["state_fee_breakdown"] for r in rows))
        self.assertTrue(any(r["bill_number"] for r in rows))
        self.assertTrue(any(r["official_map_date"] for r in rows))
        breakdown_row = next(r for r in rows if r["state_fee_breakdown"])
        self.assertIsInstance(json.loads(breakdown_row["state_fee_breakdown"]), list)
        pairs = [(r["compact_slug"], r["state_code"]) for r in rows]
        self.assertEqual(len(set(pairs)), 306)
        self.assertEqual(set(pairs), {(r["compact_slug"], r["state_code"]) for r in RECORDS})
        self.assertTrue(all(r["status"] in STATUSES for r in rows))
        # P1-03/R2: only records re-verified against refreshed official sources
        # carry the newer real recheck dates; all others keep 2026-12-15.
        refreshed_checked = Counter(r["checked_at"] for r in rows)
        self.assertEqual(set(refreshed_checked), {"2026-12-15", "2027-01-01", "2027-01-02"})
        self.assertEqual(refreshed_checked["2027-01-01"], 4)
        self.assertEqual(refreshed_checked["2027-01-02"], 1)
        rechecked_pairs = {(r["compact_slug"], r["state_code"]) for r in rows if r["checked_at"] == "2027-01-01"}
        self.assertEqual(rechecked_pairs, {("social-work", "FL"), ("social-work", "IN"), ("social-work", "TX"), ("imlc", "NY")})
        rechecked_r2 = {(r["compact_slug"], r["state_code"]) for r in rows if r["checked_at"] == "2027-01-02"}
        self.assertEqual(rechecked_r2, {("imlc", "NM")})
        # JSONL
        lines = [ln for ln in (data_dir / "compact-states.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertEqual(len(lines), 306)
        jsonl_records = [json.loads(ln) for ln in lines]
        self.assertEqual({(r["compact_slug"], r["state_code"]) for r in jsonl_records}, set(pairs))
        # checker.json
        checker = json.loads((data_dir / "checker.json").read_text(encoding="utf-8"))
        self.assertEqual(len(checker["compacts"]), 6)
        self.assertEqual(len(checker["states"]), 51)
        self.assertEqual(len(checker["records"]), 306)
        self.assertEqual(checker["as_of"], "2027-01-01")
        self.assertTrue(all(r["status"] in STATUSES for r in checker["records"]))
        # compacts.json
        comp_payload = json.loads((data_dir / "compacts.json").read_text(encoding="utf-8"))
        self.assertEqual(len(comp_payload["compacts"]), 6)
        self.assertEqual(comp_payload["license"], "CC BY 4.0")
        # endorsements exports
        end_rows = list(csv.DictReader(io.StringIO((data_dir / "endorsements.csv").read_text(encoding="utf-8"))))
        self.assertEqual(len(end_rows), 26)
        self.assertEqual(len({(r["state_code"], r["compact_slug"]) for r in end_rows}), 26)
        self.assertEqual(list(end_rows[0].keys())[:8], ["state_code", "state_slug", "state_name", "compact_slug", "board_name", "board_url", "endorsement_url", "application_fee_usd"])
        self.assertIn("route_type", end_rows[0])
        tx_row = next(r for r in end_rows if r["state_code"] == "TX" and r["compact_slug"] == "counseling")
        self.assertEqual(tx_row["route_type"], "independent_application_no_endorsement")
        self.assertEqual(tx_row["application_fee_usd"], "")
        end_json = json.loads((data_dir / "endorsements.json").read_text(encoding="utf-8"))
        self.assertEqual(end_json["count"], 26)
        self.assertEqual(len(end_json["records"]), 26)
        self.assertEqual({(r["state_code"], r["compact_slug"]) for r in end_json["records"]}, {(r["state_code"], r["compact_slug"]) for r in end_rows})
        self.assertTrue(any(r["application_fee_usd"] is None for r in end_json["records"]))
        self.assertTrue(any(isinstance(r["application_fee_usd"], (int, float)) for r in end_json["records"]))
        # datapackage.json
        dp = json.loads((data_dir / "datapackage.json").read_text(encoding="utf-8"))
        self.assertIn("CC-BY-4.0", [l["name"] for l in dp["licenses"]])
        self.assertEqual({r["path"] for r in dp["resources"]}, {"compact-states.csv", "compact-states.jsonl", "compacts.json", "checker.json", "endorsements.csv", "endorsements.json"})
        self.assertEqual(len(dp["schema"]["fields"]), 19)
        self.assertEqual([f["name"] for f in dp["schema"]["fields"]], expected_fields)
        self.assertGreaterEqual(len(dp["schema"].get("endorsement_fields", [])), 13)
        self.assertIn("route_type", {f["name"] for f in dp["schema"]["endorsement_fields"]})
        # Forbidden keys / values in public exports
        for name in ("compact-states.jsonl", "compacts.json", "checker.json", "endorsements.json", "datapackage.json"):
            payload = json.loads((data_dir / name).read_text(encoding="utf-8").splitlines()[0]) if name.endswith(".jsonl") else json.loads((data_dir / name).read_text(encoding="utf-8"))
            def walk_keys(obj: Any, trail: str = "") -> None:
                if isinstance(obj, dict):
                    for k, v in obj.items():
                        self.assertNotIn(k, {"raw_file", "evidence_kind", "verbatim_quote", "raw", "source_excerpt_raw"}, f"{name}: forbidden public key {trail}.{k}")
                        walk_keys(v, trail + "." + k)
                elif isinstance(obj, list):
                    for i, v in enumerate(obj[:5]):
                        walk_keys(v, f"{trail}[{i}]")
            walk_keys(payload)
        # export samples must not repeat internal status tokens
        for name in ("compact-states.csv", "compact-states.jsonl", "compacts.json", "checker.json", "endorsements.csv", "endorsements.json", "datapackage.json"):
            txt = (data_dir / name).read_text(encoding="utf-8")
            for token in ("absence_from_official_list", "explicit_state_entry", "official_table_row", "raw_file", "evidence_kind"):
                self.assertNotIn(token, txt, f"{name}: contains {token}")

    # 8. Reverse tests: temp copies only, real dist untouched
    def _temp_copy(self, rel: str | Path) -> Path:
        tmp = Path(tempfile.mkdtemp(prefix="compact-index-rev-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        target = tmp / Path(rel).name
        shutil.copy2(DIST / rel, target)
        return target

    def test_08_reverse_svg_anchor_is_rejected_in_temp_copy(self) -> None:
        # real page passes
        real_rel = "compacts/nlc/index.html"
        validate_page_contract(parse_page(DIST / real_rel), real_rel)
        tmp = self._temp_copy(real_rel)
        html_text = tmp.read_text(encoding="utf-8")
        self.assertIn("</svg>", html_text)
        html_text = html_text.replace("</svg>", '<a href="/compacts/nlc/">bad anchor</a></svg>', 1)
        tmp.write_text(html_text, encoding="utf-8")
        with self.assertRaises(GateError) as ctx:
            validate_page_contract(parse_page(tmp), real_rel)
        self.assertIn("inside <svg>", str(ctx.exception))
        # real page still passes after reverse test
        validate_page_contract(parse_page(DIST / real_rel), real_rel)

    def test_09_reverse_robots_missing_cdn_cgi_is_rejected_in_temp_copy(self) -> None:
        real_text = (DIST / "robots.txt").read_text(encoding="utf-8")
        validate_robots(real_text)
        tmp = self._temp_copy("robots.txt")
        mutated = tmp.read_text(encoding="utf-8").replace("Disallow: /cdn-cgi/\n", "", 1)
        tmp.write_text(mutated, encoding="utf-8")
        with self.assertRaises(GateError) as ctx:
            validate_robots(tmp.read_text(encoding="utf-8"))
        self.assertIn("/cdn-cgi/", str(ctx.exception))
        validate_robots((DIST / "robots.txt").read_text(encoding="utf-8"))

    def test_10_reverse_jargon_or_cjk_injection_is_rejected_in_temp_copy(self) -> None:
        real_text = (DIST / "index.html").read_text(encoding="utf-8")
        validate_content_text(real_text, "index.html")
        tmp = self._temp_copy("index.html")
        mutated = tmp.read_text(encoding="utf-8").replace("</main>", "<p>coverage gap 中文 test</p></main>", 1)
        tmp.write_text(mutated, encoding="utf-8")
        hits = scan_disallowed(tmp.read_text(encoding="utf-8"))
        self.assertTrue(any(h["kind"] == "term" for h in hits), "injected jargon was not detected")
        self.assertTrue(any(h["kind"] == "cjk" for h in hits), "injected CJK was not detected")
        with self.assertRaises(GateError):
            validate_content_text(tmp.read_text(encoding="utf-8"), "index.html")
        validate_content_text((DIST / "index.html").read_text(encoding="utf-8"), "index.html")

    # 11. Article grammar before NLC/IMLC + exact NLC detail question wording
    def test_11_no_wrong_indefinite_article_before_nlc_imlc(self) -> None:
        pattern = re.compile(r"\b[Aa]\s+(?:NLC|IMLC)\b")
        suffixes = {".html", ".js", ".txt", ".xml"}
        hits: list[tuple[str, str, str]] = []
        scanned = 0
        for path in sorted(DIST.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in suffixes:
                continue
            scanned += 1
            text = path.read_text(encoding="utf-8", errors="replace")
            for m in pattern.finditer(text):
                rel = str(path.relative_to(DIST)).replace("\\", "/")
                ctx = text[max(0, m.start() - 40):m.end() + 50].replace("\n", " ")
                hits.append((rel, m.group(0), ctx))
        self.assertGreater(scanned, 370)
        self.assertEqual(hits, [], f"wrong indefinite article before NLC/IMLC: {hits[:8]}")
        for st in STATES:
            rel = f"compacts/nlc/{st['slug']}/index.html"
            raw = (DIST / rel).read_text(encoding="utf-8")
            expected = f"Is {st['name']} an NLC state?"
            self.assertIn(f"<title>{expected} ", raw, rel)
            self.assertIn(f"<h1>{expected}</h1>", raw, rel)
            self.assertIn(f'content="{expected} ', raw, rel)
            self.assertIn(f'"name":"{expected} ', raw, rel)
            self.assertNotIn('"@type":"FAQPage"', raw, rel)

    # 12. IMLC non-SPL states (Hawaii, Vermont) guidance and checker guard
    def test_12_imlc_non_spl_states_guidance(self) -> None:
        js = (DIST / "assets/checker.js").read_text(encoding="utf-8")
        self.assertIn('special_role === "non_spl_member"', js)
        self.assertIn('route_type === "independent_application_no_endorsement"', js)
        self.assertIn("Within the IMLC,", js)
        self.assertNotIn("only through the IMLC", js)
        self.assertNotIn("licenses only through", js)
        self.assertIn("does not offer licensure by endorsement", js)
        self.assertIn("cannot serve as your State of Principal License", js)
        for slug, name in (("hawaii", "Hawaii"), ("vermont", "Vermont")):
            rel = f"compacts/imlc/{slug}/index.html"
            raw = (DIST / rel).read_text(encoding="utf-8")
            text = html_unescape(raw)
            page = self.pages[rel]
            self.assertNotIn("only through the IMLC", raw, rel)
            self.assertNotIn("issues licenses only through the compact", raw, rel)
            self.assertNotIn("(Licenses Only)", raw, rel)
            self.assertNotIn("processes applications and issues licenses", raw, rel)
            self.assertIn("non-SPL", raw, rel)
            self.assertIn("cannot serve as", raw, rel)
            self.assertIn("State of Principal License", raw, rel)
            self.assertIn("Within the IMLC,", text, rel)
            self.assertIn(
                f"Within the IMLC, {name} can issue a license but cannot serve as your State of Principal License",
                text,
                rel,
            )
            self.assertIn("independent traditional application pathway", text, rel)
            self.assertIn("the IMLC is not the only route to a state license", text, rel)
            self.assertIn("Practice Pathway — IMLC Non-SPL Member", raw, rel)
            self.assertIn("non-SPL", page.metas.get("description", ""), f"{rel}: meta description")
            self.assertIn("non-SPL", "".join(page.jsonld_raw), f"{rel}: JSON-LD")
        # Active SPL-eligible IMLC states still use the standard active pathway wording.
        active_spl = next(
            r for r in RECORDS
            if r["compact_slug"] == "imlc" and r["status"] == "active" and r.get("special_role") != "non_spl_member"
        )
        raw = (DIST / f"compacts/imlc/{active_spl['state_slug']}/index.html").read_text(encoding="utf-8")
        self.assertIn(f"Practice Pathway — IMLC Active", raw)
        self.assertNotIn("Practice Pathway — IMLC Non-SPL Member", raw)

    # 13. Status sw-*/seg-* classes in HTML all resolve to background colors in CSS
    def test_13_status_color_classes_css_parity(self) -> None:
        css = (DIST / "assets/site.css").read_text(encoding="utf-8")
        flat_css = re.sub(r"\s+", " ", css)
        self.assertRegex(flat_css, r"--pending:\s*#4f46e5")
        expected = {
            "sw-active", "sw-implementing", "sw-pending_legislation", "sw-not_member",
            "seg-active", "seg-implementing", "seg-pending_legislation", "seg-not_member",
        }
        used_sw_seg: set[str] = set()
        for rel in ("index.html", "compacts/nlc/index.html", "compacts/social-work/index.html"):
            raw = (DIST / rel).read_text(encoding="utf-8")
            for m in re.finditer(r'class="([^"]*)"', raw):
                for cls in m.group(1).split():
                    if cls.startswith(("sw-", "seg-")):
                        used_sw_seg.add(cls)
        self.assertTrue(expected <= used_sw_seg, f"missing status sw/seg classes in HTML: {sorted(expected - used_sw_seg)}")
        for cls in sorted(used_sw_seg):
            rule = re.search(r"\." + re.escape(cls) + r"\s*\{([^}]*)\}", css)
            self.assertIsNotNone(rule, f"CSS missing rule for .{cls}")
            body = rule.group(1)
            self.assertRegex(body, r"background(?:-color)?\s*:", f".{cls} has no background definition")
            if cls.endswith("pending_legislation"):
                self.assertIn("var(--pending)", body, f".{cls} must use var(--pending)")
        # No status-prefixed class token used in generated HTML may be missing from CSS.
        prefixes = ("sw-", "seg-", "s-", "c-", "badge-", "status-")
        all_used: set[str] = set()
        for path in DIST.rglob("*.html"):
            raw = path.read_text(encoding="utf-8")
            for m in re.finditer(r'class="([^"]*)"', raw):
                for cls in m.group(1).split():
                    if cls.startswith(prefixes):
                        all_used.add(cls)
        missing = [cls for cls in sorted(all_used) if not re.search(r"\." + re.escape(cls) + r"(?![\w-])", css)]
        self.assertEqual(missing, [], f"HTML status classes without CSS definitions: {missing}")

    # 14. State board record rendering on 26 detail pages, 6 state pages, and exports
    def test_14_endorsement_rendering_state_tables_and_pricing_sample(self) -> None:
        records = json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))["records"]
        self.assertEqual(len(records), 26)
        for e in records:
            rel = f"compacts/{e['compact_slug']}/{e['state_slug']}/index.html"
            raw = (DIST / rel).read_text(encoding="utf-8")
            text = html_unescape(raw)
            no_end = e.get("route_type") == "independent_application_no_endorsement"
            rt = e.get("route_type")
            rec = RECORD_BY[(e["compact_slug"], e["state_code"])]
            validate_route_type_page(e, raw, text)
            if no_end:
                self.assertIn("Verified state licensing board and application requirements", raw, rel)
                self.assertNotIn("Verified state licensing board and endorsement fees", raw, rel)
                self.assertIn("Applying for a Texas LPC license from another state", text, rel)
                self.assertIn("Review Texas LPC requirements", text, rel)
                self.assertNotIn("License by Endorsement Path", raw, rel)
                self.assertNotIn("Get the Playbook", text, rel)
            elif rt == "endorsement":
                self.assertIn("Verified state licensing board and endorsement fees", raw, rel)
                self.assertNotIn("State License Application", raw, rel)
                self.assertNotIn("Verified state licensing board and state application requirements", raw, rel)
                if rec["status"] == "not_member":
                    self.assertIn("License by Endorsement Path", text, rel)
                else:
                    self.assertIn("Current Single-State Licensure Path", text, rel)
            else:
                self.assertEqual(rt, "single_state_application", rel)
                self.assertIn("Verified state licensing board and state application requirements", raw, rel)
                self.assertNotIn("Verified state licensing board and endorsement fees", raw, rel)
                self.assertNotIn("License by Endorsement Path", raw, rel)
                self.assertNotIn("apply for a single-state license by endorsement", text.lower(), rel)
                if rec["status"] == "not_member":
                    self.assertIn("State License Application", text, rel)
                else:
                    self.assertIn("Current Single-State Licensure Path", text, rel)
                if e.get("endorsement_provision"):
                    self.assertIn(e["endorsement_provision"]["label"], text, rel)
                    self.assertIn(e["endorsement_provision"]["summary"], text, rel)
                else:
                    self.assertNotIn("Conditional licensure by endorsement", raw, rel)
            self.assertIn(e["board_name"], text, rel)
            self.assertIn(e["board_url"], text, rel)
            self.assertIn(e["endorsement_url"], text, rel)
            self.assertIn(e["fee_note"], text, rel)
            self.assertIn(e["fingerprint_or_background_note"], text, rel)
            self.assertIn(e["summary"], text, rel)
            self.assertIn(e["evidence"]["verbatim_quote"], text, rel)
            self.assertIn(e["evidence"]["source_url"], text, rel)
            if e["application_fee_usd"] is None:
                self.assertIn("Not published", text, rel)
        per_state = {"california": 6, "new-york": 6, "florida": 3, "illinois": 4, "massachusetts": 6, "texas": 1}
        entry_labels = {
            "application": "Official application page",
            "requirements": "Official license requirements page",
            "fee_schedule": "Official fee schedule",
        }
        for slug, count in per_state.items():
            raw = (DIST / f"states/{slug}/index.html").read_text(encoding="utf-8")
            state_records = [e for e in records if e["state_slug"] == slug]
            self.assertEqual(len(state_records), count, slug)
            all_endorsement = all(e["route_type"] == "endorsement" for e in state_records)
            if slug == "texas":
                self.assertIn("Verified state licensing boards &amp; application requirements", raw, slug)
                self.assertIn("bhec.texas.gov", raw, slug)
                self.assertIn("Texas does not offer licensure by endorsement for LPCs", html_unescape(raw), slug)
            elif all_endorsement:
                self.assertIn("Verified state licensing boards &amp; endorsement fees", raw, slug)
            else:
                self.assertIn("Verified state licensing boards &amp; application requirements", raw, slug)
                self.assertNotIn("Verified state licensing boards &amp; endorsement fees", raw, slug)
            for entry_type, label in entry_labels.items():
                expected = sum(1 for e in state_records if e["entry_type"] == entry_type)
                if expected:
                    self.assertGreaterEqual(raw.count(label), expected, f"{slug}: missing {label} x{expected}")
                else:
                    self.assertNotIn(label, raw, f"{slug}: unexpected {label}")
            self.assertIn("Not published" if slug in ("illinois", "massachusetts", "texas") else "$", raw, slug)
            self.assertEqual(raw.count("<tfoot"), 0, slug)
        # default pricing page: free 1-row executable checklist sample + focused $39 Playbook; no payment form
        pricing = (DIST / "pricing/index.html").read_text(encoding="utf-8")
        pricing_text = html_unescape(pricing)
        self.assertIn("4 real checklist rows, fully expanded.", pricing_text)
        self.assertIn("Free 4-row executable checklist sample below", pricing_text)
        self.assertIn("Fingerprint Submission — California RN Endorsement", pricing_text)
        self.assertIn("California Board of Registered Nursing", pricing_text)
        self.assertIn("$350", pricing_text)
        self.assertNotIn("<form", pricing.lower())
        checkout = configured_checkout_urls()
        if checkout.get("playbook"):
            self.assertRegex(
                pricing_text,
                r'<a[^>]+href="https://[^"]+"[^>]*target="_blank"[^>]*rel="noopener"',
                "configured pricing page must render external checkout links",
            )
        else:
            self.assertIn("Purchase temporarily unavailable", pricing_text)
        self.assertIn("$39 one-time purchase. Board fees are separate. This guide does not determine eligibility or guarantee approval.", pricing_text)
        self.assertIn('href="#supported-scope"', pricing)
        self.assertIn('href="/terms/#refund-policy"', pricing)
        # dataset + llms advertise endorsements exports
        dataset = (DIST / "dataset/index.html").read_text(encoding="utf-8")
        self.assertIn("endorsements.csv", dataset)
        self.assertIn("endorsements.json", dataset)
        llms = (DIST / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("endorsements.csv", llms)
        self.assertIn("endorsements.json", llms)
        self.assertIn("26 verified state board licensing records", llms)
        self.assertIn("Texas does not offer licensure by endorsement for LPCs", llms)
        self.assertIn("26 verified state board licensing records", html_unescape(dataset))

    # 15. Configurable checkout links: https accepted, http/javascript rejected, preview fallback
    def test_15_configurable_checkout_links(self) -> None:
        site_dir = str(ROOT / "site")
        if site_dir not in sys.path:
            sys.path.insert(0, site_dir)
        import build as site_build  # type: ignore
        keys = ("COMPACT_CHECKOUT_PLAYBOOK_URL", "COMPACT_CHECKOUT_ALERTS_URL", "COMPACT_B2B_INQUIRY_URL")
        saved = {k: os.environ.get(k) for k in keys}
        try:
            for k in keys:
                os.environ.pop(k, None)
            html0 = site_build.page_pricing()
            self.assertNotIn("<form", html0.lower())
            self.assertIn("Purchase temporarily unavailable", html0)
            self.assertIn("Purchase link temporarily unavailable in this build", html0)
            self.assertIn("aria-disabled=\"true\"", html0)
            for retired in ("Checkout opens soon", "Preview terms", "Billing preview", "One-time guide preview", "Early Access Preview"):
                self.assertNotIn(retired, html0)
            # invalid protocols are rejected
            self.assertIsNone(site_build.valid_checkout_url("http://pay.example.com/playbook"))
            self.assertIsNone(site_build.valid_checkout_url("javascript:alert(1)"))
            self.assertIsNone(site_build.valid_checkout_url("ftp://pay.example.com/x"))
            self.assertIsNone(site_build.valid_checkout_url("https://user:pass@pay.example.com/x"))
            valid = "https://checkout.example.com/playbook?src=compactindex"
            os.environ["COMPACT_CHECKOUT_PLAYBOOK_URL"] = valid
            os.environ["COMPACT_CHECKOUT_ALERTS_URL"] = "https://alerts.example.com/subscribe"
            os.environ["COMPACT_B2B_INQUIRY_URL"] = "https://data.example.com/contact"
            html1 = site_build.page_pricing()
            self.assertIn(f'href="{valid}" target="_blank" rel="noopener"', html1)
            self.assertNotIn('href="https://alerts.example.com/subscribe"', html1)
            self.assertNotIn("Subscribe to Alerts", html1)
            self.assertEqual(site_build.checkout_urls()["alerts"], "https://alerts.example.com/subscribe")
            self.assertIn('href="https://data.example.com/contact" target="_blank" rel="noopener"', html1)
            self.assertNotIn("<form", html1.lower())
            self.assertIn("Available now", html1)
            self.assertIn("$39 one-time purchase. Board fees are separate. This guide does not determine eligibility or guarantee approval.", html1)
            self.assertIn('href="#supported-scope"', html1)
            self.assertIn('href="/terms/#refund-policy"', html1)
            for retired in ("Checkout opens soon", "Preview terms", "Billing preview", "One-time guide preview", "Early Access Preview"):
                self.assertNotIn(retired, html1)
            home_html = site_build.page_home()
            self.assertIn(f'href="{valid}" target="_blank" rel="noopener"', home_html)
            # invalid env values are rejected and fall back to preview state
            os.environ["COMPACT_CHECKOUT_PLAYBOOK_URL"] = "http://insecure.example.com/pay"
            os.environ["COMPACT_CHECKOUT_ALERTS_URL"] = "javascript:alert(1)"
            os.environ["COMPACT_B2B_INQUIRY_URL"] = "http://insecure.example.com/b2b"
            html2 = site_build.page_pricing()
            self.assertNotIn("insecure.example.com", html2)
            self.assertNotIn("javascript:alert", html2)
            self.assertIn("Purchase temporarily unavailable", html2)
            self.assertIn("Purchase link temporarily unavailable in this build", html2)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    # 16. Cloudflare Pages CI configuration: wrangler.toml + workflow YAML, no plaintext secrets
    def test_16_wrangler_and_cloudflare_pages_workflow(self) -> None:
        wrangler_path = ROOT / "wrangler.toml"
        workflow_path = ROOT / ".github" / "workflows" / "deploy.yml"
        self.assertTrue(wrangler_path.is_file(), "wrangler.toml missing")
        self.assertTrue(workflow_path.is_file(), ".github/workflows/deploy.yml missing")
        try:
            import tomllib
            w = tomllib.loads(wrangler_path.read_text(encoding="utf-8"))
        except ImportError:  # pragma: no cover
            w = {}
            for line in wrangler_path.read_text(encoding="utf-8").splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    w[k.strip()] = v.strip().strip('"')
        self.assertEqual(w.get("name"), "compact-index")
        self.assertEqual(w.get("compatibility_date"), "2026-12-15")
        self.assertEqual(w.get("pages_build_output_dir"), "site/dist")
        yml = workflow_path.read_text(encoding="utf-8")
        self.assertNotIn("\t", yml, "workflow YAML must not contain tab indentation")
        try:
            import yaml  # type: ignore
            data = yaml.safe_load(yml)
            self.assertIsInstance(data, dict)
            triggers = data.get(True) if True in data else data.get("on")
            self.assertIn("push", triggers or {})
            self.assertIn("workflow_dispatch", triggers or {})
            jobs = data.get("jobs", {})
            self.assertIn("build-and-verify", jobs)
            self.assertIn("deploy-pages", jobs)
            build_job = jobs["build-and-verify"]
            deploy_job = jobs["deploy-pages"]
            self.assertIn("needs", deploy_job)
            self.assertIn("wrangler", str(deploy_job))
        except ImportError:
            build_job = deploy_job = {}
        for needle in (
            "python site/build.py",
            "python -B -X utf8 tools/run_ci_gates.py --ci",
            "requirements-ci.txt",
            "actions/setup-python@v6",
            "python-version: '3.13'",
            "COMPACT_SAME_AS_URLS",
            "COMPACT_DATASET_DOI_URL",
            "cloudflare/wrangler-action@v4",
            "pages deploy site/dist --project-name=compact-index",
            "secrets.CLOUDFLARE_API_TOKEN",
            "secrets.CLOUDFLARE_ACCOUNT_ID",
            "refs/heads/main",
            "COMPACT_CHECKOUT_PLAYBOOK_URL",
            "COMPACT_CHECKOUT_ALERTS_URL",
            "COMPACT_B2B_INQUIRY_URL",
            "group: deploy-pages",
            "cancel-in-progress: false",
            "python tools/indexnow.py 1000 --since-ref",
        ):
            self.assertIn(needle, yml, f"workflow missing {needle}")
        self.assertIn("needs: build-and-verify", yml)
        self.assertIn("workflow_dispatch", yml)
        # run_ci_gates.py covers the release/Playbook bundles + gates, so the
        # deploy workflow must not duplicate them after the final build.
        for dup in (
            "python tools/build_release_bundle.py",
            "python tools/build_playbook_product.py",
            "python tools/test_release_gates.py",
            "python tools/test_playbook_gates.py",
        ):
            self.assertNotIn(dup, yml, f"deploy.yml should not re-run {dup} after run_ci_gates.py")
        self.assertGreaterEqual(
            yml.count("COMPACT_JOBS_MODE: ${{ steps.jobs_mode.outputs.mode }}"), 4,
            "final build, commerce gate, static gates and link check must all receive the validated jobs mode",
        )
        runner = (ROOT / "tools" / "run_ci_gates.py").read_text(encoding="utf-8")
        for needle in (
            "tools/test_data_gates.py",
            "--ci",
            "tools/test_gates.py",
            "tools/check_links.py",
            "tools/build_release_bundle.py",
            "tools/test_release_gates.py",
            "site/build.py",
            "tools/production_commerce_gate.py",
            "tools/jobs/tests/js_harness.js",
            "tools/jobs/tests/test_m52_function.js",
            "tools/checker_regression.js",
            "tools.test_policy_freshness",
            "--ci",
            "tools/fixtures/m2_jobs/",
            "requires gitignored local archive .tmp/raw/manifest.json",
        ):
            self.assertIn(needle, runner, f"run_ci_gates.py missing {needle}")
        skipped_block = runner[
            runner.index("CI_SKIPPED = {") : runner.index("}", runner.index("CI_SKIPPED = {"))
        ]
        self.assertIn('"Quote verification"', skipped_block)
        self.assertNotIn("M2 jobs", skipped_block)
        self.assertNotIn("data/jobs/published/remote-rn.json", runner)
        pr_ci = (ROOT / ".github" / "workflows" / "pr-ci.yml").read_text(encoding="utf-8")
        self.assertIn("requirements-ci.txt", pr_ci)
        self.assertIn("python -B -X utf8 tools/run_ci_gates.py --ci", pr_ci)
        req = (ROOT / "requirements-ci.txt").read_text(encoding="utf-8")
        for pin in ("curl_cffi==0.17.0", "beautifulsoup4==4.15.0", "lxml==6.2.1", "pypdf==6.13.2"):
            self.assertIn(pin, req, f"requirements-ci.txt missing {pin}")
        # No plaintext credentials or token-like values in config files
        for path in (wrangler_path, workflow_path):
            txt = path.read_text(encoding="utf-8")
            self.assertNotRegex(txt, r"apiToken\s*:\s*['\"]?[A-Za-z0-9_-]{20,}", path.name)
            self.assertNotRegex(txt, r"CLOUDFLARE_API_TOKEN\s*=\s*['\"]?[A-Za-z0-9_-]{20,}", path.name)

    # 17. Regression gates: no raw schema field leaks in public copy, no duplicated pricing
    # footnote labels, and .cell-note explicitly wraps inside table cells.
    def test_17_no_schema_field_leaks_pricing_footnotes_and_cell_note_css(self) -> None:
        schema_names = (
            "application_fee_usd",
            "state_fee_usd",
            "special_role",
            "compact_slug",
            "state_code",
            "data_as_of",
        )
        # Non-/dataset/ HTML pages must never show raw schema field names.
        checked_pages = 0
        for rel in sorted(self.actual_html):
            if rel == "dataset/index.html" or rel.startswith("dataset/"):
                continue
            raw = (DIST / rel).read_text(encoding="utf-8")
            for name in schema_names:
                self.assertNotIn(
                    name,
                    raw,
                    f"{rel}: reader-facing page leaks raw schema field name {name!r}",
                )
            checked_pages += 1
        self.assertGreater(checked_pages, 370)

        # Reader-facing string fields in data/*.json must not leak raw schema names.
        reader_fields = ("fee_note", "note", "summary", "fingerprint_or_background_note")
        for path in sorted(DATA_DIR.glob("*.json")):
            payload = json.loads(path.read_text(encoding="utf-8"))

            def walk(obj: Any, trail: str = "") -> None:
                if isinstance(obj, dict):
                    for key, value in obj.items():
                        if key in reader_fields and isinstance(value, str):
                            for name in schema_names:
                                self.assertNotIn(
                                    name,
                                    value,
                                    f"{path.name}{trail}.{key} leaks raw schema name {name!r}: {value!r}",
                                )
                        else:
                            walk(value, f"{trail}.{key}")
                elif isinstance(obj, list):
                    for idx, item in enumerate(obj):
                        walk(item, f"{trail}[{idx}]")

            walk(payload)

        # Pricing page footnotes use live-sale wording, never duplicated prefixes or retired preview labels.
        pricing = (DIST / "pricing" / "index.html").read_text(encoding="utf-8")
        pricing_text = html_unescape(pricing)
        visible_text = re.sub(r"<[^>]+>", " ", pricing_text)
        self.assertNotIn("Checkout and billing: Checkout and billing:", pricing_text)
        self.assertNotIn("Billing: Billing:", pricing_text)
        checkout = configured_checkout_urls()
        if checkout.get("playbook"):
            self.assertIn("<strong>Checkout and billing:</strong> The Playbook button opens Creem's external checkout in a new tab.", pricing_text)
        else:
            self.assertIn("<strong>Checkout and billing:</strong> The Playbook purchase button is disabled because no checkout link is configured", pricing_text)
        self.assertIn("<strong>Billing:</strong> The only self-serve individual product currently offered is the $39 one-time State-to-State Licensure Playbook", pricing_text)
        self.assertEqual(pricing_text.count("Checkout and billing:"), 1)
        self.assertEqual(pricing_text.count("Billing:"), 1)
        for retired in ("Preview terms:", "Billing preview:", "Checkout opens soon", "One-time guide preview", "What “preview” means"):
            self.assertNotIn(retired, pricing_text, f"retired preview copy still on /pricing/: {retired}")
        self.assertNotIn("rel=noopener", visible_text, "visible page text must not explain rel=noopener")

        # Shipped stylesheet must explicitly wrap .cell-note even inside .fee-cell nowrap rows.
        css = (DIST / "assets" / "site.css").read_text(encoding="utf-8")
        note_rules = re.findall(r"\.cell-note\s*\{([^}]*)\}", css)
        self.assertTrue(note_rules, "site.css: no .cell-note rule found")
        self.assertTrue(
            any(re.search(r"white-space\s*:\s*normal", block) for block in note_rules),
            "site.css: .cell-note must explicitly declare white-space: normal",
        )
        self.assertTrue(
            any(re.search(r"overflow-wrap\s*:\s*break-word", block) for block in note_rules),
            "site.css: .cell-note must explicitly declare overflow-wrap: break-word",
        )

    # 18. Configurable Organization/Dataset sameAs and DOI schema with strict https validation
    def test_18_configurable_same_as_and_doi_schema(self) -> None:
        def jsonld_graph(html_text: str) -> list[dict]:
            nodes: list[dict] = []
            for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html_text, re.S):
                payload = json.loads(block)
                nodes.extend(payload.get("@graph", []))
            return nodes

        def org_node(html_text: str) -> dict:
            return next(n for n in jsonld_graph(html_text) if n.get("@type") == "Organization")

        def dataset_node(html_text: str) -> dict:
            return next(n for n in jsonld_graph(html_text) if n.get("@type") == "Dataset")

        release_note = "Open dataset release bundle v0.1.0 ready for Zenodo DOI, Hugging Face, and Kaggle distribution"
        # Note: site/dist may be built with real sameAs/DOI config in CI (GitHub
        # Variables), so default-state assertions are done against an explicit
        # dynamic render below that pops the relevant env keys, not against DIST.

        site_dir = str(ROOT / "site")
        if site_dir not in sys.path:
            sys.path.insert(0, site_dir)
        import build as site_build  # type: ignore
        keys = ("COMPACT_SAME_AS_URLS", "COMPACT_DATASET_DOI_URL")
        saved = {k: os.environ.get(k) for k in keys}
        urls = [
            "https://github.com/compact-index/compact-index/releases/tag/v0.1.0",
            "https://doi.org/10.5281/zenodo.1234567",
            "https://huggingface.co/datasets/compact-index/us-interstate-licensure-compacts",
            "https://www.kaggle.com/datasets/compact-index/us-interstate-licensure-compacts",
        ]
        doi = urls[1]
        try:
            for k in keys:
                os.environ.pop(k, None)
            self.assertIsNone(site_build.valid_entity_url("http://example.org/x"))
            self.assertIsNone(site_build.valid_entity_url("javascript:alert(1)"))
            self.assertIsNone(site_build.valid_entity_url("https://imlcc.org/"))
            self.assertIsNone(site_build.valid_entity_url("https://www.imlcc.org/data"))
            self.assertIsNone(site_build.valid_entity_url(""))
            self.assertEqual(site_build.valid_entity_url(urls[0]), urls[0])
            self.assertIsNone(site_build.valid_doi_url("https://example.org/10.5281/zenodo.1"))
            self.assertIsNone(site_build.valid_doi_url("http://doi.org/10.5281/zenodo.1234567"))
            self.assertEqual(site_build.valid_doi_url(doi), doi)
            # Default render: site.json sameAs is the own YouTube channel; no DOI identifier.
            default_dynamic_home = site_build.page_home()
            default_dynamic_ds = site_build.page_dataset()
            self.assertEqual(org_node(default_dynamic_home).get("sameAs"), ["https://www.youtube.com/@CompactIndex"])
            # Dataset.archive sameAs excludes the brand YouTube channel.
            self.assertNotIn("sameAs", dataset_node(default_dynamic_ds))
            self.assertNotIn("identifier", dataset_node(default_dynamic_ds))
            self.assertIn(release_note, html_unescape(default_dynamic_ds))

            # Configured valid https URLs: exact order on Organization.sameAs and Dataset.sameAs.
            os.environ["COMPACT_SAME_AS_URLS"] = ",".join(urls)
            os.environ["COMPACT_DATASET_DOI_URL"] = doi
            configured_home = site_build.page_home()
            configured_ds_html = site_build.page_dataset()
            self.assertEqual(org_node(configured_home).get("sameAs"), ["https://www.youtube.com/@CompactIndex", *urls])
            ds = dataset_node(configured_ds_html)
            self.assertEqual(ds.get("sameAs"), urls)
            self.assertEqual(ds.get("identifier"), {"@type": "PropertyValue", "propertyID": "DOI", "value": doi})
            self.assertIn("Formal citation and archive record", configured_ds_html)
            self.assertIn(f'href="{doi}" target="_blank" rel="noopener"', configured_ds_html)
            self.assertNotIn(release_note, html_unescape(configured_ds_html))

            # DOI is also derived from a doi.org item in sameAs when the DOI env var is unset.
            os.environ.pop("COMPACT_DATASET_DOI_URL", None)
            ds_from_same_as = dataset_node(site_build.page_dataset())
            self.assertEqual(ds_from_same_as.get("identifier"), {"@type": "PropertyValue", "propertyID": "DOI", "value": doi})

            # Explicit DOI env var overrides the sameAs DOI.
            override_doi = "https://doi.org/10.5281/zenodo.7654321"
            os.environ["COMPACT_DATASET_DOI_URL"] = override_doi
            ds_override = dataset_node(site_build.page_dataset())
            self.assertEqual(ds_override.get("identifier"), {"@type": "PropertyValue", "propertyID": "DOI", "value": override_doi})

            # Invalid URLs are rejected and never injected into JSON-LD or HTML.
            os.environ["COMPACT_SAME_AS_URLS"] = (
                "http://insecure.example.com/release,javascript:alert(1),https://imlcc.org/,"
                "https://www.imlcc.org/record,https://valid.example.org/release"
            )
            os.environ["COMPACT_DATASET_DOI_URL"] = "http://doi.org/10.5281/zenodo.1234567"
            filtered_home = site_build.page_home()
            filtered_ds_html = site_build.page_dataset()
            self.assertEqual(org_node(filtered_home).get("sameAs"), ["https://www.youtube.com/@CompactIndex", "https://valid.example.org/release"])
            filtered_ds = dataset_node(filtered_ds_html)
            self.assertEqual(filtered_ds.get("sameAs"), ["https://valid.example.org/release"])
            self.assertNotIn("identifier", filtered_ds)
            for bad in ("insecure.example.com", "javascript:alert", "imlcc.org"):
                self.assertNotIn(bad, filtered_home)
                self.assertNotIn(bad, filtered_ds_html)

            # All-invalid values fall back to the default release note with no sameAs key.
            os.environ["COMPACT_SAME_AS_URLS"] = "http://insecure.example.com/x,javascript:alert(1),https://imlcc.org/"
            os.environ["COMPACT_DATASET_DOI_URL"] = "javascript:alert(1)"
            clean_home = site_build.page_home()
            clean_ds_html = site_build.page_dataset()
            self.assertEqual(org_node(clean_home).get("sameAs"), ["https://www.youtube.com/@CompactIndex"])
            self.assertNotIn("sameAs", dataset_node(clean_ds_html))
            self.assertNotIn("identifier", dataset_node(clean_ds_html))
            self.assertIn(release_note, html_unescape(clean_ds_html))
            for bad in ("insecure.example.com", "javascript:alert", "imlcc.org"):
                self.assertNotIn(bad, clean_home)
                self.assertNotIn(bad, clean_ds_html)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    # 19. End-to-end: configured entity/DOI/checkout links pass check_links and
    # test_06 host gates in a temporary dist copy; wildcard/impostor fail there.
    def test_19_configured_links_pass_link_gates_and_unlisted_fail(self) -> None:
        site_dir = str(ROOT / "site")
        if site_dir not in sys.path:
            sys.path.insert(0, site_dir)
        import build as site_build  # type: ignore
        tools_dir = str(ROOT / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import check_links  # type: ignore

        env_keys = (
            "COMPACT_CHECKOUT_PLAYBOOK_URL",
            "COMPACT_CHECKOUT_ALERTS_URL",
            "COMPACT_B2B_INQUIRY_URL",
            "COMPACT_SAME_AS_URLS",
            "COMPACT_DATASET_DOI_URL",
        )
        saved = {k: os.environ.get(k) for k in env_keys}
        urls = [
            "https://github.com/compact-index/compact-index/releases/tag/v0.1.0",
            "https://doi.org/10.5281/zenodo.1234567",
            "https://huggingface.co/datasets/compact-index/us-interstate-licensure-compacts",
            "https://www.kaggle.com/datasets/compact-index/us-interstate-licensure-compacts",
        ]
        doi = urls[1]
        checkout_url = "https://checkout.example.com/playbook"
        allowed_configured = ("github.com", "doi.org", "huggingface.co", "kaggle.com", "checkout.example.com")
        real_before = {
            rel: (DIST / rel).read_bytes()
            for rel in ("index.html", "dataset/index.html")
        }
        try:
            for key in env_keys:
                os.environ.pop(key, None)
            os.environ["COMPACT_SAME_AS_URLS"] = ",".join(urls)
            os.environ["COMPACT_DATASET_DOI_URL"] = doi
            os.environ["COMPACT_CHECKOUT_PLAYBOOK_URL"] = checkout_url

            home_html = site_build.page_home()
            dataset_html = site_build.page_dataset()
            self.assertGreaterEqual(dataset_html.count(f'href="{doi}"'), 1)
            self.assertIn("github.com", dataset_html)
            self.assertIn("huggingface.co", dataset_html)
            self.assertIn("kaggle.com", dataset_html)
            self.assertIn(checkout_url, home_html)

            # Configured host sources and labels (never mislabeled as CC license).
            labels = check_links.configured_host_sources()
            self.assertEqual(labels.get("github.com"), "Archive")
            self.assertEqual(labels.get("doi.org"), "DOI")
            self.assertEqual(labels.get("huggingface.co"), "Entity")
            self.assertEqual(labels.get("kaggle.com"), "Entity")
            self.assertEqual(labels.get("checkout.example.com"), "Checkout")
            configured_set = configured_external_hosts()
            for host in allowed_configured:
                self.assertIn(host, configured_set)
                self.assertTrue(is_allowed_external_host(host), f"{host} should be allowed by test_06 logic")
            self.assertFalse(is_allowed_external_host("unlisted-example.org"))
            self.assertFalse(is_allowed_external_host("imlcc.org"))

            # data/site.json configured checkout/entity/DOI parsing + strict rejection.
            cfg_payload = {
                "monetization": {
                    "paid_products": [
                        {"checkout_url": "https://pay.example.com/playbook"},
                        {"checkout_url": "http://insecure.example.com/playbook"},
                        {"checkout_url": "https://user:pass@creds.example.com/playbook"},
                        {"checkout_url": "https://www.imlcc.org/pay"},
                        {"checkout_url": "https://wikipedia.org/wiki/Test"},
                    ],
                    "b2b_data": {"inquiry_url": "https://inquiry.example.com/contact"},
                },
                "entity_links": {
                    "same_as": [
                        "https://github.com/example/repo/releases/tag/v0.1.0",
                        "javascript:alert(1)",
                        "https://huggingface.co/datasets/example/ds",
                        "https://sub.imlcc.org/record",
                    ],
                    "doi": "https://doi.org/10.5281/zenodo.1234567",
                },
            }
            with tempfile.TemporaryDirectory() as cfg_tmp:
                cfg_path = Path(cfg_tmp) / "site.json"
                cfg_path.write_text(json.dumps(cfg_payload), encoding="utf-8")
                cfg_sources = check_links.configured_host_sources(cfg_path)
                self.assertEqual(cfg_sources.get("pay.example.com"), "Checkout")
                self.assertEqual(cfg_sources.get("inquiry.example.com"), "Checkout")
                self.assertEqual(cfg_sources.get("github.com"), "Archive")
                self.assertEqual(cfg_sources.get("huggingface.co"), "Entity")
                self.assertEqual(cfg_sources.get("doi.org"), "DOI")
                for bad_host in ("insecure.example.com", "creds.example.com", "imlcc.org", "wikipedia.org"):
                    self.assertNotIn(bad_host, cfg_sources)
                cfg_hosts = configured_external_hosts(cfg_path)
                for good_host in ("pay.example.com", "inquiry.example.com", "github.com", "huggingface.co", "doi.org"):
                    self.assertIn(good_host, cfg_hosts)
                for bad_host in ("insecure.example.com", "creds.example.com", "imlcc.org", "wikipedia.org"):
                    self.assertNotIn(bad_host, cfg_hosts)

            # End-to-end audit of a temporary dist built entirely under configured links.
            with tempfile.TemporaryDirectory() as tmp:
                temp_dist = Path(tmp) / "dist"
                real_dist = site_build.DIST
                sitemap_before = list(site_build.SITEMAP_ENTRIES)
                stats_before = dict(site_build.BUILD_STATS)
                page_copy_before = dict(site_build.PAGE_COPY)
                try:
                    site_build.DIST = temp_dist
                    site_build.build()
                finally:
                    site_build.DIST = real_dist
                    site_build.SITEMAP_ENTRIES[:] = sitemap_before
                    site_build.BUILD_STATS.clear()
                    site_build.BUILD_STATS.update(stats_before)
                    site_build.PAGE_COPY.clear()
                    site_build.PAGE_COPY.update(page_copy_before)
                rc, report = check_links.run_audit(temp_dist, emit=False)
                self.assertEqual(rc, 0, f"configured temp dist should PASS: {report.get('bad_external')}")
                self.assertTrue(report["ok"])
                for host in allowed_configured:
                    self.assertIn(host, report["external_by_host"], f"{host} missing from audit report")
                    self.assertNotEqual(report["host_labels"].get(host), "CC license", f"{host} mislabeled as CC license")
                self.assertEqual(report["host_labels"].get("github.com"), "Archive")
                self.assertEqual(report["host_labels"].get("doi.org"), "DOI")
                self.assertEqual(report["host_labels"].get("checkout.example.com"), "Checkout")
                # run_audit must not mutate module-level allow lists.
                self.assertNotIn("github.com", check_links.ALLOWED_EXTERNAL_HOSTS)
                self.assertNotIn("github.com", check_links.OFFICIAL_HOSTS)

                dataset_path = temp_dist / "dataset" / "index.html"
                for bad_url, bad_host in (
                    ("https://unlisted-example.org/x", "unlisted-example.org"),
                    ("https://imlcc.org/x", "imlcc.org"),
                ):
                    injected = dataset_html.replace("</main>", f'<p><a href="{bad_url}">bad</a></p></main>')
                    self.assertNotEqual(injected, dataset_html)
                    dataset_path.write_text(injected, encoding="utf-8")
                    rc_bad, report_bad = check_links.run_audit(temp_dist, emit=False)
                    self.assertNotEqual(rc_bad, 0, f"injected {bad_host} must FAIL check_links")
                    self.assertFalse(report_bad["ok"])
                    self.assertTrue(
                        any(bad_host in item for item in report_bad["bad_external"]),
                        report_bad["bad_external"],
                    )
                    self.assertFalse(is_allowed_external_host(bad_host))
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

        # Real site/dist stayed untouched by this test (byte-for-byte identical).
        for rel, expected in real_before.items():
            self.assertEqual((DIST / rel).read_bytes(), expected, f"real site/dist/{rel} was modified")
        real_dataset = (DIST / "dataset" / "index.html").read_text(encoding="utf-8")
        # Test-only values must never leak into the real dist regardless of config state.
        for leaked in ("github.com/compact-index/compact-index", "checkout.example.com", "unlisted-example.org", doi):
            self.assertNotIn(leaked, real_dataset)
        # The real dist may be built either unconfigured (default local build) or
        # configured (CI with GitHub Variables). Assert the matching expected state.
        if '"sameAs"' in real_dataset:
            self.assertNotIn("Open dataset release bundle v0.1.0 ready for Zenodo DOI, Hugging Face, and Kaggle distribution", real_dataset)
            self.assertIn("Formal citation and archive record", real_dataset)
        else:
            self.assertIn("Open dataset release bundle v0.1.0 ready for Zenodo DOI, Hugging Face, and Kaggle distribution", real_dataset)

    # 20. Terms page, site-wide footer support entry and zero personal email leaks
    def test_20_terms_page_footer_support_and_no_personal_email(self) -> None:
        terms_path = DIST / "terms" / "index.html"
        self.assertTrue(terms_path.is_file(), "/terms/ page missing")
        terms = html_unescape(terms_path.read_text(encoding="utf-8"))
        for heading in (
            "Terms of Use", "Independent Reference Disclaimer", "Privacy Policy",
            "Digital Products", "Refund Policy", "Contact", "Support",
        ):
            self.assertIn(heading, terms, f"/terms/ missing section heading: {heading}")
        self.assertIn("mailto:support@compactindex.com", terms)
        self.assertIn("Cloudflare Web Analytics is enabled on the production site", terms)
        self.assertIn("without cookies and without tracking visitors across other websites", terms)
        self.assertIn("aggregate web analytics enabled on the production site", terms)
        self.assertNotIn("has not confirmed in this release", terms)
        self.assertNotIn("only if enabled in production", terms)
        self.assertIn("$39", terms)
        self.assertNotIn("$99", terms)
        self.assertIn("14 days", terms)
        self.assertNotIn("$49/year", terms)
        self.assertNotRegex(terms, r"\bcompactindex\.org\b")
        # Terms page is in the route set, sitemap and has unique contract metadata.
        self.assertIn("terms/index.html", self.rels)
        self.assertIn("terms/index.html", self.actual_html)
        sitemap_text = (DIST / "sitemap.xml").read_text(encoding="utf-8")
        self.assertIn(SITE_URL + "/terms/", sitemap_text)
        # Footer exposes a clear /terms/ link and the support address on every HTML page.
        for rel in self.actual_html:
            page_text = html_unescape((DIST / rel).read_text(encoding="utf-8"))
            self.assertIn('href="/terms/"', page_text, f"{rel}: footer /terms/ link missing")
            self.assertIn("mailto:support@compactindex.com", page_text, f"{rel}: support email missing")
            self.assertNotIn(PERSONAL_EMAIL, page_text, f"{rel}: personal gmail leaked")
        # Pricing page terms area links through to /terms/ and the support address.
        pricing = html_unescape((DIST / "pricing" / "index.html").read_text(encoding="utf-8"))
        self.assertIn('href="/terms/"', pricing)
        self.assertIn("mailto:support@compactindex.com", pricing)
        self.assertNotIn(PERSONAL_EMAIL, pricing)
        # Repo-level source must not carry the personal address anywhere public.
        for src in sorted(list(ROOT.glob("site/*.py")) + list((ROOT / "tools").glob("*.py")) + list((ROOT / "data").glob("*.json"))):
            self.assertNotIn(PERSONAL_EMAIL, src.read_text(encoding="utf-8"), f"{src.name}: personal gmail leaked in source")

    # 21. Checker same-state neutral result, partial URL prefill, and 15,606-combo regression
    def test_21_checker_same_state_partial_prefill_and_15606_matrix(self) -> None:
        js = (DIST / "assets/checker.js").read_text(encoding="utf-8")
        for needle in (
            'type: "same_state"',
            "Same state selected",
            "res-same_state",
            'params.get("compact")',
            'params.get("home")',
            'params.get("target")',
            "hasCompact && hasHome && hasTarget",
            "hasCompact && hasTarget && !hasHome",
            "Select your home state",
        ):
            self.assertIn(needle, js, f"checker.js missing {needle!r}")
        forever_yes = re.search(r'if \(h\.code === t\.code\)\s*\{\s*return \{\s*type://s*"yes"', js)
        self.assertIsNone(forever_yes, "same-state branch must not return yes")
        home_html = (DIST / "index.html").read_text(encoding="utf-8")
        self.assertIn('<option value="">Select a compact...</option>', home_html)
        self.assertIn('<option value="">Select your home state...</option>', home_html)
        self.assertIn('<option value="">Select a target state...</option>', home_html)
        self.assertNotIn('<option value="TX" selected>', home_html)
        self.assertNotIn('<option value="CA" selected>', home_html)
        self.assertNotIn('s["code"] == "TX"', (ROOT / "site" / "build.py").read_text(encoding="utf-8"))
        # Detail pages link to the checker with compact + target prefilled (never home=TX).
        for c in COMPACTS:
            for st in STATES:
                rel = f"compacts/{c['slug']}/{st['slug']}/index.html"
                raw = (DIST / rel).read_text(encoding="utf-8")
                self.assertIn(f"/tools/checker/?compact={c['slug']}&amp;target={st['code']}", raw, rel)
                self.assertIn("Check from my state", raw, rel)
                self.assertNotIn(f"/tools/checker/?compact={c['slug']}&amp;home=TX", raw, rel)

        checker = json.loads((DIST / "assets/data/checker.json").read_text(encoding="utf-8"))
        compacts = {c["slug"]: c for c in checker["compacts"]}
        state_codes = [st["code"] for st in checker["states"]]
        records: dict[tuple[str, str], dict[str, Any]] = {}
        for r in checker["records"]:
            records[(r["compact_slug"], r["state_code"])] = {
                "code": r["state_code"],
                "name": r["state_name"],
                "state_slug": r["state_slug"],
                "status": r["status"],
                "special_role": r.get("special_role"),
                "route_type": r.get("route_type"),
                "entry_type": r.get("entry_type"),
                "board_name": r.get("board_name"),
                "endorsement_url": r.get("endorsement_url"),
            }
        self.assertEqual(len(compacts), 6)
        self.assertEqual(len(state_codes), 51)
        self.assertEqual(len(records), 306)

        total = same_state_total = cross_total = 0
        type_counts: Counter[str] = Counter()
        for slug, compact in sorted(compacts.items()):
            for hcode in state_codes:
                for tcode in state_codes:
                    total += 1
                    res = simulate_checker_result(compact, records[(slug, hcode)], records[(slug, tcode)])
                    if hcode == tcode:
                        same_state_total += 1
                        self.assertEqual(res["type"], "same_state", f"{slug} {hcode}->{tcode}")
                    else:
                        cross_total += 1
                        self.assertIn(res["type"], {"yes", "no", "not-yet"}, f"{slug} {hcode}->{tcode}: {res}")
                    type_counts[res["type"]] += 1
        self.assertEqual(total, 15606)
        self.assertEqual(same_state_total, 306)
        self.assertEqual(cross_total, 15300)
        self.assertEqual(type_counts["same_state"], 306)
        self.assertNotIn("yes", {k for k in type_counts if k == "same_state"})

        def result(slug: str, hcode: str, tcode: str) -> dict[str, Any]:
            return simulate_checker_result(compacts[slug], records[(slug, hcode)], records[(slug, tcode)])

        self.assertEqual(result("nlc", "TX", "CA")["type"], "no")
        self.assertEqual(result("nlc", "TX", "FL")["type"], "yes")
        self.assertEqual(result("psypact", "NY", "FL")["type"], "not-yet")
        # Direction: Texas home state must never offer the Texas BHEC link as the target entry.
        tx_co = result("counseling", "TX", "CO")
        self.assertEqual(tx_co["type"], "no")
        self.assertEqual(tx_co["branch"], "home-lpc-no-endorsement")
        self.assertEqual(tx_co["target_url"], "/compacts/counseling/colorado/")
        self.assertNotIn("bhec.texas.gov", tx_co["target_url"])
        tx_ca = result("counseling", "TX", "CA")
        self.assertEqual(tx_ca["type"], "no")
        self.assertEqual(tx_ca["branch"], "home-lpc-no-endorsement")
        self.assertIn("bbs.ca.gov", tx_ca["target_url"])
        self.assertNotIn("bhec.texas.gov", tx_ca["target_url"])
        # Direction: destination Texas keeps the no-endorsement notice and BHEC entry.
        co_tx = result("counseling", "CO", "TX")
        self.assertEqual(co_tx["type"], "no")
        self.assertEqual(co_tx["branch"], "target-lpc-no-endorsement")
        self.assertIn("bhec.texas.gov", co_tx["endorsement_url"])
        ca_tx = result("counseling", "CA", "TX")
        self.assertEqual(ca_tx["branch"], "target-lpc-no-endorsement")
        self.assertIn("bhec.texas.gov", ca_tx["endorsement_url"])
        # Reversal guard: home and target branches must differ for the same pair.
        self.assertNotEqual(tx_co["branch"], co_tx["branch"])
        self.assertEqual(result("social-work", "TX", "TX")["type"], "same_state")
        self.assertEqual(result("social-work", "OH", "FL")["type"], "not-yet")
        hi_wa = result("imlc", "HI", "WA")
        self.assertEqual(hi_wa["type"], "no")
        self.assertEqual(hi_wa["branch"], "imlc-non-spl-home")
        tx_hi = result("imlc", "TX", "HI")
        self.assertEqual(tx_hi["type"], "yes")
        self.assertTrue(tx_hi["target_non_spl"])
        print(
            f"CHECKER_MATRIX total={total} same_state={same_state_total} cross={cross_total} "
            f"types={dict(sorted(type_counts.items()))}"
        )

    # 22. /changes/ split and Atom feed updates never carry future dates
    def test_22_changes_future_dates_and_atom_updates(self) -> None:
        as_of = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))["data_as_of"]
        self.assertEqual(as_of, "2027-01-01")
        changes_doc = json.loads((DATA_DIR / "changes.json").read_text(encoding="utf-8"))["changes"]
        self.assertEqual(len(changes_doc), 15)
        future = [ch for ch in changes_doc if ch["date"] > as_of]
        confirmed = [ch for ch in changes_doc if ch["date"] <= as_of]
        self.assertEqual(future, [], "no future scheduled milestones remain after the January 1, 2027 effective date")
        self.assertEqual(len(confirmed), 15)
        changes_html = (DIST / "changes" / "index.html").read_text(encoding="utf-8")
        for heading in ("Confirmed Official Changes", "Confirmed milestone"):
            self.assertIn(heading, changes_html)
        self.assertNotIn("Upcoming Scheduled Milestones", changes_html)
        self.assertNotIn('data-change-section="upcoming"', changes_html)
        for new_id in ("chg-013", "chg-015"):
            self.assertIn(f'id="{new_id}"', changes_html)
            self.assertIn(f'id="{new_id}" data-compact', changes_html)
        for ch in confirmed:
            self.assertIn(f'id="{ch["id"]}"', changes_html, ch["id"])
        self.assertIn("New Mexico begins processing IMLC applications on January 1, 2027", changes_html)
        self.assertIn("PSYPACT APIT fee rises to $200 and TAP fee rises to $125 on January 1, 2027", changes_html)

        atom = {"a": "http://www.w3.org/2005/Atom"}
        feed = ET.parse(DIST / "changes/feed.xml").getroot()
        feed_updated = feed.find("a:updated", atom).text or ""
        self.assertLessEqual(feed_updated[:10], as_of, f"top-level updated is in the future: {feed_updated}")
        entries = feed.findall("a:entry", atom)
        self.assertEqual(len(entries), len(changes_doc))
        titles = []
        for entry in entries:
            updated = entry.find("a:updated", atom).text or ""
            self.assertLessEqual(updated[:10], as_of, f"entry updated is in the future: {updated}")
            self.assertGreaterEqual(updated[:10], "2024-01-01", updated)
            titles.append(entry.find("a:title", atom).text or "")
        self.assertIn("New Mexico begins processing IMLC applications on January 1, 2027", titles)
        self.assertIn("PSYPACT APIT fee rises to $200 and TAP fee rises to $125 on January 1, 2027", titles)
        feed_text = (DIST / "changes" / "feed.xml").read_text(encoding="utf-8")
        self.assertIn("chg-013", feed_text)
        self.assertIn("chg-015", feed_text)
        self.assertNotIn("Scheduled / not yet confirmed", feed_text)
        self.assertFalse(any(tag > as_of for tag in [(m.group(1)) for m in re.finditer(r"<updated>(\d{4}-\d{2}-\d{2})T", feed_text)]))

    # 23. _headers resolves to exactly one Cache-Control per asset path
    def test_23_headers_single_cache_control_per_asset(self) -> None:
        text = (DIST / "_headers").read_text(encoding="utf-8")
        blocks = parse_headers(text)
        self.assertNotIn("/assets/*", blocks, "broad /assets/* rule overlaps /assets/data/*")
        self.assertIn("/assets/data/*", blocks)

        def matches(pattern: str, path: str) -> bool:
            if pattern == "/*":
                return True
            if "*" in pattern:
                regex = "^" + re.escape(pattern).replace(r"\*", ".*") + "$"
                return re.match(regex, path) is not None
            return pattern == path

        expected = {
            "/assets/data/checker.json": "public, max-age=300",
            "/assets/data/compact-states.csv": "public, max-age=300",
            "/assets/site.css": "public, max-age=3600",
            "/assets/checker.js": "public, max-age=3600",
            "/assets/favicon.svg": "public, max-age=3600",
            "/assets/og-default.png": "public, max-age=3600",
        }
        for path, cache_value in expected.items():
            matched_cc = [
                headers["cache-control"].strip().lower()
                for pattern, headers in blocks.items()
                if matches(pattern, path) and "cache-control" in headers
            ]
            self.assertEqual(len(matched_cc), 1, f"{path}: expected exactly one Cache-Control, got {matched_cc}")
            self.assertEqual(matched_cc[0], cache_value, path)
            matched_blocks = [pattern for pattern in blocks if matches(pattern, path)]
            if path.startswith("/assets/data/"):
                self.assertIn("/assets/data/*", matched_blocks)
                self.assertEqual(blocks["/assets/data/*"].get("x-robots-tag", "").lower(), "noindex, nofollow")

    # 24. Non-member fee label, active PT fee breakdown, and dynamic date context
    def test_24_fee_labels_pt_fee_breakdown_and_dynamic_dates(self) -> None:
        ca = (DIST / "compacts" / "nlc" / "california" / "index.html").read_text(encoding="utf-8")
        ca_text = html_unescape(ca)
        self.assertIn("NLC fee", ca_text)
        self.assertIn("Not applicable", ca_text)
        self.assertNotIn("State fee", ca_text)
        self.assertIn("$350", ca_text)
        self.assertIn("$49", ca_text)
        self.assertNotIn("$399", ca_text)
        self.assertIn("Registered Nurse Endorsement Application", ca_text)

        pt = html_unescape((DIST / "compacts" / "pt" / "texas" / "index.html").read_text(encoding="utf-8"))
        for token in (
            "Verified PT Compact fee breakdown",
            "$45 per compact privilege",
            "$50",
            "$95",
            "PT Compact Commission fee",
            "Texas state CP fee",
            "jurisprudence exam",
        ):
            self.assertIn(token, pt)

        build_src = (ROOT / "site" / "build.py").read_text(encoding="utf-8")
        self.assertNotIn("December 15, 2026", build_src)
        self.assertNotIn("2026", build_src, "site/build.py still contains a hardcoded 2026 date/year")

        site_dir = str(ROOT / "site")
        if site_dir not in sys.path:
            sys.path.insert(0, site_dir)
        import build as site_build  # type: ignore

        previous = site_build.DATA_AS_OF
        try:
            site_build.DATA_AS_OF = "2027-02-01"
            shadow_home = site_build.page_home()
            shadow_changes = site_build.page_changes()
            shadow_llms = site_build.build_llms()
            for label, text in (
                ("home", shadow_home),
                ("changes", shadow_changes),
                ("llms", shadow_llms),
            ):
                self.assertIn("February 1, 2027", text, f"{label} did not derive the long date")
                self.assertIn("2027", text, f"{label} did not derive 2027")
                self.assertNotIn("December 15, 2026", text, f"{label} kept a stale hardcoded date")
            self.assertIn("&copy; 2027", shadow_home)
        finally:
            site_build.DATA_AS_OF = previous
        self.assertEqual(site_build.DATA_AS_OF, "2027-01-01")
        restored_home = site_build.page_home()
        self.assertIn("January 1, 2027", restored_home)
        self.assertNotIn("February 1, 2027", restored_home)


    # 25. CC BY 4.0 third-party rights boundary, corrections entry and zero Wave 1 / Most requested public copy
    def test_25_cc_by_third_party_boundary_corrections_and_no_wave1(self) -> None:
        dataset_html = html_unescape((DIST / "dataset" / "index.html").read_text(encoding="utf-8"))
        for token in (
            "CC BY 4.0",
            "original compilation",
            "Third-party official excerpts and marks",
            "remain the property of their respective official commissions or state agencies",
            "not licensed under Compact Index's CC BY 4.0 license",
            "keep the original official source attribution",
        ):
            self.assertIn(token, dataset_html, f"/dataset/ missing rights boundary token: {token}")
        dp = json.loads((DIST / "assets" / "data" / "datapackage.json").read_text(encoding="utf-8"))
        self.assertIn("CC BY 4.0", dp.get("rights", ""))
        self.assertIn("original compilation", dp["rights"])
        self.assertIn("not licensed under Compact Index's CC BY 4.0 license", dp["rights"])
        self.assertIn("official commissions or state agencies", dp["rights"])

        terms_raw = (DIST / "terms" / "index.html").read_text(encoding="utf-8")
        terms_text = html_unescape(terms_raw)
        for anchor in ("about", "terms-of-use", "privacy-policy", "refund-policy", "corrections", "contact-support"):
            self.assertIn(f'id="{anchor}"', terms_raw, f"/terms/ missing section anchor #{anchor}")
            self.assertIn(f'href="#{anchor}"', terms_raw, f"/terms/ missing table-of-contents link #{anchor}")
        self.assertIn("About & Editorial Independence", terms_text)
        self.assertIn("Corrections & How to Report an Error", terms_text)
        self.assertIn("not affiliated with", terms_text)
        self.assertIn("independent developer", terms_text)
        self.assertIn("self-funded operations", terms_text)
        self.assertIn("Please do not include patient information, license numbers, identity documents or personal application files.", terms_text)
        self.assertIn("Correction report", terms_text)
        self.assertIn("Public Correction Log", terms_text)
        self.assertIn("2027-01-01", terms_text)
        self.assertIn("Texas LPC", terms_text)
        self.assertIn("Hawaii and Vermont", terms_text)

        # Footer exposes About and Corrections entry points on every public page.
        for rel in self.actual_html:
            page = (DIST / rel).read_text(encoding="utf-8")
            self.assertIn('href="/terms/#about"', page, f"{rel}: footer About link missing")
            self.assertIn('href="/terms/#corrections"', page, f"{rel}: footer Corrections link missing")

        # 306 detail pages, 6 compact pages and 51 state pages carry a low-noise correction link.
        for c in COMPACTS:
            for st in STATES:
                rel = f"compacts/{c['slug']}/{st['slug']}/index.html"
                raw = (DIST / rel).read_text(encoding="utf-8")
                self.assertIn("Report a correction", raw, f"{rel}: correction link missing")
                self.assertIn('href="/terms/#corrections"', raw, f"{rel}: correction link target missing")
        for c in COMPACTS:
            rel = f"compacts/{c['slug']}/index.html"
            raw = (DIST / rel).read_text(encoding="utf-8")
            self.assertIn("Report a correction", raw, f"{rel}: correction link missing")
            self.assertIn('href="/terms/#corrections"', raw, f"{rel}: correction link target missing")
        for st in STATES:
            rel = f"states/{st['slug']}/index.html"
            raw = (DIST / rel).read_text(encoding="utf-8")
            self.assertIn("Report a correction", raw, f"{rel}: correction link missing")
            self.assertIn('href="/terms/#corrections"', raw, f"{rel}: correction link target missing")

        # Public scope copy no longer exposes internal wave/priority wording.
        site_cfg = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))
        scope = site_cfg["positioning"]["scope"]
        self.assertNotIn("Wave 1", scope)
        self.assertEqual(scope, "Six health-profession compacts across the 50 states and the District of Columbia")

        text_suffixes = {".html", ".txt", ".xml", ".json", ".csv", ".jsonl", ".js", ".css"}
        for path in sorted(DIST.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in text_suffixes:
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
            self.assertNotRegex(content, r"(?i)most requested", f"{path.relative_to(DIST)} contains 'Most requested'")
            self.assertNotRegex(content, r"(?i)wave\s*1", f"{path.relative_to(DIST)} contains 'Wave 1'")
    # 26. T06-4 pricing funnel upgrade, free checklist sample, preset mix and Playbook delivery alignment
    def test_26_pricing_funnel_free_checklist_sample_and_preset_mix(self) -> None:
        pricing_raw = (DIST / "pricing" / "index.html").read_text(encoding="utf-8")
        pricing = html_unescape(pricing_raw)
        # Focused single paid product + free reference, no 4-card subscription mix.
        self.assertNotIn("pricing-grid", pricing_raw)
        self.assertIn("pricing-focus", pricing_raw)
        self.assertIn("Public Reference", pricing)
        self.assertIn("State-to-State Licensure Playbook", pricing)
        self.assertIn("$39", pricing)
        self.assertNotIn("pricing-grid", pricing_raw)
        self.assertNotIn("Compact Change Alerts", pricing)
        self.assertNotIn("Subscribe to Alerts", pricing)
        self.assertNotIn("$99/year", pricing)
        self.assertNotIn("<form", pricing_raw.lower())
        # Required disclaimer and refund link beside the purchase action.
        self.assertIn("Board fees are separate. This guide does not determine eligibility or guarantee approval.", pricing)
        self.assertIn("14-day refund policy", pricing)
        self.assertIn('href="/terms/#refund-policy"', pricing_raw)
        # Supported scope and explicit exclusions.
        self.assertIn("Supported Scope & Exclusions", pricing)
        for token in (
            "Supported scope",
            "Explicit exclusions",
            "international nursing education",
            "first-time exam candidates",
            "LVNs and APRNs",
            "Not a filing, agency or representation service",
            "State board fees are separate",
            "identity documents",
        ):
            self.assertIn(token, pricing, f"/pricing/ missing scope/exclusion token: {token}")
        # Free 5-column executable checklist sample, one full real row.
        self.assertIn("Free sample", pricing)
        self.assertIn("no email required", pricing)
        for col in ("Task", "Owner", "Prerequisite", "Proof of Completion", "Verify Before Paying"):
            self.assertIn(col, pricing_raw, f"checklist header missing {col}")
        self.assertIn("Fingerprint Submission — California RN Endorsement", pricing)
        self.assertIn("Live Scan", pricing)
        self.assertIn("$49", pricing)
        self.assertIn("$350", pricing)
        self.assertIn("$350 + $49 = $399", pricing)
        self.assertIn("not a universal total", pricing.lower())
        self.assertIn("Verify Application Category", pricing)
        self.assertIn("License &amp; Education" if False else "License & Education Verification", pricing)
        self.assertIn("Post-Submission Tracking", pricing)
        # Checklist table is inside .table-scroll for narrow screens.
        table_panel = pricing_raw[pricing_raw.find("checklist-table") - 600 : pricing_raw.find("checklist-table") + 200]
        self.assertIn("table-scroll", table_panel)
        # Free change tracking + Atom; no auto-renewing plan marketed.
        self.assertIn("Change tracking &middot; free" if False else "Change tracking · free", pricing)
        self.assertIn('href="/changes/"', pricing_raw)
        self.assertIn('href="/changes/feed.xml"', pricing_raw)
        self.assertIn("No auto-renewing alert subscription is being sold at launch", pricing)
        # Team pilot section with env or mailto fallback.
        self.assertIn("For teams", pricing)
        self.assertIn("$199–$499", pricing)
        self.assertIn("mailto:support@compactindex.com?subject=Team%20Data%20Feed%20Inquiry", pricing_raw)
        # Compare table is 3 tiers and aligned to cards.
        self.assertIn("Compare the options", pricing)
        self.assertIn("<th>Free</th><th>Playbook ($39 one-time)</th><th>Team Pilot ($199–$499/mo)</th>", pricing_raw)
        self.assertIn("5-column executable action checklist", pricing)
        self.assertIn("Team-ready monthly official change table", pricing)
        self.assertIn("Status", pricing)
        # Terms no longer describe an archived annual Alerts plan.
        terms = html_unescape((DIST / "terms" / "index.html").read_text(encoding="utf-8"))
        self.assertNotIn("$99", terms)
        self.assertNotIn("Compact Change Alerts", terms)
        self.assertIn("no annual subscription", terms.lower())
        # Home presets include one real active-to-active yes example with explicit Example labels.
        home_raw = (DIST / "index.html").read_text(encoding="utf-8")
        checker_raw = (DIST / "tools" / "checker" / "index.html").read_text(encoding="utf-8")
        for raw in (home_raw, checker_raw):
            self.assertIn('data-preset="tx-fl-nursing"', raw)
            self.assertNotIn("tx-fl-pt", raw)
            self.assertEqual(raw.count("data-preset="), 6)
            self.assertIn("TX → FL Nursing", html_unescape(raw))
            self.assertIn("Example:", html_unescape(raw))
        # The home page keeps core counts once and no duplicated metrics strip.
        home_text = html_unescape(home_raw)
        self.assertNotIn("metrics-strip", home_raw)
        self.assertNotIn("Compacts tracked", home_text)
        self.assertNotIn("Verified records", home_text)
        self.assertEqual(home_text.count("verified state-compact records"), 1)
        self.assertEqual(home_text.count(">15</b> verified changes"), 1)
        self.assertEqual(home_text.count(">6</b> compacts"), 1)
        self.assertEqual(home_text.count(">51</b> U.S. jurisdictions"), 1)
        # Preset states really produce the intended checker result (TX -> FL NLC yes).
        checker = json.loads((DIST / "assets" / "data" / "checker.json").read_text(encoding="utf-8"))
        comp = next(c for c in checker["compacts"] if c["slug"] == "nlc")
        recs = {(r["compact_slug"], r["state_code"]): r for r in checker["records"]}
        tx_nlc = dict(recs[("nlc", "TX")], code="TX", name="Texas")
        fl_nlc = dict(recs[("nlc", "FL")], code="FL", name="Florida")
        res = simulate_checker_result(comp, tx_nlc, fl_nlc)
        self.assertEqual(res["type"], "yes")
        self.assertIn('id: "tx-fl-nursing"', (DIST / "assets" / "checker.js").read_text(encoding="utf-8"))


    # 27. T07-1 GEO entity closed loop, checker evidence page and 306-page pathway comparison tables
    def test_27_geo_entity_closed_loop_checker_evidence_and_detail_tables(self) -> None:
        def graph(rel: str) -> list[dict]:
            raw = (DIST / rel).read_text(encoding="utf-8")
            nodes: list[dict] = []
            for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', raw, re.S):
                payload = json.loads(block)
                nodes.extend(payload.get("@graph", []))
            return nodes

        def node_by_type(nodes: list[dict], wanted: str) -> dict:
            return next(
                n for n in nodes
                if n.get("@type") == wanted or (isinstance(n.get("@type"), list) and wanted in n["@type"])
            )

        endorsements = json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))["records"]

        # 1. Canonical definition is single-source in site.json and visible on every required surface.
        site_cfg = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))
        canonical = site_cfg.get("canonical_definition", "")
        self.assertTrue(canonical.strip(), "site.json missing canonical_definition")
        for token in (
            "six U.S. health-profession interstate licensure compacts",
            "50 states and the District of Columbia",
            "26 verified state board licensing records",
        ):
            self.assertIn(token, canonical)
        for rel in (
            "index.html",
            "tools/checker/index.html",
            "pricing/index.html",
            "dataset/index.html",
            "terms/index.html",
        ):
            text = html_unescape((DIST / rel).read_text(encoding="utf-8"))
            self.assertIn(canonical, text, f"{rel}: canonical definition missing or inconsistent")
        llms_text = (DIST / "llms.txt").read_text(encoding="utf-8")
        self.assertIn(canonical, llms_text, "llms.txt: canonical definition missing or inconsistent")

        # 2. Organization JSON-LD: email, contactPoint and canonical description.
        org = node_by_type(graph("index.html"), "Organization")
        self.assertEqual(org.get("email"), "support@compactindex.com")
        self.assertEqual(org.get("description"), canonical)
        cp = org.get("contactPoint")
        self.assertIsInstance(cp, dict)
        self.assertEqual(cp.get("@type"), "ContactPoint")
        self.assertEqual(cp.get("contactType"), "customer support")
        self.assertEqual(cp.get("email"), "support@compactindex.com")
        self.assertEqual(cp.get("url"), SITE_URL + "/terms/#contact-support")

        # 3. /pricing/ Product JSON-LD aligned with displayed $39 one-time offer and configured checkout.
        pricing_nodes = graph("pricing/index.html")
        pricing_raw = (DIST / "pricing" / "index.html").read_text(encoding="utf-8")
        product = node_by_type(pricing_nodes, "Product")
        self.assertEqual(product.get("name"), "Compact Index — State-to-State Licensure Playbook")
        self.assertEqual(product.get("brand"), {"@type": "Brand", "name": "Compact Index"})
        offer = product.get("offers")
        self.assertIsInstance(offer, dict)
        self.assertEqual(offer.get("@type"), "Offer")
        self.assertEqual(offer.get("price"), "39")
        self.assertEqual(offer.get("priceCurrency"), "USD")
        checkout = configured_checkout_urls()
        self.assertEqual(offer.get("url"), checkout.get("playbook") or SITE_URL + "/pricing/")
        self.assertEqual(
            offer.get("availability"),
            "https://schema.org/InStock" if checkout.get("playbook") else "https://schema.org/OutOfStock",
        )
        return_policy = offer.get("hasMerchantReturnPolicy")
        self.assertIsInstance(return_policy, dict)
        self.assertEqual(return_policy.get("@type"), "MerchantReturnPolicy")
        self.assertEqual(return_policy.get("applicableCountry"), "US")
        self.assertEqual(
            return_policy.get("returnPolicyCategory"),
            "https://schema.org/MerchantReturnFiniteReturnWindow",
        )
        self.assertEqual(return_policy.get("merchantReturnDays"), 14)
        self.assertEqual(return_policy.get("returnFees"), "https://schema.org/FreeReturn")
        # P2-08: the playbook is a digital download; no physical return-by-mail
        # method is claimed in Product structured data.
        self.assertNotIn("returnMethod", return_policy)
        self.assertNotIn("ReturnByMail", json.dumps(product))
        self.assertIn("/terms/#refund-policy", pricing_raw)
        self.assertNotIn("review", product)
        self.assertNotIn("aggregateRating", product)
        self.assertNotIn("shippingDetails", offer)
        self.assertEqual(product.get("image"), SITE_URL + "/assets/images/playbook-manual-preview.webp")
        self.assertTrue((DIST / "assets" / "images" / "playbook-manual-preview.webp").is_file())
        self.assertIn("State-to-State Licensure Playbook", product.get("description", ""))

        # 4. /terms/#about Entity Fact Card with unique facts.
        terms_raw = (DIST / "terms" / "index.html").read_text(encoding="utf-8")
        terms_text = html_unescape(terms_raw)
        self.assertIn('class="entity-fact-card"', terms_raw)
        card_match = re.search(r'<dl class="entity-fact-card".*?</dl>', terms_raw, re.S)
        self.assertIsNotNone(card_match, "/terms/: entity fact card missing")
        card_text = html_unescape(card_match.group(0))
        about_start = terms_raw.find('id="about"')
        self.assertGreaterEqual(about_start, 0)
        self.assertGreater(terms_raw.find("entity-fact-card"), about_start)
        for token in (
            "Brand Name", "Category", "Canonical URL", "One-Line Definition", "Scope",
            "Pricing", "Data Currency", "License Boundary", "Support Contact",
            canonical,
            "6 compacts", "51 jurisdictions", "306 state-compact records", "26 verified state board records",
            "Free public reference; $39 one-time State-to-State Licensure Playbook",
            "CC BY 4.0", "support@compactindex.com",
        ):
            self.assertIn(token, card_text, f"/terms/ fact card missing token: {token}")

        # 5. /tools/checker/ eight-module AI-citable evidence page.
        checker_rel = "tools/checker/index.html"
        checker_raw = (DIST / checker_rel).read_text(encoding="utf-8")
        checker_text = html_unescape(checker_raw)
        checker_page = self.pages[checker_rel]
        self.assertEqual(checker_page.h1_count, 1)
        self.assertIn("<h1>Can I Practice in Another State? U.S. Licensure Compact Checker</h1>", checker_raw)
        desc = checker_page.metas.get("description", "")
        self.assertLessEqual(len(desc), 160, f"checker meta description too long: {len(desc)}")
        self.assertIn("practice in another state", desc.lower())
        direct_match = re.search(
            r'<h1>Can I Practice in Another State\? U\.S\. Licensure Compact Checker</h1>\s*'
            r'<p class="lead checker-direct-answer">(.*?)</p>',
            checker_raw,
            re.S,
        )
        self.assertIsNotNone(direct_match, "checker: direct answer paragraph must follow H1")
        direct_text = html_unescape(re.sub(r"<[^>]+>", " ", direct_match.group(1)))
        direct_text = " ".join(direct_text.split())
        self.assertLessEqual(len(direct_text.split()), 60, f"checker direct answer too long: {len(direct_text.split())} words")
        for token in ("active", "six U.S. health-profession compacts", "50 states", "District of Columbia", "Free, no login"):
            self.assertIn(token, direct_text)
        for token in (
            "6 Health Compacts",
            "51 Jurisdictions (50 States + DC)",
            "306 State-Compact Records",
            "26 Verified State Board Routes",
            "4 Official Status Categories",
            "0 Account or Login Required",
        ):
            self.assertIn(token, checker_raw, f"checker evidence metrics aria missing: {token}")
        for n, label in (
            (len(COMPACTS), "Health Compacts"),
            (len(STATES), "Jurisdictions (50 States + DC)"),
            (len(RECORDS), "State-Compact Records"),
            (len(endorsements), "Verified State Board Routes"),
            (len(STATUSES), "Official Status Categories"),
            (0, "Account or Login Required"),
        ):
            self.assertIn(f'<div class="evidence-metric"><b>{n}</b><span>{label}</span></div>', checker_raw)
        self.assertIn("What This Checker Compares — and What It Does Not", checker_text)
        self.assertIn("does not issue, renew or approve a license", checker_text)
        steps_match = re.search(r'<ol class="checker-steps">(.*?)</ol>', checker_raw, re.S)
        self.assertIsNotNone(steps_match, "checker: how-to ordered list missing")
        steps = re.findall(r"<li>(.*?)</li>", steps_match.group(1), re.S)
        self.assertEqual(len(steps), 4, "checker: how-to must have 4 ordered steps")
        steps_text = html_unescape(" ".join(steps))
        for token in (
            "Select your profession / compact (NLC, PSYPACT, Counseling, Social Work, PT, or IMLC).",
            "Choose your home license state (the state issuing your active license or SPL).",
            "Choose your target practice state (where the patient or client is located).",
            "Review the official status, key verification conditions, and direct link to the commission or state board.",
        ):
            self.assertIn(token, steps_text)
        self.assertGreaterEqual(len(checker_page.tables), 2, "checker: expected preset table plus comparison table")
        compare_match = re.search(r'<table class="data-table checker-compare-table">(.*?)</table>', checker_raw, re.S)
        self.assertIsNotNone(compare_match, "checker: comparison table missing")
        compare_text = html_unescape(compare_match.group(1))
        for token in (
            "Active Compact Pathway",
            "Enacted / Implementing (Not Yet Issuing)",
            "Non-Member State (Independent Board Route)",
            "Authority Today", "Who Controls Licensing", "Fee Structure", "Key Watch-Out",
        ):
            self.assertIn(token, compare_text)
        # Official source excerpts come verbatim from data/*.json.
        imlc_quote = COMPACT_BY_SLUG["imlc"]["summary_quote"]["verbatim_quote"]
        sw_quote = COMPACT_BY_SLUG["social-work"]["commission_fees"]["verbatim_quote"]
        self.assertIn(imlc_quote, checker_text)
        self.assertIn(sw_quote, checker_text)
        self.assertGreaterEqual(checker_raw.count('class="quote-block'), 2)
        # Checker WebApplication + SoftwareApplication schema.
        checker_nodes = graph(checker_rel)
        self.assertTrue(
            any(
                isinstance(n.get("@type"), list)
                and set(n["@type"]) == {"WebApplication", "SoftwareApplication"}
                for n in checker_nodes
            ),
            "checker: combined WebApplication/SoftwareApplication node missing",
        )
        app_node = node_by_type(checker_nodes, "WebApplication")
        self.assertEqual(app_node.get("applicationCategory"), "ReferenceApplication")
        self.assertEqual(app_node.get("operatingSystem"), "Any")
        self.assertIs(app_node.get("isAccessibleForFree"), True)
        self.assertEqual(app_node.get("publisher"), {"@id": SITE_URL + "/#organization"})
        self.assertEqual(app_node.get("offers"), {"@type": "Offer", "price": "0", "priceCurrency": "USD"})

        # 6. All 306 detail pages have a 4-row pathway comparison table with status-specific facts.
        verified = {(e["compact_slug"], e["state_code"]): e for e in endorsements}
        neutral_count = 0
        tx_checked = False
        for c in COMPACTS:
            for s in STATES:
                rel = f"compacts/{c['slug']}/{s['slug']}/index.html"
                raw = (DIST / rel).read_text(encoding="utf-8")
                table_match = re.search(
                    r'<table class="data-table pathway-compare-table">(.*?)</table>', raw, re.S
                )
                if not table_match:
                    self.fail(f"{rel}: pathway-compare-table missing")
                table_text = html_unescape(table_match.group(1))
                self.assertIn("Dimension", table_text)
                self.assertIn("Compact Pathway", table_text)
                self.assertIn(f"Independent {s['name']} Board Route", table_text)
                for label in ("Available today?", "Governing authority", "Published fees", "Application route / key rule"):
                    self.assertIn(label, table_text, rel)
                rec = RECORD_BY[(c["slug"], s["code"])]
                if rec["status"] == "not_member":
                    self.assertIn("Not available via compact", table_text, rel)
                    self.assertIn("Published fees", table_text)
                    self.assertIn("Not applicable", table_text, rel)
                elif rec["status"] == "implementing":
                    self.assertIn("Enacted — not yet issuing", table_text, rel)
                elif rec["status"] == "pending_legislation":
                    self.assertIn("Not yet enacted", table_text, rel)
                else:
                    self.assertIn("Available —", table_text, rel)
                e = verified.get((c["slug"], s["code"]))
                if c["slug"] == "imlc" and s["code"] in ("HI", "VT"):
                    self.assertIn("non-SPL", table_text, rel)
                    self.assertIn("cannot serve as a State of Principal License", table_text, rel)
                    self.assertNotIn("only through the IMLC", table_text, rel)
                if c["slug"] == "counseling" and s["code"] == "TX":
                    tx_checked = True
                    self.assertIn("Independent BHEC application (Texas does not offer licensure by endorsement for LPCs)", table_text)
                    self.assertNotIn("License by Endorsement Path", table_text)
                    self.assertIn("Not published", table_text)
                if rec["status"] == "not_member" and e is None:
                    neutral_count += 1
                    self.assertIn(
                        "Independent state licensing requirements (not individually archived here; verify with the state board)",
                        table_text,
                        rel,
                    )
                    self.assertNotIn("License by Endorsement Path", table_text, rel)
                if c["slug"] == "nlc" and s["code"] == "CA":
                    self.assertIn("$350", table_text)
                    self.assertNotIn("$399", table_text)
                    self.assertNotIn("$49", table_text)
                if e is not None and not _is_no_endorsement(e):
                    self.assertIn(e["board_name"], table_text, rel)
                    if e["application_fee_usd"] is None:
                        fee_label = "Not published"
                    elif e["route_type"] == "endorsement":
                        fee_label = f"Endorsement application fee ${e['application_fee_usd']}"
                    else:
                        fee_label = f"State application fee ${e['application_fee_usd']}"
                    self.assertIn(fee_label, table_text, rel)
        self.assertTrue(tx_checked, "TX counseling comparison table was not checked")
        self.assertEqual(neutral_count, 29, f"expected 29 unarchived non-member comparison rows, got {neutral_count}")

        # 7. CSS contract for new tables and schema card.
        css = (DIST / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn(".pathway-compare-table", css)
        path_rules = re.findall(r"table\.data-table\.pathway-compare-table\s*,?\s*(?:table\.data-table\.pathway-compare-table\s+)?(?:th|td)[^{]*\{([^}]*)\}", css)
        self.assertTrue(path_rules, "CSS: pathway compare table wrap rule missing")
        self.assertTrue(any(re.search(r"white-space\s*:\s*normal", b) for b in path_rules))
        self.assertTrue(any(re.search(r"overflow-wrap\s*:\s*break-word", b) for b in path_rules))
        self.assertIn(".entity-fact-card", css)
        self.assertIn(".evidence-metrics", css)


    # 28. T07-3: no archived $99 copy, live-checkout wording, and Upcoming home badge
    def test_28_no_archived_99_copy_live_checkout_copy_and_home_upcoming_badge(self) -> None:
        # 1) $99 must not appear anywhere in built site outputs (HTML, TXT, XML, JSON).
        offenders: list[str] = []
        for path in sorted(DIST.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".html", ".txt", ".xml", ".json", ".csv", ".jsonl"}:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if "$99" in text:
                offenders.append(str(path.relative_to(DIST)).replace("\\", "/"))
        self.assertEqual(offenders, [], f"archived $99 copy still present in: {offenders[:10]}")
        terms_raw = (DIST / "terms" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("$99", terms_raw)
        self.assertNotIn("Compact Change Alerts", terms_raw)
        llms = (DIST / "llms.txt").read_text(encoding="utf-8")
        self.assertNotIn("$99", llms)

        # 2) Configured checkout: home and pricing drop all early-access wording.
        site_dir = str(ROOT / "site")
        if site_dir not in sys.path:
            sys.path.insert(0, site_dir)
        import build as site_build  # type: ignore
        key = "COMPACT_CHECKOUT_PLAYBOOK_URL"
        saved = os.environ.get(key)
        try:
            os.environ[key] = "https://checkout.example.com/playbook"
            home_html = site_build.page_home()
            pricing_html = site_build.page_pricing()
            self.assertNotIn("early access", home_html.lower())
            self.assertNotIn("early access", pricing_html.lower())
            self.assertIn("available now", home_html.lower())
            self.assertIn("Available now", pricing_html)
            self.assertIn("https://checkout.example.com/playbook", home_html)
            self.assertIn("https://checkout.example.com/playbook", pricing_html)
        finally:
            if saved is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = saved
        # Default (unconfigured) state degrades to a disabled purchase button, never retired preview copy.
        if not saved:
            default_pricing = (DIST / "pricing/index.html").read_text(encoding="utf-8")
            if not configured_checkout_urls().get("playbook"):
                self.assertIn("Purchase temporarily unavailable", default_pricing)
                for retired in ("Early Access Preview", "Checkout opens soon", "Preview terms", "One-time guide preview", "Billing preview"):
                    self.assertNotIn(retired, default_pricing)

        # 3) Home milestone cards badge future scheduled dates as Upcoming.
        home_raw = (DIST / "index.html").read_text(encoding="utf-8")
        data_as_of = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))["data_as_of"]
        future = [ch for ch in CHANGES if ch["date"] > data_as_of]
        self.assertEqual(future, [], "all 15 milestones are confirmed as of 2027-01-01")
        self.assertNotIn("Upcoming &middot; Scheduled", home_raw)
        self.assertNotIn("change-row-upcoming", home_raw)
        confirmed_rows = re.findall(r'<a class="change-row" href="/changes/#[^"]+">.*?</a>', home_raw, re.S)
        self.assertTrue(confirmed_rows)
        for row in confirmed_rows:
            self.assertNotIn("Upcoming", row)
        # Synthetic future milestone still receives the Upcoming badge and class.
        synthetic = {
            "id": "chg-synthetic-future", "date": "2027-07-01", "compact_slug": "psypact",
            "title": "Synthetic future milestone", "summary": "Scheduled milestone for badge verification.",
            "source_url": "https://psypact.gov/page/psypactmap", "raw_file": "psypact_map.txt",
            "verbatim_quote": "synthetic", "checked_at": "2027-01-02",
        }
        original_changes = site_build.CHANGES
        try:
            site_build.CHANGES = list(original_changes) + [synthetic]
            synthetic_home = site_build.page_home()
        finally:
            site_build.CHANGES = original_changes
        self.assertIn('/changes/#chg-synthetic-future"', synthetic_home)
        self.assertIn("Upcoming &middot; Scheduled", synthetic_home)
        self.assertIn("change-row-upcoming", synthetic_home)
        upcoming_block = re.search(r'<a class="change-row change-row-upcoming"[^>]*>.*?</a>', synthetic_home, re.S)
        self.assertIsNotNone(upcoming_block, "home: upcoming milestone card missing visual class")
        self.assertIn("Upcoming · Scheduled", html_unescape(upcoming_block.group(0)))
        self.assertIn(site_build.fmt_date(synthetic["date"]), html_unescape(synthetic_home))


    # 29. California RN guide, per-page sitemap lastmod, and search-policy cleanup
    def test_29_california_rn_guide_and_sitemap_lastmod(self) -> None:
        guide_rel = "guides/california-rn-endorsement/index.html"
        guide_path = DIST / guide_rel
        self.assertTrue(guide_path.is_file(), "/guides/california-rn-endorsement/ missing")
        guide_raw = guide_path.read_text(encoding="utf-8")
        guide_text = html_unescape(guide_raw)
        page = self.pages[guide_rel]
        self.assertEqual(page.h1_count, 1)
        self.assertIn("<h1>California RN License by Endorsement Checklist</h1>", guide_raw)
        self.assertIn("California RN License by Endorsement", page.head_title or "")
        self.assertIn("how to get a California RN license by endorsement", guide_text)
        # Visible PAA Q&A: three direct answers, no fabricated processing time.
        self.assertIn('id="questions"', guide_raw)
        for q in (
            "How long does it take to get a California RN license by endorsement?",
            "How much does it cost to get a California RN license by endorsement?",
            "How do I endorse an RN license to California?",
        ):
            self.assertIn(q, guide_text, f"guide missing PAA question: {q}")
        self.assertIn("do not state a fixed processing time", guide_text)
        self.assertIn("does not estimate or guarantee a processing time", guide_text)
        self.assertEqual(guide_raw.count('class="faq-item"'), 3)
        for token in (
            "$350", "$49", "Live Scan", "fingerprint card", "California Board of Registered Nursing",
            "Not a member", "not an NLC state", "State-to-State Licensure Playbook",
            "https://www.rn.ca.gov/applicants/lic-end.shtml",
        ):
            self.assertIn(token, guide_text, f"guide missing token: {token}")
        self.assertIn('class="data-table checklist-table"', guide_raw)
        self.assertIn("/terms/#corrections", guide_raw)
        self.assertIn("/pricing/", guide_raw)
        self.assertNotIn("FAQPage", {n.get("@type") for block in page.jsonld for n in block.get("@graph", [])})
        types = {n.get("@type") for block in page.jsonld for n in block.get("@graph", [])}
        self.assertTrue({"WebPage", "BreadcrumbList"} <= types)
        # Guide is linked sitewide through the footer and contextually from home, pricing and the CA NLC detail page.
        home_raw = (DIST / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="/guides/california-rn-endorsement/"', home_raw)
        self.assertIn(">California RN license by endorsement checklist</a>", home_raw)
        pricing_raw = (DIST / "pricing/index.html").read_text(encoding="utf-8")
        self.assertIn('href="/guides/california-rn-endorsement/"', pricing_raw)
        self.assertIn(">California RN license by endorsement checklist</a>", pricing_raw)
        ca_detail = (DIST / "compacts/nlc/california/index.html").read_text(encoding="utf-8")
        self.assertIn('href="/guides/california-rn-endorsement/"', ca_detail)
        self.assertIn('id="ca-rn-guide"', ca_detail)
        self.assertIn(">California RN license by endorsement checklist</a>", ca_detail)
        # Per-page sitemap lastmod follows the underlying record verification dates.
        tree = ET.parse(DIST / "sitemap.xml")
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        lastmods = {}
        missing_lastmod = []
        for el in tree.findall(".//s:url", ns):
            loc_value = el.find("s:loc", ns).text or ""
            lastmod_el = el.find("s:lastmod", ns)
            if lastmod_el is None:
                missing_lastmod.append(loc_value)
            else:
                lastmods[loc_value] = lastmod_el.text or ""
        jobs_in_sitemap = any((DIST / rel).exists() for rel in JOBS_RELS)
        expected_missing = {SITE_URL + "/" + rel[:-len("index.html")] for rel in JOBS_RELS} if jobs_in_sitemap else set()
        self.assertEqual(set(missing_lastmod), expected_missing, "daily jobs pages must omit <lastmod>")
        as_of = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))["data_as_of"]
        site_meta = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))
        content_updates = site_meta.get("content_updates") or {}
        max_allowed = max([as_of] + list(content_updates.values()) + [site_meta.get("policy_updated") or as_of])
        # R2: the New Mexico record was re-verified on 2027-01-02 after the
        # data_as_of date; its lastmod stays capped at data_as_of until the
        # next dataset release.
        rechecked_pairs = {
            (r["compact_slug"], r["state_code"])
            for r in RECORDS
            if r["evidence"]["checked_at"] > as_of
        } | {
            (e["compact_slug"], e["state_code"])
            for e in json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))["records"]
            if e["evidence"]["checked_at"] > as_of
        }
        self.assertEqual(rechecked_pairs, {("imlc", "NM")})
        for loc, value in lastmods.items():
            self.assertRegex(value, r"^\d{4}-\d{2}-\d{2}$", loc)
            self.assertLessEqual(value, max_allowed, f"{loc}: lastmod {value} is after latest verified content date {max_allowed}")
        # Only pages with substantive editorial changes move past data_as_of, and they
        # carry their actual modification date (no bulk lastmod refresh).
        refreshed = {
            loc[len(SITE_URL):]: value
            for loc, value in lastmods.items()
            if value > as_of
        }
        expected_refreshed = {path: date for path, date in content_updates.items() if date > as_of}
        self.assertEqual(refreshed, expected_refreshed, "sitemap lastmod must only advance on substantively edited pages")
        # All content_updates predate data_as_of=2027-01-01, so no page moves past data_as_of.
        self.assertEqual(refreshed, {})
        self.assertEqual(len(refreshed), 0)
        endorsements_by_pair = {
            (e["compact_slug"], e["state_code"]): e
            for e in json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))["records"]
        }
        for c in COMPACTS:
            for st in STATES:
                rec = RECORD_BY[(c["slug"], st["code"])]
                detail_path = f"/compacts/{c['slug']}/{st['slug']}/"
                # Detail lastmod derives from the state-compact record and, when
                # present, the verified state-board endorsement record, then is
                # capped at data_as_of and advanced only by substantive edits.
                detail_dates = [rec["evidence"]["checked_at"]]
                end = endorsements_by_pair.get((c["slug"], st["code"]))
                if end:
                    detail_dates.append(end["evidence"]["checked_at"])
                    if end.get("fee_evidence"):
                        detail_dates.append(end["fee_evidence"]["checked_at"])
                expected = min(max(detail_dates), as_of)
                expected = max(expected, content_updates.get(detail_path, expected))
                loc = SITE_URL + detail_path
                self.assertEqual(lastmods[loc], expected, f"{loc}: detail lastmod must match its record checked_at or substantive content update date")
        for detail_path in (
            "/compacts/counseling/california/",
            "/compacts/social-work/california/",
        ):
            self.assertEqual(lastmods[SITE_URL + detail_path], content_updates[detail_path])
        # JSON-LD dateModified is synchronized with the sitemap lastmod for every
        # page that carries a <lastmod>; daily jobs pages use the build UTC date.
        today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        date_modified_mismatches: list[tuple[str, str, str]] = []
        jobs_dm_checked = 0
        for rel in self.actual_html:
            raw = (DIST / rel).read_text(encoding="utf-8")
            if rel == "index.html":
                loc = SITE_URL + "/"
            elif rel.endswith("index.html"):
                loc = SITE_URL + "/" + rel[:-len("index.html")]
            else:
                loc = SITE_URL + "/" + rel
            for match in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', raw, re.S):
                doc = json.loads(match.group(1))
                for node in doc.get("@graph", [doc]):
                    if node.get("@type") not in ("WebPage", "CollectionPage"):
                        continue
                    dm = node.get("dateModified")
                    if loc in lastmods:
                        if dm != lastmods[loc]:
                            date_modified_mismatches.append((rel, str(dm), lastmods[loc]))
                    elif rel in JOBS_RELS:
                        self.assertEqual(dm, today_utc, f"{rel}: jobs dateModified must use the build UTC date")
                        jobs_dm_checked += 1
        self.assertEqual(date_modified_mismatches, [], "dateModified must equal sitemap lastmod")
        if jobs_in_sitemap:
            self.assertEqual(jobs_dm_checked, len(JOBS_RELS))
        endorsements = json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))["records"]
        ca_nlc = next(e for e in endorsements if e["compact_slug"] == "nlc" and e["state_code"] == "CA")
        self.assertEqual(lastmods[SITE_URL + "/guides/california-rn-endorsement/"], ca_nlc["evidence"]["checked_at"])
        # Deterministic: two computations of the page-lastmod map are identical.
        site_dir = str(ROOT / "site")
        if site_dir not in sys.path:
            sys.path.insert(0, site_dir)
        import build as site_build  # type: ignore
        self.assertEqual(site_build.page_lastmod_dates(), site_build.page_lastmod_dates())
        # robots.txt keeps tool-state query URLs crawlable while excluding tracking parameters.
        robots = (DIST / "robots.txt").read_text(encoding="utf-8")
        self.assertNotIn("Disallow: /*?*\n", robots)
        self.assertIn("Disallow: /*?utm_*", robots)
        self.assertIn("Disallow: /*?*&utm_*", robots)
        self.assertIn("/tools/checker/?compact=nlc&home=texas&target=california", robots)
        # README and site.json no longer describe the production domain as a placeholder.
        site_cfg = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))
        self.assertIs(site_cfg["site_url_is_placeholder"], False)
        self.assertEqual(site_cfg["monetization"]["status"], "live_external_checkout")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("is a placeholder", readme)
        self.assertIn("/guides/california-rn-endorsement/", readme)


    # 30. Reverse test: mis-rendering a route_type must fail the shared validator.
    def test_30_route_type_misrendering_is_rejected(self) -> None:
        endorsements = json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))["records"]
        ca_psy = next(e for e in endorsements if e["compact_slug"] == "psypact" and e["state_code"] == "CA")
        raw = (DIST / "compacts/psypact/california/index.html").read_text(encoding="utf-8")
        text = html_unescape(raw)
        validate_route_type_page(ca_psy, raw, text)
        nlc_ca = next(e for e in endorsements if e["compact_slug"] == "nlc" and e["state_code"] == "CA")
        raw_end = (DIST / "compacts/nlc/california/index.html").read_text(encoding="utf-8")
        validate_route_type_page(nlc_ca, raw_end, html_unescape(raw_end))
        # Mutating a single_state_application page into an endorsement page must fail.
        with self.assertRaises(GateError):
            validate_route_type_page(
                ca_psy,
                raw.replace("State License Application", "License by Endorsement Path"),
                text.replace("State License Application", "License by Endorsement Path"),
            )
        # Appending an unconditional endorsement instruction must fail.
        with self.assertRaises(GateError):
            validate_route_type_page(
                ca_psy,
                raw,
                text + " apply for a single-state license by endorsement",
            )
        # Removing the verified conditional-endorsement provision must fail.
        ny_c = next(e for e in endorsements if e["compact_slug"] == "counseling" and e["state_code"] == "NY")
        raw_ny = (DIST / "compacts/counseling/new-york/index.html").read_text(encoding="utf-8")
        text_ny = html_unescape(raw_ny)
        validate_route_type_page(ny_c, raw_ny, text_ny)
        label = ny_c["endorsement_provision"]["label"]
        with self.assertRaises(GateError):
            validate_route_type_page(ny_c, raw_ny.replace(label, ""), text_ny.replace(label, ""))
        # Removing endorsement wording from a real endorsement page must fail.
        with self.assertRaises(GateError):
            validate_route_type_page(
                nlc_ca,
                raw_end.replace("License by Endorsement Path", "State License Application"),
                html_unescape(raw_end).replace("License by Endorsement Path", "State License Application"),
            )

    # 31. Production checker.js 15,606-combination regression executed with node.
    def test_31_production_checker_js_regression(self) -> None:
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required to execute the production checker.js regression")
        harness = ROOT / "tools" / "checker_regression.js"
        self.assertTrue(harness.is_file(), "tools/checker_regression.js missing")
        out_path = ROOT / ".tmp" / "checker-regression-test.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [node, str(harness), str(DIST / "assets/checker.js"), str(DIST / "assets/data/checker.json"), str(out_path), "current"],
            capture_output=True,
            text=True,
            timeout=180,
        )
        self.assertEqual(proc.returncode, 0, f"checker regression failed: {proc.stdout} {proc.stderr}")
        report = json.loads(out_path.read_text(encoding="utf-8"))
        self.assertTrue(report["pass"], f"checker regression failures: {report.get('failure_counts')}")
        self.assertEqual(report["totals"]["combinations"], 15606)
        self.assertEqual(report["totals"]["same_state"], 306)
        self.assertEqual(report["totals"]["cross_state"], 15300)
        self.assertEqual(report["same_state_type_counts"].get("same_state"), 306)
        self.assertEqual(report["same_state_type_counts"].get("yes", 0), 0)
        self.assertEqual(report["duplicate_urls"]["results_with_duplicate_links"], 0)
        self.assertEqual(report["duplicate_urls"]["extra_duplicate_links"], 0)
        self.assertEqual(report["duplicate_urls"]["same_state_results_with_duplicate_links"], 0)
        self.assertEqual(report["duplicate_urls"]["same_state_extra_duplicate_links"], 0)
        self.assertEqual(report["duplicate_urls"]["cross_state_results_with_duplicate_links"], 0)
        self.assertEqual(report["duplicate_urls"]["cross_state_extra_duplicate_links"], 0)
        ca_selector = report["ca_path_selector"]
        self.assertEqual(ca_selector["cases_checked"], 100)
        self.assertEqual(ca_selector["expected_cases"], 100)
        self.assertEqual(ca_selector["cases_by_compact"], {"counseling": 50, "social-work": 50})
        self.assertEqual(ca_selector["wrong_primary"], 0)
        self.assertEqual(ca_selector["wrong_label"], 0)
        self.assertEqual(ca_selector["pdf_links"], 0)
        self.assertEqual(ca_selector["cross_profession_links"], 0)
        self.assertEqual(ca_selector["expected_entries"]["counseling"]["url"], "https://www.bbs.ca.gov/applicants/lpcc")
        self.assertEqual(ca_selector["expected_entries"]["social-work"]["url"], "https://www.bbs.ca.gov/applicants/lcsw")
        self.assertEqual(ca_selector["expected_entries"]["counseling"]["label"], "Compare California LPCC application paths")
        self.assertEqual(ca_selector["expected_entries"]["social-work"]["label"], "Compare California LCSW application paths")
        self.assertEqual(report["link_hygiene"]["empty_or_missing_links"], 0)
        self.assertEqual(report["link_hygiene"]["undefined_or_null_links"], 0)
        self.assertEqual(report["link_hygiene"]["undefined_or_null_html"], 0)
        self.assertEqual(report["direction"]["tx_home_wrong_board_links"], 0)
        self.assertEqual(report["direction"]["into_tx_cases"], 50)
        self.assertEqual(report["direction"]["into_tx_missing_limit"], 0)
        self.assertEqual(report["direction"]["into_tx_missing_target_entry"], 0)
        self.assertEqual(report["direction"]["target_entry_first_mismatch"], 0)
        self.assertEqual(report["direction"]["reversal_violations"], 0)
        self.assertEqual(report["yes_results"]["without_eligibility_note"], 0)
        self.assertEqual(report["yes_results"]["with_eligibility_note"], report["cross_type_counts"]["yes"])
        for check in report["scenario_checks"]:
            self.assertTrue(check["pass"], f"scenario failed: {check['name']} :: {check['detail']}")
        self.assertEqual(len(report["scenario_checks"]), 49)

    # 32. P2 in-site polish: entity alternateName, funnel headers, hub links,
    # bordering-states modules, correction-link containment and reciprocity copy.
    def test_32_p2_entity_headers_linking_and_reciprocity_polish(self) -> None:
        def graph_nodes(html_text: str) -> list[dict]:
            nodes: list[dict] = []
            for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html_text, re.S):
                nodes.extend(json.loads(block).get("@graph", []))
            return nodes

        def main_html(rel: str) -> str:
            raw = (DIST / rel).read_text(encoding="utf-8")
            match = re.search(r'<main id="main-content">(.*?)</main>', raw, re.S)
            self.assertIsNotNone(match, f"{rel}: main element missing")
            return match.group(1)  # type: ignore[union-attr]

        # 1) Organization and WebSite JSON-LD carry the same alternateName aliases; brand copy stays unchanged.
        home_raw = (DIST / "index.html").read_text(encoding="utf-8")
        home_nodes = graph_nodes(home_raw)
        org_node = next(n for n in home_nodes if n.get("@type") == "Organization")
        site_node = next(n for n in home_nodes if n.get("@type") == "WebSite")
        expected_aliases = ["CompactIndex", "compactindex.com"]
        self.assertEqual(org_node.get("alternateName"), expected_aliases)
        self.assertEqual(site_node.get("alternateName"), expected_aliases)
        self.assertIn('<h1 id="home-title">Check your path to practice in another state.</h1>', home_raw)
        self.assertIn(
            "<title>U.S. Licensure Compact Checker — Compare Six Health Profession Compacts | Compact Index</title>",
            home_raw,
        )
        self.assertNotIn("Official Site", home_raw)

        # 2) /__funnel/* gets noindex + no-store while /assets/data/* and /jobs/remote-rn/ keep existing rules.
        headers = parse_headers((DIST / "_headers").read_text(encoding="utf-8"))
        funnel_headers = headers.get("/__funnel/*")
        self.assertIsNotNone(funnel_headers, "_headers: missing /__funnel/* rule")
        self.assertEqual(funnel_headers.get("x-robots-tag", "").lower(), "noindex, nofollow")
        self.assertEqual(funnel_headers.get("cache-control", "").lower(), "no-store")
        self.assertEqual(headers.get("/assets/data/*", {}).get("x-robots-tag", "").lower(), "noindex, nofollow")
        self.assertNotIn("noindex", headers.get("/jobs/remote-rn/", {}).get("x-robots-tag", "").lower())

        # 3) Fix /compacts/ <-> /states/ dead-end hub navigation in <main>.
        self.assertIn('href="/states/"', main_html("compacts/index.html"))
        self.assertIn('href="/compacts/"', main_html("states/index.html"))

        # 4) Bordering-states modules: state pages link neighboring /states/ pages and
        # detail pages link neighboring /compacts/<slug>/ records with four-state labels.
        nd_state_main = main_html("states/north-dakota/index.html")
        self.assertIn("Bordering states", nd_state_main)
        nd_state_neighbors = ("minnesota", "montana", "south-dakota")
        self.assertGreaterEqual(
            sum(1 for slug in nd_state_neighbors if f'href="/states/{slug}/"' in nd_state_main), 2,
            "states/north-dakota: expected at least two neighboring state links",
        )
        nd_detail_main = main_html("compacts/nlc/north-dakota/index.html")
        self.assertIn("Bordering states in NLC", nd_detail_main)
        self.assertNotIn("Bordering states in North Dakota", nd_detail_main)
        self.assertGreaterEqual(
            sum(
                1 for slug in nd_state_neighbors
                if f'href="/compacts/nlc/{slug}/"' in nd_detail_main
            ),
            2,
            "compacts/nlc/north-dakota: expected at least two neighboring compact-state links",
        )
        nd_by_slug = {s["slug"]: s for s in STATES}
        nlc_status_labels = {
            "active": "Active",
            "implementing": "Not yet issuing",
            "pending_legislation": "Pending",
            "not_member": "Not a member",
        }
        for slug in nd_state_neighbors:
            rec = RECORD_BY[("nlc", nd_by_slug[slug]["code"])]
            expected_label = nlc_status_labels[rec["status"]]
            self.assertIn(
                expected_label, nd_detail_main,
                f"compacts/nlc/north-dakota: bordering module missing {slug} status label {expected_label}",
            )
        for code_stem, neighbors in (("alaska", ("washington", "oregon", "california")),
                                     ("hawaii", ("washington", "oregon", "california"))):
            state_main = main_html(f"states/{code_stem}/index.html")
            self.assertIn("non-contiguous", state_main.lower())
            self.assertIn("Regional Pacific / Western peers (non-contiguous state)", state_main)
            self.assertGreaterEqual(
                sum(1 for slug in neighbors if f'href="/states/{slug}/"' in state_main), 2,
                f"states/{code_stem}: expected regional peer links",
            )
            detail_main = main_html(f"compacts/nlc/{code_stem}/index.html")
            self.assertIn("non-contiguous", detail_main.lower())
            self.assertIn("Regional peers in NLC", detail_main)
            self.assertNotIn("Bordering states in ", detail_main)
            self.assertGreaterEqual(
                sum(1 for slug in neighbors if f'href="/compacts/nlc/{slug}/"' in detail_main), 2,
                f"compacts/nlc/{code_stem}: expected regional peer links",
            )

        # 4b) Own-channel video embeds (merged origin/main 3c10e36 + 680df52) stay
        # intact: lazy youtube-nocookie iframe + VideoObject JSON-LD on all four
        # mapped pages (three compact pages + California RN endorsement guide).
        for rel in ("compacts/nlc/index.html", "compacts/nlc/california/index.html",
                    "compacts/psypact/index.html", "guides/california-rn-endorsement/index.html"):
            raw = (DIST / rel).read_text(encoding="utf-8")
            self.assertIn("https://www.youtube-nocookie.com/embed/", raw, f"{rel}: video iframe missing")
            self.assertIn('"@type":"VideoObject"', raw, f"{rel}: VideoObject JSON-LD missing")
        self.assertNotIn("youtube-nocookie.com", (DIST / "states/north-dakota/index.html").read_text(encoding="utf-8"))

        # 5) Repeated <main> /terms/ links removed from data pages: <=15 sitemap pages
        # still link to /terms/ inside <main>, while every page keeps the footer link.
        sitemap_rels = sorted(self.rels - {"404.html"})
        self.assertEqual(len(sitemap_rels), 380)
        terms_in_main_pages: list[str] = []
        for rel in sitemap_rels:
            raw = (DIST / rel).read_text(encoding="utf-8")
            match = re.search(r'<main id="main-content">(.*?)</main>', raw, re.S)
            self.assertIsNotNone(match, f"{rel}: main element missing")
            main_text = match.group(1)  # type: ignore[union-attr]
            if re.search(r'href="/terms/(?:#[^"]*)?"', main_text):
                terms_in_main_pages.append(rel)
            footer_start = raw.find('<footer class="site-footer">')
            self.assertGreaterEqual(footer_start, 0, f"{rel}: footer missing")
            footer = raw[footer_start:]
            self.assertIn('href="/terms/#corrections"', footer, f"{rel}: footer correction link missing")
            self.assertIn("Report a correction", footer, f"{rel}: footer correction label missing")
        self.assertLessEqual(
            len(terms_in_main_pages), 15,
            f"too many pages still link /terms/ inside <main>: {len(terms_in_main_pages)} {terms_in_main_pages[:10]}",
        )
        self.assertGreaterEqual(len(terms_in_main_pages), 1)
        self.assertNotIn('/terms/', main_html("compacts/nlc/california/index.html").replace("/terms/#corrections", ""))
        for rel in ("compacts/nlc/california/index.html", "states/north-dakota/index.html",
                    "compacts/nlc/north-dakota/index.html",
                    "guides/california-rn-endorsement/index.html",
                    "guides/new-york-rn-endorsement/index.html",
                    "guides/social-work-compact-2027-timeline/index.html"):
            self.assertIn(
                "To report a data error, use the correction link in the footer.",
                main_html(rel),
                f"{rel}: plain-text correction hint missing",
            )
            self.assertNotIn('href="/terms/', main_html(rel), f"{rel}: no /terms/ link inside <main>")

        # 6) Reciprocity / endorsement distinction copy on home and checker; llms.txt When to use.
        for rel in ("index.html", "tools/checker/index.html"):
            text = html_unescape((DIST / rel).read_text(encoding="utf-8"))
            for token in (
                "state-to-state license reciprocity",
                "nursing license reciprocity",
                "licensure by endorsement",
                "multistate",
            ):
                self.assertIn(token, text, f"{rel}: missing reciprocity explanation token {token!r}")
        llms = (DIST / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("## When to use", llms)
        self.assertLess(llms.index("## When to use"), llms.index("## Core pages"))


    # 33. Sprint 1A: guides hub, three new guides, pure-policy llms-full.txt, footer hygiene and local-first IndexNow
    def test_33_sprint_1a_guides_hub_llms_full_and_footer_hygiene(self) -> None:
        import importlib.util

        hub_rel = "guides/index.html"
        new_guide_rels = (
            "guides/texas-lpc-license-requirements/index.html",
            "guides/illinois-rn-license-endorsement/index.html",
            "guides/massachusetts-rn-license-endorsement/index.html",
        )
        all_guides = (
            "/guides/california-rn-endorsement/",
            "/guides/new-york-rn-endorsement/",
            "/guides/social-work-compact-2027-timeline/",
            "/guides/texas-lpc-license-requirements/",
            "/guides/illinois-rn-license-endorsement/",
            "/guides/massachusetts-rn-license-endorsement/",
        )

        # 1) Footer hygiene: zero twelve.tools / findly.tools links across every built page.
        for rel in self.actual_html:
            raw = (DIST / rel).read_text(encoding="utf-8")
            footer_start = raw.find('<footer class="site-footer">')
            self.assertGreaterEqual(footer_start, 0, f"{rel}: footer missing")
            footer = raw[footer_start:]
            for banned in ("twelve.tools", "findly.tools", "findly-tools-badge", "utm_source"):
                self.assertNotIn(banned, footer, f"{rel}: footer still contains {banned}")
            self.assertNotIn("<img", footer, f"{rel}: footer contains an image")
        brandpack = (DIST / "brandpack/index.html").read_text(encoding="utf-8")
        for tag in re.findall(r'<a[^>]+(?:twelve\.tools|findly\.tools)[^>]*>', brandpack):
            self.assertIn('rel="nofollow noopener"', tag, f"/brandpack/ directory link missing rel: {tag}")

        # 2) /guides/ hub: metadata, JSON-LD, all six cards, compliant CTAs, no /terms/ link in <main>.
        hub_page = parse_page(DIST / hub_rel)
        validate_page_contract(hub_page, hub_rel)
        hub = (DIST / hub_rel).read_text(encoding="utf-8")
        self.assertEqual(hub.count("<h1>"), 1)
        hub_types = {n.get("@type") for block in hub_page.jsonld for n in block.get("@graph", [])}
        self.assertTrue({"CollectionPage", "BreadcrumbList"} <= hub_types)
        self.assertNotIn("WebPage", hub_types, "/guides/ must expose a single CollectionPage node, not WebPage")
        collection_nodes = [n for block in hub_page.jsonld for n in block.get("@graph", []) if n.get("@type") == "CollectionPage"]
        self.assertEqual(len(collection_nodes), 1, "/guides/ must have exactly one CollectionPage node")
        self.assertTrue(
            hub_types <= {"Organization", "WebSite", "CollectionPage", "BreadcrumbList"},
            f"/guides/ unexpected JSON-LD types: {sorted(hub_types)}",
        )
        self.assertNotIn("FAQPage", hub)
        for path in all_guides:
            self.assertIn(f'href="{path}"', hub, f"/guides/ missing card link {path}")
        for token in (
            "Profession:", "State / scope:", "Not published", "$350", "$143", "$50", "$275",
            "California RN License by Endorsement Checklist",
            "New York RN License by Endorsement: Form 1 Guide",
            "Social Work Compact 2027 Timeline &amp; State Routes",
            "Texas LPC License Requirements",
            "Illinois RN License by Endorsement Guide",
            "Massachusetts RN License by Reciprocity &amp; Endorsement",
            'href="/tools/checker/"', 'href="/pricing/"',
            "To report a data error, use the correction link in the footer.",
        ):
            self.assertIn(token, hub, f"/guides/ missing token: {token}")
        hub_main = re.search(r'<main id="main-content">(.*?)</main>', hub, re.S).group(1)
        self.assertNotIn('href="/terms/', hub_main, "/guides/ main must not link /terms/")
        hub_nodes = [n for block in hub_page.jsonld for n in block.get("@graph", [])]
        hub_crumbs = next(n for n in hub_nodes if n.get("@type") == "BreadcrumbList")
        self.assertEqual([i["item"] for i in hub_crumbs["itemListElement"]],
                         ["https://compactindex.com/", "https://compactindex.com/guides/"])

        # 3) Three new guides: structure, official data, no FAQPage, plain-text correction hint.
        endorsements = { (e["compact_slug"], e["state_code"]): e
                         for e in json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))["records"] }
        records = { (r["compact_slug"], r["state_code"]): r
                    for r in json.loads((DATA_DIR / "compact-states.json").read_text(encoding="utf-8"))["records"] }
        changes = json.loads((DATA_DIR / "changes.json").read_text(encoding="utf-8"))["changes"]
        compacts = json.loads((DATA_DIR / "compacts.json").read_text(encoding="utf-8"))["compacts"]
        for rel in new_guide_rels:
            page = parse_page(DIST / rel)
            validate_page_contract(page, rel)
            raw = (DIST / rel).read_text(encoding="utf-8")
            self.assertEqual(raw.count("<h1>"), 1, rel)
            types = {n.get("@type") for block in page.jsonld for n in block.get("@graph", [])}
            self.assertTrue({"WebPage", "BreadcrumbList"} <= types, rel)
            self.assertTrue(
                types <= {"Organization", "WebSite", "WebPage", "BreadcrumbList"},
                f"{rel}: unexpected JSON-LD types {sorted(types)}",
            )
            self.assertNotIn("FAQPage", raw, rel)
            for needle in (
                'class="wrap page-toc-shell"', 'class="page-toc-rail"',
                '<details class="page-toc-mobile">', "/assets/explore.js",
                'class="data-table checklist-table"', '<div class="table-scroll">',
                "Task | Owner | Prerequisite | Proof of Completion | Verify Before Paying",
                "To report a data error, use the correction link in the footer.",
                'href="/guides/"',
            ):
                self.assertIn(needle, raw, f"{rel}: missing {needle}")
            # 5-column checklist: 1 header row + 5 task rows.
            self.assertEqual(raw.count("<tr>"), 6, rel)
            for col in ("Task", "Owner", "Prerequisite", "Proof of Completion", "Verify Before Paying"):
                self.assertIn(f"<th>{col}</th>", raw, f"{rel}: missing column {col}")
            main = re.search(r'<main id="main-content">(.*?)</main>', raw, re.S).group(1)
            self.assertNotIn('href="/terms/', main, f"{rel}: /terms/ link inside <main>")
            self.assertIn('href="/pricing/"', main, f"{rel}: missing /pricing/ link")
            for path in all_guides:
                if path == "/" + rel.replace("index.html", ""):
                    continue
                self.assertIn(f'href="{path}"', raw, f"{rel}: missing related guide link {path}")
            nodes = [n for block in page.jsonld for n in block.get("@graph", [])]
            crumbs = next(n for n in nodes if n.get("@type") == "BreadcrumbList")
            self.assertEqual(
                [i["item"] for i in crumbs["itemListElement"]][:2],
                ["https://compactindex.com/", "https://compactindex.com/guides/"],
                f"{rel}: Guides breadcrumb must point to /guides/",
            )

        tx_e = endorsements[("counseling", "TX")]
        tx_r = records[("counseling", "TX")]
        tx = (DIST / new_guide_rels[0]).read_text(encoding="utf-8")
        self.assertIn("Texas does not offer licensure by endorsement for LPCs", tx)
        self.assertNotIn("License by Endorsement Path", tx)
        self.assertNotIn("by endorsement instead", tx)
        self.assertIn(tx_e["evidence"]["verbatim_quote"], html_unescape(tx))
        self.assertIn(tx_r["evidence"]["verbatim_quote"], html_unescape(tx))
        self.assertIn("Not published", tx)
        self.assertIn("NPDB self-query", tx)
        self.assertIn("fingerprint", tx.lower())
        self.assertIn(tx_e["endorsement_url"], tx)
        self.assertIn(tx_e["board_url"], tx)
        self.assertIn("/tools/checker/?compact=counseling", tx)
        self.assertIn('href="/compacts/counseling/texas/"', tx)
        self.assertNotIn("includes a Texas LPC endorsement route", tx)

        il_e = endorsements[("nlc", "IL")]
        il = (DIST / new_guide_rels[1]).read_text(encoding="utf-8")
        self.assertIn("$50", il)
        self.assertIn("$25", il)
        self.assertIn("$75", il)
        self.assertIn("16-character", il)
        self.assertIn("Transaction Control Number", il)
        self.assertIn("Live Scan", il)
        self.assertIn(il_e["evidence"]["verbatim_quote"], html_unescape(il))
        self.assertIn(records[("nlc", "IL")]["evidence"]["verbatim_quote"], html_unescape(il))
        self.assertIn(il_e["endorsement_url"], il)
        self.assertIn("14-day refund policy", il)
        self.assertIn("board fees are separate", il)

        ma_e = endorsements[("nlc", "MA")]
        ma = (DIST / new_guide_rels[2]).read_text(encoding="utf-8")
        self.assertIn("$275", ma)
        self.assertIn("$30", ma)
        self.assertIn("Board of Registration in Nursing", ma)
        self.assertIn(ma_e["evidence"]["verbatim_quote"], html_unescape(ma))
        self.assertIn(records[("nlc", "MA")]["evidence"]["verbatim_quote"], html_unescape(ma))
        self.assertIn(ma_e["endorsement_url"], ma)
        self.assertIn("14-day refund policy", ma)
        self.assertIn("board fees are separate", ma)
        # Detail pages carry contextual guide links.
        self.assertIn('href="/guides/texas-lpc-license-requirements/"',
                      (DIST / "compacts/counseling/texas/index.html").read_text(encoding="utf-8"))
        self.assertIn('href="/guides/illinois-rn-license-endorsement/"',
                      (DIST / "compacts/nlc/illinois/index.html").read_text(encoding="utf-8"))
        self.assertIn('href="/guides/massachusetts-rn-license-endorsement/"',
                      (DIST / "compacts/nlc/massachusetts/index.html").read_text(encoding="utf-8"))

        # 4) /llms-full.txt: pure policy library, hygiene, not in sitemap.
        full = (DIST / "llms-full.txt").read_text(encoding="utf-8")
        self.assertGreater(len(full.encode("utf-8")), 5000)
        sitemap_text = (DIST / "sitemap.xml").read_text(encoding="utf-8")
        self.assertNotIn("llms-full.txt", sitemap_text)
        self.assertNotIn("/jobs/", full)
        validate_content_text(full, "llms-full.txt")
        self.assertNotRegex(full, r"\b[Aa]\s+(?:NLC|IMLC)\b")
        self.assertNotIn("$99", full)
        self.assertNotIn("Wave 1", full)
        self.assertNotRegex(full, r"(?i)most requested")
        self.assertNotIn("https://imlcc.org", full)
        self.assertNotIn("http://imlcc.org", full)
        for field_name in ("application_fee_usd", "state_fee_usd", "compact_slug", "state_code",
                           "special_role", "route_type", "raw_file", "verbatim_quote", "evidence_kind"):
            self.assertNotIn(field_name, full, f"/llms-full.txt leaks raw schema name {field_name}")
        site_meta = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))
        self.assertIn(site_meta["canonical_definition"], full)
        for token in ("Four status definitions", "active:", "implementing:", "pending_legislation:",
                      "not_member:", "imlcc.com", "CC BY 4.0", "Third-party official excerpts and marks",
                      "State-compact status matrix (306 records", "Verified state board licensing records (26)",
                      "Verified official policy milestones (15)", "Texas does not offer licensure by endorsement for LPCs"):
            self.assertIn(token, full, f"/llms-full.txt missing {token}")
        for comp in compacts:
            self.assertIn(comp["name"], full)
            self.assertIn(comp["official_home_url"], full)
        self.assertIn(tx_e["board_name"], full)
        self.assertIn(il_e["board_name"], full)
        self.assertIn(ma_e["board_name"], full)
        for ch in changes:
            self.assertIn(ch["title"], full)
        # 306 matrix data rows (state code in first column).
        matrix_rows = re.findall(r"^\| [A-Z]{2} \|", full, re.M)
        self.assertEqual(len(matrix_rows), 306, "/llms-full.txt matrix must list 306 records")

        # 5) /llms.txt: Guides section, llms-full entry and no stale noindex wording.
        llms = (DIST / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("## Guides", llms)
        self.assertIn("https://compactindex.com/llms-full.txt", llms)
        for path in all_guides:
            self.assertIn("https://compactindex.com" + path, llms, f"/llms.txt missing {path}")
        self.assertNotIn("A noindex page", llms)
        self.assertNotIn("a noindex page", llms)

        # 6) tools/indexnow.py reads site/dist/sitemap.xml locally first (pure offline checks).
        spec = importlib.util.spec_from_file_location("compact_indexnow_test", ROOT / "tools" / "indexnow.py")
        indexnow = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(indexnow)
        self.assertEqual(indexnow.sitemap_source(DIST / "sitemap.xml"), ("local", str(DIST / "sitemap.xml")))
        missing = ROOT / ".tmp" / "never-created-sitemap-for-test.xml"
        self.assertEqual(indexnow.sitemap_source(missing), ("remote", "https://compactindex.com/sitemap.xml"))
        locs = re.findall(r"<loc>([^<]+)</loc>", sitemap_text)
        self.assertEqual(indexnow.parse_sitemap_urls(sitemap_text, 1000), locs)
        with tempfile.TemporaryDirectory() as td:
            local = Path(td) / "sitemap.xml"
            local.write_text(
                '<?xml version="1.0"?><urlset><url><loc>https://compactindex.com/a/</loc></url>'
                '<url><loc>https://compactindex.com/b/</loc></url></urlset>',
                encoding="utf-8",
            )
            urls, source = indexnow.load_urls(1, local)
            self.assertEqual(source, "local")
            self.assertEqual(urls, ["https://compactindex.com/a/"])
        # Incremental selection: only changed dist pages are submitted; shared site
        # inputs or unresolvable refs fall back to the full sitemap.
        self.assertEqual(indexnow.changed_url_paths(["README.md", "tools/indexnow.py"]), set())
        self.assertIsNone(indexnow.changed_url_paths(["site/build.py"]))
        self.assertIsNone(indexnow.changed_url_paths(["site/static/site.css"]))
        self.assertIsNone(indexnow.changed_url_paths(["site/dist/index.html", "site/static/nav.js"]))
        self.assertEqual(
            indexnow.changed_url_paths([
                "site/dist/index.html",
                "site/dist/compacts/nlc/texas/index.html",
                "site/dist/assets/site.css",
            ]),
            {"/", "/compacts/nlc/texas/"},
        )
        sample_urls = [
            "https://compactindex.com/",
            "https://compactindex.com/compacts/nlc/texas/",
            "https://compactindex.com/guides/",
        ]
        self.assertEqual(
            indexnow.select_incremental_urls(sample_urls, ["site/dist/compacts/nlc/texas/index.html"]),
            ["https://compactindex.com/compacts/nlc/texas/"],
        )
        self.assertEqual(indexnow.select_incremental_urls(sample_urls, ["README.md"]), [])
        self.assertEqual(indexnow.select_incremental_urls(sample_urls, ["site/static/site.css"]), sample_urls)
        # Wave 3 rework: data/ and functions/ changes map to real URLs instead of
        # silently producing an empty incremental set.
        compact_states = indexnow.changed_url_paths(["data/compact-states.json"])
        self.assertTrue(compact_states is None or len(compact_states) > 0,
                        "data/compact-states.json must fall back to the full sitemap (never empty)")
        self.assertIsNone(indexnow.changed_url_paths(["data/compacts.json"]))
        self.assertIsNone(indexnow.changed_url_paths(["data/site.json"]))
        self.assertIsNone(indexnow.changed_url_paths(["data/unknown-export.json"]))
        changes_paths = indexnow.changed_url_paths(["data/changes.json"])
        self.assertEqual(changes_paths, {"/", "/changes/", "/dataset/"})
        endpoints = indexnow.changed_url_paths(["data/endorsements.json"])
        self.assertIsInstance(endpoints, set)
        for needed in (
            "/states/california/", "/states/new-york/", "/states/florida/",
            "/states/illinois/", "/states/massachusetts/", "/states/texas/",
            "/guides/", "/guides/california-rn-endorsement/",
            "/guides/new-york-rn-endorsement/", "/guides/illinois-rn-license-endorsement/",
            "/guides/massachusetts-rn-license-endorsement/",
            "/guides/texas-lpc-license-requirements/",
            "/guides/social-work-compact-2027-timeline/",
            "/dataset/", "/pricing/",
        ):
            self.assertIn(needed, endpoints, f"data/endorsements.json should refresh {needed}")
        rn_list_paths = {
            "/jobs/remote-rn/", "/jobs/remote-rn/utilization-review/",
            "/jobs/remote-rn/case-management/", "/jobs/remote-rn/triage/",
        }
        self.assertEqual(
            indexnow.changed_url_paths(["functions/jobs/remote-rn/job/[[slug]].js"]),
            rn_list_paths,
        )
        self.assertEqual(
            indexnow.changed_url_paths(["functions/jobs/remote-rn/sitemap.xml.js"]),
            rn_list_paths,
        )
        self.assertEqual(indexnow.changed_url_paths(["tools/jobs/edge_render.js"]), rn_list_paths)
        self.assertEqual(indexnow.changed_url_paths(["docs/README.md", "tools/test_gates.py"]), set())
        self.assertEqual(indexnow.changed_url_paths([".github/workflows/deploy.yml", "marketing/x.png"]), set())
        jobs_urls = [
            "https://compactindex.com/jobs/remote-rn/",
            "https://compactindex.com/jobs/remote-rn/triage/",
            "https://compactindex.com/guides/",
        ]
        self.assertEqual(
            indexnow.select_incremental_urls(jobs_urls, ["functions/jobs/remote-rn/index.js"]),
            ["https://compactindex.com/jobs/remote-rn/", "https://compactindex.com/jobs/remote-rn/triage/"],
        )
        self.assertIsNone(indexnow.changed_files_since(""))
        self.assertIsNone(indexnow.changed_files_since(indexnow.ZERO_SHA))
        ns = indexnow.parse_args(["500", "--since-ref", "abc123"])
        self.assertEqual((ns.limit, ns.since_ref, ns.force_all, ns.dry_run), (500, "abc123", False, False))
        ns2 = indexnow.parse_args(["--since-ref", "abc123", "--all", "--dry-run"])
        self.assertEqual((ns2.limit, ns2.since_ref, ns2.force_all, ns2.dry_run), (1000, "abc123", True, True))
        # --dry-run with an unresolvable ref falls back to the full sitemap without posting.
        import contextlib
        import io as _io
        buf = _io.StringIO()
        with tempfile.TemporaryDirectory() as td:
            local = Path(td) / "sitemap.xml"
            local.write_text(
                '<?xml version="1.0"?><urlset><url><loc>https://compactindex.com/a/</loc></url>'
                '<url><loc>https://compactindex.com/b/</loc></url></urlset>',
                encoding="utf-8",
            )
            with contextlib.redirect_stdout(buf):
                rc = indexnow.main(["10", str(local), "--since-ref", "f" * 40, "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("mode=full dry-run 2 URLs", buf.getvalue())
        src_text = (ROOT / "tools" / "indexnow.py").read_text(encoding="utf-8")
        self.assertIn('"site" / "dist" / "sitemap.xml"', src_text)
        self.assertIn("source={source}", src_text)
        self.assertIn("--since-ref", src_text)
        self.assertIn("ZERO_SHA", src_text)


    # 34. Sprint 1B-1: IMLC/SW official-source enrichment and zero <font> markup
    def test_34_sprint_1b1_imlc_sw_enrichment_and_zero_font_markup(self) -> None:
        # 1) Zero <font> / &lt;font markup remnants in every public text artifact.
        font_hits: list[tuple[str, int]] = []
        scanned = 0
        for path in sorted(DIST.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".html", ".csv", ".jsonl", ".txt", ".json"}:
                continue
            raw = path.read_text(encoding="utf-8", errors="replace")
            count = len(re.findall(r"<font|&lt;font", raw, flags=re.I))
            if count:
                font_hits.append((str(path.relative_to(DIST)).replace("\\", "/"), count))
            scanned += 1
        self.assertGreater(scanned, 380, "expected to scan the full public output set")
        self.assertEqual(font_hits, [], f"font markup remnants present: {font_hits[:8]}")

        # 2) Data contract: IMLC 43 active fee evidence/breakdown; 33 single + 10 dual.
        matrix = json.loads((DATA_DIR / "compact-states.json").read_text(encoding="utf-8"))
        records = matrix["records"]
        imlc_active = [r for r in records if r["compact_slug"] == "imlc" and r["status"] == "active"]
        self.assertEqual(len(imlc_active), 43)
        for r in imlc_active:
            ctx = f"imlc/{r['state_code']}"
            fe = r.get("fee_evidence")
            self.assertIsInstance(fe, dict, f"{ctx}: missing fee_evidence")
            self.assertEqual(fe.get("source_url"), "https://imlcc.com/what-does-it-cost/", ctx)
            self.assertEqual(fe.get("raw_file"), "imlc_cost.txt", ctx)
            self.assertEqual(fe.get("checked_at"), "2027-01-02" if r["state_code"] == "NM" else "2026-12-15", ctx)
            self.assertTrue(isinstance(fe.get("verbatim_quote"), str) and fe["verbatim_quote"].strip(), ctx)
            breakdown = r.get("state_fee_breakdown")
            self.assertIsInstance(breakdown, list, f"{ctx}: missing state_fee_breakdown")
            self.assertTrue(breakdown, f"{ctx}: empty state_fee_breakdown")
            for part in breakdown:
                self.assertEqual(set(part), {"board", "credential", "fee_usd"}, ctx)
                self.assertIn(part["credential"], {"MD", "DO", "MD/DO"}, ctx)
                self.assertTrue(isinstance(part["fee_usd"], (int, float)) and part["fee_usd"] > 0, ctx)
        single_fee = [
            r for r in imlc_active
            if isinstance(r.get("state_fee_usd"), (int, float)) and not isinstance(r.get("state_fee_usd"), bool)
        ]
        dual_fee = [r for r in imlc_active if r.get("state_fee_usd") is None]
        self.assertEqual(len(single_fee), 33, "expected 33 single-amount IMLC states")
        self.assertEqual(len(dual_fee), 10, "expected 10 MD/DO dual-fee IMLC states")
        self.assertEqual({r["state_code"] for r in dual_fee},
                         {"AZ", "FL", "HI", "ME", "NV", "OK", "PA", "TN", "VT", "WA"})
        for r in dual_fee:
            self.assertEqual(len(r["state_fee_breakdown"]), 2, r["state_code"])
            self.assertEqual({p["credential"] for p in r["state_fee_breakdown"]}, {"MD", "DO"}, r["state_code"])
        imlc_bills = [r for r in records if r["compact_slug"] == "imlc" and r.get("bill_number")]
        self.assertEqual(len(imlc_bills), 45, "IMLC official bill numbers must cover 45 states")
        imlc_dates = [
            r for r in records
            if r["compact_slug"] == "imlc"
            and (r.get("official_map_date") or r["state_code"] in {"AK", "RI"})
        ]
        self.assertEqual(len(imlc_dates), 46, "IMLC official map dates must cover 46 states")
        for r in records:
            if r["compact_slug"] != "imlc":
                continue
            if r["state_code"] in {"AK", "RI"}:
                self.assertRegex(r.get("enacted_date") or "", r"^\d{4}-\d{2}-\d{2}$", r["state_code"])
                self.assertIsNone(r.get("official_map_date"), r["state_code"])
                self.assertEqual(r.get("date_evidence", {}).get("raw_file"), "imlc_map_js.txt", r["state_code"])
            elif r["state_code"] == "NY":
                self.assertIsNone(r.get("enacted_date"), "NY introduced legislation must not set enacted_date")
                self.assertEqual(r.get("official_map_date"), "2026-12-29")
                self.assertEqual(r.get("date_evidence", {}).get("raw_file"), "imlc_map_js.txt")
            elif r["status"] == "active":
                self.assertRegex(r.get("official_map_date") or "", r"^\d{4}-\d{2}-\d{2}$", r["state_code"])
                self.assertEqual(r.get("date_evidence", {}).get("raw_file"), "imlc_map_js.txt", r["state_code"])
                if r["state_code"] == "NM":
                    self.assertEqual(r.get("official_map_date"), "2027-01-01")
                    self.assertEqual(r.get("state_fee_usd"), 400)
        sw_bills = [r for r in records if r["compact_slug"] == "social-work" and r.get("bill_number")]
        self.assertEqual(len(sw_bills), 45, "Social Work official bill numbers must cover 45 states")
        self.assertEqual(sum(1 for r in sw_bills if r["status"] == "not_member"), 4)
        self.assertEqual(
            {r["state_code"] for r in sw_bills if r["status"] == "not_member"},
            {"CA", "IL", "NV", "OR"},
        )
        self.assertEqual(
            {r["state_code"]: r["bill_number"] for r in sw_bills if r["status"] == "pending_legislation"},
            {"DC": "DC B26-0442", "FL": "HB 45 / SB 66", "IN": "SB 63", "MA": "S 252", "MT": "LC 499 / LC 623", "TX": "SB 135 / HB 1482"},
        )
        for r in records:
            if r["compact_slug"] == "social-work" and r["status"] == "not_member" and r.get("bill_number"):
                self.assertIn("Prior legislation listed on official map", r["note"])
                self.assertIn("not a member", r["note"])

        # 3) Detail pages render official fee breakdowns, bill numbers and map dates.
        state_slug = {s["code"]: s["slug"] for s in STATES}

        def detail(slug: str, code: str) -> str:
            return (DIST / "compacts" / slug / state_slug[code] / "index.html").read_text(encoding="utf-8")

        al = detail("imlc", "AL")
        for token in ("$75", "ALABAMA MEDICAL LICENSURE COMMISSION", "https://imlcc.com/what-does-it-cost/",
                      "Official legislation", "SB 125", "Official map date", "2015-05-19"):
            self.assertIn(token, al, f"imlc/AL missing {token!r}")
        az = detail("imlc", "AZ")
        for token in ("MD $500 / DO $400", "ARIZONA MEDICAL BOARD", "ARIZONA BOARD OF OSTEOPATHIC EXAMINERS",
                      "https://imlcc.com/what-does-it-cost/", "Official legislation", "HB 2502", "2016-05-11"):
            self.assertIn(token, az, f"imlc/AZ missing {token!r}")
        az_table = re.search(r'<table class="data-table pathway-compare-table">(.*?)</table>', az, re.S)
        self.assertIsNotNone(az_table, "imlc/AZ pathway comparison table missing")
        az_table_text = html_unescape(az_table.group(1))
        for token in ("ARIZONA MEDICAL BOARD", "ARIZONA BOARD OF OSTEOPATHIC EXAMINERS",
                      "$500", "$400", "https://imlcc.com/what-does-it-cost/"):
            self.assertIn(token, az_table_text, f"imlc/AZ fee comparison missing {token!r}")
        for code, tokens in {
            "FL": ("FLORIDA BOARD OF MEDICINE", "FLORIDA BOARD OF OSTEOPATHIC MEDICINE"),
            "HI": ("HAWAII MEDICAL BOARD - M.D.", "HAWAII MEDICAL BOARD - D.O.", "$392", "$384", "Official legislation", "SB 674"),
            "TX": ("TEXAS MEDICAL BOARD", "$895", "Official legislation", "HB 1616"),
            "AK": ("Official legislation", "House Bill 352", "Feb 23, 2026"),
            "NM": ("Official legislation", "SB 67", "Jan 22, 2026"),
        }.items():
            raw = detail("imlc", code)
            for token in tokens:
                self.assertIn(token, raw, f"imlc/{code} missing {token!r}")
        ny = detail("imlc", "NY")
        self.assertIn("Official map date", ny)
        self.assertIn("2026-12-29", ny)
        self.assertNotIn("Official legislation", ny)
        for code, tokens in {
            "AL": ("Official legislation", "HB 318 / SB 208"),
            "GA": ("Official legislation", "SB 195"),
            "OH": ("Official legislation", "SB90"),
            "NY": ("Not a Member",),
            "FL": ("Official legislation", "HB 45 / SB 66"),
            "IN": ("Official legislation", "SB 63"),
            "TX": ("Official legislation", "SB 135 / HB 1482"),
        }.items():
            raw = detail("social-work", code)
            for token in tokens:
                self.assertIn(token, raw, f"social-work/{code} missing {token!r}")
        allowed_external_hosts = PUBLIC_EXTERNAL_HOSTS | configured_external_hosts() | {"compactindex.com", "creem.io"}
        for st in STATES:
            raw = detail("social-work", st["code"])
            main_html = re.search(r'<main id="main-content">(.*?)</main>', raw, re.S).group(1)
            for href in re.findall(r'href="(https?://[^"]+)"', main_html):
                host = normalize_host(urlparse(href).hostname or "")
                self.assertIn(host, allowed_external_hosts,
                              f"social-work/{st['code']} leaked external bill URL: {href}")

        # 4) Thin detail records (no dates, no fee, no endorsement record, no bill number) <= 61 (< 20%).
        endorsements = json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))["records"]
        endorsed = {(e["compact_slug"], e["state_code"]) for e in endorsements}
        thin = []
        for r in records:
            has_date = any(r.get(k) for k in ("enacted_date", "effective_date", "official_map_date"))
            has_fee = (r.get("state_fee_usd") is not None) or bool(r.get("state_fee_breakdown"))
            has_endorsement = (r["compact_slug"], r["state_code"]) in endorsed
            has_bill = bool(r.get("bill_number"))
            if not (has_date or has_fee or has_endorsement or has_bill):
                thin.append(r)
        self.assertLessEqual(len(thin), 61, f"thin records {len(thin)} > 61: {[(r['compact_slug'], r['state_code']) for r in thin[:10]]}")
        self.assertLess(len(thin) / len(records), 0.20, f"thin share {len(thin)}/{len(records)} is not under 20%")


    # 36. Wave 1: placeholder/entity leaks, IMLC reader source links and dual-fee table cells
    def test_36_wave1_placeholder_entity_and_imlc_reader_regressions(self) -> None:
        # 1) No unexpanded Python template placeholders in rendered page text.
        placeholder_re = re.compile(r"\{[a-z_]{2,24}\}")
        leaks: list[tuple[str, list[str]]] = []
        for path in sorted(DIST.rglob("*.html")):
            rel = str(path.relative_to(DIST)).replace("\\", "/")
            raw = path.read_text(encoding="utf-8")
            body = re.sub(r"<script.*?</script>", " ", raw, flags=re.S | re.I)
            body = re.sub(r"<style.*?</style>", " ", body, flags=re.S | re.I)
            body = re.sub(r"<[^>]+>", " ", body)
            hits = placeholder_re.findall(body)
            if hits:
                leaks.append((rel, hits[:5]))
        self.assertEqual(leaks, [], f"unexpanded placeholders in built pages: {leaks[:8]}")

        # 2) No double-escaped HTML entities (&amp;middot; etc.) in any page source.
        entity_re = re.compile(r"&amp;(middot|mdash|ndash|rarr|ldquo|rdquo|nbsp);")
        entity_hits: list[tuple[str, list[str]]] = []
        for path in sorted(DIST.rglob("*.html")):
            rel = str(path.relative_to(DIST)).replace("\\", "/")
            raw = path.read_text(encoding="utf-8")
            hits = entity_re.findall(raw)
            if hits:
                entity_hits.append((rel, sorted(set(hits))))
        self.assertEqual(entity_hits, [], f"double-escaped entities in built pages: {entity_hits[:8]}")

        # 3) IMLC reader pages never link to the raw collection endpoint.
        imlc_pages = sorted((DIST / "compacts" / "imlc").rglob("*.html"))
        self.assertGreaterEqual(len(imlc_pages), 52)
        endpoint_pages = [
            str(p.relative_to(DIST)).replace("\\", "/")
            for p in imlc_pages
            if "map.php?map.js" in p.read_text(encoding="utf-8")
        ]
        self.assertEqual(endpoint_pages, [], f"IMLC pages leak map.php?map.js: {endpoint_pages[:8]}")

        # 3b) Reader exports (llms-full.txt and checker.json) never carry the raw endpoint either.
        llms_full = (DIST / "llms-full.txt").read_text(encoding="utf-8")
        self.assertEqual(llms_full.count("map.php?map.js"), 0, "llms-full.txt leaks map.php?map.js")
        checker_json = (DIST / "assets" / "data" / "checker.json").read_text(encoding="utf-8")
        self.assertEqual(checker_json.count("map.php?map.js"), 0, "checker.json leaks map.php?map.js")

        # 4) IMLC table State fee cells show both published MD/DO amounts, not Not published.
        imlc_index = (DIST / "compacts" / "imlc" / "index.html").read_text(encoding="utf-8")
        expected_dual = {
            "AZ": ("$500", "$400"),
            "FL": ("$355", "$305"),
            "HI": ("$392", "$384"),
            "ME": ("$700", "$350"),
        }
        for code, amounts in expected_dual.items():
            row = re.search(
                r'<tr data-state="[^"]+" data-code="' + code + r'"[^>]*>(.*?)</tr>',
                imlc_index, flags=re.S,
            )
            self.assertIsNotNone(row, f"IMLC table row missing for {code}")
            fee_cell = re.search(r'<td class="fee-cell">(.*?)</td>', row.group(1), flags=re.S)
            self.assertIsNotNone(fee_cell, f"IMLC fee cell missing for {code}")
            cell_text = fee_cell.group(1)
            self.assertNotIn("Not published", cell_text, f"IMLC {code} fee cell fell back to Not published")
            for amount in amounts:
                self.assertIn(amount, cell_text, f"IMLC {code} fee cell missing {amount}")

    # 35. Sprint 2B: 5-route edge SSR shells, 3 role subpages, functions purity
    def test_35_sprint_2b_jobs_ssr_and_role_subpages(self) -> None:
        tools_dir = str(ROOT / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import production_commerce_gate as gate  # type: ignore

        # functions/ must hold exactly the seven explicit entry files (Wave 2
        # Plan B adds the job detail catch-all and the dynamic jobs sitemap):
        # no _middleware.* and no shared helper modules exposed as public routes.
        functions_dir = ROOT / "functions"
        self.assertTrue(functions_dir.is_dir(), "functions/ directory missing")
        js_files = sorted(
            p.relative_to(functions_dir).as_posix()
            for p in functions_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in (".js", ".ts")
        )
        self.assertEqual(
            js_files,
            [
                "api/jobs/remote-rn.js",
                "jobs/remote-rn/case-management/index.js",
                "jobs/remote-rn/index.js",
                "jobs/remote-rn/job/[[slug]].js",
                "jobs/remote-rn/sitemap.xml.js",
                "jobs/remote-rn/triage/index.js",
                "jobs/remote-rn/utilization-review/index.js",
            ],
            f"functions/ must contain exactly 7 entry files, found {js_files}",
        )
        self.assertEqual([p for p in functions_dir.rglob("_middleware.*")], [])
        edge_render = ROOT / "tools" / "jobs" / "edge_render.js"
        self.assertTrue(edge_render.is_file(), "tools/jobs/edge_render.js missing")
        self.assertNotIn("functions", edge_render.resolve().relative_to(ROOT.resolve()).parts,
                         "edge_render.js must live outside functions/")
        self.assertFalse(any(p.name == "edge_render.js" for p in functions_dir.rglob("*") if p.is_file()))
        edge_src = edge_render.read_text(encoding="utf-8")
        for needle in ("export function buildJobPostingJsonLd", "export async function handleSsrPageRequest",
                       "export function evaluateSnapshot", "export async function handleApiRequest",
                       "export async function handleJobPageRequest", "export async function handleJobSitemapRequest",
                       "export function jobSlug", "export function jobDetailPath", "export function residenceSummary",
                       "export function applicantLocationRequirement", "export function buildItemListJsonLd"):
            self.assertIn(needle, edge_src, f"edge_render.js missing {needle}")
        for api_rel in ("api/jobs/remote-rn.js", "jobs/remote-rn/index.js",
                        "jobs/remote-rn/utilization-review/index.js",
                        "jobs/remote-rn/case-management/index.js",
                        "jobs/remote-rn/triage/index.js",
                        "jobs/remote-rn/job/[[slug]].js",
                        "jobs/remote-rn/sitemap.xml.js"):
            api_src = (functions_dir / api_rel).read_text(encoding="utf-8")
            self.assertIn("tools/jobs/edge_render.js", api_src, api_rel)
            self.assertNotIn("_middleware", api_src, api_rel)

        home = (DIST / "index.html").read_text(encoding="utf-8")
        present_jobs = [rel for rel in JOBS_RELS if (DIST / rel).is_file()]
        sitemap_text = (DIST / "sitemap.xml").read_text(encoding="utf-8")
        sitemap_locs = re.findall(r"<loc>([^<]+)</loc>", sitemap_text)
        routes = json.loads((DIST / "_routes.json").read_text(encoding="utf-8"))
        if not present_jobs:
            self.assertEqual(len(sitemap_locs), 380)
            self.assertFalse(any("/jobs/" in loc for loc in sitemap_locs))
            self.assertEqual(routes, gate.routes_config("off"))
            return
        self.assertEqual(len(present_jobs), 4, f"jobs build must contain all 4 jobs pages: {present_jobs}")
        mode = "live" if 'data-jobs-mode="live"' in home else "sample"
        self.assertEqual(len(sitemap_locs), 384)
        self.assertEqual(routes, gate.routes_config(mode))
        if mode == "live":
            self.assertEqual(routes["include"], gate.ROUTES_LIVE_INCLUDE)
            self.assertEqual(len(routes["include"]), 7)
            self.assertIn("/jobs/remote-rn/job/*", routes["include"])
            self.assertIn("/jobs/remote-rn/sitemap.xml", routes["include"])
            self.assertEqual(routes["exclude"], [])
        else:
            self.assertEqual(routes["include"], ["/__jobs-api-disabled__"])

        # Wave 2: internal edge template exists in sample/live builds, stays
        # out of sitemap.xml, carries noindex + nofollow meta, and holds the
        # single-job SSR slots. robots.txt advertises the dynamic jobs sitemap.
        shell_file = DIST / JOB_SHELL_REL
        self.assertTrue(shell_file.is_file(), "missing internal _job-shell.html template")
        shell_html = shell_file.read_text(encoding="utf-8")
        self.assertIn('<meta name="robots" content="noindex, nofollow">', shell_html)
        self.assertNotIn('<meta name="robots" content="noindex,follow">', shell_html)
        self.assertIn("<!-- SSR_JOB_BODY_START -->", shell_html)
        self.assertIn("<!-- SSR_JOB_BODY_END -->", shell_html)
        self.assertIn("<!-- SSR_JSONLD_SLOT -->", shell_html)
        # Wave 2 rework: the shell itself must not wrap the body markers in a
        # second .wrap.jobs-wrap (jobDetailBodyHtml/jobErrorBodyHtml already
        # provide the single container, matching minimalJobShell()).
        self.assertEqual(
            shell_html.count('class="wrap jobs-wrap"'), 0,
            "_job-shell.html must not add an outer .wrap.jobs-wrap around the SSR markers",
        )
        body_src = (ROOT / "tools" / "jobs" / "edge_render.js").read_text(encoding="utf-8")
        self.assertGreaterEqual(body_src.count("'<div class=\"wrap jobs-wrap\">'"), 2,
                                "detail and error body fragments must each provide one .wrap.jobs-wrap")
        self.assertNotIn(JOB_SHELL_REL, sitemap_text)
        self.assertNotIn("/_job-shell.html", sitemap_text)
        robots_text = (DIST / "robots.txt").read_text(encoding="utf-8")
        jobs_sitemap_line = "Sitemap: " + SITE_URL + "/jobs/remote-rn/sitemap.xml"
        if mode == "live":
            self.assertIn(jobs_sitemap_line, robots_text)
            validate_robots(robots_text, "live")
        else:
            # Sample mode has no live Functions: robots.txt must not advertise
            # the dynamic jobs sitemap that only the live build serves.
            self.assertNotIn(jobs_sitemap_line, robots_text)
            validate_robots(robots_text, "sample")
        headers_text = (DIST / "_headers").read_text(encoding="utf-8")
        self.assertRegex(
            headers_text,
            r"/jobs/remote-rn/_job-shell\.html\n\s+X-Robots-Tag: noindex, nofollow",
        )
        # The shell must not be counted as an indexable sitemap page or expose
        # the live API container.
        self.assertNotIn("data-jobs-api", shell_html)

        titles: list[str] = []
        descs: list[str] = []
        role_lock_map = {
            "jobs/remote-rn/utilization-review/index.html": "utilization_review",
            "jobs/remote-rn/case-management/index.html": "case_management",
            "jobs/remote-rn/triage/index.html": "telephone_triage",
        }
        for rel in JOBS_RELS:
            page = parse_page(DIST / rel)
            validate_page_contract(page, rel)
            self.assertNotIn("noindex", page.metas.get("robots", "").lower(), rel)
            types = page_types(page)
            self.assertIn("CollectionPage", types, rel)
            self.assertIn("BreadcrumbList", types, rel)
            self.assertNotIn("FAQPage", types, rel)
            self.assertEqual(page.h1_count, 1, rel)
            titles.append(page.head_title)
            descs.append(page.metas.get("description", ""))
            raw = (DIST / rel).read_text(encoding="utf-8")
            for marker in ("<!-- SSR_SUMMARY_START -->", "<!-- SSR_SUMMARY_END -->",
                           "<!-- SSR_COUNT_START -->", "<!-- SSR_COUNT_END -->",
                           "<!-- SSR_LIST_START -->", "<!-- SSR_LIST_END -->",
                           "<!-- SSR_NOSCRIPT_START -->", "<!-- SSR_NOSCRIPT_END -->",
                           "<!-- SSR_JSONLD_SLOT -->"):
                self.assertIn(marker, raw, f"{rel}: missing SSR slot marker {marker}")
            # Plan B: list pages never emit JobPosting schema (single-job
            # detail pages are the only place JobPosting may appear).
            self.assertNotIn("JobPosting", raw, f"{rel}: list page must not contain JobPosting")
            self.assertNotIn('data-ssr-itemlist', raw, f"{rel}: static list page must not ship SSR ItemList")
            header_match = re.search(r'<header class="jobs-intro">(.*?)</header>', raw, re.S)
            self.assertIsNotNone(header_match, f"{rel}: missing header.jobs-intro")
            header = header_match.group(1)
            self.assertIn("data-jobs-role-nav", header, f"{rel}: role nav must sit inside header.jobs-intro")
            for role_rel in ROLE_JOB_RELS:
                role_path = "/" + role_rel[:-len("index.html")]
                self.assertIn(f'href="{role_path}"', header, f"{rel}: role nav missing {role_path}")
            sitemap_url = SITE_URL + "/" + rel[:-len("index.html")]
            self.assertIn(sitemap_url, sitemap_locs, f"{rel}: missing from sitemap")
            if rel in role_lock_map:
                self.assertIn(f'data-jobs-role-lock="{role_lock_map[rel]}"', raw, rel)
                crumb = None
                for block in page.jsonld:
                    nodes = block.get("@graph") or [block]
                    for node in nodes:
                        if isinstance(node, dict) and node.get("@type") == "BreadcrumbList":
                            crumb = node
                self.assertIsNotNone(crumb, rel)
                self.assertEqual(len(crumb.get("itemListElement", [])), 3, rel)
            if mode == "live":
                self.assertNotIn("data-jobs-data", raw, rel)
                self.assertNotIn('class="rn-job"', raw, rel)
                self.assertIn('data-jobs-api="/api/jobs/remote-rn"', raw, rel)
        self.assertEqual(len(set(titles)), 4, "4 jobs pages must have unique titles")
        self.assertEqual(len(set(descs)), 4, "4 jobs pages must have unique descriptions")

    # 37. Wave 3 hardening: CSP/referrer, inline-script removal, zero checker.js
    #     on protocol pages, aria-live scope, asset fingerprints and URL guards.
    def test_37_wave3_security_a11y_assets_and_url_hardening(self) -> None:
        headers_text = (DIST / "_headers").read_text(encoding="utf-8")
        validate_headers(headers_text)
        headers_csp = parse_headers(headers_text)["/*"]["content-security-policy"]
        self.assertIn("script-src 'self' https://static.cloudflareinsights.com", headers_csp)
        self.assertIn("connect-src 'self' https://cloudflareinsights.com", headers_csp)
        edge_src = (ROOT / "tools" / "jobs" / "edge_render.js").read_text(encoding="utf-8")
        edge_csp = re.search(r'const CONTENT_SECURITY_POLICY = "([^"]+)";', edge_src)
        self.assertIsNotNone(edge_csp, "edge_render.js CONTENT_SECURITY_POLICY missing")
        self.assertEqual(edge_csp.group(1), headers_csp,
                         "_headers and edge_render.js CSP must stay identical")
        self.assertIn("Content-Security-Policy\": CONTENT_SECURITY_POLICY", edge_src)
        no_js_re = re.compile(r'<script src="/assets/no-js\.js\?v=[0-9a-f]{8}"></script>')
        referrer_meta = '<meta name="referrer" content="strict-origin-when-cross-origin">'
        inline_scripts: list[tuple[str, str]] = []
        unversioned: list[tuple[str, str]] = []
        aria_violations: list[tuple[str, str]] = []
        missing_no_js: list[str] = []
        missing_referrer: list[str] = []
        jobs_list_tags = 0
        for rel in self.actual_html:
            raw = (DIST / rel).read_text(encoding="utf-8")
            if not no_js_re.search(raw):
                missing_no_js.append(rel)
            if referrer_meta not in raw:
                missing_referrer.append(rel)
            for match in re.finditer(r"<script(?![^>]*\bsrc=)([^>]*)>(.*?)</script>", raw, re.S):
                attrs, body = match.group(1), match.group(2)
                if "application/ld+json" in attrs or "application/json" in attrs:
                    continue
                if body.strip():
                    inline_scripts.append((rel, body.strip()[:80]))
            for match in re.finditer(r'(?:src|href)="(/assets/[^"]+\.(?:js|css))(\?[^"]*)?"', raw):
                path_part, query = match.group(1), match.group(2) or ""
                if not re.fullmatch(r"\?v=[0-9a-f]{8}", query):
                    unversioned.append((rel, path_part + query))
            for tag in re.findall(r"<[^>]*\bdata-jobs-(?:live-)?list\b[^>]*>", raw):
                jobs_list_tags += 1
                if "aria-live" in tag or 'role="status"' in tag:
                    aria_violations.append((rel, tag[:120]))
        self.assertEqual(missing_no_js, [], "every page must load external no-js.js in <head>")
        self.assertEqual(missing_referrer, [], "every page must carry strict-origin-when-cross-origin referrer meta")
        self.assertEqual(inline_scripts, [], "no inline executable <script> blocks are allowed under CSP script-src 'self'")
        self.assertEqual(unversioned, [], "every /assets/*.js and /assets/*.css reference must carry ?v=<8 hex>")
        self.assertEqual(aria_violations, [], "job list containers must not be aria-live regions")
        # The no-js/checkout inline scripts were externalized to fingerprinted files.
        pricing_raw = (DIST / "pricing/index.html").read_text(encoding="utf-8")
        self.assertRegex(pricing_raw, r'<script src="/assets/checkout-thanks\.js\?v=[0-9a-f]{8}" defer></script>')
        self.assertNotIn("<script>try{", pricing_raw)
        self.assertNotIn("checkout_id=' +", pricing_raw)
        # Protocol/compact pages (hub, compact pages and 306 details) no longer load
        # checker.js or checker.json; home and /tools/checker/ still load the checker.
        compact_pages = sorted(p for p in (DIST / "compacts").rglob("*.html"))
        self.assertGreaterEqual(len(compact_pages), 313)
        checker_leaks = []
        for path in compact_pages:
            raw = path.read_text(encoding="utf-8")
            if "assets/checker.js" in raw or "checker.json" in raw or "data-checker" in raw:
                checker_leaks.append(str(path.relative_to(DIST)))
        self.assertEqual(checker_leaks, [])
        for rel in ("index.html", "tools/checker/index.html"):
            raw = (DIST / rel).read_text(encoding="utf-8")
            self.assertIn("/assets/checker.js?v=", raw, rel)
            self.assertIn("data-checker", raw, rel)
        self.assertIn("/assets/funnel.js?v=", (DIST / "index.html").read_text(encoding="utf-8"),
                      "funnel.js loads site-wide")
        if any((DIST / rel).is_file() for rel in JOBS_RELS):
            self.assertGreater(jobs_list_tags, 0)
        # URL guards: protocol-relative //evil.example never passes page/href checks.
        checker_js = (ROOT / "site" / "static" / "checker.js").read_text(encoding="utf-8")
        self.assertIn(r"/^\/(?!\/)/.test(cfg.page)", checker_js)
        nav_js = (ROOT / "site" / "static" / "nav.js").read_text(encoding="utf-8")
        self.assertIn(r"var SAFE_PATH = /^\/(?!\/)/;", nav_js)
        self.assertIn("function safeHref(raw)", nav_js)
        self.assertNotIn('new URL(href, location.origin)', nav_js)
        for rel in ("site/static/jobs/remote-rn.js", "site/static/jobs/jobs.js"):
            src = (ROOT / rel).read_text(encoding="utf-8")
            match = re.search(r"function safeHttpsUrl\(u\)\s*\{(.*?)\n\s{2,4}\}", src, re.S)
            self.assertIsNotNone(match, f"{rel}: safeHttpsUrl missing")
            body = match.group(1)
            self.assertIn("new URL(u)", body, rel)
            self.assertNotIn("new URL(u,", body, rel)
            self.assertIn('protocol !== "https:"', body, rel)
        jobs_js = (ROOT / "site" / "static" / "jobs" / "jobs.js").read_text(encoding="utf-8")
        self.assertIn("core.evaluatePayload(", jobs_js)
        self.assertIn("core.validPublicJobs(", jobs_js)

    # 38. Wave 3 rework: quote-aware CSS minify, asset hash cache reset, headers
    #     static-cache comments and remote-rn.js focus handling.
    def test_38_css_minify_quote_aware_and_wave3_rework_helpers(self) -> None:
        import build as site_build  # type: ignore
        self.assertEqual(
            site_build._css_minify('a{content: "a, b; c { d }";color: red;}').strip(),
            'a{content: "a, b; c { d }";color: red}',
        )
        self.assertEqual(
            site_build._css_minify('a{content: "http://a/*b*/c";}').strip(),
            'a{content: "http://a/*b*/c"}',
        )
        self.assertEqual(
            site_build._css_minify('a{content: "a   b" /* note */;}').strip(),
            'a{content: "a   b"}',
        )
        self.assertEqual(
            site_build._css_minify('.x{height: calc(100dvh - var(--header-h));}').strip(),
            '.x{height: calc(100dvh - var(--header-h))}',
        )
        self.assertEqual(site_build._css_minify("/* only comment */").strip(), "")
        # Wave 3 adversarial cases: token-level trailing-semicolon removal and
        # comment separators must never touch quoted strings or glue tokens.
        self.assertEqual(
            site_build._css_minify('.a{content:"foo;}bar";}').strip(),
            '.a{content:"foo;}bar"}',
        )
        self.assertEqual(
            site_build._css_minify('.b{margin:10px/*c*/20px;}').strip(),
            '.b{margin:10px 20px}',
        )
        self.assertEqual(
            site_build._css_minify(
                '.c{content:"a, b; c { d }";content:"http://a/*b*/c";content:"a   b";}'
            ).strip(),
            '.c{content:"a, b; c { d }";content:"http://a/*b*/c";content:"a   b"}',
        )
        self.assertEqual(
            site_build._css_minify('.d{width:calc(100% - 20px);}').strip(),
            '.d{width:calc(100% - 20px)}',
        )
        # validate_headers must parse the script-src directive tokens instead of
        # matching one fixed substring, so reordered/embedded directives fail.
        base_headers = (DIST / "_headers").read_text(encoding="utf-8")
        self.assertIn("script-src 'self' https://static.cloudflareinsights.com", base_headers)
        for bad_script_src in (
            "script-src 'unsafe-inline' 'self' https://static.cloudflareinsights.com",
            "script-src 'self' https://static.cloudflareinsights.com 'unsafe-inline'",
            "script-src 'self' https://example.com 'unsafe-inline' https://static.cloudflareinsights.com",
            "script-src 'self' https://static.cloudflareinsights.com 'unsafe-eval'",
            "script-src 'unsafe-eval' 'self' https://static.cloudflareinsights.com",
            "script-src 'self' https://static.cloudflareinsights.com",
        ):
            modified = base_headers.replace(
                "script-src 'self' https://static.cloudflareinsights.com", bad_script_src, 1
            )
            if bad_script_src == "script-src 'self' https://static.cloudflareinsights.com":
                modified = base_headers.replace("script-src 'self' https://static.cloudflareinsights.com", "", 1)
            with self.subTest(bad_script_src=bad_script_src):
                with self.assertRaises(GateError):
                    validate_headers(modified)
        build_src = (ROOT / "site" / "build.py").read_text(encoding="utf-8")
        build_fn = build_src[build_src.index("def build() -> dict:"):build_src.index("def build() -> dict:") + 300]
        self.assertIn("ASSET_HASH_CACHE.clear()", build_fn)
        headers = (DIST / "_headers").read_text(encoding="utf-8")
        self.assertIn("Static fallback Cache-Control for the four Remote RN list pages", headers)
        self.assertIn("served as a static asset", headers)
        routes_doc = build_src[build_src.index("def build_routes() -> dict:"):build_src.index("def build_routes() -> dict:") + 900]
        self.assertIn("/jobs/remote-rn/job/*", routes_doc)
        self.assertIn("/jobs/remote-rn/sitemap.xml", routes_doc)
        # remote-rn.js: clearing compare / inline clear-all returns focus to toggle (or search).
        rn_src = (ROOT / "site" / "static" / "jobs" / "remote-rn.js").read_text(encoding="utf-8")
        clear_fn = rn_src[rn_src.index("function clearCompare()"):rn_src.index("function clearCompare()") + 900]
        self.assertIn("document.activeElement", clear_fn)
        self.assertIn("els.toggle.focus", clear_fn)
        self.assertIn("els.search.focus", clear_fn)
        self.assertIn('data-clear-all-inline"', rn_src)
        # nav.js: focusout bound to .nav-wrap, body/html ignored, nested controls guarded.
        nav_src = (ROOT / "site" / "static" / "nav.js").read_text(encoding="utf-8")
        self.assertIn('closest(".nav-wrap")', nav_src)
        self.assertIn("active === document.body || active === document.documentElement", nav_src)
        self.assertIn('closest("a, button, input, select, textarea, summary")', nav_src)

    # R2 independent red-team regression gates: BLUF, territories_note, llms.txt
    # and data-gaps counts must stay in sync with the data matrix.
    def test_r2_redteam_fact_consistency(self) -> None:
        imlc = (DIST / "compacts/imlc/index.html").read_text(encoding="utf-8")
        self.assertIn("43 of 51 jurisdictions (42 states and DC)", imlc)
        self.assertIn("2 states implementing", imlc)
        self.assertNotIn("42 of 51", imlc)
        self.assertNotIn("3 states implementing", imlc)

        sw = (DIST / "compacts/social-work/index.html").read_text(encoding="utf-8")
        self.assertIn(
            "6 pending jurisdictions (DC, Florida, Indiana, Massachusetts, Montana, Texas) and 10 not-member states",
            sw,
        )
        self.assertNotIn("4 pending jurisdictions", sw)
        self.assertNotIn("12 not-member", sw)

        llms = (DIST / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("43 active, 2 implementing", llms)
        self.assertIn(f"{len(CHANGES)} verified official milestones", llms)
        self.assertNotIn("14 verified official milestones", llms)

        gaps = json.loads((DATA_DIR / "data-gaps.json").read_text(encoding="utf-8"))["gaps"]
        gap007 = next(g for g in gaps if g["id"] == "gap-007")
        gap007_text = json.dumps(gap007, ensure_ascii=False)
        for stale in ("42 active", "3 implementing", "39 SPL"):
            self.assertNotIn(stale, gap007_text)

        # P2-01 regression: _max_date() clamps dates > data_as_of to data_as_of
        # instead of dropping them, and compact lastmod includes commission_fees.checked_at.
        site_dir = str(ROOT / "site")
        if site_dir not in sys.path:
            sys.path.insert(0, site_dir)
        import build as site_build  # type: ignore

        as_of = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))["data_as_of"]
        self.assertEqual(site_build._max_date(["2026-12-15", "2027-01-02"]), as_of)
        tree = ET.parse(DIST / "sitemap.xml")
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        lastmods = {
            (el.find("s:loc", ns).text or ""): (el.find("s:lastmod", ns).text or "")
            for el in tree.findall(".//s:url", ns)
            if el.find("s:lastmod", ns) is not None
        }
        for updated_path in ("/changes/", "/compacts/psypact/", "/states/new-mexico/"):
            self.assertEqual(lastmods[SITE_URL + updated_path], as_of, updated_path)
            rel = updated_path.strip("/") + "/index.html"
            raw = (DIST / rel).read_text(encoding="utf-8")
            self.assertIn(f'"dateModified":"{as_of}"', raw, rel)
        for untouched_path in ("/compacts/nlc/", "/compacts/pt/", "/states/alabama/"):
            self.assertEqual(lastmods[SITE_URL + untouched_path], "2026-12-15", untouched_path)


if __name__ == "__main__":
    print(f"Compact Index site gates — dist: {DIST}")
    unittest.main(verbosity=2)
