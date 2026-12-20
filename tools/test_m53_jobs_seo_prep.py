#!/usr/bin/env python3
"""Positive regression checks for the M5.3 /jobs/remote-rn/ static SEO block.

Scope: verifies that the static, JS-free guidance rendered by
``site.build._jobs_static_seo_sections`` adds 350-500 words of semantic HTML,
exactly three nurse scenario cards, four short FAQ items, only approved
internal links, no job data, no FAQPage JSON-LD and no commercial/forbidden
terms. When the currently built dist is a live-mode /jobs/remote-rn/ page, it
also re-checks the noindex lock and the absence of static job cards.

Run: python -B -X utf8 tools/test_m53_jobs_seo_prep.py
"""
import html
import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_build_module():
    spec = importlib.util.spec_from_file_location("compactindex_build", ROOT / "site" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _words(fragment: str):
    text = re.sub(r"<[^>]+>", " ", fragment)
    text = html.unescape(text)
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9'’\-/%$.]*", text)


class M53JobsSeoPrepTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = _load_build_module()
        cls.section = cls.build._jobs_static_seo_sections(48, 5)

    def test_static_block_word_count_in_range(self):
        n = len(_words(self.section))
        self.assertGreaterEqual(n, 350)
        self.assertLessEqual(n, 500)

    def test_semantic_structure(self):
        s = self.section
        self.assertEqual(s.count('class="jobs-scenario"'), 3)
        self.assertEqual(s.count('class="jobs-faq-item"'), 4)
        self.assertEqual(s.count("<h2"), 3)
        self.assertEqual(s.count("<h3"), 7)
        self.assertIn('class="jobs-guide"', s)
        self.assertIn('class="jobs-scenarios"', s)
        self.assertIn('class="jobs-faq"', s)
        self.assertNotIn("<script", s.lower())
        self.assertNotIn("data-jobs", s)

    def test_links_are_internal_and_expected(self):
        hrefs = sorted(set(re.findall(r'href="([^"]+)"', self.section)))
        self.assertEqual(
            hrefs,
            sorted([
                "/compacts/nlc/",
                "/guides/california-rn-endorsement/",
                "/method/#jobs-data",
                "/states/",
                "/tools/checker/?compact=nlc",
            ]),
        )
        for href in hrefs:
            self.assertTrue(href.startswith("/"), href)
        self.assertLess(self.section.count('href="/compacts/nlc/"'), 4)

    def test_no_schema_job_data_or_commercial_terms(self):
        s = self.section
        for bad in ("FAQPage", "application/ld+json", "schema.org", "JSON-LD",
                    "$", "USD", "19", "39", "residence_parse_status", "compact_rule",
                    "M5.2", "M5.3", "employer_count", "last_verified_at"):
            self.assertNotIn(bad, s, bad)
        for host in ("youtube.com", "linkedin.com", "x.com", "indeed.com",
                     "glassdoor.com", "reddit.com", "wikipedia.org", "facebook.com"):
            self.assertNotIn(host, s.lower(), host)

    def test_copy_mentions_required_nurse_topics(self):
        low = self.section.lower()
        for phrase in ("after 48 hours", "official employer careers site",
                       "california, new york, illinois, massachusetts",
                       "compact accepted", "confirm with the employer"):
            self.assertIn(phrase, low, phrase)

    def test_built_live_page_if_present(self):
        page = ROOT / "site" / "dist" / "jobs" / "remote-rn" / "index.html"
        if not page.exists():
            self.skipTest("site/dist not built")
        h = page.read_text(encoding="utf-8")
        if 'data-jobs-api="/api/jobs/remote-rn"' not in h:
            self.skipTest("current dist is not a live-mode jobs page")
        self.assertNotIn("FAQPage", h)
        self.assertIn('<meta name="robots" content="noindex,follow">', h)
        self.assertNotIn('class="rn-job"', h)
        self.assertNotIn("data-jobs-data", h)
        self.assertIn('class="jobs-guide"', h)
        self.assertIn('class="jobs-scenario"', h)
        self.assertIn('class="jobs-faq-item"', h)


if __name__ == "__main__":
    unittest.main(verbosity=2)
