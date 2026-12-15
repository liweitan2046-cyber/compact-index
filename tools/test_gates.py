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
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "site" / "dist"
DATA_DIR = ROOT / "data"

SITE_URL = "https://compactindex.org"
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

FORBIDDEN = re.compile(
    r"\b(coverage|gap|gaps|scraping|scrape|scraper|unverified|unverified_by_script|"
    r"search volume|kd|cpc|internal|raw_file|raw file|manifest|verbatim|"
    r"absence_from_official_list|evidence_kind|explicit_state_entry|official_table_row)\b",
    re.IGNORECASE,
)
CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
PUBLIC_EXTERNAL_HOSTS = {
    "compactindex.org", "nursecompact.com", "psypact.gov", "counselingcompact.gov",
    "swcompact.org", "ptcompact.org", "imlcc.com", "creativecommons.org",
    "rn.ca.gov", "bbs.ca.gov", "psychology.ca.gov", "ptbc.ca.gov", "mbc.ca.gov",
    "op.nysed.gov", "floridasmentalhealthprofessions.gov", "floridasphysicaltherapy.gov",
    "idfpr.illinois.gov", "mass.gov",
}
CHECKOUT_ENV_VARS = (
    "COMPACT_CHECKOUT_PLAYBOOK_URL",
    "COMPACT_CHECKOUT_ALERTS_URL",
    "COMPACT_B2B_INQUIRY_URL",
)


def configured_checkout_hosts() -> set[str]:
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


def validate_robots(text: str) -> None:
    groups, sitemaps = parse_robots(text)
    if sitemaps != [SITE_URL + "/sitemap.xml"]:
        raise GateError(f"robots.txt: sitemap directives wrong: {sitemaps}")
    for bot in ALLOWED_BOTS:
        matches = [g for g in groups if bot in g["agents"]]
        if len(matches) != 1:
            raise GateError(f"robots.txt: expected one group for {bot}, found {len(matches)}")
        rules = matches[0]["rules"]
        for required in (("allow", "/"), ("disallow", "/cdn-cgi/"), ("disallow", "/*?*")):
            if required not in rules:
                raise GateError(f"robots.txt: {bot} missing rule {required[0]}: {required[1]}")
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
    data_headers = blocks.get("/assets/data/*", {})
    if data_headers.get("x-robots-tag", "").lower() != "noindex, nofollow":
        raise GateError("_headers: /assets/data/* missing X-Robots-Tag: noindex, nofollow")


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
        "dataset/index.html",
        "method/index.html",
    }
    for c in COMPACTS:
        rels.add(f"compacts/{c['slug']}/index.html")
    for s in STATES:
        rels.add(f"states/{s['slug']}/index.html")
    for c in COMPACTS:
        for s in STATES:
            rels.add(f"compacts/{c['slug']}/{s['slug']}/index.html")
    return rels


class SiteGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not (DIST / "index.html").exists():
            raise RuntimeError("site/dist is missing; run python site/build.py before tests")
        cls.rels = expected_rels()
        cls.actual_html = sorted(str(p.relative_to(DIST)).replace("\\", "/") for p in DIST.rglob("*.html"))
        cls.pages: dict[str, PageParser] = {rel: parse_page(DIST / rel) for rel in sorted(cls.rels)}

    # 1. Routes, counts, files
    def test_01_route_matrix_and_required_files(self) -> None:
        self.assertEqual(len(self.rels), 372)
        self.assertEqual(len(self.actual_html), 372)
        self.assertEqual(set(self.actual_html), self.rels)
        # exact component counts
        self.assertEqual(sum(1 for r in self.acts if r.startswith("compacts/") and r.count("/") == 3 and r.endswith("/index.html") and r.split("/")[1] in COMPACT_BY_SLUG), 306)
        self.assertEqual(sum(1 for r in self.actual_html if r.startswith("states/") and r.count("/") == 2), 51)
        self.assertEqual(sum(1 for r in self.actual_html if r.startswith("compacts/") and r.count("/") == 2), 6)
        for rel in (
            "sitemap.xml", "changes/feed.xml", "robots.txt", "llms.txt", "_headers",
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
        self.assertEqual(len(set(titles)), 372, "all HTML titles must be unique")
        self.assertEqual(len(set(descs)), 372, "all meta descriptions must be unique")
        self.assertEqual(len(self.actual_html), len(self.pages))
        # Required schema page types
        self.assertTrue({"WebSite", "Organization", "FAQPage"} <= type_map["index.html"])
        self.assertIn("Dataset", type_map["dataset/index.html"])
        self.assertIn("WebApplication", type_map["tools/checker/index.html"])
        self.assertIn("FAQPage", type_map["pricing/index.html"])
        self.assertIn("FAQPage", type_map["method/index.html"])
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
        # Pricing static table + early access preview
        pricing_text = (DIST / "pricing/index.html").read_text(encoding="utf-8")
        self.assertIn("Early Access Preview", pricing_text)
        self.assertIn("$39", pricing_text)
        self.assertIn("$49", pricing_text)
        self.assertIn("$199", pricing_text)
        self.assertIn("Checkout opens soon", pricing_text)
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

    # 4. Social Work implementing discipline + non-member endorsement paths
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
        not_members = [r for r in RECORDS if r["status"] == "not_member"]
        self.assertGreaterEqual(len(not_members), 40)
        for r in not_members:
            raw = (DIST / f"compacts/{r['compact_slug']}/{r['state_slug']}/index.html").read_text(encoding="utf-8")
            self.assertIn("License by Endorsement Path", raw, f"missing endorsement path on {r['compact_slug']}/{r['state_slug']}")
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
        self.assertEqual(len(locs), 371)
        self.assertEqual(len(set(locs)), 371)
        canonical_rels = self.rels - {"404.html"}
        expected_locs = {SITE_URL + "/" + ("" if rel == "index.html" else rel[:-len("index.html")]) for rel in canonical_rels}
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
            self.assertIn(entry.find("a:title", atom).text, titles)
        self.assertGreaterEqual(feed.find("a:updated", atom).text or "", max(ch["date"] for ch in CHANGES))
        # llms.txt
        llms = (DIST / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("# Compact Index", llms)
        self.assertIn("https://compactindex.org/dataset/", llms)
        self.assertIn("CC BY 4.0", llms)
        self.assertIn("imlcc.com", llms)
        for c in COMPACTS:
            self.assertIn(f"https://compactindex.org/compacts/{c['slug']}/", llms)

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
        for rel in self.actual_html:
            page = self.pages[rel]
            for link in page.links:
                href = link.get("href", "")
                if not href or href.startswith(("#", "/", "data:")):
                    continue
                parsed = urlparse(href)
                if parsed.scheme in ("http", "https"):
                    host = (parsed.hostname or "").lower()
                    if host.startswith("www."):
                        host = host[4:]
                    external_hosts[host] += 1
                    self.assertEqual(parsed.scheme, "https", f"{rel}: non-https external link {href}")
                    self.assertIn(host, PUBLIC_EXTERNAL_HOSTS | configured_checkout_hosts(), f"{rel}: disallowed external host {host} ({href})")
                    self.assertNotEqual(host, "imlcc.org", f"{rel}: link to impostor imlcc.org")
        self.assertGreater(external_hosts["imlcc.com"], 0)
        self.assertGreater(external_hosts["creativecommons.org"], 0)
        for bad in ("wikipedia.org", "reddit.com", "facebook.com", "x.com", "twitter.com", "linkedin.com", "youtube.com", "medium.com"):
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
        ]
        self.assertEqual(list(rows[0].keys()), expected_fields)
        pairs = [(r["compact_slug"], r["state_code"]) for r in rows]
        self.assertEqual(len(set(pairs)), 306)
        self.assertEqual(set(pairs), {(r["compact_slug"], r["state_code"]) for r in RECORDS})
        self.assertTrue(all(r["status"] in STATUSES for r in rows))
        self.assertTrue(all(r["checked_at"] == "2026-12-15" for r in rows))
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
        self.assertEqual(checker["as_of"], "2026-12-15")
        self.assertTrue(all(r["status"] in STATUSES for r in checker["records"]))
        # compacts.json
        comp_payload = json.loads((data_dir / "compacts.json").read_text(encoding="utf-8"))
        self.assertEqual(len(comp_payload["compacts"]), 6)
        self.assertEqual(comp_payload["license"], "CC BY 4.0")
        # endorsements exports
        end_rows = list(csv.DictReader(io.StringIO((data_dir / "endorsements.csv").read_text(encoding="utf-8"))))
        self.assertEqual(len(end_rows), 25)
        self.assertEqual(len({(r["state_code"], r["compact_slug"]) for r in end_rows}), 25)
        self.assertEqual(list(end_rows[0].keys())[:8], ["state_code", "state_slug", "state_name", "compact_slug", "board_name", "board_url", "endorsement_url", "application_fee_usd"])
        end_json = json.loads((data_dir / "endorsements.json").read_text(encoding="utf-8"))
        self.assertEqual(end_json["count"], 25)
        self.assertEqual(len(end_json["records"]), 25)
        self.assertEqual({(r["state_code"], r["compact_slug"]) for r in end_json["records"]}, {(r["state_code"], r["compact_slug"]) for r in end_rows})
        self.assertTrue(any(r["application_fee_usd"] is None for r in end_json["records"]))
        self.assertTrue(any(isinstance(r["application_fee_usd"], (int, float)) for r in end_json["records"]))
        # datapackage.json
        dp = json.loads((data_dir / "datapackage.json").read_text(encoding="utf-8"))
        self.assertIn("CC-BY-4.0", [l["name"] for l in dp["licenses"]])
        self.assertEqual({r["path"] for r in dp["resources"]}, {"compact-states.csv", "compact-states.jsonl", "compacts.json", "checker.json", "endorsements.csv", "endorsements.json"})
        self.assertEqual(len(dp["schema"]["fields"]), 16)
        self.assertGreaterEqual(len(dp["schema"].get("endorsement_fields", [])), 12)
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
            self.assertIn(f'"name":"{expected}"', raw, rel)

    # 12. IMLC non-SPL states (Hawaii, Vermont) guidance and checker guard
    def test_12_imlc_non_spl_states_guidance(self) -> None:
        js = (DIST / "assets/checker.js").read_text(encoding="utf-8")
        self.assertIn('special_role === "non_spl_member"', js)
        self.assertIn("cannot serve as State of Principal License", js)
        self.assertIn("cannot serve as a State of Principal License", js)
        for slug in ("hawaii", "vermont"):
            rel = f"compacts/imlc/{slug}/index.html"
            raw = (DIST / rel).read_text(encoding="utf-8")
            page = self.pages[rel]
            self.assertNotIn("processes applications and issues licenses", raw, rel)
            self.assertIn("non-SPL", raw, rel)
            self.assertIn("licenses only", raw.lower(), rel)
            self.assertIn("cannot serve as", raw, rel)
            self.assertIn("State of Principal License", raw, rel)
            self.assertIn("Practice Pathway — IMLC Non-SPL Member (Licenses Only)", raw, rel)
            self.assertIn("non-SPL", page.metas.get("description", ""), f"{rel}: meta description")
            self.assertIn("non-SPL", "".join(page.jsonld_raw), f"{rel}: JSON-LD")
        # Active SPL-eligible IMLC states still use the standard active pathway wording.
        active_spl = next(
            r for r in RECORDS
            if r["compact_slug"] == "imlc" and r["status"] == "active" and r.get("special_role") != "non_spl_member"
        )
        raw = (DIST / f"compacts/imlc/{active_spl['state_slug']}/index.html").read_text(encoding="utf-8")
        self.assertIn(f"Practice Pathway — IMLC Active", raw)
        self.assertNotIn("Practice Pathway — IMLC Non-SPL Member (Licenses Only)", raw)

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

    # 14. Endorsement rendering on 25 detail pages, 5 state pages, and exports
    def test_14_endorsement_rendering_state_tables_and_pricing_sample(self) -> None:
        records = json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))["records"]
        self.assertEqual(len(records), 25)
        for e in records:
            rel = f"compacts/{e['compact_slug']}/{e['state_slug']}/index.html"
            raw = (DIST / rel).read_text(encoding="utf-8")
            text = html_unescape(raw)
            self.assertIn("Verified state licensing board and endorsement fees", raw, rel)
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
            rec = RECORD_BY[(e["compact_slug"], e["state_code"])]
            if rec["status"] == "not_member":
                self.assertIn("License by Endorsement Path", text, rel)
            else:
                self.assertIn("Current Single-State Licensure Path", text, rel)
        per_state = {"california": 6, "new-york": 6, "florida": 3, "illinois": 4, "massachusetts": 6}
        for slug, count in per_state.items():
            raw = (DIST / f"states/{slug}/index.html").read_text(encoding="utf-8")
            self.assertIn("Verified state licensing boards &amp; endorsement fees", raw, slug)
            self.assertEqual(raw.count("Official application page"), count + 0, slug)
            self.assertIn("Not published" if slug in ("illinois", "massachusetts") else "$", raw, slug)
            self.assertEqual(raw.count("<tfoot"), 0, slug)
        # default pricing page: sample card + static preview; no payment form
        pricing = (DIST / "pricing/index.html").read_text(encoding="utf-8")
        pricing_text = html_unescape(pricing)
        self.assertIn("Inside the $39 State-to-State Playbook — Live Verified Sample (TX -> CA Nursing)", pricing_text)
        self.assertIn("California Board of Registered Nursing", pricing_text)
        self.assertIn("$350", pricing_text)
        self.assertNotIn("<form", pricing.lower())
        self.assertIn("Checkout opens soon", pricing_text)
        # dataset + llms advertise endorsements exports
        dataset = (DIST / "dataset/index.html").read_text(encoding="utf-8")
        self.assertIn("endorsements.csv", dataset)
        self.assertIn("endorsements.json", dataset)
        llms = (DIST / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("endorsements.csv", llms)
        self.assertIn("endorsements.json", llms)
        self.assertIn("25 verified state board endorsement records", llms)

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
            self.assertIn("Checkout opens soon", html0)
            self.assertIn("aria-disabled=\"true\"", html0)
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
            self.assertIn('href="https://alerts.example.com/subscribe" target="_blank" rel="noopener"', html1)
            self.assertIn('href="https://data.example.com/contact" target="_blank" rel="noopener"', html1)
            self.assertNotIn("<form", html1.lower())
            home_html = site_build.page_home()
            self.assertIn(f'href="{valid}" target="_blank" rel="noopener"', home_html)
            # invalid env values are rejected and fall back to preview state
            os.environ["COMPACT_CHECKOUT_PLAYBOOK_URL"] = "http://insecure.example.com/pay"
            os.environ["COMPACT_CHECKOUT_ALERTS_URL"] = "javascript:alert(1)"
            os.environ["COMPACT_B2B_INQUIRY_URL"] = "http://insecure.example.com/b2b"
            html2 = site_build.page_pricing()
            self.assertNotIn("insecure.example.com", html2)
            self.assertNotIn("javascript:alert", html2)
            self.assertIn("Checkout opens soon", html2)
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
            "python tools/test_data_gates.py --ci",
            "python tools/test_gates.py",
            "python tools/check_links.py",
            "actions/setup-python@v5",
            "python-version: '3.13'",
            "python tools/build_release_bundle.py",
            "python tools/test_release_gates.py",
            "COMPACT_SAME_AS_URLS",
            "COMPACT_DATASET_DOI_URL",
            "cloudflare/wrangler-action@v3",
            "pages deploy site/dist --project-name=compact-index",
            "secrets.CLOUDFLARE_API_TOKEN",
            "secrets.CLOUDFLARE_ACCOUNT_ID",
            "refs/heads/main",
            "COMPACT_CHECKOUT_PLAYBOOK_URL",
            "COMPACT_CHECKOUT_ALERTS_URL",
            "COMPACT_B2B_INQUIRY_URL",
        ):
            self.assertIn(needle, yml, f"workflow missing {needle}")
        self.assertIn("needs: build-and-verify", yml)
        self.assertIn("workflow_dispatch", yml)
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

        # Pricing page footnotes must not repeat their bold prefixes.
        pricing = (DIST / "pricing" / "index.html").read_text(encoding="utf-8")
        pricing_text = html_unescape(pricing)
        self.assertNotIn("Preview terms: Preview terms:", pricing_text)
        self.assertNotIn("Billing preview: Billing preview:", pricing_text)
        self.assertNotRegex(pricing_text, r"Preview terms:\s*Preview terms:")
        self.assertNotRegex(pricing_text, r"Billing preview:\s*Billing preview:")
        self.assertIn("<strong>Preview terms:</strong> Prices and feature lists are planned", pricing_text)
        self.assertIn("<strong>Billing preview:</strong> The planned paid tiers", pricing_text)
        self.assertEqual(pricing_text.count("Preview terms:"), 1)
        self.assertEqual(pricing_text.count("Billing preview:"), 1)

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
        # Default built site: no empty sameAs, no fake DOI, release note present.
        home_html = (DIST / "index.html").read_text(encoding="utf-8")
        dataset_html = (DIST / "dataset" / "index.html").read_text(encoding="utf-8")
        default_org = org_node(home_html)
        default_ds = dataset_node(dataset_html)
        self.assertNotIn("sameAs", default_org)
        self.assertNotIn("sameAs", default_ds)
        self.assertNotIn("identifier", default_ds)
        self.assertNotIn("doi.org", home_html)
        self.assertNotIn("doi.org", dataset_html)
        self.assertIn(release_note, html_unescape(dataset_html))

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
            # Default in-memory render matches the built default: no sameAs and no DOI identifier.
            default_dynamic_home = site_build.page_home()
            default_dynamic_ds = site_build.page_dataset()
            self.assertNotIn("sameAs", org_node(default_dynamic_home))
            self.assertNotIn("sameAs", dataset_node(default_dynamic_ds))
            self.assertNotIn("identifier", dataset_node(default_dynamic_ds))
            self.assertIn(release_note, html_unescape(default_dynamic_ds))

            # Configured valid https URLs: exact order on Organization.sameAs and Dataset.sameAs.
            os.environ["COMPACT_SAME_AS_URLS"] = ",".join(urls)
            os.environ["COMPACT_DATASET_DOI_URL"] = doi
            configured_home = site_build.page_home()
            configured_ds_html = site_build.page_dataset()
            self.assertEqual(org_node(configured_home).get("sameAs"), urls)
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
            self.assertEqual(org_node(filtered_home).get("sameAs"), ["https://valid.example.org/release"])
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
            self.assertNotIn("sameAs", org_node(clean_home))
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


if __name__ == "__main__":
    print(f"Compact Index site gates — dist: {DIST}")
    unittest.main(verbosity=2)
