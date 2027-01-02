#!/usr/bin/env python3
"""Assemble the CC BY 4.0 multi-platform open-data release bundle.

Reads the six cleaned public exports from site/dist/assets/data/ plus the
templates under distribution/, and builds a local, upload-ready bundle in
.tmp/release-v0.1.0/ with:

  root          six data files + LICENSE + CITATION.cff + README.md + SHA256SUMS.txt
  zenodo/       zenodo.json + compact-index-dataset-v0.1.0.zip
  huggingface/  Dataset Card README.md + six data files + LICENSE
  kaggle/       dataset-metadata.json + six data files + LICENSE

Nothing is uploaded or published. Pure Python standard library only.

Usage:
    python site/build.py
    python tools/build_release_bundle.py
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import sys
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_OUT = ROOT / "site" / "dist" / "assets" / "data"
DISTRIBUTION = ROOT / "distribution"
TMP_ROOT = ROOT / ".tmp"
BUNDLE_DIR = TMP_ROOT / "release-v0.1.0"
RELEASE_VERSION = "0.1.0"
RELEASE_DATE = "2027-01-01"
_RELEASE_DATE = date.fromisoformat(RELEASE_DATE)
RELEASE_DATE_LONG = f"{_RELEASE_DATE.strftime('%B')} {_RELEASE_DATE.day}, {_RELEASE_DATE.year}"
ZIP_NAME = f"compact-index-dataset-v{RELEASE_VERSION}.zip"

RELEASE_DATA_FILES = (
    "compact-states.csv",
    "compact-states.jsonl",
    "compacts.json",
    "endorsements.csv",
    "endorsements.json",
)
DATAPACKAGE_FILE = "datapackage.json"
REQUIRED_MATRIX_FIELDS = ("state_fee_breakdown", "bill_number", "official_map_date")

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
LEAK_TERMS_RE = re.compile(
    r"\b(raw_file|raw file|evidence_kind|absence_from_official_list|coverage|gap|gaps|"
    r"scraping|scrape|scraper|unverified|unverified_by_script|manifest|verbatim|internal|"
    r"search volume|kd|cpc)\b|imlcc\.org",
    re.IGNORECASE,
)
CHECKSUM_LINE_RE = re.compile(r"^([0-9a-fA-F]{64}) [ *](.+)$")
TEXT_SUFFIXES = {".md", ".txt", ".json", ".jsonl", ".csv", ".cff", ".yaml", ".yml"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _require(path: Path, hint: str = "") -> None:
    if not path.is_file():
        raise FileNotFoundError(f"missing required file: {path}{(' — ' + hint) if hint else ''}")


def load_release_counts() -> dict[str, int]:
    with (DATA_OUT / "compact-states.csv").open(encoding="utf-8", newline="") as handle:
        matrix_rows = sum(1 for _ in csv.DictReader(handle))
    with (DATA_OUT / "endorsements.csv").open(encoding="utf-8", newline="") as handle:
        endorsement_rows = sum(1 for _ in csv.DictReader(handle))
    compacts_payload = json.loads((DATA_OUT / "compacts.json").read_text(encoding="utf-8"))
    compacts = compacts_payload.get("compacts", [])
    return {
        "matrix_records": matrix_rows,
        "endorsement_records": endorsement_rows,
        "compacts": len(compacts),
    }


def root_readme(counts: dict[str, int]) -> str:
    return f"""# Compact Index Open Dataset — v{RELEASE_VERSION} (CC BY 4.0)

Official-source reference data for six U.S. interstate health-profession licensure compacts across the 50 states and the District of Columbia, plus 26 verified state licensing board records for California, New York, Florida, Illinois, Massachusetts and Texas (25 endorsement or single-state application routes and the Texas LPC record, which states that Texas does not offer licensure by endorsement for LPCs).

- Version: {RELEASE_VERSION}
- Data checked: {RELEASE_DATE_LONG}
- License: Creative Commons Attribution 4.0 International (CC BY 4.0)
- Records: {counts['matrix_records']} state-compact records, {counts['endorsement_records']} state board licensing records, {counts['compacts']} compact profiles

## Files in this bundle

- `compact-states.csv` — {counts['matrix_records']} state-compact records in a flat table with official source URL and exact official excerpt, including itemized state fee breakdowns, enacted bill numbers and official map dates where the official source publishes them.
- `compact-states.jsonl` — the same {counts['matrix_records']} records, one JSON object per line.
- `compacts.json` — {counts['compacts']} compact profiles with counts, fees, requirements, exact excerpts and territory reconciliation notes.
- `endorsements.csv` — {counts['endorsement_records']} verified state board licensing records for CA, NY, FL, IL, MA and TX, including the Texas LPC record, which states that Texas does not offer licensure by endorsement for LPCs.
- `endorsements.json` — the same {counts['endorsement_records']} records as JSON.
- `datapackage.json` — dataset descriptor with license, resource list and field schema.
- `LICENSE-CC-BY-4.0.txt` — license notice and attribution guidance.
- `CITATION.cff` — Citation File Format v1.2.0 metadata.
- `SHA256SUMS.txt` — SHA-256 checksums for the root release files.
- `zenodo/` — `zenodo.json` deposit metadata and `{ZIP_NAME}` archive.
- `huggingface/` — Dataset Card `README.md`, six data files and license.
- `kaggle/` — `dataset-metadata.json`, six data files and license.

## Four-state vocabulary

Every compact-state record uses exactly one status:

- `active` — the compact is in force and the state issues or accepts compact authority.
- `implementing` — the legislature has enacted the compact, but the state is not yet issuing or accepting compact authority.
- `pending_legislation` — a compact bill is pending and the state is not yet a member.
- `not_member` — the state is not participating in the compact.

Counts outside the 50 states and the District of Columbia (for example Guam, the U.S. Virgin Islands and the Northern Mariana Islands) are reconciled in the compact profile notes so each matrix total matches the official commission count.

## Data discipline

- Every status, date, fee and requirement is tied to an official compact commission or state licensing board page.
- Enacted legislation is never relabeled as active.
- Unpublished dates or fees remain null and are labeled "Not published" rather than estimated.
- Public files contain publication-ready columns only; working archive columns are excluded.
- All records use English-only public copy.

## Citation

Compact Index. (2026). Compact Index open dataset: U.S. interstate health-profession licensure compacts (v{RELEASE_VERSION}) [Data set]. https://compactindex.com/dataset/

## License and attribution

Compact Index's original compilation (record structure, status classification, notes, summaries and documentation) is licensed under Creative Commons Attribution 4.0 International (CC BY 4.0). You may share and adapt that original compilation with appropriate credit. See `LICENSE-CC-BY-4.0.txt` or https://creativecommons.org/licenses/by/4.0/.

Third-party official excerpts, official documents, and commission or state board names and marks remain the property of their respective official commissions or state agencies and are not licensed under Compact Index's CC BY 4.0 license. When reusing official excerpts, keep the original official source attribution and follow that agency's terms of use.

Compact Index is an independent reference and is not affiliated with any compact commission or state licensing board. Always confirm final licensure decisions with the official state board or compact commission.
"""


def verify_sha256sums(root: Path) -> tuple[bool, list[str]]:
    """Verify every SHA256SUMS.txt line against files under root."""
    checksum_path = root / "SHA256SUMS.txt"
    if not checksum_path.is_file():
        return False, ["SHA256SUMS.txt is missing"]
    errors: list[str] = []
    seen: set[str] = set()
    lines = [ln for ln in checksum_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return False, ["SHA256SUMS.txt is empty"]
    for lineno, line in enumerate(lines, 1):
        match = CHECKSUM_LINE_RE.match(line)
        if not match:
            errors.append(f"malformed line {lineno}: {line!r}")
            continue
        expected = match.group(1).lower()
        name = match.group(2).strip()
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts:
            errors.append(f"line {lineno}: unsafe path {name!r}")
            continue
        if name in seen:
            errors.append(f"line {lineno}: duplicate entry {name!r}")
            continue
        seen.add(name)
        target = root / rel
        if not target.is_file():
            errors.append(f"line {lineno}: missing file {name!r}")
            continue
        actual = sha256_file(target)
        if actual != expected:
            errors.append(f"{name}: checksum mismatch (expected {expected[:12]}…, got {actual[:12]}…)")
    return len(errors) == 0, errors


def audit_public_tree(root: Path) -> list[dict[str, str]]:
    """Return every public-copy violation (CJK or internal-jargon token) under root."""
    violations: list[dict[str, str]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {"SHA256SUMS.txt"}:
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        text = path.read_text(encoding="utf-8", errors="replace")
        cjk = CJK_RE.search(text)
        if cjk:
            start = max(0, cjk.start() - 30)
            violations.append({"file": rel, "kind": "cjk", "match": cjk.group(0), "context": text[start:cjk.end() + 30].replace("\n", " ")})
        for match in LEAK_TERMS_RE.finditer(text):
            start = max(0, match.start() - 40)
            violations.append({"file": rel, "kind": "term", "match": match.group(0), "context": text[start:match.end() + 40].replace("\n", " ")})
    return violations


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def _write_zip(zip_path: Path, names: list[str]) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(names):
            data = (BUNDLE_DIR / name).read_bytes()
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 15, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)


def release_datapackage(counts: dict[str, int]) -> str:
    """Build the release-only datapackage.json listing exactly the shipped data files."""
    source = json.loads((DATA_OUT / DATAPACKAGE_FILE).read_text(encoding="utf-8"))
    keep = set(RELEASE_DATA_FILES)
    resources: list[dict[str, Any]] = []
    for resource in source.get("resources", []):
        if not isinstance(resource, dict):
            continue
        path = resource.get("path")
        if path not in keep:
            continue
        entry = dict(resource)
        entry["bytes"] = (DATA_OUT / path).stat().st_size
        resources.append(entry)
    found = {r.get("path") for r in resources}
    if found != keep:
        raise RuntimeError(
            f"release datapackage resources mismatch: expected {sorted(keep)}, found {sorted(p for p in found if p)}"
        )
    payload = dict(source)
    schema_fields = [f.get("name") for f in (payload.get("schema") or {}).get("fields", []) if isinstance(f, dict)]
    missing_fields = [name for name in REQUIRED_MATRIX_FIELDS if name not in schema_fields]
    if missing_fields:
        raise RuntimeError(f"release datapackage schema missing fields: {', '.join(missing_fields)}")
    payload["description"] = (
        f"Official-source status, dates, fees and exact quotes for {counts['matrix_records']} state-compact records "
        "across six U.S. interstate health-profession licensure compacts (50 states and the District of Columbia), "
        f"plus {counts['endorsement_records']} verified state board licensing records for California, New York, "
        "Florida, Illinois, Massachusetts and Texas, including the Texas LPC record, which states that Texas does not offer licensure by endorsement for LPCs."
    )
    payload["version"] = RELEASE_VERSION
    payload["resources"] = resources
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def build_bundle() -> dict[str, Any]:
    for name in RELEASE_DATA_FILES:
        _require(DATA_OUT / name, "run python site/build.py first")
    _require(DATA_OUT / DATAPACKAGE_FILE, "run python site/build.py first")
    for rel in (
        "LICENSE-CC-BY-4.0.txt",
        "CITATION.cff",
        "zenodo.json",
        "huggingface/README.md",
        "kaggle/dataset-metadata.json",
    ):
        _require(DISTRIBUTION / rel)

    counts = load_release_counts()
    if counts["matrix_records"] != 306:
        raise RuntimeError(f"expected 306 state-compact rows, found {counts['matrix_records']}")
    if counts["endorsement_records"] != 26:
        raise RuntimeError(f"expected 26 state board rows, found {counts['endorsement_records']}")
    if counts["compacts"] != 6:
        raise RuntimeError(f"expected 6 compact profiles, found {counts['compacts']}")

    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR)
    for sub in ("zenodo", "huggingface", "kaggle"):
        (BUNDLE_DIR / sub).mkdir(parents=True, exist_ok=True)

    datapackage_text = release_datapackage(counts)

    # Root files.
    for name in RELEASE_DATA_FILES:
        _copy(DATA_OUT / name, BUNDLE_DIR / name)
    (BUNDLE_DIR / DATAPACKAGE_FILE).write_text(datapackage_text, encoding="utf-8", newline="\n")
    _copy(DISTRIBUTION / "LICENSE-CC-BY-4.0.txt", BUNDLE_DIR / "LICENSE-CC-BY-4.0.txt")
    _copy(DISTRIBUTION / "CITATION.cff", BUNDLE_DIR / "CITATION.cff")
    (BUNDLE_DIR / "README.md").write_text(root_readme(counts), encoding="utf-8", newline="\n")

    # Hugging Face directory.
    for name in RELEASE_DATA_FILES:
        _copy(DATA_OUT / name, BUNDLE_DIR / "huggingface" / name)
    (BUNDLE_DIR / "huggingface" / DATAPACKAGE_FILE).write_text(datapackage_text, encoding="utf-8", newline="\n")
    _copy(DISTRIBUTION / "huggingface" / "README.md", BUNDLE_DIR / "huggingface" / "README.md")
    _copy(DISTRIBUTION / "LICENSE-CC-BY-4.0.txt", BUNDLE_DIR / "huggingface" / "LICENSE-CC-BY-4.0.txt")

    # Kaggle directory.
    for name in RELEASE_DATA_FILES:
        _copy(DATA_OUT / name, BUNDLE_DIR / "kaggle" / name)
    (BUNDLE_DIR / "kaggle" / DATAPACKAGE_FILE).write_text(datapackage_text, encoding="utf-8", newline="\n")
    _copy(DISTRIBUTION / "kaggle" / "dataset-metadata.json", BUNDLE_DIR / "kaggle" / "dataset-metadata.json")
    _copy(DISTRIBUTION / "LICENSE-CC-BY-4.0.txt", BUNDLE_DIR / "kaggle" / "LICENSE-CC-BY-4.0.txt")

    # Zenodo directory: metadata + archive.
    _copy(DISTRIBUTION / "zenodo.json", BUNDLE_DIR / "zenodo" / "zenodo.json")

    # Root checksum list (all root release files except SHA256SUMS.txt itself).
    checksum_names = sorted(
        [*RELEASE_DATA_FILES, DATAPACKAGE_FILE, "LICENSE-CC-BY-4.0.txt", "CITATION.cff", "README.md"]
    )
    checksum_lines = [f"{sha256_file(BUNDLE_DIR / name)}  {name}" for name in checksum_names]
    (BUNDLE_DIR / "SHA256SUMS.txt").write_text("\n".join(checksum_lines) + "\n", encoding="utf-8", newline="\n")

    # Archive used for the Zenodo deposit.
    zip_names = [*checksum_names, "SHA256SUMS.txt"]
    _write_zip(BUNDLE_DIR / "zenodo" / ZIP_NAME, zip_names)

    ok, errors = verify_sha256sums(BUNDLE_DIR)
    if not ok:
        raise RuntimeError("checksum self-check failed: " + "; ".join(errors))
    leaks = audit_public_tree(BUNDLE_DIR)
    if leaks:
        sample = "; ".join(f"{v['file']}:{v['kind']}={v['match']!r}" for v in leaks[:5])
        raise RuntimeError(f"public release copy violations: {sample}")

    all_files = sorted(p for p in BUNDLE_DIR.rglob("*") if p.is_file())
    zip_path = BUNDLE_DIR / "zenodo" / ZIP_NAME
    return {
        "bundle_dir": str(BUNDLE_DIR.resolve()),
        "counts": counts,
        "checksum_entries": len(checksum_lines),
        "checksum_file_sha256": sha256_file(BUNDLE_DIR / "SHA256SUMS.txt"),
        "zip_path": str(zip_path.resolve()),
        "zip_bytes": zip_path.stat().st_size,
        "zip_entries": zip_names,
        "files": [
            {"path": str(p.relative_to(BUNDLE_DIR)).replace("\\", "/"), "bytes": p.stat().st_size}
            for p in all_files
        ],
    }


def main() -> int:
    try:
        stats = build_bundle()
    except Exception as exc:
        print(f"[FAIL] release bundle build failed: {exc}", file=sys.stderr)
        return 2
    counts = stats["counts"]
    print("CC BY 4.0 release bundle built")
    print(f"Output: {stats['bundle_dir']}")
    print(
        f"Records: {counts['matrix_records']} state-compact rows | {counts['endorsement_records']} state board records | "
        f"{counts['compacts']} compacts | 51 jurisdictions"
    )
    print(f"Files: {len(stats['files'])} total in bundle")
    for entry in stats["files"]:
        print(f"  {entry['path']:<52} {entry['bytes']:>8} bytes")
    print(f"Zenodo archive: {ZIP_NAME} ({stats['zip_bytes']} bytes, {len(stats['zip_entries'])} entries)")
    print(f"SHA-256 checksums: {stats['checksum_entries']} entries verified")
    print(f"SHA256SUMS.txt SHA-256: {stats['checksum_file_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
