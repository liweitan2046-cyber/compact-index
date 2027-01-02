#!/usr/bin/env python3
"""V2-UX-NAV-FILTERS offline regression tests.

Covers the five progressive table/list filters, the eight sticky sidebar TOC /
jump-bar pages, the tiny same-origin explore.js asset and the read-only CI step.
No network access is used; explore.js behaviour is exercised in a Node vm
sandbox against fixtures extracted from the server-rendered HTML.
"""

from __future__ import annotations

import collections
import html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "site" / "static"
CSS_PATH = STATIC / "site.css"
EXPLORE_PATH = STATIC / "explore.js"
BUILD_PATH = ROOT / "site" / "build.py"
CI_PATH = ROOT / ".github" / "workflows" / "pr-ci.yml"
DIST_PATH = ROOT / "site" / "dist"
PUBLIC_PLAYBOOK_URL = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"
PUBLIC_DOI_URL = "https://doi.org/10.5281/zenodo.25232226"
PUBLIC_SAME_AS = (
    "https://github.com/liweitan2046-cyber/compact-index/releases/tag/v0.1.0,"
    "https://doi.org/10.5281/zenodo.25232226,"
    "https://www.kaggle.com/datasets/liweitan2046/us-interstate-licensure-compacts,"
    "https://huggingface.co/datasets/borderindex/us-interstate-licensure-compacts"
)
COMPACT_SLUGS = ("nlc", "psypact", "counseling", "social-work", "pt", "imlc")


def load_build():
    spec = importlib.util.spec_from_file_location("compact_build_ux_nav_filters", BUILD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def strip_tags(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    return " ".join(html.unescape(text).split())


def toc_links(page: str) -> list[str]:
    links: list[str] = []
    for block in re.findall(r'<nav class="page-toc" aria-label="On this page">(.*?)</nav>', page, re.S):
        links.extend(re.findall(r'href="#([^"]+)"', block))
    for block in re.findall(r'<nav class="page-jump-bar" aria-label="On this page">(.*?)</nav>', page, re.S):
        links.extend(re.findall(r'href="#([^"]+)"', block))
    return links


def all_ids(page: str) -> list[str]:
    return re.findall(r'\sid="([^"]+)"', page)


def parse_states_rows(page: str) -> list[dict]:
    rows = []
    pattern = re.compile(
        r'<tr data-state="([^"]*)" data-code="([^"]*)" data-region="([^"]*)" data-compacts="([^"]*)" '
        r'data-active-count="(\d+)">(.*?)</tr>',
        re.S,
    )
    for name, code, region, compacts, active, inner in pattern.findall(page):
        rows.append({
            "attrs": {
                "data-state": html.unescape(name),
                "data-code": code,
                "data-region": region,
                "data-compacts": compacts,
                "data-active-count": active,
            },
            "text": strip_tags(inner),
        })
    return rows


def parse_compact_rows(page: str) -> list[dict]:
    rows = []
    pattern = re.compile(
        r'<tr data-state="([^"]*)" data-code="([^"]*)" data-status="([^"]*)">(.*?)</tr>',
        re.S,
    )
    for name, code, status, inner in pattern.findall(page):
        rows.append({
            "attrs": {
                "data-state": html.unescape(name),
                "data-code": code,
                "data-status": status,
            },
            "text": strip_tags(inner),
        })
    return rows


def parse_pricing_rows(page: str) -> list[dict]:
    rows = []
    pattern = re.compile(
        r'<tr data-route-state="([^"]+)" data-route-kind="([^"]+)"><td>(.*?)</tr>',
        re.S,
    )
    for state, kind, inner in pattern.findall(page):
        rows.append({
            "attrs": {"data-route-state": state, "data-route-kind": kind},
            "text": strip_tags(inner),
        })
    return rows


def parse_change_cards(page: str) -> list[dict]:
    cards = []
    pattern = re.compile(
        r'<article class="card timeline-item" id="([^"]+)" data-compact="([^"]+)" '
        r'data-change-group="([^"]+)">(.*?)</article>',
        re.S,
    )
    for cid, compact, group, inner in pattern.findall(page):
        cards.append({
            "id": cid,
            "attrs": {"data-compact": compact, "data-change-group": group},
            "text": strip_tags(inner),
        })
    return cards


def parse_field_rows(page: str) -> list[dict]:
    rows = []
    for table in re.findall(r'<table class="data-table compact-table" data-field-table>(.*?)</table>', page, re.S):
        for attrs, inner in re.findall(r'<tr([^>]*)>(.*?)</tr>', table, re.S):
            if "<td" not in inner:
                continue
            rows.append({"attrs": {}, "text": strip_tags(inner)})
    return rows


class V2UxNavFiltersTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_env = {
            k: os.environ.get(k)
            for k in (
                "COMPACT_CHECKOUT_PLAYBOOK_URL",
                "COMPACT_DATASET_DOI_URL",
                "COMPACT_SAME_AS_URLS",
                "COMPACT_RELEASE_BUILD",
                "COMPACT_PRODUCTION_RELEASE",
                "COMPACT_JOBS_MODE",
            )
        }
        os.environ["COMPACT_CHECKOUT_PLAYBOOK_URL"] = PUBLIC_PLAYBOOK_URL
        os.environ["COMPACT_DATASET_DOI_URL"] = PUBLIC_DOI_URL
        os.environ["COMPACT_SAME_AS_URLS"] = PUBLIC_SAME_AS
        os.environ["COMPACT_RELEASE_BUILD"] = "1"
        os.environ["COMPACT_PRODUCTION_RELEASE"] = "1"
        os.environ["COMPACT_JOBS_MODE"] = "live"
        cls.build = load_build()
        cls.css = CSS_PATH.read_text(encoding="utf-8")
        cls.build_src = BUILD_PATH.read_text(encoding="utf-8")
        cls.ci = CI_PATH.read_text(encoding="utf-8")
        cls.explore_js = EXPLORE_PATH.read_text(encoding="utf-8")

        cls.states_page = cls.build.page_states_index()
        cls.compact_pages = {slug: cls.build.page_compact(slug) for slug in COMPACT_SLUGS}
        cls.pricing_page = cls.build.page_pricing()
        cls.changes_page = cls.build.page_changes()
        cls.dataset_page = cls.build.page_dataset()
        cls.method_page = cls.build.page_method()
        cls.guide_page = cls.build.page_guide_ca_rn()
        cls.terms_page = cls.build.page_terms()
        cls.checker_page = cls.build.page_checker()
        cls.state_pages = {
            st["code"]: cls.build.page_state(st) for st in cls.build.STATES
        }

    @classmethod
    def tearDownClass(cls):
        for k, v in cls._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # 1) explore.js asset contract: tiny, same-origin, no innerHTML/external calls, registered in build
    def test_explore_js_asset_contract_and_registration(self):
        self.assertTrue(EXPLORE_PATH.is_file(), "site/static/explore.js missing")
        size = EXPLORE_PATH.stat().st_size
        self.assertLessEqual(size, 12_288, f"explore.js is {size} B > 12 KB")
        self.assertNotIn("innerHTML", self.explore_js)
        self.assertNotIn("outerHTML", self.explore_js)
        self.assertNotIn("document.write", self.explore_js)
        self.assertNotIn("fetch(", self.explore_js)
        self.assertNotIn("XMLHttpRequest", self.explore_js)
        self.assertIsNone(re.search(r"https?://", self.explore_js), "explore.js must not embed external URLs")
        self.assertIn("textContent", self.explore_js)
        self.assertIn("scroll", self.explore_js)
        self.assertIn("aria-current", self.explore_js)
        self.assertIn('"location"', self.explore_js)
        self.assertIn("getBoundingClientRect", self.explore_js)
        self.assertIn('.filter-chip', self.explore_js)

        # build registration: copied to dist assets and single Cache-Control header rule
        self.assertRegex(
            self.build_src,
            r'for name in \([^)]*"explore\.js"',
            "explore.js must be registered in copy_static_assets()",
        )
        headers = self.build.build_headers()
        blocks = {}
        for chunk in headers.strip().split("\n\n"):
            lines = [line for line in chunk.splitlines() if line.strip()]
            if not lines:
                continue
            block = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.strip().split(":", 1)
                    block[k.lower()] = v.strip()
            if block:
                blocks[lines[0].strip()] = block
        self.assertIn("/assets/explore.js", blocks)
        cc = [v for p, b in blocks.items() if p == "/assets/explore.js" for k, v in b.items() if k == "cache-control"]
        self.assertEqual(cc, ["public, max-age=3600"])
        # Header is defined exactly once in the generated _headers text.
        self.assertEqual(headers.count("/assets/explore.js"), 1)

        dist_js = DIST_PATH / "assets" / "explore.js"
        if dist_js.is_file():
            self.assertEqual(dist_js.read_bytes(), EXPLORE_PATH.read_bytes())
            self.assertEqual(len(dist_js.read_bytes()), size)
        if (DIST_PATH / "_headers").is_file():
            dist_headers = (DIST_PATH / "_headers").read_text(encoding="utf-8")
            self.assertEqual(dist_headers.count("/assets/explore.js"), 1)

    def test_explore_js_loaded_only_on_enhanced_pages(self):
        script_pattern = re.compile(r'<script src="/assets/explore\.js\?v=[0-9a-f]{8}" defer></script>')
        for label, page in (
            ("states", self.states_page),
            ("compact", self.compact_pages["nlc"]),
            ("pricing", self.pricing_page),
            ("changes", self.changes_page),
            ("dataset", self.dataset_page),
            ("method", self.method_page),
            ("guide", self.guide_page),
            ("terms", self.terms_page),
            ("checker", self.checker_page),
            ("state", self.state_pages["CA"]),
        ):
            self.assertRegex(page, script_pattern, f"{label} page must load explore.js")
        self.assertNotIn("explore.js", self.build.page_home(), "home page must not load explore.js")
        if (DIST_PATH / "index.html").is_file():
            home = (DIST_PATH / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("explore.js", home, "built home page must not load explore.js")
            for rel in (
                "states/index.html",
                "compacts/nlc/index.html",
                "pricing/index.html",
                "changes/index.html",
                "dataset/index.html",
                "method/index.html",
                "guides/california-rn-endorsement/index.html",
                "terms/index.html",
                "states/california/index.html",
                "tools/checker/index.html",
            ):
                raw = (DIST_PATH / rel).read_text(encoding="utf-8")
                self.assertRegex(raw, script_pattern, f"dist/{rel} must load explore.js")

    # 2) Five filter families: toolbar structure, correct data-* attributes, no <form>, static rows
    def test_states_filter_markup_and_rows(self):
        page = self.states_page
        self.assertIn('<div class="table-toolbar" role="search" data-explore="states"', page)
        self.assertIn('data-chip-group="region"', page)
        for token in ("All (51)", ">South<", ">West<", ">Midwest<", ">Northeast<"):
            self.assertIn(token, page)
        self.assertIn('<select data-filter="compact"', page)
        for value, label in (
            ("all", "All compacts"),
            ("nlc", "NLC"),
            ("psypact", "PSYPACT"),
            ("counseling", "Counseling"),
            ("social-work", "Social Work"),
            ("pt", "PT"),
            ("imlc", "IMLC"),
        ):
            self.assertIn(f'<option value="{value}">{label}</option>', page)
        self.assertIn('<select data-filter="sort"', page)
        for label in ("State A-Z", "Most active compacts", "Fewest active compacts"):
            self.assertIn(label, page)
        self.assertIn('data-filter="search"', page)
        self.assertIn('type="search"', page)
        self.assertIn("data-reset", page)
        self.assertIn("Showing 51 of 51 jurisdictions", page)
        self.assertIn("data-filter-empty hidden", page)
        self.assertNotIn("<form", page.lower())
        rows = parse_states_rows(page)
        self.assertEqual(len(rows), 51)
        for row in rows:
            for key in ("data-state", "data-code", "data-region", "data-compacts", "data-active-count"):
                self.assertIn(key, row["attrs"])
            self.assertIn(row["attrs"]["data-region"], ("South", "West", "Midwest", "Northeast"))
            self.assertRegex(row["attrs"]["data-active-count"], r"^\d+$")
        self.assertEqual(sum(1 for r in rows if r["attrs"]["data-region"] == "South"), 17)

    def test_compact_filter_markup_and_rows_all_slugs(self):
        for slug, page in self.compact_pages.items():
            self.assertIn(f'data-explore="compact" data-target="#jurisdictions-table"', page, slug)
            self.assertIn('data-chip-group="status"', page, slug)
            ctr = self.build.counts_for(slug)
            for token in ("All (51)", f"Active ({ctr['active']})", f"Implementing ({ctr['implementing']})",
                          f"Pending ({ctr['pending_legislation']})", f"Not a member ({ctr['not_member']})"):
                self.assertIn(token, page, f"{slug} missing status chip {token}")
            self.assertIn('data-filter="search"', page, slug)
            self.assertIn('data-filter="sort"', page, slug)
            self.assertIn(">State A-Z</option>", page, slug)
            self.assertIn(">Status</option>", page, slug)
            self.assertIn("data-reset", page, slug)
            self.assertIn("Showing 51 of 51 jurisdictions", page, slug)
            self.assertIn("data-filter-empty hidden", page, slug)
            rows = parse_compact_rows(page)
            self.assertEqual(len(rows), 51, slug)
            self.assertEqual(collections.Counter(r["attrs"]["data-status"] for r in rows)["active"], ctr["active"], slug)
            for row in rows:
                self.assertIn(row["attrs"]["data-status"], ("active", "implementing", "pending_legislation", "not_member"))
            self.assertEqual(page.count("<svg"), 1, f"{slug}: compact page must keep exactly one DOM <svg>")
        nlc_rows = parse_compact_rows(self.compact_pages["nlc"])
        self.assertEqual(collections.Counter(r["attrs"]["data-status"] for r in nlc_rows), {
            "active": 40, "implementing": 1, "pending_legislation": 2, "not_member": 8,
        })
        self.assertIn("Implementing (1)", self.compact_pages["nlc"])
        self.assertIn("Not a member (8)", self.compact_pages["nlc"])

    def test_pricing_filter_markup_rows_and_zero_forms(self):
        page = self.pricing_page
        self.assertIn('data-explore="pricing" data-target="#included-routes-table"', page)
        self.assertIn('data-chip-group="state"', page)
        for token in ("All (25)", "CA (6)", "NY (6)", "FL (3)", "IL (4)", "MA (6)"):
            self.assertIn(token, page)
        self.assertIn('data-chip-group="kind"', page)
        for token in ("All types", "Endorsement (14)", "State application (11)"):
            self.assertIn(token, page)
        self.assertIn('data-filter="search"', page)
        self.assertIn("Showing 25 of 25 routes", page)
        self.assertIn("data-reset", page)
        self.assertIn("data-filter-empty hidden", page)
        self.assertNotIn("<form", page.lower(), "/pricing/ must contain zero <form> tags")
        rows = parse_pricing_rows(page)
        self.assertEqual(len(rows), 25)
        self.assertEqual(collections.Counter(r["attrs"]["data-route-state"] for r in rows), {
            "CA": 6, "NY": 6, "FL": 3, "IL": 4, "MA": 6,
        })
        self.assertEqual(collections.Counter(r["attrs"]["data-route-kind"] for r in rows), {
            "endorsement": 14, "single_state_application": 11,
        })
        # All 25 rows keep the six-cell structure inside #included-routes.
        section = page[page.index('id="included-routes"'):]
        section = section[: section.index("</section>")]
        self.assertEqual(len(re.findall(r"<tr data-route-state=", section)), 25)
        self.assertEqual(len(re.findall(r"<td>", section)), 25 * 6)

    def test_changes_filter_markup_and_cards(self):
        page = self.changes_page
        self.assertIn('data-explore="changes"', page)
        self.assertIn('data-chip-group="compact"', page)
        for value, label in (
            ("all", "All"), ("nlc", "NLC"), ("psypact", "PSYPACT"), ("counseling", "Counseling"),
            ("social-work", "Social Work"), ("pt", "PT"), ("imlc", "IMLC"),
        ):
            self.assertIn(f'data-value="{value}" aria-pressed=', page)
            self.assertIn(f">{label}</button>", page)
        self.assertIn('data-chip-group="group"', page)
        for label in (">All</button>", ">Confirmed</button>", ">Upcoming</button>"):
            self.assertIn(label, page)
        self.assertIn('data-filter="search"', page)
        self.assertIn("Showing 15 of 15 changes", page)
        self.assertIn("data-reset", page)
        self.assertIn("data-filter-empty hidden", page)
        self.assertIn('data-change-section="confirmed"', page)
        self.assertNotIn('data-change-section="upcoming"', page)
        self.assertNotIn("<form", page.lower())
        cards = parse_change_cards(page)
        self.assertEqual(len(cards), 15)
        self.assertEqual(collections.Counter(c["attrs"]["data-compact"] for c in cards), {
            "psypact": 5, "counseling": 3, "nlc": 3, "social-work": 2, "imlc": 1, "pt": 1,
        })
        self.assertEqual(collections.Counter(c["attrs"]["data-change-group"] for c in cards), {
            "confirmed": 15,
        })

    def test_dataset_shared_filter_markup_and_45_rows(self):
        page = self.dataset_page
        self.assertIn('data-explore="dataset"', page)
        self.assertIn('data-filter="search"', page)
        total = len(self.build.PUBLIC_FIELDS) + len(self.build.ENDORSEMENT_PUBLIC_FIELDS)
        self.assertEqual(total, 45)
        self.assertIn(f"Showing {total} of {total} fields", page)
        self.assertIn("data-reset", page)
        self.assertIn("data-filter-empty hidden", page)
        self.assertNotIn("<form", page.lower())
        self.assertEqual(page.count("data-field-table"), 2)
        rows = parse_field_rows(page)
        self.assertEqual(len(rows), total)
        for field_name in ("state_fee_breakdown", "bill_number", "official_map_date"):
            self.assertIn(field_name, page)

    def test_hidden_attribute_display_rules(self):
        rule = ".timeline-item[hidden], [data-change-section][hidden], .table-empty[hidden], tr[hidden] { display: none !important; }"
        self.assertIn(rule, self.css)
        for selector in (
            ".timeline-item[hidden]",
            "[data-change-section][hidden]",
            ".table-empty[hidden]",
            "tr[hidden]",
        ):
            self.assertRegex(
                self.css,
                r"(?m)(?:^|, )" + re.escape(selector) + r"(?:,| \{)",
                f"missing [hidden] selector {selector}",
            )

    def test_toolbar_placeholder_and_checker_jump_bar_sticky(self):
        for label in ("states", "compact"):
            page = self.states_page if label == "states" else self.compact_pages["nlc"]
            self.assertIn('placeholder="Search state or code (e.g. TX)"', page, label)
            self.assertNotIn("e.g. Texas or TX", page, label)
        self.assertRegex(self.css, r"\.page-jump-bar \{[^}]*position: sticky;[^}]*top: var\(--header-h\);[^}]*z-index: 40;")
        self.assertIn("--header-h: 68px;", self.css)
        self.assertIn("--header-h: 58px;", self.css)
        self.assertIn(".page-checker main [id] { scroll-margin-top: 120px; }", self.css)
        self.assertIn('class="page-checker"', self.checker_page)
        self.assertIn(".page-checker .checker-page-grid .info-stack { top: 120px; }", self.css)

    def test_no_js_toolbar_hidden_and_scroll_margin_rules(self):
        self.assertIn(".no-js .table-toolbar { display: none; }", self.css)
        self.assertIn("main [id] { scroll-margin-top: 84px; }", self.css)
        self.assertRegex(
            self.css,
            r"\.table-toolbar select,\s*\.field select,\s*\.jobs-sort select,\s*\.rn-field select,\s*\.rn-quick-state select\s*\{",
            ".table-toolbar select must join the unified single-chevron select group",
        )

    # 3) Eight long-page TOC / jump-bar systems
    def _assert_toc_structure(self, page: str, label: str, expected_anchors: list[str]):
        self.assertIn('class="page-toc-rail"', page, f"{label}: missing sticky rail")
        self.assertIn('<nav class="page-toc" aria-label="On this page">', page, label)
        self.assertIn('<details class="page-toc-mobile">', page, label)
        self.assertIn("<summary>On this page · Jump to section</summary>", page, label)
        self.assertNotIn('<details class="page-toc-mobile" open', page, f"{label}: mobile TOC must default collapsed")
        links = toc_links(page)
        self.assertEqual(links, expected_anchors, f"{label}: TOC anchors mismatch")
        ids = all_ids(page)
        duplicates = [k for k, v in collections.Counter(ids).items() if v > 1]
        self.assertEqual(duplicates, [], f"{label}: duplicate ids {duplicates}")
        missing = [a for a in links if a not in ids]
        self.assertEqual(missing, [], f"{label}: dead TOC anchors {missing}")
        # mobile TOC mirrors the desktop rail links
        rail = re.search(r'<nav class="page-toc" aria-label="On this page">(.*?)</nav>', page, re.S)
        if rail:
            mobile = re.search(r'<details class="page-toc-mobile">(.*?)</details>', page, re.S).group(1)
            self.assertEqual(re.findall(r'href="#([^"]+)"', mobile), re.findall(r'href="#([^"]+)"', rail.group(1)), label)

    def test_compact_toc_dynamic_video_and_jobs(self):
        nlc = self.compact_pages["nlc"]
        self._assert_toc_structure(
            nlc, "compact nlc",
            ["map", "video", "states", "fees", "overview", "next-steps", "rn-job-requirements"],
        )
        psypact = self.compact_pages["psypact"]
        self._assert_toc_structure(psypact, "compact psypact", ["map", "video", "states", "fees", "overview", "next-steps"])
        for slug in ("counseling", "social-work", "pt", "imlc"):
            self._assert_toc_structure(
                self.compact_pages[slug], f"compact {slug}",
                ["map", "states", "fees", "overview", "next-steps"],
            )
            self.assertNotIn('href="#video"', self.compact_pages[slug], f"{slug}: unexpected video TOC link")
            self.assertNotIn('href="#rn-job-requirements"', self.compact_pages[slug], slug)
        # Existing semantic anchors and DOM <svg> stay intact.
        self.assertIn('id="requirements"', nlc)
        self.assertIn('id="rn-job-requirements"', nlc)
        self.assertEqual(nlc.count("<svg"), 1)
        for page in self.compact_pages.values():
            self.assertEqual(page.count("<svg"), 1)

    def test_pricing_toc(self):
        self._assert_toc_structure(self.pricing_page, "pricing", [
            "plans", "playbook-preview", "free-vs-paid", "supported-scope", "included-routes",
            "free-checklist-sample", "change-tracking", "compare-options", "pricing-faq",
        ])

    def test_guide_toc(self):
        self._assert_toc_structure(self.guide_page, "guide ca rn", [
            "direct-answer", "pathway-diagram", "video", "questions", "checklist",
            "official-sources", "scope", "after-california-license",
        ])

    def test_method_toc(self):
        self._assert_toc_structure(self.method_page, "method", [
            "four-steps", "four-statuses", "official-commissions", "what-gets-published",
            "limits-corrections", "jobs-data", "method-faq",
        ])

    def test_dataset_toc(self):
        self._assert_toc_structure(self.dataset_page, "dataset", [
            "files", "license-boundary", "formal-citation", "compact-fields", "board-fields",
            "how-to-cite", "dataset-scope",
        ])

    def test_terms_toc_upgraded(self):
        page = self.terms_page
        self._assert_toc_structure(page, "terms", [
            "about", "terms-of-use", "privacy-policy", "refund-policy", "corrections", "contact-support",
        ])
        self.assertNotIn('class="panel content-block terms-toc"', page)
        self.assertIn('<article class="panel content-block legal-block" id="terms-of-use">', page)
        self.assertIn('<article class="panel content-block legal-block" id="contact-support">', page)

    def test_state_pages_toc_all_51_and_boards_optional(self):
        for code, page in self.state_pages.items():
            expected = ["state-compacts"]
            if 'id="state-boards"' in page:
                expected.append("state-boards")
            expected += ["state-by-status", "bordering-states"]
            self._assert_toc_structure(page, f"state {code}", expected)
        self.assertIn("state-boards", toc_links(self.state_pages["CA"]))
        with_boards = sum(1 for p in self.state_pages.values() if 'id="state-boards"' in p)
        self.assertGreater(with_boards, 0)
        self.assertLess(with_boards, 51, "some state pages have no board section; TOC must adapt")

    def test_checker_jump_bar(self):
        page = self.checker_page
        self.assertIn('<nav class="page-jump-bar" aria-label="On this page">', page)
        bar = re.search(r'<nav class="page-jump-bar" aria-label="On this page">(.*?)</nav>', page, re.S).group(1)
        links = re.findall(r'<a href="#([^"]+)">([^<]+)</a>', bar)
        self.assertEqual(links, [
            ("checker", "Checker"),
            ("key-numbers", "Key numbers"),
            ("what-this-checker-compares", "Scope"),
            ("pathway-comparison", "Pathways"),
            ("official-excerpts", "Excerpts"),
            ("popular-checks", "Popular checks"),
            ("checker-faq", "FAQ"),
        ])
        ids = all_ids(page)
        self.assertEqual([k for k, v in collections.Counter(ids).items() if v > 1], [])
        for anchor, _label in links:
            self.assertIn(anchor, ids)
        self.assertNotIn("page-toc-rail", page, "checker must keep its two-column layout without a third TOC rail")
        self.assertIn('class="checker-page-grid"', page)

    def test_toc_css_sticky_mobile_and_anti_overflow(self):
        self.assertRegex(self.css, r"\.page-toc-shell \{[^}]*display: grid;[^}]*grid-template-columns: 220px minmax\(0, 1fr\);")
        self.assertIn(".page-toc-shell > * { min-width: 0; }", self.css)
        self.assertIn(".page-toc-body { min-width: 0; }", self.css)
        self.assertRegex(self.css, r"\.page-toc-rail \{[^}]*position: sticky;[^}]*top: 88px;")
        self.assertRegex(self.css, r"\.page-toc a\.is-active \{[^}]*border-left-color: var\(--teal\);")
        self.assertRegex(self.css, r"@media \(max-width: 1139px\) \{[^}]*\.page-toc-shell \{ display: block; \}[^}]*\.page-toc-rail \{ display: none; \}[^}]*\.page-toc-mobile \{ display: block; \}")
        self.assertRegex(self.css, r"\.page-jump-bar-inner \{[^}]*overflow-x: auto;")
        # No new border-radius above 8px outside pill / dot exceptions.
        tail = self.css[self.css.index("/* V2-UX-NAV-FILTERS"):]
        radii = [int(x) for x in re.findall(r"border-radius: (\d+)px;", tail) if int(x) not in (99, 999)]
        self.assertTrue(all(r <= 8 for r in radii), f"radius > 8px in new CSS: {radii}")

    # 4) Read-only CI step delegates to the shared gate runner (contents: read)
    def test_ci_workflow_step_25(self):
        self.assertIn("permissions:\n  contents: read", self.ci)
        self.assertNotIn("contents: write", self.ci)
        self.assertIn("python -B -X utf8 tools/run_ci_gates.py", self.ci)
        self.assertIn("requirements-ci.txt", self.ci)
        runner = (ROOT / "tools" / "run_ci_gates.py").read_text(encoding="utf-8")
        for script in (
            "tools/test_v2_editorial_polish.py",
            "tools/test_v2_ux_nav_filters.py",
            "tools/test_v2_next_step_guides_cta.py",
            "tools/test_data_gates.py",
        ):
            self.assertIn(script, runner)
        editorial = runner.index("tools/test_v2_editorial_polish.py")
        ux = runner.index("tools/test_v2_ux_nav_filters.py")
        next_step = runner.index("tools/test_v2_next_step_guides_cta.py")
        gates = runner.index("tools/test_data_gates.py")
        self.assertLess(editorial, ux)
        self.assertLess(ux, next_step)
        self.assertLess(next_step, gates)
        try:
            import yaml
        except ImportError:
            return
        parsed = yaml.safe_load(self.ci)
        self.assertEqual(parsed.get("permissions"), {"contents": "read"})
        steps = parsed["jobs"]["pr-ci"]["steps"]
        self.assertTrue(any("tools/run_ci_gates.py" in str(s.get("run", "")) for s in steps))

    # 5) Node vm behavioural tests of explore.js against HTML-derived fixtures
    def _run_node(self, fixture: dict) -> dict:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available")
        proc = subprocess.run(
            [node, "-e", NODE_HARNESS],
            input=json.dumps(fixture),
            text=True,
            capture_output=True,
            cwd=str(ROOT),
            timeout=60,
        )
        if proc.returncode != 0:
            self.fail(f"node harness exited {proc.returncode}: {proc.stderr[-2000:]}")
        try:
            return json.loads(proc.stdout)
        except Exception as exc:  # pragma: no cover
            self.fail(f"bad node harness output: {exc}\n{proc.stdout[-1000:]}\n{proc.stderr[-1000:]}")

    def test_explore_js_behaviour_in_node_vm(self):
        fixture = {
            "js": self.explore_js,
            "states": {"rows": parse_states_rows(self.states_page)},
            "compact": {"rows": parse_compact_rows(self.compact_pages["nlc"])},
            "pricing": {"rows": parse_pricing_rows(self.pricing_page)},
            "changes": {"cards": parse_change_cards(self.changes_page)},
            "dataset": {"rows": parse_field_rows(self.dataset_page), "publicFieldsCount": len(self.build.PUBLIC_FIELDS)},
        }
        result = self._run_node(fixture)
        if not result.get("ok"):
            self.fail("explore.js behaviour failures:\n" + "\n".join(result.get("failures", [])))
        self.assertGreaterEqual(result.get("checks", 0), 35)


NODE_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const fixture = JSON.parse(fs.readFileSync(0, 'utf8'));
const failures = [];
let checks = 0;
function check(cond, label) { checks++; if (!cond) failures.push(label); }
function eq(actual, expected, label) { check(JSON.stringify(actual) === JSON.stringify(expected), label + ' (got ' + JSON.stringify(actual) + ', expected ' + JSON.stringify(expected) + ')'); }

function parseSimple(el, sel) {
  const m = sel.match(/^([a-zA-Z0-9_-]+)?(?:#([\w-]+))?((?:\.[\w-]+)*)((?:\[[^\]]+\])*)$/);
  if (!m) return false;
  const tag = m[1], id = m[2], classes = m[3], attrs = m[4];
  if (tag && el.tagName.toLowerCase() !== tag.toLowerCase()) return false;
  if (id && el.attrs.id !== id) return false;
  if (classes) {
    for (const c of classes.split('.').filter(Boolean)) if (!el.classList.contains(c)) return false;
  }
  if (attrs) {
    const re = /\[([\w-]+)(?:(\^=|\$=|\*=|=)"([^"]*)")?\]/g;
    let a;
    while ((a = re.exec(attrs))) {
      const name = a[1], op = a[2], val = a[3];
      const actual = el.attrs[name];
      if (actual === undefined) return false;
      if (op === '=' && actual !== val) return false;
      if (op === '^=' && !String(actual).startsWith(val)) return false;
      if (op === '$=' && !String(actual).endsWith(val)) return false;
      if (op === '*=' && String(actual).indexOf(val) === -1) return false;
    }
  }
  return true;
}
function splitTop(sel) {
  const out = []; let cur = ''; let depth = 0;
  for (const ch of sel) {
    if (ch === '[') depth++;
    if (ch === ']') depth--;
    if (ch === ',' && depth === 0) { out.push(cur.trim()); cur = ''; } else cur += ch;
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}
function matchOne(el, sel) {
  const parts = sel.trim().split(/\s+/);
  if (parts.length === 1) return parseSimple(el, parts[0]);
  if (!parseSimple(el, parts[parts.length - 1])) return false;
  let anc = el.parentNode; let idx = parts.length - 2;
  while (anc && idx >= 0) {
    if (parseSimple(anc, parts[idx])) idx--;
    anc = anc.parentNode;
  }
  return idx < 0;
}
function matches(el, sel) { return splitTop(sel).some((s) => matchOne(el, s)); }

class El {
  constructor(tag, attrs, text) {
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    if (attrs) for (const [k, v] of Object.entries(attrs)) this.attrs[k] = v === true ? '' : String(v);
    this.children = [];
    this.parentNode = null;
    this._text = text === undefined ? '' : String(text);
    this._hidden = Object.prototype.hasOwnProperty.call(this.attrs, 'hidden');
    this.listeners = {};
    this.value = this.attrs.value || '';
    this.selectedIndex = 0;
    this.options = [];
    this.classList = {
      _arr: () => (this.attrs.class || '').split(/\s+/).filter(Boolean),
      contains: (c) => this.classList._arr().includes(c),
      add: (c) => { const a = this.classList._arr(); if (!a.includes(c)) { a.push(c); this.attrs.class = a.join(' '); } },
      remove: (c) => { this.attrs.class = this.classList._arr().filter((x) => x !== c).join(' '); },
      toggle: (c, force) => {
        const on = force === undefined ? !this.classList.contains(c) : !!force;
        if (on) this.classList.add(c); else this.classList.remove(c);
        return on;
      },
    };
  }
  get hidden() { return this._hidden; }
  set hidden(v) {
    this._hidden = !!v;
    if (this._hidden) this.attrs.hidden = ''; else delete this.attrs.hidden;
  }
  get id() { return this.attrs.id || ''; }
  get textContent() { return [this._text].concat(this.children.map((c) => c.textContent)).join(' '); }
  set textContent(v) { this._text = String(v); this.children = []; }
  getAttribute(n) { return Object.prototype.hasOwnProperty.call(this.attrs, n) ? this.attrs[n] : null; }
  setAttribute(n, v) { this.attrs[n] = String(v); }
  removeAttribute(n) { delete this.attrs[n]; }
  appendChild(c) {
    if (c.parentNode) c.parentNode.removeChild(c);
    c.parentNode = this; this.children.push(c); return c;
  }
  removeChild(c) {
    const i = this.children.indexOf(c);
    if (i >= 0) { this.children.splice(i, 1); c.parentNode = null; }
    return c;
  }
  contains(n) { while (n) { if (n === this) return true; n = n.parentNode; } return false; }
  matches(sel) { return matches(this, sel); }
  closest(sel) { let n = this; while (n) { if (n.matches && n.matches(sel)) return n; n = n.parentNode; } return null; }
  querySelectorAll(sel) {
    const out = [];
    const walk = (node) => {
      for (const c of node.children) {
        if (matches(c, sel)) out.push(c);
        walk(c);
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  dispatch(type, extra) {
    const ev = Object.assign({ type, target: this }, extra || {});
    (this.listeners[type] || []).forEach((fn) => fn(ev));
  }
  getBoundingClientRect() { return { top: 0 }; }
}

function makeDoc() {
  const html = new El('html');
  const body = new El('body');
  html.appendChild(body);
  const doc = {
    documentElement: html,
    body,
    querySelectorAll: (sel) => html.querySelectorAll(sel),
    querySelector: (sel) => html.querySelector(sel),
    getElementById: (id) => {
      const hit = html.querySelectorAll('[id="' + id + '"]');
      return hit[0] || null;
    },
  };
  return { doc, body, html };
}
function makeInput() { return new El('input', { type: 'search', 'data-filter': 'search', value: '' }); }
function makeChipGroup(name, entries) {
  const g = new El('div', { 'data-chip-group': name });
  for (const [value, label] of entries) {
    const cls = 'filter-chip' + (value === 'all' ? ' is-active' : '');
    g.appendChild(new El('button', { class: cls, 'data-chip': '', 'data-value': value, 'aria-pressed': value === 'all' ? 'true' : 'false' }, label));
  }
  return g;
}
function makeSelect(name, entries) {
  const s = new El('select', { 'data-filter': name });
  entries.forEach(([value, label]) => s.appendChild(new El('option', { value }, label)));
  s.options = s.children.slice();
  s.value = entries[0][0];
  return s;
}
function makeReset() { return new El('button', { type: 'button', class: 'btn btn-ghost btn-sm filter-reset', 'data-reset': '' }, 'Reset'); }
function makeCount(text) { return new El('span', { class: 'filter-count', 'data-filter-count': '', 'aria-live': 'polite' }, text); }
function makeEmpty(text) {
  const d = new El('div', { class: 'table-empty', 'data-filter-empty': '', hidden: '' });
  d.appendChild(new El('p', {}, text));
  d.appendChild(makeReset());
  return d;
}
function fire(root, type, target) { root.dispatch(type, { target }); }
function clickChip(root, groupName, value) {
  const g = root.querySelector('[data-chip-group="' + groupName + '"]');
  const chip = g.querySelectorAll('.filter-chip').find((b) => b.getAttribute('data-value') === value);
  if (!chip) throw new Error('missing chip ' + groupName + '=' + value);
  fire(root, 'click', chip);
}
function activeChip(root, groupName) {
  const g = root.querySelector('[data-chip-group="' + groupName + '"]');
  const chip = g.querySelector('.filter-chip.is-active');
  return chip ? chip.getAttribute('data-value') : null;
}
function setSearch(root, value) {
  const input = root.querySelector('[data-filter="search"]');
  input.value = value;
  fire(root, 'input', input);
}
function setSelect(root, name, value) {
  const sel = root.querySelector('[data-filter="' + name + '"]');
  sel.value = value;
  fire(root, 'change', sel);
}
function clickReset(root) { fire(root, 'click', root.querySelectorAll('[data-reset]')[0]); }
function visible(list) { return list.filter((r) => !r.hidden); }
function countText(root) { return root.querySelector('[data-filter-count]').textContent.trim(); }
function emptyShown(root) { return !root.querySelector('[data-filter-empty]').hidden; }
function run(doc, js) {
  const win = { addEventListener() {}, requestAnimationFrame() {}, pageYOffset: 0, innerHeight: 800 };
  const sandbox = { document: doc, window: win, setTimeout, console };
  vm.runInNewContext(js, sandbox, { filename: 'explore.js' });
}

// ---------- /states/ ----------
(function testStates() {
  const { doc, body } = makeDoc();
  const root = new El('div', { class: 'table-toolbar', role: 'search', 'data-explore': 'states', 'data-target': '#states-table' });
  root.appendChild(makeInput());
  root.appendChild(makeChipGroup('region', [['all', 'All (51)'], ['South', 'South'], ['West', 'West'], ['Midwest', 'Midwest'], ['Northeast', 'Northeast']]));
  root.appendChild(makeSelect('compact', [['all', 'All compacts'], ['nlc', 'NLC'], ['psypact', 'PSYPACT'], ['counseling', 'Counseling'], ['social-work', 'Social Work'], ['pt', 'PT'], ['imlc', 'IMLC']]));
  root.appendChild(makeSelect('sort', [['az', 'State A-Z'], ['active_desc', 'Most active compacts'], ['active_asc', 'Fewest active compacts']]));
  root.appendChild(makeReset());
  root.appendChild(makeCount('Showing 51 of 51 jurisdictions'));
  root.appendChild(makeEmpty('No jurisdictions match these filters.'));
  body.appendChild(root);
  const table = new El('table', { id: 'states-table' });
  const tbody = new El('tbody');
  fixture.states.rows.forEach((r) => tbody.appendChild(new El('tr', r.attrs, r.text)));
  table.appendChild(tbody); body.appendChild(table);
  run(doc, fixture.js);
  check(visible(tbody.children).length === 51, 'states initial 51 visible');
  check(countText(root) === 'Showing 51 of 51 jurisdictions', 'states initial count');
  setSearch(root, 'Texas');
  check(visible(tbody.children).length === 1 && visible(tbody.children)[0].getAttribute('data-code') === 'TX', 'states search Texas -> TX only');
  check(countText(root) === 'Showing 1 of 51 jurisdictions', 'states search Texas count');
  setSearch(root, 'TX');
  check(visible(tbody.children).length === 1 && visible(tbody.children)[0].getAttribute('data-state') === 'Texas', 'states search TX code');
  setSearch(root, 'CA');
  check(visible(tbody.children).length === 1 && visible(tbody.children)[0].getAttribute('data-state') === 'California', 'states search CA -> California only');
  // 2-character queries match state-name prefixes (not only two-letter codes)
  setSearch(root, 'ne');
  {
    const neVisible = visible(tbody.children);
    const expectedNe = fixture.states.rows.filter((r) => String(r.attrs['data-state'] || '').toLowerCase().startsWith('ne'));
    check(expectedNe.length > 2 && neVisible.length === expectedNe.length, 'states 2-char prefix search ne count');
    check(neVisible.every((r) => r.getAttribute('data-state').toLowerCase().startsWith('ne')) &&
      neVisible.every((r) => r.getAttribute('data-code') !== 'TX' && r.getAttribute('data-code') !== 'CA'), 'states 2-char prefix search ne rows');
  }
  setSearch(root, '');
  check(visible(tbody.children).length === 51, 'states clear search -> 51');
  setSelect(root, 'compact', 'nlc');
  check(visible(tbody.children).length === 40, 'states compact NLC -> 40');
  clickChip(root, 'region', 'West');
  check(visible(tbody.children).length === 8, 'states West + NLC -> 8');
  check(visible(tbody.children).every((r) => r.getAttribute('data-region') === 'West' && r.getAttribute('data-compacts').split(',').includes('nlc')), 'states West + NLC rows exact');
  clickReset(root);
  check(visible(tbody.children).length === 51 && activeChip(root, 'region') === 'all' && root.querySelector('[data-filter="compact"]').value === 'all' && !emptyShown(root), 'states reset -> 51 and controls cleared');
  check(countText(root) === 'Showing 51 of 51 jurisdictions', 'states reset count');
  setSelect(root, 'sort', 'active_desc');
  check(Number(tbody.children[0].getAttribute('data-active-count')) === 5, 'states sort most active first');
  setSelect(root, 'sort', 'active_asc');
  check(Number(tbody.children[0].getAttribute('data-active-count')) === 0, 'states sort fewest active first');
  setSelect(root, 'sort', 'az');
  check(tbody.children[0].getAttribute('data-state') === 'Alabama', 'states sort A-Z restores Alabama first');
  setSearch(root, 'zzzz');
  check(visible(tbody.children).length === 0 && emptyShown(root), 'states empty state shown');
  check(countText(root) === 'Showing 0 of 51 jurisdictions', 'states zero count');
  fire(root, 'click', root.querySelector('[data-filter-empty]').querySelectorAll('[data-reset]')[0]);
  check(visible(tbody.children).length === 51 && !emptyShown(root), 'states empty-state reset restores 51');
})();

// ---------- /compacts/nlc/ ----------
(function testCompact() {
  const { doc, body } = makeDoc();
  const root = new El('div', { class: 'table-toolbar', role: 'search', 'data-explore': 'compact', 'data-target': '#jurisdictions-table' });
  root.appendChild(makeChipGroup('status', [['all', 'All (51)'], ['active', 'Active (40)'], ['implementing', 'Implementing (1)'], ['pending_legislation', 'Pending (2)'], ['not_member', 'Not a member (8)']]));
  root.appendChild(makeInput());
  root.appendChild(makeSelect('sort', [['az', 'State A-Z'], ['status', 'Status']]));
  root.appendChild(makeReset());
  root.appendChild(makeCount('Showing 51 of 51 jurisdictions'));
  root.appendChild(makeEmpty('No jurisdictions match these filters.'));
  body.appendChild(root);
  const table = new El('table', { id: 'jurisdictions-table' });
  const tbody = new El('tbody');
  fixture.compact.rows.forEach((r) => tbody.appendChild(new El('tr', r.attrs, r.text)));
  table.appendChild(tbody); body.appendChild(table);
  run(doc, fixture.js);
  check(visible(tbody.children).length === 51, 'compact initial 51');
  clickChip(root, 'status', 'implementing');
  let vis = visible(tbody.children);
  check(vis.length === 1 && vis[0].getAttribute('data-state') === 'Massachusetts', 'compact implementing -> Massachusetts only');
  check(countText(root) === 'Showing 1 of 51 jurisdictions', 'compact implementing count');
  clickChip(root, 'status', 'not_member');
  check(visible(tbody.children).length === 8, 'compact not a member -> 8');
  clickChip(root, 'status', 'all');
  check(visible(tbody.children).length === 51, 'compact all -> 51');
  setSearch(root, 'CA');
  vis = visible(tbody.children);
  check(vis.length === 1 && vis[0].getAttribute('data-state') === 'California', 'compact search CA -> California only');
  setSearch(root, 'Texas');
  vis = visible(tbody.children);
  check(vis.length === 1 && vis[0].getAttribute('data-code') === 'TX', 'compact search Texas -> TX');
  setSearch(root, '');
  setSelect(root, 'sort', 'status');
  const ordered = tbody.children.map((r) => r.getAttribute('data-status'));
  const rank = { active: 0, implementing: 1, pending_legislation: 2, not_member: 3 };
  check(ordered.every((s, i) => i === 0 || rank[ordered[i - 1]] <= rank[s]), 'compact sort by status groups statuses');
  setSelect(root, 'sort', 'az');
  check(tbody.children[0].getAttribute('data-state') === 'Alabama', 'compact sort A-Z restores Alabama');
  setSearch(root, 'zzzz');
  check(visible(tbody.children).length === 0 && emptyShown(root), 'compact empty state shown');
  clickReset(root);
  check(visible(tbody.children).length === 51 && !emptyShown(root) && activeChip(root, 'status') === 'all', 'compact reset -> 51');
})();

// ---------- /pricing/ ----------
(function testPricing() {
  const { doc, body } = makeDoc();
  const root = new El('div', { class: 'table-toolbar', role: 'search', 'data-explore': 'pricing', 'data-target': '#included-routes-table' });
  root.appendChild(makeChipGroup('state', [['all', 'All (25)'], ['CA', 'CA (6)'], ['NY', 'NY (6)'], ['FL', 'FL (3)'], ['IL', 'IL (4)'], ['MA', 'MA (6)']]));
  root.appendChild(makeChipGroup('kind', [['all', 'All types'], ['endorsement', 'Endorsement (14)'], ['single_state_application', 'State application (11)']]));
  root.appendChild(makeInput());
  root.appendChild(makeReset());
  root.appendChild(makeCount('Showing 25 of 25 routes'));
  root.appendChild(makeEmpty('No routes match these filters.'));
  body.appendChild(root);
  const table = new El('table', { id: 'included-routes-table' });
  const tbody = new El('tbody');
  fixture.pricing.rows.forEach((r) => tbody.appendChild(new El('tr', r.attrs, r.text)));
  table.appendChild(tbody); body.appendChild(table);
  run(doc, fixture.js);
  check(visible(tbody.children).length === 25, 'pricing initial 25');
  clickChip(root, 'state', 'CA');
  check(visible(tbody.children).length === 6 && visible(tbody.children).every((r) => r.getAttribute('data-route-state') === 'CA'), 'pricing CA -> 6');
  check(countText(root) === 'Showing 6 of 25 routes', 'pricing CA count');
  clickChip(root, 'kind', 'endorsement');
  const inter = fixture.pricing.rows.filter((r) => r.attrs['data-route-state'] === 'CA' && r.attrs['data-route-kind'] === 'endorsement').length;
  const visibleInter = visible(tbody.children);
  check(visibleInter.length === inter && inter > 0, 'pricing CA + Endorsement exact intersection');
  check(visibleInter.every((r) => r.getAttribute('data-route-state') === 'CA' && r.getAttribute('data-route-kind') === 'endorsement'), 'pricing intersection rows exact');
  clickReset(root);
  check(visible(tbody.children).length === 25 && activeChip(root, 'state') === 'all' && activeChip(root, 'kind') === 'all', 'pricing reset -> 25');
  check(countText(root) === 'Showing 25 of 25 routes', 'pricing reset count');
  setSearch(root, 'psychology');
  const psych = fixture.pricing.rows.filter((r) => r.text.toLowerCase().includes('psychology')).length;
  check(psych > 0 && visible(tbody.children).length === psych, 'pricing search psychology exact');
  check(visible(tbody.children).every((r) => r.textContent.toLowerCase().includes('psychology')), 'pricing search psychology rows');
  setSearch(root, 'zzzz');
  check(visible(tbody.children).length === 0 && emptyShown(root), 'pricing empty state shown');
  clickReset(root);
  check(visible(tbody.children).length === 25 && !emptyShown(root), 'pricing reset after empty -> 25');
})();

// ---------- /changes/ ----------
(function testChanges() {
  const { doc, body } = makeDoc();
  const root = new El('div', { class: 'table-toolbar', role: 'search', 'data-explore': 'changes' });
  root.appendChild(makeChipGroup('compact', [['all', 'All'], ['nlc', 'NLC'], ['psypact', 'PSYPACT'], ['counseling', 'Counseling'], ['social-work', 'Social Work'], ['pt', 'PT'], ['imlc', 'IMLC']]));
  root.appendChild(makeChipGroup('group', [['all', 'All'], ['confirmed', 'Confirmed'], ['upcoming', 'Upcoming']]));
  root.appendChild(makeInput());
  root.appendChild(makeReset());
  const totalChanges = fixture.changes.cards.length;
  const upcomingCount = fixture.changes.cards.filter((c) => c.attrs['data-change-group'] === 'upcoming').length;
  root.appendChild(makeCount('Showing ' + totalChanges + ' of ' + totalChanges + ' changes'));
  root.appendChild(makeEmpty('No verified changes match these filters.'));
  body.appendChild(root);
  const sections = {
    confirmed: new El('section', { 'data-change-section': 'confirmed' }),
  };
  if (upcomingCount > 0) sections.upcoming = new El('section', { 'data-change-section': 'upcoming' });
  fixture.changes.cards.forEach((c) => {
    const card = new El('article', { class: 'card timeline-item', 'data-compact': c.attrs['data-compact'], 'data-change-group': c.attrs['data-change-group'] }, c.text);
    sections[c.attrs['data-change-group']].appendChild(card);
  });
  body.appendChild(sections.confirmed);
  if (sections.upcoming) body.appendChild(sections.upcoming);
  const allCards = () => doc.querySelectorAll('.timeline-item[data-change-group]');
  run(doc, fixture.js);
  check(visible(allCards()).length === totalChanges, 'changes initial ' + totalChanges);
  clickChip(root, 'compact', 'psypact');
  const psypactExpected = fixture.changes.cards.filter((c) => c.attrs['data-compact'] === 'psypact').length;
  check(visible(allCards()).length === psypactExpected && visible(allCards()).every((c) => c.getAttribute('data-compact') === 'psypact'), 'changes PSYPACT exact');
  if (sections.upcoming) check(sections.upcoming.hidden === true, 'changes PSYPACT hides empty upcoming section');
  clickChip(root, 'group', 'upcoming');
  if (upcomingCount > 0) {
    check(visible(allCards()).length === 0 && emptyShown(root), 'changes PSYPACT + Upcoming -> 0 and empty shown');
    check(sections.confirmed.hidden === true && sections.upcoming.hidden === true, 'changes zero-match hides empty group sections');
    clickReset(root);
    check(visible(allCards()).length === totalChanges && !emptyShown(root) && sections.confirmed.hidden === false && sections.upcoming.hidden === false, 'changes reset -> ' + totalChanges + ' and sections visible');
    clickChip(root, 'group', 'upcoming');
    const up = visible(allCards());
    check(up.length === upcomingCount && up.every((c) => c.getAttribute('data-change-group') === 'upcoming'), 'changes Upcoming -> ' + upcomingCount + ' upcoming cards');
    check(sections.confirmed.hidden === true && sections.upcoming.hidden === false, 'changes Upcoming shows only upcoming section');
    setSearch(root, 'zzzz');
    check(visible(allCards()).length === 0 && emptyShown(root), 'changes Upcoming + no keyword -> 0');
  } else {
    check(visible(allCards()).length === 0 && emptyShown(root), 'changes PSYPACT + Upcoming -> 0 and empty shown');
    check(sections.confirmed.hidden === true, 'changes zero-match hides empty group sections');
    clickReset(root);
    check(visible(allCards()).length === totalChanges && !emptyShown(root) && sections.confirmed.hidden === false, 'changes reset -> ' + totalChanges + ' and sections visible');
    clickChip(root, 'group', 'upcoming');
    check(visible(allCards()).length === 0 && emptyShown(root), 'changes Upcoming -> 0 (no future milestones)');
    check(sections.confirmed.hidden === true, 'changes Upcoming hides confirmed section');
    setSearch(root, 'zzzz');
    check(visible(allCards()).length === 0 && emptyShown(root), 'changes Upcoming + no keyword -> 0');
  }
  clickReset(root);
  setSearch(root, 'NLC');
  const nlcExpected = fixture.changes.cards.filter((c) => c.text.toLowerCase().includes('nlc')).length;
  check(nlcExpected > 0 && visible(allCards()).length === nlcExpected, 'changes keyword NLC exact');
  check(visible(allCards()).every((c) => c.textContent.toLowerCase().includes('nlc')), 'changes keyword rows match');
  clickReset(root);
  check(visible(allCards()).length === totalChanges && activeChip(root, 'compact') === 'all' && activeChip(root, 'group') === 'all', 'changes final reset -> ' + totalChanges);
})();

// ---------- /dataset/ ----------
(function testDataset() {
  const { doc, body } = makeDoc();
  const root = new El('div', { class: 'table-toolbar', role: 'search', 'data-explore': 'dataset' });
  root.appendChild(makeInput());
  root.appendChild(makeReset());
  const totalFields = fixture.dataset.rows.length;
  const splitAt = fixture.dataset.publicFieldsCount;
  root.appendChild(makeCount('Showing ' + totalFields + ' of ' + totalFields + ' fields'));
  root.appendChild(makeEmpty('No fields match that search.'));
  body.appendChild(root);
  const rowEls = [];
  [0, 1].forEach(() => {
    const table = new El('table', { class: 'data-table compact-table', 'data-field-table': '' });
    const tbody = new El('tbody');
    table.appendChild(tbody); body.appendChild(table);
  });
  const tbodies = doc.querySelectorAll('[data-field-table]').map((t) => t.querySelector('tbody'));
  fixture.dataset.rows.forEach((r, i) => {
    const tr = new El('tr', r.attrs, r.text);
    rowEls.push(tr);
    tbodies[i < splitAt ? 0 : 1].appendChild(tr);
  });
  run(doc, fixture.js);
  check(visible(rowEls).length === totalFields, 'dataset initial ' + totalFields);
  setSearch(root, 'fee');
  const feeExpected = fixture.dataset.rows.filter((r) => r.text.toLowerCase().includes('fee')).length;
  check(feeExpected > 0 && visible(rowEls).length === feeExpected, 'dataset fee exact');
  check(visible(rowEls).every((r) => r.textContent.toLowerCase().includes('fee')), 'dataset fee rows match');
  check(countText(root) === 'Showing ' + feeExpected + ' of ' + totalFields + ' fields', 'dataset fee count text');
  setSearch(root, 'zzzz');
  check(visible(rowEls).length === 0 && emptyShown(root), 'dataset empty state shown');
  check(countText(root) === 'Showing 0 of ' + totalFields + ' fields', 'dataset zero count');
  clickReset(root);
  check(visible(rowEls).length === totalFields && !emptyShown(root) && root.querySelector('[data-filter="search"]').value === '', 'dataset reset -> ' + totalFields);
  check(countText(root) === 'Showing ' + totalFields + ' of ' + totalFields + ' fields', 'dataset reset count');
})();

process.stdout.write(JSON.stringify({ ok: failures.length === 0, checks, failures }));
"""


if __name__ == "__main__":
    unittest.main(verbosity=2)
