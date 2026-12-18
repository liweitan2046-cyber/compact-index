#!/usr/bin/env python3
"""M1.3 homepage refinement tests (P0-01 live jobs consistency, P1-01..P1-05).

Pure Python standard library + Node harnesses. Builds the site into temporary
directories with the documented environment overrides and checks:

* P0-01 / J01-J10: live mode static HTML has no job data, reads the same-origin
  M5.1.1 public API at runtime, shared validity core, off mode zero job requests,
  sample vs live semantic distinction, API whitelist, read-time close/expiry and
  rollback safety.
* P1-01..P1-05 / F01-F06: first-screen copy de-duplication, checker initial
  state, hidden result container, profession-aware hint, directory bar data
  model and shared grid, responsive/visual CSS contract.
* SEO protection: title/description, H1, sitemap, canonical and FAQ parity.

Run after ``python site/build.py``:

    python -B -X utf8 -m unittest tools.test_m13 -v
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
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.jobs import config as jobs_config, models, publish, public_api, store as store_mod  # noqa: E402
from tools.jobs.tests.helpers import T0, iso_after, make_record, make_store  # noqa: E402
from tools.test_m1_homepage import NOW, build_site, job, section, strip_tags, write_bundle  # noqa: E402

SITE_URL = "https://compactindex.com"
STATIC = ROOT / "site" / "static"


def css_text() -> str:
    return (STATIC / "site.css").read_text(encoding="utf-8")


def form_of(text: str) -> str:
    start = text.index('<form class="checker-form"')
    end = text.index("</form>", start)
    return text[start:end]


class M13Base(unittest.TestCase):
    tmp: Path
    dists: dict[str, Path]
    html: dict[str, str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="m13-homepage-"))
        cls.dists = {}
        off = cls.tmp / "off"
        build_site(off, mode="off")
        cls.dists["off"] = off
        sample = cls.tmp / "sample"
        build_site(sample, mode="sample")
        cls.dists["sample"] = sample
        live_data = cls.tmp / "live-data"
        write_bundle(live_data, [job(employer_id="zeta", employer_name="Zeta Care", source_job_id="Z-1", title="Zeta Triage RN")])
        live = cls.tmp / "live"
        build_site(live, mode="live", data_dir=live_data, now=NOW)
        cls.dists["live"] = live
        cls.live_data = live_data
        cls.html = {name: (path / "index.html").read_text(encoding="utf-8") for name, path in cls.dists.items()}

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)


class HomepageCopyTests(M13Base):
    def first_screen_text(self) -> str:
        text = self.html["off"]
        body = text[text.index('<div class="topline">') : text.index('id="professions"')]
        return strip_tags(body)

    def test_01_h1_and_subtitle_contract(self) -> None:
        for name in ("off", "sample", "live"):
            text = self.html[name]
            self.assertEqual(len(re.findall(r"<h1\b", text)), 1, name)
            self.assertIn('<h1 id="home-title">Check your path to practice in another state.</h1>', text)
        lede = re.search(r'<p class="home-lede">(.*?)</p>', self.html["off"], re.S)
        self.assertIsNotNone(lede)
        lede_text = strip_tags(lede.group(1))
        self.assertLessEqual(len(lede_text.split()), 20, lede_text)
        self.assertIn("six health-profession compacts", lede_text)
        self.assertIn("50 states and DC", lede_text)
        css = css_text()
        self.assertRegex(css, r"\.page-home main h1 \{[^}]*text-wrap: balance")

    def test_02_first_screen_copy_deduplicated(self) -> None:
        visible = self.first_screen_text().lower()
        self.assertEqual(visible.count("independent"), 1, "independence statement should appear once above the fold")
        self.assertEqual(visible.count("six health-profession compacts"), 1)
        self.assertEqual(visible.count("50 states and dc"), 1)
        self.assertEqual(visible.count("official-source"), 1)
        self.assertEqual(visible.count("official status"), 0)
        self.assertNotIn("independent licensure reference", visible)
        self.assertNotIn("quick examples", visible)
        self.assertNotIn("ready", visible)
        self.assertNotIn("your pathway will appear here", visible)
        # compliance lines are still present
        self.assertIn("Not affiliated with any commission", self.first_screen_text())
        self.assertIn("Confirm your requirements with the relevant board before you practice.", self.first_screen_text())
        self.assertIn("Licensure data verified", self.first_screen_text())
        text = self.html["off"]
        self.assertNotIn("home-kicker", text)
        self.assertNotIn("Official status for six health-profession compacts", text)
        self.assertNotIn("Official status only", text)

    def test_03_checker_form_get_contract_and_initial_state(self) -> None:
        form = form_of(self.html["off"])
        self.assertRegex(form, r'<form class="checker-form" data-checker action="/tools/checker/" method="get">')
        for name in ("compact", "home", "target"):
            self.assertIn(f'name="{name}"', form)
        self.assertIn("Profession &amp; compact", form)
        self.assertIn("State where you hold a license", form)
        self.assertIn("Target state", form)
        self.assertIn("Check pathway", form)
        self.assertIn('type="submit"', form)
        # F02: compact initial state; no large empty result box visible before a query
        self.assertIn('data-checker-result data-result-type="idle" aria-live="polite" hidden', form)
        self.assertIn("Choose a profession, your license state, and a target state to see the pathway.", form)
        self.assertNotIn("Your pathway will appear here", form)
        self.assertNotIn(">Ready<", form)
        # F05: no login, email or payment required for the core query
        self.assertNotRegex(form, r'type="(password|email)"')
        self.assertIn("Free to use. No account or email.", form)
        # auxiliary paths remain on the page (directory/explore sections)
        text = self.html["off"]
        self.assertIn('href="/compacts/"', text)
        self.assertIn('href="/states/"', text)

    def test_04_home_hint_row_outside_field_row_for_alignment(self) -> None:
        form = form_of(self.html["off"])
        self.assertIn('  </div>\n  <p class="field-hint field-hint-row" id="home-home-hint" data-checker-home-hint>', form,
                      "home hint must sit on its own row so both state selects keep identical top/bottom edges")
        self.assertLess(form.index('data-checker-target'), form.index('data-checker-home-hint'))
        css = css_text()
        self.assertIn(".field-row { align-items: start;", css)
        self.assertRegex(css, r"\.field select \{[^}]*min-height: 46px")
        self.assertRegex(css, r"\.field select \{[^}]*height: auto")

    def test_05_profession_aware_hint_in_checker_js(self) -> None:
        js = (self.dists["off"] / "assets" / "checker.js").read_text(encoding="utf-8")
        self.assertIn("HOME_HINTS", js)
        for token in (
            "For the NLC, this is your primary residence state.",
            "For PSYPACT, this is the state where you hold your home-state license.",
            "For the Counseling Compact, this is the state that issued your license.",
            "For the Social Work Compact, this is the state that issued your license.",
            "For the PT Compact, this is the state that issued your license.",
            "For the IMLC, this is your State of Principal License (SPL).",
        ):
            self.assertIn(token, js, token)
        self.assertIn("syncHomeHint", js)
        self.assertIn('if (sel === compactSel) syncHomeHint();', js)
        self.assertIn("container.hidden = false;", js)
        self.assertIn("resultBox.hidden = true;", js)

    def test_06_presets_and_visual_labels(self) -> None:
        form = form_of(self.html["off"])
        presets = re.findall(r'data-preset="([^"]+)"', form)
        self.assertEqual(presets, ["tx-ca-nursing", "tx-fl-nursing", "ny-fl-psypact", "tx-co-counseling", "ca-tx-medicine", "oh-fl-social-work"])
        self.assertIn("<summary>More examples</summary>", form)
        self.assertIn("Try an example", form)
        self.assertNotIn("Quick examples", form)
        css = css_text()
        self.assertRegex(css, r"\.home-eyebrow \{[^}]*text-transform: none")
        self.assertRegex(css, r"\.preset-label \{[^}]*text-transform: none")
        self.assertNotIn("text-transform: uppercase; color: var(--m1-accent)", css)

    def test_07_directory_rows_share_grid_and_true_proportions(self) -> None:
        block = section(self.html["off"], 'id="professions"')
        rows = re.findall(r'<a class="dir-row" href="/compacts/([a-z-]+)/">(.*?)</a>', block, re.S)
        self.assertEqual(len(rows), 6)
        self.assertEqual([slug for slug, _ in rows], ["nlc", "psypact", "counseling", "social-work", "pt", "imlc"])
        for slug, row in rows:
            self.assertEqual(len(re.findall(r'<span class="dir-(?:abbr|main|stats|action)', row)), 4, slug)
            self.assertIn("Open profile", row)
            self.assertNotIn("View NLC", row)
            self.assertIn("Official total", row)
            counts = [int(x) for x in re.findall(r"<b>(\d+)</b>", row)]
            self.assertEqual(len(counts), 4, f"{slug}: active/implementing/pending/not_member counts")
            self.assertEqual(sum(counts), 51, f"{slug}: 51-jurisdiction comparison base")
            flexes = [int(x) for x in re.findall(r'style="flex:(\d+) 1 0"', row)]
            expected_flex = [c for c in counts if c > 0]
            self.assertEqual(flexes, expected_flex, f"{slug}: segment widths must equal real counts, zero values omitted")
            self.assertEqual(len(flexes), len(re.findall(r'<span class="seg-(?:active|implementing|pending_legislation|not_member)"', row)))
            self.assertNotIn("width:", row, "segments must flex by count, not fixed percentages")
        # official totals (territories included) stay separate from the 51-jurisdiction bar
        self.assertIn("Official total", block)
        self.assertIn("Counts cover the 50 states and DC. Official totals may also include territories", block)
        css = css_text()
        self.assertIn(".dir-row { display: grid; grid-template-columns: 104px minmax(0, 1.15fr) minmax(0, 1.25fr) 124px;", css)
        self.assertIn(".dir-stats .stacked-bar { display: flex; width: 100%;", css)
        self.assertIn(".dir-action { font-size: 13px; font-weight: 700; color: var(--m1-accent-dark); white-space: nowrap; text-align: right; justify-self: end; }", css)

    def test_08_responsive_mobile_contract(self) -> None:
        css = css_text()
        self.assertIn('grid-template-areas: "copy" "checker" "meta";', css)
        self.assertIn('grid-template-areas: "copy checker" "meta checker";', css)
        mobile = css[css.index("@media (max-width: 600px)") :]
        self.assertIn(".home-hero { padding: 16px 0 28px; }", mobile)
        self.assertRegex(mobile, r"\.field select \{ min-height: 46px;")
        self.assertRegex(mobile, r"\.form-actions \.btn \{ width: 100%; min-height: 48px; \}")
        self.assertRegex(mobile, r"\.preset-btn \{ min-height: 44px;")
        self.assertNotRegex(mobile, r"\.field select \{[^}]*height: 40px")
        self.assertNotIn("position: fixed", css)
        self.assertNotIn("position:fixed", css)
        # desktop alignment + bar grid columns remain defined for 1024/900/600/390
        for width in ("1024px", "900px", "600px", "390px"):
            self.assertIn(f"@media (max-width: {width})", css)

    def test_09_seo_protection(self) -> None:
        text = self.html["off"]
        self.assertIn("<title>U.S. Licensure Compact Checker — Compare Six Health Profession Compacts | Compact Index</title>", text)
        desc = re.search(r'<meta name="description" content="([^"]+)"', text)
        self.assertIsNotNone(desc)
        self.assertEqual(desc.group(1), "Check whether six U.S. health-profession licensure compacts connect your license state and target state. Official-source status, exact quotes and next steps.")
        self.assertIn(f'<link rel="canonical" href="{SITE_URL}/">', text)
        self.assertEqual(text.count('rel="canonical"'), 1)
        self.assertNotIn("JobPosting", text)
        self.assertNotIn("job-posting", text)
        dist = self.dists["off"]
        sitemap = (dist / "sitemap.xml").read_text(encoding="utf-8")
        locs = re.findall(r"<loc>(.*?)</loc>", sitemap)
        self.assertEqual(len(locs), 374)
        self.assertFalse(any("/jobs" in loc for loc in locs))
        home_entry = re.search(r"<url>\s*<loc>https://compactindex\.com/</loc>\s*<lastmod>(.*?)</lastmod>", sitemap)
        self.assertEqual(home_entry.group(1), "2026-12-18")
        # FAQPage JSON-LD count matches visible FAQ count (5 off, 6 with jobs)
        for name, expected in (("off", 5), ("sample", 6), ("live", 6)):
            page = self.html[name]
            visible = len(re.findall(r'<details class="faq-item">', page))
            self.assertEqual(visible, expected, name)
            m = re.search(r'"@type":"FAQPage".*?"mainEntity":\[(.*?)\]\s*\}', page, re.S)
            self.assertIsNotNone(m, name)
            self.assertEqual(m.group(1).count('"@type":"Question"'), expected, name)

    def test_10_off_mode_has_zero_jobs_requests_or_assets(self) -> None:
        text = self.html["off"]
        self.assertNotIn("rn-examples", text)
        self.assertNotIn("data-jobs-mode", text)
        self.assertNotIn("/api/jobs", text)
        self.assertNotIn("home-jobs.js", text)
        self.assertNotIn("jobs-validity.js", text)
        self.assertNotIn("jobs-live", text)
        self.assertNotIn("remote RN job", text.lower())
        self.assertNotIn("job-row", text)

    def test_11_sample_and_live_are_semantically_distinct(self) -> None:
        sample = section(self.html["sample"], 'id="rn-examples"')
        live = section(self.html["live"], 'id="rn-examples"')
        self.assertIn('data-jobs-mode="sample"', sample)
        self.assertIn('class="job-tag is-sample"', sample)
        self.assertIn("Research example", sample)
        self.assertIn("Dated research examples", sample)
        self.assertIn("may have closed", sample)
        self.assertEqual(len(re.findall(r'<article class="job-row"', sample)), 3)
        self.assertNotIn("data-jobs-live", sample)
        self.assertIn('data-jobs-mode="live"', live)
        self.assertNotIn("is-sample", live)
        self.assertNotIn("Research example", live)
        self.assertEqual(len(re.findall(r'<article class="job-row"', live)), 0)
        self.assertIn("data-jobs-live", live)
        self.assertIn("Live job summaries need JavaScript.", live)
        self.assertIn("Live listings load in your browser.", live)
        self.assertIn("Verified remote RN summaries", live)
        self.assertNotIn("Zeta Triage RN", self.html["live"])
        # sample/live nav + footer labels stay distinct
        self.assertIn("RN Job Examples", self.html["sample"])
        self.assertIn("Remote RN Jobs", self.html["live"])
        self.assertNotIn("Remote RN Jobs", self.html["sample"])


class M13ApiTests(unittest.TestCase):
    """J02-J06, J09, J10 against the M5.1.1 read-time public API."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name)
        self.data_root = self.root / "data"
        self.store_path = self.data_root / "store" / "jobs.json"
        self.pub_dir = self.data_root / "published"
        (self.data_root / "store").mkdir(parents=True)
        self.pub_dir.mkdir(parents=True)
        self.cfg = jobs_config.load_config()
        self.now = models.parse_utc(T0)
        self.rec = make_record(jid="1676761", lv=T0)
        self.rec2 = make_record(jid="1676762", lv=T0, employer_id="magellan", employer_name="Magellan",
                                canonical_url="https://jobs.magellanhealth.com/job/1676762/",
                                apply_url="https://jobs.magellanhealth.com/job/1676762/apply",
                                allowed_hosts={"official": ["jobs.magellanhealth.com"],
                                               "apply": ["jobs.magellanhealth.com"]})
        self.store = make_store(self.rec, self.rec2)
        store_mod.save_store(self.store, str(self.store_path))
        res = publish.publish(self.store, now=self.now, out_dir=str(self.pub_dir), cfg=self.cfg,
                              generated_at=models.iso(self.now), store_path=str(self.store_path))
        self.assertTrue(res["ok"], res)

    def api(self, now=None, mode=None):
        return public_api.public_response(str(self.pub_dir), now=now or self.now, cfg=self.cfg,
                                          mode=mode, store_path=str(self.store_path))

    def test_j02_api_returns_valid_jobs_with_whitelist(self) -> None:
        code, headers, payload = self.api()
        self.assertEqual(code, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["total"], 2)
        self.assertEqual(payload["employer_count"], 2)
        self.assertIn("must-revalidate", headers["Cache-Control"])
        allowed = set(self.cfg["public_fields"])
        for j in payload["jobs"]:
            self.assertEqual(set(j.keys()), allowed)
            for field in ("title", "employer_name", "source_job_id", "apply_url", "canonical_url", "valid_until", "last_verified_at", "remote_type"):
                self.assertTrue(j.get(field), field)

    def test_j03_close_in_store_removes_job_on_next_read(self) -> None:
        rec = self.store["records"][models.job_key("centene", "1676761")]
        rec["status"] = "closed"
        store_mod.save_store(self.store, str(self.store_path))
        code, _h, payload = self.api()
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 1)
        self.assertEqual([j["source_job_id"] for j in payload["jobs"]], ["1676762"])

    def test_j03_pending_or_rejected_downgrade_removes_job(self) -> None:
        for status in ("pending", "rejected", "archived", "expired"):
            self.store["records"][models.job_key("centene", "1676761")]["status"] = status
            store_mod.save_store(self.store, str(self.store_path))
            _code, _h, payload = self.api()
            self.assertEqual(payload["total"], 1, status)
            self.assertEqual(payload["jobs"][0]["source_job_id"], "1676762", status)

    def test_j04_deadline_and_ttl_expiry_at_read_time(self) -> None:
        # 48h TTL boundary
        _c, _h, p48 = self.api(now=models.parse_utc(iso_after(T0, hours=48)))
        self.assertEqual(p48["total"], 0)
        self.assertEqual(p48["status"], "empty")
        # 1 second before TTL still valid
        _c, _h, p47 = self.api(now=models.parse_utc(iso_after(T0, hours=48, seconds=-1)))
        self.assertEqual(p47["total"], 2)

    def test_j05_rollback_cannot_revive_closed_job(self) -> None:
        # second publish so previous.json holds the 2-job snapshot
        res = publish.publish(self.store, now=self.now, out_dir=str(self.pub_dir), cfg=self.cfg,
                              generated_at=models.iso(self.now), store_path=str(self.store_path))
        self.assertTrue(res["ok"], res)
        self.store["records"][models.job_key("centene", "1676761")]["status"] = "closed"
        store_mod.save_store(self.store, str(self.store_path))
        res2 = publish.publish(self.store, now=self.now, out_dir=str(self.pub_dir), cfg=self.cfg,
                               generated_at=models.iso(self.now), store_path=str(self.store_path))
        self.assertTrue(res2["ok"], res2)
        self.assertEqual(res2["payload"]["total"], 1)
        rb = publish.rollback(out_dir=str(self.pub_dir), cfg=self.cfg, now=self.now, store_path=str(self.store_path))
        self.assertTrue(rb["ok"], rb)
        self.assertEqual(rb["payload"]["total"], 1)
        self.assertEqual([j["source_job_id"] for j in rb["payload"]["jobs"]], ["1676762"])
        self.assertEqual(rb["entry"]["restored_total"], 1)
        self.assertTrue(rb["entry"]["live_store_checked"])
        self.assertGreaterEqual(rb["entry"]["target_total"], 2)
        code, _h, payload = self.api()
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 1)
        self.assertEqual([j["source_job_id"] for j in payload["jobs"]], ["1676762"])

    def test_j06_api_error_fail_safe_and_static_fallback(self) -> None:
        code, headers, payload = self.api(mode="error")
        self.assertEqual(code, 503)
        self.assertEqual(payload["status"], "unavailable")
        self.assertEqual(payload["jobs"], [])
        self.assertEqual(headers["Cache-Control"], "no-store")
        # corrupt store => unavailable, never stale snapshot
        self.store_path.write_text("{broken", encoding="utf-8")
        code2, headers2, payload2 = self.api()
        self.assertEqual(code2, 503)
        self.assertEqual(payload2["jobs"], [])
        self.assertEqual(headers2["Cache-Control"], "no-store")

    def test_j09_no_internal_audit_or_evidence_fields(self) -> None:
        _c, _h, payload = self.api()
        raw = json.dumps(payload, ensure_ascii=False)
        for bad in ("review_reason", "evidence_path", "verification_errors", "change_history",
                    "pending_reason", "synthetic verified fixture", "research/rn-supply",
                    "operator", "allowed_hosts", "content_hash", "sources", "notes"):
            self.assertNotIn(bad, raw)
        allowed = set(self.cfg["public_fields"])
        self.assertFalse(set(self.cfg["forbidden_public_keys"]) & allowed)

    def test_j10_production_default_stays_off(self) -> None:
        site = json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))
        self.assertEqual(site["jobs"]["mode"], "off")
        saved = os.environ.pop("COMPACT_JOBS_MODE", None)
        try:
            sys.path.insert(0, str(ROOT / "site"))
            try:
                import build as site_build  # type: ignore
            finally:
                sys.path.pop(0)
            self.assertEqual(site_build.jobs_mode(), "off")
            home = site_build.page_home()
            self.assertNotIn("rn-examples", home)
            self.assertNotIn("/api/jobs", home)
        finally:
            if saved is not None:
                os.environ["COMPACT_JOBS_MODE"] = saved


class M13ServerTests(M13Base):
    def test_same_origin_server_serves_site_and_read_time_api(self) -> None:
        from tools import serve_m13

        data_root = self.tmp / "serve-data"
        (data_root / "store").mkdir(parents=True)
        pub = data_root / "published"
        pub.mkdir(parents=True)
        cfg = jobs_config.load_config()
        now = models.parse_utc(T0)
        rec = make_record(jid="1676761", lv=T0)
        store = make_store(rec)
        store_path = data_root / "store" / "jobs.json"
        store_mod.save_store(store, str(store_path))
        res = publish.publish(store, now=now, out_dir=str(pub), cfg=cfg, generated_at=models.iso(now), store_path=str(store_path))
        self.assertTrue(res["ok"], res)
        srv, _thread, base = serve_m13.start_server(self.dists["live"], data_dir=str(data_root), fixed_now=now)
        try:
            with urllib.request.urlopen(base + "/") as r:
                page = r.read().decode("utf-8")
                self.assertEqual(r.status, 200)
                self.assertIn("data-jobs-live", page)
                self.assertNotIn("job-row", page)
            with urllib.request.urlopen(base + "/api/jobs/remote-rn") as r:
                payload = json.loads(r.read().decode("utf-8"))
                self.assertEqual(r.status, 200)
                self.assertEqual(payload["total"], 1)
                self.assertIn("must-revalidate", r.headers.get("Cache-Control", ""))
            with urllib.request.urlopen(base + "/assets/home-jobs.js") as r:
                self.assertEqual(r.status, 200)
                self.assertIn("CompactJobsValidity", r.read().decode("utf-8"))
            # close the job in the live store -> next API read removes it, no rebuild
            store["records"][models.job_key("centene", "1676761")]["status"] = "closed"
            store_mod.save_store(store, str(store_path))
            with urllib.request.urlopen(base + "/api/jobs/remote-rn") as r:
                closed = json.loads(r.read().decode("utf-8"))
            self.assertEqual(closed["total"], 0)
            self.assertEqual(closed["status"], "empty")
            # error state
            try:
                urllib.request.urlopen(base + "/api/jobs/remote-rn?state=error")
                self.fail("expected 503")
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code, 503)
                self.assertEqual(json.loads(e.read().decode("utf-8"))["status"], "unavailable")
        finally:
            srv.shutdown()
            srv.server_close()


class M13JsHarnessTests(unittest.TestCase):
    def _run_node(self, script: str, timeout: int = 120) -> dict:
        proc = subprocess.run(["node", str(ROOT / script)], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=timeout)
        self.assertEqual(proc.returncode, 0, msg=(proc.stdout + proc.stderr)[-3000:])
        data = json.loads(proc.stdout)
        self.assertTrue(data.get("all_passed"), msg=proc.stdout[-3000:])
        return data

    def test_home_live_jobs_harness(self) -> None:
        data = self._run_node("tools/test_m13_home_js.js")
        self.assertGreaterEqual(data["total"], 18)

    def test_shared_jobs_harness_still_passes(self) -> None:
        data = self._run_node("tools/jobs/tests/js_harness.js")
        self.assertGreaterEqual(data["total"], 17)


if __name__ == "__main__":
    unittest.main(verbosity=2)
