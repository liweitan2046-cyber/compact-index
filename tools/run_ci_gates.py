#!/usr/bin/env python3
"""Run every CompactIndex CI/CD gate in a fixed order with a summary table.

Used by both .github/workflows/pr-ci.yml and deploy.yml so the local and CI
verification contract never drifts. Exits 0 only when every gate passes.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = [sys.executable, "-B", "-X", "utf8"]
NODE = ["node"]


def _env(mode: str | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    env.pop("COMPACT_DIST_DIR", None)
    existing_pp = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + existing_pp if existing_pp else "")
    if mode is not None:
        env["COMPACT_JOBS_MODE"] = mode
    return env


def steps() -> list[tuple[str, list[str], str | None]]:
    js_harnesses = [
        ("Nav drawer and data-href JS tests", "tools/test_nav_js.js"),
        ("M1 homepage JS tests", "tools/test_m13_home_js.js"),
        ("M2 jobs JS tests", "tools/test_m2_jobs_js.js"),
        ("M2 timeout JS tests", "tools/test_m2_timeout_js.js"),
        ("M3 jobs JS tests", "tools/test_m3_js.js"),
    ]
    python_tests = [
        ("M1 homepage tests", ["tools/test_m1_homepage.py"]),
        ("M2 jobs tests", ["tools/test_m2.py"]),
        ("M3 integration tests", ["tools/test_m3.py"]),
        ("V2-A01 thanks/pricing checks", ["tools/test_v2_a01_thanks_pricing.py"]),
        ("V2-A02 privacy/funnel checks", ["tools/test_v2_a02_privacy_funnel.py"]),
        ("V2-B01 conversion/UX checks", ["tools/test_v2_b01_conversion_ux.py"]),
        ("V2 UI bugfix checks", ["tools/test_v2_ui_bugfix.py"]),
        ("V2 editorial polish checks", ["tools/test_v2_editorial_polish.py"]),
        ("V2 UX nav/filters checks", ["tools/test_v2_ux_nav_filters.py"]),
        ("V2 next-step guides CTA checks", ["tools/test_v2_next_step_guides_cta.py"]),
    ]
    out: list[tuple[str, list[str], str | None]] = [
        ("Jobs Python unit tests", PY + ["-m", "unittest", "discover", "-s", "tools/jobs/tests", "-t", "."], None),
        ("Jobs JS harness (jobs.js + remote-rn.js)", NODE + ["tools/jobs/tests/js_harness.js"], None),
        ("Pages Function JS tests", NODE + ["tools/jobs/tests/test_m52_function.js"], None),
        # Static build first so checker.js/checker.json and pages exist for regression suites.
        ("Build static site (off mode)", PY + ["site/build.py"], "off"),
        ("checker.js regression matrix", NODE + [
            "tools/checker_regression.js",
            "site/dist/assets/checker.js",
            "site/dist/assets/data/checker.json",
            ".tmp/checker-regression-ci.json",
            "current",
        ], "off"),
    ]
    out.extend((label, NODE + [script], None) for label, script in js_harnesses)
    out.extend((label, PY + script, None) for label, script in python_tests)
    out.extend(
        [
            ("Quote verification", PY + ["tools/verify_quotes.py"], None),
            ("Offline data gates (CI mode)", PY + ["tools/test_data_gates.py", "--ci"], None),
            ("Build $39 Playbook bundle", PY + ["tools/build_playbook_product.py"], None),
            ("Playbook deliverable gates", PY + ["tools/test_playbook_gates.py"], None),
            ("Build CC BY 4.0 release bundle", PY + ["tools/build_release_bundle.py"], None),
            ("Release and marketing gates", PY + ["tools/test_release_gates.py"], None),
            ("Commerce and jobs-mode gate (off mode)", PY + ["tools/production_commerce_gate.py", "site/dist"], "off"),
            ("Static site gates (off mode)", PY + ["tools/test_gates.py"], "off"),
            ("Internal links and assets (off mode)", PY + ["tools/check_links.py"], "off"),
            ("Build static site (live mode)", PY + ["site/build.py"], "live"),
            ("Commerce and jobs-mode gate (live mode)", PY + ["tools/production_commerce_gate.py", "site/dist"], "live"),
            ("Static site gates (live mode)", PY + ["tools/test_gates.py"], "live"),
            ("Internal links and assets (live mode)", PY + ["tools/check_links.py"], "live"),
            ("M5.3 jobs SEO prep checks", PY + ["tools/test_m53_jobs_seo_prep.py"], "live"),
        ]
    )
    return out


def main() -> int:
    (ROOT / ".tmp").mkdir(exist_ok=True)
    results: list[tuple[str, int, float]] = []
    for label, cmd, mode in steps():
        start = time.monotonic()
        print(f"\n=== {label} ===", flush=True)
        print("$ " + " ".join(cmd), flush=True)
        try:
            proc = subprocess.run(cmd, cwd=ROOT, env=_env(mode))
            code = proc.returncode
        except OSError as exc:
            print(f"failed to start: {exc}", file=sys.stderr, flush=True)
            code = 127
        elapsed = time.monotonic() - start
        results.append((label, code, elapsed))
        print(f"--- {label}: exit {code} ({elapsed:.1f}s)", flush=True)

    print("\n=== Gate summary ===")
    failed = 0
    for label, code, elapsed in results:
        status = "PASS" if code == 0 else "FAIL"
        if code != 0:
            failed += 1
        print(f"[{status}] {code:>3} {elapsed:6.1f}s  {label}")
    print(f"\n{len(results) - failed}/{len(results)} gates passed; exit {0 if failed == 0 else 1}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
