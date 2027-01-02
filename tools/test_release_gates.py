#!/usr/bin/env python3
"""Release-bundle, metadata and marketing-script gates for Compact Index Task 04.

Pure Python unittest (standard library; optional PyYAML deep-checks YAML files
when available). Runs after:
    python site/build.py
    python tools/build_release_bundle.py
"""

from __future__ import annotations

import csv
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
TOOLS_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DATA_OUT = ROOT / "site" / "dist" / "assets" / "data"
DISTRIBUTION = ROOT / "distribution"
BUNDLE_DIR = ROOT / ".tmp" / "release-v0.1.0"
MARKETING = ROOT / "marketing" / "wave1-search-carousel-scripts.md"

sys.path.insert(0, str(TOOLS_DIR))
import build_release_bundle as bundle  # noqa: E402

try:  # optional deep validation; manual checks below still enforce structure
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def frontmatter(text: str) -> str:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise AssertionError("missing opening YAML frontmatter delimiter")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration as exc:
        raise AssertionError("missing closing YAML frontmatter delimiter") from exc
    return "\n".join(lines[1:end])


class ReleaseGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.compacts = load_json(DATA_DIR / "compacts.json")["compacts"]
        cls.records = load_json(DATA_DIR / "compact-states.json")["records"]
        cls.changes = load_json(DATA_DIR / "changes.json")["changes"]
        cls.endorsements = load_json(DATA_DIR / "endorsements.json")["records"]

    def compact(self, slug: str) -> dict:
        return next(c for c in self.compacts if c["slug"] == slug)

    def endorsement(self, state: str, slug: str) -> dict:
        return next(e for e in self.endorsements if e["state_code"] == state and e["compact_slug"] == slug)

    # ------------------------------------------------------------------
    # 1. distribution/ metadata and templates
    # ------------------------------------------------------------------
    def test_01_distribution_templates_and_metadata(self) -> None:
        required = [
            "LICENSE-CC-BY-4.0.txt",
            "CITATION.cff",
            "zenodo.json",
            "huggingface/README.md",
            "kaggle/dataset-metadata.json",
            "PUBLISHING-CHECKLIST.md",
        ]
        for rel in required:
            path = DISTRIBUTION / rel
            self.assertTrue(path.is_file(), f"distribution/{rel} is missing")
            self.assertGreater(path.stat().st_size, 40, f"distribution/{rel} looks empty")

        # All distribution templates stay English-only and free of internal workflow tokens.
        violations = bundle.audit_public_tree(DISTRIBUTION)
        self.assertEqual(
            violations,
            [],
            "distribution copy violations: " + "; ".join(f"{v['file']}:{v['match']!r}" for v in violations[:5]),
        )
        for path in DISTRIBUTION.rglob("*"):
            if path.is_file() and path.suffix.lower() in bundle.TEXT_SUFFIXES:
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"10\.\d{4,9}/zenodo\.\d+", f"{path.name}: contains a fabricated Zenodo DOI")

        # LICENSE
        license_text = (DISTRIBUTION / "LICENSE-CC-BY-4.0.txt").read_text(encoding="utf-8")
        self.assertIn("Creative Commons Attribution 4.0 International", license_text)
        self.assertIn("CC BY 4.0", license_text)
        self.assertIn("https://creativecommons.org/licenses/by/4.0/", license_text)
        self.assertIn("Compact Index", license_text)

        # Zenodo deposit metadata
        zenodo = load_json(DISTRIBUTION / "zenodo.json")
        self.assertEqual(zenodo["upload_type"], "dataset")
        self.assertEqual(zenodo["license"], "cc-by-4.0")
        self.assertEqual(zenodo["version"], "0.1.0")
        self.assertEqual(zenodo["publication_date"], "2027-01-01")
        self.assertTrue(zenodo["title"].strip())
        self.assertIn("306", zenodo["description"])
        self.assertIn("26", zenodo["description"])
        self.assertIn("Texas", zenodo["description"])
        self.assertGreaterEqual(len(zenodo["creators"]), 1)
        self.assertGreaterEqual(len(zenodo["keywords"]), 5)
        notes = zenodo["notes"]
        for host in ("nursecompact.com", "psypact.gov", "counselingcompact.gov", "swcompact.org", "ptcompact.org", "imlcc.com"):
            self.assertIn(host, notes, f"zenodo notes missing official source {host}")
        for state in ("California", "New York", "Florida", "Illinois", "Massachusetts", "Texas"):
            self.assertIn(state, notes, f"zenodo notes missing state board source {state}")
        self.assertNotIn("doi", {k.lower() for k in zenodo.keys()}, "zenodo.json must not carry a fake DOI")

        # Kaggle metadata
        kaggle = load_json(DISTRIBUTION / "kaggle" / "dataset-metadata.json")
        self.assertEqual(kaggle["id"], "<your-kaggle-username>/us-interstate-licensure-compacts")
        self.assertTrue(kaggle["title"].strip())
        self.assertTrue(kaggle["subtitle"].strip())
        self.assertLessEqual(len(kaggle["subtitle"]), 80)
        self.assertIn("306", kaggle["description"])
        self.assertEqual(kaggle["licenses"], [{"name": "CC-BY-4.0"}])
        self.assertGreaterEqual(len(kaggle["keywords"]), 5)

        # CITATION.cff
        cff_text = (DISTRIBUTION / "CITATION.cff").read_text(encoding="utf-8")
        self.assertNotIn("\t", cff_text)
        for line in (
            "cff-version: 1.2.0",
            "type: dataset",
            "version: 0.1.0",
            "date-released: 2027-01-01",
            "license: CC-BY-4.0",
            "authors:",
        ):
            self.assertIn(line, cff_text)
        if yaml is not None:
            cff = yaml.safe_load(cff_text)
            self.assertIsInstance(cff, dict)
            self.assertEqual(cff["cff-version"], "1.2.0")
            self.assertEqual(str(cff["date-released"]), "2027-01-01")
            self.assertEqual(cff["version"], "0.1.0")
            self.assertEqual(cff["license"], "CC-BY-4.0")
            self.assertEqual(cff["type"], "dataset")
            self.assertTrue(cff["authors"])

        # Hugging Face Dataset Card frontmatter + body
        hf_text = (DISTRIBUTION / "huggingface" / "README.md").read_text(encoding="utf-8")
        fm = frontmatter(hf_text)
        self.assertNotIn("\t", fm)
        for needle in (
            "license: cc-by-4.0",
            "- en",
            "pretty_name:",
            "size_categories:",
            "- n<1K",
            "tags:",
            "configs:",
            "data_files:",
            "path: compact-states.csv",
            "path: endorsements.csv",
        ):
            self.assertIn(needle, fm)
        if yaml is not None:
            parsed = yaml.safe_load(fm)
            self.assertIsInstance(parsed, dict)
            self.assertEqual(parsed["license"], "cc-by-4.0")
            self.assertEqual(parsed["language"], ["en"])
            self.assertEqual(parsed["size_categories"], ["n<1K"])
            self.assertEqual(parsed["pretty_name"], "Compact Index — U.S. Interstate Health-Profession Licensure Compacts")
            configs = parsed["configs"]
            self.assertTrue(isinstance(configs, list) and configs)
            paths = [item["path"] for cfg in configs for item in cfg["data_files"]]
            self.assertEqual(paths, ["compact-states.csv", "endorsements.csv"])
        for term in ("active", "implementing", "pending_legislation", "not_member", "CC BY 4.0", "CITATION.cff"):
            self.assertIn(term, hf_text)
        self.assertIn("https://compactindex.com/dataset/", hf_text)

        # Publishing checklist order and entity-link instructions
        checklist = (DISTRIBUTION / "PUBLISHING-CHECKLIST.md").read_text(encoding="utf-8")
        positions = [
            checklist.find("## Step 1 — GitHub Release"),
            checklist.find("## Step 2 — Zenodo DOI"),
            checklist.find("## Step 3 — Hugging Face Dataset"),
            checklist.find("## Step 4 — Kaggle Dataset"),
            checklist.find("## Step 5 — Fill entity links and rebuild"),
        ]
        self.assertTrue(all(p >= 0 for p in positions), f"checklist missing steps: {positions}")
        self.assertEqual(positions, sorted(positions), "publishing steps must appear GitHub -> Zenodo -> Hugging Face -> Kaggle")
        for needle in ("data/site.json", "COMPACT_SAME_AS_URLS", "COMPACT_DATASET_DOI_URL", "entity_links", "tools/build_release_bundle.py"):
            self.assertIn(needle, checklist)
        self.assertIn("Never invent a DOI", checklist)

        # CC BY 4.0 boundary: original compilation only; third-party excerpts and marks stay with the official bodies.
        for label, raw_text in (
            ("LICENSE-CC-BY-4.0.txt", license_text),
            ("huggingface/README.md", hf_text),
            ("bundle README.md", (BUNDLE_DIR / "README.md").read_text(encoding="utf-8") if (BUNDLE_DIR / "README.md").is_file() else bundle.root_readme(bundle.load_release_counts())),
        ):
            text = re.sub(r"\s+", " ", raw_text)
            self.assertIn("original compilation", text, f"{label}: missing original-compilation scope")
            self.assertIn("Third-party official excerpts", text, f"{label}: missing third-party rights boundary")
            self.assertIn("remain the property of their respective official commissions or state agencies", text, f"{label}: missing official ownership wording")
            self.assertIn("not licensed under Compact Index's CC BY 4.0 license", text, f"{label}: missing license-scope exclusion")
        # Public release templates and generated bundle never expose internal program labels.
        for root in (DISTRIBUTION, BUNDLE_DIR):
            if not root.is_dir():
                continue
            for path in sorted(root.rglob("*")):
                if not path.is_file():
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                self.assertNotRegex(text, r"(?i)most requested", f"{path}: contains Most requested")
                self.assertNotRegex(text, r"(?i)wave\s*1", f"{path}: contains Wave 1")

    # ------------------------------------------------------------------
    # 2. .tmp/release-v0.1.0/ structure, counts, checksums, zip
    # ------------------------------------------------------------------
    def test_02_release_bundle_structure_and_checksums(self) -> None:
        self.assertTrue(BUNDLE_DIR.is_dir(), ".tmp/release-v0.1.0 is missing; run python tools/build_release_bundle.py")
        main_files = tuple(bundle.RELEASE_DATA_FILES)
        self.assertEqual(
            main_files,
            ("compact-states.csv", "compact-states.jsonl", "compacts.json", "endorsements.csv", "endorsements.json"),
        )
        root_required = [
            *main_files,
            bundle.DATAPACKAGE_FILE,
            "LICENSE-CC-BY-4.0.txt",
            "CITATION.cff",
            "README.md",
            "SHA256SUMS.txt",
        ]
        for name in root_required:
            self.assertTrue((BUNDLE_DIR / name).is_file(), f"bundle root missing {name}")
        for name in (*main_files, bundle.DATAPACKAGE_FILE):
            self.assertTrue((BUNDLE_DIR / "huggingface" / name).is_file(), f"huggingface/ missing {name}")
            self.assertTrue((BUNDLE_DIR / "kaggle" / name).is_file(), f"kaggle/ missing {name}")
        self.assertTrue((BUNDLE_DIR / "huggingface" / "README.md").is_file())
        self.assertTrue((BUNDLE_DIR / "huggingface" / "LICENSE-CC-BY-4.0.txt").is_file())
        self.assertTrue((BUNDLE_DIR / "kaggle" / "dataset-metadata.json").is_file())
        self.assertTrue((BUNDLE_DIR / "kaggle" / "LICENSE-CC-BY-4.0.txt").is_file())
        self.assertTrue((BUNDLE_DIR / "zenodo" / "zenodo.json").is_file())
        zip_name = f"compact-index-dataset-v{bundle.RELEASE_VERSION}.zip"
        zip_path = BUNDLE_DIR / "zenodo" / zip_name
        self.assertTrue(zip_path.is_file())
        self.assertGreater(zip_path.stat().st_size, 10_000)

        # The five main data files are byte-identical to the cleaned public exports.
        for name in main_files:
            source = DATA_OUT / name
            self.assertTrue(source.is_file(), f"missing cleaned export {source}")
            expected = bundle.sha256_file(source)
            self.assertEqual(bundle.sha256_file(BUNDLE_DIR / name), expected, f"root {name} differs from cleaned export")
            self.assertEqual(bundle.sha256_file(BUNDLE_DIR / "huggingface" / name), expected)
            self.assertEqual(bundle.sha256_file(BUNDLE_DIR / "kaggle" / name), expected)

        # Record counts from the shipped CSVs/JSON.
        # Extended matrix fields: itemized state fees, bill number and official map date.
        with (BUNDLE_DIR / "compact-states.csv").open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            self.assertTrue(set(bundle.REQUIRED_MATRIX_FIELDS) <= set(reader.fieldnames or []))
            matrix_rows = list(reader)
        self.assertEqual(len(matrix_rows), 306)
        self.assertTrue(any(r.get("state_fee_breakdown") for r in matrix_rows))
        self.assertTrue(any(r.get("bill_number") for r in matrix_rows))
        self.assertTrue(any(r.get("official_map_date") for r in matrix_rows))
        breakdown_row = next(r for r in matrix_rows if r.get("state_fee_breakdown"))
        self.assertIsInstance(json.loads(breakdown_row["state_fee_breakdown"]), list)
        with (BUNDLE_DIR / "endorsements.csv").open(encoding="utf-8", newline="") as handle:
            end_rows = list(csv.DictReader(handle))
        self.assertEqual(len(end_rows), 26)
        compacts_payload = load_json(BUNDLE_DIR / "compacts.json")
        self.assertEqual(len(compacts_payload["compacts"]), 6)
        jsonl_rows = [json.loads(line) for line in (BUNDLE_DIR / "compact-states.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(jsonl_rows), 306)
        self.assertEqual(load_json(BUNDLE_DIR / "endorsements.json")["count"], 26)

        # Release datapackage.json: same bytes in root/huggingface/kaggle/zip, no checker.json,
        # and every shipped resource exists everywhere with matching byte sizes.
        dp_root = (BUNDLE_DIR / bundle.DATAPACKAGE_FILE).read_bytes()
        dp_hf = (BUNDLE_DIR / "huggingface" / bundle.DATAPACKAGE_FILE).read_bytes()
        dp_kaggle = (BUNDLE_DIR / "kaggle" / bundle.DATAPACKAGE_FILE).read_bytes()
        self.assertEqual(dp_root, dp_hf)
        self.assertEqual(dp_root, dp_kaggle)
        dp = json.loads(dp_root.decode("utf-8"))
        dp_schema_names = [f.get("name") for f in dp["schema"]["fields"]]
        for field_name in bundle.REQUIRED_MATRIX_FIELDS:
            self.assertIn(field_name, dp_schema_names)
        self.assertEqual(dp["version"], "0.1.0")
        self.assertIn("306", dp["description"])
        self.assertIn("26", dp["description"])
        self.assertIn("Texas", dp["description"])
        self.assertIn("state board licensing", dp["description"])
        self.assertNotIn("checker.json", dp_root.decode("utf-8"))
        resources = dp["resources"]
        self.assertEqual(len(resources), 5)
        paths = [r["path"] for r in resources]
        self.assertEqual(set(paths), set(main_files))
        self.assertNotIn("checker.json", paths)

        # SHA256SUMS.txt: one valid entry per root payload file, all matching disk.
        checksum_text = (BUNDLE_DIR / "SHA256SUMS.txt").read_text(encoding="utf-8")
        lines = [ln for ln in checksum_text.splitlines() if ln.strip()]
        entries: dict[str, str] = {}
        for line in lines:
            match = bundle.CHECKSUM_LINE_RE.match(line)
            self.assertIsNotNone(match, f"malformed checksum line: {line!r}")
            assert match is not None
            entries[match.group(2).strip()] = match.group(1).lower()
        expected_names = set(main_files) | {bundle.DATAPACKAGE_FILE, "LICENSE-CC-BY-4.0.txt", "CITATION.cff", "README.md"}
        self.assertEqual(set(entries.keys()), expected_names)
        self.assertEqual(len(entries), 9)
        ok, errors = bundle.verify_sha256sums(BUNDLE_DIR)
        self.assertTrue(ok, f"checksum verification failed: {errors}")

        # Zenodo archive contains all five main files, the release datapackage and supporting files.
        with zipfile.ZipFile(zip_path) as zf:
            names = set(zf.namelist())
            for name in (*main_files, bundle.DATAPACKAGE_FILE):
                self.assertIn(name, names, f"{zip_name} missing {name}")
            for name in ("LICENSE-CC-BY-4.0.txt", "CITATION.cff", "README.md", "SHA256SUMS.txt"):
                self.assertIn(name, names, f"{zip_name} missing {name}")
            self.assertEqual(zf.read(bundle.DATAPACKAGE_FILE), dp_root, "zip datapackage.json differs")
            for resource in resources:
                path = resource["path"]
                expected_bytes = (DATA_OUT / path).stat().st_size
                self.assertEqual(resource["bytes"], expected_bytes, f"datapackage bytes mismatch for {path}")
                self.assertTrue((BUNDLE_DIR / path).is_file())
                self.assertEqual((BUNDLE_DIR / path).stat().st_size, resource["bytes"])
                self.assertTrue((BUNDLE_DIR / "huggingface" / path).is_file())
                self.assertEqual((BUNDLE_DIR / "huggingface" / path).stat().st_size, resource["bytes"])
                self.assertTrue((BUNDLE_DIR / "kaggle" / path).is_file())
                self.assertEqual((BUNDLE_DIR / "kaggle" / path).stat().st_size, resource["bytes"])
                self.assertIn(path, names, f"{zip_name} missing resource {path}")
                self.assertEqual(zf.getinfo(path).file_size, resource["bytes"], f"zip {path} bytes mismatch")
            self.assertIsNone(zf.testzip(), "zip archive failed CRC check")

    # ------------------------------------------------------------------
    # 3. Public release copy hygiene
    # ------------------------------------------------------------------
    def test_03_public_bundle_clean(self) -> None:
        violations = bundle.audit_public_tree(BUNDLE_DIR)
        self.assertEqual(
            violations,
            [],
            "public release bundle violations: " + "; ".join(f"{v['file']}:{v['kind']}={v['match']!r}" for v in violations[:6]),
        )
        for path in sorted(BUNDLE_DIR.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in bundle.TEXT_SUFFIXES:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            self.assertNotRegex(text, r"(?i)\braw_file\b", f"{path.relative_to(BUNDLE_DIR)} exposes raw_file")
            self.assertNotRegex(text, r"(?i)\bevidence_kind\b", f"{path.relative_to(BUNDLE_DIR)} exposes evidence_kind")
            self.assertNotRegex(text, r"(?i)\babsence_from_official_list\b", f"{path.relative_to(BUNDLE_DIR)} exposes absence_from_official_list")
            self.assertNotRegex(text, r"(?i)imlcc\.org", f"{path.relative_to(BUNDLE_DIR)} references impostor domain")

    # ------------------------------------------------------------------
    # 4. Marketing search-flow scripts grounded in data/*.json
    # ------------------------------------------------------------------
    def test_04_marketing_scripts_and_fact_consistency(self) -> None:
        self.assertTrue(MARKETING.is_file(), "marketing/wave1-search-carousel-scripts.md is missing")
        text = MARKETING.read_text(encoding="utf-8")
        self.assertGreater(len(text), 6000, "marketing script pack looks too short")

        posts = re.findall(r"^## Post 0[1-5] — .+$", text, re.M)
        self.assertEqual(len(posts), 5, f"expected exactly 5 post scripts, found {len(posts)}")
        for post_no in range(1, 6):
            self.assertIn(f"## Post 0{post_no} — ", text)
        modules = (
            "### Target Search Queries",
            "### 3-Second Cover Hook",
            "### Slide-by-Slide Carousel Copy",
            "### Caption & Search Keywords",
            "### Pinned Comment CTA",
            "### 3–4 Hour Validation Rule",
        )
        for module in modules:
            self.assertEqual(text.count(module), 5, f"module {module!r} should appear once per post")

        # Audience-facing scripts before the bilingual ops notes contain no CJK characters.
        marker = "## Bilingual Ops Notes"
        self.assertIn(marker, text)
        scripts_part = text.split(marker, 1)[0]
        self.assertIsNone(bundle.CJK_RE.search(scripts_part), "CJK characters found in audience-facing script copy")
        for tactic in ("paid ads", "save rate"):
            self.assertIn(tactic, scripts_part.lower())

        # ---- compute facts from data/*.json and assert the scripts match ----
        nlc_records = [r for r in self.records if r["compact_slug"] == "nlc"]
        nlc_active = sum(1 for r in nlc_records if r["status"] == "active")
        nlc_comp = self.compact("nlc")
        self.assertEqual(nlc_active, 40)
        self.assertEqual(nlc_comp["official_member_total"], 43)
        self.assertIn("40 active", scripts_part)
        self.assertIn("43 jurisdictions", scripts_part)

        ca_nlc = self.endorsement("CA", "nlc")
        self.assertEqual(ca_nlc["board_name"], "California Board of Registered Nursing")
        self.assertEqual(ca_nlc["application_fee_usd"], 350)
        self.assertIn("$350", scripts_part)
        self.assertIn("$49", scripts_part)
        self.assertIn("Live Scan", scripts_part)
        self.assertIn("fingerprint card", scripts_part.lower())
        self.assertIn("not an nlc state", scripts_part.lower())
        ca_nlc_record = next(r for r in self.records if r["compact_slug"] == "nlc" and r["state_code"] == "CA")
        self.assertEqual(ca_nlc_record["status"], "not_member")

        psy_comp = self.compact("psypact")
        self.assertEqual(psy_comp["official_member_total"], 47)
        m = re.search(r"(\d+)\s+enacted\s+and\s+(\d+)\s+effective", psy_comp["territories_note"])
        self.assertIsNotNone(m, "psypact territories_note no longer states enacted/effective totals")
        assert m is not None
        psy_enacted, psy_effective = int(m.group(1)), int(m.group(2))
        self.assertEqual((psy_enacted, psy_effective), (47, 44))
        self.assertIn(f"{psy_enacted} enacted", scripts_part)
        self.assertIn(f"{psy_effective} effective", scripts_part)
        self.assertIn("Northern Mariana Islands", scripts_part)

        ny_psy = self.endorsement("NY", "psypact")
        self.assertEqual(ny_psy["application_fee_usd"], 294)
        self.assertIn("$294", scripts_part)
        self.assertIn("New York State Board for Psychology", scripts_part)
        ny_psypact_change = next(c for c in self.changes if "New York enacts PSYPACT" in c["title"])
        self.assertEqual(ny_psypact_change["date"], "2026-11-20")
        self.assertIn("November 20, 2026", scripts_part)
        self.assertIn("effective date", scripts_part.lower())
        psy_fee = psy_comp["commission_fees"]
        self.assertEqual(psy_fee["application_fee_usd"], 200)
        self.assertEqual(psy_fee["annual_renewal_usd"], 75)
        self.assertIn("$200", scripts_part)
        self.assertIn("$75", scripts_part)
        self.assertIn("$125", scripts_part)
        self.assertIn("January 1, 2027", scripts_part)
        self.assertIn("Florida", scripts_part)
        self.assertIn("/compacts/psypact/new-york/", scripts_part)
        self.assertIn("/pricing/", scripts_part)

        coun_records = [r for r in self.records if r["compact_slug"] == "counseling"]
        c_active = sum(1 for r in coun_records if r["status"] == "active")
        c_impl = sum(1 for r in coun_records if r["status"] == "implementing")
        self.assertEqual((c_active, c_impl), (11, 29))
        c_fee = self.compact("counseling")["commission_fees"]
        self.assertEqual(c_fee["administrative_fee_usd"], 30)
        self.assertEqual(c_fee["live_state_total_fee_range_usd"], [30, 280])
        self.assertIn(f"{c_active} active", scripts_part)
        self.assertIn(f"{c_impl} implementing", scripts_part)
        self.assertIn("$30", scripts_part)
        self.assertIn("$280", scripts_part)
        self.assertIn("Texas", scripts_part)
        self.assertIn("Colorado", scripts_part)
        self.assertIn("/compacts/counseling/", scripts_part)
        self.assertIn("/tools/checker/", scripts_part)

        sw_records = [r for r in self.records if r["compact_slug"] == "social-work"]
        sw_active = sum(1 for r in sw_records if r["status"] == "active")
        sw_impl = sum(1 for r in sw_records if r["status"] == "implementing")
        self.assertEqual((sw_active, sw_impl), (0, 35))
        self.assertIn("Spring 2027", self.compact("social-work")["commission_fees"]["note"])
        self.assertIn(f"{sw_active} active", scripts_part)
        self.assertIn(f"{sw_impl} implementing", scripts_part)
        self.assertIn("Spring 2027", scripts_part)
        ca_sw = self.endorsement("CA", "social-work")
        fl_sw = self.endorsement("FL", "social-work")
        il_sw = self.endorsement("IL", "social-work")
        self.assertEqual((ca_sw["application_fee_usd"], fl_sw["application_fee_usd"], il_sw["application_fee_usd"]), (125, 100, 200))
        for fee in ("$125", "$100", "$200"):
            self.assertIn(fee, scripts_part)
        self.assertIn("/compacts/social-work/", scripts_part)
        self.assertIn("/pricing/", scripts_part)

        imlc_records = [r for r in self.records if r["compact_slug"] == "imlc"]
        i_active = sum(1 for r in imlc_records if r["status"] == "active")
        imlc_comp = self.compact("imlc")
        self.assertEqual(i_active, 43)
        self.assertEqual(imlc_comp["official_member_total"], 46)
        self.assertIn("44 Member States + 2 US Territories (46 total)", imlc_comp["territories_note"])
        self.assertIn(f"{i_active} active", scripts_part)
        self.assertIn("44 Member States", scripts_part)
        self.assertIn("2 U.S. Territories", scripts_part)
        self.assertIn("46 total", scripts_part)
        self.assertEqual(imlc_comp["commission_fees"]["application_fee_usd"], 700)
        self.assertIn("$700", scripts_part)
        ca_imlc = self.endorsement("CA", "imlc")
        ny_imlc = self.endorsement("NY", "imlc")
        self.assertEqual((ca_imlc["application_fee_usd"], ny_imlc["application_fee_usd"]), (674, 735))
        self.assertIn("$674", scripts_part)
        self.assertIn("$735", scripts_part)
        self.assertIn("Hawaii", scripts_part)
        self.assertIn("Vermont", scripts_part)
        self.assertIn("non-SPL", scripts_part)
        self.assertNotIn("other non-SPL member states", scripts_part)
        self.assertNotIn("only through the IMLC", scripts_part)
        self.assertNotIn("non-SPL only", scripts_part)
        self.assertNotIn("licenses only as non-SPL", scripts_part)
        self.assertIn("Within the IMLC,", scripts_part)
        self.assertIn("Within the IMLC, Hawaii can issue a license but cannot serve as your State of Principal License", scripts_part)
        self.assertIn("same is true for Vermont", scripts_part)
        self.assertIn("independent traditional application pathway", scripts_part)
        imlc_implementing = sorted(r["state_name"] for r in imlc_records if r["status"] == "implementing")
        self.assertEqual(imlc_implementing, ["Alaska", "Rhode Island"])
        self.assertIn("IMLC implementing states", scripts_part)
        for state_name in imlc_implementing:
            self.assertIn(state_name, scripts_part)
        for code in ("HI", "VT"):
            rec = next(r for r in imlc_records if r["state_code"] == code)
            self.assertEqual(rec["status"], "active")
            self.assertEqual(rec.get("special_role"), "non_spl_member")
        self.assertIn("/compacts/imlc/", scripts_part)
        self.assertIn("/compacts/imlc/hawaii/", scripts_part)

        # All five pinned-CTA paths and validation rules present.
        self.assertGreaterEqual(scripts_part.count("/tools/checker/"), 2)
        self.assertGreaterEqual(scripts_part.count("≥ 2%") + scripts_part.count("at or above 2%"), 5)

    # ------------------------------------------------------------------
    # 5. Reverse test: tampered file in a temporary bundle copy
    # ------------------------------------------------------------------
    def test_05_reverse_tampered_file_fails_checksum(self) -> None:
        self.assertTrue(BUNDLE_DIR.is_dir())
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "release-v0.1.0"
            shutil.copytree(BUNDLE_DIR, copy_dir)
            ok, errors = bundle.verify_sha256sums(copy_dir)
            self.assertTrue(ok, f"temporary copy should start valid: {errors}")
            target = copy_dir / "compact-states.csv"
            with target.open("a", encoding="utf-8", newline="") as handle:
                handle.write("tampered-row,ZZ,ZZ,ZZ\n")
            ok2, errors2 = bundle.verify_sha256sums(copy_dir)
            self.assertFalse(ok2, "tampered copy must fail checksum verification")
            self.assertTrue(any("compact-states.csv" in err and "mismatch" in err for err in errors2), errors2)
            # Real bundle remains valid and untouched.
            real_ok, real_errors = bundle.verify_sha256sums(BUNDLE_DIR)
            self.assertTrue(real_ok, real_errors)

    # ------------------------------------------------------------------
    # 6. Reverse test: injected internal token in a temporary bundle copy
    # ------------------------------------------------------------------
    def test_06_reverse_injected_internal_token_detected(self) -> None:
        self.assertTrue(BUNDLE_DIR.is_dir())
        self.assertEqual(bundle.audit_public_tree(BUNDLE_DIR), [])
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "release-v0.1.0"
            shutil.copytree(BUNDLE_DIR, copy_dir)
            target = copy_dir / "compact-states.jsonl"
            with target.open("a", encoding="utf-8", newline="") as handle:
                handle.write('\n{"raw_file": "injected.txt"}\n')
            violations = bundle.audit_public_tree(copy_dir)
            self.assertTrue(violations, "injected raw_file token must be detected")
            self.assertTrue(
                any(v["file"] == "compact-states.jsonl" and v["kind"] == "term" and v["match"].lower() == "raw_file" for v in violations),
                violations,
            )
            real_ok, real_errors = bundle.verify_sha256sums(BUNDLE_DIR)
            self.assertTrue(real_ok, real_errors)
            self.assertEqual(bundle.audit_public_tree(BUNDLE_DIR), [])


if __name__ == "__main__":
    print("Compact Index release, metadata and marketing gates")
    print(f"Bundle: {BUNDLE_DIR}")
    unittest.main(verbosity=2)
