#!/usr/bin/env python3
"""V2-A02 P1-04 regression tests: privacy and third-party request tightening.

Covers funnel.js (no-referrer beacons + path-only dataLayer), footer (no Findly
hotlinked image), click-to-load YouTube placeholders on the four video pages,
the aligned /terms/#privacy-policy disclosures and the /__funnel/* headers.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_PATH = ROOT / "site" / "build.py"
FUNNEL_PATH = ROOT / "site" / "static" / "funnel.js"
NAV_PATH = ROOT / "site" / "static" / "nav.js"
CSS_PATH = ROOT / "site" / "static" / "site.css"
DIST_PATH = ROOT / "site" / "dist"
PUBLIC_PLAYBOOK_URL = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"
VIDEO_PAGES = (
    "/compacts/nlc/",
    "/compacts/nlc/california/",
    "/compacts/psypact/",
    "/guides/california-rn-endorsement/",
)


def load_build():
    spec = importlib.util.spec_from_file_location("compact_build_a02", BUILD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class V2A02PrivacyFunnelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_env = {
            k: os.environ.get(k) for k in ("COMPACT_CHECKOUT_PLAYBOOK_URL", "COMPACT_JOBS_MODE")
        }
        if not os.environ.get("COMPACT_CHECKOUT_PLAYBOOK_URL"):
            os.environ["COMPACT_CHECKOUT_PLAYBOOK_URL"] = PUBLIC_PLAYBOOK_URL
        os.environ["COMPACT_JOBS_MODE"] = "live"
        cls.build = load_build()
        cls.funnel = FUNNEL_PATH.read_text(encoding="utf-8")
        cls.nav = NAV_PATH.read_text(encoding="utf-8")
        cls.css = CSS_PATH.read_text(encoding="utf-8")
        cls.terms = cls.build.page_terms()

    @classmethod
    def tearDownClass(cls):
        for k, v in cls._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # 1) funnel.js: no-referrer + dataLayer never carries checkout URL / query
    def test_funnel_js_no_referrer_and_path_only_datalayer(self):
        self.assertIn("referrerPolicy:'no-referrer'", self.funnel)
        self.assertIn("encodeURIComponent(name)", self.funnel)
        for forbidden in ("location.search", "location.href", "a.href", "document.referrer", "document.cookie"):
            self.assertNotIn(forbidden, self.funnel, f"funnel.js must not read {forbidden}")
        self.assertIn("target:'creem_checkout'", self.funnel)
        self.assertGreaterEqual(self.funnel.count("page:location.pathname"), 3)
        for ev in ("pricing_view", "pricing_click", "creem_checkout_click", "checker_result"):
            self.assertIn(ev, self.funnel)

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available")
        harness = r"""
const fs = require("fs");
const vm = require("vm");
const src = fs.readFileSync(process.argv[1], "utf8");
const calls = [];
let clickHandler = null;
let moCb = null;
const el = { hidden: false, _t: "idle", getAttribute(k) { return k === "data-result-type" ? this._t : null; } };
const ctx = { console, location: { pathname: "/pricing/", search: "?checkout_id=chk_secret_999&utm_source=x" } };
ctx.window = ctx;
ctx.window.fetch = function (url, init) { calls.push({ url: String(url), init: init }); return Promise.resolve(); };
ctx.fetch = ctx.window.fetch;
ctx.document = {
  addEventListener: function (ev, fn) { if (ev === "click") clickHandler = fn; },
  querySelectorAll: function (sel) { return sel.indexOf("data-checker-result") !== -1 ? [el] : []; }
};
ctx.MutationObserver = function (cb) { moCb = cb; this.observe = function () {}; };
vm.createContext(ctx);
vm.runInContext(src, ctx);
el._t = "eligible";
moCb();
const creem = { closest: function (sel) { return sel.indexOf("creem.io") !== -1 ? creem : null; } };
const pricing = { closest: function (sel) { return sel.indexOf("/pricing/") !== -1 ? pricing : null; } };
clickHandler({ target: creem });
clickHandler({ target: creem });
clickHandler({ target: pricing });
console.log(JSON.stringify({ calls: calls, dataLayer: ctx.dataLayer || [] }));
"""
        proc = subprocess.run(
            [node, "-e", harness, str(FUNNEL_PATH)],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        urls = [c["url"] for c in out["calls"]]
        self.assertEqual(urls, [
            "/__funnel/pricing_view",
            "/__funnel/checker_result",
            "/__funnel/creem_checkout_click",
            "/__funnel/pricing_click",
        ])
        for c in out["calls"]:
            self.assertEqual(c["init"].get("referrerPolicy"), "no-referrer")
            self.assertEqual(c["init"].get("method"), "GET")
            self.assertEqual(c["init"].get("cache"), "no-store")
        dl = out["dataLayer"]
        self.assertEqual([e["event"] for e in dl], [
            "pricing_view", "checker_result", "creem_checkout_click", "pricing_click",
        ])
        blob = json.dumps(dl)
        for leak in ("chk_secret_999", "checkout_id", "utm_source", "?", "http"):
            self.assertNotIn(leak, blob, f"dataLayer leaked {leak!r}: {blob}")
        for e in dl:
            self.assertEqual(e["page"], "/pricing/")
        self.assertEqual(dl[2], {"event": "creem_checkout_click", "target": "creem_checkout", "page": "/pricing/"})
        self.assertEqual(dl[1], {"event": "checker_result", "page": "/pricing/"})
        self.assertEqual(dl[3], {"event": "pricing_click", "page": "/pricing/"})

    # 2) Footer: zero twelve.tools / findly.tools links, no Findly image badge or UTM
    def test_footer_has_no_findly_image_hotlink_or_utm(self):
        banned = ("twelve.tools", "findly.tools", "findly-tools-badge", "utm_source")
        footer = self.build.site_footer()
        self.assertNotIn("<img", footer)
        for token in banned:
            self.assertNotIn(token, footer, f"footer must not contain {token!r}")
        src = BUILD_PATH.read_text(encoding="utf-8")
        for token in banned:
            self.assertNotIn(token, src, f"build.py must not contain {token!r}")
        brandpack = self.build.page_brandpack()
        for token in banned:
            self.assertNotIn(token, brandpack, f"/brandpack/ must not contain {token!r}")
        if "twelve.tools" in brandpack or "findly.tools" in brandpack:
            for tag in re.findall(r'<a[^>]+(?:twelve\.tools|findly\.tools)[^>]*>', brandpack):
                self.assertIn('rel="nofollow noopener"', tag, f"directory link missing rel: {tag}")
        if (DIST_PATH / "index.html").is_file():
            hits = []
            for p in sorted(DIST_PATH.rglob("*.html")):
                raw = p.read_text(encoding="utf-8")
                footer_start = raw.find('<footer class="site-footer">')
                foot = raw[footer_start:] if footer_start >= 0 else raw
                if any(token in foot for token in banned) or "<img" in foot or re.search(r'<img[^>]+findly\.tools', raw):
                    hits.append(str(p.relative_to(DIST_PATH)))
            self.assertEqual(hits, [], f"directory links or Findly badge still present in dist footers: {hits[:5]}")

    # 3) Four video pages: click-to-load placeholder, no initial iframe, gate tokens intact
    def test_video_pages_click_to_load_placeholder(self):
        self.assertNotIn("innerHTML", self.nav)
        self.assertIn('document.createElement("iframe")', self.nav)
        self.assertIn('https://www.youtube-nocookie.com/embed/', self.nav)
        self.assertIn('strict-origin-when-cross-origin', self.nav)
        self.assertIn('data-video-load', self.nav)
        self.assertIn("video-placeholder", self.css)
        self.assertEqual(len(self.build.VIDEO_EMBEDS), 4)
        for path in VIDEO_PAGES:
            vid, title, _date = self.build.VIDEO_EMBEDS[path]
            html = self.build.video_embed_html(path)
            self.assertNotIn("<iframe", html, f"{path}: initial iframe must be absent")
            self.assertIn('data-video-load', html)
            self.assertIn('type="button"', html)
            self.assertIn('class="btn btn-outline video-load-btn"', html)
            self.assertIn(f'data-embed-src="https://www.youtube-nocookie.com/embed/{vid}"', html)
            self.assertIn(f'data-video-title="{self.build.esc(title)}"', html)
            self.assertIn("Load YouTube video", html)
            self.assertIn("youtube-nocookie.com", html)
            self.assertIn("Google/YouTube", html)
            # test_gates.py:2917-2922 relies on this token + VideoObject staying in the page
            self.assertIn("https://www.youtube-nocookie.com/embed/", html)
            node = self.build.video_embed_node(path)
            self.assertEqual(node.get("@type"), "VideoObject")
            self.assertEqual(node.get("embedUrl"), f"https://www.youtube-nocookie.com/embed/{vid}")
            self.assertIn(f"/assets/video-thumbs/{vid}.webp", html)
            self.assertNotIn("ytimg.com", html)
            self.assertTrue(node.get("description"))
            self.assertTrue(node.get("duration"))
            self.assertEqual(node.get("thumbnailUrl"), f"https://compactindex.com/assets/video-thumbs/{vid}.webp")
        self.assertEqual(self.build.video_embed_html("/states/north-dakota/"), "")
        if (DIST_PATH / "index.html").is_file():
            for path in VIDEO_PAGES:
                raw = (DIST_PATH / path.strip("/") / "index.html").read_text(encoding="utf-8")
                self.assertNotIn("<iframe", raw, f"dist {path}: initial iframe present")
                self.assertIn("data-video-load", raw)
                self.assertIn("https://www.youtube-nocookie.com/embed/", raw)
                self.assertIn('"@type":"VideoObject"', raw)

    # 4) /terms/#privacy-policy discloses the real behaviour
    def test_privacy_policy_discloses_real_behaviour(self):
        terms = self.terms
        for anchor in ('id="privacy-policy"', 'id="terms-of-use"', 'id="refund-policy"',
                       'id="corrections"', 'id="contact-support"', 'id="about"'):
            self.assertIn(anchor, terms)
        self.assertNotIn("Compact Index is a static reference website.", terms)
        self.assertIn("primarily a static reference website", terms)
        self.assertIn("/api/jobs/remote-rn", terms)
        for token in (
            "/__funnel/pricing_view", "/__funnel/pricing_click",
            "/__funnel/creem_checkout_click", "/__funnel/checker_result",
            "aggregate path counting",
            "do not confirm that a purchase was completed",
            "no-referrer",
            "they do not send your search terms, order number or checkout identifier",
            "The absence of cookies does not mean that no technical request data is processed",
            "window.dataLayer",
            "never the full checkout URL or query string",
            "compact-rn-jobs-view",
            "never written to the URL",
            "removes it from the address bar",
            "if your browser blocks sessionStorage, filtering and search still work",
            "cleared when the browser tab is closed",
            "does not add your search text or filters to that link",
            "click-to-load placeholder",
            "No YouTube iframe, script or image is requested when a page opens",
            "youtube-nocookie.com",
            "Google/YouTube",
            "does not mean that no data is transmitted",
            "do not send patient information, license numbers, identity documents",
            "delete that support correspondence",
        ):
            self.assertIn(token, terms, f"privacy policy missing: {token}")

    # 5) /__funnel/* keeps noindex + no-store; jobs page keeps noindex, follow
    def test_funnel_headers_noindex_and_no_store(self):
        headers = self.build.build_headers()
        m = re.search(r"/__funnel/\*\n((?:  [^\n]+\n?)+)", headers)
        self.assertIsNotNone(m, "missing /__funnel/* rule")
        block = m.group(1)
        self.assertIn("X-Robots-Tag: noindex, nofollow", block)
        self.assertIn("Cache-Control: no-store", block)
        self.assertIn("/jobs/remote-rn/", headers)


if __name__ == "__main__":
    unittest.main()
