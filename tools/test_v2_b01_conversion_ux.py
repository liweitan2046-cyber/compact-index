#!/usr/bin/env python3
"""V2-B01 regression tests: in-site conversion and experience refinements.

Covers:
  B01-1  /pricing/ 25-route table generated from endorsements data, purchase-action
         links before the checkout button, 306/26/25 record-count explanation.
  B01-2  Home hero grid reorder (RN entry between copy and checker on mobile),
         compact mobile RN entry styles, pure-text Findly footer assertions.
  B01-3  Checker NLC primary-state label, clarification control and result note
         (exercised against the shipped checker.js in a Node vm sandbox).
  B01-4  /jobs/remote-rn/ quick filters markup, UTC minute dates, <=3 role compare
         helpers and stored-view round trip, terms disclosure.

All checks use source data and site.build functions directly; no runtime snapshot
is required.
"""

from __future__ import annotations

import html
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_PATH = ROOT / "site" / "build.py"
CHECKER_JS = ROOT / "site" / "static" / "checker.js"
JOBS_JS = ROOT / "site" / "static" / "jobs" / "remote-rn.js"
CSS_PATH = ROOT / "site" / "static" / "site.css"
HOME_TEST = ROOT / "tools" / "test_m1_homepage.py"
PUBLIC_PLAYBOOK_URL = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"


def load_build():
    spec = importlib.util.spec_from_file_location("compact_build_b01", BUILD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def strip_tags(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", value)).strip()


class V2B01ConversionUxTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_env = {
            k: os.environ.get(k)
            for k in ("COMPACT_CHECKOUT_PLAYBOOK_URL", "COMPACT_JOBS_MODE")
        }
        if not os.environ.get("COMPACT_CHECKOUT_PLAYBOOK_URL"):
            os.environ["COMPACT_CHECKOUT_PLAYBOOK_URL"] = PUBLIC_PLAYBOOK_URL
        os.environ["COMPACT_JOBS_MODE"] = "off"
        cls.build = load_build()
        cls.css = CSS_PATH.read_text(encoding="utf-8")
        cls.checker_js = CHECKER_JS.read_text(encoding="utf-8")
        cls.jobs_js = JOBS_JS.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        for k, v in cls._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def with_mode(self, mode: str):
        os.environ["COMPACT_JOBS_MODE"] = mode

    def node_json(self, script: str) -> dict:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "check.js"
            path.write_text(script, encoding="utf-8")
            res = subprocess.run(
                ["node", str(path)], cwd=str(ROOT),
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(res.returncode, 0, res.stderr[-3000:])
            out = res.stdout.strip().splitlines()[-1]
            return json.loads(out)

    # ------------------------------------------------------------------ B01-1
    def test_b01_1_included_routes_table_matches_source_data(self):
        self.with_mode("off")
        page = self.build.page_pricing()
        self.assertIn('id="included-routes"', page)
        start = page.index('id="included-routes"')
        end = page.index("</section>", start)
        section = page[start:end]

        self.assertIn('class="table-scroll"', section)
        self.assertNotIn("<form", section.lower())
        head = re.search(r"<thead>(.*?)</thead>", section, re.S)
        self.assertIsNotNone(head)
        headers = [strip_tags(h) for h in re.findall(r"<th>(.*?)</th>", head.group(1), re.S)]
        self.assertEqual(
            headers,
            ["State", "Compact / Profession", "Route Type", "State Board", "Documented Fee", "Verified Date"],
        )

        body = re.search(r"<tbody>(.*?)</tbody>", section, re.S)
        self.assertIsNotNone(body)
        rows = re.findall(
            r'<tr data-route-state="([A-Z]{2})" data-route-kind="([a-z_]+)">(.*?)</tr>',
            body.group(1), re.S,
        )
        self.assertEqual(len(rows), 25, "must render exactly 25 verified state licensing routes")
        self.assertEqual(
            [s for s, _, _ in rows],
            ["CA"] * 6 + ["NY"] * 6 + ["FL"] * 3 + ["IL"] * 4 + ["MA"] * 6,
            "rows must be sorted CA -> NY -> FL -> IL -> MA",
        )
        kinds = [k for _, k, _ in rows]
        self.assertEqual(kinds.count("endorsement"), 14)
        self.assertEqual(kinds.count("single_state_application"), 11)
        self.assertNotIn("independent_application_no_endorsement", kinds)

        # Every row must come from ENDORSEMENTS in the same order with exact cells.
        order = {c: i for i, c in enumerate(("CA", "NY", "FL", "IL", "MA"))}
        expected = sorted(
            [
                e for e in self.build.ENDORSEMENTS
                if e["state_code"] in order
                and self.build.route_kind(e) != "independent_application_no_endorsement"
            ],
            key=lambda e: (order[e["state_code"]], e["compact_slug"]),
        )
        self.assertEqual(len(expected), 25)
        labels = {"endorsement": "Endorsement route", "single_state_application": "State license application"}
        for e, (state, kind, row_html) in zip(expected, rows):
            cells = [strip_tags(c) for c in re.findall(r"<td>(.*?)</td>", row_html, re.S)]
            self.assertEqual(len(cells), 6, f"row must have 6 cells: {row_html[:120]}")
            compact = self.build.COMPACT_BY_SLUG[e["compact_slug"]]
            self.assertEqual(cells[0], f"{e['state_name']} ({e['state_code']})")
            self.assertEqual(cells[1], f"{compact['short_name']} · {compact['profession']}")
            self.assertEqual(cells[2], labels[kind])
            self.assertEqual(cells[3], e["board_name"])
            self.assertIn(f'href="/compacts/{e["compact_slug"]}/{e["state_slug"]}/"', row_html)
            self.assertEqual(cells[4], self.build.fmt_fee(e.get("application_fee_usd")))
            self.assertEqual(cells[5], self.build.fmt_date(self.build._endorsement_checked(e)))
        # two routes have no published application fee -> shown as Not published
        self.assertEqual(sum(1 for _, _, r in rows if ">Not published<" in r), 2)

        # Three record counts must be explained without overstating endorsement routes.
        text = strip_tags(section)
        for token in (
            "306 state-compact records",
            "six-compacts-state-matrix.csv",
            "26 state board records",
            "Texas Counseling",
            "no endorsement route",
            "25 verified state licensing routes",
            "14 endorsement routes",
            "11 state license application routes",
            "not 25 separately written state-by-state application guides",
        ):
            self.assertIn(token, text, f"included-routes section missing token: {token}")
        pricing_text = html.unescape(page)
        for banned in (
            "25 verified endorsement routes",
            "25 endorsement routes",
            "verified endorsement routes",
            "Endorsement route or State license application",
        ):
            self.assertNotIn(banned, pricing_text, f"overstated route wording present: {banned}")
        self.assertEqual(pricing_text.count("Checkout and billing:"), 1)
        self.assertEqual(pricing_text.count("Billing:"), 1)

    def test_b01_1_purchase_links_precede_action_and_creem_link_intact(self):
        self.with_mode("off")
        page = self.build.page_pricing()
        action_start = page.index('<div class="price-action">\n          <p class="price-action-links">')
        action = page[action_start:page.index("</article>", action_start)]
        links_pos = action.index('class="price-action-links"')
        for href in ('href="#included-routes"', 'href="#supported-scope"', 'href="#free-checklist-sample"'):
            self.assertIn(href, action)
            self.assertLess(action.index(href), action.index("creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"))
        self.assertLess(links_pos, action.index("creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"))
        self.assertIn(
            f'href="{PUBLIC_PLAYBOOK_URL}" target="_blank" rel="noopener">Get the Playbook — $39',
            action,
        )
        action_text = strip_tags(action)
        self.assertIn(
            "$39 one-time purchase. Board fees are separate. This guide does not determine eligibility or guarantee approval.",
            action_text,
        )
        self.assertEqual(action_text.count("Board fees are separate."), 1)
        self.assertEqual(action_text.count("14-day refund policy"), 1)
        self.assertNotIn("<form", page.lower())
        # Mobile styles for the new table exist.
        self.assertIn("table.data-table.included-routes-table", self.css)
        self.assertIn(".price-action-links", self.css)

    # ------------------------------------------------------------------ B01-2
    def test_b01_2_home_hero_rn_entry_position_and_styles(self):
        os.environ["COMPACT_JOBS_MODE"] = "off"
        off = self.build.page_home()
        self.assertNotIn("home-rn-entry", off)
        self.assertNotIn("home-hero-grid has-rn", off)

        os.environ["COMPACT_JOBS_MODE"] = "sample"
        sample = self.build.page_home()
        self.assertIn('class="wrap home-hero-grid has-rn"', sample)
        self.assertIn('href="/jobs/remote-rn/"', sample)
        self.assertIn("Compare example RN job requirements", sample)
        m = re.search(
            r'</div>\s*<div class="home-rn-entry">.*?</div>\s*<div class="checker-card home-checker">',
            sample, re.S,
        )
        self.assertIsNotNone(m, "RN entry must be a direct grid child between copy and checker")
        self.assertLess(sample.index('class="home-rn-entry"'), sample.index('class="checker-card home-checker"'))
        self.assertLess(sample.index('class="home-hero-copy"'), sample.index('class="home-rn-entry"'))

        os.environ["COMPACT_JOBS_MODE"] = "live"
        live = self.build.page_home()
        self.assertIn('class="wrap home-hero-grid has-rn"', live)
        self.assertIn("Explore remote RN jobs", live)
        self.assertIn('class="home-rn-link" href="/jobs/remote-rn/"', live)

        # Existing grid template assertions remain intact for test_m13.
        self.assertIn('grid-template-areas: "copy checker" "meta checker";', self.css)
        self.assertIn('grid-template-areas: "copy" "checker" "meta";', self.css)
        self.assertIn('.home-hero-grid.has-rn { grid-template-areas: "copy checker" "rn checker" "meta checker"; }', self.css)
        self.assertIn('.home-hero-grid.has-rn { grid-template-areas: "copy" "rn" "checker" "meta"; }', self.css)
        self.assertIn(".home-rn-entry p { display: none; }", self.css)
        self.assertIn(".home-rn-link { display: inline-flex; align-items: center; min-height: 44px;", self.css)
        self.assertIn(".home-hero { padding: 16px 0 28px; }", self.css)

        # test_m1_homepage footer assertions were synced to the YouTube channel link.
        home_test = HOME_TEST.read_text(encoding="utf-8")
        self.assertIn('https://www.youtube.com/@CompactIndex', home_test)
        self.assertIn('self.assertNotIn("findly-tools-badge", footer)', home_test)
        self.assertIn('self.assertNotIn("utm_source=compactindex", footer)', home_test)
        self.assertNotIn("utm_source=compactindex&(?:amp;)?utm_medium=badge", home_test)

    # ------------------------------------------------------------------ B01-3
    def test_b01_3_checker_form_controls_and_static_copy(self):
        os.environ["COMPACT_JOBS_MODE"] = "off"
        form = self.build.checker_form("home")
        self.assertRegex(form, r'<label for="home-home" data-checker-home-label>State where you hold a license</label>')
        self.assertIn("single-state RN license is not the same as an NLC multistate license", form)
        self.assertIn("Under the NLC, your primary state of residence determines eligibility", form)
        self.assertIn("For the NLC, this is your primary residence state.", form)

        self.assertRegex(form, r'<div class="field nlc-license-field" data-checker-nlc-license hidden>')
        self.assertIn("Do you hold an active NLC multistate license issued by your primary state of residence?", form)
        self.assertRegex(form, r'<select id="home-nlc-license" data-checker-nlc-license-select aria-describedby="home-nlc-license-hint">')
        self.assertNotRegex(
            form[form.index("data-checker-nlc-license-select"):form.index("data-checker-nlc-license-select") + 80],
            r'name=',
            "NLC clarification select must not be serialized into the URL",
        )
        for option in (
            '<option value="">Not sure / just checking compact rules</option>',
            '<option value="multistate">Yes &mdash; active NLC multistate license</option>',
            '<option value="single_state">No &mdash; single-state RN license only</option>',
        ):
            self.assertIn(option, form)

        checker_page = self.build.page_checker()
        steps_match = re.search(r'<ol class="checker-steps">(.*?)</ol>', checker_page, re.S)
        self.assertIsNotNone(steps_match)
        steps = re.findall(r"<li>(.*?)</li>", steps_match.group(1), re.S)
        self.assertEqual(len(steps), 4)
        steps_text = html.unescape(" ".join(steps))
        self.assertIn("Choose your home license state (the state issuing your active license or SPL).", steps_text)
        self.assertIn("For the NLC, choose your primary state of residence", steps_text)
        self.assertIn("a single-state RN license is not the same as an NLC multistate license", steps_text)

    def test_b01_3_checker_js_nlc_note_behaviour(self):
        self.assertIn("function buildResult(compact, home, target)", self.checker_js)
        self.assertNotIn("nlcLicense", self.checker_js[self.checker_js.index("function buildResult("):self.checker_js.index("function nlcLicenseNote(")])
        self.assertIn('data-checker-nlc-license-note', self.checker_js)
        self.assertIn('"Primary state of residence"', self.checker_js)
        self.assertIn('"State where you hold a license"', self.checker_js)
        self.assertIn(".result-nlc-license", self.css)
        self.assertIn(".field[hidden], .nlc-license-field[hidden] { display: none !important; }", self.css)

        script = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const src = fs.readFileSync(path.resolve(process.cwd(), "site/static/checker.js"), "utf8");
const hook = "\nglobalThis.__B01__ = { nlcLicenseNote: nlcLicenseNote, HOME_HINTS: HOME_HINTS, buildResult: buildResult };\n";
const idx = src.lastIndexOf("})();");
if (idx === -1) throw new Error("IIFE marker missing");
const inst = src.slice(0, idx) + hook + src.slice(idx);
const noop = function () {};
const sandbox = {
  console, URLSearchParams, Promise, setTimeout, clearTimeout,
  document: {
    readyState: "loading",
    addEventListener: noop,
    documentElement: { setAttribute: noop },
    querySelector: function () { return null; },
    querySelectorAll: function () { return []; }
  },
  window: { addEventListener: noop }
};
vm.createContext(sandbox);
vm.runInContext(inst, sandbox, { filename: "checker.js" });
const api = sandbox.__B01__;
const nlc = { slug: "nlc", short_name: "NLC", name: "Nurse Licensure Compact" };
const tx = { code: "TX", name: "Texas", status: "active" };
const fl = { code: "FL", name: "Florida", status: "active" };
const ca = { code: "CA", name: "California", status: "not_member" };
const nyi = { code: "NY", name: "New York", status: "implementing" };
const gap = { code: "GA", name: "Georgia", status: "pending_legislation" };
const out = {
  singleYes: api.nlcLicenseNote(nlc, tx, fl, { type: "yes" }, "single_state"),
  singleNo: api.nlcLicenseNote(nlc, tx, ca, { type: "no" }, "single_state"),
  singleHomeInactive: api.nlcLicenseNote(nlc, nyi, tx, { type: "not-yet" }, "single_state"),
  multiYes: api.nlcLicenseNote(nlc, tx, fl, { type: "yes" }, "multistate"),
  multiHomeNotMember: api.nlcLicenseNote(nlc, ca, tx, { type: "no" }, "multistate"),
  multiHomeImplementing: api.nlcLicenseNote(nlc, nyi, tx, { type: "not-yet" }, "multistate"),
  multiHomePending: api.nlcLicenseNote(nlc, gap, tx, { type: "not-yet" }, "multistate"),
  blank: api.nlcLicenseNote(nlc, tx, fl, { type: "yes" }, ""),
  otherCompact: api.nlcLicenseNote({ slug: "psypact", short_name: "PSYPACT", name: "PSYPACT" }, tx, fl, { type: "yes" }, "single_state"),
  hints: api.HOME_HINTS,
  baseYes: api.buildResult(nlc, tx, fl).type
};
console.log(JSON.stringify(out));
"""
        r = self.node_json(script)
        self.assertEqual(r["baseYes"], "yes")
        # single_state + both active (result yes)
        for token in (
            "A single-state RN license does not authorize multistate practice under the NLC.",
            "Your primary state of residence, Texas, is an active NLC state",
            "upgrade to an NLC multistate license",
            "apply to the Florida board of nursing for a single-state license by endorsement",
        ):
            self.assertIn(token, r["singleYes"])
        # single_state + non-NLC / implementing state present
        self.assertIn("authorizes practice only in the state that issued it", r["singleNo"])
        self.assertIn("official California requirements shown in the result above", r["singleNo"])
        self.assertIn("authorizes practice only in the state that issued it", r["singleHomeInactive"])
        self.assertIn("official Texas requirements", r["singleHomeInactive"])
        # multistate + both active
        for token in (
            "issued through your primary state of residence",
            "still active and unencumbered",
            "primary state of residence has not moved away from Texas",
        ):
            self.assertIn(token, r["multiYes"])
        # multistate + home not active (all three non-active statuses)
        for key in ("multiHomeNotMember", "multiHomeImplementing", "multiHomePending"):
            self.assertIn("depends on keeping your primary state of residence in an active NLC state", r[key])
            self.assertIn("non-active state", r[key])
            self.assertIn("check your license status with that state's board of nursing", r[key])
        self.assertIn("California is not a member", r["multiHomeNotMember"])
        self.assertIn("New York is enacted but not yet issuing", r["multiHomeImplementing"])
        self.assertIn("Georgia is pending legislation", r["multiHomePending"])
        # default option and other compacts produce no note
        self.assertEqual(r["blank"], "")
        self.assertEqual(r["otherCompact"], "")
        self.assertIn("single-state RN license is not the same as an NLC multistate license", r["hints"]["nlc"])
        self.assertIn("single-state RN license is not the same as an NLC multistate license", r["hints"][""])
        self.assertIn("For the NLC, this is your primary residence state.", r["hints"]["nlc"])
        self.assertIn("For the NLC, this is your primary residence state.", r["hints"][""])

    # ------------------------------------------------------------------ B01-4
    def test_b01_4_jobs_markup_quick_filters_compare_and_terms(self):
        for mode in ("sample", "live"):
            os.environ["COMPACT_JOBS_MODE"] = mode
            page = self.build.page_remote_rn()
            # f69e751: /jobs/remote-rn/ is indexable in sample/live and in the sitemap.
            self.assertNotIn('<meta name="robots"', page)
            self.assertIn('<link rel="canonical" href="https://compactindex.com/jobs/remote-rn/">', page)
            self.assertNotIn("FAQPage", page)
            self.assertIn('class="jobs-guide"', page)
            self.assertIn('class="jobs-scenario"', page)
            self.assertIn('class="jobs-faq-item"', page)
            self.assertEqual(page.count('class="jobs-scenario"'), 3)
            self.assertEqual(page.count('class="jobs-faq-item"'), 4)

            q_idx = page.index('data-jobs-quick-filters')
            self.assertGreater(q_idx, page.index('class="jobs-toolbar"'))
            self.assertLess(q_idx, page.index('data-jobs-list'))
            self.assertRegex(
                page,
                r'</div>\s*<div class="jobs-quick-filters" data-jobs-quick-filters role="group" aria-label="Quick filters"></div>\s*<form class="jobs-filters"',
            )
            for token in (
                'data-jobs-compare-bar hidden',
                'data-jobs-compare-status role="status" aria-live="polite" hidden',
                'id="jobs-compare-panel" data-jobs-compare-panel role="region" aria-label="Selected roles side by side" hidden',
            ):
                self.assertIn(token, page)
            self.assertLess(page.index("data-jobs-compare-bar"), page.index("data-jobs-list"))

        os.environ["COMPACT_JOBS_MODE"] = "live"
        terms = self.build.page_terms()
        self.assertIn("compact-rn-jobs-view", terms)
        self.assertIn("shortlisted comparison items", terms)
        self.assertIn("never written to the URL", terms)

        rn_js = self.jobs_js
        self.assertNotIn(".innerHTML", rn_js)
        for token in (
            "data-quick-filter",
            "data-quick-state",
            "data-job-compare",
            "data-compare-remove",
            "data-compare-clear",
            "data-compare-open",
            "data-jobs-quick-filters",
            "data-jobs-compare-bar",
            "data-jobs-compare-status",
            "Compare side by side",
            "Compare up to 3 roles. Remove one to add another.",
            "Clear compare",
        ):
            self.assertIn(token, rn_js)
        # CSS: mobile quick strip scrolls inside its own container only, compare table scrolls internally.
        self.assertIn(".jobs-quick-filters { display: flex;", self.css)
        self.assertIn(".jobs-compare-table { width: 100%; min-width: 620px;", self.css)
        self.assertIn(".jobs-compare-scroll { overflow-x: auto;", self.css)
        self.assertIn(".jobs-quick-filters { flex-wrap: nowrap; overflow-x: auto;", self.css)
        self.assertIn(".jobs-browser.is-empty-supply .jobs-quick-filters,", self.css)
        self.assertIn(".no-js .jobs-quick-filters,", self.css)
        self.assertIn(".rn-quick-btn[aria-pressed=\"true\"]", self.css)
        self.assertIn(".rn-job-compare[aria-pressed=\"true\"]", self.css)
        # Fix 6: hub quick-filter row omits duplicate role chips, uses the new
        # state label, and adds a mobile horizontal-scroll fade hint.
        self.assertIn("quickFilterSpec(options || {}).filter(function (sp) { return sp.group !== \"role\"; })", rn_js)
        self.assertNotIn("\"Live in state\"", rn_js)
        self.assertNotIn("Live in state:", rn_js)
        self.assertIn("State you live in", rn_js)
        self.assertIn("State you live in (matches employer residence wording only)", rn_js)
        self.assertIn("-webkit-mask-image: linear-gradient(to right, #000 calc(100% - 28px), transparent 100%)", self.css)
        self.assertIn("mask-image: linear-gradient(to right, #000 calc(100% - 28px), transparent 100%)", self.css)

    def test_b01_4_jobs_js_behaviour_dates_quick_compare_and_storage(self):
        script = r"""
const path = require("path");
const RN = require(path.resolve(process.cwd(), "site/static/jobs/remote-rn.js"));
function job(id, extra) {
  return Object.assign({
    employer_id: "acme", employer_name: "Acme Health", source_job_id: id,
    title: "Triage RN " + id, role_family: "telephone_triage", compact_rule: "accepted",
    compact_preferred: false, posted_at: "2026-12-18", last_verified_at: "2026-12-21T01:48:53Z",
    valid_until: "2026-12-22T01:48:53Z", salary_text: "USD 40/hr", work_timezone: "Central Time",
    shift_text: "Mon-Fri 9-5 CT", required_experience: "2+ years", weekend_rule: "explicitly_free",
    residence_rule: "required_in_state", residence_scope: "listed_states", residence_parse_status: "parsed",
    residence_allowed_codes: ["TX"], residence_excluded_codes: ["CA"]
  }, extra || {});
}
const jobs = [job("1"), job("2", { compact_preferred: true, role_family: "case_management" }), job("3", { compact_rule: "required" }), job("4", { role_family: "case_management" })];
const ids = jobs.map((j) => RN.domIdFor(j));
const now = 1790000000000;
const storedRaw = RN.buildStoredView("", 0, now, [], "", [ids[0], "bad id", ids[0], ids[1], ids[2], ids[3]]);
const stored = RN.sanitizeStoredView(storedRaw, "", now + 1000);
const legacyRaw = RN.buildStoredView("?license=accepted", 30, now, []);
const legacy = RN.sanitizeStoredView(legacyRaw, "?license=accepted", now + 1000);
let cmp = [];
for (const id of ids.slice(0, 3)) cmp = RN.toggleCompareId(cmp, id, jobs).compare;
const cap = RN.toggleCompareId(cmp, ids[3], jobs);
const stale = RN.cleanCompareIds([ids[0], ids[1], "rn-detail-acme-999"], [jobs[0], jobs[1]]);
const opts = RN.buildFilterOptions(jobs);
const quick = RN.quickFilterSpec(opts).map((s) => s.group + ":" + s.value);
const cfg = { nlcActiveStates: ["TX"], states: [{ code: "CA", name: "California" }, { code: "TX", name: "Texas" }] };
const qStates = RN.quickStateOptions([jobs[0]], cfg, cfg.states).map((s) => s.value);
const summary = RN.compareSummary(jobs[1], cfg);
const st = RN.defaultState(); st.q = "needle"; st.state = "TX"; st.license = ["accepted"];
const out = {
  keys: Object.keys(RN).sort(),
  stamp: RN.formatTimestampUtc("2026-12-21T01:48:53Z"),
  stampDay: RN.formatTimestampUtc("2026-12-18"),
  stampBad: RN.formatTimestampUtc("oops"),
  precision: [RN.formatDatePrecision("2026-12-21T01:48:53Z"), RN.formatDatePrecision("2026-12-18"), RN.formatDatePrecision("oops")],
  formatDay: RN.formatDay("2026-12-21T01:48:53Z"),
  storedCompare: stored.compare,
  legacyCompare: legacy.compare,
  capNotice: cap.notice,
  capFull: cap.full,
  capLength: cap.compare.length,
  stale: stale,
  quick: quick,
  qStates: qStates,
  summaryKeys: summary.map((r) => r.key),
  summaryLicense: summary.find((r) => r.key === "license"),
  summaryDates: summary.find((r) => r.key === "dates").value,
  summaryRes: summary.find((r) => r.key === "residency"),
  query: RN.toQuery(st)
};
console.log(JSON.stringify(out));
"""
        r = self.node_json(script)
        for name in (
            "formatTimestampUtc", "formatDatePrecision", "cleanCompareIds", "toggleCompareId",
            "buildStoredView", "sanitizeStoredView", "quickFilterSpec", "quickStateOptions", "compareSummary",
        ):
            self.assertIn(name, r["keys"])
        self.assertEqual(r["stamp"], "Dec 21, 2026 · 01:48 UTC")
        self.assertEqual(r["stampDay"], "Dec 18, 2026")
        self.assertEqual(r["stampBad"], "Not stated")
        self.assertEqual(r["precision"], ["minute", "day", "none"])
        self.assertEqual(r["formatDay"], "December 21, 2026")
        self.assertEqual(len(r["storedCompare"]), 3)
        self.assertEqual(r["storedCompare"][0], "rn-detail-acme--1")
        self.assertEqual(r["legacyCompare"], [])
        self.assertEqual(r["capLength"], 3)
        self.assertTrue(r["capFull"])
        self.assertEqual(r["capNotice"], "Compare up to 3 roles. Remove one to add another.")
        self.assertEqual(r["stale"], ["rn-detail-acme--1", "rn-detail-acme--2"])
        self.assertIn("license:accepted", r["quick"])
        self.assertIn("license:required", r["quick"])
        self.assertIn("weekend:no_weekends", r["quick"])
        self.assertIn("role:telephone_triage", r["quick"])
        self.assertIn("role:case_management", r["quick"])
        self.assertEqual(r["qStates"], ["TX"])
        self.assertEqual(
            r["summaryKeys"],
            ["employer", "role", "license", "residency", "schedule", "weekend", "experience", "pay", "dates"],
        )
        self.assertEqual(r["summaryLicense"]["value"], "Compact license accepted")
        self.assertEqual(r["summaryLicense"]["extra"], "Compact preferred (not required)")
        self.assertEqual(
            r["summaryDates"],
            "Posted Dec 18, 2026 · Last verified Dec 21, 2026 · 01:48 UTC",
        )
        self.assertNotIn("00:00", r["summaryDates"])
        self.assertIn("Allowed: TX", r["summaryRes"]["extra"])
        self.assertIn("Excluded: CA", r["summaryRes"]["extra"])
        self.assertEqual(r["query"], "?license=accepted&state=TX")
        self.assertNotIn("compare", r["query"])
        self.assertNotIn("needle", r["query"])

    def test_r3_ux_backlog_topline_hero_jobs_and_pricing_csv_preview(self):
        # 1) Topline wording + /method/ verification link
        header = self.build.site_header("home")
        self.assertIn("Compiled from official board sources", header)
        self.assertNotIn("Official-source licensure data", header)
        self.assertRegex(header, r'<a class="topline-link" href="/method/">Licensure data verified [^<]+</a>')
        self.assertIn(".topline-link {", self.css)

        # 2) Home hero RN link visual de-emphasis (quiet secondary link)
        self.assertIn("border-left: 1px solid var(--m1-line-strong);", self.css)
        self.assertIn(".home-rn-link { font-size: 13.5px; font-weight: 600; color: var(--m1-ink-2);", self.css)

        # 3) Jobs card footer simplified to View details + Compare + license micro-hint
        rn_js = JOBS_JS.read_text(encoding="utf-8")
        self.assertIn("var footActions = [btn, compareBtn];", rn_js)
        self.assertIn('text: "View details"', rn_js)
        self.assertIn('btn.textContent = "Hide details"', rn_js)
        self.assertIn("rn-license-hint", rn_js)
        self.assertIn("Compact accepted = multistate license is accepted as an option; Compact required = employer states an active compact license is required.", rn_js)

        # 4) /pricing/ directly readable 3-row CA RN CSV HTML preview table
        pricing = self.build.page_pricing()
        self.assertIn('class="table-panel playbook-csv-sample"', pricing)
        self.assertIn('class="data-table csv-preview-table"', pricing)
        m = re.search(r'<table class="data-table csv-preview-table">.*?<tbody>(.*?)</tbody>', pricing, re.S)
        self.assertIsNotNone(m)
        tbody = m.group(1)
        rows = re.findall(r"<tr>.*?</tr>", tbody, re.S)
        self.assertEqual(len(rows), 3)
        self.assertIn("<strong>CA</strong>", rows[0])
        self.assertIn("California Board of Registered Nursing", rows[0])
        self.assertIn("$350", rows[0])
        self.assertIn("<strong>NY</strong>", rows[1])
        self.assertIn("<strong>IL</strong>", rows[2])
        self.assertIn("Fill locally", tbody)
        # P3-09: excerpt of the 28-column worksheet with all five local fill columns.
        header_html = re.search(r'<table class="data-table csv-preview-table">\s*<thead>(.*?)</thead>', pricing, re.S).group(1)
        for col in ("Preparation status", "Application date", "Receipt number", "Outstanding materials", "Next review date"):
            self.assertIn(f"<th>{col}</th>", header_html)
        self.assertNotIn("outstanding_materials", pricing)
        self.assertNotIn("next_review_date", pricing)
        self.assertEqual(tbody.count("csv-fill-cell"), 15)
        self.assertEqual(rows[0].count("csv-fill-cell"), 5)
        self.assertIn("Excerpt of the 28-column CSV worksheet", pricing)
        self.assertIn("all five local tracking columns", pricing)
        self.assertIn("position: sticky; left: 0;", self.css)
        self.assertIn("table.data-table.csv-preview-table th:first-child, table.data-table.csv-preview-table td:first-child { position: sticky; left: 0; z-index: 2; background: #ffffff;", self.css)
        # P3-09: search box now documents Job ID support.
        for page_html in (self.build.page_remote_rn(), self.build.page_remote_rn_role(self.build.JOBS_ROLE_PAGES[0])):
            self.assertIn('placeholder="Search title, employer, or Job ID" aria-label="Search title, employer, or Job ID"', page_html)
            self.assertNotIn('placeholder="Job title or employer"', page_html)


    def test_p2_pricing_wide_tables_mobile_readability(self):
        # 1) included-routes-table keeps its State column pinned while swiping.
        self.assertIn(
            "table.data-table.included-routes-table th:first-child, table.data-table.included-routes-table td:first-child { position: sticky; left: 0; z-index: 2; background: #ffffff; border-right: 1px solid var(--line); box-shadow: inset -1px 0 0 var(--line), 3px 0 6px rgba(15, 36, 38, 0.12); }",
            self.css,
        )
        self.assertIn(
            "table.data-table.included-routes-table th:first-child { background: #f7f4ec; z-index: 3; }",
            self.css,
        )
        self.assertIn(
            "table.data-table.included-routes-table tbody tr:hover td:first-child { background: #fbf9f3; }",
            self.css,
        )
        # csv-preview-table keeps its original sticky line and gains the hover fill.
        self.assertIn(
            "table.data-table.csv-preview-table tbody tr:hover td:first-child { background: #fbf9f3; }",
            self.css,
        )
        # 2) free-paid-table stacks into cards below 720px with zero horizontal scroll.
        self.assertIn("table.data-table.free-paid-table { min-width: 0; width: 100%; }", self.css)
        self.assertIn("table.data-table.free-paid-table thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }", self.css)
        self.assertIn("table.data-table.free-paid-table tbody,", self.css)
        self.assertIn("table.data-table.free-paid-table tr,", self.css)
        self.assertIn("table.data-table.free-paid-table td { display: block; width: 100%; }", self.css)
        self.assertIn("table.data-table.free-paid-table td:first-child { background: #f7f4ec; font-weight: 700; padding: 10px 12px; }", self.css)
        self.assertIn(
            'table.data-table.free-paid-table td:nth-child(2)::before { content: "Free public reference"; display: block; font-size: 10px; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase; color: var(--muted); margin-bottom: 4px; }',
            self.css,
        )
        self.assertIn(
            'table.data-table.free-paid-table td:nth-child(3)::before { content: "Playbook ($39 one-time)"; display: block; font-size: 10px; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase; color: var(--muted); margin-bottom: 4px; }',
            self.css,
        )
        # Stacking lives inside the <=720px media block; desktop table stays a 3-col table.
        media_idx = self.css.index("@media (max-width: 720px) {\n  .preview-grid { grid-template-columns: 1fr; }")
        self.assertLess(media_idx, self.css.index("table.data-table.free-paid-table thead {"))
        pricing = self.build.page_pricing()
        self.assertIn('<table class="data-table free-paid-table">', pricing)
        self.assertIn("<thead><tr><th>Dimension</th><th>Free public reference</th><th>Playbook ($39 one-time)</th></tr></thead>", pricing)
        # 3) Mobile jump bar fades instead of hard-clipping the last chip.
        self.assertIn(
            ".page-jump-bar-inner { mask-image: linear-gradient(to right, #000 calc(100% - 24px), transparent 100%); -webkit-mask-image: linear-gradient(to right, #000 calc(100% - 24px), transparent 100%); padding-right: 24px; }",
            self.css,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
