#!/usr/bin/env python3
"""V2-A01 P1-03 regression tests: neutral payment/delivery wording.

Covers /thanks/ and the /pricing/ #checkout-thanks box without needing a full
site build. Static pages must never claim an order is complete; the pricing
box only unhides for a non-empty checkout_id query value and never sends that
value to analytics or third-party requests.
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
PUBLIC_PLAYBOOK_URL = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"


def load_build():
    spec = importlib.util.spec_from_file_location("compact_build_a01", BUILD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def text_of(fragment: str) -> str:
    value = re.sub(r"<script.*?</script>", " ", fragment, flags=re.S | re.I)
    value = re.sub(r"<style.*?</style>", " ", value, flags=re.S | re.I)
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


class V2A01ThanksPricingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get("COMPACT_CHECKOUT_PLAYBOOK_URL"):
            os.environ["COMPACT_CHECKOUT_PLAYBOOK_URL"] = PUBLIC_PLAYBOOK_URL
        cls.build = load_build()
        cls.thanks = cls.build.page_thanks()
        cls.pricing = cls.build.page_pricing()
        cls.box_match = re.search(
            r'<div id="checkout-thanks"[^>]*>.*?</div>', cls.pricing, flags=re.S
        )
        assert cls.box_match is not None
        cls.box = cls.box_match.group(0)
        # The checkout_id toggle script is externalized for strict CSP; read the
        # shipped asset and confirm /pricing/ references it with a cache-busting hash.
        cls.script_path = ROOT / "site" / "static" / "checkout-thanks.js"
        cls.script = cls.script_path.read_text(encoding="utf-8")
        assert re.search(r'<script src="/assets/checkout-thanks\.js\?v=[0-9a-f]{8}" defer></script>', cls.pricing)
        assert "<script>try{" not in cls.pricing

    def test_thanks_is_neutral_delivery_help_not_paid_claim(self):
        lower = self.thanks.lower()
        self.assertNotIn("order complete", lower)
        self.assertNotIn("your order is complete", lower)
        self.assertNotIn("thank you for buying", lower)
        self.assertIn("if your payment was successful", lower)
        self.assertIn("receipt email from creem", lower)
        self.assertIn("spam", lower)
        self.assertIn("order number", lower)
        self.assertIn(f"mailto:{self.build.SUPPORT_EMAIL}", self.thanks)
        self.assertIn('href="/terms/#refund-policy"', self.thanks)
        self.assertIn("14-day refund policy", self.thanks)
        self.assertIn('<meta name="robots" content="noindex,follow">', self.thanks)

    def test_pricing_checkout_box_is_hidden_neutral_and_safe(self):
        self.assertIn('id="checkout-thanks"', self.pricing)
        self.assertRegex(self.box, r'<div id="checkout-thanks"[^>]*\bhidden\b')
        lower = self.box.lower()
        self.assertNotIn("order complete", lower)
        self.assertNotIn("your order is complete", lower)
        self.assertIn("if your payment was successful", lower)
        self.assertIn("receipt email from creem", lower)
        self.assertIn("spam", lower)
        self.assertIn("order number", lower)
        self.assertIn('href="/terms/#refund-policy"', self.box)
        self.assertIn('href="/thanks/"', self.box)
        # The gate must read a non-empty trimmed value, never just the key.
        self.assertNotIn(".has('checkout_id')", self.script)
        self.assertNotIn('.has("checkout_id")', self.script)
        self.assertRegex(self.script, r"""\.get\(['"]checkout_id['"]\)""")
        self.assertIn(".trim()", self.script)
        # No analytics or external request receives checkout_id.
        for forbidden in ("dataLayer", "fetch", "XMLHttpRequest", "sendBeacon", "gtag"):
            self.assertNotIn(forbidden, self.script)

    def test_checkout_box_state_matrix_via_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not available")
        harness = (
            "const search = process.argv[1];\n"
            "const state = { hidden: true };\n"
            "const location = { search: search };\n"
            "const document = { getElementById: (id) => (id === 'checkout-thanks' ? { "
            "set hidden(v) { state.hidden = v; }, get hidden() { return state.hidden; } } : null) };\n"
            "function URLSearchParamsShim(qs) {\n"
            "  this.get = function (key) {\n"
            "    const src = String(qs || '').replace(/^\\?/, '');\n"
            "    for (const pair of src.split('&')) {\n"
            "      const i = pair.indexOf('=');\n"
            "      const k = i === -1 ? pair : pair.slice(0, i);\n"
            "      const v = i === -1 ? '' : pair.slice(i + 1);\n"
            "      if (decodeURIComponent(k.replace(/\\+/g, ' ')) === key) return decodeURIComponent(v.replace(/\\+/g, ' '));\n"
            "    }\n"
            "    return null;\n"
            "  };\n"
            "}\n"
            "const URLSearchParams = URLSearchParamsShim;\n"
            + self.script
            + "\nconsole.log(JSON.stringify({ hidden: state.hidden }));\n"
        )
        cases = [
            ("", True),
            ("?foo=bar", True),
            ("?checkout_id=", True),
            ("?checkout_id=%20%20", True),
            ("?checkout_id=test_chk_123", False),
            ("?checkout_id=test_chk_123", False),
            ("?checkout_id=%20test_chk_123%20", False),
        ]
        for search, expect_hidden in cases:
            proc = subprocess.run(
                [node, "-e", harness, search],
                capture_output=True,
                text=True,
                timeout=20,
                check=True,
            )
            data = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(
                data["hidden"],
                expect_hidden,
                f"checkout_id state mismatch for search={search!r}",
            )

    def test_pricing_primary_playbook_path_and_refund_links_intact(self):
        pricing_text = text_of(self.pricing)
        self.assertIn(
            "Board fees are separate. This guide does not determine eligibility or guarantee approval.",
            pricing_text,
        )
        self.assertIn("14-day refund policy", pricing_text)
        self.assertIn("$39", self.pricing)
        self.assertIn("one-time", self.pricing.lower())
        self.assertIn('href="/terms/#refund-policy"', self.pricing)
        self.assertIn('href="#supported-scope"', self.pricing)
        checkout = self.build.checkout_urls().get("playbook")
        self.assertTrue(checkout)
        self.assertIn(checkout, self.pricing)
        # The purchase disclaimer keeps one concise Board fees / refund statement;
        # duplicated sentences and duplicate refund links stay removed.
        self.assertIn(
            "$39 one-time purchase. Board fees are separate.",
            pricing_text,
        )
        self.assertNotIn("Read the refund policy", self.pricing)
        disclaimer = re.search(r'<p class="purchase-disclaimer">(.*?)</p>', self.pricing, flags=re.S)
        self.assertIsNotNone(disclaimer)
        disclaimer_html = disclaimer.group(1)
        self.assertEqual(disclaimer_html.count('href="/terms/#refund-policy"'), 1)
        self.assertEqual(disclaimer_html.count("Board fees are separate."), 1)
        self.assertEqual(disclaimer_html.count("14-day refund policy"), 1)
        self.assertNotIn("Refund policy details", disclaimer_html)


if __name__ == "__main__":
    unittest.main()
