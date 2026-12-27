#!/usr/bin/env python3
"""M3 acceptance tests: policy-to-jobs integration, provenance and mode consistency.

Standard library only. Builds off / sample / live into temporary directories and
checks the M3.1/M3.2 requirements that are verifiable from build output, then runs
the Node harness tools/test_m3_js.js for the interactive checker/remote-rn logic.

Run after ``python -B -X utf8 site/build.py``:

    python -B -X utf8 -m unittest tools.test_m3 -v
"""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.test_m1_homepage import DATA_DIR, NOW, ROOT, build_site, strip_tags

JOBS_PATH = "/jobs/remote-rn/"
JOBS_DATA = DATA_DIR / "jobs"


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def main_body(text: str) -> str:
    start = text.find('<main id="main-content">')
    end = text.find("</main>", start)
    return text[start:end] if start >= 0 and end >= 0 else text


def checker_config(text: str) -> dict:
    m = re.search(r'<script type="application/json" data-checker-jobs[^>]*>(.*?)</script>', text, re.S)
    if not m:
        return {}
    return json.loads(m.group(1))


class M3Base(unittest.TestCase):
    tmp: Path
    dists: dict[str, Path]
    _cache: dict[str, str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="m3-test-"))
        cls.dists = {}
        for mode in ("off", "sample", "live"):
            dist = cls.tmp / mode
            build_site(dist, mode=mode, data_dir=JOBS_DATA, now=NOW)
            cls.dists[mode] = dist
        cls._cache = {}
        records = json.loads((DATA_DIR / "compact-states.json").read_text(encoding="utf-8"))["records"]
        cls.states = json.loads((DATA_DIR / "states.json").read_text(encoding="utf-8"))["states"]
        cls.nlc_by_status: dict[str, list[str]] = {}
        for r in records:
            if r["compact_slug"] == "nlc":
                cls.nlc_by_status.setdefault(r["status"], []).append(r["state_slug"])
        cls.samples = json.loads((JOBS_DATA / "samples.json").read_text(encoding="utf-8"))["samples"]
        cls.compacts = [c["slug"] for c in json.loads((DATA_DIR / "compacts.json").read_text(encoding="utf-8"))["compacts"]]

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def read(self, mode: str, rel: str) -> str:
        key = mode + "|" + rel
        if key not in self._cache:
            self._cache[key] = (self.dists[mode] / rel).read_text(encoding="utf-8")
        return self._cache[key]

    def page(self, mode: str, path: str) -> str:
        return self.read(mode, path.strip("/") + "/index.html" if path != "/" else "index.html")


class M3ModeAndSeo(M3Base):
    def test_01_off_mode_has_no_jobs_entry_or_config_anywhere(self) -> None:
        for path in ("/", "/tools/checker/", "/compacts/nlc/", "/compacts/nlc/texas/", "/compacts/nlc/california/",
                     "/states/", "/states/texas/", "/states/california/", "/guides/california-rn-endorsement/",
                     "/method/", "/dataset/", "/terms/"):
            text = self.page("off", path)
            self.assertNotIn(JOBS_PATH, text, path)
            self.assertNotIn("data-checker-jobs", text, path)
            self.assertNotIn("data-jobs-context", text, path)
        self.assertFalse((self.dists["off"] / "jobs").exists())

    def test_02_checker_config_is_single_mode_source(self) -> None:
        for path in ("/", "/tools/checker/"):
            sample_script = re.search(r'<script type="application/json" data-checker-jobs[^>]*>', self.page("sample", path))
            live_script = re.search(r'<script type="application/json" data-checker-jobs[^>]*>', self.page("live", path))
            self.assertIsNotNone(sample_script, path)
            self.assertIsNotNone(live_script, path)
            self.assertIn('data-jobs-mode="sample"', sample_script.group(0))
            self.assertIn('data-jobs-mode="live"', live_script.group(0))
            sample_cfg = checker_config(self.page("sample", path))
            live_cfg = checker_config(self.page("live", path))
            self.assertEqual(sample_cfg["mode"], "sample")
            self.assertEqual(sample_cfg["page"], JOBS_PATH)
            self.assertEqual(sample_cfg["sampleDateText"], "December 18, 2026")
            self.assertNotIn("api", sample_cfg)
            self.assertEqual(live_cfg["mode"], "live")
            self.assertEqual(live_cfg["page"], JOBS_PATH)
            self.assertEqual(live_cfg["api"], "/api/jobs/remote-rn")
            self.assertEqual(live_cfg["timeoutMs"], 10000)
        # live checker loads the shared timeout/validity core; sample and off do not
        self.assertIn('/assets/jobs-validity.js', self.page("live", "/tools/checker/"))
        self.assertNotIn('jobs-validity.js', self.page("sample", "/tools/checker/"))
        self.assertNotIn('jobs-validity.js', self.page("off", "/tools/checker/"))
        # the reset control ships in every mode without enabling any jobs resource
        for mode in ("off", "sample", "live"):
            self.assertIn('data-checker-reset', self.page(mode, "/tools/checker/"), mode)

    def test_03_sitemap_counts_noindex_feed_and_policy_artifacts_unchanged(self) -> None:
        for mode, pages, sitemap_count in (("off", 382, 380), ("sample", 387, 384), ("live", 387, 384)):
            dist = self.dists[mode]
            self.assertEqual(sum(1 for _ in dist.rglob("*.html")), pages, mode)
            locs = re.findall(r"<loc>([^<]+)</loc>", (dist / "sitemap.xml").read_text(encoding="utf-8"))
            self.assertEqual(len(locs), sitemap_count, mode)
            jobs_locs = [loc for loc in locs if "/jobs/remote-rn/" in loc]
            if mode == "off":
                self.assertEqual(jobs_locs, [], mode)
            else:
                self.assertEqual(jobs_locs, [
                    "https://compactindex.com/jobs/remote-rn/",
                    "https://compactindex.com/jobs/remote-rn/case-management/",
                    "https://compactindex.com/jobs/remote-rn/triage/",
                    "https://compactindex.com/jobs/remote-rn/utilization-review/",
                ], mode)
                self.assertFalse(any(loc.endswith("/_job-shell.html") for loc in locs), mode)
            feed = (dist / "changes" / "feed.xml").read_text(encoding="utf-8")
            self.assertNotIn("/jobs/remote-rn/", feed, mode)
            self.assertNotIn("JobPosting", (dist / "jobs" / "remote-rn" / "index.html").read_text(encoding="utf-8") if mode != "off" else "")
        for mode in ("sample", "live"):
            jobs_page = self.read(mode, "jobs/remote-rn/index.html")
            self.assertNotIn('<meta name="robots"', jobs_page)
            self.assertNotIn("JobPosting", jobs_page)
        off_locs = re.findall(r"<loc>([^<]+)</loc>", (self.dists["off"] / "sitemap.xml").read_text(encoding="utf-8"))
        for mode in ("sample", "live"):
            locs = re.findall(r"<loc>([^<]+)</loc>", (self.dists[mode] / "sitemap.xml").read_text(encoding="utf-8"))
            self.assertEqual([loc for loc in locs if "/jobs/remote-rn/" not in loc], off_locs, mode)
        for rel in ("assets/data/checker.json", "assets/data/compacts.json", "assets/data/compact-states.csv",
                    "changes/feed.xml", "assets/site.css", "assets/checker.js"):
            base = (self.dists["off"] / rel).read_bytes()
            for mode in ("sample", "live"):
                self.assertEqual((self.dists[mode] / rel).read_bytes(), base, f"{rel} changed in {mode}")
        # fixed policy-page main content that old gates pin stays identical across modes
        # (header/footer differ only by the approved mode-aware jobs nav link;
        #  the pricing page's public-page count reflects the mode-aware sitemap size)
        def normalize_mode_count(body: str) -> str:
            return re.sub(r"\d+ public pages", "N public pages", body)
        for path in ("/pricing/", "/brandpack/"):
            base = normalize_mode_count(main_body(self.page("off", path)))
            for mode in ("sample", "live"):
                self.assertEqual(normalize_mode_count(main_body(self.page(mode, path))), base, f"{path} main changed in {mode}")

    def test_04_llms_and_machine_readable_keep_policy_and_jobs_separate(self) -> None:
        off = (self.dists["off"] / "llms.txt").read_text(encoding="utf-8")
        sample = (self.dists["sample"] / "llms.txt").read_text(encoding="utf-8")
        live = (self.dists["live"] / "llms.txt").read_text(encoding="utf-8")
        self.assertNotIn(JOBS_PATH, off)
        self.assertNotIn("Remote RN job listings", off)
        self.assertIn("## Remote RN job listings (separate from policy data)", sample)
        self.assertIn("RN Job Examples", sample)
        self.assertIn("not live openings", sample)
        self.assertIn("checked December 18, 2026", sample)
        self.assertIn("## Remote RN job listings (separate from policy data)", live)
        self.assertIn("Remote RN Jobs", live)
        self.assertNotIn("not live openings", live)
        self.assertIn("https://compactindex.com/jobs/remote-rn/sitemap.xml", live)
        self.assertNotIn("https://compactindex.com/jobs/remote-rn/sitemap.xml", sample)
        for text in (sample, live):
            self.assertIn("not part of the policy dataset", text)
            for role in ("utilization-review", "case-management", "triage"):
                self.assertIn(f"https://compactindex.com/jobs/remote-rn/{role}/", text)
            self.assertIn("306 state-compact records", text)
            self.assertIn("## Important distinctions", text)
            lower = text.lower()
            for bad in ("you qualify", "you are eligible", "currently hiring", "open now"):
                self.assertNotIn(bad, lower)

    def test_05_copy_boundaries_and_machine_casing(self) -> None:
        for mode in ("sample", "live"):
            for path in ("/compacts/nlc/", "/compacts/nlc/texas/", "/compacts/nlc/california/", "/states/",
                         "/states/texas/", "/guides/california-rn-endorsement/", "/method/", "/dataset/", "/terms/"):
                body = main_body(self.page(mode, path))
                plain = norm(strip_tags(body)).lower()
                for bad in ("you qualify", "you are eligible", "guaranteed job", "you can legally work in this state",
                            "these jobs are available to you"):
                    self.assertNotIn(bad, plain, f"{mode} {path}: {bad}")
                self.assertNotIn("c:\\", body.lower())
                self.assertNotIn("codex", body.lower())


class M3ContextualEntries(M3Base):
    def test_06_nlc_compact_has_entry_after_policy_content_only(self) -> None:
        for mode in ("sample", "live"):
            text = self.page(mode, "/compacts/nlc/")
            body = main_body(text)
            label = "Compare example RN job requirements" if mode == "sample" else "Compare remote RN job requirements"
            self.assertIn('data-jobs-context="compact"', body)
            self.assertIn('id="rn-job-requirements"', body)
            self.assertIn(label, body)
            self.assertIn(f'href="{JOBS_PATH}"', body)
            self.assertIn("Remote work does not mean a role accepts nurses from every state", body)
            self.assertIn("Employer job postings can add their own license, residency and schedule requirements", body)
            idx_note = body.index('id="rn-job-requirements"')
            self.assertGreater(idx_note, body.index('id="fees"'))
            self.assertGreater(idx_note, body.index('id="requirements"'))
            self.assertGreater(idx_note, body.index('class="cta-band"'))
        for slug in ("psypact", "counseling", "social-work", "pt", "imlc"):
            body = main_body(self.page("sample", f"/compacts/{slug}/"))
            self.assertNotIn(JOBS_PATH, body, slug)
            self.assertNotIn("data-jobs-context", body, slug)
            live_body = main_body(self.page("live", f"/compacts/{slug}/"))
            self.assertNotIn(JOBS_PATH, live_body, slug)

    def test_07_all_51_nlc_detail_pages_have_status_aware_entry_after_next_steps(self) -> None:
        nlc_states = [s for s in self.states]
        self.assertEqual(len(nlc_states), 51)
        expectations = {
            "active": ("active NLC state", "That is a license rule, not an employer hiring decision."),
            "implementing": ("has enacted the NLC but is not yet issuing multistate licenses", "separate from any employer"),
            "pending_legislation": ("NLC legislation is pending", "separate from any employer"),
            "not_member": ("is not an NLC state, so the compact pathway does not apply here", "Employer postings may still add"),
        }
        for mode in ("sample", "live"):
            label = "Compare example RN job requirements" if mode == "sample" else "Compare remote RN job requirements"
            for st in nlc_states:
                slug = st["slug"]
                body = main_body(self.page(mode, f"/compacts/nlc/{slug}/"))
                self.assertIn('data-jobs-context="detail"', body, slug)
                self.assertEqual(body.count(f'href="{JOBS_PATH}"'), 1, f"{mode} {slug}")
                self.assertIn(label, body, slug)
                self.assertIn("Remote work does not mean a role accepts applicants from every state", body, slug)
                self.assertIn("Checking employer requirements is separate from license status", body, slug)
                # after the official excerpt, the status explanation and the next-steps aside
                idx = body.index('data-jobs-context="detail"')
                self.assertGreater(idx, body.index("Official source excerpt"), slug)
                self.assertGreater(idx, body.index("What this status means"), slug)
                self.assertGreater(idx, body.index("Next steps"), slug)
                self.assertGreater(idx, body.index("</aside>"), slug)
        # status-specific wording: active / implementing / pending / not a member
        for status, (phrase, _extra) in expectations.items():
            slug = sorted(self.nlc_by_status[status])[0]
            for mode in ("sample", "live"):
                body = norm(strip_tags(main_body(self.page(mode, f"/compacts/nlc/{slug}/"))))
                self.assertIn(phrase, body, f"{mode} {status} {slug}")
                for bad in ("you qualify", "you are eligible", "guaranteed"):
                    self.assertNotIn(bad, body.lower(), f"{mode} {slug}: {bad}")
        # non-NLC detail pages never carry the entry in their main content
        for comp in ("psypact", "counseling", "social-work", "pt", "imlc"):
            for slug in ("texas", "california", "new-york"):
                body = main_body(self.page("sample", f"/compacts/{comp}/{slug}/"))
                self.assertNotIn(JOBS_PATH, body, f"{comp}/{slug}")
                self.assertNotIn("data-jobs-context", body, f"{comp}/{slug}")

    def test_08_states_index_and_all_51_state_profiles(self) -> None:
        for mode in ("sample", "live"):
            label = "Compare example RN job requirements" if mode == "sample" else "Compare remote RN job requirements"
            body = main_body(self.page(mode, "/states/"))
            self.assertIn('data-jobs-context="states-index"', body)
            self.assertEqual(body.count(f'href="{JOBS_PATH}"'), 1)
            self.assertIn("Nursing roles:", body)
            self.assertIn(label, body)
            self.assertGreater(body.index('data-jobs-context="states-index"'), body.index("</table>"))
            for st in self.states:
                body = main_body(self.page(mode, f"/states/{st['slug']}/"))
                self.assertIn('<details class="state-jobs-details" data-jobs-context="state">', body, st["slug"])
                self.assertIn(f"<summary>Remote RN roles and {html.escape(st['name'])} compact status</summary>", body, st["slug"])
                self.assertEqual(body.count(f'href="{JOBS_PATH}"'), 1, st["slug"])
                self.assertIn(label, body, st["slug"])
                idx = body.index('data-jobs-context="state"')
                self.assertGreater(idx, body.index("At a glance"), st["slug"])
                self.assertGreater(idx, body.index("</table>"), st["slug"])
                plain = norm(strip_tags(body)).lower()
                for bad in ("you qualify", "you are eligible", "guaranteed"):
                    self.assertNotIn(bad, plain, st["slug"])
            for slug in ("texas", "california"):
                self.assertNotIn(JOBS_PATH, main_body(self.page("off", f"/states/{slug}/")))

    def test_09_california_rn_guide_keeps_original_path_and_adds_context(self) -> None:
        for mode in ("sample", "live"):
            text = self.page(mode, "/guides/california-rn-endorsement/")
            body = main_body(text)
            self.assertIn("<h1>California RN License by Endorsement Checklist</h1>", text)
            self.assertEqual(text.count('class="faq-item"'), 3)
            for token in ("$350", "$49", "Live Scan", "fingerprint card", "California Board of Registered Nursing",
                          "Not a member", "not an NLC state", "State-to-State Licensure Playbook", "$39"):
                self.assertIn(token, norm(strip_tags(body)), f"{mode}: {token}")
            self.assertIn('class="cta-band"', body)
            self.assertIn('href="/pricing/#supported-scope"', body)
            self.assertTrue('href="/pricing/"' in body or "https://creem.io/product/" in body, mode)
            self.assertEqual(body.count('class="data-table checklist-table"'), 1)
            self.assertIn('id="after-california-license"', body)
            self.assertIn('data-jobs-context="guide"', body)
            for href in ('href="/compacts/nlc/"', 'href="/compacts/nlc/california/"',
                         'href="/tools/checker/?compact=nlc"', f'href="{JOBS_PATH}"'):
                self.assertIn(href, body, f"{mode}: {href}")
            self.assertIn("California issues its own RN license and is not an NLC state", body)
            self.assertIn("The $39 Playbook covers license steps, not employer hiring decisions", body)
            self.assertIn("Remote work does not mean a role accepts nurses from every state", body)
            idx = body.index('id="after-california-license"')
            self.assertGreater(idx, body.index('id="scope"'))
            self.assertLess(idx, body.index('class="cta-band"'))
            self.assertLess(body.index('id="scope"'), body.index('class="cta-band"'))
        for mode in ("off",):
            body = main_body(self.page(mode, "/guides/california-rn-endorsement/"))
            self.assertNotIn("after-california-license", body)
            self.assertNotIn(JOBS_PATH, body)
            self.assertTrue('href="/pricing/"' in body or "https://creem.io/product/" in body)

    def test_10_remote_jobs_page_reverse_links_and_no_external_leak_in_sample(self) -> None:
        for mode in ("sample", "live"):
            page = self.read(mode, "jobs/remote-rn/index.html")
            for href in ('href="/compacts/nlc/"', 'href="/tools/checker/?compact=nlc"',
                         'href="/method/#jobs-data"', 'href="/method/"', 'href="/states/"'):
                self.assertIn(href, page, f"{mode}: {href}")
        sample = self.read("sample", "jobs/remote-rn/index.html")
        sample_body = main_body(sample)
        self.assertNotIn("http://", sample_body)
        self.assertNotIn("https://", sample_body)
        for line in re.findall(r'<article class="rn-job".*?</article>', sample, re.S):
            self.assertNotIn("http", line)
        live = self.read("live", "jobs/remote-rn/index.html")
        self.assertNotIn("Zeta Triage RN", live)


class M3ProvenanceAndCompliance(M3Base):
    def test_11_method_page_separates_employment_research_from_policy_data(self) -> None:
        for mode in ("sample", "live"):
            body = main_body(self.page(mode, "/method/"))
            self.assertIn('id="jobs-data"', body)
            self.assertIn('data-jobs-context="method"', body)
            self.assertIn("Remote RN job listings are a separate data type", body)
            plain = norm(strip_tags(body))
            for token in (
                "Employment listing research", "public employer career pages", "fully remote RN roles",
                "compact required, compact accepted, compact not accepted, unclear or conflicting",
                "compact preferred", "kept as a separate, optional flag", "Regional, commuting distance and excluded-state conditions",
                "original posting date", "removed automatically after 48 hours", "re-checked together",
                "not restored from browser history or storage", "questions to ask the employer",
                "not every remote nursing job in the U.S.", "not part of the compact policy records",
                "not counted as policy records", "not mixed into the dataset",
            ):
                self.assertIn(token, plain, f"{mode}: {token}")
        off = norm(strip_tags(main_body(self.page("off", "/method/"))))
        self.assertNotIn("Employment listing research", off)
        self.assertNotIn('id="jobs-data"', self.page("off", "/method/"))

    def test_12_dataset_and_terms_privacy_disclose_real_implementation(self) -> None:
        for mode in ("sample", "live"):
            body = main_body(self.page(mode, "/dataset/"))
            self.assertIn("Remote RN job listings", body)
            self.assertIn("are not part of these files or counts", body)
            self.assertIn("CC BY 4.0 state-compact compilation", body)
            # policy dataset counts and files unchanged
            for name in ("compact-states.csv", "compact-states.jsonl", "compacts.json", "checker.json",
                         "endorsements.csv", "endorsements.json", "datapackage.json"):
                self.assertIn(name, body, mode)
            self.assertIn("306 state-compact records", norm(strip_tags(body)))
            terms = self.page(mode, "/terms/")
            self.assertIn("Remote RN job listings", terms)
            self.assertIn("Job listing search and browser storage", terms)
            for token in ("compact-rn-jobs-view", "sessionStorage",
                          "does not add your search text or filters to that link",
                          "cleared when the browser tab is closed",
                          "not an employer&rsquo;s offer, decision or endorsement",
                          "confirm both with the employer and the relevant state board"):
                self.assertIn(token, terms, f"{mode}: {token}")
            if mode == "live":
                self.assertIn("/api/jobs/remote-rn", terms)
            else:
                self.assertNotIn("/api/jobs/remote-rn", terms)
                self.assertIn("no job API request is made", terms)
            self.assertNotIn("does not collect any data", terms.lower())
            if mode == "sample":
                self.assertIn("not live openings", terms)
        off_terms = self.page("off", "/terms/")
        self.assertNotIn("compact-rn-jobs-view", off_terms)
        self.assertNotIn("Job listing search and browser storage", off_terms)
        off_dataset = main_body(self.page("off", "/dataset/"))
        self.assertNotIn("Remote RN job listings", off_dataset)

    def test_13_pricing_product_path_and_19_not_open(self) -> None:
        for mode in ("off", "sample", "live"):
            pricing = self.page(mode, "/pricing/")
            self.assertIn("$39", pricing)
            self.assertNotRegex(pricing, r"\$19(?!\d)")
            self.assertNotIn("<form", pricing)
            self.assertIn('href="/terms/"', pricing)
            guide = self.page(mode, "/guides/california-rn-endorsement/")
            self.assertRegex(guide, r"\$39")
            self.assertNotRegex(guide, r"\$19(?!\d)")
            terms = self.page(mode, "/terms/")
            self.assertIn("$39", terms)
            self.assertNotRegex(terms, r"\$19(?!\d)")
        for rel in ("jobs/remote-rn/index.html",):
            for mode in ("sample", "live"):
                page = self.read(mode, rel)
                self.assertNotRegex(page, r"\$19(?!\d)")

    def test_14_internal_links_resolve_in_enabled_modes(self) -> None:
        for mode in ("sample", "live"):
            dist = self.dists[mode]
            missing = []
            for rel in ("index.html", "tools/checker/index.html", "compacts/nlc/index.html",
                        "compacts/nlc/texas/index.html", "compacts/nlc/california/index.html",
                        "states/index.html", "states/texas/index.html", "guides/california-rn-endorsement/index.html",
                        "method/index.html", "dataset/index.html", "terms/index.html"):
                text = (dist / rel).read_text(encoding="utf-8")
                for href in re.findall(r'href="(/[^"#?]*)(?:[?#][^"]*)?"', text):
                    target = dist / href.lstrip("/")
                    if href.endswith("/") or href == "/":
                        target = target / "index.html"
                    if not target.exists():
                        missing.append((rel, href))
            self.assertEqual(missing, [], f"{mode}: dead internal links")

    def test_15_m3_js_harness_passes(self) -> None:
        proc = subprocess.run([shutil.which("node") or "node", str(ROOT / "tools" / "test_m3_js.js")],
                              cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, proc.stdout[-3000:] + "\n" + proc.stderr[-2000:])
        data = json.loads(proc.stdout)
        self.assertEqual(data["failed"], 0, data)
        self.assertGreaterEqual(data["total"], 18)


if __name__ == "__main__":
    unittest.main(verbosity=2)
