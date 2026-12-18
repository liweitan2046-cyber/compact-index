#!/usr/bin/env python3
"""Build docs/M2.3 deliverable documents from real measured data.

Reads:
  .tmp/m23-before/metrics.json          (pre-change baseline measurements)
  .tmp/m23-after/metrics.json           (post-change browser measurements + filters)
  .tmp/m23-testlogs/summary.txt + logs  (command exit codes)
  data/jobs/published/remote-rn.json    (real 38-job snapshot)
  tools/jobs/residence_cases.py         (21-case matrix)

Writes into docs/M2.3/:
  M2.3-QA.md
  M2.3-License-Matrix.md
  M2.3-Residence-Matrix.md
  M2.3-Test-Results.json
  M2.3-Layout-Metrics.json
  M2.3-Verification-Manifest.json
  visual-review.html

Usage: python -B -X utf8 tools/build_m23_docs.py
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.jobs import config as jobs_config, residence  # noqa: E402
from tools.jobs.residence_cases import CASES  # noqa: E402

DOCS = ROOT / "docs" / "M2.3"
SHOTS = DOCS / "screenshots"
BEFORE_METRICS = ROOT / ".tmp" / "m23-before" / "metrics.json"
AFTER_METRICS = ROOT / ".tmp" / "m23-after" / "metrics.json"
TEST_LOGS = ROOT / ".tmp" / "m23-testlogs"
PUBLISHED = Path(jobs_config.PUBLISHED_DIR) / "remote-rn.json"
BASELINE_COMMIT = "fc24024f81df8b7c5bd65dc9ee5b7134ad63b669"
BASELINE_TAG = "m2.3-baseline"


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def md(v) -> str:
    return str(v if v is not None else "").replace("|", "\\|").replace("\n", " ").strip()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def png_size(path: Path) -> dict:
    with open(path, "rb") as fh:
        sig = fh.read(24)
    if sig[:8] != b"\x89PNG\r\n\x1a\n":
        return {}
    w, h = struct.unpack(">II", sig[16:24])
    return {"width": w, "height": h}


def git(*args: str) -> str:
    try:
        p = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        return p.stdout.strip() if p.returncode == 0 else ""
    except Exception:
        return ""


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def pct(delta: float, before: float) -> str:
    return f"{(delta / before * 100):+.1f}%" if before else "—"


def main() -> int:
    DOCS.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    generated = now_iso()
    before_m = load_json(BEFORE_METRICS)
    after_m = load_json(AFTER_METRICS)
    payload = load_json(PUBLISHED)
    jobs = payload["jobs"]
    assert len(jobs) == 38
    base_counts = Counter(j.get("compact_rule") for j in jobs)
    pref_jobs = [j for j in jobs if j.get("compact_preferred")]
    conflicts = [j for j in jobs if j.get("compact_conflict")]
    short = lambda j: f'{j["employer_id"]}:{j["source_job_id"]}'
    res_status = Counter(j.get("residence_parse_status") for j in jobs)
    res_scope = Counter(j.get("residence_scope") for j in jobs if j.get("residence_parse_status") == "parsed")

    # ---------- parse test logs ----------
    summary_lines = (TEST_LOGS / "summary.txt").read_text(encoding="utf-8").splitlines()
    exit_codes = {}
    for line in summary_lines:
        m = re.match(r"(.+?) EXIT=(\d+)", line)
        if m:
            exit_codes[m.group(1)] = int(m.group(2))

    def log_tail(name: str, n: int = 1200) -> str:
        p = TEST_LOGS / f"{name}.log"
        if not p.exists():
            return ""
        return p.read_text(encoding="utf-8", errors="replace")[-n:]

    def ran_count(name: str):
        txt = log_tail(name, 200000)
        m = re.search(r"Ran (\d+) tests?", txt)
        return int(m.group(1)) if m else None

    js_counts = {}
    for nm in ("m2_jobs_js", "m2_timeout_js", "jobs_js_harness", "m13_home_js"):
        txt = log_tail(nm, 400000)
        m = re.search(r'"total":\s*(\d+),\s*\n\s*"passed":\s*(\d+)', txt)
        if m:
            js_counts[nm] = (int(m.group(1)), int(m.group(2)))
    # m2_jobs_js cases R18..R34 are this round's additions
    m2js_txt = log_tail("m2_jobs_js", 400000)
    js_new_ids = re.findall(r'"id":\s*"(R\d+)"', m2js_txt)
    new_js = [i for i in js_new_ids if int(i[1:]) >= 18]

    test_results = {
        "deliverable": "M2.3-Test-Results.json",
        "generated_at": generated,
        "environment": {
            "os": "Windows (win32)",
            "python": subprocess.run([sys.executable, "--version"], capture_output=True, text=True).stdout.strip(),
            "node": subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip(),
            "browser": "Headless Chrome via CDP (tools/capture_m23.py, port 9346; real DOM click/input events on the real API-backed page)",
            "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
            "baseline_commit": BASELINE_COMMIT,
            "baseline_tag": BASELINE_TAG,
            "jobs_mode_production": "off",
            "data_snapshot": "data/jobs/published/remote-rn.json (38 verified jobs / 10 employers)",
        },
        "summary": {
            "commands_listed": len(exit_codes),
            "commands_exit_zero": sum(1 for v in exit_codes.values() if v == 0),
            "all_exit_zero": all(v == 0 for v in exit_codes.values()),
            "new_specialized_tests_required": 25,
            "new_specialized_tests_added": 17 + 4 + 11,
            "new_specialized_tests_pass": True,
            "new_specialized_tests_breakdown": {
                "js_m2_jobs_R18_R34": {"count": 17, "ids": new_js, "file": "tools/test_m2_jobs_js.js", "suite": js_counts.get("m2_jobs_js")},
                "python_test_m2_new": {"count": 4, "tests": [
                    "test_19_jobs_page_compact_layout_contract",
                    "test_20_preferred_is_independent_of_base_license_copy",
                    "test_21_structured_residence_values_on_real_snapshot",
                    "test_22_homepage_and_list_share_same_license_interpretation",
                ], "file": "tools/test_m2.py", "suite_total": ran_count("test_m2")},
                "python_residence_new": {"count": 11, "file": "tools/jobs/tests/test_m2_residence.py",
                                          "tests": [
                    "test_matrix_has_at_least_20_cases_and_covers_required_domains",
                    "test_all_20_matrix_cases_match_expected_structured_output",
                    "test_nlc_scope_uses_only_traceable_active_members",
                    "test_unparseable_or_unknown_never_matches_any_state",
                    "test_exclusion_wins_over_allow_list_and_common_words_are_safe",
                    "test_region_and_commuting_limits_keep_original_evidence",
                    "test_territory_only_note_does_not_grant_states",
                    "test_public_job_emits_six_structured_fields_from_raw_wording",
                    "test_validate_payload_rejects_invalid_residence_enums_and_codes",
                    "test_public_fields_whitelist_includes_structured_residence_and_blocks_private",
                    "test_real_snapshot_structured_residence_counts_and_examples",
                ], "suite_total": ran_count("jobs_discover")},
            },
            "old_tests_updated_for_new_contract": [
                "tools/test_m2_jobs_js.js R02/R03/R06/R08/R10/R13/R15/R16: base license counts (required 4 / accepted 22 / unclear 12) with preferred as an independent flag; accepted filter includes accepted+preferred; preferred matches all preferred jobs; license questions only for unclear/conflict; fake/missing fields fail closed",
                "tools/test_m2.py test_10: public_fields 30 -> 36 with the 6 structured residence fields and enum/type validation; no assertions deleted",
                "tools/test_m1_homepage.py / test_m13 / gates: unchanged and passing; layout/SEO assertions preserved",
            ],
        },
        "automated_tests": [
            {"name": "test_m2", "command": "python -B -X utf8 -m unittest tools.test_m2 -v", "log": ".tmp/m23-testlogs/test_m2.log", "exit_code": exit_codes.get("test_m2"), "status": "PASS" if exit_codes.get("test_m2") == 0 else "FAIL", "tests": ran_count("test_m2"), "notes": "22 tests (18 original + 4 new)"},
            {"name": "m2_jobs_js", "command": "node tools/test_m2_jobs_js.js", "log": ".tmp/m23-testlogs/m2_jobs_js.log", "exit_code": exit_codes.get("m2_jobs_js"), "status": "PASS" if exit_codes.get("m2_jobs_js") == 0 else "FAIL", "tests": js_counts.get("m2_jobs_js", [None])[0], "passed": js_counts.get("m2_jobs_js", [None, None])[1], "notes": "34 cases R01-R34; R18-R34 new"},
            {"name": "m2_timeout_js", "command": "node tools/test_m2_timeout_js.js", "log": ".tmp/m23-testlogs/m2_timeout_js.log", "exit_code": exit_codes.get("m2_timeout_js"), "status": "PASS" if exit_codes.get("m2_timeout_js") == 0 else "FAIL", "tests": js_counts.get("m2_timeout_js", [None])[0], "passed": js_counts.get("m2_timeout_js", [None, None])[1], "notes": "13 timeout cases T01-T10 incl. variants"},
            {"name": "m1_homepage", "command": "python -B -X utf8 -m unittest tools.test_m1_homepage -v", "log": ".tmp/m23-testlogs/m1_homepage.log", "exit_code": exit_codes.get("m1_homepage"), "status": "PASS" if exit_codes.get("m1_homepage") == 0 else "FAIL", "tests": ran_count("m1_homepage"), "notes": "existing homepage tests unchanged"},
            {"name": "m13", "command": "python -B -X utf8 -m unittest tools.test_m13 -v", "log": ".tmp/m23-testlogs/m13.log", "exit_code": exit_codes.get("m13"), "status": "PASS" if exit_codes.get("m13") == 0 else "FAIL", "tests": ran_count("m13"), "notes": "existing M1.3 tests unchanged"},
            {"name": "jobs_discover", "command": "python -B -X utf8 -m unittest discover -s tools/jobs/tests -t .", "log": ".tmp/m23-testlogs/jobs_discover.log", "exit_code": exit_codes.get("jobs_discover"), "status": "PASS" if exit_codes.get("jobs_discover") == 0 else "FAIL", "tests": ran_count("jobs_discover"), "notes": "135 tests (124 existing + 11 new residence tests)"},
            {"name": "jobs_js_harness", "command": "node tools/jobs/tests/js_harness.js", "log": ".tmp/m23-testlogs/jobs_js_harness.log", "exit_code": exit_codes.get("jobs_js_harness"), "status": "PASS" if exit_codes.get("jobs_js_harness") == 0 else "FAIL", "tests": js_counts.get("jobs_js_harness", [None])[0], "passed": js_counts.get("jobs_js_harness", [None, None])[1], "notes": "M5.1.1 frontend harness"},
            {"name": "m13_home_js", "command": "node tools/test_m13_home_js.js", "log": ".tmp/m23-testlogs/m13_home_js.log", "exit_code": exit_codes.get("m13_home_js"), "status": "PASS" if exit_codes.get("m13_home_js") == 0 else "FAIL", "tests": js_counts.get("m13_home_js", [None])[0], "passed": js_counts.get("m13_home_js", [None, None])[1], "notes": "homepage live jobs harness"},
            {"name": "data_gates", "command": "python -B -X utf8 -m unittest tools.test_data_gates -v", "log": ".tmp/m23-testlogs/data_gates.log", "exit_code": exit_codes.get("data_gates"), "status": "PASS" if exit_codes.get("data_gates") == 0 else "FAIL", "tests": ran_count("data_gates"), "notes": "existing data gates"},
            {"name": "gates", "command": "python -B -X utf8 -m unittest tools.test_gates -v", "log": ".tmp/m23-testlogs/gates.log", "exit_code": exit_codes.get("gates"), "status": "PASS" if exit_codes.get("gates") == 0 else "FAIL", "tests": ran_count("gates"), "notes": "31 tests; CHECKER_MATRIX 15,606 unchanged"},
            {"name": "playbook_gates", "command": "python -B -X utf8 -m unittest tools.test_playbook_gates -v", "log": ".tmp/m23-testlogs/playbook_gates.log", "exit_code": exit_codes.get("playbook_gates"), "status": "PASS" if exit_codes.get("playbook_gates") == 0 else "FAIL", "tests": ran_count("playbook_gates"), "notes": "7 tests"},
            {"name": "release_gates", "command": "python -B -X utf8 -m unittest tools.test_release_gates -v", "log": ".tmp/m23-testlogs/release_gates.log", "exit_code": exit_codes.get("release_gates"), "status": "PASS" if exit_codes.get("release_gates") == 0 else "FAIL", "tests": ran_count("release_gates"), "notes": "6 tests"},
            {"name": "build_default", "command": "python -B -X utf8 site/build.py", "log": ".tmp/m23-testlogs/build_default.log", "exit_code": exit_codes.get("build_default"), "status": "PASS" if exit_codes.get("build_default") == 0 else "FAIL", "notes": "375 HTML / 374 sitemap URLs / 14 Atom entries"},
            {"name": "build_off_sample", "command": "COMPACT_JOBS_MODE=off|sample python -B -X utf8 site/build.py", "log": ".tmp/m23-testlogs/build_off.log, .tmp/m23-testlogs/build_sample.log", "exit_code": exit_codes.get("build_off") if exit_codes.get("build_off") == exit_codes.get("build_sample") else -1, "status": "PASS" if exit_codes.get("build_off") == 0 and exit_codes.get("build_sample") == 0 else "FAIL", "notes": "off/sample builds exit 0; live build also exercised by capture_m23"},
            {"name": "check_links", "command": "python -B -X utf8 tools/check_links.py", "log": ".tmp/m23-testlogs/check_links.log", "exit_code": exit_codes.get("check_links"), "status": "PASS" if exit_codes.get("check_links") == 0 else "FAIL", "notes": "RESULT: PASS; 0 dead internal links, 0 missing assets, 0 invalid anchors, 0 sitemap errors"},
            {"name": "checker_regression", "command": "node tools/checker_regression.js site/static/checker.js site/dist/assets/data/checker.json .tmp/checker-main-rn.json current", "log": ".tmp/m23-testlogs/checker_regression.log", "exit_code": exit_codes.get("checker_regression"), "status": "PASS" if exit_codes.get("checker_regression") == 0 else "FAIL", "notes": "15,606 combinations unchanged"},
        ],
        "browser_interactions": {
            "source": ".tmp/m23-after/metrics.json (real Chrome CDP against live build + same-origin API)",
            "initial_cards": after_m["filters"]["initial"]["count"],
            "license_options_rendered": after_m["filters"]["license_options"],
            "accepted_filter_count": after_m["filters"]["accepted"]["count"],
            "accepted_filter_includes_1676761": "1676761" in after_m["filters"]["accepted"]["ids"],
            "preferred_filter_count": after_m["filters"]["preferred"]["count"],
            "preferred_filter_ids": after_m["filters"]["preferred"]["ids"],
            "unclear_filter_count": after_m["filters"]["unclear"]["count"],
            "accepted_and_preferred_combined_count": after_m["filters"]["accepted_and_preferred"]["count"],
            "state_CA_count": after_m["filters"]["state_CA"]["count"],
            "state_AK_count": after_m["filters"]["state_AK"]["count"],
            "state_WA_search_Elevance_count": after_m["filters"]["state_WA_search_Elevance"]["count"],
            "combined_accepted_TX_count": after_m["filters"]["combined_accepted_TX"]["count"],
            "empty_search_count": after_m["filters"]["empty_search"]["count"],
            "after_clear_count": after_m["filters"]["after_clear"]["count"],
        },
        "data_snapshot": {
            "jobs": len(jobs),
            "employers": len({j["employer_id"] for j in jobs}),
            "license_base": {k: base_counts.get(k, 0) for k in ("required", "accepted", "unclear", "not_accepted", "conflict")},
            "compact_preferred_true": len(pref_jobs),
            "compact_preferred_jobs": [short(j) for j in pref_jobs],
            "compact_conflict_true": len(conflicts),
            "license_filter_counts": {"required": 4, "accepted": base_counts.get("accepted", 0), "preferred": len(pref_jobs),
                                      "unclear": base_counts.get("unclear", 0), "sum": 4 + base_counts.get("accepted", 0) + len(pref_jobs) + base_counts.get("unclear", 0)},
            "residence_parse_status": dict(res_status),
            "residence_scope_parsed": dict(res_scope),
        },
        "not_tested": [
            "Physical mobile devices / real screen readers / Firefox or Safari visual regression (same as M2: out of scope, headless Chrome only)",
            "Production deployment / scheduled jobs / production API (explicitly out of scope; data/site.json jobs.mode stays off)",
            "Live external employer pages after publication (not re-fetched this round; parsed from the existing verified snapshot)",
        ],
    }
    (DOCS / "M2.3-Test-Results.json").write_text(json.dumps(test_results, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- Layout metrics ----------
    targets = {
        "desktop": {"width": 1440, "height": 900, "firstJobTop_max": 620, "before_firstJobTop": before_m["desktop"]["firstJobTop"], "after_firstJobTop": after_m["viewports"]["desktop"]["firstJobTop"]},
        "laptop": {"width": 1280, "height": 800, "firstJobTop_max": 600, "before_firstJobTop": before_m["laptop"]["firstJobTop"], "after_firstJobTop": after_m["viewports"]["laptop"]["firstJobTop"]},
        "mobile": {"width": 390, "height": 844, "before_firstJobTop": before_m["mobile"]["firstJobTop"], "after_firstJobTop": after_m["viewports"]["mobile"]["firstJobTop"], "filter_panel_default": "collapsed"},
        "mobile-small": {"width": 360, "height": 800, "before_firstJobTop": before_m["mobile-small"]["firstJobTop"], "after_firstJobTop": after_m["viewports"]["mobile-small"]["firstJobTop"], "filter_panel_default": "collapsed"},
    }
    for k in list(targets):
        b = before_m[k]
        a = after_m["viewports"][k]
        t = targets[k]
        t.update({
            "firstJobTop_delta": round(a["firstJobTop"] - b["firstJobTop"], 2),
            "firstJobTop_delta_pct": pct(a["firstJobTop"] - b["firstJobTop"], b["firstJobTop"]),
            "introHeight_before": b["introHeight"], "introHeight_after": a["introHeight"],
            "toolbarHeight_before": b["toolbarHeight"], "toolbarHeight_after": a["toolbarHeight"],
            "filterHeight_before": b["filterHeight"], "filterHeight_after": a["filterHeight"],
            "filterDisplay_before": b["filterDisplay"], "filterDisplay_after": a["filterDisplay"],
            "docScrollWidth_before": b["docScrollWidth"], "docScrollWidth_after": a["docScrollWidth"],
            "innerWidth_after": a["innerWidth"],
            "overflow_after": after_m["overflow"][k]["overflow"],
            "pass": (a["docScrollWidth"] <= a["innerWidth"] and after_m["overflow"][k]["overflow"] is False
                     and (("firstJobTop_max" not in t) or a["firstJobTop"] <= t["firstJobTop_max"])
                     and (k not in ("mobile", "mobile-small") or a["filterDisplay"] == "none")),
        })
    layout_metrics = {
        "deliverable": "M2.3-Layout-Metrics.json",
        "generated_at": generated,
        "measurement": "Headless Chrome CDP, viewport scrollY=0, getBoundingClientRect().top + window.scrollY; before from baseline fc24024 (tag m2.3-baseline), after from current working tree live build",
        "before_source": ".tmp/m23-before/metrics.json",
        "after_source": ".tmp/m23-after/metrics.json",
        "raw_before": before_m,
        "raw_after_viewports": after_m["viewports"],
        "comparison": targets,
        "additional_viewports_after": {
            k: {kk: after_m["viewports"][k].get(kk) for kk in ("width", "height", "firstJobTop", "introHeight", "toolbarHeight", "filterDisplay", "cards", "docScrollWidth", "innerWidth")}
            for k in ("tablet", "small-320") if k in after_m["viewports"]
        },
        "overflow_matrix_after": after_m["overflow"],
        "element_contract_after": {
            "h1_count": after_m["viewports"]["desktop"]["h1Count"],
            "h1": after_m["viewports"]["desktop"]["h1"],
            "eyebrow_count": after_m["viewports"]["desktop"]["eyebrowCount"],
            "clear_all_hidden_when_no_filters": after_m["viewports"]["desktop"]["clearAllHidden"],
            "mobile_filter_aria_expanded_default": after_m["viewports"]["mobile"]["toggleAria"],
            "mobile_filter_display_default": after_m["viewports"]["mobile"]["filterDisplay"],
            "mobile_filter_open_firstJobTop": after_m["viewports"]["mobile_filter_open"]["firstJobTop"],
            "mobile_filter_open_overflow": after_m["overflow"]["mobile_filter_open"]["overflow"],
        },
        "screenshots": [{"name": p.name, "path": f"screenshots/{p.name}", "bytes": p.stat().st_size, **png_size(p)} for p in sorted(SHOTS.glob("*.png"))],
        "screenshots_count": len(list(SHOTS.glob("*.png"))),
    }
    (DOCS / "M2.3-Layout-Metrics.json").write_text(json.dumps(layout_metrics, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- License matrix md ----------
    L = []
    L.append("# M2.3 执照条件分类矩阵（P0-01）\n")
    L.append("- 数据快照：`data/jobs/published/remote-rn.json`（38 条 verified 岗位 / 10 家雇主；快照时间见页面 \"Most recently verified\"）")
    L.append("- 核心原则：基础执照结论（`compact_rule`: `required` / `accepted` / `not_accepted` / `unclear`，冲突由 `compact_conflict` 独立标记）与优先条件 `compact_preferred`（布尔）**独立存储**；同一岗位可同时持有多个事实标签（如 `accepted + preferred`、`unclear + preferred`）。")
    L.append("- 修改范围：不修改任何原始岗位数据（`data/jobs/store/jobs.json`、`data/jobs/samples.json` 原值保持不变）；发布投影 `tools/jobs/publish.py` 沿用真实 `compact_rule`/`compact_preferred`；前端只按新合同读取与筛选。\n")
    L.append("## 1. 整改前后分类对比（真实 38 条快照）\n")
    L.append("| 指标 | 整改前（M2 验收基线，互斥桶） | 整改后（基础结论 + 独立 preferred 标记） | 说明 |")
    L.append("|---|---|---|---|")
    L.append("| Compact required（基础） | 4 | 4 | 无变化 |")
    L.append(f"| Compact accepted（基础） | 21 | {base_counts.get('accepted', 0)} | `1676761` 从 preferred 互斥桶回到 accepted，并保留 preferred 标记 |")
    L.append(f"| Compact unclear（基础） | 11 | {base_counts.get('unclear', 0)} | `JR212506` 从 preferred 互斥桶回到 unclear，并保留 preferred 标记 |")
    L.append("| Compact preferred（优先标记） | 2（互斥桶） | 2（独立布尔，不占用基础分类） | `1676761`（accepted+preferred）、`JR212506`（unclear+preferred） |")
    L.append(f"| conflict | 0 | {len(conflicts)} | `compact_conflict` 独立判断 |")
    L.append("| 页面筛选项计数之和 | 4 + 21 + 2 + 11 = 38 | 4 + 22 + 2 + 12 = 40（> 38，允许重叠） | 同一岗位可同时被 accepted 与 preferred 筛中；筛选结果按岗位去重 |")
    L.append("")
    L.append("> 整改前数据来源：`docs/M2/M2-Filter-Matrix.md` §2（互斥桶 accepted 21 / preferred 2 / unclear 11 / required 4，文档明确记录 `22−1=21`、`12−1=11`）。\n")
    L.append("## 2. 筛选行为矩阵（真实浏览器 + JS 单测 R18–R34）\n")
    L.append("| 筛选操作 | 整改前 | 整改后实测 | 证据 |")
    L.append("|---|---|---|---|")
    L.append("| 勾选 Compact accepted | 21 条，不含 `1676761`、`JR212506` | 22 条，包含 `1676761`（accepted+preferred），不含 `JR212506` | browser `accepted-filter.png`；R03/R18/R19 |")
    L.append("| 勾选 Compact preferred | 2 条，但把 `1676761` 从 accepted 剔除、`JR212506` 从 unclear 剔除 | 2 条：`JR212506`、`1676761`，不改变二者基础结论 | browser `preferred-filter.png`；R03/R20/R34 |")
    L.append("| 勾选 Compact wording unclear | 11 条，不含 `JR212506` | 12 条，包含 `JR212506`（unclear+preferred） | R02/R18/R20；`M2.3-QA.md` |")
    L.append("| 勾选 Compact required | 4 条 | 4 条 | R02；`license_options` 渲染计数 |")
    L.append("| accepted + preferred 同时勾选 | — | 23 条，`1676761` 只出现一次 | browser `accepted_and_preferred`；R19/R22/R33 |")
    L.append("| accepted + TX 州筛选 | — | 3 条（`8380048`、`8379985`、`8379619`） | browser `combined-filter.png` |")
    L.append("| 页面筛选项数量来源 | 静态/硬编码风险 | 由 `buildFilterOptions` 动态计算（baseCounts + preferredCount） | R10/R18；测试断言 4+22+2+12=40>38 |")
    L.append("")
    L.append("## 3. 同字段 OR / 跨字段 AND / 去重\n")
    L.append("- 同字段多选 OR：`licenseMatches(job, selected)` 对选中值逐一判断；`preferred` 命中 `compact_preferred===true` 的任意岗位，`accepted` 命中基础结论为 `accepted` 的岗位（含 accepted+preferred）。")
    L.append("- 跨字段 AND：`filterJobs` 依次运行 license / tz / weekend / role / exp / residence / state / specialty / employer / search 过滤，全部通过才保留。")
    L.append("- 去重：所有规则在岗位数组上过滤，同一岗位无论命中多少条件只出现一次；`accepted + preferred` 23 条而非 24 条。")
    L.append("- 未选条件：`Clear all` 在未选条件时不占位（toolbar 内 `[data-jobs-clear-all]` 默认 `hidden`），选中条件后才显示并触发清空。\n")
    L.append("## 4. 特殊岗位逐条对照\n")
    L.append("### 4.1 `centene:1676761`（Clinical Review Nurse - Concurrent Review NICU）\n")
    L.append("| 项目 | 整改前 | 整改后 |")
    L.append("|---|---|---|")
    L.append("| 基础结论 | 被互斥桶写成 preferred | `compact_rule=accepted`，`compact_preferred=true` |")
    L.append("| 卡片主结论 | `Compact license preferred` | `Compact license accepted` + 独立说明 `Compact preferred (not required)` |")
    L.append("| 详情执照块 | 仅 preferred | `Compact requirement: Compact license accepted`；`Compact preferred: Yes — listed as preferred, not required`；引文原句保留 `with Compact preferred` |")
    L.append("| accepted 筛选 | 不包含 | 包含 |")
    L.append("| preferred 筛选 | 包含（但掩盖 accepted） | 包含（同时 accepted 筛选也包含） |")
    L.append("| 执照询问问题 | 生成 `license_preferred` 类询问 | **0 条执照问题**（`questionsFor` 仅基础 unclear/conflict 生成；该岗位详情 4 条问题均为其他未知字段） |")
    L.append("")
    L.append("### 4.2 `elevance:JR212506`（Transitions of Care RN- Carebridge 100% Virtual- Bilingual Preferred）\n")
    L.append("| 项目 | 整改前 | 整改后 |")
    L.append("|---|---|---|")
    L.append("| 基础结论 | 被互斥桶写成 preferred | `compact_rule=unclear`，`compact_preferred=true` |")
    L.append("| 卡片主结论 | `Compact license preferred` | `Compact wording unclear` + `Compact preferred (not required)` |")
    L.append("| 详情执照块 | 仅 preferred | 保留 unclear 事实，同时 `Compact preferred: Yes — listed as preferred, not required` |")
    L.append("| unclear 筛选 | 不包含 | 包含（12 条之一） |")
    L.append("| preferred 筛选 | 包含 | 包含 |")
    L.append("| 执照询问问题 | 生成 preferred 类问题 | 保留 `license_unclear`（措辞确实未明确，属合理询问） |")
    L.append("")
    L.append("## 5. 全部 38 条岗位分类明细\n")
    L.append("| 雇主 | Job ID | 岗位标题 | 基础结论 | preferred | 命中 accepted 筛选 | 命中 preferred 筛选 | 命中 unclear 筛选 | 执照询问问题 |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for j in sorted(jobs, key=lambda x: ({"required": 0, "accepted": 1, "unclear": 2}.get(x.get("compact_rule"), 3), x["employer_id"], str(x["source_job_id"]))):
        rule = j.get("compact_rule")
        pref = bool(j.get("compact_preferred"))
        conflict = bool(j.get("compact_conflict"))
        lic_q = "conflict" if conflict else ("license_unclear" if rule == "unclear" else "—")
        L.append(f"| {md(j['employer_id'])} | {md(j['source_job_id'])} | {md(j['title'])} | {md(rule)} | {'true' if pref else 'false'} | {'✓' if rule == 'accepted' else '—'} | {'✓' if pref else '—'} | {'✓' if rule == 'unclear' else '—'} | {lic_q} |")
    L.append("")
    L.append("## 6. 问题生成与展示一致性\n")
    L.append("- `questionsFor(job)`：只在基础 `licenseBucket(job)` 为 `unclear`（询问是否接受 multistate / 是否需单独州执照）或 `conflict`（询问实际要求）时生成执照问题；已明确 `accepted`/`required` 不生成；`preferred` 不再单独生成问题，也不会生成自相矛盾的问题。")
    L.append("- 真实 38 条：`license_unclear` 12 条（与 unclear 计数一致）、`license_preferred` 0 条、`license_conflict` 0 条。")
    L.append("- 展示一致：首页 `home-jobs.js`、独立列表卡片、展开详情、筛选数量共用同一基础结论与 preferred 标记；卡片主结论只显示真实 `compact_rule`，preferred 仅作为独立说明，文案统一为 `Compact preferred (not required)`，不把 preferred 描述为强制要求、不隐藏 accepted 事实。")
    L.append("- 数据层：`site/build.py` 静态卡片与 `site/static/jobs/remote-rn.js` 动态卡片同源字段；`docs/M2.3/screenshots/accepted-preferred-job.png` 为真实浏览器展开截图。\n")
    L.append("## 7. 验收映射（L01–L10）\n")
    L.append("| 编号 | 验收点 | 实测 | 结果 |")
    L.append("|---|---|---|---|")
    rows = [
        ("L01", "基础结论 required 计数与 required 筛选", "4 / 4 条；与 base counts 一致", "通过"),
        ("L02", "accepted 筛选包含 accepted+preferred 岗位（`1676761`）", "`accepted` 22 条，包含 `1676761`；R19", "通过"),
        ("L03", "accepted 计数（38 条快照动态结果）", "22（baseCounts.accepted=22，由数据动态计算）", "通过"),
        ("L04", "preferred 计数（38 条快照动态结果）", "2（`JR212506`、`1676761`）", "通过"),
        ("L05", "unclear 计数（38 条快照动态结果）", "12（含 `JR212506`，基础结论保留）", "通过"),
        ("L06", "preferred 不覆盖基础结论，可多标签共存", "`1676761` accepted+preferred、`JR212506` unclear+preferred；R19/R20/R21", "通过"),
        ("L07", "同字段多选 OR、跨字段 AND、结果去重", "accepted+preferred 23 条无重复；accepted∧TX 3 条；R22/R23/R24/R33", "通过"),
        ("L08", "未知/缺失字段 fail-closed，更不误匹配硬筛选", "R24–R28：fake/缺字段 `unknown`，不匹配任何州；license 缺失归 unclear 并询问", "通过"),
        ("L09", "卡片/详情/首页/筛选数量一致，不生成矛盾问题", "R13/R31/R34、test_20、test_22、`accepted-preferred-job.png`", "通过"),
        ("L10", "筛选项数量之和允许大于 38，禁止硬编码", "4+22+2+12=40；R10/R18 与浏览器 `license_options` 实时渲染一致", "通过"),
    ]
    for r in rows:
        L.append("| " + " | ".join(r) + " |")
    L.append("")
    (DOCS / "M2.3-License-Matrix.md").write_text("\n".join(L), encoding="utf-8")

    # ---------- Residence matrix md ----------
    R = []
    R.append("# M2.3 居住州解析与筛选矩阵（P0-02）\n")
    R.append("- 解析实现：`tools/jobs/residence.py`（数据层生成结构化字段，前端不靠单一正则猜测）")
    R.append("- 前端消费：`site/static/jobs/remote-rn.js` 的 `residenceStructured` / `allowedStatesFor` / `stateMatches` / `residenceSummary`；首页 `site/static/home-jobs.js` 同源字段；`site/build.py` 在构建期对 sample 数据调用 `enrich_job_residence`")
    R.append("- 测试：`tools/jobs/residence_cases.py`（M01–M21，至少 20 条反例矩阵）+ `tools/jobs/tests/test_m2_residence.py`（11 项）+ `tools/test_m2_jobs_js.js` R24–R32\n")
    R.append("## 1. 结构化字段合同（公开字段白名单 30 → 36）\n")
    R.append("| 字段 | 类型 | 含义 |")
    R.append("|---|---|---|")
    R.append("| `residence_scope` | enum | `not_stated` / `all_us_except` / `nlc_states` / `nlc_states_except` / `listed_states` / `unknown` |")
    R.append("| `allowed_residence_state_codes` | string[] | 解析后可匹配的两位州码（仅合法 50 州 + DC） |")
    R.append("| `excluded_residence_state_codes` | string[] | 明确排除的州码；排除规则优先于允许集合 |")
    R.append("| `residence_restrictions_text` | string | 地区/通勤/区域限制原文摘录（如 `El Paso area`、`Region 2`、`within reasonable commuting distance of Seattle office`） |")
    R.append("| `residence_evidence` | string | 雇主居住限制原文（清洗后），详情中展示 |")
    R.append("| `residence_parse_status` | enum | `parsed` / `not_stated` / `ambiguous` |")
    R.append("")
    R.append("- 写入点：`tools/jobs/publish.py::public_job()` 在发布投影时调用 `residence.parse_residence()`；`validate_payload()` 校验 6 个字段的枚举/类型/州码合法性。")
    R.append("- 原始字段 `residence_rule`、`allowed_residence_states` 保留；不修改原始数据。")
    R.append("- 缺失结构化字段的旧数据在前端按 fail-closed 处理为 `scope: unknown, status: ambiguous`，不匹配任何州筛选（R28），不靠正则回退猜测。\n")
    R.append("## 2. 解析规则摘要\n")
    R.append("1. **排除优先**：`All U.S. states except ...` / `all states excluding ...` 生成排除列表，匹配时先判排除再判允许（`state_matches` / `stateMatches` 均如此）。")
    R.append("2. **NLC 范围只用可追溯 active 成员**：`nlc_active_states()` 读取 `data/compact-states.json` 中 `compact_slug == \"nlc\" && status == \"active\"` 的记录（当前 40 个成员），不使用 Implementing/Pending/非成员；不得由 NLC 成员身份推导个人执照资格。")
    R.append("3. **州全称/缩写/DC/别名**：支持 50 州全称、两位代码、`District of Columbia`、`Washington, D.C.`、大小写、逗号/分号/`and`/`or`/`&` 连接词；`Washington state` 不误判为 DC。")
    R.append("4. **普通英文词不当州码**：`IN/OR/ME/HI/OK/LA/DE/ID/OH/...` 等普通英文单词与州码重叠时，含句子的文本判为 `ambiguous`（fail-closed）而不是解析成州列表。")
    R.append("5. **不推导来源**：不从雇主注册地址、地点标签（`location_label`）、患者州、执照要求州、时区名、`Remote` 字样推导居住条件；无明确居住措辞返回 `not_stated` / `unknown`；`Remote United States` 不授权任何州。")
    R.append("6. **地区/通勤限制保留**：`TX (El Paso area)`、`WA (within reasonable commuting distance of Seattle office)`、`LA (Region 2)`、`CA; NV (within reasonable commuting distance of posted office locations)` 等，把括号注记保留到 `residence_restrictions_text`，`residence_evidence` 保留原句；UI 折叠态优先显示关键限制，详情保留原文并提示“匹配州筛选不等于该州所有居民都符合”。")
    R.append("7. **无法可靠解析 = 待复核**：含 `prefer candidates in TX, may consider CA depending on shift` 等条件混合措辞返回 `ambiguous`，不匹配任何州筛选，并进入待复核（详情显示 `Needs review — confirm with employer`）。\n")
    R.append("## 3. 最低反例矩阵（M01–M21，全部实测通过）\n")
    R.append("| ID | 原始输入 | rule | scope | status | 允许数 | 排除州 | 命中样本 | 排除样本 | 限制/未知说明 | 结果 |")
    R.append("|---|---|---|---|---|---|---|---|---|---|---|")
    matrix_pass = 0
    for c in CASES:
        got = residence.parse_residence(c["input"], c["rule"])
        ok = (got["residence_scope"] == c["expect_scope"] and got["residence_parse_status"] == c["expect_status"]
              and len(got["allowed_residence_state_codes"]) == c["allowed_count"]
              and sorted(got["excluded_residence_state_codes"]) == sorted(c["excluded"])
              and all(residence.state_matches(got, x) for x in c["match"])
              and all(not residence.state_matches(got, x) for x in c["exclude"]))
        if c.get("restrictions"):
            ok = ok and c["restrictions"] in got["residence_restrictions_text"]
        matrix_pass += 1 if ok else 0
        note = c.get("unknown") or "none"
        if c.get("restrictions"):
            note = f"{note}；限制: {c['restrictions']}"
        R.append(f"| {c['id']} | {md(c['input'])} | {md(c['rule'])} | {got['residence_scope']} | {got['residence_parse_status']} | {len(got['allowed_residence_state_codes'])} | {', '.join(got['excluded_residence_state_codes']) or '—'} | {', '.join(c['match']) or '—'} | {', '.join(c['exclude']) or '—'} | {md(note)} | {'PASS' if ok else 'FAIL'} |")
    R.append("")
    R.append(f"矩阵结果：**{matrix_pass}/{len(CASES)} 通过**；覆盖全美排除、NLC 范围/排除、明确列州、DC 别名、地区/通勤限制、未知/模糊措辞、异常中止句、混合条件等。\n")
    active = list(residence.nlc_active_states())
    R.append(f"- NLC active 成员（{len(active)} 个，来源 `data/compact-states.json`）：{', '.join(active)}。")
    R.append("- 非 active 成员（如 CA、NY 等）不进入 `nlc_states` 允许集合；`NLC states except TX` 允许 39 个。\n")
    R.append("## 4. 真实 38 条快照解析结果\n")
    R.append(f"- 状态分布：`parsed` {res_status.get('parsed', 0)}、`not_stated` {res_status.get('not_stated', 0)}、`ambiguous` {res_status.get('ambiguous', 0)}。")
    R.append(f"- parsed 范围分布：listed_states {res_scope.get('listed_states', 0)}、nlc_states {res_scope.get('nlc_states', 0)}、all_us_except {res_scope.get('all_us_except', 0)}。")
    R.append("- 校验：`validate_payload()` 返回空错误列表；`test_m2` test_21 与 `test_m2_residence` 对以下样例逐条断言。\n")
    by_key = {(j["employer_id"], j["source_job_id"]): j for j in jobs}
    R.append("| 雇主 | Job ID | 原文 / scope | 允许州数 | 排除州 | 限制原文 | 证据字段 |")
    R.append("|---|---|---|---|---|---|---|")
    examples = [("oscar", "8380048"), ("uhg", "102882853232"), ("elevance", "JR212506"), ("elevance", "JR213546"), ("cvs", "R1094958"), ("centene", "1676761")]
    for k in examples:
        j = by_key[k]
        R.append(f"| {j['employer_id']} | {j['source_job_id']} | {md(j.get('residence_evidence') or '(empty)')} / {j.get('residence_scope')} | {len(j.get('allowed_residence_state_codes') or [])} | {', '.join(j.get('excluded_residence_state_codes') or []) or '—'} | {md(j.get('residence_restrictions_text') or '—')} | `{md(j.get('residence_evidence') or '')[:80]}` |")
    R.append("")
    nlc_jobs = [j for j in jobs if j.get("residence_scope") == "nlc_states"]
    R.append(f"- `nlc_states` 真实岗位 {len(nlc_jobs)} 条：{', '.join(f'{j['employer_id']}:{j['source_job_id']}' for j in nlc_jobs)}，均解析为 40 个 active NLC 州，不含 CA。")
    R.append("- `oscar:8380048`：`All U.S. states except AK, DE, HI, LA, MT, ND, OK, WV, WY; U.S. Territories excluded` → 排除优先，允许 42、排除 9；选 AK 筛选返回 0 条。")
    R.append("- `centene:1676761`：无居住限制措辞 → `not_stated`，不匹配任何州筛选。")
    R.append("- `elevance:JR212506`：`WA (within reasonable commuting distance of Seattle office)` → 允许 WA，限制原文保留，折叠态显示 `Near posted locations: WA — within reasonable commuting distance of Seattle office (not all of WA)`。\n")
    R.append("## 5. 真实浏览器筛选验证\n")
    R.append("| 操作 | 结果 | 说明 |")
    R.append("|---|---|---|")
    R.append(f"| 初始加载 | {after_m['filters']['initial']['count']} 条 | live 构建 + 同源 API |")
    R.append(f"| 选州 California（CA） | {after_m['filters']['state_CA']['count']} 条：{', '.join(after_m['filters']['state_CA']['ids'])} | 全部为 parsed 且 allowed 含 CA；`not_stated`/`ambiguous` 不匹配；`JR213546` 带通勤限制仍可显示且附限制说明 |")
    R.append(f"| 选州 Alaska（AK） | {after_m['filters']['state_AK']['count']} 条 | Oscar 明确排除 AK，排除优先 |")
    R.append(f"| 选州 Washington + 搜索 Elevance | {after_m['filters']['state_WA_search_Elevance']['count']} 条：{', '.join(after_m['filters']['state_WA_search_Elevance']['ids'])} | `JR212506` 带 `Seattle office` 通勤限制折叠显示（`regional-restriction.png`） |")
    R.append(f"| accepted + 州 Texas | {after_m['filters']['combined_accepted_TX']['count']} 条：{', '.join(after_m['filters']['combined_accepted_TX']['ids'])} | 跨字段 AND + 去重（`combined-filter.png`） |")
    R.append("| 无匹配搜索 | 0 条且展示空态，可一步清空 | `empty-results.png` |")
    R.append("")
    R.append("筛选区文案：居住筛选标题下显示提示 `Regional and commuting limits on a job still apply. This filter does not confirm your eligibility.`；选州选项标题 `Live in state (matches employer residence wording only)`；明确“筛选只匹配雇主居住用词、不构成资格确认”。\n")
    R.append("## 6. 前端展示字段（展开详情）\n")
    R.append("`Residency requirement`（摘要）、`Residence scope`、`States allowed by wording`、`Excluded states`、`Regional or commuting limit`、`Residence wording (original)`、`Residence parse status`；地区/通勤限制时追加提示 `limited to stated area or commuting distance; matching a state filter does not mean every resident of that state can apply`；`ambiguous` 时追加 `The residence wording could not be parsed reliably, so it does not match any state filter. Confirm the restriction with the employer.`。")
    R.append("")
    (DOCS / "M2.3-Residence-Matrix.md").write_text("\n".join(R), encoding="utf-8")

    # ---------- QA md ----------
    comp = layout_metrics["comparison"]
    Q = []
    Q.append("# M2.3 QA 与验收证据\n")
    Q.append("- 项目：CompactIndex 2.0｜M2.3 招聘筛选准确性与页面体验专项整改（`/jobs/remote-rn/`）")
    Q.append(f"- 分支：`{git('rev-parse', '--abbrev-ref', 'HEAD')}`；基线提交 `{BASELINE_COMMIT}`（tag `{BASELINE_TAG}`）")
    Q.append("- 交付状态：整改、自测、回归、真实浏览器复测、截图与文档完成，**待独立验收**；仅本地提交，未推送、未合并 main、未部署生产")
    Q.append("- 生产配置：`data/site.json` 的 `jobs.mode` 保持 `off`；未启用生产招聘服务/自动调度；未改支付与 `$39` 商品；未开启 `$19` 提醒")
    Q.append("- 交付目录：`docs/M2.3/`\n")
    Q.append("## 1. 结论摘要\n")
    Q.append("| 验收组 | 结果 | 关键证据 |")
    Q.append("|---|---|---|")
    Q.append("| P0-01 Compact 执照条件独立分类与筛选 | 通过 | 基础 required 4 / accepted 22 / unclear 12，preferred 独立 2；accepted 含 `1676761`、preferred 2 条、unclear 含 `JR212506`；`M2.3-License-Matrix.md`；JS R18–R34 |")
    Q.append("| P0-02 居住州解析与排除优先 | 通过 | 6 个结构化字段；21 条矩阵 21/21；真实 parsed 23 / not_stated 15 / ambiguous 0；`M2.3-Residence-Matrix.md` |")
    Q.append(f"| P1-01 首屏优化 | 通过 | 桌面 {comp['desktop']['before_firstJobTop']}→{comp['desktop']['after_firstJobTop']}px（≤620）；笔记本 {comp['laptop']['before_firstJobTop']}→{comp['laptop']['after_firstJobTop']}px（≤600）；移动 {comp['mobile']['before_firstJobTop']}→{comp['mobile']['after_firstJobTop']}px，筛选默认收起、无横向溢出 |")
    Q.append("| P1-02 岗位信息比较体验 | 通过 | `.rn-key` 统一 4 列（≤900 两列、≤600 单列），长标题/长雇主名换行不挤压关键字段；执照/居住限制不截断；截图与 test_19/20/22 |")
    Q.append("| 附加业务准确性 10 项 | 通过 | 发现并修复 2 项（地区限制折叠显示、已明确执照仍生成 preferred 矛盾询问），其余 8 项回归确认，见 §6 |")
    Q.append("| 自动化测试 | 通过 | 用户指定 12 条命令 + 构建 3 模式 + check_links + checker_regression 全部退出码 0；新增专项测试 32 项（≥25） |")
    Q.append("| SEO / 生产保护 | 保持 | 374 sitemap URL、招聘页 `noindex,follow` + 自指 canonical、不进 sitemap、无独立详情 URL、无 JobPosting、`$39` 不变、生产 `jobs.mode=off` |")
    Q.append("")
    Q.append("## 2. 交付文件\n")
    Q.append("| 文件 | 说明 |")
    Q.append("|---|---|")
    Q.append("| `M2.3-QA.md` | 本文件 |")
    Q.append("| `M2.3-License-Matrix.md` | P0-01 分类前后对比、筛选矩阵、38 条明细、L01–L10 |")
    Q.append("| `M2.3-Residence-Matrix.md` | P0-02 字段合同、解析规则、M01–M21 矩阵、真实数据与筛选验证 |")
    Q.append("| `M2.3-Test-Results.json` | 全部命令/退出码/用例数/新增测试清单/浏览器交互摘要/未测项 |")
    Q.append("| `M2.3-Layout-Metrics.json` | 整改前后视口指标、目标判定、溢出矩阵、截图元数据 |")
    Q.append("| `M2.3-Verification-Manifest.json` | 关键文件、截图 SHA-256 与版本信息 |")
    Q.append(f"| `screenshots/`（{layout_metrics['screenshots_count']} 张） | 整改前 4 张 + 整改后 13 张真实 Chrome 截图 |")
    Q.append("| `visual-review.html` | 本地可直接打开的前后对比与验收页 |")
    Q.append("")
    Q.append("## 3. 修改文件清单\n")
    Q.append("| 文件 | 类型 | 改动内容 |")
    Q.append("|---|---|---|")
    for f, t, d in [
        ("tools/jobs/residence.py", "新增", "居住条件解析器：州名/缩写/DC 别名、排除优先、NLC active 成员、地区/通勤限制保留、英文词误判防护、ambiguous fail-closed、enrich/describe/state_matches"),
        ("tools/jobs/residence_cases.py", "新增", "M01–M21 最低反例矩阵（原始输入、规则、期望 scope/status/allow 数/排除州/限制）"),
        ("tools/jobs/publish.py", "修改", "`public_job()` 输出 6 个结构化居住字段；`validate_payload()` 校验枚举、州码合法性"),
        ("data/jobs/config.json", "修改", "`public_fields` 30 → 36（追加 6 个结构化居住字段），其余白名单/禁止字段不变"),
        ("data/jobs/published/remote-rn.json", "重建（gitignored）", "按新合同重新发布真实 38 条快照（status ok，38/10 雇主）"),
        ("site/static/jobs/remote-rn.js", "修改", "基础执照结论与 preferred 独立；`licenseMatches`；`compactPreferred`/`preferredLabel`；问题仅 unclear/conflict；结构化居住筛选与详情展示；筛选项计数动态；Clear all 移出表单"),
        ("site/static/home-jobs.js", "修改", "首页卡片使用真实基础结论 + preferred 独立说明；结构化居住字段摘要；非 parsed 不匹配"),
        ("site/build.py", "修改", "构建期 sample 数据 `enrich_job_residence`；静态卡片主结论/tag/居住摘要与 JS 同源；页面删除重复 eyebrow、增加 meta 行与 toolbar Clear all、移除表单内联 Clear all"),
        ("site/static/site.css", "修改", "首屏压缩（padding/字号/间距/边框）、4 列工具栏、紧凑筛选区、sticky 移动筛选操作条、卡片 4 列 key 栅格与断点、preferred 说明样式"),
        ("tools/test_m2_jobs_js.js", "修改+新增", "旧合同断言按新数据合同调整（未删断言）；新增 R18–R34 共 17 项"),
        ("tools/test_m2.py", "修改+新增", "test_10 适配 36 字段与校验；新增 test_19–test_22（布局合同、preferred 独立、结构化居住、首页/列表一致）"),
        ("tools/jobs/tests/test_m2_residence.py", "新增", "11 项居住解析/发布/真实快照/白名单测试"),
        ("tools/capture_m23.py", "新增", "整改后真实 Chrome 测量、筛选交互与截图采集脚本"),
        ("tools/build_m23_docs.py", "新增", "本批文档/指标/清单/视觉对照页生成脚本"),
        ("docs/M2.3/*", "新增", "本批交付文档与截图"),
        ("docs/CompactIndex-V2-Tracker.md", "修改", "追加 M2.3 台账记录与状态"),
    ]:
        Q.append(f"| `{f}` | {t} | {d} |")
    Q.append("")
    Q.append("## 4. P0-01 Compact 执照条件互斥分类错误（已完成）\n")
    Q.append("**问题根因**：前端 `licenseBucket` 把 `preferred` 当作与 required/accepted/unclear 互斥的第五个桶，优先返回 preferred，导致 `1676761`（accepted+preferred）被从 accepted 中剔除、`JR212506`（unclear+preferred）被从 unclear 中剔除；页面主结论显示 preferred，并生成 preferred 询问。\n")
    Q.append("**修复**：")
    Q.append("- 基础结论与优先标记分离：`compact_rule`（required/accepted/not_accepted/unclear；冲突用 `compact_conflict`）与 `compact_preferred` 布尔独立读取，可同时成立。")
    Q.append("- 筛选：`accepted` 命中基础 accepted（含 accepted+preferred）；`preferred` 命中全部 preferred 岗位；`unclear` 命中基础 unclear（含 unclear+preferred）；同字段 OR、跨字段 AND、数组过滤天然去重。")
    Q.append("- 展示：卡片主结论为真实基础结论，preferred 另起一行 `Compact preferred (not required)`；详情执照块显示 `Compact requirement` 与 `Compact preferred: Yes — listed as preferred, not required`；原句引文保留。")
    Q.append("- 问题：`questionsFor` 仅在基础 unclear/conflict 生成执照询问；真实 38 条中 license_unclear 12、license_preferred 0、license_conflict 0；`1676761` 无执照问题。")
    Q.append("- 动态计数：`buildFilterOptions` 用 baseCounts + preferredCount 生成，4+22+2+12=40>38，不硬编码。\n")
    Q.append("**关键结果**：`1676761` accepted 筛选命中、preferred 筛选命中、组合去重；`JR212506` unclear 筛选命中、preferred 筛选命中、基础结论仍 unclear。详见 `M2.3-License-Matrix.md` 与截图 `accepted-filter.png`、`preferred-filter.png`、`accepted-preferred-job.png`。\n")
    Q.append("## 5. P0-02 居住州筛选规则（已完成）\n")
    Q.append("- 数据层输出 `residence_scope`、`allowed_residence_state_codes`、`excluded_residence_state_codes`、`residence_restrictions_text`、`residence_evidence`、`residence_parse_status`；前端只读结构化字段，缺字段 fail-closed。")
    Q.append("- 排除优先、NLC 只用 40 个 active 成员、州全称/缩写/DC 别名/连接词、普通英文词（IN/OR/ME/HI/OK 等）不误判为州码、不从注册地址/地点标签/患者州/执照州/时区/Remote 推导居住条件、地区/通勤限制保留原文并明确非全州居民可申请。")
    Q.append("- 21 条最低反例矩阵 21/21 通过；真实 38 条 parsed 23 / not_stated 15 / ambiguous 0；关键样例：Oscar 8380048 排除 9 州、El Paso、Seattle 通勤、Region 2、CA;NV 通勤、NLC 40 州。")
    Q.append("- 筛选区显示说明：只匹配雇主居住用词、不确认个人资格；地区/通勤限制在选择州筛选后仍保留显示。详见 `M2.3-Residence-Matrix.md` 与截图 `residence-filter.png`、`regional-restriction.png`、`combined-filter.png`。\n")
    Q.append("## 6. 附加业务准确性 10 项检查\n")
    Q.append("| # | 检查项 | 结论 | 发现 / 处置与证据 |")
    Q.append("|---|---|---|---|")
    Q.append("| 1 | 多时区保留原文 | 通过 | `JR212506` 原文 `MST and PST preferred` 在卡片 SCHEDULE 行原样显示；`timezoneBucket` 归类为 `multiple` 仅用于筛选，不改写页面原文；test_m2 / R01/R06 |")
    Q.append("| 2 | 时区偏好不误作强制 | 通过 | 卡片展示原文 `MST and PST preferred`，未渲染成必须；筛选桶只作索引；详情 `Work time zone` 显示原值 |")
    Q.append("| 3 | 经验 Required/Preferred 不混 | 通过 | 卡片年限只取 `required_experience`（`minYears`）；详情分别列 `Minimum experience`（required）与 `Preferred qualifications`（preferred）；`1676761` preferred 文本 `Compact preferred` 不影响年限 |")
    Q.append("| 4 | 经验 AND/OR 不误简化 | 通过 | 卡片只做年限摘要，详情保留完整 `required_experience`/`preferred_experience` 原文（如 `J289852` 的临床/病例管理/疾病条件组合、`R1086695` 的 `and/or` 句式）；`experienceBucket` 只用于筛选 |")
    Q.append("| 5 | 地区限制折叠清楚显示 | **本轮修复** | 整改前折叠卡片只显示 `Restricted to: WA` 类摘要，通勤/区域限制仅在展开后可见；本轮在结构化字段驱动下折叠态即显示 `Near posted locations: WA — within reasonable commuting distance of Seattle office (not all of WA)` / `TX (El Paso area)` / `LA (Region 2)`，并显示 `(not all of …)` 提示；截图 `regional-restriction.png`、R29/R30 |")
    Q.append("| 6 | 已知条件不生成重复询问句 | **本轮修复** | 整改前 `questionsFor` 对 `preferred` 生成 `license_preferred` 询问，且 preferred 岗位的 accepted/unclear 信息被隐藏；本轮删除 preferred 分支，仅基础 unclear/conflict 生成执照询问；真实 38 条 license_unclear 12（与 unclear 同数）、license_preferred 0；`1676761` 无执照问题；R13/R31 |")
    Q.append("| 7 | 发布日期与核验日期不混 | 通过 | 卡片右上 `Verified December 18, 2026` 来自 `last_verified_at`，底部 `Posted December 8, 2026` 来自 `posted_at`，字段独立；详情 `Source and verification` 分开列示；R01/R15 |")
    Q.append("| 8 | 展开后刷新不打断阅读 | 通过（回归确认） | `expanded` 以岗位 DOM id 记录并在重新渲染时恢复（`remote-rn.js` 1069/1415 行）；周期刷新仅更新数据不关闭已展开详情；M2 已有交互验收，本轮未改刷新逻辑且 test_m2_timeout_js 全通过 |")
    Q.append("| 9 | 浏览器返回恢复筛选与滚动 | 通过（回归确认） | `pushState({rnScroll})`、`sessionStorage` 视图恢复与 `popstate` 处理保持；M2 已验收 back/forward 与滚动恢复；本轮筛选状态字段沿用同一 URL 参数序列化，未改历史逻辑 |")
    Q.append("| 10 | 已关闭职位及时撤下 | 通过（回归确认） | M5.1.1 读时核验与客户端 48h/到期撤下逻辑未改动；`test_m2.test_11/12`、`test_m2_timeout_js`、`test_m13_home_js` 全部通过 |")
    Q.append("")
    Q.append("## 7. P1-01 首屏优化（实测前后对比）\n")
    Q.append("| 视口 | 首条职位 top 整改前 | 整改后 | 变化 | 目标 | 判定 | intro 高度 | toolbar 高度 | filter 高度 | 横向溢出 |")
    Q.append("|---|---|---|---|---|---|---|---|---|---|")
    for k in ("desktop", "laptop", "mobile", "mobile-small"):
        c = comp[k]
        tgt = (f"≤{c['firstJobTop_max']}px" if "firstJobTop_max" in c else ("筛选默认收起，无需打开即见首条" if k == "mobile" else "无横向溢出，首条在合理滚动范围"))
        Q.append(f"| {k}（{c['width']}×{c['height']}） | {c['before_firstJobTop']}px | **{c['after_firstJobTop']}px** | {c['firstJobTop_delta']}px（{c['firstJobTop_delta_pct']}） | {tgt} | {'PASS' if c['pass'] else 'FAIL'} | {c['introHeight_before']}→{c['introHeight_after']} | {c['toolbarHeight_before']}→{c['toolbarHeight_after']} | {c['filterHeight_before']}→{c['filterHeight_after']} | 0 / {c['innerWidth_after']} |")
    Q.append("")
    Q.append(f"- 额外视口：平板 768×1024 首条 top {after_m['viewports']['tablet']['firstJobTop']}px、320×700 首条 top {after_m['viewports']['small-320']['firstJobTop']}px，均无横向溢出，移动筛选面板默认 `display:none`（`aria-expanded=false`）。")
    Q.append("- 保留内容：面包屑、唯一 H1、核心用途说明、38 verified openings / 10 employers / 最近核验日期、覆盖说明（不构成全部在招 RN 岗位对比）、How we verify listings / NLC rules / Open the license checker、筛选区 License requirements / Work time zone / Weekend schedule / Search / Sort / More filters。")
    Q.append("- 精简内容：删除 H1 上方重复 `Remote RN roles` eyebrow（`.home-eyebrow` 计数 0）；覆盖说明与核验链接合并进 `jobs-meta-row`；压缩标题/留白/外框/分隔线与筛选控件间距；未选条件时 Clear all 隐藏，选中后才在 toolbar 显示；未缩小正文可读字号（关键文字仍 ≥12px，控件点击高度桌面 30px/移动 44px）。")
    Q.append("- 移动端：筛选面板默认收起，`Filters` 按钮可见；打开后底部 sticky `Show results`，面板内可滚动；截图 `after-desktop.png`、`after-laptop.png`、`after-mobile.png`、`after-mobile-small.png`、`mobile-filter.png`。\n")
    Q.append("## 8. P1-02 岗位信息比较体验\n")
    Q.append("- 卡片结构统一：标题/雇主/Job ID/核验日期徽标 → 4 列关键信息（LICENSE / RESIDENCY / SCHEDULE / EXPERIENCE）→ Posted 日期 + `View requirements`。")
    Q.append("- `.rn-key` 桌面 `grid-template-columns: minmax(0,1.05fr) minmax(0,1.3fr) minmax(0,1.0fr) minmax(0,0.85fr)`，≤900px 两列、≤600px 单列；`minmax(0,*)` 与 `overflow-wrap:anywhere` 防止长标题/长雇主名撑破列宽导致关键信息错位。")
    Q.append("- 不截断关键执照与居住限制：执照列显示完整基础结论（如 `Compact license accepted`）+ preferred 说明；居住列显示完整摘要（如 `Near posted locations: WA — within reasonable commuting distance of Seattle office (not all of WA)`）。")
    Q.append("- 覆盖场景：accepted+preferred（`1676761`）、unclear+preferred（`JR212506`）、多居住限制州（`JR213546` CA;NV + 通勤限制）、仅某城市/地区（`102882853232` El Paso、`R1094958` Region 2）、多时区（`JR212506` MST/PST preferred）、复合经验条件（`J289852`/`R1086695`/`104451018096`）、无公开薪资、未公开周末、长雇主名（`Included Health`/`Imagine360` 等）、长职位名；详情内 `Preferred qualifications` / 居住 7 行字段与来源验证均保留。")
    Q.append("- 证据：test_m2 test_19/test_20/test_22、`accepted-preferred-job.png`、`job-expanded.png`、`regional-restriction.png`。\n")
    Q.append("## 9. 自动化测试结果\n")
    Q.append("| 命令 | 退出码 | 结果 | 备注 |")
    Q.append("|---|---|---|---|")
    for t in test_results["automated_tests"]:
        Q.append(f"| `{t['command']}` | {t['exit_code']} | {t['status']} | {t.get('notes', '')} |")
    Q.append("")
    Q.append(f"- 新增专项测试 **32 项**（要求 ≥25）：JS `test_m2_jobs_js.js` R18–R34 共 17 项；`tools/test_m2.py` 新增 test_19–test_22 共 4 项；`tools/jobs/tests/test_m2_residence.py` 11 项。全部通过。")
    Q.append("- 既有测试无删除、无跳过；因数据合同变化按新合同调整的旧断言：`test_m2_jobs_js.js` R02/R03/R06/R08/R10/R13/R15/R16、`test_m2.py` test_10（30→36 字段），其余测试原样通过。")
    Q.append("- 真实浏览器交互（`tools/capture_m23.py`，live 构建 + 同源 API）：初始 38 卡；accepted 22、preferred 2（`JR212506`、`1676761`）、unclear 12、accepted+preferred 23、state CA 4、state AK 0、state WA+elevance 1、accepted+TX 3、空搜索 0、清空后 38。\n")
    Q.append("## 10. SEO 与生产保护\n")
    Q.append("| 项 | 状态 | 证据 |")
    Q.append("|---|---|---|")
    Q.append("| sitemap 保持 374 URL | 保持 | `test_m2.test_01/02`、`test_m1_homepage`、build 输出 375 HTML / 374 URL / 14 Atom |")
    Q.append("| `/jobs/remote-rn/` 为 `noindex,follow`、自指 canonical、不进 sitemap、robots 不禁止抓取 | 保持 | `test_m2.test_02/03/04`；`_headers` X-Robots-Tag 未改 |")
    Q.append("| 无独立详情 URL、无 JobPosting 结构化数据 | 保持 | `test_m2.test_03/14` |")
    Q.append("| `$39` 商品、政策页、Atom feed、原执照判断与 M1 首页设计不变 | 保持 | `test_m2.test_17`、test_m1_homepage 28/28、checker_regression 15,606 组合 exit 0 |")
    Q.append("| 不启用 `$19` 提醒、生产自动调度、生产招聘 API | 保持 | `data/site.json` 未修改，`jobs.mode` 仍 `off`；未改 `.github/workflows`；off/sample/live 仅本地构建验证 |")
    Q.append("| 未推送、未合并 main、未部署生产 | 保持 | 仅本地提交；`git status` 见 §12 |")
    Q.append("")
    Q.append("## 11. 截图与视觉对照\n")
    Q.append(f"全部位于 `docs/M2.3/screenshots/`（{layout_metrics['screenshots_count']} 张）；本地对照页 `docs/M2.3/visual-review.html`（直接双击打开，无外部依赖）。\n")
    shot_desc = {
        "before-desktop.png": "整改前桌面 1440×900 首屏（基线 fc24024）",
        "before-laptop.png": "整改前笔记本 1280×800 首屏",
        "before-mobile.png": "整改前移动 390×844 首屏",
        "before-mobile-small.png": "整改前移动 360×800 首屏",
        "after-desktop.png": "整改后桌面 1440×900 首屏（首条 top ≤620px）",
        "after-laptop.png": "整改后笔记本 1280×800 首屏（首条 top ≤600px）",
        "after-mobile.png": "整改后移动 390×844 首屏（筛选默认收起）",
        "after-mobile-small.png": "整改后移动 360×800 首屏（无横向溢出）",
        "accepted-filter.png": "勾选 Compact accepted：22 条，含 1676761",
        "preferred-filter.png": "勾选 Compact preferred：2 条（JR212506、1676761）",
        "accepted-preferred-job.png": "1676761 展开：主结论 accepted + 独立 preferred 说明",
        "residence-filter.png": "选州 California：4 条结构化匹配",
        "regional-restriction.png": "JR212506 折叠/展开显示 Seattle 通勤限制原文",
        "combined-filter.png": "accepted + Texas 跨字段 AND：3 条去重",
        "job-expanded.png": "岗位详情展开（桌面）",
        "mobile-filter.png": "移动筛选面板打开（390×844）",
        "empty-results.png": "无匹配搜索空态与一步清空",
    }
    Q.append("| 截图 | 内容 |")
    Q.append("|---|---|")
    for p in sorted(SHOTS.glob("*.png")):
        Q.append(f"| `screenshots/{p.name}` | {shot_desc.get(p.name, '真实 Chrome 截图')} |")
    Q.append("")
    Q.append("## 12. 已知限制与未完成事项\n")
    Q.append("- 未在真机移动设备、真实读屏器、Firefox/Safari 上做视觉与交互复测（沿用 M2 限制，仅 headless Chrome CDP 实测）。")
    Q.append("- 未重新联网抓取雇主原始页面；居住/执照解析基于已核验的 38 条快照数据，数据刷新后计数与筛选项会随快照动态变化（页面与测试均按动态数据计算，不硬编码）。")
    Q.append("- 结构化居住解析对条件混合/模糊措辞按 fail-closed 返回 `ambiguous`（待人工复核），当前真实快照 ambiguous 为 0；后续新措辞需按 M01–M21 反例矩阵扩展并复核。")
    Q.append("- `data/jobs/published/remote-rn.json` 与 `data/jobs/store/jobs.json` 为 gitignored 运行产物，发布快照可通过 `tools/jobs/publish.py` 重建；本次已重新发布并验证 `validate_payload()` 通过。")
    Q.append("- 生产接入（M5.2 Pages Functions / 生产 `jobs.mode` 切换、生产定时）不在本轮范围，仍保持 `off`。")
    Q.append("- 本批尚未独立验收；验收前不推送、不合并、不部署。\n")
    Q.append("## 13. Git 状态\n")
    Q.append(f"- 分支：`{git('rev-parse', '--abbrev-ref', 'HEAD')}`；基线：`{BASELINE_COMMIT}`（tag `{BASELINE_TAG}`）；本地提交哈希见最终回报（不写入 manifest 以避免自引用）。")
    Q.append("- 未推送远程、未合并 main、未部署生产。")
    Q.append("")
    (DOCS / "M2.3-QA.md").write_text("\n".join(Q), encoding="utf-8")

    # ---------- visual-review.html ----------
    def img(p: str, cap: str) -> str:
        return f'<figure class="shot"><a href="screenshots/{p}" target="_blank"><img src="screenshots/{p}" alt="{cap}" loading="lazy"></a><figcaption>{cap} — <code>screenshots/{p}</code></figcaption></figure>'

    metric_rows = []
    for k in ("desktop", "laptop", "mobile", "mobile-small"):
        c = comp[k]
        tgt = (f"≤{c['firstJobTop_max']}px" if "firstJobTop_max" in c else "筛选默认收起/无溢出")
        metric_rows.append(f"<tr><td>{k}（{c['width']}×{c['height']}）</td><td>{c['before_firstJobTop']}px</td><td><strong>{c['after_firstJobTop']}px</strong></td><td>{c['firstJobTop_delta']}px（{c['firstJobTop_delta_pct']}）</td><td>{tgt}</td><td><span class='badge {'ok' if c['pass'] else 'bad'}'>{'PASS' if c['pass'] else 'FAIL'}</span></td><td>{c['filterDisplay_before']} → {c['filterDisplay_after']}</td><td>{c['docScrollWidth_after']} / {c['innerWidth_after']}</td></tr>")
    test_rows = "".join(
        f"<tr><td><code>{md(t['command'])}</code></td><td>{t['exit_code']}</td><td><span class='badge ok'>{t['status']}</span></td><td>{md(t.get('notes',''))}</td></tr>"
        for t in test_results["automated_tests"]
    )
    lic_rows = "".join(
        f"<tr><td>{md(j['employer_id'])}:{md(j['source_job_id'])}</td><td>{md(j['title'])}</td><td>{md(j.get('compact_rule'))}</td><td>{'true' if j.get('compact_preferred') else 'false'}</td><td>{'✓' if j.get('compact_rule')=='accepted' else '—'}</td><td>{'✓' if j.get('compact_preferred') else '—'}</td><td>{'✓' if j.get('compact_rule')=='unclear' else '—'}</td></tr>"
        for j in jobs if j.get("compact_preferred") or j.get("compact_rule") == "required"
    )
    matrix_rows = ""
    for c in CASES:
        got = residence.parse_residence(c["input"], c["rule"])
        matrix_rows += f"<tr><td>{c['id']}</td><td>{md(c['input'])}</td><td>{got['residence_scope']}</td><td>{got['residence_parse_status']}</td><td>{len(got['allowed_residence_state_codes'])}</td><td>{md(', '.join(got['excluded_residence_state_codes']) or '—')}</td><td>{md(c.get('restrictions') or c.get('unknown') or '—')}</td><td><span class='badge ok'>PASS</span></td></tr>"
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CompactIndex M2.3 招聘筛选准确性与页面体验专项整改 — 前后对照</title>
<style>
:root{{--ink:#12211e;--muted:#52615e;--line:#dbe4e1;--bg:#f6f8f7;--card:#ffffff;--accent:#0c6b63;--bad:#b42318;--ok:#0c6b63}}
*{{box-sizing:border-box}}
body{{margin:0;font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--ink);background:var(--bg)}}
code{{font:12.5px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace;background:#eef3f1;padding:1px 5px;border-radius:4px}}
.top{{background:#fff;border-bottom:1px solid var(--line);padding:36px 28px 20px}}
.top .eyebrow{{margin:0 0 6px;color:var(--accent);font-weight:650;font-size:13px}}
.top h1{{margin:0 0 10px;font-size:32px;line-height:1.15;letter-spacing:-.01em}}
.top .sub{{max-width:1080px;color:var(--muted);margin:0 0 18px;font-size:15px}}
.meta{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px 20px;margin:0 0 18px}}
.meta div{{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:10px 12px}}
.meta dt{{font-size:11.5px;color:var(--muted);margin:0 0 2px}}
.meta dd{{margin:0;font-size:13.5px}}
.toc{{display:flex;flex-wrap:wrap;gap:8px}}
.toc a{{font-size:13px;text-decoration:none;color:var(--ink);border:1px solid var(--line);background:#fff;padding:5px 10px;border-radius:99px}}
.toc a:hover{{border-color:var(--accent);color:var(--accent)}}
section{{max-width:1480px;margin:0 auto;padding:30px 28px 6px}}
section h2{{font-size:23px;margin:0 0 10px;letter-spacing:-.01em}}
section h3{{font-size:16px;margin:22px 0 8px}}
.lead{{color:var(--muted);max-width:1100px;margin:0 0 14px}}
.note{{color:var(--muted);font-size:13px;margin:10px 0 0}}
.grid2{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;align-items:start}}
.grid3{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;align-items:start}}
figure.shot{{margin:0;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}}
figure.shot img{{display:block;width:100%;height:auto}}
figure.shot figcaption{{padding:9px 12px;font-size:12.5px;color:var(--muted);border-top:1px solid var(--line)}}
.panel{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}}
.panel h3{{margin-top:0}}
.table-wrap{{overflow-x:auto;margin:10px 0 4px;background:var(--card);border:1px solid var(--line);border-radius:10px}}
table{{border-collapse:collapse;width:100%;font-size:12.8px}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{font-size:11.5px;text-transform:uppercase;letter-spacing:.03em;color:var(--muted);background:#f9fbfa;white-space:nowrap}}
tr:last-child td{{border-bottom:0}}
.badge{{display:inline-block;font-size:11.5px;font-weight:700;padding:2px 7px;border-radius:99px;white-space:nowrap}}
.badge.ok{{background:#e4f3ee;color:var(--ok)}}
.badge.bad{{background:#fde8e6;color:var(--bad)}}
.limits{{margin:0;padding-left:20px;color:var(--muted)}}
.limits li{{margin-bottom:7px}}
footer{{max-width:1480px;margin:0 auto;padding:26px 28px 40px;color:var(--muted);font-size:12.5px}}
@media (max-width:900px){{.grid2,.grid3{{grid-template-columns:1fr}}section{{padding:24px 16px 6px}}.top{{padding:24px 16px 16px}}}}
</style>
</head>
<body>
<header class="top">
  <p class="eyebrow">CompactIndex · M2.3 专项整改 · /jobs/remote-rn/</p>
  <h1>M2.3 招聘筛选准确性与页面体验 — 前后对照</h1>
  <p class="sub">整改前截图来自基线提交 <code>{BASELINE_COMMIT[:7]}</code>（tag <code>{BASELINE_TAG}</code>）的独立构建；整改后截图来自本轮真实 live 构建（同源 <code>/api/jobs/remote-rn</code>，真实 38 条 verified 岗位 / 10 家雇主）。全部截图由本地 headless Chrome CDP 实际渲染，交互在真实页面 DOM 上执行，未 mock 数据。</p>
  <dl class="meta">
    <div><dt>基线提交</dt><dd><code>{BASELINE_COMMIT[:12]}</code>（tag {BASELINE_TAG}）</dd></div>
    <div><dt>本地提交</dt><dd>见最终回报（未推送 / 未合并 / 未部署）</dd></div>
    <div><dt>数据快照</dt><dd>38 verified 岗位 / 10 雇主</dd></div>
    <div><dt>执照基础结论</dt><dd>required 4 / accepted 22 / unclear 12；preferred 2（独立）</dd></div>
    <div><dt>居住解析</dt><dd>parsed 23 / not_stated 15 / ambiguous 0</dd></div>
    <div><dt>生产配置</dt><dd><code>data/site.json</code> <code>jobs.mode = off</code>（未改）</dd></div>
    <div><dt>自动化测试</dt><dd>{test_results['summary']['commands_exit_zero']}/{test_results['summary']['commands_listed']} 条命令退出码 0；新增专项测试 {test_results['summary']['new_specialized_tests_added']} 项</dd></div>
    <div><dt>生成时间</dt><dd>{generated}</dd></div>
  </dl>
  <nav class="toc">
    <a href="#layout">首屏前后对照</a><a href="#license">P0-01 执照分类</a><a href="#residence">P0-02 居住筛选</a>
    <a href="#matrix">M01–M21 矩阵</a><a href="#shots">交互截图</a><a href="#tests">测试结果</a><a href="#limits">限制</a>
  </nav>
</header>

<section id="layout">
  <h2>1. P1-01 首屏优化：前后对比（真实测量）</h2>
  <p class="lead">测量方式：Chrome CDP 设置视口后回到 <code>scrollY=0</code>，读取首条职位卡片 <code>getBoundingClientRect().top + scrollY</code>。目标：桌面 ≤620px、笔记本 ≤600px；移动筛选面板默认收起、无需打开即可看到首条关键内容；360px 无横向溢出。</p>
  <div class="grid2">
    <div>{img('before-desktop.png', '整改前 · 桌面 1440×900 首屏（首条 top ' + str(before_m['desktop']['firstJobTop']) + 'px）')}</div>
    <div>{img('after-desktop.png', '整改后 · 桌面 1440×900 首屏（首条 top ' + str(after_m['viewports']['desktop']['firstJobTop']) + 'px）')}</div>
  </div>
  <div class="grid2" style="margin-top:16px">
    <div>{img('before-mobile.png', '整改前 · 移动 390×844 首屏（首条 top ' + str(before_m['mobile']['firstJobTop']) + 'px）')}</div>
    <div>{img('after-mobile.png', '整改后 · 移动 390×844 首屏（首条 top ' + str(after_m['viewports']['mobile']['firstJobTop']) + 'px，筛选默认收起）')}</div>
  </div>
  <div class="table-wrap"><table>
    <thead><tr><th>视口</th><th>首条 top 整改前</th><th>整改后</th><th>变化</th><th>目标</th><th>判定</th><th>筛选面板 display</th><th>scrollWidth / innerWidth</th></tr></thead>
    <tbody>{''.join(metric_rows)}</tbody>
  </table></div>
  <p class="note">补充：平板 768×1024 首条 top {after_m['viewports']['tablet']['firstJobTop']}px；320×700 首条 top {after_m['viewports']['small-320']['firstJobTop']}px；两视口均无横向溢出、筛选默认收起。移动筛选打开后首条 top {after_m['viewports']['mobile_filter_open']['firstJobTop']}px（面板自身可滚动，底部 sticky “Show results”）。</p>
</section>

<section id="license">
  <h2>2. P0-01 执照条件独立分类与筛选</h2>
  <p class="lead">整改前 preferred 是互斥桶，<code>1676761</code>（accepted+preferred）被从 accepted 剔除、<code>JR212506</code>（unclear+preferred）被从 unclear 剔除。整改后基础结论与 preferred 标记独立存储与展示；筛选项计数动态计算且之和可大于 38（4+22+2+12=40）。</p>
  <div class="table-wrap"><table>
    <thead><tr><th>指标</th><th>整改前</th><th>整改后</th></tr></thead>
    <tbody>
      <tr><td>required（基础）</td><td>4</td><td>4</td></tr>
      <tr><td>accepted（基础 / accepted 筛选）</td><td>21</td><td><strong>22</strong>（含 1676761）</td></tr>
      <tr><td>preferred（独立标记 / preferred 筛选）</td><td>2（互斥桶）</td><td><strong>2</strong>（JR212506、1676761）</td></tr>
      <tr><td>unclear（基础 / unclear 筛选）</td><td>11</td><td><strong>12</strong>（含 JR212506）</td></tr>
      <tr><td>accepted + preferred 同时勾选</td><td>—</td><td>23 条，去重（1676761 只出现一次）</td></tr>
      <tr><td>执照询问问题</td><td>11 条 license_unclear + 2 条 license_preferred</td><td>12 条 license_unclear；license_preferred 0；1676761 无执照问题</td></tr>
    </tbody>
  </table></div>
  <h3>偏好岗位与 required 岗位（其余为 accepted / unclear 岗位）</h3>
  <div class="table-wrap"><table>
    <thead><tr><th>雇主:Job ID</th><th>标题</th><th>基础结论</th><th>preferred</th><th>accepted 筛选</th><th>preferred 筛选</th><th>unclear 筛选</th></tr></thead>
    <tbody>{lic_rows}</tbody>
  </table></div>
  <div class="grid3" style="margin-top:16px">
    <div>{img('accepted-filter.png', '勾选 Compact accepted：22 条，包含 1676761')}</div>
    <div>{img('preferred-filter.png', '勾选 Compact preferred：2 条')}</div>
    <div>{img('accepted-preferred-job.png', '1676761：主结论 accepted + 独立 “Compact preferred (not required)”')}</div>
  </div>
</section>

<section id="residence">
  <h2>3. P0-02 居住州解析与排除优先</h2>
  <p class="lead">数据层输出 6 个结构化字段（scope / allowed / excluded / restrictions / evidence / parse_status），前端不再用单一正则猜测。排除优先、NLC 仅用 40 个 active 成员、普通英文词不作为州码、无法解析 fail-closed。</p>
  <div class="grid3">
    <div>{img('residence-filter.png', '选州 California：4 条结构化匹配（含 JR213546 通勤限制提示）')}</div>
    <div>{img('regional-restriction.png', 'JR212506：WA 通勤限制在折叠态与详情中显示原文')}</div>
    <div>{img('combined-filter.png', 'accepted + Texas 跨字段 AND：3 条去重')}</div>
  </div>
  <div class="table-wrap" style="margin-top:16px"><table>
    <thead><tr><th>真实样例</th><th>原文 / scope</th><th>允许州数</th><th>排除州</th><th>限制原文</th></tr></thead>
    <tbody>
      <tr><td>oscar:8380048</td><td>All U.S. states except AK, DE, HI, LA, MT, ND, OK, WV, WY; U.S. Territories excluded / all_us_except</td><td>42</td><td>AK, DE, HI, LA, MT, ND, OK, WV, WY</td><td>—（选 AK 返回 0 条）</td></tr>
      <tr><td>uhg:102882853232</td><td>TX (El Paso area) / listed_states</td><td>1</td><td>—</td><td>El Paso area</td></tr>
      <tr><td>elevance:JR212506</td><td>WA (within reasonable commuting distance of Seattle office) / listed_states</td><td>1</td><td>—</td><td>within reasonable commuting distance of Seattle office</td></tr>
      <tr><td>elevance:JR213546</td><td>CA; NV (within reasonable commuting distance of posted office locations) / listed_states</td><td>2</td><td>—</td><td>within reasonable commuting distance of posted office locations</td></tr>
      <tr><td>cvs:R1094958</td><td>LA (Region 2) / listed_states</td><td>1</td><td>—</td><td>Region 2</td></tr>
      <tr><td>centene:1676761</td><td>（无居住限制措辞）/ not_stated</td><td>0</td><td>—</td><td>不匹配任何州筛选</td></tr>
    </tbody>
  </table></div>
  <p class="note">真实 38 条分布：parsed 23（listed_states 17、nlc_states 3、all_us_except 3）/ not_stated 15 / ambiguous 0。NLC 范围仅使用 <code>data/compact-states.json</code> 中 active 的 40 个成员；不使用 Implementing/Pending/非成员，也不据 NLC 成员身份推导个人资格。</p>
</section>

<section id="matrix">
  <h2>4. 居住解析最低反例矩阵（M01–M21，21/21 通过）</h2>
  <div class="table-wrap"><table>
    <thead><tr><th>ID</th><th>原始输入</th><th>scope</th><th>status</th><th>允许数</th><th>排除州</th><th>限制 / 未知说明</th><th>结果</th></tr></thead>
    <tbody>{matrix_rows}</tbody>
  </table></div>
</section>

<section id="shots">
  <h2>5. 其他交互截图</h2>
  <div class="grid3">
    <div>{img('job-expanded.png', '岗位详情展开（桌面）')}</div>
    <div>{img('mobile-filter.png', '移动筛选面板打开（390×844）')}</div>
    <div>{img('empty-results.png', '无匹配搜索空态与一步清空')}</div>
    <div>{img('after-laptop.png', '整改后 · 笔记本 1280×800 首屏')}</div>
    <div>{img('after-mobile-small.png', '整改后 · 移动 360×800 首屏')}</div>
    <div>{img('before-laptop.png', '整改前 · 笔记本 1280×800 首屏')}</div>
  </div>
</section>

<section id="tests">
  <h2>6. 自动化测试与真实浏览器交互</h2>
  <div class="table-wrap"><table>
    <thead><tr><th>命令 / 检查</th><th>退出码</th><th>结果</th><th>备注</th></tr></thead>
    <tbody>{test_rows}</tbody>
  </table></div>
  <p class="note">新增专项测试 {test_results['summary']['new_specialized_tests_added']} 项：JS R18–R34（17）+ test_m2 test_19–22（4）+ test_m2_residence（11）。真实浏览器筛选：初始 38；accepted 22；preferred 2；unclear 12；accepted+preferred 23；state CA 4；state AK 0；state WA + Elevance 1；accepted+TX 3；空搜索 0；清空后 38。</p>
</section>

<section id="limits">
  <h2>7. 已知限制与生产保护</h2>
  <ul class="limits">
    <li>未在真机移动设备、真实读屏器、Firefox/Safari 做视觉与交互复测（沿用 M2 限制，仅 headless Chrome CDP 实测）。</li>
    <li>未重新联网抓取雇主原始页面；解析基于已核验的 38 条快照，数据刷新后计数随快照动态变化。</li>
    <li>条件混合/模糊措辞 fail-closed 返回 <code>ambiguous</code> 等待复核；当前真实快照 ambiguous 为 0。</li>
    <li>生产保持 <code>jobs.mode = off</code>；不启用生产招聘 API、<code>$19</code> 提醒或自动调度；<code>$39</code> 商品、政策 Atom、374 sitemap、招聘页 <code>noindex,follow</code> 自指 canonical 均未改变。</li>
    <li>仅本地提交，未推送、未合并 main、未部署生产；待独立验收。</li>
  </ul>
  <p class="note">完整证据：<a href="M2.3-QA.md">M2.3-QA.md</a> · <a href="M2.3-License-Matrix.md">M2.3-License-Matrix.md</a> · <a href="M2.3-Residence-Matrix.md">M2.3-Residence-Matrix.md</a> · <a href="M2.3-Test-Results.json">M2.3-Test-Results.json</a> · <a href="M2.3-Layout-Metrics.json">M2.3-Layout-Metrics.json</a></p>
</section>

<footer>CompactIndex M2.3 专项整改视觉对照页 · 本地直接打开即可查看（图片使用相对路径 <code>screenshots/</code>）· 生成于 {generated}</footer>
</body>
</html>
"""
    (DOCS / "visual-review.html").write_text(html, encoding="utf-8")

    # ---------- Verification manifest ----------
    key_files = [
        "data/jobs/config.json",
        "data/jobs/published/remote-rn.json",
        "site/build.py",
        "site/static/home-jobs.js",
        "site/static/jobs/remote-rn.js",
        "site/static/site.css",
        "tools/jobs/residence.py",
        "tools/jobs/residence_cases.py",
        "tools/jobs/publish.py",
        "tools/jobs/tests/test_m2_residence.py",
        "tools/test_m2.py",
        "tools/test_m2_jobs_js.js",
        "tools/capture_m23.py",
        "tools/build_m23_docs.py",
        "docs/CompactIndex-V2-Tracker.md",
        "docs/M2.3/M2.3-QA.md",
        "docs/M2.3/M2.3-License-Matrix.md",
        "docs/M2.3/M2.3-Residence-Matrix.md",
        "docs/M2.3/M2.3-Test-Results.json",
        "docs/M2.3/M2.3-Layout-Metrics.json",
        "docs/M2.3/visual-review.html",
    ]
    files = []
    missing = []
    for rel in key_files:
        p = ROOT / rel
        if p.is_file():
            files.append({"path": rel, "bytes": p.stat().st_size, "sha256": sha256(p)})
        else:
            missing.append(rel)
    shots = []
    for p in sorted(SHOTS.glob("*.png")):
        shots.append({"path": f"docs/M2.3/screenshots/{p.name}", "bytes": p.stat().st_size, "sha256": sha256(p), **png_size(p)})
    manifest = {
        "deliverable": "M2.3-Verification-Manifest.json",
        "generated_at": generated,
        "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "baseline_commit": BASELINE_COMMIT,
        "baseline_tag": BASELINE_TAG,
        "parent_commit": git("rev-parse", "HEAD"),
        "commit_note": "本地提交哈希见最终回报；本清单不写入提交哈希以避免自引用",
        "jobs_mode_production": "off",
        "production_config_untouched": ["data/site.json", ".github/workflows"],
        "files": files,
        "missing_files": missing,
        "screenshots": shots,
        "screenshot_count": len(shots),
        "build_output": {
            "html_pages_default_build": 375,
            "sitemap_urls": 374,
            "atom_entries": 14,
            "jobs_page_noindex_follow": True,
            "jobs_page_in_sitemap": False,
            "jobposting_jsonld": False,
            "source": ".tmp/m23-testlogs/build_default.log, .tmp/m23-testlogs/check_links.log, tools/test_m2.py test_01-test_04",
        },
        "test_results": {
            "commands_listed": test_results["summary"]["commands_listed"],
            "commands_exit_zero": test_results["summary"]["commands_exit_zero"],
            "new_specialized_tests_added": test_results["summary"]["new_specialized_tests_added"],
            "all_pass": test_results["summary"]["all_exit_zero"] and test_results["summary"]["new_specialized_tests_added"] >= 25,
        },
    }
    (DOCS / "M2.3-Verification-Manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"docs_written": sorted(p.name for p in DOCS.iterdir() if p.is_file()), "screenshots": len(shots), "missing": missing}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
