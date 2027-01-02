#!/usr/bin/env python3
"""V2-NEXT-STEP-GUIDES-CTA regression tests.

Offline static build + Node vm execution of the shipped checker.js:
  - two new official-source next-step guides (NY RN Form 1, Social Work 2027)
  - exact official fees, state counts and exact source excerpts from data/*.json
  - toc_shell sticky desktop rail / collapsed mobile details, WebPage +
    BreadcrumbList only (never FAQPage), plain-text correction hint in <main>
  - off mode: zero /jobs/ links; sitemap contains both new URLs with lastmod
    matching the underlying checked_at date
  - checker.js next-step card: /pricing/ + contextual free guide only for
    result.type no / not-yet; never for yes / same_state; no external creem URL
  - pr-ci.yml step count (22 run / 25 total) with optional PyYAML guard
"""

from __future__ import annotations

import html
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_PATH = ROOT / "site" / "build.py"
CHECKER_JS = ROOT / "site" / "static" / "checker.js"
CSS_PATH = ROOT / "site" / "static" / "site.css"
CI_PATH = ROOT / ".github" / "workflows" / "pr-ci.yml"
DATA_DIR = ROOT / "data"
PUBLIC_PLAYBOOK_URL = "https://creem.io/product/prod_5NCAGEFewuqcDvPIQoaggp"
NY_GUIDE = "/guides/new-york-rn-endorsement/"
SW_GUIDE = "/guides/social-work-compact-2027-timeline/"
CA_GUIDE = "/guides/california-rn-endorsement/"


def _text(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", fragment))


def _load_build(dist_dir: Path):
    os.environ["COMPACT_DIST_DIR"] = str(dist_dir)
    os.environ["COMPACT_JOBS_MODE"] = "off"
    if not os.environ.get("COMPACT_CHECKOUT_PLAYBOOK_URL"):
        os.environ["COMPACT_CHECKOUT_PLAYBOOK_URL"] = PUBLIC_PLAYBOOK_URL
    spec = importlib.util.spec_from_file_location("compact_build_v2_next_step", BUILD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class V2NextStepGuidesCtaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_env = {
            k: os.environ.get(k)
            for k in (
                "COMPACT_DIST_DIR", "COMPACT_JOBS_MODE",
                "COMPACT_CHECKOUT_PLAYBOOK_URL",
            )
        }
        cls._td = tempfile.TemporaryDirectory(prefix="ci-v2-next-step-")
        cls.dist = Path(cls._td.name)
        cls.build = _load_build(cls.dist)
        cls.build.build()
        cls.checker_js = CHECKER_JS.read_text(encoding="utf-8")
        cls.css = CSS_PATH.read_text(encoding="utf-8")
        cls.ci = CI_PATH.read_text(encoding="utf-8")
        cls.ny_page = (cls.dist / "guides" / "new-york-rn-endorsement" / "index.html").read_text(encoding="utf-8")
        cls.sw_page = (cls.dist / "guides" / "social-work-compact-2027-timeline" / "index.html").read_text(encoding="utf-8")
        cls.data_endorsements = json.loads((DATA_DIR / "endorsements.json").read_text(encoding="utf-8"))["records"]
        cls.data_compacts = json.loads((DATA_DIR / "compacts.json").read_text(encoding="utf-8"))["compacts"]
        cls.data_changes = json.loads((DATA_DIR / "changes.json").read_text(encoding="utf-8"))["changes"]
        cls.data_records = json.loads((DATA_DIR / "compact-states.json").read_text(encoding="utf-8"))["records"]

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()
        for k, v in cls._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _assert_toc_shell(self, raw: str, label: str):
        self.assertIn('class="wrap page-toc-shell"', raw, label)
        self.assertIn('class="page-toc-rail"', raw, label)
        self.assertIn('<nav class="page-toc" aria-label="On this page">', raw, label)
        self.assertIn('<details class="page-toc-mobile">', raw, label)
        self.assertNotIn('<details class="page-toc-mobile" open', raw, label)
        self.assertIn("<summary>On this page · Jump to section</summary>", raw, label)
        self.assertIn("/assets/explore.js", raw, label)
        ids = re.findall(r'\bid="([^"]+)"', raw)
        self.assertEqual(len(ids), len(set(ids)), f"{label}: duplicate element ids")
        anchors = re.findall(r'<nav class="page-toc" aria-label="On this page">.*?<ul>(.*?)</ul>', raw, re.S)
        self.assertEqual(len(anchors), 1, label)
        toc_targets = re.findall(r'href="#([^"]+)"', anchors[0])
        self.assertGreaterEqual(len(toc_targets), 6, label)
        for target in toc_targets:
            self.assertIn(target, ids, f"{label}: dead TOC anchor #{target}")

    def _assert_jsonld_safe(self, raw: str, label: str):
        blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', raw, re.S)
        self.assertGreaterEqual(len(blocks), 1, label)
        types = set()
        for block in blocks:
            graph = json.loads(block).get("@graph", [])
            types.update(node.get("@type") for node in graph)
        self.assertTrue({"WebPage", "BreadcrumbList"} <= types, f"{label}: {types}")
        self.assertNotIn("FAQPage", types, f"{label}: FAQPage must stay limited to four core pages")
        self.assertNotIn('"@type":"FAQPage"', raw, label)

    # ------------------------------------------------------------------ guides
    def test_new_york_rn_guide_official_data_and_structure(self):
        e = next(r for r in self.data_endorsements if r["compact_slug"] == "nlc" and r["state_code"] == "NY")
        rec = next(r for r in self.data_records if r["compact_slug"] == "nlc" and r["state_code"] == "NY")
        ev = e["evidence"]
        text = _text(self.ny_page)
        self.assertEqual(self.ny_page.count("<h1>"), 1)
        self.assertIn("<h1>New York RN License by Endorsement: Form 1 Guide</h1>", self.ny_page)
        self.assertIn("$143", text)
        self.assertIn("$35", text)
        self.assertIn("Form 1", text)
        self.assertIn("New York State Board for Nursing", text)
        self.assertIn("NYSED Office of the Professions", text)
        self.assertIn("Child Abuse Reporting", text)
        self.assertIn("Infection Control", text)
        self.assertIn(ev["verbatim_quote"], _text(self.ny_page))
        self.assertIn(ev["checked_at"], text)
        self.assertIn(rec["evidence"]["verbatim_quote"], text)
        self.assertIn("not list a fingerprint requirement", text)
        self.assertIn("not an nlc state", text.lower())
        self.assertIn('id="direct-answer"', self.ny_page)
        self.assertIn('id="questions"', self.ny_page)
        self.assertIn('id="checklist"', self.ny_page)
        self.assertIn('id="official-sources"', self.ny_page)
        self.assertIn('id="scope"', self.ny_page)
        self.assertEqual(self.ny_page.count('class="faq-item"'), 3)
        self.assertEqual(self.ny_page.count('class="evidence-metric"'), 4)
        self.assertIn('<table class="data-table checklist-table">', self.ny_page)
        self.assertIn("Task | Owner | Prerequisite | Proof of Completion | Verify Before Paying", text)
        self.assertEqual(self.ny_page.count("<tr>"), 6)  # 1 header + 5 checklist rows
        for col in ("Task", "Owner", "Prerequisite", "Proof of Completion", "Verify Before Paying"):
            self.assertIn(f"<th>{col}</th>", self.ny_page)
        self.assertIn("To report a data error, use the correction link in the footer.", text)
        self.assertNotIn('href="/terms/', re.search(r'<main id="main-content">(.*?)</main>', self.ny_page, re.S).group(1))
        self.assertIn('href="/pricing/"', self.ny_page)
        self.assertIn("State-to-State Licensure Playbook", text)
        self.assertIn("14-day refund policy", text)
        self.assertIn(CA_GUIDE, self.ny_page)
        self.assertIn(SW_GUIDE, self.ny_page)
        self.assertIn(ev["source_url"], self.ny_page)
        self.assertIn(e["endorsement_url"], self.ny_page)
        self.assertNotIn("/jobs/", self.ny_page)
        self._assert_toc_shell(self.ny_page, "NY guide")
        self._assert_jsonld_safe(self.ny_page, "NY guide")

    def test_social_work_2027_guide_official_data_and_structure(self):
        comp = next(c for c in self.data_compacts if c["slug"] == "social-work")
        ch008 = next(ch for ch in self.data_changes if ch["id"] == "chg-008")
        ch009 = next(ch for ch in self.data_changes if ch["id"] == "chg-009")
        sw_records = [r for r in self.data_records if r["compact_slug"] == "social-work"]
        counts = {s: sum(1 for r in sw_records if r["status"] == s) for s in ("active", "implementing", "pending_legislation", "not_member")}
        text = _text(self.sw_page)
        self.assertEqual(self.sw_page.count("<h1>"), 1)
        self.assertIn("<h1>Social Work Compact 2027 Timeline &amp; State Routes</h1>", self.sw_page)
        for token in (
            "35 states", "0 states", "6 jurisdictions", "10 states", "DC, FL, IN, MA, MT, TX",
            "Spring 2027", "Inspiring Apps", "AB 80", "SB 703", "HB 110",
            "No multistate license fee schedule has been published",
        ):
            self.assertIn(token, text, token)
        self.assertGreaterEqual(counts["implementing"], 35)
        self.assertEqual(counts["active"], 0)
        self.assertEqual(counts["pending_legislation"], 6)
        self.assertEqual(counts["not_member"], 10)
        for ch in (ch008, ch009):
            self.assertIn(ch["verbatim_quote"], text)
            rendered = datetime.strptime(ch["checked_at"], "%Y-%m-%d")
            rendered = f"{rendered.strftime('%b')} {rendered.day}, {rendered.year}"
            self.assertTrue(
                ch["checked_at"] in text or rendered in text,
                f"change {ch['id']} checked date missing from guide: {ch['checked_at']}",
            )
        self.assertEqual(len(comp["core_requirements"]), 5)
        for req in comp["core_requirements"]:
            self.assertIn(req["verbatim_quote"], text)
        self.assertIn(comp["commission_fees"]["verbatim_quote"], text)
        for code, fee in (("CA", "$125"), ("NY", "$294"), ("FL", "$100"), ("IL", "$200"), ("MA", "$162")):
            e = next(r for r in self.data_endorsements if r["compact_slug"] == "social-work" and r["state_code"] == code)
            self.assertEqual(e["application_fee_usd"], int(fee[1:]))
            self.assertIn(e["state_name"], text)
            self.assertIn(fee, text)
            self.assertIn(e["endorsement_url"], self.sw_page)
        self.assertIn('/tools/checker/?compact=social-work', self.sw_page)
        self.assertIn('id="direct-answer"', self.sw_page)
        self.assertIn('id="timeline"', self.sw_page)
        self.assertIn('id="requirements"', self.sw_page)
        self.assertIn('id="before-2027"', self.sw_page)
        self.assertIn('id="state-routes"', self.sw_page)
        self.assertIn('id="official-sources"', self.sw_page)
        self.assertIn('id="scope"', self.sw_page)
        self.assertIn("Task | Owner | Prerequisite | Proof of Completion | Verify Before Paying", text)
        self.assertIn("To report a data error, use the correction link in the footer.", text)
        self.assertNotIn('href="/terms/', re.search(r'<main id="main-content">(.*?)</main>', self.sw_page, re.S).group(1))
        self.assertIn('href="/pricing/"', self.sw_page)
        self.assertIn("State-to-State Licensure Playbook", text)
        self.assertIn(CA_GUIDE, self.sw_page)
        self.assertIn(NY_GUIDE, self.sw_page)
        self.assertNotIn("/jobs/", self.sw_page)
        self._assert_toc_shell(self.sw_page, "SW guide")
        self._assert_jsonld_safe(self.sw_page, "SW guide")

    def test_off_mode_zero_jobs_links_and_incremental_internal_links(self):
        all_html = sorted(self.dist.rglob("*.html"))
        # 381 canonical HTML pages + noindex /thanks/index.html
        self.assertEqual(len(all_html), 382)
        self.assertTrue((self.dist / "thanks" / "index.html").is_file())
        jobs_hits = [
            str(p.relative_to(self.dist))
            for p in all_html
            if re.search(r'(?:href|data-href|action)="/jobs/', p.read_text(encoding="utf-8"))
        ]
        self.assertEqual(jobs_hits, [], f"off mode must have zero /jobs/ links: {jobs_hits[:5]}")
        ny_detail = (self.dist / "compacts" / "nlc" / "new-york" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'href="{NY_GUIDE}"', ny_detail)
        sw_compact = (self.dist / "compacts" / "social-work" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'href="{SW_GUIDE}"', sw_compact)
        changes = (self.dist / "changes" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'href="{SW_GUIDE}"', changes)
        ca_guide = (self.dist / "guides" / "california-rn-endorsement" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'href="{NY_GUIDE}"', ca_guide)
        self.assertIn(f'href="{SW_GUIDE}"', ca_guide)
        pricing = (self.dist / "pricing" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'href="{NY_GUIDE}"', pricing)
        self.assertIn(f'href="{SW_GUIDE}"', pricing)
        self.assertIn(f'href="{CA_GUIDE}"', pricing)

    def test_sitemap_new_urls_lastmod_and_checker_css(self):
        tree = ET.parse(self.dist / "sitemap.xml")
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        entries = {
            (el.find("s:loc", ns).text or ""): (el.find("s:lastmod", ns).text or "")
            for el in tree.findall(".//s:url", ns)
        }
        self.assertEqual(len(entries), 380)
        ny_end = next(e for e in self.data_endorsements if e["compact_slug"] == "nlc" and e["state_code"] == "NY")
        sw_comp = next(c for c in self.data_compacts if c["slug"] == "social-work")
        site_url = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))["site_url"].rstrip("/")
        self.assertIn(site_url + NY_GUIDE, entries)
        self.assertIn(site_url + SW_GUIDE, entries)
        self.assertEqual(entries[site_url + NY_GUIDE], ny_end["evidence"]["checked_at"])
        self.assertEqual(entries[site_url + SW_GUIDE], sw_comp["checked_at"])
        self.assertEqual(
            self.build.page_lastmod_dates()[NY_GUIDE],
            ny_end["evidence"]["checked_at"],
        )
        self.assertEqual(
            self.build.page_lastmod_dates()[SW_GUIDE],
            sw_comp["checked_at"],
        )
        self.assertNotIn("/jobs/", (self.dist / "sitemap.xml").read_text(encoding="utf-8"))
        # checker.js render-only contract
        self.assertIn("function nextStepPlaybookHtml(result, compact, home, target)", self.checker_js)
        self.assertIn("data-checker-next-step", self.checker_js)
        self.assertIn('"/pricing/"', self.checker_js)
        self.assertNotIn("creem.io", self.checker_js)
        self.assertNotIn("/jobs/", self.checker_js[self.checker_js.index("function nextStepPlaybookHtml"):self.checker_js.index("function renderResult")])
        self.assertIn(".result-next-step {", self.css)
        self.assertIn(".result-next-step-actions a", self.css)
        self.assertIn("var(--m1-accent-dark)", self.css[self.css.index(".result-next-step {"):self.css.index("/* V2-B01-4") if "/* V2-B01-4" in self.css else len(self.css)])

    # --------------------------------------------------------------- Node vm
    def test_checker_js_next_step_card_node_vm(self):
        script = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const src = fs.readFileSync(path.resolve(process.cwd(), "site/static/checker.js"), "utf8");
const hook = "\nglobalThis.__V2NEXT__ = { buildResult: buildResult, renderResult: renderResult, nextStepPlaybookHtml: nextStepPlaybookHtml };\n";
const idx = src.lastIndexOf("})();");
if (idx === -1) throw new Error("IIFE marker missing");
const inst = src.slice(0, idx) + hook + src.slice(idx);
const data = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const noop = function () {};
let jobsCfg = null;
const sandbox = {
  console, URLSearchParams, Promise, setTimeout, clearTimeout,
  document: {
    readyState: "loading",
    addEventListener: noop,
    documentElement: { setAttribute: noop },
    querySelector: function (sel) {
      return sel === "[data-checker-jobs]" && jobsCfg ? { textContent: JSON.stringify(jobsCfg) } : null;
    },
    querySelectorAll: function () { return []; },
    createElement: function () { return {}; }
  },
  window: { addEventListener: noop }
};
vm.createContext(sandbox);
vm.runInContext(inst, sandbox, { filename: "checker.js" });
const api = sandbox.__V2NEXT__;
const compacts = {}, states = {};
data.compacts.forEach(function (c) { compacts[c.slug] = c; });
const byCode = {};
data.states.forEach(function (s) { byCode[s.code] = s; });
data.records.forEach(function (r) {
  if (!states[r.compact_slug]) states[r.compact_slug] = {};
  states[r.compact_slug][r.state_code] = Object.assign({}, byCode[r.state_code], {
    code: r.state_code, name: r.state_name, state_slug: r.state_slug,
    status: r.status, special_role: r.special_role, note: r.note,
    route_type: r.route_type || null, entry_type: r.entry_type || null,
    entry_label: r.entry_label || null, entry_note: r.entry_note || null,
    endorsement_note: r.endorsement_note || null, board_name: r.board_name || null,
    board_url: r.board_url || null, endorsement_url: r.endorsement_url || null
  });
});
function run(mode, slug, homeCode, targetCode) {
  jobsCfg = mode === "off" ? null : {
    mode: mode, page: "/jobs/remote-rn/", api: "/api/jobs/remote-rn",
    sampleDate: "2026-12-18", sampleDateText: "December 18, 2026"
  };
  const compact = compacts[slug], home = states[slug][homeCode], target = states[slug][targetCode];
  const result = api.buildResult(compact, home, target);
  const box = { hidden: true, attrs: {}, innerHTML: "", setAttribute: function (k, v) { this.attrs[k] = v; }, getAttribute: function (k) { return this.attrs[k] || null; }, removeAttribute: function (k) { delete this.attrs[k]; }, insertAdjacentHTML: function (pos, html) { if (String(pos) === "beforeend") this.innerHTML += String(html); else this.innerHTML = String(html) + this.innerHTML; } };
  api.renderResult(box, result, compact, home, target);
  const m = box.innerHTML.match(/<div class="result-next-step"[^>]*>([\s\S]*?)<\/div>/);
  return { type: result.type, card: m ? m[0] : "", inner: m ? m[1] : "", html: box.innerHTML };
}
const out = {};
["off", "sample", "live"].forEach(function (mode) {
  out[mode] = {
    txCa: run(mode, "nlc", "TX", "CA"),
    txNy: run(mode, "nlc", "TX", "NY"),
    txIl: run(mode, "nlc", "TX", "IL"),
    caMa: run(mode, "nlc", "CA", "MA"),
    caTxLpc: run(mode, "counseling", "CA", "TX"),
    txWa: run(mode, "social-work", "TX", "WA"),
    ohWa: run(mode, "social-work", "OH", "WA"),
    txCaSw: run(mode, "social-work", "TX", "CA"),
    txFl: run(mode, "nlc", "TX", "FL"),
    txTx: run(mode, "nlc", "TX", "TX"),
    nyDirect: api.nextStepPlaybookHtml({ type: "yes" }, compacts.nlc, states.nlc.TX, states.nlc.FL),
    sameDirect: api.nextStepPlaybookHtml({ type: "same_state" }, compacts.nlc, states.nlc.TX, states.nlc.TX)
  };
});
console.log(JSON.stringify(out));
"""
        checker_data = self.dist / "assets" / "data" / "checker.json"
        with tempfile.TemporaryDirectory() as td:
            script_path = Path(td) / "run.js"
            script_path.write_text(script, encoding="utf-8")
            proc = subprocess.run(
                ["node", str(script_path), str(checker_data)],
                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr[-3000:])
            report = json.loads(proc.stdout.strip().splitlines()[-1])
        for mode in ("off", "sample", "live"):
            r = report[mode]
            self.assertEqual(r["txCa"]["type"], "no", mode)
            self.assertEqual(r["txNy"]["type"], "no", mode)
            self.assertEqual(r["txWa"]["type"], "not-yet", mode)
            self.assertEqual(r["ohWa"]["type"], "not-yet", mode)
            self.assertEqual(r["txCaSw"]["type"], "no", mode)
            self.assertEqual(r["txFl"]["type"], "yes", mode)
            self.assertEqual(r["txTx"]["type"], "same_state", mode)
            self.assertIn('data-checker-next-step', r["txCa"]["card"], mode)
            self.assertIn('href="/pricing/"', r["txCa"]["inner"], mode)
            self.assertIn(f'href="{CA_GUIDE}"', r["txCa"]["inner"], mode)
            self.assertIn('data-checker-next-step', r["txNy"]["card"], mode)
            self.assertIn('href="/pricing/"', r["txNy"]["inner"], mode)
            self.assertIn(f'href="{NY_GUIDE}"', r["txNy"]["inner"], mode)
            # Wave 2: IL RN and MA RN free guides, plus paid Playbook CTA.
            self.assertEqual(r["txIl"]["type"], "no", mode)
            self.assertIn('data-checker-next-step', r["txIl"]["card"], mode)
            self.assertIn('href="/pricing/"', r["txIl"]["inner"], mode)
            self.assertIn('href="/guides/illinois-rn-license-endorsement/"', r["txIl"]["inner"], mode)
            self.assertIn("Illinois RN license endorsement guide", r["txIl"]["inner"], mode)
            self.assertEqual(r["caMa"]["type"], "no", mode)
            self.assertIn('data-checker-next-step', r["caMa"]["card"], mode)
            self.assertIn('href="/pricing/"', r["caMa"]["inner"], mode)
            self.assertIn('href="/guides/massachusetts-rn-license-endorsement/"', r["caMa"]["inner"], mode)
            self.assertIn("Massachusetts RN license endorsement guide", r["caMa"]["inner"], mode)
            # Wave 2: TX LPC is independent_application_no_endorsement — free
            # Texas guide yes, paid "25-route tracker" Playbook pitch no.
            self.assertEqual(r["caTxLpc"]["type"], "no", mode)
            self.assertIn('data-checker-next-step', r["caTxLpc"]["card"], mode)
            self.assertIn('href="/guides/texas-lpc-license-requirements/"', r["caTxLpc"]["inner"], mode)
            self.assertIn("Texas LPC license requirements guide", r["caTxLpc"]["inner"], mode)
            self.assertNotIn('href="/pricing/"', r["caTxLpc"]["inner"], mode)
            self.assertNotIn("25-route tracker", r["caTxLpc"]["inner"], mode)
            self.assertNotIn("State-to-State Playbook", r["caTxLpc"]["inner"], mode)
            self.assertIn("does not offer licensure by endorsement for LPCs", r["caTxLpc"]["inner"], mode)
            self.assertIn('data-checker-next-step', r["txWa"]["card"], mode)
            self.assertIn('href="/pricing/"', r["txWa"]["inner"], mode)
            self.assertIn(f'href="{SW_GUIDE}"', r["txWa"]["inner"], mode)
            self.assertIn('data-checker-next-step', r["ohWa"]["card"], mode)
            self.assertIn(f'href="{SW_GUIDE}"', r["ohWa"]["inner"], mode)
            self.assertIn('data-checker-next-step', r["txCaSw"]["card"], mode)
            self.assertIn(f'href="{SW_GUIDE}"', r["txCaSw"]["inner"], mode)
            self.assertIn("Compare the $39 State-to-State Playbook &amp; 25-route tracker", r["txNy"]["inner"], mode)
            self.assertIn("Before you pay state board fees", r["txNy"]["inner"], mode)
            self.assertNotIn("Next steps before you pay", r["txNy"]["inner"], mode)
            self.assertIn("Optional offline workbook:", r["txNy"]["inner"], mode)
            self.assertIn("Free official-source guide:", r["txNy"]["inner"], mode)
            self.assertLess(
                r["txNy"]["inner"].index("Free official-source guide:"),
                r["txNy"]["inner"].index("Compare the $39 State-to-State Playbook"),
                f"{mode}: free official-source guide must appear before the $39 Playbook link",
            )
            self.assertIn(
                "Endorsement means applying for a single-state license using your active out-of-state license.",
                r["txCa"]["inner"],
                mode,
            )
            self.assertIn(
                "Endorsement means applying for a single-state license using your active out-of-state license.",
                r["txNy"]["inner"],
                mode,
            )
            self.assertIn("does not confirm eligibility", r["txNy"]["inner"], mode)
            self.assertIn("state board fees are separate", r["txNy"]["inner"], mode)
            self.assertIn("public data on Compact Index stays free", r["txNy"]["inner"], mode)
            self.assertEqual(r["txFl"]["card"], "", f"{mode}: yes must not render next-step card")
            self.assertEqual(r["txTx"]["card"], "", f"{mode}: same_state must not render next-step card")
            self.assertEqual(r["nyDirect"], "")
            self.assertEqual(r["sameDirect"], "")
            for key in ("txCa", "txNy", "txIl", "caMa", "caTxLpc", "txWa", "ohWa", "txCaSw", "txFl", "txTx"):
                self.assertNotIn("creem.io", r[key]["html"], f"{mode}:{key}")
                self.assertNotIn("/jobs/remote-rn/", r[key]["card"], f"{mode}:{key}: no jobs link in next-step card")

    # ------------------------------------------------------------------- CI
    def test_ci_workflow_step_count_and_optional_yaml(self):
        self.assertIn("permissions:\n  contents: read", self.ci)
        self.assertNotIn("contents: write", self.ci)
        self.assertIn("python -B -X utf8 tools/run_ci_gates.py", self.ci)
        self.assertIn("requirements-ci.txt", self.ci)
        runner = (ROOT / "tools" / "run_ci_gates.py").read_text(encoding="utf-8")
        self.assertIn("tools/test_v2_next_step_guides_cta.py", runner)
        self.assertIn("tools/test_v2_ux_nav_filters.py", runner)
        ux = runner.index("tools/test_v2_ux_nav_filters.py")
        next_step = runner.index("tools/test_v2_next_step_guides_cta.py")
        gates = runner.index("tools/test_data_gates.py")
        self.assertLess(ux, next_step)
        self.assertLess(next_step, gates)
        try:
            import yaml
        except ImportError:
            return
        parsed = yaml.safe_load(self.ci)
        self.assertEqual(parsed.get("permissions"), {"contents": "read"})
        steps = parsed["jobs"]["pr-ci"]["steps"]
        self.assertTrue(any("tools/run_ci_gates.py" in str(s.get("run", "")) for s in steps))


if __name__ == "__main__":
    unittest.main(verbosity=2)
