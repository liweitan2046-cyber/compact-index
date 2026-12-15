#!/usr/bin/env python3
"""Hard data gates for Compact Index Wave 1.

Run directly:  python tools/test_data_gates.py
The suite also prints the six-compact x 51-jurisdiction four-status summary and
performs in-memory reverse tests proving that a tampered quote or an illegal
status makes the gates fail.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = ROOT / ".tmp" / "raw"
MANIFEST_PATH = RAW_DIR / "manifest.json"
TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

import verify_quotes  # noqa: E402
import fetch_official  # noqa: E402  (source catalog for manifest sanity)


VALID_STATUSES = ("active", "implementing", "pending_legislation", "not_member")
VALID_EVIDENCE_KINDS = ("explicit_state_entry", "official_table_row", "absence_from_official_list")
COMPACT_ORDER = ("nlc", "psypact", "counseling", "social-work", "pt", "imlc")
ALLOWED_DOMAINS = {
    "nlc": {"nursecompact.com", "www.nursecompact.com"},
    "psypact": {"psypact.gov", "www.psypact.gov"},
    "counseling": {"counselingcompact.gov", "www.counselingcompact.gov"},
    "social-work": {"swcompact.org", "www.swcompact.org"},
    "pt": {"ptcompact.org", "www.ptcompact.org"},
    "imlc": {"imlcc.com", "www.imlcc.com"},
}

# Expected official counts, reconciled in compacts.json -> territories_note.
EXPECTED_COUNTS = {
    "nlc": {"active": 40, "implementing": 1, "pending_legislation": 2, "not_member": 8, "territories": 2, "official_total": 43},
    "psypact": {"active": 43, "implementing": 3, "pending_legislation": 1, "not_member": 4, "territories": 1, "official_total": 47},
    "counseling": {"active": 11, "implementing": 29, "pending_legislation": 0, "not_member": 11, "territories": 0, "official_total": 40},
    "social-work": {"active": 0, "implementing": 35, "pending_legislation": 4, "not_member": 12, "territories": 0, "official_total": 35},
    "pt": {"active": 38, "implementing": 3, "pending_legislation": 2, "not_member": 8, "territories": 0, "official_total": 41},
    "imlc": {"active": 42, "implementing": 3, "pending_legislation": 1, "not_member": 5, "territories": 1, "official_total": 46},
}

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
FORBIDDEN_TERMS_RE = re.compile(
    r"\b(coverage|gap|gaps|scraping|scrape|scraper|unverified|unverified_by_script|"
    r"search volume|kd|cpc|internal|raw_file|raw file|manifest|verbatim|seo)\b",
    re.IGNORECASE,
)
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class DataGateError(AssertionError):
    pass


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_status_vocabulary(records: list[dict[str, Any]]) -> None:
    for i, rec in enumerate(records):
        status = rec.get("status") if isinstance(rec, dict) else None
        if status not in VALID_STATUSES:
            raise DataGateError(
                f"Record #{i} ({rec.get('compact_slug') if isinstance(rec, dict) else '?'}, "
                f"{rec.get('state_code') if isinstance(rec, dict) else '?'}) has illegal status {status!r}"
            )


def validate_url_for_compact(url: str, compact_slug: str) -> None:
    if compact_slug not in ALLOWED_DOMAINS:
        raise DataGateError(f"Unknown compact slug {compact_slug!r}")
    parsed = urlparse(url or "")
    if parsed.scheme != "https":
        raise DataGateError(f"URL is not https: {url!r}")
    if parsed.username or parsed.password:
        raise DataGateError(f"URL contains credentials: {url!r}")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_DOMAINS[compact_slug]:
        raise DataGateError(
            f"URL host {host!r} is not in official whitelist for {compact_slug}: {sorted(ALLOWED_DOMAINS[compact_slug])}"
        )


def quote_holders_in_compact(comp: dict[str, Any]):
    """Yield (label, holder_dict) for every dict carrying a verbatim_quote."""
    for key in ("summary_quote", "commission_fees", "domain_notice"):
        value = comp.get(key)
        if isinstance(value, dict) and "verbatim_quote" in value:
            yield f"compacts[{comp['slug']}].{key}", value
    for i, req in enumerate(comp.get("core_requirements", [])):
        if isinstance(req, dict) and "verbatim_quote" in req:
            yield f"compacts[{comp['slug']}].core_requirements[{i}]", req


def print_summary_table(compacts: list[dict[str, Any]], records: list[dict[str, Any]]) -> None:
    print("\nFOUR-STATUS SUMMARY (six compacts x 51 jurisdictions = 306 rows)")
    header = f"{'compact':<12} {'active':>7} {'implement':>9} {'pending':>8} {'not_mem':>8} {'matrix':>7} {'+terr':>6} {'official':>9} {'match':>6}"
    print(header)
    print("-" * len(header))
    by_slug = {c["slug"]: c for c in compacts}
    for slug in COMPACT_ORDER:
        c = by_slug[slug]
        ctr = Counter(r["status"] for r in records if r["compact_slug"] == slug)
        matrix_total = sum(ctr.values())
        terr_members = [t for t in c.get("territory_members", []) if t.get("status") in {"active", "implementing"}]
        official_total = c.get("official_member_total")
        reconciled = ctr["active"] + ctr["implementing"] + len(terr_members)
        is_match = "YES" if reconciled == official_total else "NO"
        print(
            f"{slug:<12} {ctr['active']:>7} {ctr['implementing']:>9} {ctr['pending_legislation']:>8} "
            f"{ctr['not_member']:>8} {matrix_total:>7} {len(terr_members):>6} {official_total:>9} {is_match:>6}"
        )
        if terr_members:
            desc = ", ".join(f"{t['code']}={t['status']}" for t in terr_members)
            print(f"  territory adjustment: {desc} (outside the 51-jurisdiction matrix)")
    print("  Note: PT official total = 38 active Member States + 3 Enacted Legislation; PSYPACT total = 47 enacted; IMLC total = 44 Member States + 2 US Territories (46).")
    print("  Social Work Licensure Compact operational status is implementing, so active = 0.")
    print()


class CompactIndexDataGates(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.site = load_json(DATA_DIR / "site.json")
        cls.states_payload = load_json(DATA_DIR / "states.json")
        cls.compacts_payload = load_json(DATA_DIR / "compacts.json")
        cls.matrix_payload = load_json(DATA_DIR / "compact-states.json")
        cls.changes_payload = load_json(DATA_DIR / "changes.json")
        cls.gaps_payload = load_json(DATA_DIR / "data-gaps.json")
        cls.manifest_payload = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        cls.manifest = cls.manifest_payload.get("files", {})
        cls.states = cls.states_payload["states"]
        cls.compacts = cls.compacts_payload["compacts"]
        cls.records = cls.matrix_payload["records"]
        cls.changes = cls.changes_payload["changes"]
        cls.gaps = cls.gaps_payload["gaps"]

    # ------------------------------------------------------------------
    # 0. Site metadata and file shape
    # ------------------------------------------------------------------
    def test_00_site_metadata_and_payload_shapes(self) -> None:
        self.assertEqual(self.site["brand"], "Compact Index")
        self.assertEqual(self.site["site_url"], "https://compactindex.org")
        self.assertIs(self.site["site_url_is_placeholder"], True)
        self.assertEqual(self.site["build_version"], "v0.1.0")
        self.assertEqual(self.site["data_as_of"], "2026-12-15")
        self.assertIn("positioning", self.site)
        self.assertIn("monetization", self.site)
        self.assertEqual(self.site["monetization"]["status"], "placeholder")
        self.assertEqual(self.states_payload["count"], 51)
        self.assertEqual(self.matrix_payload["count"], 306)
        self.assertEqual(self.matrix_payload["data_as_of"], "2026-12-15")
        self.assertEqual(self.compacts_payload["data_as_of"], "2026-12-15")
        self.assertEqual(self.changes_payload["data_as_of"], "2026-12-15")
        self.assertEqual(self.gaps_payload["data_as_of"], "2026-12-15")

    # ------------------------------------------------------------------
    # 1. 51 jurisdictions: exactly 50 states + DC, unique code/slug
    # ------------------------------------------------------------------
    def test_01_states_51_jurisdiction_integrity(self) -> None:
        self.assertEqual(len(self.states), 51)
        self.assertEqual(len({s["code"] for s in self.states}), 51, "state codes must be unique")
        self.assertEqual(len({s["slug"] for s in self.states}), 51, "state slugs must be unique")
        self.assertEqual(len({s["name"] for s in self.states}), 51, "state names must be unique")
        self.assertEqual(sum(1 for s in self.states if s["type"] == "state"), 50)
        self.assertEqual(sum(1 for s in self.states if s["type"] == "district"), 1)
        self.assertEqual([s["code"] for s in self.states if s["type"] == "district"], ["DC"])
        self.assertEqual({s["code"] for s in self.states if s["type"] == "state"}, set(fetch_official_states()) - {"DC"})
        for s in self.states:
            self.assertRegex(s["code"], r"^[A-Z]{2}$")
            self.assertRegex(s["slug"], r"^[a-z]+(?:-[a-z]+)*$")
            self.assertTrue(s["name"].strip())
            self.assertIn(s["region"], {"Northeast", "Midwest", "South", "West"})
            self.assertIn(s["type"], {"state", "district"})

    # ------------------------------------------------------------------
    # 2. 306 matrix: 6 x 51, no duplicates/missing, valid status
    # ------------------------------------------------------------------
    def test_02_matrix_306_integrity(self) -> None:
        self.assertEqual(len(self.records), 306)
        codes = {s["code"] for s in self.states}
        slugs = {c["slug"] for c in self.compacts}
        self.assertEqual(slugs, set(COMPACT_ORDER))
        pairs = [(r["compact_slug"], r["state_code"]) for r in self.records]
        self.assertEqual(len(set(pairs)), 306, "compact_slug + state_code must be unique")
        self.assertEqual(set(pairs), {(slug, code) for slug in slugs for code in codes})
        validate_status_vocabulary(self.records)
        for slug in COMPACT_ORDER:
            rows = [r for r in self.records if r["compact_slug"] == slug]
            self.assertEqual(len(rows), 51, f"{slug} must have exactly 51 rows")
            self.assertEqual({r["state_code"] for r in rows}, codes)
        # field types and state mirroring
        state_by_code = {s["code"]: s for s in self.states}
        for i, r in enumerate(self.records):
            ctx = f"record #{i} {r['compact_slug']}/{r['state_code']}"
            self.assertIn(r["compact_slug"], slugs, ctx)
            self.assertIn(r["state_code"], codes, ctx)
            self.assertEqual(r["state_slug"], state_by_code[r["state_code"]]["slug"], ctx)
            self.assertEqual(r["state_name"], state_by_code[r["state_code"]]["name"], ctx)
            self.assertIn(r["status"], VALID_STATUSES, ctx)
            self.assertTrue(r["special_role"] is None or (isinstance(r["special_role"], str) and r["special_role"].strip()), ctx)
            for key in ("effective_date", "enacted_date"):
                val = r[key]
                self.assertTrue(val is None or (isinstance(val, str) and ISO_DATE_RE.match(val)), f"{ctx}: {key}={val!r}")
            fee = r["state_fee_usd"]
            self.assertTrue(fee is None or (isinstance(fee, (int, float)) and not isinstance(fee, bool) and fee >= 0), f"{ctx}: fee={fee!r}")
            self.assertTrue(isinstance(r["note"], str) and r["note"].strip(), f"{ctx}: empty note")
            evd = r["evidence"]
            for key in ("source_url", "raw_file", "verbatim_quote", "evidence_kind", "checked_at"):
                self.assertIn(key, evd, f"{ctx}: evidence missing {key}")
            self.assertIn(evd["evidence_kind"], VALID_EVIDENCE_KINDS, ctx)
            self.assertEqual(evd["checked_at"], "2026-12-15", ctx)
            self.assertTrue(evd["verbatim_quote"].strip(), f"{ctx}: empty evidence quote")
            if r["status"] == "not_member":
                self.assertEqual(evd["evidence_kind"], "absence_from_official_list", f"{ctx}: not_member must use absence evidence")
            else:
                self.assertIn(evd["evidence_kind"], {"explicit_state_entry", "official_table_row"}, f"{ctx}: wrong evidence kind")

    # ------------------------------------------------------------------
    # 3. Official domain whitelist (https only, no third-party hosts)
    # ------------------------------------------------------------------
    def test_03_official_domain_whitelist(self) -> None:
        self.assertEqual({c["slug"] for c in self.compacts}, set(COMPACT_ORDER))
        for c in self.compacts:
            slug = c["slug"]
            for key in ("official_home_url", "official_map_url"):
                validate_url_for_compact(c[key], slug)
            for label, holder in quote_holders_in_compact(c):
                self.assertTrue(holder.get("source_url"), f"{label}: missing source_url")
                validate_url_for_compact(holder["source_url"], slug)
        for i, r in enumerate(self.records):
            slug = r["compact_slug"]
            for key in ("evidence", "fee_evidence", "date_evidence"):
                holder = r.get(key)
                if holder:
                    self.assertTrue(holder.get("source_url"), f"record #{i} {slug}: {key} missing source_url")
                    validate_url_for_compact(holder["source_url"], slug)
        for ch in self.changes:
            validate_url_for_compact(ch["source_url"], ch["compact_slug"])
        # Manifest canonical URLs must also be official; final_url may be an embedded renderer.
        for raw_file, meta in self.manifest.items():
            self.assertIn("url", meta, raw_file)
            validate_url_for_compact(meta["url"], meta["compact"])
        # Explicitly forbid the known impostor IMLC domain and common second-hand domains.
        all_urls = []
        for c in self.compacts:
            all_urls.extend([c["official_home_url"], c["official_map_url"]])
            all_urls.extend(h["source_url"] for _, h in quote_holders_in_compact(c))
        for r in self.records:
            all_urls.extend(r[k]["source_url"] for k in ("evidence", "fee_evidence", "date_evidence") if r.get(k))
        all_urls.extend(ch["source_url"] for ch in self.changes)
        for url in all_urls:
            host = (urlparse(url).hostname or "").lower()
            self.assertFalse(host == "imlcc.org" or host.endswith(".imlcc.org"), f"impostor IMLC domain: {url}")
            for bad in ("wikipedia.org", "reddit.com", "indeed.com", "glassdoor.com", "facebook.com", "youtube.com", "linkedin.com"):
                self.assertNotIn(bad, host, f"third-party domain used as source: {url}")

    # ------------------------------------------------------------------
    # 4. Verbatim quote gate + manifest/raw integrity
    # ------------------------------------------------------------------
    def test_04_verbatim_quotes_and_raw_manifest(self) -> None:
        report = verify_quotes.verify_all(data_dir=DATA_DIR, raw_dir=RAW_DIR, manifest_path=MANIFEST_PATH)
        self.assertTrue(report["manifest_ok"], "manifest.json missing or empty")
        self.assertGreater(report["total"], 0)
        self.assertEqual(report["mismatched"], 0, f"quote mismatches: {report['failures'][:5]}")
        self.assertEqual(report["matched"], report["total"])
        self.assertGreaterEqual(report["files"]["compact-states.json"], 306, "one or more state rows lack a verbatim quote")
        self.assertGreaterEqual(report["files"]["compacts.json"], 35, "too few compact-level quotes verified")
        self.assertGreaterEqual(report["files"]["changes.json"], 8, "changes log needs at least 8 verified quotes")
        self.assertEqual(report["raw_file_count"], len(fetch_official.SOURCES))
        # Every raw file must exist in manifest, be at least 200 chars, and carry a matching SHA-256.
        referenced = set()
        for p in sorted(DATA_DIR.glob("*.json")):
            payload = load_json(p)
            for _, holder in verify_quotes.iter_quotes(payload):
                referenced.add(holder["raw_file"])
        for raw_file in sorted(referenced):
            self.assertIn(raw_file, self.manifest, f"{raw_file} not in manifest")
            path = RAW_DIR / raw_file
            self.assertTrue(path.exists(), f"missing raw archive {raw_file}")
            text = path.read_bytes().decode("utf-8")
            self.assertGreaterEqual(len(text.strip()), 200, f"{raw_file} is shorter than 200 chars")
            meta = self.manifest[raw_file]
            self.assertEqual(meta["text_length"], len(text), f"{raw_file}: manifest text_length mismatch")
            self.assertEqual(meta["sha256"], __import__("hashlib").sha256(text.encode("utf-8")).hexdigest(), f"{raw_file}: sha256 mismatch")
        for raw_file, meta in self.manifest.items():
            self.assertTrue((RAW_DIR / raw_file).exists(), f"manifest lists missing file {raw_file}")
            self.assertGreaterEqual(meta["text_length"], 200, f"{raw_file} manifest length < 200")
        # changes.json and gaps metadata
        self.assertGreaterEqual(len(self.changes), 8)
        self.assertEqual(len({c["id"] for c in self.changes}), len(self.changes))
        self.assertEqual({c["compact_slug"] for c in self.changes}, set(COMPACT_ORDER), "changes should cover all 6 compacts")
        self.assertGreaterEqual(len(self.gaps), 10)
        for g in self.gaps:
            for key in ("id", "compact_slug", "field", "issue", "checked_urls", "resolution"):
                self.assertTrue(g.get(key), f"gap entry missing {key}: {g}")
            self.assertIsInstance(g["checked_urls"], list)
            self.assertTrue(g["checked_urls"], "gap must list checked URLs")
            for u in g["checked_urls"]:
                self.assertTrue(u.startswith("https://"), f"gap URL must be https: {u}")

    # ------------------------------------------------------------------
    # 5. Logic consistency + four-state summary reconciliation
    # ------------------------------------------------------------------
    def test_05_logic_consistency_and_summary_table(self) -> None:
        by_slug = {c["slug"]: c for c in self.compacts}
        self.assertEqual(len(self.compacts), 6)
        self.assertEqual(set(by_slug), set(COMPACT_ORDER))
        for c in self.compacts:
            slug = c["slug"]
            rows = [r for r in self.records if r["compact_slug"] == slug]
            self.assertEqual(len(rows), 51)
            ctr = Counter(r["status"] for r in rows)
            exp = EXPECTED_COUNTS[slug]
            for status in VALID_STATUSES:
                self.assertEqual(ctr[status], exp[status], f"{slug}: {status} count mismatch")
            self.assertEqual(sum(ctr.values()), 51)
            self.assertIn(c["compact_operational_status"], {"active", "implementing"})
            # implementing compact cannot contain active rows
            if c["compact_operational_status"] == "implementing":
                self.assertEqual(ctr["active"], 0, f"{slug} is implementing and must not contain active rows")
            # official total reconciliation using territory members outside the 51 matrix
            terr = c.get("territory_members", [])
            terr_member_count = sum(1 for t in terr if t.get("status") in {"active", "implementing"})
            self.assertEqual(ctr["active"] + ctr["implementing"] + terr_member_count, c["official_member_total"], f"{slug}: official total mismatch")
            self.assertEqual(terr_member_count, exp["territories"], f"{slug}: territory count mismatch")
            self.assertEqual(c["official_member_total"], exp["official_total"], f"{slug}: expected official total mismatch")
            self.assertTrue(c.get("territories_note", "").strip(), f"{slug}: missing territories_note")
            self.assertTrue(c.get("official_member_basis", "").strip(), f"{slug}: missing official_member_basis")
            # territory members must be outside the 51-jurisdiction codes
            matrix_codes = {s["code"] for s in self.states}
            for t in terr:
                self.assertNotIn(t["code"], matrix_codes, f"{slug}: territory code overlaps matrix")
                self.assertIn(t["status"], {"active", "implementing"})
            # special-role expectations that exist in official data
            if slug == "imlc":
                for r in rows:
                    if r["state_code"] in {"HI", "VT"}:
                        self.assertEqual(r["status"], "active")
                        self.assertEqual(r["special_role"], "non_spl_member")
            if slug == "social-work":
                for r in rows:
                    if r["state_code"] in {"NM", "SC"}:
                        self.assertEqual(r["status"], "implementing")
                        self.assertEqual(r["special_role"], "enacted_with_material_changes")
            if slug == "pt":
                fee_rows = [r for r in rows if r["status"] == "active"]
                self.assertTrue(all(isinstance(r["state_fee_usd"], (int, float)) for r in fee_rows), "all active PT rows need numeric state_fee_usd")
                self.assertTrue(all(r["state_fee_usd"] is None for r in rows if r["status"] != "active"), "non-active PT rows should not carry a fee")
            if slug == "counseling":
                live = [r for r in rows if r["status"] == "active"]
                self.assertTrue(all(isinstance(r["state_fee_usd"], (int, float)) for r in live))
        print_summary_table(self.compacts, self.records)

    # ------------------------------------------------------------------
    # 6. Zero Chinese / zero internal jargon in user-facing note/summary
    # ------------------------------------------------------------------
    def test_06_language_and_no_internal_jargon(self) -> None:
        texts: list[tuple[str, str]] = []
        for c in self.compacts:
            slug = c["slug"]
            texts.append((f"{slug}.commission_fees.note", c["commission_fees"].get("note", "")))
            texts.append((f"{slug}.territories_note", c.get("territories_note", "")))
            texts.append((f"{slug}.official_member_basis", c.get("official_member_basis", "")))
            for i, req in enumerate(c.get("core_requirements", [])):
                texts.append((f"{slug}.core_requirements[{i}].summary", req.get("summary", "")))
        for r in self.records:
            texts.append((f"{r['compact_slug']}/{r['state_code']}.note", r.get("note", "")))
        for ch in self.changes:
            texts.append((f"change.{ch['id']}.title", ch.get("title", "")))
            texts.append((f"change.{ch['id']}.summary", ch.get("summary", "")))
        for label, text in texts:
            self.assertIsInstance(text, str, label)
            self.assertTrue(text.strip(), f"{label}: empty user-facing text")
            self.assertIsNone(CJK_RE.search(text), f"CJK characters leaked into {label}: {text!r}")
            self.assertIsNone(FORBIDDEN_TERMS_RE.search(text), f"internal jargon leaked into {label}: {text!r}")
            # English-only user-facing copy: reject any non-ASCII character.
            non_ascii = sorted({ch for ch in text if ord(ch) > 127})
            self.assertFalse(non_ascii, f"non-ASCII characters in {label}: {non_ascii}")

    # ------------------------------------------------------------------
    # 7. Reverse validation: illegal status must make the gate fail
    # ------------------------------------------------------------------
    def test_07_reverse_illegal_status_is_rejected_in_memory(self) -> None:
        # First confirm the real workspace passes.
        validate_status_vocabulary(self.records)
        bad = copy.deepcopy(self.records)
        self.assertEqual(bad[0]["status"], "active")
        bad[0]["status"] = "observer"
        with self.assertRaises(DataGateError) as ctx:
            validate_status_vocabulary(bad)
        self.assertIn("illegal status", str(ctx.exception))
        # Real workspace is still green after the in-memory mutation.
        validate_status_vocabulary(self.records)

    # ------------------------------------------------------------------
    # 8. Reverse validation: tampered quote must make verify_quotes.py fail
    # ------------------------------------------------------------------
    def test_08_reverse_tampered_quote_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_data = Path(tmp) / "data"
            shutil.copytree(DATA_DIR, tmp_data)
            target = tmp_data / "compact-states.json"
            payload = json.loads(target.read_text(encoding="utf-8"))
            payload["records"][0]["evidence"]["verbatim_quote"] += " (tampered quote)"
            target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(TOOLS_DIR / "verify_quotes.py"), "--data-dir", str(tmp_data), "--quiet"],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertNotEqual(proc.returncode, 0, "verify_quotes.py must fail on a tampered quote")
            combined = proc.stdout + proc.stderr
            self.assertIn("MISMATCHED=1", combined, combined[:500])
            self.assertIn("FAILURES", combined)
            report = verify_quotes.verify_all(data_dir=tmp_data, raw_dir=RAW_DIR, manifest_path=MANIFEST_PATH)
            self.assertEqual(report["mismatched"], 1)
            self.assertEqual(report["matched"], report["total"] - 1)
        # Real workspace remains green after the reverse test.
        report = verify_quotes.verify_all(data_dir=DATA_DIR, raw_dir=RAW_DIR, manifest_path=MANIFEST_PATH)
        self.assertEqual(report["mismatched"], 0)
        self.assertEqual(report["matched"], report["total"])


def fetch_official_states() -> list[str]:
    """Canonical 50 state codes + DC (kept local so the gate does not trust data/states.json)."""
    return """AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY
              NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC""".split()


if __name__ == "__main__":
    print("Compact Index hard data gates")
    print(f"Data dir: {DATA_DIR}")
    print(f"Raw archive: {RAW_DIR}")
    print(f"Manifest: {MANIFEST_PATH}")
    unittest.main(verbosity=2)
