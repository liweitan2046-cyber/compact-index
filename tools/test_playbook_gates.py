#!/usr/bin/env python3
"""Hard gates for the $39 State-to-State Licensure Playbook deliverable.

Pure Python standard library (unittest). Verifies the five files produced by
tools/build_playbook_product.py: file presence/non-empty, ZIP integrity with
byte-identical members, full data coverage in the HTML, clean CSV row counts
and fields, public-text hygiene, and a reverse-failure test on a temporary
copy (never touching the real deliverable).

Usage:
    python tools/build_playbook_product.py
    python tools/test_playbook_gates.py
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
BUNDLE_DIR = ROOT / ".tmp" / "playbook-v0.1.0"

sys.path.insert(0, str(ROOT / "tools"))
import build_playbook_product as playbook  # noqa: E402

HTML_NAME = playbook.HTML_NAME
ENDORSE_CSV_NAME = playbook.ENDORSE_CSV_NAME
MATRIX_CSV_NAME = playbook.MATRIX_CSV_NAME
README_NAME = playbook.README_NAME
ZIP_NAME = playbook.ZIP_NAME
CORE_FILES = playbook.CORE_FILES
ALL_FILES = (*CORE_FILES, ZIP_NAME)

# Built from fragments so the forbidden address never appears literally in source.
PERSONAL_EMAIL = "liweitan" + "2046" + "@gmail.com"


def load_json(name: str) -> Any:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def scan_disallowed(text: str) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    for match in playbook.CJK_RE.finditer(text):
        hits.append({"kind": "cjk", "match": match.group()})
    for match in playbook.JARGON_RE.finditer(text):
        hits.append({"kind": "term", "match": match.group()})
    for token, kind in (
        ("compactindex.org", "legacy_domain"),
        ("imlcc.org", "impostor_domain"),
        (PERSONAL_EMAIL, "personal_email"),
    ):
        if token in text:
            hits.append({"kind": kind, "match": token})
    return hits


class PlaybookGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not (BUNDLE_DIR / HTML_NAME).exists():
            raise RuntimeError("playbook bundle is missing; run python tools/build_playbook_product.py first")
        cls.compacts = load_json("compacts.json")["compacts"]
        cls.records = load_json("compact-states.json")["records"]
        cls.endorsements = load_json("endorsements.json")["records"]
        cls.changes = load_json("changes.json")["changes"]
        cls.states = load_json("states.json")["states"]
        cls.html_text = (BUNDLE_DIR / HTML_NAME).read_text(encoding="utf-8")
        cls.html_unescaped = html.unescape(cls.html_text)

    # 1. Files exist and are non-empty
    def test_01_all_five_files_exist_and_non_empty(self) -> None:
        self.assertEqual(len(ALL_FILES), 5)
        for name in ALL_FILES:
            path = BUNDLE_DIR / name
            self.assertTrue(path.is_file(), f"missing {name}")
            self.assertGreater(path.stat().st_size, 0, f"empty {name}")

    # 2. ZIP integrity and byte-for-byte parity with disk
    def test_02_zip_members_match_disk_and_crc_ok(self) -> None:
        zip_path = BUNDLE_DIR / ZIP_NAME
        with zipfile.ZipFile(zip_path) as zf:
            self.assertEqual(sorted(zf.namelist()), sorted(CORE_FILES), "ZIP must contain exactly the four core files")
            self.assertIsNone(zf.testzip(), "ZIP CRC check failed")
            for name in CORE_FILES:
                self.assertEqual(zf.read(name), (BUNDLE_DIR / name).read_bytes(), f"ZIP member differs from disk: {name}")
            for info in zf.infolist():
                self.assertEqual(info.date_time, playbook.ZIP_DATE_TIME, f"non-uniform timestamp: {info.filename}")
                self.assertEqual(info.date_time[:3], tuple(int(x) for x in playbook.DATA_AS_OF.split("-")), f"zip timestamp must follow site.json data_as_of: {info.filename}")

    # 3. HTML covers all six compacts, 25 endorsements, 15 changes and key numbers
    def test_03_html_data_coverage(self) -> None:
        text = self.html_unescaped
        for c in self.compacts:
            self.assertIn(c["name"], text, f"compact name missing: {c['name']}")
        for e in self.endorsements:
            self.assertIn(e["board_name"], text, f"board missing: {e['board_name']}")
            self.assertIn(e["evidence"]["verbatim_quote"], text, f"official quote missing: {e['board_name']}")
            if e.get("fee_evidence"):
                self.assertIn(e["fee_evidence"]["verbatim_quote"], text, f"fee quote missing: {e['board_name']}")
        for ch in self.changes:
            self.assertIn(ch["title"], text, f"change missing: {ch['title']}")
        for token in ("$350", "$49", "$294", "$40", "$200", "$30", "$280", "Spring 2027",
                      "$700", "$674", "$735", "Hawaii", "Vermont", "non-SPL"):
            self.assertIn(token, text, f"key fact missing from playbook: {token}")
        for token in ("support@compactindex.com", "https://compactindex.com/"):
            self.assertIn(token, self.html_text, f"support/site URL missing: {token}")
        # Texas LPC is presented as a no-endorsement notice, not an endorsement route.
        self.assertIn("Texas LPC", text)
        self.assertIn("No Licensure by Endorsement Notice", text)
        self.assertIn("no licensure by endorsement", text)
        self.assertIn("Texas does not offer licensure by endorsement for LPCs", text)
        self.assertIn("Review Texas LPC requirements", text)
        tx = next(e for e in self.endorsements if e["state_code"] == "TX" and e["compact_slug"] == "counseling")
        self.assertIn(tx["board_url"], text)
        self.assertIn(tx["endorsement_url"], text)
        self.assertIn(tx["fee_note"], text)
        self.assertEqual(tx["route_type"], "independent_application_no_endorsement")
        # California LPCC and LCSW are path selectors: primary entry is the official
        # BBS comparison page; the archived PDF packet stays the evidence source.
        ca_counseling = next(e for e in self.endorsements if e["state_code"] == "CA" and e["compact_slug"] == "counseling")
        ca_social_work = next(e for e in self.endorsements if e["state_code"] == "CA" and e["compact_slug"] == "social-work")
        for rec, expected_entry, expected_label, expected_packet in (
            (ca_counseling, "https://www.bbs.ca.gov/applicants/lpcc", "Compare California LPCC application paths", "lpc_app_oos_path_b.pdf"),
            (ca_social_work, "https://www.bbs.ca.gov/applicants/lcsw", "Compare California LCSW application paths", "lcsapp_oos.pdf"),
        ):
            self.assertEqual(rec["route_type"], "single_state_application")
            self.assertEqual(rec["entry_type"], "path_selector")
            self.assertEqual(rec["endorsement_url"], expected_entry)
            self.assertEqual(rec["entry_label"], expected_label)
            self.assertTrue(rec["evidence"]["source_url"].endswith(expected_packet))
            self.assertNotEqual(rec["endorsement_url"], rec["evidence"]["source_url"])
            self.assertEqual(rec["path_evidence"]["source_url"], expected_entry)
            for token in (expected_label, expected_entry, rec["entry_note"], rec["path_evidence"]["verbatim_quote"]):
                self.assertIn(token, self.html_unescaped, f"playbook HTML missing CA path selector token: {token}")
            for form in rec["listed_forms"]:
                self.assertIn(form["label"], self.html_unescaped)
                self.assertIn(form["url"], self.html_unescaped)
        self.assertIn("Choose a path first.", self.html_unescaped)
        self.assertEqual(self.html_text.count("Choose a path first."), 2)
        # Product copy: HTML manual is print-ready and static; CSV is filled locally.
        for token in (
            "print-ready HTML manual",
            "CSV fill-in worksheets",
            "The HTML file is a static document, not an interactive form; it does not accept typed input or save entries",
            "open the worksheet CSV in Excel, Google Sheets or another spreadsheet tool",
        ):
            self.assertIn(token, self.html_unescaped, f"playbook missing print/CSV usage wording: {token}")
        # Hawaii and Vermont IMLC scope wording is unambiguous.
        self.assertNotIn("only through the IMLC", text)
        self.assertNotIn("issuing licenses only", text)
        self.assertIn("Within the IMLC, Hawaii can issue a license but cannot serve as your State of Principal License.", text)
        self.assertIn("Within the IMLC, Vermont can issue a license but cannot serve as your State of Principal License.", text)
        self.assertIn("independent traditional application pathway", text)
        for heading in ("Executive Summary", "Part 1", "Part 2", "Part 3", "Part 4", "Pre-Application Verification Checklist"):
            self.assertIn(heading, text, f"playbook section missing: {heading}")
        # Route classification is accurate: no blanket "endorsement routes" framing for all 25 records.
        for token in (
            "Verified State Licensing Routes & Application Reference",
            "Part 2B",
            "Fill-In Application Worksheets",
            "25 verified state licensing routes",
            "state license application",
            "endorsement route",
            "conditional endorsement provision",
            "not 25 separately written state-by-state application guides",
        ):
            self.assertIn(token, text, f"playbook missing route classification token: {token}")
        for retired in (
            "25 verified endorsement routes",
            "25 verified single-state endorsement routes",
            "Verified Endorsement Application Manual",
            "25 verified single-state license-by-endorsement routes",
        ):
            self.assertNotIn(retired, text, f"playbook retains blanket endorsement framing: {retired}")
        # Spot-check classified headings for endorsement vs state application records.
        self.assertIn("California &middot; PSYPACT &middot; state license application", self.html_text)
        self.assertIn("New York &middot; COUNSELING &middot; state license application", self.html_text)
        self.assertIn("California &middot; PT &middot; endorsement route", self.html_text)
        self.assertIn("Conditional licensure by endorsement", text)
        # T06-4 executable checklist, scope boundaries, conditional fee breakdown, corrections and rights.
        for heading in (
            "Executable 5-Column Action Checklist",
            "Supported Scope & Exclusions",
            "Conditional Fee Breakdown — California RN Endorsement",
            "Texas LPC",
            "No Licensure by Endorsement Notice",
            "Within the IMLC, Hawaii can issue a license but cannot serve as your State of Principal License.",
            "Within the IMLC, Vermont can issue a license but cannot serve as your State of Principal License.",
            "Rights and attribution",
            "third-party",
        ):
            self.assertIn(heading, text, f"playbook HTML missing T06-4 token: {heading}")
        # data_as_of=2027-01-01: no future-dated milestones remain, so no scheduled pill is expected.
        self.assertNotIn("Scheduled — not yet confirmed", text)
        self.assertIn("January 1, 2027", text)
        for col in ("Task", "Owner", "Prerequisite", "Proof of Completion", "Verify Before Paying"):
            self.assertIn(col, text, f"5-column checklist header missing: {col}")
        for token in (
            "Fingerprint Submission — California RN Endorsement",
            "Live Scan",
            "$350 RN endorsement application fee",
            "$49 manual fingerprint card processing fee",
            "Not a universal $399 total",
            "international nursing education",
            "first-time exam candidates",
            "LVNs and APRNs",
            "Not a filing, agency or representation service",
            "identity documents",
            "Non-Member State Self-Check",
        ):
            self.assertIn(token, text, f"playbook HTML missing checklist/scope token: {token}")
        self.assertIn("colored status pills", (BUNDLE_DIR / README_NAME).read_text(encoding="utf-8"))
        self.assertNotIn("coloured", (BUNDLE_DIR / README_NAME).read_text(encoding="utf-8"))
        # CC BY 4.0 scope boundary and third-party official excerpt ownership.
        for token in (
            "Rights and attribution",
            "original compilation",
            "official excerpts",
            "remain the property of their respective official commissions or state agencies",
            "not licensed under Compact Index's CC BY 4.0 license",
        ):
            self.assertIn(token, text, f"playbook HTML missing rights boundary token: {token}")
        readme_text = re.sub(r"\s+", " ", (BUNDLE_DIR / README_NAME).read_text(encoding="utf-8"))
        for token in (
            "RIGHTS AND ATTRIBUTION",
            "original compilation",
            "official excerpts",
            "remain the property of their respective official commissions or state agencies",
            "not licensed under Compact Index's CC BY 4.0 license",
            "Executable 5-Column Action Checklist",
            "Supported Scope & Exclusions",
            "Conditional Fee Breakdown",
            "colored status pills",
        ):
            self.assertIn(token, readme_text, f"README-START-HERE missing token: {token}")
        raw_readme = (BUNDLE_DIR / README_NAME).read_text(encoding="utf-8")
        self.assertNotIn(".zip", raw_readme, "README inside the ZIP must not self-reference the .zip")
        self.assertNotIn("coloured", raw_readme)
        for name in ALL_FILES:
            if name.endswith(".zip"):
                continue
            body = (BUNDLE_DIR / name).read_text(encoding="utf-8")
            self.assertNotRegex(body, r"(?i)most requested", f"{name}: contains Most requested")
            self.assertNotRegex(body, r"(?i)wave\s*1", f"{name}: contains Wave 1")

    # 4. CSVs have correct row counts and clean, reader-facing fields
    def test_04_csv_rows_and_clean_fields(self) -> None:
        with (BUNDLE_DIR / ENDORSE_CSV_NAME).open(encoding="utf-8", newline="") as handle:
            ereader = csv.DictReader(handle)
            erows = list(ereader)
            efields = ereader.fieldnames or []
        self.assertEqual(len(erows), 25, "endorsement worksheet must have exactly 25 rows")
        self.assertEqual(len({(r["state_code"], r["compact_slug"]) for r in erows}), 25, "duplicate endorsement pairs")
        self.assertNotIn("TX", {r["state_code"] for r in erows}, "Texas LPC no-endorsement record must not appear as an endorsement route row")
        self.assertNotIn("raw_file", efields)
        self.assertNotIn("evidence_kind", efields)
        self.assertNotIn("verbatim_quote", efields)
        self.assertIn("official_quote", efields)
        self.assertEqual(ENDORSE_CSV_NAME, "state-licensing-worksheets-ca-ny-fl-il-ma.csv")
        for field in (
            "route_type", "entry_type", "licensing_route", "official_entry_url",
            "conditional_endorsement_note", "preparation_status", "application_date",
            "receipt_number", "outstanding_materials", "next_review_date",
        ):
            self.assertIn(field, efields, f"worksheet CSV missing {field}")
        by_key = {(r["compact_slug"], r["state_code"]): r for r in erows}
        route_counts = {}
        for row in erows:
            route_counts[row["route_type"]] = route_counts.get(row["route_type"], 0) + 1
            for blank in ("preparation_status", "application_date", "receipt_number", "outstanding_materials", "next_review_date"):
                self.assertEqual(row[blank], "", f"{row['state_code']}/{row['compact_slug']} worksheet field {blank} must ship blank")
            self.assertNotIn("endorsement-worksheets", row["official_entry_url"])
        self.assertEqual(route_counts.get("endorsement"), 14)
        self.assertEqual(route_counts.get("single_state_application"), 11)
        self.assertEqual(route_counts.get("independent_application_no_endorsement"), None)
        self.assertEqual(by_key[("psypact", "CA")]["licensing_route"], "State license application")
        self.assertEqual(by_key[("pt", "CA")]["licensing_route"], "Endorsement route")
        self.assertEqual(by_key[("counseling", "NY")]["licensing_route"], "State license application (conditional endorsement provision)")
        self.assertTrue(by_key[("counseling", "NY")]["conditional_endorsement_note"].startswith("The official page describes a conditional"))
        self.assertEqual(by_key[("psypact", "CA")]["conditional_endorsement_note"], "")
        self.assertEqual(by_key[("psypact", "CA")]["official_entry_url"], "https://psychology.ca.gov/applicants/out_of_state_app.html")
        for field in ("entry_label", "entry_note", "listed_forms", "path_source_url", "path_official_quote", "path_checked_at"):
            self.assertIn(field, efields, f"worksheet CSV missing CA path selector field {field}")
        ca_c = by_key[("counseling", "CA")]
        ca_sw = by_key[("social-work", "CA")]
        self.assertEqual(ca_c["official_entry_url"], "https://www.bbs.ca.gov/applicants/lpcc")
        self.assertEqual(ca_c["entry_label"], "Compare California LPCC application paths")
        self.assertEqual(ca_c["path_source_url"], "https://www.bbs.ca.gov/applicants/lpcc")
        self.assertEqual(ca_c["official_source_url"], "https://www.bbs.ca.gov/pdf/forms/lpc/lpc_app_oos_path_b.pdf")
        self.assertEqual(ca_c["verification_date"], "2026-12-15")  # endorsement evidence not re-fetched in R2
        self.assertEqual(ca_c["path_checked_at"], "2026-12-17")
        for form_url in (
            "https://www.bbs.ca.gov/pdf/forms/lpc/lpc_app_oos_01012016.pdf",
            "https://www.bbs.ca.gov/pdf/forms/lpc/lpc_app_oos_path_b.pdf",
        ):
            self.assertIn(form_url, ca_c["listed_forms"])
        self.assertEqual(ca_sw["official_entry_url"], "https://www.bbs.ca.gov/applicants/lcsw")
        self.assertEqual(ca_sw["entry_label"], "Compare California LCSW application paths")
        self.assertEqual(ca_sw["path_source_url"], "https://www.bbs.ca.gov/applicants/lcsw")
        self.assertEqual(ca_sw["official_source_url"], "https://www.bbs.ca.gov/pdf/forms/lcs/lcsapp_oos.pdf")
        self.assertEqual(ca_sw["verification_date"], "2026-12-15")
        self.assertEqual(ca_sw["path_checked_at"], "2026-12-17")
        for form_url in (
            "https://www.bbs.ca.gov/pdf/forms/lcs/lcsapp_oos.pdf",
            "https://www.bbs.ca.gov/pdf/forms/lcs/lcsapp_oos_path_b.pdf",
        ):
            self.assertIn(form_url, ca_sw["listed_forms"])
        self.assertEqual(by_key[("psypact", "CA")]["entry_label"], "")
        self.assertEqual(by_key[("psypact", "CA")]["listed_forms"], "")

        with (BUNDLE_DIR / MATRIX_CSV_NAME).open(encoding="utf-8", newline="") as handle:
            mreader = csv.DictReader(handle)
            mrows = list(mreader)
            mfields = mreader.fieldnames or []
        self.assertEqual(len(mrows), 306, "matrix must have exactly 306 rows")
        self.assertEqual(len({(r["compact_slug"], r["state_code"]) for r in mrows}), 306, "duplicate matrix pairs")
        for forbidden in ("raw_file", "evidence_kind", "verbatim_quote", "special_role_internal"):
            self.assertNotIn(forbidden, mfields)
        self.assertEqual(sorted({r["compact_slug"] for r in mrows}), sorted(c["slug"] for c in self.compacts))
        self.assertEqual(sorted({r["status"] for r in mrows}), sorted({"active", "implementing", "pending_legislation", "not_member"}))

    # 5. Hygiene scan across all delivered text files
    def test_05_public_hygiene_scan(self) -> None:
        for name in CORE_FILES:
            text = (BUNDLE_DIR / name).read_text(encoding="utf-8")
            self.assertEqual(scan_disallowed(text), [], f"{name}: disallowed public text")
        html_text = self.html_text
        self.assertNotRegex(html_text, r"<link[^>]+href=", "HTML must not reference external stylesheets")
        self.assertNotRegex(html_text, r"@import", "HTML must not import fonts")
        self.assertNotRegex(html_text, r"<script[^>]+src=", "HTML must not load external scripts")
        self.assertIn("@media print", html_text, "HTML must include print styles")
        self.assertNotIn("<script", html_text.lower(), "HTML must be free of scripts for offline use")

    # 6. Reverse-failure test: an injected raw_file token in a temp copy must be rejected
    def test_06_reverse_hygiene_detects_injection_in_temp_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            src = BUNDLE_DIR / MATRIX_CSV_NAME
            dst = scratch / MATRIX_CSV_NAME
            shutil.copyfile(src, dst)
            original = dst.read_text(encoding="utf-8")
            dst.write_text(original + '\n{"raw_file": "injected.txt"}\n', encoding="utf-8")
            violations = scan_disallowed(dst.read_text(encoding="utf-8"))
            self.assertTrue(violations, "injected raw_file token must be detected")
            self.assertTrue(any(v["kind"] == "term" and v["match"].lower() == "raw_file" for v in violations))
            # A second injection: legacy domain must also be flagged.
            dst.write_text(original + "\ncompactindex.org\n", encoding="utf-8")
            violations = scan_disallowed(dst.read_text(encoding="utf-8"))
            self.assertTrue(any(v["kind"] == "legacy_domain" for v in violations))
        # Real bundle untouched.
        self.assertEqual(scan_disallowed(src.read_text(encoding="utf-8")), [])
        self.assertIsNone(zipfile.ZipFile(BUNDLE_DIR / ZIP_NAME).testzip())

    # 7. Reverse test: misclassifying a state application as endorsement must fail validation.
    def test_07_reverse_route_classification_rejected(self) -> None:
        files = {
            name: (BUNDLE_DIR / name).read_text(encoding="utf-8")
            for name in CORE_FILES
        }
        self.assertEqual(playbook.route_copy_violations(files), [])
        bad_html = dict(files)
        bad_html[HTML_NAME] = files[HTML_NAME].replace(
            "California &middot; PSYPACT &middot; state license application</h3>",
            "California &middot; PSYPACT &middot; endorsement route</h3>",
            1,
        )
        violations = playbook.route_copy_violations(bad_html)
        self.assertTrue(any("single_state_application" in v or "missing route heading" in v for v in violations), violations)
        bad_csv = dict(files)
        bad_csv[ENDORSE_CSV_NAME] = files[ENDORSE_CSV_NAME].replace(
            "CA,California,psypact,single_state_application,application,State license application",
            "CA,California,psypact,single_state_application,application,Endorsement route",
            1,
        )
        violations = playbook.route_copy_violations(bad_csv)
        self.assertTrue(any("licensing_route" in v for v in violations), violations)
        # Filling a worksheet field in the shipped bundle must be rejected.
        bad_blank = dict(files)
        lines = files[ENDORSE_CSV_NAME].splitlines()
        self.assertTrue(lines[1].endswith(","), "worksheet CSV must end with an empty next_review_date field")
        lines[1] = lines[1][:-1] + "IN PROGRESS"
        bad_blank[ENDORSE_CSV_NAME] = "\n".join(lines) + "\n"
        self.assertTrue(playbook.route_copy_violations(bad_blank))
        # California path selectors: reverting the primary entry to a single-path PDF must fail.
        old_lpcc_pdf = "https://www.bbs.ca.gov/pdf/forms/lpc/lpc_app_oos_path_b.pdf"
        old_lcsw_pdf = "https://www.bbs.ca.gov/pdf/forms/lcs/lcsapp_oos.pdf"
        bad_html_pdf = dict(files)
        bad_html_pdf[HTML_NAME] = files[HTML_NAME].replace(
            "https://www.bbs.ca.gov/applicants/lpcc", old_lpcc_pdf
        )
        violations = playbook.route_copy_violations(bad_html_pdf)
        self.assertTrue(any("COUNSELING CA" in v and ("path comparison URL" in v or "entry label" in v) for v in violations), violations)
        bad_csv_pdf = dict(files)
        bad_csv_pdf[ENDORSE_CSV_NAME] = files[ENDORSE_CSV_NAME].replace(
            "https://www.bbs.ca.gov/,https://www.bbs.ca.gov/applicants/lpcc,",
            f"https://www.bbs.ca.gov/,{old_lpcc_pdf},",
            1,
        )
        violations = playbook.route_copy_violations(bad_csv_pdf)
        self.assertTrue(any("counseling|CA" in v and "official_entry_url" in v for v in violations), violations)
        bad_csv_pdf_sw = dict(files)
        bad_csv_pdf_sw[ENDORSE_CSV_NAME] = files[ENDORSE_CSV_NAME].replace(
            "https://www.bbs.ca.gov/,https://www.bbs.ca.gov/applicants/lcsw,",
            f"https://www.bbs.ca.gov/,{old_lcsw_pdf},",
            1,
        )
        violations = playbook.route_copy_violations(bad_csv_pdf_sw)
        self.assertTrue(any("social-work|CA" in v and "official_entry_url" in v for v in violations), violations)
        # Cross-profession swap (LPCC <-> LCSW) must fail in both directions.
        bad_html_cross = dict(files)
        bad_html_cross[HTML_NAME] = (
            files[HTML_NAME]
            .replace("https://www.bbs.ca.gov/applicants/lpcc", "https://www.bbs.ca.gov/applicants/lcsw")
            .replace("Compare California LPCC application paths", "Compare California LCSW application paths")
        )
        violations = playbook.route_copy_violations(bad_html_cross)
        self.assertTrue(any("COUNSELING CA" in v for v in violations), violations)
        bad_html_cross_sw = dict(files)
        bad_html_cross_sw[HTML_NAME] = (
            files[HTML_NAME]
            .replace("https://www.bbs.ca.gov/applicants/lcsw", "https://www.bbs.ca.gov/applicants/lpcc")
            .replace("Compare California LCSW application paths", "Compare California LPCC application paths")
        )
        violations = playbook.route_copy_violations(bad_html_cross_sw)
        self.assertTrue(any("SOCIAL-WORK CA" in v for v in violations), violations)
        bad_csv_cross = dict(files)
        bad_csv_cross[ENDORSE_CSV_NAME] = (
            files[ENDORSE_CSV_NAME]
            .replace("CA,California,counseling,single_state_application,path_selector,State license application,California Board of Behavioral Sciences,https://www.bbs.ca.gov/,https://www.bbs.ca.gov/applicants/lpcc,Compare California LPCC application paths",
                     "CA,California,counseling,single_state_application,path_selector,State license application,California Board of Behavioral Sciences,https://www.bbs.ca.gov/,https://www.bbs.ca.gov/applicants/lcsw,Compare California LCSW application paths", 1)
        )
        violations = playbook.route_copy_violations(bad_csv_cross)
        self.assertTrue(any("counseling|CA" in v and ("official_entry_url" in v or "entry_label" in v) for v in violations), violations)
        bad_csv_cross_sw = dict(files)
        bad_csv_cross_sw[ENDORSE_CSV_NAME] = (
            files[ENDORSE_CSV_NAME]
            .replace("CA,California,social-work,single_state_application,path_selector,State license application,California Board of Behavioral Sciences,https://www.bbs.ca.gov/,https://www.bbs.ca.gov/applicants/lcsw,Compare California LCSW application paths",
                     "CA,California,social-work,single_state_application,path_selector,State license application,California Board of Behavioral Sciences,https://www.bbs.ca.gov/,https://www.bbs.ca.gov/applicants/lpcc,Compare California LPCC application paths", 1)
        )
        violations = playbook.route_copy_violations(bad_csv_cross_sw)
        self.assertTrue(any("social-work|CA" in v and ("official_entry_url" in v or "entry_label" in v) for v in violations), violations)


if __name__ == "__main__":
    print(f"Playbook deliverable gates — bundle: {BUNDLE_DIR}")
    unittest.main(verbosity=2)
