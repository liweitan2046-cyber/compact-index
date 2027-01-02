#!/usr/bin/env python3
"""V2-EDITORIAL-POLISH offline tests.

Covers the warm editorial design system, self-hosted fonts, Playbook previews,
information SVG diagrams, desktop-collapsed job filters and the read-only CI
step without any network access.
"""

from __future__ import annotations

import importlib.util
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "site" / "static"
CSS_PATH = STATIC / "site.css"
BUILD_PATH = ROOT / "site" / "build.py"
CI_PATH = ROOT / ".github" / "workflows" / "pr-ci.yml"
DIST_PATH = ROOT / "site" / "dist"
PUBLIC_PLAYBOOK_URL = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"
EXPECTED_COMPACTS = ("nlc", "psypact", "counseling", "social-work", "pt", "imlc")


def load_build():
    spec = importlib.util.spec_from_file_location("compact_build_editorial_polish", BUILD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def need(pattern: str, text: str, label: str, flags: int = 0):
    match = re.search(pattern, text, flags)
    if not match:
        raise AssertionError(f"missing pattern for {label}: {pattern}")
    return match


def media_block(css: str, query: str, marker: str) -> str:
    start = 0
    while True:
        idx = css.find(query, start)
        if idx < 0:
            raise AssertionError(f"missing media block {query} containing {marker}")
        open_idx = css.find("{", idx)
        depth = 0
        end = None
        for pos in range(open_idx, len(css)):
            ch = css[pos]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = pos
                    break
        block = css[idx:end + 1] if end is not None else ""
        if marker in block:
            return block
        start = idx + len(query)


class EditorialPolishTests(unittest.TestCase):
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
        os.environ["COMPACT_DATASET_DOI_URL"] = "https://doi.org/10.5281/zenodo.25232226"
        os.environ["COMPACT_SAME_AS_URLS"] = (
            "https://github.com/liweitan2046-cyber/compact-index/releases/tag/v0.1.0,"
            "https://doi.org/10.5281/zenodo.25232226"
        )
        os.environ["COMPACT_RELEASE_BUILD"] = "1"
        os.environ["COMPACT_PRODUCTION_RELEASE"] = "1"
        os.environ["COMPACT_JOBS_MODE"] = "live"
        cls.build = load_build()
        cls.css = CSS_PATH.read_text(encoding="utf-8")
        cls.build_src = BUILD_PATH.read_text(encoding="utf-8")
        cls.ci = CI_PATH.read_text(encoding="utf-8")
        cls.home = cls.build.page_home()
        cls.pricing = cls.build.page_pricing()
        cls.guide = cls.build.page_guide_ca_rn()
        cls.method = cls.build.page_method()
        cls.remote_rn = cls.build.page_remote_rn()

    @classmethod
    def tearDownClass(cls):
        for k, v in cls._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # 1) Self-hosted variable WOFF2 fonts, preload, @font-face, zero external font hosts
    def test_fonts_self_hosted_size_preload_and_no_external_hosts(self):
        fonts = STATIC / "fonts"
        files = sorted(fonts.glob("*.woff2"))
        names = [p.name for p in files]
        self.assertEqual(names, ["newsreader-latin.woff2", "plus-jakarta-sans-latin.woff2"], names)
        total = 0
        for path in files:
            self.assertTrue(path.read_bytes()[:4] == b"wOF2", f"{path.name} is not a WOFF2 file")
            total += path.stat().st_size
        self.assertLessEqual(total, 122_880, f"woff2 total {total} > 120 KB")
        notice = (fonts / "OFL-NOTICE.txt").read_text(encoding="utf-8")
        for token in ("Newsreader", "Plus Jakarta Sans", "SIL Open Font License", "Version 1.1"):
            self.assertIn(token, notice)
        # Every page preloads both fonts from the same origin.
        for href in ("/assets/fonts/newsreader-latin.woff2", "/assets/fonts/plus-jakarta-sans-latin.woff2"):
            token = f'<link rel="preload" as="font" type="font/woff2" href="{href}" crossorigin>'
            self.assertIn(token, self.home, href)
            self.assertIn(token, self.pricing, href)
            self.assertIn(token, self.remote_rn, href)
        # CSS @font-face rules with font-display: swap and metric-matched fallbacks.
        for family, src in (
            ("Newsreader", "/assets/fonts/newsreader-latin.woff2"),
            ("Plus Jakarta Sans", "/assets/fonts/plus-jakarta-sans-latin.woff2"),
        ):
            face = need(
                r'@font-face\s*\{[^}]*font-family:\s*"' + re.escape(family) + r'";[^}]*\}',
                self.css,
                f"@font-face {family}",
            ).group(0)
            self.assertIn(src, face)
            self.assertIn("font-weight: 200 800;", face)
            self.assertIn("font-display: swap;", face)
        fallbacks = re.findall(r'@font-face\s*\{([^}]*Fallback[^}]*)\}', self.css)
        self.assertEqual(len(fallbacks), 2)
        for body in fallbacks:
            self.assertIn("size-adjust:", body)
            self.assertIn("ascent-override:", body)
            self.assertIn("descent-override:", body)
        # Zero external font requests in CSS, build source or built HTML.
        for label, text in (("site.css", self.css), ("build.py", self.build_src), ("home", self.home)):
            for bad in ("fonts.googleapis.com", "fonts.gstatic.com", "fonts.bunny.net"):
                self.assertNotIn(bad, text, f"{label} references {bad}")
        if (DIST_PATH / "index.html").is_file():
            for path in list(DIST_PATH.rglob("*.html")) + list(DIST_PATH.rglob("*.css")):
                raw = path.read_text(encoding="utf-8", errors="replace")
                for bad in ("fonts.googleapis.com", "fonts.gstatic.com"):
                    self.assertNotIn(bad, raw, f"{path.name} references {bad}")

    # 2) Unified warm-paper palette, editorial fonts and reduced radii
    def test_warm_editorial_theme_palette_fonts_and_radii(self):
        for token in (
            "--bg: #faf9f5;",
            "--surface-2: #f3efe6;",
            "--surface: #ffffff;",
            "--ink: #0f2426;",
            "--ink-soft: #314a4a;",
            "--muted: #586966;",
            "--line: #dfd9cc;",
            "--line-strong: #c9c0ae;",
            "--teal: #0b6b63;",
            "--teal-dark: #084b46;",
            "--teal-deep: #0c2527;",
            "--teal-wash: #e4f0ec;",
            "--radius-sm: 4px;",
            "--radius: 6px;",
            "--radius-lg: 8px;",
            '"Newsreader", "Newsreader Fallback", Georgia',
            '"Plus Jakarta Sans", "Plus Jakarta Sans Fallback"',
        ):
            self.assertIn(token, self.css, token)
        root = self.css[: self.css.index("}", self.css.index(":root {"))]
        self.assertIn("--bg: #faf9f5;", root)
        m1 = self.css[self.css.index("--m1-bg"):]
        for token in (
            "--m1-bg: #faf9f5;",
            "--m1-bg-soft: #f3efe6;",
            "--m1-ink: #0f2426;",
            "--m1-accent: #0b6b63;",
            "--m1-font: var(--font-sans);",
        ):
            self.assertIn(token, m1)
        self.assertNotIn("#f5f7f6", self.css)
        self.assertNotIn("--m1-bg: #ffffff", self.css)
        self.assertIn("background: rgba(250, 249, 245, 0.95);", self.css)
        self.assertIn(".page-jobs { background: var(--m1-bg);", self.css)
        self.assertIn(".page-home { background: var(--m1-bg);", self.css)
        self.assertIn(".home-hero { background: #faf9f5;", self.css)
        # Headings use the serif face sitewide, including home and jobs titles.
        self.assertIn(".page-home main h1, .page-home main h2, .page-home main h3 { font-family: var(--font-serif);", self.css)
        self.assertRegex(self.css, r"\.page-jobs main h1,[^{]*\{[^}]*font-family: var\(--font-serif\);")
        self.assertRegex(self.css, r"\.product-amount \{[^}]*font-family: var\(--font-serif\);")
        # Reduced radii: no large plastic corners remain except intentional pills.
        radii = [int(x) for x in re.findall(r"border-radius: (\d+)px;", self.css)]
        # 99px/999px are intentional pill badges; everything else must stay <= 8px.
        panel_radii = [r for r in radii if r not in (99, 999)]
        self.assertLessEqual(max(panel_radii), 8, f"large border-radius remains: {max(panel_radii)}px")
        self.assertGreaterEqual(self.css.count("border-radius: 6px;"), 40)
        self.assertGreaterEqual(len(radii), 100)
        # No heavy blurred shadow tokens survive.
        self.assertNotIn("0 24px 60px", self.css)
        self.assertNotIn("0 12px 30px", self.css)

    # 3) /pricing/ real Playbook previews, Creem path and included routes intact
    def test_pricing_playbook_previews_and_commerce_path_intact(self):
        for name, max_bytes in (
            ("playbook-manual-preview.webp", 81_920),
            ("playbook-csv-preview.webp", 81_920),
        ):
            path = STATIC / "images" / name
            self.assertTrue(path.is_file(), name)
            data = path.read_bytes()
            self.assertEqual(data[:4], b"RIFF")
            self.assertEqual(data[8:12], b"WEBP")
            self.assertLessEqual(len(data), max_bytes, f"{name}: {len(data)} bytes")
            m = re.search(r'<img src="/assets/images/' + re.escape(name) + r'"[^>]*>', self.pricing)
            self.assertIsNotNone(m, f"pricing missing {name}")
            tag = m.group(0)
            for attr in ('width="', 'height="', 'loading="lazy"', 'decoding="async"', 'alt="'):
                self.assertIn(attr, tag, f"{name} missing {attr}")
            alt = re.search(r'alt="([^"]*)"', tag).group(1)
            self.assertGreater(len(alt.split()), 6, f"{name} alt should be descriptive")
        # The manual preview appears once as <img>, once as its full-size link,
        # and once as the Product JSON-LD image.
        self.assertEqual(self.pricing.count('src="/assets/images/playbook-manual-preview.webp"'), 1)
        self.assertEqual(self.pricing.count('href="/assets/images/playbook-manual-preview.webp"'), 1)
        self.assertEqual(self.pricing.count("playbook-manual-preview.webp"), 3)
        self.assertIn('"image":"https://compactindex.com/assets/images/playbook-manual-preview.webp"', self.pricing)
        self.assertEqual(self.pricing.count('src="/assets/images/playbook-csv-preview.webp"'), 1)
        self.assertEqual(self.pricing.count('href="/assets/images/playbook-csv-preview.webp"'), 1)
        self.assertEqual(self.pricing.count("playbook-csv-preview.webp"), 2)
        for name in ("playbook-manual-preview.webp", "playbook-csv-preview.webp"):
            link = re.search(
                r'<a[^>]+href="/assets/images/' + re.escape(name) + r'"[^>]*>',
                self.pricing,
            )
            self.assertIsNotNone(link, f"pricing missing full-size link for {name}")
            self.assertIn('target="_blank"', link.group(0))
            self.assertIn('rel="noopener"', link.group(0))
        self.assertEqual(self.pricing.count("Open full-size sample &nearr;"), 2)
        # Commerce path, $39 wording and the 25-route table stay intact.
        self.assertIn(f'href="{PUBLIC_PLAYBOOK_URL}" target="_blank" rel="noopener">Get the Playbook — $39', self.pricing)
        self.assertIn('id="included-routes"', self.pricing)
        self.assertIn("25 routes across 5 states (CA, NY, FL, IL, MA)", self.pricing)
        self.assertNotIn("only paid product", self.pricing.lower())
        self.assertIn("The only self-serve individual product currently offered is the $39 one-time State-to-State Licensure Playbook", self.pricing)
        self.assertIn("Applicable local sales tax or VAT is calculated at checkout by billing address.", self.pricing)
        section = self.pricing[self.pricing.index('id="included-routes"'):]
        section = section[: section.index("</section>")]
        rows = re.findall(r'<tr data-route-state="[^"]+" data-route-kind="[^"]+">\s*<td>', section)
        self.assertEqual(len(rows), 25, "25 included route rows must remain intact")
        self.assertIn('class="price-action"', self.pricing)

    # 4) Information SVG diagrams and home compact identifiers
    def test_information_diagrams_and_compact_icons(self):
        expected = {
            "ca-rn-pathway-diagram.svg": "/assets/diagrams/ca-rn-pathway-diagram.svg",
            "verification-workflow-diagram.svg": "/assets/diagrams/verification-workflow-diagram.svg",
        }
        for name, src in expected.items():
            path = STATIC / "diagrams" / name
            self.assertTrue(path.is_file(), name)
            data = path.read_bytes()
            self.assertLessEqual(len(data), 10_240, f"{name}: {len(data)} bytes")
            self.assertIn(b"<svg", data)
            self.assertIn(b"</svg>", data)
            html = self.guide if "ca-rn" in name else self.method
            m = re.search(r'<img src="' + re.escape(src) + r'"[^>]*>', html)
            self.assertIsNotNone(m, f"missing {src} img")
            tag = m.group(0)
            for attr in ('width="', 'height="', 'loading="lazy"', 'decoding="async"', 'alt="'):
                self.assertIn(attr, tag, f"{src} missing {attr}")
            alt = re.search(r'alt="([^"]*)"', tag).group(1)
            self.assertGreater(len(alt.split()), 6)
        # Three-step guide labels live inside the vector asset.
        ca_svg = (STATIC / "diagrams" / "ca-rn-pathway-diagram.svg").read_text(encoding="utf-8")
        for token in ("CHECK COMPACT STATUS", "Non-Compact", "Endorsement Checklist", "BRN"):
            self.assertIn(token, ca_svg)
        # Four original steps remain, plus the workflow image.
        for token in ("From official page to public record", "verification-workflow-diagram.svg"):
            self.assertIn(token, self.method)
        method_svg = (STATIC / "diagrams" / "verification-workflow-diagram.svg").read_text(encoding="utf-8")
        for token in ("Official Commission", "Excerpt", "Cross-Check", "Change Feed"):
            self.assertIn(token, method_svg)
        # Six restrained compact icons on the home directory.
        for slug in EXPECTED_COMPACTS:
            path = STATIC / "diagrams" / f"compact-{slug}.svg"
            self.assertTrue(path.is_file(), path.name)
            self.assertLessEqual(path.stat().st_size, 10_240)
            tag = f'src="/assets/diagrams/compact-{slug}.svg" width="22" height="22" loading="lazy" decoding="async" alt=""'
            self.assertIn(tag, self.home)
        # None of these images use DOM <svg>; compact page keeps exactly one map SVG.
        self.assertNotIn("<svg class=\"diagram", self.home)
        nlc = self.build.page_compact("nlc")
        self.assertEqual(nlc.count("<svg"), 1, "compact page must keep exactly one DOM <svg> (the map)")
        if (DIST_PATH / "compacts" / "nlc" / "index.html").is_file():
            raw = (DIST_PATH / "compacts" / "nlc" / "index.html").read_text(encoding="utf-8")
            self.assertEqual(raw.count("<svg"), 1)

    # 5) /jobs/remote-rn/ desktop filter panel collapsed with visible All filters toggle
    def test_jobs_filters_desktop_collapsed_and_toggle_visible(self):
        self.assertIn('aria-controls="jobs-filters">All filters<span class="jobs-filter-badge"', self.remote_rn)
        self.assertIn('class="jobs-filters" id="jobs-filters" data-jobs-filters', self.remote_rn)
        self.assertIn("<div class=\"jobs-quick-filters\" data-jobs-quick-filters", self.remote_rn)
        # Base desktop rules: panel hidden until .is-open; toggle visible inline-flex.
        rule_at = self.css.index(".jobs-filters { display: none;")
        base = self.css[: self.css.index("@media (max-width: 900px)", rule_at)]
        self.assertIn(".jobs-filters { display: none;", base)
        self.assertIn(".jobs-filters.is-open { display: block; }", base)
        self.assertRegex(base, r"\.jobs-filter-toggle \{[^}]*display: inline-flex;")
        self.assertRegex(base, r"\.jobs-toolbar \{[^}]*grid-template-areas: \"toggle search count clear sort\";")
        # Mobile disclosure contract still present.
        mobile = media_block(self.css, "@media (max-width: 900px) {", ".jobs-filters.is-open")
        self.assertIn(".jobs-filters { display: none;", mobile)
        self.assertIn(".jobs-filters.is-open { display: block; max-height: 82vh; overflow-y: auto; overscroll-behavior: contain; }", mobile)
        self.assertIn(".jobs-filter-toggle", mobile)
        if (DIST_PATH / "jobs" / "remote-rn" / "index.html").is_file():
            raw = (DIST_PATH / "jobs" / "remote-rn" / "index.html").read_text(encoding="utf-8")
            self.assertIn(">All filters<span", raw)

    # 6) Cache headers and asset copy configuration
    def test_cache_headers_and_copied_assets(self):
        headers = self.build.build_headers()
        blocks = {}
        for chunk in headers.strip().split("\n\n"):
            lines = [line for line in chunk.splitlines() if line.strip()]
            if not lines:
                continue
            selector = lines[0].strip()
            headers_map = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.strip().split(":", 1)
                    headers_map[k.lower()] = v.strip()
            if headers_map:
                blocks[selector] = headers_map
        self.assertEqual(blocks["/assets/fonts/*"]["cache-control"], "public, max-age=31536000, immutable")
        self.assertEqual(blocks["/assets/images/*"]["cache-control"], "public, max-age=86400")
        self.assertEqual(blocks["/assets/diagrams/*"]["cache-control"], "public, max-age=86400")
        self.assertNotIn("/assets/*", blocks)
        src = self.build_src
        for token in ('fonts_src.glob("*.woff2")', 'images_src.glob("*.webp")', 'diagrams_src.glob("*.svg")'):
            self.assertIn(token, src)

    # 7) Read-only CI step delegates to the shared gate runner and keeps contents: read
    def test_ci_workflow_has_readonly_editorial_polish_step(self):
        self.assertIn("permissions:\n  contents: read", self.ci)
        self.assertNotIn("contents: write", self.ci)
        self.assertIn("python -B -X utf8 tools/run_ci_gates.py", self.ci)
        self.assertIn("requirements-ci.txt", self.ci)
        runner = (ROOT / "tools" / "run_ci_gates.py").read_text(encoding="utf-8")
        self.assertIn("tools/test_v2_editorial_polish.py", runner)
        self.assertIn("tools/test_v2_ui_bugfix.py", runner)
        bugfix = runner.index("tools/test_v2_ui_bugfix.py")
        editorial = runner.index("tools/test_v2_editorial_polish.py")
        gates = runner.index("tools/test_data_gates.py")
        self.assertLess(bugfix, editorial)
        self.assertLess(editorial, gates)
        try:
            import yaml
        except Exception:
            return
        parsed = yaml.safe_load(self.ci)
        self.assertEqual(parsed.get("permissions"), {"contents": "read"})
        steps = parsed["jobs"]["pr-ci"]["steps"]
        self.assertTrue(any("tools/run_ci_gates.py" in str(s.get("run", "")) for s in steps))


if __name__ == "__main__":
    unittest.main(verbosity=2)
