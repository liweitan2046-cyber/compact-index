#!/usr/bin/env python3
"""V2-UI-BUGFIX offline regression tests.

Covers the seven live UI/CSS/interaction fixes without any network access:
1. .page-hero .canonical-definition contrast (WCAG AA >= 7:1)
2. global .btn-outline for the four video pages' Load YouTube video buttons
3. inline SVG brand mark (no cramped text "CI")
4. unified native-free <select> styling (no double arrows, right padding >= 32px)
5. mobile Reset secondary button + RN link underline alignment
6. checker preset aria-pressed cleared on manual select change
7. checker info-stack sticky on desktop + hidden mobile quick-filter scrollbar
Plus the read-only V2-UI-BUGFIX step in .github/workflows/pr-ci.yml.
"""

from __future__ import annotations

import importlib.util
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS_PATH = ROOT / "site" / "static" / "site.css"
BUILD_PATH = ROOT / "site" / "build.py"
CHECKER_JS_PATH = ROOT / "site" / "static" / "checker.js"
CI_PATH = ROOT / ".github" / "workflows" / "pr-ci.yml"
DIST_PATH = ROOT / "site" / "dist"
PUBLIC_PLAYBOOK_URL = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"
VIDEO_PAGES = (
    "/compacts/nlc/",
    "/compacts/nlc/california/",
    "/compacts/psypact/",
    "/guides/california-rn-endorsement/",
)


def load_build():
    spec = importlib.util.spec_from_file_location("compact_build_ui_bugfix", BUILD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _channel(value: float) -> float:
    value = value / 255.0
    return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb):
    r, g, b = rgb
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(fg, bg):
    l1 = relative_luminance(fg)
    l2 = relative_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def hex_rgb(value: str):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def blend(fg_rgb, alpha: float, bg_rgb):
    return tuple(fg_rgb[i] * alpha + bg_rgb[i] * (1 - alpha) for i in range(3))


def css_rules(css: str, selector: str):
    """Return declaration bodies for a literal selector (escaped)."""
    pattern = re.escape(selector) + r"\s*\{([^}]*)\}"
    return [m.group(1) for m in re.finditer(pattern, css)]


def last_rule(css: str, selector: str) -> str:
    bodies = css_rules(css, selector)
    if not bodies:
        raise AssertionError(f"missing CSS rule for {selector}")
    return bodies[-1]


def media_block(css: str, query: str, marker: str) -> str:
    """Return the first @media block for query that contains marker."""
    start = 0
    while True:
        idx = css.find(query, start)
        if idx < 0:
            raise AssertionError(f"missing media block {query} containing {marker}")
        # find the matching closing brace from the opening brace of the block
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


class V2UIBugfixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_env = {
            k: os.environ.get(k) for k in ("COMPACT_CHECKOUT_PLAYBOOK_URL", "COMPACT_JOBS_MODE")
        }
        if not os.environ.get("COMPACT_CHECKOUT_PLAYBOOK_URL"):
            os.environ["COMPACT_CHECKOUT_PLAYBOOK_URL"] = PUBLIC_PLAYBOOK_URL
        os.environ["COMPACT_JOBS_MODE"] = "live"
        cls.build = load_build()
        cls.css = CSS_PATH.read_text(encoding="utf-8")
        cls.build_src = BUILD_PATH.read_text(encoding="utf-8")
        cls.checker = CHECKER_JS_PATH.read_text(encoding="utf-8")
        cls.ci = CI_PATH.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        for k, v in cls._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # 1) Bug 1: hero canonical definition readable on the light page hero
    def test_hero_canonical_definition_contrast(self):
        rule = last_rule(self.css, ".page-hero .canonical-definition")
        self.assertIn("color: var(--ink-soft);", rule)
        self.assertIn("background: rgba(255, 253, 248, 0.86);", rule)
        self.assertIn("border-left-color: var(--teal);", rule)
        self.assertNotIn("#d6e7e1", rule)
        self.assertNotIn("rgba(255, 255, 255, 0.07)", rule)
        # Base (non-hero) rule keeps the same ink color for consistency.
        base_rules = css_rules(self.css, ".canonical-definition")
        self.assertTrue(any("color: var(--ink-soft);" in b and "background: rgba(255, 255, 255, 0.55);" in b
                            for b in base_rules))
        # WCAG contrast of --ink-soft (#314a4a) on the 86% warm surface over #f8f5ee
        ink_soft = hex_rgb("314a4a")
        hero_top = hex_rgb("f8f5ee")
        bg = blend((255, 253, 248), 0.86, hero_top)
        ratio = contrast_ratio(ink_soft, bg)
        self.assertGreaterEqual(round(ratio, 2), 7.0, f"contrast {ratio:.2f} < 7:1")
        self.assertGreaterEqual(round(contrast_ratio(ink_soft, hex_rgb("fffdf8")), 2), 7.0)
        # Built pages (when present) keep the canonical definition inside page-hero.
        for rel in ("pricing/index.html", "dataset/index.html"):
            path = DIST_PATH / rel
            if path.is_file():
                html = path.read_text(encoding="utf-8")
                self.assertIn('class="page-hero', html)
                self.assertIn('class="canonical-definition"', html)

    # 2) Bug 2: .btn-outline is global and the four video pages keep the class
    def test_btn_outline_global_and_video_pages(self):
        rule = last_rule(self.css, ".btn-outline")
        for token in (
            "background: #fff;",
            "border-color: var(--line-strong);",
            "color: var(--ink);",
        ):
            self.assertIn(token, rule)
        hover = last_rule(self.css, ".btn-outline:hover")
        self.assertIn("background: var(--teal-wash);", hover)
        self.assertIn("border-color: var(--teal);", hover)
        self.assertNotIn(".page-jobs .btn-outline", self.css)
        self.assertNotIn("btn-outline:hover { display: none", self.css)
        self.assertEqual(len(self.build.VIDEO_EMBEDS), 4)
        for path in VIDEO_PAGES:
            html = self.build.video_embed_html(path)
            self.assertIn('class="btn btn-outline video-load-btn"', html, path)
            self.assertIn(">Load YouTube video</button>", html, path)
        self.assertIn('class="btn btn-outline video-load-btn"', self.build_src)
        if (DIST_PATH / "index.html").is_file():
            for path in VIDEO_PAGES:
                page = DIST_PATH / path.strip("/") / "index.html"
                if page.is_file():
                    raw = page.read_text(encoding="utf-8")
                    self.assertIn('class="btn btn-outline video-load-btn"', raw, path)

    # 3) Bug 3: brand mark is a crisp 38x38 vector SVG mark, no cramped text "CI"
    def test_brand_mark_inline_svg(self):
        self.assertNotIn('<span class="brand-mark" aria-hidden="true">CI</span>', self.build_src)
        self.assertEqual(self.build_src.count('<span class="brand-mark" aria-hidden="true"></span>'), 2)
        header = self.build.site_header("home")
        footer = self.build.site_footer()
        for html in (header, footer):
            self.assertIn('<span class="brand-mark" aria-hidden="true"></span>', html)
            self.assertNotIn('<span class="brand-mark" aria-hidden="true">CI</span>', html)
        marks = css_rules(self.css, ".brand-mark")
        mark = next((b for b in marks if "width: 38px;" in b), "")
        self.assertIn("width: 38px;", mark)
        self.assertIn("height: 38px;", mark)
        self.assertTrue(all("letter-spacing: -0.04em" not in b for b in marks))
        # Vector mark is embedded inline as a zero-request data-URI SVG (viewBox 38x38),
        # not a DOM <svg> tag: test_gates requires exactly one <svg> (the map) on compact pages.
        uri = re.search(r'background-image:\s*url\("data:image/svg\+xml,([^"]+)"\)', mark)
        self.assertIsNotNone(uri, "brand mark must carry an inline data-URI SVG")
        svg = uri.group(1)
        self.assertIn("viewBox='0 0 38 38'", svg)
        self.assertIn("%3Cpath", svg)
        self.assertIn("%3C/svg%3E", svg)
        self.assertIn("%23ffffff", svg)
        self.assertIn("%23e8bd6a", svg)
        self.assertNotIn("CI", svg)
        dark = next((b for b in marks if "var(--m1-deep)" in b), "")
        self.assertIn("background-color: var(--m1-deep);", dark)
        self.assertNotIn("background:", dark)
        if (DIST_PATH / "index.html").is_file():
            raw = (DIST_PATH / "index.html").read_text(encoding="utf-8")
            self.assertNotIn('<span class="brand-mark" aria-hidden="true">CI</span>', raw)
            self.assertIn('<span class="brand-mark" aria-hidden="true"></span>', raw)
            nlc = DIST_PATH / "compacts" / "nlc" / "index.html"
            if nlc.is_file():
                self.assertEqual(nlc.read_text(encoding="utf-8").count("<svg"), 1,
                                 "compact page must keep exactly one <svg> (the interactive map)")

    # 4) Bug 4: unified <select> appearance none + one custom chevron + safe right padding
    def _right_padding(self, body: str):
        values = []
        for m in re.finditer(r"padding-right:\s*(\d+)px", body):
            values.append(int(m.group(1)))
        for m in re.finditer(r"(?<!-)padding:\s*([^;]+);", body):
            tokens = [t for t in m.group(1).split() if t]
            if not tokens:
                continue
            if len(tokens) == 1:
                tok = tokens[0]
            elif len(tokens) in (2, 3):
                tok = tokens[1]
            else:
                tok = tokens[1]
            pm = re.match(r"(\d+)px$", tok)
            if pm:
                values.append(int(pm.group(1)))
        return values

    def test_selects_unified_appearance_and_single_chevron(self):
        selectors = (".field select", ".jobs-sort select", ".rn-field select", ".rn-quick-state select")
        shared = re.search(
            r"(\.field select,\s*\.jobs-sort select,\s*\.rn-field select,\s*\.rn-quick-state select)\s*\{([^}]*)\}",
            self.css,
        )
        self.assertIsNotNone(shared, "missing grouped select rule")
        shared_body = shared.group(2)
        for token in (
            "-webkit-appearance: none;",
            "-moz-appearance: none;",
            "appearance: none;",
            "background-image: url(\"data:image/svg+xml,",
            "background-repeat: no-repeat;",
            "background-position: right 12px center;",
            "padding-right: 34px;",
        ):
            self.assertIn(token, shared_body)
        for selector in selectors:
            bodies = css_rules(self.css, selector)
            self.assertTrue(bodies, f"missing rules for {selector}")
            for body in bodies:
                self.assertNotIn("appearance: auto", body)
                for right_pad in self._right_padding(body):
                    self.assertGreaterEqual(right_pad, 32, f"{selector} right padding {right_pad}px < 32px")
            # The shared (last) rule applies the single custom chevron to every select.
            self.assertIn("padding-right: 34px;", shared_body)

    # 5) Bug 5: compact mobile Reset button + RN link underline hugs the text
    def test_mobile_reset_button_and_rn_link(self):
        resets = css_rules(self.css, ".form-actions .reset-btn")
        reset = next((b for b in resets if "border: 0;" in b), "")
        for token in (
            "width: auto;",
            "align-self: center;",
            "min-height: 44px;",
            "padding: 8px 14px;",
            "border: 0;",
            "background: transparent;",
            "color: var(--m1-muted);",
            "text-decoration: underline;",
            "text-underline-offset: 3px;",
        ):
            self.assertIn(token, reset)
        reset_hover = last_rule(self.css, ".form-actions .reset-btn:hover")
        self.assertIn("background: transparent;", reset_hover)
        self.assertIn("transform: none;", reset_hover)
        mobile = media_block(self.css, "@media (max-width: 600px) {", ".form-actions .reset-btn")
        m_reset = re.search(r"\.form-actions \.reset-btn\s*\{([^}]*)\}", mobile)
        self.assertIsNotNone(m_reset)
        self.assertIn("width: auto;", m_reset.group(1))
        self.assertIn("align-self: center;", m_reset.group(1))
        self.assertNotIn("width: 100%", m_reset.group(1))
        # Existing M1.3 contract stays intact for the primary form button.
        self.assertIn(".form-actions .btn { width: 100%; min-height: 48px; }", self.css)

        rn_link = media_block(self.css, "@media (max-width: 600px) {", ".home-rn-link")
        m_link = re.search(r"\.home-rn-link\s*\{([^}]*)\}", rn_link)
        self.assertIsNotNone(m_link)
        body = m_link.group(1)
        self.assertIn("display: inline-flex; align-items: center; min-height: 44px;", rn_link)
        self.assertIn("border-bottom: 0;", body)
        self.assertIn("text-decoration: underline;", body)
        self.assertIn("text-underline-offset: 4px;", body)
        self.assertIn("text-decoration-color: rgba(12, 107, 99, 0.45);", body)

    # 6) Bug 6: manual select change clears preset pressed state
    def test_checker_change_clears_preset_state(self):
        change_blocks = re.findall(
            r'addEventListener\("change",\s*function\s*\(\)\s*\{(.*?)\n\s*\}\);',
            self.checker,
            flags=re.S,
        )
        self.assertGreaterEqual(len(change_blocks), 2)
        for block in change_blocks:
            first = block.strip().splitlines()[0].strip()
            self.assertEqual(first, 'setPresetState(form, "");')
        main_handler = re.search(
            r'\[compactSel, homeSel, targetSel\]\.forEach\(function \(sel\) \{\s*'
            r'sel\.addEventListener\("change", function \(\) \{(.*?)\n\s*\}\);',
            self.checker,
            flags=re.S,
        )
        self.assertIsNotNone(main_handler)
        self.assertIn("if (sel === compactSel) syncHomeHint();", main_handler.group(1))
        self.assertIn("if (sel === compactSel) syncNlcLicense(false);", main_handler.group(1))
        nlc_handler = re.search(
            r'if \(nlcSel\) \{\s*nlcSel\.addEventListener\("change", function \(\) \{(.*?)\n\s*\}\);',
            self.checker,
            flags=re.S,
        )
        self.assertIsNotNone(nlc_handler)
        self.assertTrue(nlc_handler.group(1).strip().startswith('setPresetState(form, "");'))
        # buildResult call path remains unchanged.
        self.assertIn("var result = buildResult(compact, h, t);", self.checker)
        self.assertIn("function buildResult(compact, home, target) {", self.checker)
        pressed = last_rule(self.css, '.preset-btn[aria-pressed="true"]')
        self.assertIn("border-color: var(--m1-accent);", pressed)
        self.assertIn("background: var(--m1-accent-wash);", pressed)
        self.assertIn("color: var(--m1-accent-dark);", pressed)

    # 7) Bug 7: desktop sticky info-stack + hidden mobile quick-filter scrollbar
    def test_checker_sticky_and_quick_filters_scrollbar(self):
        sticky = media_block(self.css, "@media (min-width: 981px) {", ".checker-page-grid .info-stack")
        self.assertIn(".checker-page-grid .info-stack { position: sticky; top: 88px; }", sticky)
        self.assertIn(".checker-page-grid { grid-template-columns: 1fr; }", self.css)
        mobile = media_block(self.css, "@media (max-width: 600px) {", ".jobs-quick-filters::-webkit-scrollbar")
        self.assertIn("scrollbar-width: none;", mobile)
        self.assertIn("-ms-overflow-style: none;", mobile)
        self.assertIn(".jobs-quick-filters::-webkit-scrollbar { display: none; }", mobile)
        self.assertIn(".jobs-quick-filters { flex-wrap: nowrap; overflow-x: auto;", mobile)

    # CI: read-only V2-UI-BUGFIX step follows V2-B01 and keeps contents: read
    def test_mobile_topline_shows_independent_disclaimer(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        self.assertNotIn(".topline-right { display: none; }", css)
        self.assertIn(".topline-right { display: inline; margin-left: 0; opacity: 0.88; }", css)
        mobile = css[css.index("@media (max-width: 600px)"):]
        self.assertIn(".topline-right { display: inline; flex: 1 0 100%; margin-left: 0; opacity: 0.88; }", mobile)
        self.assertIn(".topline .wrap > span { min-width: 0; overflow-wrap: anywhere; }", mobile)

    def test_ci_workflow_has_readonly_ui_bugfix_step(self):
        self.assertIn("permissions:\n  contents: read", self.ci)
        self.assertNotIn("contents: write", self.ci)
        self.assertIn("python -B -X utf8 tools/run_ci_gates.py", self.ci)
        self.assertIn("requirements-ci.txt", self.ci)
        runner = (ROOT / "tools" / "run_ci_gates.py").read_text(encoding="utf-8")
        self.assertIn("tools/test_v2_ui_bugfix.py", runner)
        self.assertIn("tools/test_v2_b01_conversion_ux.py", runner)
        b01 = runner.index("tools/test_v2_b01_conversion_ux.py")
        bugfix = runner.index("tools/test_v2_ui_bugfix.py")
        gates = runner.index("tools/test_data_gates.py")
        self.assertLess(b01, bugfix)
        self.assertLess(bugfix, gates)
        try:
            import yaml
        except Exception:
            return
        parsed = yaml.safe_load(self.ci)
        self.assertEqual(parsed.get("permissions"), {"contents": "read"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
