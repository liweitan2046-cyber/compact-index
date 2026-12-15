#!/usr/bin/env python3
"""Verify every verbatim quote in data/*.json against archived official text.

Offline mode (default) checks each non-empty ``verbatim_quote`` in every JSON
file under data/ against ``.tmp/raw/<raw_file>`` after whitespace
normalization. ``--live`` first refreshes the official archives with
tools/fetch_official.py and then runs the same checks.

Exit code is 0 only when all quotes match and the archive manifest is present.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = ROOT / ".tmp" / "raw"
MANIFEST_PATH = RAW_DIR / "manifest.json"


def normalize_ws(text: str) -> str:
    """Collapse all whitespace runs to a single space and trim ends."""
    return re.sub(r"\s+", " ", text or "").strip()


def iter_quotes(obj: Any, path: str = "$"):
    """Yield (json_path, containing_dict) for every dict carrying verbatim_quote."""
    if isinstance(obj, dict):
        if "verbatim_quote" in obj:
            yield path, obj
        for key, value in obj.items():
            if key == "verbatim_quote":
                continue
            yield from iter_quotes(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            yield from iter_quotes(value, f"{path}[{i}]")


def load_manifest(raw_dir: Path = RAW_DIR, manifest_path: Path = MANIFEST_PATH) -> dict[str, Any]:
    if not manifest_path.exists():
        return {}
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    files = payload.get("files", payload)
    return files if isinstance(files, dict) else {}


def verify_all(
    data_dir: Path = DATA_DIR,
    raw_dir: Path = RAW_DIR,
    manifest_path: Path = MANIFEST_PATH,
) -> dict[str, Any]:
    """Verify all quotes and return a structured report.

    Keys: total, matched, mismatched, failures, files, manifest_ok, checked_files.
    """
    manifest = load_manifest(raw_dir, manifest_path)
    raw_cache: dict[str, str] = {}
    failures: list[dict[str, Any]] = []
    checked_files: dict[str, int] = {}
    total = 0
    matched = 0

    for json_path in sorted(data_dir.glob("*.json")):
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception as exc:
            failures.append(
                {
                    "file": json_path.name,
                    "json_path": "$",
                    "raw_file": None,
                    "reason": f"Invalid JSON: {exc}",
                    "quote": "",
                }
            )
            continue
        file_total = 0
        for jpath, holder in iter_quotes(payload):
            total += 1
            file_total += 1
            raw_file = holder.get("raw_file")
            quote = holder.get("verbatim_quote")
            reason = None
            if not isinstance(quote, str) or not quote.strip():
                reason = "verbatim_quote is missing or empty"
            elif not isinstance(raw_file, str) or not raw_file:
                reason = "raw_file is missing"
            elif raw_file not in manifest:
                reason = f"raw_file {raw_file!r} is not listed in manifest.json"
            else:
                raw_path = raw_dir / raw_file
                if not raw_path.exists():
                    reason = f"archived raw file missing: {raw_file}"
                else:
                    if raw_file not in raw_cache:
                        raw_cache[raw_file] = normalize_ws(raw_path.read_text(encoding="utf-8"))
                    if normalize_ws(quote) not in raw_cache[raw_file]:
                        reason = f"quote not found verbatim in {raw_file}"
            if reason is None:
                matched += 1
            else:
                failures.append(
                    {
                        "file": json_path.name,
                        "json_path": jpath,
                        "raw_file": raw_file,
                        "reason": reason,
                        "quote": quote if isinstance(quote, str) else repr(quote),
                    }
                )
        checked_files[json_path.name] = file_total

    return {
        "total": total,
        "matched": matched,
        "mismatched": len(failures),
        "failures": failures,
        "files": checked_files,
        "manifest_ok": bool(manifest),
        "raw_file_count": len(manifest),
    }


def print_report(report: dict[str, Any], verbose: bool = True) -> None:
    print("Verbatim quote verification (whitespace-normalized exact substring match)")
    for name, count in report["files"].items():
        print(f"  {name:<22} quotes={count}")
    print(
        f"TOTAL_QUOTES={report['total']} MATCHED={report['matched']} "
        f"MISMATCHED={report['mismatched']} MANIFEST_FILES={report['raw_file_count']}"
    )
    if report["failures"]:
        print("FAILURES:", file=sys.stderr)
        for fail in report["failures"][:50]:
            print(
                f"  - {fail['file']} {fail['json_path']} [{fail.get('raw_file')}]: "
                f"{fail['reason']} | {str(fail.get('quote', ''))[:140]!r}",
                file=sys.stderr,
            )
        if len(report["failures"]) > 50:
            print(f"  ... and {len(report['failures']) - 50} more", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify archived verbatim quotes in data/*.json")
    parser.add_argument("--live", action="store_true", help="Re-fetch official sources before verifying")
    parser.add_argument("--quiet", action="store_true", help="Only print summary line")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="Directory containing data/*.json (default: data/)")
    parser.add_argument("--raw-dir", type=Path, default=RAW_DIR, help="Directory containing archived raw files (default: .tmp/raw/)")
    parser.add_argument("--manifest", type=Path, default=MANIFEST_PATH, help="Path to manifest.json")
    args = parser.parse_args(argv)

    if args.live:
        # Import lazily so offline verification has no browser dependency.
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import fetch_official  # type: ignore

        print("LIVE MODE: refreshing official archives via tools/fetch_official.py ...")
        fetch_official.fetch_all(verbose=not args.quiet)

    report = verify_all(data_dir=args.data_dir, raw_dir=args.raw_dir, manifest_path=args.manifest)
    print_report(report, verbose=not args.quiet)
    return 0 if (report["mismatched"] == 0 and report["total"] > 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
