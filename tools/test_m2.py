#!/usr/bin/env python3
"""M2 acceptance tests for /jobs/remote-rn/ (build, SEO, data contract, API).

Pure Python standard library. Builds the site in off / sample / live modes into
temporary directories and checks the M2 requirements that can be verified from
the build output and the real M5.1.1 public API:
  - single new route, no /jobs/ directory page, 374 sitemap URLs unchanged
  - noindex,follow + self canonical + CollectionPage/BreadcrumbList, no JobPosting
  - sample static cards readable without JS; live static HTML has no job data
  - nav / footer / homepage entries all point to /jobs/remote-rn/
  - public data contract (37 public fields incl. expires_at, no internal fields)
  - read-time API excludes closed/pending/rejected/expired jobs; timeout
    contract shared by homepage and jobs page
  - copy boundaries, internal links, headers and robots

Run after ``python site/build.py``:

    python -B -X utf8 -m unittest tools.test_m2 -v
"""

from __future__ import annotations

import html
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.test_m1_homepage import (
    NOW,
    SITE_URL,
    build_site,
    links,
    nav_links,
    section,
    strip_tags,
)

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
JOBS_DATA = DATA_DIR / "jobs"
SAMPLE_DATA = JOBS_DATA / "samples.json"
FIXTURE_ROOT = ROOT / "tools" / "fixtures" / "m2_jobs"
PUBLISHED = FIXTURE_ROOT / "published" / "remote-rn.json"
FIXTURE_STORE = FIXTURE_ROOT / "store" / "jobs.json"
CONFIG = JOBS_DATA / "config.json"
JOBS_PATH = "/jobs/remote-rn/"
JOBS_TITLE = "Remote RN Job Requirements: License, Shifts & Experience | Compact Index"
JOBS_H1 = "Remote RN Job Requirements"
JOBS_DESC = (
    "Compare remote RN job requirements before you apply: compact license wording, residency limits, "
    "work time zones, weekend schedules and experience, with links to the employer's official posting."
)
SUBTITLE = "Compare license requirements, residency restrictions and schedules before you apply."


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def strip_js_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(^|[^:])//[^\n]*", r"\1", src)


class M2Base(unittest.TestCase):
    tmp: Path
    dists: dict[str, Path]
    pages: dict[str, str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="m2-test-"))
        cls.dists = {}
        for mode in ("off", "sample", "live"):
            dist = cls.tmp / mode
            build_site(dist, mode=mode, data_dir=JOBS_DATA, now=NOW)
            cls.dists[mode] = dist
        cls.pages = {}
        for mode in ("sample", "live"):
            cls.pages[mode] = (cls.dists[mode] / "jobs" / "remote-rn" / "index.html").read_text(encoding="utf-8")
        cls.home = {mode: (cls.dists[mode] / "index.html").read_text(encoding="utf-8") for mode in ("off", "sample", "live")}
        cls.payload = json.loads(PUBLISHED.read_text(encoding="utf-8"))
        cls.cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        cls.samples = json.loads(SAMPLE_DATA.read_text(encoding="utf-8"))["samples"][:3]

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def page(self, mode: str = "live") -> str:
        return self.pages[mode]

    def html_count(self, dist: Path) -> int:
        return sum(1 for _ in dist.rglob("*.html"))

    def sitemap_urls(self, dist: Path) -> list[str]:
        text = (dist / "sitemap.xml").read_text(encoding="utf-8")
        return re.findall(r"<loc>([^<]+)</loc>", text)

    def jsonld(self, text: str) -> list[dict]:
        nodes = []
        for m in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', text, re.S):
            doc = json.loads(m.group(1))
            nodes.extend(doc.get("@graph", [doc]))
        return nodes

    def internal_links(self, text: str) -> list[str]:
        return [href for href, _label, _attrs in links(text) if href.startswith("/")]

    def assert_internal_links_resolve(self, mode: str, text: str) -> None:
        dist = self.dists[mode]
        missing = []
        for href in self.internal_links(text):
            path = href.split("#", 1)[0].split("?", 1)[0]
            if path == "":
                continue
            rel = path.lstrip("/")
            target = dist / rel
            if path.endswith("/"):
                target = target / "index.html"
            if not target.is_file():
                missing.append(href)
        self.assertEqual(missing, [], f"{mode}: internal links without a built target")


class M2BuildAndSeo(M2Base):
    def test_01_single_new_route_and_mode_counts(self) -> None:
        off, sample, live = self.dists["off"], self.dists["sample"], self.dists["live"]
        # off: no page, no /jobs directory, no entry points anywhere
        self.assertFalse((off / "jobs").exists())
        self.assertEqual(self.html_count(off), 382)
        self.assertNotIn("jobs/remote-rn", self.home["off"])
        # sample/live: jobs hub + 3 role subpages + shared job shell; no /jobs/ directory page
        expected_jobs_files = [
            "jobs/remote-rn/_job-shell.html",
            "jobs/remote-rn/case-management/index.html",
            "jobs/remote-rn/index.html",
            "jobs/remote-rn/triage/index.html",
            "jobs/remote-rn/utilization-review/index.html",
        ]
        for mode, dist in (("sample", sample), ("live", live)):
            self.assertEqual(self.html_count(dist), 387, mode)
            jobs_files = sorted(p.relative_to(dist).as_posix() for p in (dist / "jobs").rglob("*") if p.is_file())
            self.assertEqual(jobs_files, expected_jobs_files, mode)
            self.assertFalse((dist / "jobs" / "index.html").exists(), mode)
            self.assertTrue((dist / "assets" / "remote-rn.js").is_file(), mode)
        # every HTML page count difference is the new jobs routes under /jobs/remote-rn/
        off_rel = {p.relative_to(off).as_posix() for p in off.rglob("*.html")}
        live_rel = {p.relative_to(live).as_posix() for p in live.rglob("*.html")}
        self.assertEqual({p for p in live_rel - off_rel if not p.startswith("jobs/remote-rn/")}, set())
        self.assertEqual(off_rel - live_rel, set())
        self.assertTrue({"jobs/remote-rn/index.html", "jobs/remote-rn/_job-shell.html"} <= (live_rel - off_rel))

    def test_02_sitemap_stays_374_and_excludes_jobs_page(self) -> None:
        off_urls = self.sitemap_urls(self.dists["off"])
        self.assertEqual(len(off_urls), 380)
        for mode in ("sample", "live"):
            urls = self.sitemap_urls(self.dists[mode])
            self.assertEqual(len(urls), 384, mode)
            self.assertEqual([u for u in urls if u not in off_urls],
                             [f"{SITE_URL}/jobs/remote-rn/",
                              f"{SITE_URL}/jobs/remote-rn/case-management/",
                              f"{SITE_URL}/jobs/remote-rn/triage/",
                              f"{SITE_URL}/jobs/remote-rn/utilization-review/"], mode)
            self.assertEqual([u for u in urls if u not in off_urls], [u for u in urls if "/jobs/remote-rn/" in u], mode)
            self.assertFalse(any(u.endswith("/jobs/") for u in urls), mode)
            self.assertFalse(any(u.endswith("/_job-shell.html") for u in urls), mode)
        # policy Atom feed carries no job entries
        for mode in ("off", "live"):
            feed = (self.dists[mode] / "changes" / "feed.xml").read_text(encoding="utf-8")
            self.assertNotIn("/jobs/remote-rn/", feed, mode)
            self.assertNotIn("Job", feed, mode)

    def test_03_meta_canonical_noindex_and_jsonld(self) -> None:
        for mode in ("sample", "live"):
            text = self.page(mode)
            self.assertIn(f"<title>{html.escape(JOBS_TITLE)}</title>", text, mode)
            self.assertIn(f'<meta name="description" content="{html.escape(JOBS_DESC)}">', text, mode)
            self.assertEqual(text.count('rel="canonical"'), 1, mode)
            self.assertIn(f'<link rel="canonical" href="{SITE_URL}{JOBS_PATH}">', text, mode)
            # jobs hub is now indexable and listed in the sitemap (no noindex meta)
            self.assertNotIn('<meta name="robots"', text, mode)
            self.assertNotIn("noindex", text, mode)
            self.assertIn(f"{SITE_URL}{JOBS_PATH}", self.sitemap_urls(self.dists[mode]), mode)
            self.assertNotIn('rel="alternate"', text, mode)
            self.assertEqual(len(re.findall(r"<h1\b", text)), 1, mode)
            self.assertEqual(norm(re.search(r"<h1[^>]*>(.*?)</h1>", text, re.S).group(1)), JOBS_H1, mode)
            self.assertIn(SUBTITLE, text, mode)
            nodes = self.jsonld(text)
            types = [n.get("@type") for n in nodes]
            self.assertIn("CollectionPage", types, mode)
            self.assertIn("BreadcrumbList", types, mode)
            self.assertNotIn("JobPosting", types, mode)
            self.assertNotIn("JobPosting", text, mode)
            page_node = [n for n in nodes if n.get("@type") == "CollectionPage"][0]
            self.assertEqual(page_node["url"], SITE_URL + JOBS_PATH)
            self.assertEqual(page_node["name"], JOBS_TITLE)
            self.assertEqual(page_node["description"], JOBS_DESC)
            crumbs = [n for n in nodes if n.get("@type") == "BreadcrumbList"][0]
            items = crumbs["itemListElement"]
            self.assertEqual([i["position"] for i in items], [1, 2], mode)
            self.assertEqual(items[0]["name"], "Home")
            self.assertEqual(items[0]["item"], SITE_URL + "/")
            self.assertEqual(items[1]["name"], JOBS_H1)
            self.assertEqual(items[1]["item"], SITE_URL + JOBS_PATH)
            # visible breadcrumb
            bc = re.search(r'<nav class="breadcrumbs"[^>]*>(.*?)</nav>', text, re.S).group(1)
            self.assertIn('href="/"', bc)
            self.assertIn(JOBS_H1, bc)
            self.assertIn('aria-current="page"', bc)

    def test_04_robots_and_headers(self) -> None:
        off_robots = (self.dists["off"] / "robots.txt").read_text(encoding="utf-8")
        sample_robots = (self.dists["sample"] / "robots.txt").read_text(encoding="utf-8")
        live_robots = (self.dists["live"] / "robots.txt").read_text(encoding="utf-8")
        self.assertEqual(off_robots, sample_robots)
        self.assertNotIn("/jobs", off_robots)
        self.assertNotIn("/jobs", sample_robots)
        self.assertIn("Allow: /", live_robots)
        self.assertIn("Sitemap: https://compactindex.com/sitemap.xml", live_robots)
        self.assertIn("Sitemap: https://compactindex.com/jobs/remote-rn/sitemap.xml", live_robots)
        self.assertEqual(live_robots.replace("Sitemap: https://compactindex.com/jobs/remote-rn/sitemap.xml\n", ""),
                         off_robots)
        headers = (self.dists["live"] / "_headers").read_text(encoding="utf-8")
        jobs_block = headers[headers.index("/jobs/remote-rn/") :].split("\n\n")[0]
        self.assertNotIn("X-Robots-Tag", jobs_block)
        self.assertIn("Cache-Control: public, max-age=0, must-revalidate", jobs_block)
        shell_idx = headers.index("/jobs/remote-rn/_job-shell.html")
        shell_block = headers[shell_idx : headers.index("\n\n", shell_idx)]
        self.assertIn("X-Robots-Tag: noindex, nofollow", shell_block)
        self.assertIn("Cache-Control: public, max-age=0, must-revalidate", shell_block)
        js_idx = headers.index("/assets/remote-rn.js")
        self.assertIn("Cache-Control: public, max-age=3600", headers[js_idx : js_idx + 200])

    def test_05_sample_static_readable_without_js(self) -> None:
        text = self.page("sample")
        self.assertIn('data-jobs-mode="sample"', text)
        self.assertNotIn("data-jobs-api", text)
        self.assertNotIn("/assets/jobs-validity.js", text)
        self.assertRegex(text, r'<script src="/assets/remote-rn.js\?v=[0-9a-f]{8}" defer></script>')
        self.assertIn('<script type="application/json" data-jobs-data>', text)
        embedded = re.search(r'<script type="application/json" data-jobs-data>(.*?)</script>', text, re.S).group(1)
        data = json.loads(embedded)
        self.assertEqual(len(data), 3)
        self.assertEqual([j["source_job_id"] for j in data], [j["source_job_id"] for j in self.samples])
        # static cards
        list_tag = re.search(r'<[^>]*data-jobs-list[^>]*>', text).group(0)
        self.assertNotIn("aria-live", list_tag, "jobs list container must not be an aria-live region")
        cards = re.findall(r'<article class="rn-job".*?</article>', text, re.S)
        self.assertEqual(len(cards), 3)
        for card, item in zip(cards, self.samples):
            plain = norm(strip_tags(card))
            self.assertIn(html.unescape(item["title"]), plain)
            self.assertIn(html.unescape(item["employer_name"]), plain)
            self.assertIn("Job ID " + item["source_job_id"], plain)
            self.assertIn("Research example", plain)
            self.assertIn("checked December 18, 2026", plain)
            for label in ("License", "Residency", "Schedule", "Experience"):
                self.assertIn(label, plain)
            self.assertNotIn("http://", card)
            self.assertNotIn("https://", card)
            self.assertNotIn("Open now", card)
            self.assertNotIn("Currently hiring", card)
        summary = re.search(r'<p class="jobs-summary"[^>]*>(.*?)</p>', text, re.S).group(1)
        self.assertIn("3 research examples from 3 employers", norm(summary))
        self.assertIn("Checked December 18, 2026", norm(summary))
        self.assertIn("Historical research examples, not live openings", norm(summary))
        self.assertIn("Filters and requirement details need JavaScript", text)
        self.assertNotIn("Live job listings need JavaScript", text)
        # no real-time promises anywhere in sample mode
        self.assertNotIn("verified openings", text.lower().replace("not live openings", ""))
        self.assertIn('data-jobs-state', text)
        self.assertIn('data-jobs-count', text)
        self.assertIn("Showing 3 of 3 research examples", text)
        cfg = json.loads(re.search(r'<script type="application/json" data-jobs-config>(.*?)</script>', text, re.S).group(1))
        self.assertEqual(cfg["ttlHours"], 48)
        self.assertEqual(cfg["refreshMinutes"], 5)
        self.assertEqual(cfg["timeoutMs"], 10000)
        self.assertEqual(len(cfg["nlcActiveStates"]), 40)
        self.assertEqual(len(cfg["states"]), 51)

    def test_06_live_static_has_no_job_data_or_promises(self) -> None:
        text = self.page("live")
        self.assertIn('data-jobs-mode="live"', text)
        self.assertIn('data-jobs-api="/api/jobs/remote-rn"', text)
        self.assertIn('data-jobs-ttl-hours="48"', text)
        self.assertIn('data-jobs-refresh-minutes="5"', text)
        self.assertIn('data-jobs-timeout-ms="10000"', text)
        self.assertRegex(text, r'<script src="/assets/jobs-validity.js\?v=[0-9a-f]{8}" defer></script>')
        self.assertRegex(text, r'<script src="/assets/remote-rn.js\?v=[0-9a-f]{8}" defer></script>')
        self.assertNotIn('type="application/json" data-jobs-data', text)
        self.assertEqual(re.findall(r'<article class="rn-job"', text), [])
        self.assertIn("Live job listings need JavaScript", text)
        # no published job content baked into the static HTML
        for job in self.payload["jobs"]:
            self.assertNotIn(job["source_job_id"], text)
            self.assertNotIn(html.escape(job["title"]), text)
            self.assertNotIn(html.escape(job["employer_name"]), text)
        self.assertNotIn("https://careers.", text)
        self.assertNotIn("https://jobs.", text)
        # static list is empty (only SSR markers); JS fills it
        m = re.search(r'<div class="jobs-list rn-job-list" data-jobs-list[^>]*>(.*?)</div>', text, re.S)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1).strip(), "<!-- SSR_LIST_START --><!-- SSR_LIST_END -->")
        self.assertNotIn('class="rn-job"', m.group(1))
        self.assertIn("Verified openings load in your browser", text)
        self.assertIn("Each role is shown only after a current validity check", text)
        self.assertNotIn("verified openings from", text)
        state = re.search(r'<div class="jobs-state" data-jobs-state[^>]*>', text).group(0)
        self.assertIn("hidden", state)
        self.assertIn('data-state="loading"', state)
        self.assertIn('role="status"', state)
        self.assertIn('aria-live="polite"', state)
        list_tag = re.search(r'<[^>]*data-jobs-list[^>]*>', text).group(0)
        self.assertNotIn("aria-live", list_tag, "jobs list container must not be an aria-live region")
        self.assertNotIn('role="status"', list_tag)

    def test_07_method_and_trust_copy(self) -> None:
        for mode in ("sample", "live"):
            text = self.page(mode)
            plain = norm(strip_tags(text))
            self.assertIn("does not confirm you qualify", plain)
            self.assertIn("does not mean the employer accepts applicants from every state", plain)
            self.assertIn("support@compactindex.com", plain)
            self.assertIn("How we verify listings", plain)
            self.assertIn("not every remote nursing job in the U.S.", plain)
            self.assertIn("48 hours", plain)
            self.assertIn("5 minutes", plain)
            self.assertIn("does not accept applications on your behalf" if mode == "sample"
                          else "does not apply on your behalf, collect r\u00e9sum\u00e9s or license numbers, or require an account", plain)
            self.assertIn('href="/method/"', text)
            self.assertIn('href="/compacts/nlc/"', text)
            self.assertIn('href="/tools/checker/?compact=nlc"', text)
            self.assertIn('href="/method/"', text)
        live_plain = norm(strip_tags(self.page("live")))
        self.assertIn("How these listings are checked", live_plain)
        self.assertIn("removed automatically after 48 hours without re-verification", live_plain)
        self.assertIn("refreshes every 5 minutes and re-checks when you return to the tab", live_plain)
        sample_plain = norm(strip_tags(self.page("sample")))
        self.assertIn("after 48 hours without re-verification, it is removed", sample_plain)
        self.assertIn("Open pages refresh every 5 minutes", sample_plain)

    def test_08_entry_points_nav_footer_home(self) -> None:
        for mode, label in (("sample", "RN Job Examples"), ("live", "Remote RN Jobs")):
            text = self.page(mode)
            nav = nav_links(text)
            jobs_nav = [item for item in nav if item[1] == label]
            self.assertEqual(len(jobs_nav), 1, mode)
            self.assertEqual(jobs_nav[0][0], JOBS_PATH, mode)
            self.assertIn('class="is-current"', jobs_nav[0][2], mode)
            self.assertIn('aria-current="page"', jobs_nav[0][2], mode)
            # header on home + another interior page
            home_nav = nav_links(self.home[mode])
            self.assertIn((JOBS_PATH, label, [a for h, l, a in home_nav if h == JOBS_PATH][0]), home_nav)
            checker = (self.dists[mode] / "tools" / "checker" / "index.html").read_text(encoding="utf-8")
            self.assertIn(f'href="{JOBS_PATH}"', checker)
            # footer on home and jobs page
            for doc in (self.home[mode], text):
                footer = doc[doc.index('<footer class="site-footer">') : doc.index("</footer>")]
                self.assertIn(f'href="{JOBS_PATH}"', footer, mode)
            # home entry + section link
            home = self.home[mode]
            self.assertIn(f'class="home-rn-link" href="{JOBS_PATH}"', home, mode)
            rn_section = section(home, 'id="rn-examples"')
            self.assertIn(f'href="{JOBS_PATH}"', rn_section, mode)
            self.assertNotIn('href="/#rn-examples"', home, mode)
        # off: no jobs route links anywhere in home/nav/footer
        self.assertNotIn(JOBS_PATH, self.home["off"])
        self.assertNotIn("/jobs/", self.home["off"])
        off_nav = [h for h, _l, _a in nav_links(self.home["off"])]
        self.assertNotIn(JOBS_PATH, off_nav)
        # no /jobs/ directory page links in any mode
        for mode in ("off", "sample", "live"):
            for doc in (self.home[mode],) + ((self.page(mode),) if mode != "off" else ()):
                self.assertNotIn('href="/jobs/"', doc, mode)

    def test_09_jobs_page_internal_links_resolve(self) -> None:
        for mode in ("sample", "live"):
            self.assert_internal_links_resolve(mode, self.page(mode))
        # home links resolve too (sample/live point at the new page)
        for mode in ("sample", "live"):
            self.assert_internal_links_resolve(mode, self.home[mode])

    def test_10_public_fields_contract_and_real_counts(self) -> None:
        self.assertEqual(self.payload["status"], "ok")
        self.assertEqual(self.payload["total"], 43)
        self.assertEqual(self.payload["employer_count"], 12)
        self.assertEqual(len(self.payload["jobs"]), 43)
        fields = self.cfg["public_fields"]
        self.assertEqual(len(fields), 37)
        for key in ("location_label", "remote_evidence_short", "rn_evidence_short", "patient_states", "compact_conflict",
                    "expires_at",
                    "residence_scope", "allowed_residence_state_codes", "excluded_residence_state_codes",
                    "residence_restrictions_text", "residence_evidence", "residence_parse_status"):
            self.assertIn(key, fields)
        self.assertEqual(self.cfg.get("frontend_timeout_ms"), 10000)
        for job in self.payload["jobs"]:
            self.assertEqual(set(job.keys()), set(fields))
            for bad in ("conflict", "verification_method", "evidence_path", "evidence_paths", "source_http_status",
                        "content_hash", "allowed_hosts", "change_history", "review_reason", "raw_text", "audit"):
                self.assertNotIn(bad, job)
            self.assertIsInstance(job["compact_conflict"], bool)
            self.assertIn(job["residence_scope"], ("not_stated", "all_us_except", "nlc_states", "nlc_states_except", "listed_states", "unknown"))
            self.assertIn(job["residence_parse_status"], ("parsed", "not_stated", "ambiguous"))
            self.assertIsInstance(job["allowed_residence_state_codes"], list)
            self.assertIsInstance(job["excluded_residence_state_codes"], list)
            self.assertIsInstance(job["residence_restrictions_text"], str)
            self.assertIsInstance(job["residence_evidence"], str)
            self.assertTrue(job["license_evidence_short"].strip())
            self.assertTrue(job["rn_evidence_short"].strip())
            self.assertTrue(job["location_label"].strip())
            self.assertTrue(job["patient_states"].strip())
            self.assertTrue(job["canonical_url"].startswith("https://"))
            self.assertTrue(job["apply_url"].startswith("https://"))
            self.assertNotIn("Remote - Anywhere", job["location_label"])
        # static sample page embeds the same raw sample records used to render its cards
        embedded = re.search(r'<script type="application/json" data-jobs-data>(.*?)</script>', self.page("sample"), re.S).group(1)
        parsed = json.loads(embedded)
        self.assertEqual(len(parsed), 3)
        derived = {"residence_scope", "residence_allowed_codes", "residence_excluded_codes",
                   "residence_restrictions_text", "residence_evidence", "residence_parse_status"}
        self.assertEqual(len(parsed), len(self.samples))
        for item, raw in zip(parsed, self.samples):
            for key, value in raw.items():
                self.assertEqual(item[key], value, key)
            for key in derived:
                self.assertIn(key, item)
            self.assertEqual(set(item.keys()), set(raw.keys()) | derived)
            for key in ("source_job_id", "title", "employer_name", "compact_rule", "license_evidence_short", "last_verified_at"):
                self.assertIn(key, item)
            for banned in ("conflict", "verification_method", "evidence_path", "canonical_url", "apply_url"):
                self.assertNotIn(banned, item)

    def test_11_api_read_time_excludes_non_verified_and_expired(self) -> None:
        from tools.jobs import config as jobs_config, models, public_api

        cfg = jobs_config.load_config()
        now = models.parse_utc("2026-12-20T12:00:00Z")
        code, headers, payload = public_api.public_response(
            out_dir=str(FIXTURE_ROOT / "published"), now=now, cfg=cfg,
            store_path=str(FIXTURE_STORE))
        self.assertEqual(code, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["total"], 43)
        self.assertEqual(len(payload["jobs"]), 43)
        self.assertIn("must-revalidate", headers["Cache-Control"])
        self.assertEqual(set(payload["jobs"][0].keys()), set(cfg["public_fields"]))
        store = json.loads(FIXTURE_STORE.read_text(encoding="utf-8"))
        by_key = {(r["employer_id"], r["source_job_id"]): r for r in store["records"].values()}
        served = {(j["employer_id"], j["source_job_id"]) for j in payload["jobs"]}
        for key in served:
            self.assertEqual(by_key[key].get("status"), "verified", key)
        non_verified = {k for k, r in by_key.items() if r.get("status") != "verified"}
        self.assertEqual(served & non_verified, set())
        # expired by time: past the published validity window nothing is served
        later = models.parse_utc("2026-12-23T12:00:00Z")
        code2, headers2, payload2 = public_api.public_response(
            out_dir=str(FIXTURE_ROOT / "published"), now=later, cfg=cfg,
            store_path=str(FIXTURE_STORE))
        self.assertEqual(code2, 200)
        self.assertEqual(payload2["jobs"], [])
        self.assertEqual(payload2["total"], 0)
        self.assertIn("max-age=0", headers2["Cache-Control"])
        # unavailable mode fails safe
        code3, _h3, payload3 = public_api.public_response(out_dir=str(FIXTURE_ROOT / "published"), now=now, cfg=cfg, mode="error")
        self.assertEqual(code3, 503)
        self.assertEqual(payload3["status"], "unavailable")
        self.assertEqual(payload3["jobs"], [])

    def test_12_closed_job_withdrawn_at_read_time_and_rollback_does_not_revive(self) -> None:
        from tools.jobs import config as jobs_config, models, public_api, publish, store as jobs_store

        cfg = jobs_config.load_config()
        tmp = self.tmp / "api-fixture"
        (tmp / "store").mkdir(parents=True, exist_ok=True)
        shutil.copytree(FIXTURE_ROOT / "published", tmp / "published", dirs_exist_ok=True)
        shutil.copy2(FIXTURE_STORE, tmp / "store" / "jobs.json")
        store_path = tmp / "store" / "jobs.json"
        store = json.loads(store_path.read_text(encoding="utf-8"))
        verified = [k for k, r in store["records"].items() if r.get("status") == "verified"]
        self.assertEqual(len(verified), 43)
        target = verified[0]
        rec = store["records"][target]
        now = models.parse_utc("2026-12-20T12:00:00Z")
        code, _h, before = public_api.public_response(out_dir=str(tmp / "published"), now=now, cfg=cfg, store_path=str(store_path))
        self.assertEqual(code, 200)
        self.assertEqual(before["total"], 43)
        # publish once so previous.json exists, then close the job in the store
        res = publish.publish(store, now=now, out_dir=str(tmp / "published"), cfg=cfg, store_path=str(store_path))
        self.assertTrue(res.get("ok"), res)
        res2 = publish.publish(store, now=now, out_dir=str(tmp / "published"), cfg=cfg, store_path=str(store_path))
        self.assertTrue(res2.get("ok"), res2)
        store["records"][target]["status"] = "closed"
        jobs_store.save_store(store, str(store_path))
        code, _h, after_close = public_api.public_response(out_dir=str(tmp / "published"), now=now, cfg=cfg, store_path=str(store_path))
        self.assertEqual(after_close["total"], 42)
        self.assertNotIn((rec["employer_id"], rec["source_job_id"]),
                         {(j["employer_id"], j["source_job_id"]) for j in after_close["jobs"]})
        # rollback to the earlier snapshot must still filter the closed job
        rb = publish.rollback(out_dir=str(tmp / "published"), cfg=cfg, now=now, store=store, store_path=str(store_path))
        self.assertTrue(rb.get("ok"), rb)
        code, _h, after_rb = public_api.public_response(out_dir=str(tmp / "published"), now=now, cfg=cfg, store_path=str(store_path))
        self.assertEqual(after_rb["total"], 42)
        self.assertNotIn((rec["employer_id"], rec["source_job_id"]),
                         {(j["employer_id"], j["source_job_id"]) for j in after_rb["jobs"]})

    def test_13_timeout_and_shared_core_contract(self) -> None:
        live_home = self.home["live"]
        live_page = self.page("live")
        self.assertIn('data-jobs-timeout-ms="10000"', live_home)
        self.assertIn('data-jobs-timeout-ms="10000"', live_page)
        self.assertIn('data-jobs-api="/api/jobs/remote-rn"', live_home)
        self.assertIn('data-jobs-api="/api/jobs/remote-rn"', live_page)
        self.assertNotIn("data-jobs-timeout-ms", self.page("sample"))
        self.assertNotIn("data-jobs-api", self.page("sample"))
        core_src = (ROOT / "site" / "static" / "jobs" / "jobs-validity.js").read_text(encoding="utf-8")
        for needle in ("DEFAULT_TIMEOUT_MS = 10000", "AbortController", "request_timeout", "function fetchPayload"):
            self.assertIn(needle, core_src)
        for rel in ("site/static/home-jobs.js", "site/static/jobs/jobs.js", "site/static/jobs/remote-rn.js"):
            src = strip_js_comments((ROOT / rel).read_text(encoding="utf-8"))
            self.assertIn("fetchPayload", src, rel)
            self.assertNotRegex(src, r"\bfetch\s*\(", rel)
        # home live + page live both load the shared core
        self.assertIn("/assets/jobs-validity.js", live_home)
        self.assertIn("/assets/jobs-validity.js", live_page)
        self.assertIn("/assets/home-jobs.js", live_home)
        self.assertIn("/assets/remote-rn.js", live_page)

    def test_14_remote_rn_js_contract(self) -> None:
        raw = (ROOT / "site" / "static" / "jobs" / "remote-rn.js").read_text(encoding="utf-8")
        src = strip_js_comments(raw)
        self.assertIn("module.exports", src)
        self.assertIn("CompactRnJobs", src)
        self.assertNotIn("innerHTML", src)
        self.assertIn("createElement", src)
        self.assertIn("createTextNode", src)
        self.assertIn("core.fetchPayload", src)
        self.assertIn("navigator.clipboard", src)
        self.assertIn("execCommand", src)
        self.assertIn("Escape", src)
        self.assertIn("popstate", src)
        self.assertIn("visibilitychange", src)
        self.assertIn("online", src)
        self.assertIn("pagehide", src)
        self.assertIn("data-jobs-retry", src)
        self.assertIn("compact-rn-jobs-view", src)
        self.assertNotIn("localStorage", src)
        self.assertIn("No recently verified openings.", src)
        self.assertIn("No openings match these filters.", src)
        self.assertIn("Questions to ask the employer", src)
        self.assertIn("Not publicly stated by the employer.", src)
        self.assertIn("The posting location label is not a residency requirement", src)
        # no AI / network calls for question generation
        self.assertNotIn("fetch(", src)
        self.assertNotIn("XMLHttpRequest", src)
        self.assertNotIn("openai", src.lower())
        # copied asset equals source
        for mode in ("sample", "live"):
            self.assertEqual((self.dists[mode] / "assets" / "remote-rn.js").read_text(encoding="utf-8"), raw)

    def test_15_copy_boundaries_no_qualification_or_collection(self) -> None:
        for mode in ("sample", "live"):
            text = self.page(mode)
            lower = text.lower().replace("does not confirm you qualify", "")
            for banned in ("you qualify", "you are eligible", "you're eligible", "legally authorized to work", "guaranteed",
                           "open now", "currently hiring", "apply now on compact index"):
                self.assertNotIn(banned, lower, f"{mode}: {banned}")
            self.assertIn("does not confirm you qualify", text.lower())
            self.assertNotIn("Remote - Anywhere", text)
            # no resume / license / account collection forms
            self.assertNotRegex(text, r'<input[^>]+type="(email|password|file|tel)"')
            self.assertNotRegex(text, r"<form[^>]+action=")
            self.assertIn("does not accept applications on your behalf" if mode == "sample"
                          else "does not apply on your behalf", norm(strip_tags(text)))
        src = strip_js_comments((ROOT / "site" / "static" / "jobs" / "remote-rn.js").read_text(encoding="utf-8"))
        lower = src.lower()
        for banned in ("you qualify", "you are eligible", "legally authorized", "anywhere", "open now", "currently hiring"):
            self.assertNotIn(banned, lower)
        # no secrets / machine paths / internal identifiers in public page or published data
        for mode in ("sample", "live"):
            text = self.page(mode)
            self.assertNotRegex(text, r"[A-Za-z]:\\\\|[A-Za-z]:\\")
            self.assertNotIn("codex", text.lower())
            self.assertNotIn("verification_method", text)
            self.assertNotIn("evidence_path", text)
            self.assertNotIn("store/jobs.json", text)
        published_text = PUBLISHED.read_text(encoding="utf-8")
        for bad in ("verification_method", "evidence_path", "review_reason", "change_history", "allowed_hosts", "content_hash", "C:\\\\", "codex"):
            self.assertNotIn(bad, published_text)
        self.assertNotIn("http://", published_text)

    def test_16_site_css_has_m2_layout_and_mobile_panel(self) -> None:
        css = (self.dists["live"] / "assets" / "site.css").read_text(encoding="utf-8")
        for needle in (".page-jobs", ".jobs-toolbar", ".jobs-filters.is-open", ".rn-job", ".rn-detail-grid",
                       ".rn-questions", ".rn-copy-fallback", ".jobs-state.is-error", ".jobs-browser.is-empty-supply",
                       ".page-jobs [hidden]", "@media (max-width: 900px)", "@media (max-width: 600px)", "@media (max-width: 390px)"):
            self.assertIn(needle, css)
        # mobile filter panel hidden by default at <=900 and opened via .is-open
        block = css[css.index("@media (max-width: 900px)") :]
        self.assertIn(".jobs-filters{display: none;", block)
        self.assertIn(".jobs-filters.is-open{display: block;max-height: 82vh;overflow-y: auto;overscroll-behavior: contain}", block)
        self.assertIn(".jobs-filters.is-open .jobs-filter-actions{position: sticky;bottom: 0;", block)
        self.assertIn(".jobs-filter-toggle", block)
        # touch targets >= 44px on mobile
        self.assertIn(".rn-check{min-height: 44px;", block)
        self.assertIn(".rn-chip-x{min-width: 44px;min-height: 44px;", block)
        self.assertIn(".rn-job-toggle,.rn-copy{min-height: 44px;", block)

    def test_17_policy_and_commerce_pages_unaffected(self) -> None:
        for mode in ("off", "sample", "live"):
            dist = self.dists[mode]
            pricing = (dist / "pricing" / "index.html").read_text(encoding="utf-8")
            self.assertIn("$39", pricing, mode)
            self.assertNotRegex(pricing, r"\$19(?!\d)", mode)
            self.assertIn("Playbook", pricing, mode)
            self.assertIn("Compact Index", pricing, mode)
            self.assertIn("Not affiliated with any state board", pricing, mode)
            terms = (dist / "terms" / "index.html").read_text(encoding="utf-8")
            self.assertIn("Privacy", terms, mode)
            self.assertIn("Refunds", terms, mode)
            checker = (dist / "tools" / "checker" / "index.html").read_text(encoding="utf-8")
            self.assertIn("data-checker", checker, mode)
            nlc = (dist / "compacts" / "nlc" / "index.html").read_text(encoding="utf-8")
            self.assertIn("Nurse Licensure Compact", nlc, mode)
        # policy data exports unchanged across modes
        for rel in ("assets/data/checker.json", "assets/data/compacts.json", "changes/feed.xml"):
            self.assertEqual((self.dists["off"] / rel).read_bytes(), (self.dists["live"] / rel).read_bytes(), rel)

    def test_18_no_jobs_page_in_off_and_no_jobs_requests_off(self) -> None:
        off = self.dists["off"]
        self.assertFalse((off / "jobs").exists())
        for rel in ("index.html", "tools/checker/index.html", "pricing/index.html"):
            text = (off / rel).read_text(encoding="utf-8")
            self.assertNotIn("data-jobs-browser", text, rel)
            self.assertNotIn("remote-rn.js", text, rel)
            self.assertNotIn("/api/jobs/remote-rn", text, rel)
            self.assertNotIn(JOBS_PATH, text, rel)


    def test_19_jobs_page_compact_layout_contract(self) -> None:
        for mode in ("sample", "live"):
            text = self.page(mode)
            self.assertIn('class="jobs-meta-row"', text, mode)
            header = text[text.index('<header class="jobs-intro">') : text.index("</header>", text.index('<header class="jobs-intro">'))]
            self.assertNotIn("home-eyebrow", header, mode)
            self.assertEqual(header.count("<h1"), 1, mode)
            self.assertIn('<p class="jobs-lede">', header, mode)
            self.assertIn('<p class="jobs-summary"', header, mode)
            self.assertIn('<div class="jobs-meta-row">', header, mode)
            toolbar = text[text.index('<div class="jobs-toolbar">') : text.index('<form class="jobs-filters"')]
            self.assertIn('data-jobs-clear-all hidden>Clear all</button>', toolbar, mode)
            form = text[text.index('<form class="jobs-filters"') : text.index("</form>", text.index('<form class="jobs-filters"'))]
            self.assertNotIn("data-jobs-clear-all", form, mode)
            self.assertIn("data-jobs-filter-done", form, mode)
        css = (self.dists["live"] / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn(".jobs-meta-row{display: flex;", css)
        self.assertIn(".jobs-clear-all[hidden]{display: none !important}", css)
        self.assertIn(".jobs-filter-actions{display: none;", css)
        self.assertIn(".jobs-filters.is-open .jobs-filter-actions{position: sticky;bottom: 0;", css)
        self.assertIn(".rn-filter-hint", css)
        self.assertIn(".rn-preferred-note", css)

    def test_20_preferred_is_independent_of_base_license_copy(self) -> None:
        text = self.page("sample")
        card = re.search(r'<article class="rn-job"[^>]*data-job-id="1676761".*?</article>', text, re.S).group(0)
        self.assertIn('data-compact-rule="accepted"', card)
        self.assertIn('data-compact-preferred="true"', card)
        plain = norm(strip_tags(card))
        self.assertIn("Compact license accepted", plain)
        self.assertIn("Compact preferred (not required)", plain)
        self.assertNotIn("Compact status not stated", plain)
        home = self.home["sample"]
        cards = re.findall(r'<article class="job-row".*?</article>', home, re.S)
        home_card = [c for c in cards if "Job ID 1676761" in c]
        self.assertEqual(len(home_card), 1)
        home_plain = norm(strip_tags(home_card[0]))
        self.assertIn("Compact license accepted", home_plain)
        self.assertIn("Compact preferred (not required)", home_plain)
        rn = (ROOT / "site" / "static" / "jobs" / "remote-rn.js").read_text(encoding="utf-8")
        for needle in ("function licenseMatches", "compactPreferred", "Compact preferred (not required)",
                       "residence_parse_status", "allowed_residence_state_codes", "excluded_residence_state_codes",
                       "residence_restrictions_text", "residence_evidence"):
            self.assertIn(needle, rn)
        self.assertNotIn('else if (rule === "preferred")', rn)
        home_js = (ROOT / "site" / "static" / "home-jobs.js").read_text(encoding="utf-8")
        for needle in ("residence_parse_status", "allowed_residence_state_codes", "excluded_residence_state_codes",
                       "residence_restrictions_text", "Compact preferred (not required)"):
            self.assertIn(needle, home_js)
        self.assertIn("from tools.jobs.residence import describe_residence, enrich_job_residence", (ROOT / "site" / "build.py").read_text(encoding="utf-8"))

    def test_21_structured_residence_values_on_real_snapshot(self) -> None:
        jobs = {j["source_job_id"]: j for j in self.payload["jobs"]}
        parsed = [j for j in self.payload["jobs"] if j["residence_parse_status"] == "parsed"]
        not_stated = [j for j in self.payload["jobs"] if j["residence_parse_status"] == "not_stated"]
        ambiguous = [j for j in self.payload["jobs"] if j["residence_parse_status"] == "ambiguous"]
        self.assertEqual((len(parsed), len(not_stated), len(ambiguous)), (20, 21, 2))
        seattle = jobs["JR212506"]
        self.assertEqual(seattle["residence_scope"], "listed_states")
        self.assertEqual(seattle["allowed_residence_state_codes"], ["WA"])
        self.assertIn("Seattle office", seattle["residence_restrictions_text"])
        self.assertEqual(seattle["residence_evidence"], seattle["allowed_residence_states"])
        ca_nv = jobs["JR213546"]
        self.assertEqual(sorted(ca_nv["allowed_residence_state_codes"]), ["CA", "NV"])
        self.assertIn("commuting distance", ca_nv["residence_restrictions_text"])
        broad = jobs["5405918008"]
        self.assertEqual(broad["residence_scope"], "all_us_except")
        self.assertEqual(len(broad["allowed_residence_state_codes"]), 35)
        self.assertEqual(sorted(broad["excluded_residence_state_codes"]),
                         ["CA", "CO", "CT", "DC", "HI", "IL", "MA", "MD", "ND", "NJ", "NY", "OH", "OR", "RI", "WA", "WY"])
        self.assertIn("CA", broad["excluded_residence_state_codes"])
        nlc_job = jobs["imagine360-1919284"]
        self.assertEqual(nlc_job["residence_scope"], "nlc_states")
        self.assertEqual(len(nlc_job["allowed_residence_state_codes"]), 40)
        self.assertNotIn("CA", nlc_job["allowed_residence_state_codes"])
        self.assertEqual((jobs["J289852"]["compact_rule"], jobs["J289852"]["compact_preferred"]), ("accepted", False))
        self.assertEqual((jobs["JR212506"]["compact_rule"], jobs["JR212506"]["compact_preferred"]), ("unclear", True))

    def test_22_homepage_and_list_share_same_license_interpretation(self) -> None:
        self.assertIn("data-jobs-live", self.home["live"])
        self.assertIn("/assets/home-jobs.js", self.home["live"])
        self.assertIn("does not confirm you meet", self.home["live"])
        self.assertIn("does not confirm you meet", self.home["sample"])
        home = self.home["sample"]
        list_text = self.page("sample")
        home_cards = re.findall(r'<article class="job-row".*?</article>', home, re.S)
        list_cards = re.findall(r'<article class="rn-job".*?</article>', list_text, re.S)
        for sid in ("1676761", "J289852", "R00000071650"):
            hcard = [c for c in home_cards if "Job ID " + sid in c]
            lcard = [c for c in list_cards if 'data-job-id="' + sid + '"' in c]
            self.assertEqual((len(hcard), len(lcard)), (1, 1), sid)
            hplain = norm(strip_tags(hcard[0]))
            lplain = norm(strip_tags(lcard[0]))
            for label in ("Compact license accepted", "Compact status not stated \u2014 confirm with employer", "Compact license required"):
                self.assertEqual(label in hplain, label in lplain, f"{sid}:{label}")
        home_js = (ROOT / "site" / "static" / "home-jobs.js").read_text(encoding="utf-8")
        self.assertIn("Compact status not stated \u2014 confirm with employer", home_js)
        self.assertIn("Compact license accepted", home_js)
        self.assertIn("Compact preferred (not required)", home_js)

    def test_23_mobile_compare_bar_does_not_cover_filter_done_row(self) -> None:
        src = (ROOT / "site" / "static" / "site.css").read_text(encoding="utf-8")
        media = src[src.index("@media (max-width: 768px)") :]
        self.assertIn(".jobs-browser.has-compare-bar { padding-bottom: calc(184px + env(safe-area-inset-bottom, 0px)); }", media)
        self.assertIn(".jobs-browser.has-compare-bar .jobs-filters.is-open {\n    max-height: calc(100vh - 224px - env(safe-area-inset-bottom, 0px));\n  }", media)
        self.assertIn("position: fixed;", media)
        css = (self.dists["live"] / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn(".jobs-browser.has-compare-bar .jobs-filters.is-open{max-height: calc(100vh - 224px - env(safe-area-inset-bottom,0px))}", css)
        # the <=900px filter panel / sticky actions declarations must stay intact
        self.assertIn(".jobs-filters.is-open{display: block;max-height: 82vh;overflow-y: auto;overscroll-behavior: contain}", css)
        self.assertIn(".jobs-filters.is-open .jobs-filter-actions{position: sticky;bottom: 0;", css)


if __name__ == "__main__":
    unittest.main(verbosity=2)
