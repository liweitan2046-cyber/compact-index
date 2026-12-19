# -*- coding: utf-8 -*-
"""Run the full jobs test suite (M5.1 regression + M5.1.1 additions) and write
docs/jobs/M5.1.1-Test-Results.json. The original M5.1-Test-Results.json is kept
untouched as the historical M5.1 record.

Usage: python -m tools.jobs.tests.run_all
"""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.jobs import config  # noqa: E402

MODULES = [
    "tools.jobs.tests.test_rules",
    "tools.jobs.tests.test_time_boundaries",
    "tools.jobs.tests.test_pipeline",
    "tools.jobs.tests.test_web",
    "tools.jobs.tests.test_m511_publish",
    "tools.jobs.tests.test_m511_cache",
    "tools.jobs.tests.test_m511_cycle",
]


def main():
    started = time.time()
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for m in MODULES:
        suite.addTests(loader.loadTestsFromName(m))

    def _flatten(s):
        out = []
        for x in s:
            if isinstance(x, unittest.TestSuite):
                out.extend(_flatten(x))
            else:
                out.append(x)
        return out

    test_list = _flatten(suite)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(test_list))
    cases = []
    failures = {}
    for test, tb in result.failures:
        failures[test.id()] = tb
    errors = {}
    for test, tb in result.errors:
        errors[test.id()] = tb
    for case in test_list:
        tid = case.id()
        status = "PASS"
        detail = ""
        if tid in failures:
            status = "FAIL"
            detail = failures[tid].splitlines()[-1][:400]
        elif tid in errors:
            status = "ERROR"
            detail = errors[tid].splitlines()[-1][:400]
        cases.append({"id": tid, "module": tid.rsplit(".", 1)[0], "name": case._testMethodName,
                      "status": status, "detail": detail})
    js = subprocess.run(["node", os.path.join(config.ROOT, "tools", "jobs", "tests", "js_harness.js")],
                        capture_output=True, text=True, timeout=180)
    js_data = {}
    try:
        js_data = json.loads(js.stdout)
    except Exception:  # noqa: BLE001
        js_data = {"all_passed": False, "total": 0, "passed": 0, "failed": 1,
                   "cases": [{"id": "JS", "name": "harness_error", "pass": False, "detail": js.stderr[:400]}]}
    py_passed = sum(1 for c in cases if c["status"] == "PASS")
    new_cases = [c for c in cases if ".test_m511_" in c["id"]]
    regression_cases = [c for c in cases if ".test_m511_" not in c["id"]]
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "suite": "CompactIndex M5.1.1 jobs data system (M5.1 regression + M5.1.1 fixes)",
        "elapsed_seconds": round(time.time() - started, 2),
        "python": {
            "total": len(cases), "passed": py_passed, "failed": len(cases) - py_passed,
            "all_passed": py_passed == len(cases), "cases": cases,
        },
        "summary": {
            "m51_regression_python": {"total": len(regression_cases),
                                      "passed": sum(1 for c in regression_cases if c["status"] == "PASS")},
            "m511_new_python": {"total": len(new_cases),
                                "passed": sum(1 for c in new_cases if c["status"] == "PASS")},
            "frontend_js_total": js_data.get("total", 0),
            "frontend_js_passed": js_data.get("passed", 0),
        },
        "frontend_js": js_data,
        "all_passed": py_passed == len(cases) and bool(js_data.get("all_passed")),
    }
    out_dir = os.path.join(config.ROOT, "docs", "jobs")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "M5.1.1-Test-Results.json")
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print(f"\nPYTHON {py_passed}/{len(cases)} passed (M5.1 regression {out['summary']['m51_regression_python']['passed']}/"
          f"{out['summary']['m51_regression_python']['total']}, M5.1.1 new "
          f"{out['summary']['m511_new_python']['passed']}/{out['summary']['m511_new_python']['total']}); "
          f"JS {js_data.get('passed')}/{js_data.get('total')} passed; all_passed={out['all_passed']}")
    print("RESULTS:", out_path)
    return 0 if out["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
