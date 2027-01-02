#!/usr/bin/env python3
"""M1 homepage information architecture, navigation and jobs-mode tests.

Pure Python standard library. Builds the site into temporary directories with
the documented environment overrides and checks the M1 acceptance checklist
(single H1, primary navigation, mobile menu controls, checker GET contract,
no-JS path, profession directory, jobs modes off/sample/live/empty/error,
official-source and Playbook entry points, canonical/sitemap protection and
internal link integrity).

Run after ``python site/build.py``:

    python -B -X utf8 -m unittest tools.test_m1_homepage -v
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "site" / "build.py"
DATA_DIR = ROOT / "data"
STATIC = ROOT / "site" / "static"
DEFAULT_DIST = ROOT / "site" / "dist"

SITE_URL = "https://compactindex.com"
NOW = "2026-12-18T12:00:00Z"

CORE_NAV = [
    ("License Checker", "/tools/checker/"),
    ("Compacts", "/compacts/"),
    ("States", "/states/"),
    ("Updates", "/changes/"),
    ("Guides", "/guides/"),
    ("Pricing", "/pricing/"),
]

H2_ORDER = [
    "Check a licensing pathway",
    "Explore licensing by profession",
    "Start from a state or a compact",
    "Licensing changes",
    "Applying for a California RN license?",
    "How these answers are verified",
    "Take your licensing checklist offline.",
    "Questions before you apply",
    "Rules, employer requirements and fees are different things.",
]


def build_site(dist: Path, *, mode: str | None = None, data_dir: Path | None = None, now: str | None = None) -> None:
    env = dict(os.environ)
    env["COMPACT_DIST_DIR"] = str(dist)
    env["PYTHONUTF8"] = "1"
    for key, value in (("COMPACT_JOBS_MODE", mode), ("COMPACT_JOBS_DATA_DIR", None if data_dir is None else str(data_dir)), ("COMPACT_JOBS_NOW", now)):
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    proc = subprocess.run([sys.executable, "-B", str(BUILD)], cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"build failed ({proc.returncode}): {proc.stderr[-2000:]}")


def job(**overrides) -> dict:
    base = {
        "employer_id": "acme",
        "employer_name": "Acme Health",
        "source_job_id": "A-1",
        "title": "Remote RN Case Manager",
        "role_family": "case_management",
        "canonical_url": "https://example.invalid/job/a1",
        "apply_url": "https://example.invalid/job/a1/apply",
        "remote_type": "fully_remote",
        "compact_rule": "accepted",
        "compact_preferred": False,
        "license_evidence_short": "Active multistate RN license accepted.",
        "specified_licenses": "Multistate RN license or a single-state RN license",
        "residence_rule": "not_stated",
        "allowed_residence_states": "",
        "work_timezone": "Eastern Time",
        "shift_text": "Day shift",
        "weekend_rule": "unclear",
        "required_experience": "3 years of clinical experience",
        "preferred_experience": "",
        "specialty": "Case management",
        "last_verified_at": "2026-12-18T10:00:00Z",
        "valid_until": "2026-12-20T10:00:00Z",
    }
    base.update(overrides)
    return base


def write_bundle(data_dir: Path, jobs: list[dict]) -> None:
    published = data_dir / "published"
    published.mkdir(parents=True, exist_ok=True)
    payload = {"generated_at": NOW, "valid_until": "2026-12-20T10:00:00Z", "status": "ok", "total": len(jobs), "employer_count": len({j["employer_id"] for j in jobs}), "jobs": jobs}
    (published / "remote-rn.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def section(html_text: str, marker: str) -> str:
    """Return the substring from ``marker`` up to the next ``</section>``."""
    idx = html_text.find(marker)
    if idx < 0:
        return ""
    end = html_text.find("</section>", idx)
    return html_text[idx : end if end >= 0 else len(html_text)]


def strip_tags(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def h_tags(html_text: str, level: int) -> list[str]:
    return [strip_tags(m.group(1)) for m in re.finditer(rf"<h{level}\b[^>]*>(.*?)</h{level}>", html_text, re.S)]


def links(fragment: str) -> list[tuple[str, str, str]]:
    out = []
    for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", fragment, re.S):
        attrs = m.group(1)
        href = re.search(r'href="([^"]*)"', attrs)
        out.append((href.group(1) if href else "", strip_tags(m.group(2)), attrs))
    return out


def nav_links(html_text: str) -> list[tuple[str, str, str]]:
    m = re.search(r'<nav id="primary-nav"[^>]*>(.*?)</nav>', html_text, re.S)
    return links(m.group(1)) if m else []


class M1Base(unittest.TestCase):
    tmp: Path
    dists: dict[str, Path]

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="m1-homepage-"))
        cls.dists = {}

        off = cls.tmp / "off"
        build_site(off, mode="off")
        cls.dists["off"] = off

        sample = cls.tmp / "sample"
        build_site(sample, mode="sample")
        cls.dists["sample"] = sample

        live_data = cls.tmp / "live-data"
        write_bundle(
            live_data,
            [
                job(employer_id="zeta", employer_name="Zeta Care", source_job_id="Z-1", title="Zeta Triage RN", last_verified_at="2026-12-18T11:00:00Z", valid_until="2026-12-20T11:00:00Z"),
                job(employer_id="acme", employer_name="Acme Health", source_job_id="A-1", title="Acme First RN", last_verified_at="2026-12-18T10:00:00Z", valid_until="2026-12-20T10:00:00Z"),
                job(employer_id="acme", employer_name="Acme Health", source_job_id="A-2", title="Acme Duplicate Employer RN", last_verified_at="2026-12-18T09:30:00Z", valid_until="2026-12-20T09:30:00Z"),
                job(employer_id="beta", employer_name="Beta Health", source_job_id="B-1", title="Beta Review RN", last_verified_at="2026-12-18T08:00:00Z", valid_until="2026-12-20T08:00:00Z"),
                job(employer_id="gamma", employer_name="Gamma Health", source_job_id="G-1", title="Stale TTL RN", last_verified_at="2026-12-16T08:00:00Z", valid_until="2026-12-25T08:00:00Z"),
                job(employer_id="delta", employer_name="Delta Health", source_job_id="D-1", title="Expired Deadline RN", last_verified_at="2026-12-18T08:00:00Z", valid_until="2026-12-18T11:00:00Z"),
                job(employer_id="epsilon", employer_name="Epsilon Health", source_job_id="E-1", title="Hybrid Role RN", remote_type="hybrid", last_verified_at="2026-12-18T11:30:00Z", valid_until="2026-12-20T11:30:00Z"),
            ],
        )
        live = cls.tmp / "live"
        build_site(live, mode="live", data_dir=live_data, now=NOW)
        cls.dists["live"] = live
        cls.live_data = live_data

        error_data = cls.tmp / "error-data"
        error_data.mkdir(parents=True, exist_ok=True)
        error = cls.tmp / "error"
        build_site(error, mode="live", data_dir=error_data, now=NOW)
        cls.dists["error"] = error

        empty_data = cls.tmp / "empty-data"
        write_bundle(empty_data, [job(employer_id="old", employer_name="Old Health", source_job_id="O-1", last_verified_at="2026-12-15T08:00:00Z", valid_until="2026-12-16T08:00:00Z")])
        empty = cls.tmp / "empty"
        build_site(empty, mode="live", data_dir=empty_data, now=NOW)
        cls.dists["empty"] = empty

        cls.html = {name: (path / "index.html").read_text(encoding="utf-8") for name, path in cls.dists.items()}

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)


class HomepageStructureTests(M1Base):
    def test_01_single_h1_and_heading_order(self) -> None:
        for name in ("off", "sample", "live"):
            text = self.html[name]
            h1s = h_tags(text, 1)
            self.assertEqual(h1s, ["Check your path to practice in another state."], name)
            h2s = h_tags(text, 2)
            if name == "off":
                expected = H2_ORDER
            else:
                expected = H2_ORDER[:3] + ["What does a remote RN job actually require?"] + H2_ORDER[3:]
            self.assertEqual(h2s, expected, name)

    def test_02_home_meta_and_canonical(self) -> None:
        text = self.html["off"]
        self.assertIn("<title>U.S. Licensure Compact Checker — Compare Six Health Profession Compacts | Compact Index</title>", text)
        desc = re.search(r'<meta name="description" content="([^"]+)"', text)
        self.assertIsNotNone(desc)
        self.assertIn("six U.S. health-profession licensure compacts", desc.group(1))
        self.assertIn(f'<link rel="canonical" href="{SITE_URL}/">', text)
        self.assertEqual(text.count('rel="canonical"'), 1)
        self.assertIn('property="og:title"', text)
        self.assertIn('"@type":"FAQPage"', text)
        self.assertIn('"@type":"WebSite"', text)
        self.assertIn('"@type":"Organization"', text)

    def test_03_primary_nav_core_entries_and_order(self) -> None:
        for name in ("off", "sample", "live", "error", "empty"):
            items = [(label, href) for href, label, _ in nav_links(self.html[name])]
            if name == "off":
                self.assertEqual(items, CORE_NAV, name)
            elif name == "sample":
                self.assertEqual(items[:4] + items[5:], CORE_NAV, name)
                # M2: the nav entry points to the single standalone jobs route.
                self.assertEqual(items[4], ("RN Job Examples", "/jobs/remote-rn/"), name)
            else:
                self.assertEqual(items[:4] + items[5:], CORE_NAV, name)
                self.assertEqual(items[4], ("Remote RN Jobs", "/jobs/remote-rn/"), name)
            self.assertEqual(len(nav_links(self.html[name])), len(items))

    def test_04_primary_nav_on_interior_pages(self) -> None:
        dist = self.dists["off"]
        for rel, expected in (("tools/checker/index.html", "/tools/checker/"), ("compacts/index.html", "/compacts/"), ("states/index.html", "/states/"), ("changes/index.html", "/changes/"), ("pricing/index.html", "/pricing/")):
            text = (dist / rel).read_text(encoding="utf-8")
            items = [(label, href) for href, label, _ in nav_links(text)]
            self.assertEqual(items, CORE_NAV, rel)
            current = re.search(r'<a href="([^"]+)" class="is-current" aria-current="page">', text)
            self.assertIsNotNone(current, rel)
            self.assertEqual(current.group(1), expected, rel)
        home = self.html["off"]
        self.assertNotIn('aria-current="page"', home)

    def test_05_mobile_menu_controls_and_script(self) -> None:
        for name in ("off", "sample", "live"):
            text = self.html[name]
            self.assertIn('<html lang="en-US" class="no-js">', text)
            self.assertRegex(text, r'<button class="nav-toggle" type="button" aria-expanded="false" aria-controls="primary-nav" aria-label="Open menu" hidden>')
            self.assertEqual(text.count('id="primary-nav"'), 1)
            self.assertRegex(text, r'<script src="/assets/nav.js\?v=[0-9a-f]{8}" defer></script>')
        dist = self.dists["off"]
        self.assertTrue((dist / "assets" / "nav.js").exists())
        nav_js = (dist / "assets" / "nav.js").read_text(encoding="utf-8")
        for token in ('classList.remove("no-js")', 'classList.add("has-js")', 'aria-expanded', 'aria-label', 'Escape', 'toggle.focus()', 'first.focus()', 'resize'):
            self.assertIn(token, nav_js)
        headers = (dist / "_headers").read_text(encoding="utf-8")
        self.assertIn("/assets/nav.js", headers)

    def test_06_responsive_navigation_css(self) -> None:
        css = (STATIC / "site.css").read_text(encoding="utf-8")
        self.assertIn(".has-js .nav-toggle { display: inline-flex;", css)
        self.assertIn(".has-js .main-nav { display: none;", css)
        self.assertIn(".has-js .main-nav.is-open { display: flex; max-height: calc(100dvh - var(--header-h)); overflow-y: auto; }", css)
        self.assertIn(".no-js .main-nav", css)
        self.assertIn(".nav-toggle[hidden] { display: none !important; }", css)
        for width in ("1024px", "900px", "600px", "390px"):
            self.assertIn(f"@media (max-width: {width})", css)

    def test_07_home_checker_form_get_contract(self) -> None:
        text = self.html["off"]
        self.assertRegex(text, r'<form class="checker-form" data-checker action="/tools/checker/" method="get">')
        form = text[text.index('<form class="checker-form"') : text.index("</form>")]
        for name in ("compact", "home", "target"):
            self.assertIn(f'name="{name}"', form)
        self.assertIn("Profession &amp; compact", form)
        self.assertIn("State where you hold a license", form)
        self.assertIn("Target state", form)
        self.assertIn("For the NLC, this is your primary residence state.", form)
        self.assertIn("Check pathway", form)
        self.assertIn("Select a compact...", form)
        # M1.3: the large idle result placeholder is gone; the result container starts hidden
        # behind a one-line hint and is revealed by checker.js when a result exists.
        self.assertNotIn("Your pathway will appear here", form)
        self.assertRegex(form, r'<div class="checker-result" data-checker-result data-result-type="idle" aria-live="polite" hidden></div>')
        self.assertIn('class="checker-hint" data-checker-hint', form)
        self.assertIn("Choose a profession, your license state, and a target state to see the pathway.", form)
        self.assertIn("Free to use. No account or email.", form)
        self.assertNotIn("Official status only", form)

    def test_08_checker_presets_two_visible_four_in_details(self) -> None:
        text = self.html["off"]
        form = text[text.index('<form class="checker-form"') : text.index("</form>")]
        presets = re.findall(r'data-preset="([^"]+)"', form)
        self.assertEqual(presets, ["tx-ca-nursing", "tx-fl-nursing", "ny-fl-psypact", "tx-co-counseling", "ca-tx-medicine", "oh-fl-social-work"])
        main_part, _, more_part = form.partition('<details class="preset-more">')
        self.assertIn('data-preset="tx-ca-nursing"', main_part)
        self.assertIn('data-preset="tx-fl-nursing"', main_part)
        self.assertNotIn('data-preset="ny-fl-psypact"', main_part)
        self.assertIn("<summary>More examples</summary>", more_part)
        for preset in ("ny-fl-psypact", "tx-co-counseling", "ca-tx-medicine", "oh-fl-social-work"):
            self.assertIn(f'data-preset="{preset}"', more_part)

    def test_09_profession_directory_lists_six_compacts(self) -> None:
        block = section(self.html["off"], 'id="professions"')
        self.assertTrue(block)
        rows = re.findall(r'<a class="dir-row" href="/compacts/[a-z-]+/">', block)
        self.assertEqual(len(rows), 6, "six profession rows expected")
        self.assertEqual(len(re.findall(r'<li class="dir-item">', block)), 6)
        for slug in ("nlc", "psypact", "counseling", "social-work", "pt", "imlc"):
            self.assertIn(f'href="/compacts/{slug}/"', block)
        self.assertIn('class="dir-list"', block)
        self.assertIn('class="dir-stats"', block)
        self.assertIn("Active", block)
        self.assertIn("Not a member", block)
        self.assertIn("Implementing", block)
        self.assertIn("Pending", block)
        self.assertIn("Explore licensing by profession", block)

    def test_10_state_and_compact_explore_directory(self) -> None:
        block = section(self.html["off"], 'id="explore"')
        states = json.loads((DATA_DIR / "states.json").read_text(encoding="utf-8"))["states"]
        for st in states:
            self.assertIn(f'href="/states/{st["slug"]}/"', block)
        for slug in ("nlc", "psypact", "counseling", "social-work", "pt", "imlc"):
            self.assertIn(f'href="/compacts/{slug}/"', block)
        self.assertIn("Open the full checker", block)

    def test_11_home_trust_disclaimer_and_method_links(self) -> None:
        text = self.html["off"]
        self.assertIn("Confirm your requirements with the relevant board before you practice.", text)
        self.assertIn("Independent reference &middot; Not affiliated with any commission", text)
        self.assertIn("Not affiliated with any state board, compact commission, or employer.", text)
        self.assertIn('href="/method/"', text)
        self.assertIn('href="/terms/#corrections"', text)
        self.assertIn('href="/terms/#privacy-policy"', text)
        self.assertIn("support@compactindex.com", text)

    def test_12_playbook_cta_preserved(self) -> None:
        block = section(self.html["off"], 'id="playbook"')
        self.assertIn("Take your licensing checklist offline.", block)
        self.assertIn("$39", block)
        self.assertIn('href="/pricing/"', block)
        self.assertIn("one-time", strip_tags(block).lower())

    def test_13_footer_structure_and_external_links(self) -> None:
        text = self.html["off"]
        footer = text[text.index('<footer class="site-footer">') : text.index("</footer>")]
        self.assertIn('class="footer-grid"', footer)
        for heading in ("Licensing tools", "Reference", "About &amp; support", "Health-profession compacts"):
            self.assertIn(f"<h3>{heading}</h3>", footer)
        for href in ("/tools/checker/", "/compacts/", "/states/", "/changes/", "/guides/", "/method/", "/dataset/", "/brandpack/", "/pricing/", "/changes/feed.xml", "/terms/#about", "/terms/#corrections", "/terms/", "/terms/#privacy-policy"):
            self.assertIn(f'href="{href}"', footer)
        self.assertEqual(re.findall(r'href="(https?://[^"]+)"', footer), ["https://www.youtube.com/@CompactIndex"])
        self.assertIn('href="https://www.youtube.com/@CompactIndex" target="_blank" rel="noopener"', footer)
        self.assertNotIn("twelve.tools", footer)
        self.assertNotIn("findly.tools", footer)
        self.assertNotIn('rel="noopener">Findly</a>', footer)
        self.assertNotIn("findly-tools-badge", footer)
        self.assertNotIn("utm_source=compactindex", footer)
        self.assertNotIn("<img", footer)
        self.assertIn("&copy; 2027 Compact Index", footer)
        self.assertNotIn("/#rn-examples", footer, "jobs footer link must stay hidden when mode is off")

    def test_14_faq_and_changes_sections(self) -> None:
        text = self.html["off"]
        faq = section(text, 'id="faq"')
        self.assertEqual(len(re.findall(r"<details class=\"faq-item\">", faq)), 6)
        self.assertIn("<summary><h3>", faq)
        changes = section(text, 'id="changes"')
        self.assertNotIn("Upcoming &middot; Scheduled", changes)
        self.assertNotIn('class="change-row change-row-upcoming"', changes)
        confirmed = changes.count('class="change-row"')
        self.assertEqual(confirmed, 3, "three recent confirmed changes on the homepage")
        sample_live = section(self.html["sample"], 'id="faq"')
        self.assertEqual(len(re.findall(r"<details class=\"faq-item\">", sample_live)), 7)
        self.assertIn("What do the remote RN job labels mean?", sample_live)

    def test_15_guide_and_method_cards(self) -> None:
        block = section(self.html["off"], 'id="guides"')
        self.assertIn('href="/guides/california-rn-endorsement/"', block)
        self.assertIn("Applying for a California RN license?", block)
        self.assertIn('href="/method/"', block)
        self.assertIn("How these answers are verified", block)

    def test_16_jobs_config_in_site_json(self) -> None:
        site = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))
        jobs = site.get("jobs")
        self.assertIsInstance(jobs, dict)
        self.assertEqual(jobs.get("mode"), "off")
        self.assertEqual(jobs.get("mode_env"), "COMPACT_JOBS_MODE")
        self.assertEqual(jobs.get("data_dir_env"), "COMPACT_JOBS_DATA_DIR")
        self.assertEqual(jobs.get("now_env"), "COMPACT_JOBS_NOW")
        self.assertEqual(jobs.get("verification_ttl_hours"), 48)
        self.assertEqual(jobs.get("max_homepage_items"), 3)
        self.assertEqual(jobs.get("frontend_refresh_minutes"), 5)
        self.assertEqual(site.get("content_updates", {}).get("/"), "2026-12-18")


class JobsModeTests(M1Base):
    def test_20_off_hides_jobs_everywhere(self) -> None:
        text = self.html["off"]
        self.assertNotIn('id="rn-examples"', text)
        self.assertNotIn("data-jobs-mode", text)
        self.assertNotIn("/#rn-examples", text)
        self.assertNotIn("remote RN job", text.lower())
        self.assertNotIn("job-row", text)

    def test_21_sample_shows_three_dated_research_examples(self) -> None:
        text = self.html["sample"]
        block = section(text, 'id="rn-examples"')
        self.assertIn('data-jobs-mode="sample"', block)
        self.assertIn("What does a remote RN job actually require?", block)
        self.assertEqual(len(re.findall(r'<article class="job-row"', block)), 3)
        self.assertIn('class="job-tag is-sample"', block)
        self.assertIn("Research example", block)
        self.assertIn("Dated research examples", block)
        self.assertIn("may have closed", block)
        self.assertNotIn('class="job-tag is-live"', block)
        samples = json.loads((DATA_DIR / "jobs" / "samples.json").read_text(encoding="utf-8"))
        for item in samples["samples"][:3]:
            self.assertIn(html.escape(item["employer_name"]), block)
            self.assertIn(html.escape(item["source_job_id"]), block)
        self.assertNotIn("http://", block)
        self.assertNotIn("https://", block, "homepage job cards must not link to employer pages")
        self.assertIn("Compare example RN job requirements", text)
        footer = text[text.index('<footer class="site-footer">') : text.index("</footer>")]
        self.assertIn('href="/jobs/remote-rn/"', footer)
        self.assertIn("RN job examples", footer)

    def test_22_live_static_html_contains_no_job_data_and_uses_public_api(self) -> None:
        # M1.3 P0-01: live jobs are never baked into static HTML. The build output must
        # not depend on the jobs data directory and must only expose a container that
        # /assets/home-jobs.js fills from the same-origin M5.1.1 public API.
        text = self.html["live"]
        block = section(text, 'id="rn-examples"')
        self.assertIn('data-jobs-mode="live"', block)
        self.assertIn("data-jobs-live", block)
        self.assertIn('data-jobs-api="/api/jobs/remote-rn"', block)
        self.assertIn('data-jobs-ttl-hours="48"', block)
        self.assertIn('data-jobs-refresh-minutes="5"', block)
        self.assertIn('data-jobs-max-items="3"', block)
        self.assertIn('data-jobs-live-list', block)
        list_tag = re.search(r"<[^>]*data-jobs-live-list[^>]*>", block).group(0)
        self.assertNotIn("aria-live", list_tag, "live list container must not be an aria-live region")
        status_tag = re.search(r"<[^>]*data-jobs-live-status[^>]*>", block).group(0)
        self.assertIn('role="status"', status_tag)
        self.assertIn('aria-live="polite"', status_tag)
        self.assertIn("<noscript>", block)
        self.assertIn("Live job summaries need JavaScript.", block)
        self.assertIn("Live listings load in your browser.", block)
        self.assertEqual(re.findall(r'<article class="job-row"', block), [])
        self.assertEqual(re.findall(r'<article class="job-row"', text), [])
        for title in ("Zeta Triage RN", "Acme First RN", "Beta Review RN", "Acme Duplicate Employer RN", "Stale TTL RN", "Expired Deadline RN", "Hybrid Role RN"):
            self.assertNotIn(title, text, f"live job title leaked into static HTML: {title}")
        self.assertNotIn("Zeta Care", text)
        self.assertNotIn("job-tag is-live", text)
        self.assertNotIn("apply_url", block)
        self.assertNotIn("Verified job openings", block)
        self.assertIn("removed after 48 hours", block)
        self.assertIn("Explore remote RN jobs", text)
        self.assertIn('href="/tools/checker/?compact=nlc"', block)
        self.assertRegex(text, r'<script src="/assets/jobs-validity.js\?v=[0-9a-f]{8}" defer></script>')
        self.assertRegex(text, r'<script src="/assets/home-jobs.js\?v=[0-9a-f]{8}" defer></script>')
        dist = self.dists["live"]
        validity = (dist / "assets" / "jobs-validity.js").read_text(encoding="utf-8")
        home_js = (dist / "assets" / "home-jobs.js").read_text(encoding="utf-8")
        for token in ("isJobCurrentlyValid", "last_verified_at", "valid_until", "cache: \"no-store\"", "CompactJobsValidity"):
            self.assertIn(token, validity + home_js, token)
        headers = (dist / "_headers").read_text(encoding="utf-8")
        self.assertIn("/assets/jobs-validity.js", headers)
        self.assertIn("/assets/home-jobs.js", headers)
        # Static output is identical whatever the data directory contains (no build-time job reads).
        other = section(self.html["error"], 'id="rn-examples"')
        self.assertEqual(block, other)

    def test_23_live_build_stays_safe_without_data_and_checker_is_intact(self) -> None:
        text = self.html["error"]
        block = section(text, 'id="rn-examples"')
        self.assertEqual(re.findall(r'<article class="job-row"', block), [])
        self.assertIn('data-jobs-live-list', block)
        self.assertIn("Live job summaries need JavaScript.", block)
        self.assertIn('class="checker-form" data-checker', text)
        home_js = (self.dists["error"] / "assets" / "home-jobs.js").read_text(encoding="utf-8")
        self.assertIn("Verified job summaries are temporarily unavailable.", home_js)
        self.assertIn("The license checker above is unaffected.", home_js)
        self.assertIn("No cached or expired postings are shown.", home_js)

    def test_24_live_empty_and_closed_states_are_runtime_only(self) -> None:
        block = section(self.html["empty"], 'id="rn-examples"')
        self.assertEqual(re.findall(r'<article class="job-row"', block), [])
        self.assertIn('data-jobs-live-list', block)
        home_js = (self.dists["empty"] / "assets" / "home-jobs.js").read_text(encoding="utf-8")
        self.assertIn("No verified remote RN roles right now.", home_js)
        self.assertIn("scheduleExpiry", home_js)
        self.assertIn("pruneAndRender", home_js)

    def test_25_invalid_mode_falls_back_to_off_and_alias_maps_to_sample(self) -> None:
        sys.path.insert(0, str(ROOT / "site"))
        try:
            import build as site_build  # type: ignore
        finally:
            sys.path.pop(0)
        saved = {k: os.environ.get(k) for k in ("COMPACT_JOBS_MODE", "COMPACT_JOBS_DATA_DIR", "COMPACT_JOBS_NOW")}
        try:
            os.environ["COMPACT_JOBS_MODE"] = "bogus"
            self.assertEqual(site_build.jobs_mode(), "off")
            bogus = site_build.page_home()
            self.assertNotIn('id="rn-examples"', bogus)
            self.assertNotIn("/#rn-examples", bogus)

            os.environ["COMPACT_JOBS_MODE"] = "examples"
            self.assertEqual(site_build.jobs_mode(), "sample")
            alias = site_build.page_home()
            self.assertIn('data-jobs-mode="sample"', alias)
            self.assertIn("RN Job Examples", alias)

            os.environ["COMPACT_JOBS_MODE"] = ""
            self.assertEqual(site_build.jobs_mode(), "off")

            os.environ["COMPACT_JOBS_MODE"] = "live"
            os.environ["COMPACT_JOBS_DATA_DIR"] = str(self.live_data)
            os.environ["COMPACT_JOBS_NOW"] = NOW
            self.assertEqual(site_build.jobs_mode(), "live")
            live = site_build.page_home()
            self.assertIn('data-jobs-mode="live"', live)
            self.assertIn("data-jobs-api=\"/api/jobs/remote-rn\"", live)
            self.assertEqual(len(re.findall(r'<article class="job-row"', live)), 0)
            self.assertRegex(live, r'<script src="/assets/home-jobs.js\?v=[0-9a-f]{8}" defer></script>')

            os.environ["COMPACT_JOBS_NOW"] = "2026-12-21T00:00:00Z"
            expired = site_build.page_home()
            self.assertIn('data-jobs-mode="live"', expired)
            self.assertEqual(len(re.findall(r'<article class="job-row"', expired)), 0)
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


class LinkAndSeoProtectionTests(M1Base):
    def _all_html(self, dist: Path) -> dict[str, str]:
        return {str(p.relative_to(dist)).replace("\\", "/"): p.read_text(encoding="utf-8", errors="replace") for p in dist.rglob("*.html")}

    def test_30_internal_links_on_home_and_nav_pages_resolve(self) -> None:
        dist = self.dists["off"]
        pages = ["index.html", "tools/checker/index.html", "compacts/index.html", "states/index.html", "changes/index.html", "pricing/index.html", "guides/california-rn-endorsement/index.html", "terms/index.html"]
        checked = 0
        missing: list[tuple[str, str]] = []
        for rel in pages:
            text = (dist / rel).read_text(encoding="utf-8")
            for href, _label, _attrs in links(text):
                if not href or href.startswith(("#", "mailto:", "tel:", "http://", "https://", "data:")):
                    continue
                path = href.split("#", 1)[0].split("?", 1)[0]
                if not path:
                    continue
                checked += 1
                target = dist / path.lstrip("/")
                if path.endswith("/"):
                    target = target / "index.html"
                if not target.exists():
                    missing.append((rel, href))
        self.assertGreater(checked, 150)
        self.assertEqual(missing, [], f"broken internal links: {missing[:10]}")

    def test_31_sitemap_robots_headers_and_counts(self) -> None:
        dist = self.dists["off"]
        html_files = list(dist.rglob("*.html"))
        self.assertEqual(len(html_files), 382)
        sitemap = (dist / "sitemap.xml").read_text(encoding="utf-8")
        locs = re.findall(r"<loc>(.*?)</loc>", sitemap)
        self.assertEqual(len(locs), 380)
        self.assertTrue(all(loc.startswith(SITE_URL) for loc in locs))
        self.assertFalse(any("/jobs" in loc for loc in locs))
        home_entry = re.search(r"<url>\s*<loc>https://compactindex\.com/</loc>\s*<lastmod>(.*?)</lastmod>", sitemap)
        self.assertIsNotNone(home_entry)
        self.assertEqual(home_entry.group(1), "2027-01-01")
        self.assertFalse((dist / "jobs").exists())
        self.assertNotIn("jobs-dist", sitemap)
        self.assertFalse((dist / "jobs-dist").exists())
        robots = (dist / "robots.txt").read_text(encoding="utf-8")
        self.assertIn("Sitemap: https://compactindex.com/sitemap.xml", robots)
        self.assertIn("Bytespider", robots)
        headers = (dist / "_headers").read_text(encoding="utf-8")
        self.assertIn("/assets/nav.js", headers)
        feed = (dist / "changes" / "feed.xml").read_text(encoding="utf-8")
        self.assertEqual(feed.count("<entry>"), 15)

    def test_32_canonical_and_noindex_unchanged(self) -> None:
        dist = self.dists["off"]
        pages = self._all_html(dist)
        canon = 0
        noindex = []
        for rel, text in pages.items():
            m = re.search(r'<link rel="canonical" href="([^"]+)"', text)
            if m:
                canon += 1
            if re.search(r'<meta name="robots" content="[^"]*noindex', text):
                noindex.append(rel)
        self.assertEqual(canon, 382, "every built page, including 404.html, keeps one canonical")
        self.assertEqual(sorted(noindex), ["404.html", "thanks/index.html"])
        indexable = [rel for rel in pages if rel not in ("404.html", "thanks/index.html")]
        self.assertEqual(len(indexable), 380)

    def test_33_home_title_description_unique(self) -> None:
        dist = self.dists["off"]
        titles: dict[str, str] = {}
        descs: dict[str, str] = {}
        for path in dist.rglob("*.html"):
            rel = str(path.relative_to(dist)).replace("\\", "/")
            text = path.read_text(encoding="utf-8", errors="replace")
            t = re.search(r"<title>(.*?)</title>", text)
            d = re.search(r'<meta name="description" content="([^"]*)"', text)
            if t:
                self.assertNotIn(t.group(1), titles, f"duplicate title with {titles.get(t.group(1))}")
                titles[t.group(1)] = rel
            if d:
                self.assertNotIn(d.group(1), descs, f"duplicate description with {descs.get(d.group(1))}")
                descs[d.group(1)] = rel
        self.assertIn("index.html", titles.values())

    def test_34_rendered_home_has_no_cjk_or_forbidden_words(self) -> None:
        cjk = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
        forbidden = re.compile(r"\b(coverage|gap|gaps|scraping|internal|manifest|verbatim|unverified)\b", re.IGNORECASE)
        for name, text in self.html.items():
            visible = strip_tags(text[text.index("<body") :])
            self.assertIsNone(cjk.search(visible), name)
            self.assertIsNone(forbidden.search(visible), f"{name}: {forbidden.search(visible).group(0) if forbidden.search(visible) else ''}")

    def test_35_existing_404_and_pages_still_built(self) -> None:
        dist = self.dists["off"]
        for rel in ("404.html", "pricing/index.html", "terms/index.html", "method/index.html", "dataset/index.html", "brandpack/index.html", "llms.txt", "assets/checker.js", "assets/site.css", "assets/data/checker.json"):
            self.assertTrue((dist / rel).exists(), rel)
        home = self.html["off"]
        self.assertIn("Skip to content", home)
        self.assertIn('id="main-content"', home)


if __name__ == "__main__":
    unittest.main(verbosity=2)
