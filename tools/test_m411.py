#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M4.1.1 focused regression tests.

Covers:
  A. A21 User-Test.html logic in real Chrome (fixture mode, isolated storage key):
     per-participant pass, strict PASS criteria, task statuses, misconceptions,
     boundaries, invalid times, export/restore consistency, legacy migration,
     UI entry persistence.
  B. Phase-one production jobs-mode guard (off/sample only):
     resolver + CLI + workflow wiring + local live build still available.
  C. Fresh off/sample builds compared byte-for-byte with M4.1 candidate ZIPs.
  D. $39 commerce gate still effective (delegates full matrix to test_m41_gate.py).

Writes detailed evidence to .tmp/m411-evidence/test-m411.json.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from capture_screenshots import CDP, ChromeSession, start_server  # noqa: E402
from production_commerce_gate import (  # noqa: E402
    APPROVED_PLAYBOOK_URL,
    check_release_config,
    check_release_dist,
    check_release_mode,
    resolve_production_jobs_mode,
)

WORK = ROOT / ".tmp" / "m411"
EVID = ROOT / ".tmp" / "m411-evidence"
EVID.mkdir(parents=True, exist_ok=True)
CDP_PORT = int(os.environ.get("COMPACT_M411_CDP_PORT", "9361"))
FIXTURE_KEY = "compact-index-a21-m411-fixture"
REAL_KEY = "compact-index-a21-m411-v1"
LEGACY_KEY = "compact-index-a21-m41-v1"
SCHEMA = "compact-index-a21-m411"

SAMPLE_ZIP = ROOT / "docs" / "M4.1" / "release-candidate" / "compact-index-v2-sample.zip"
OFF_ZIP = ROOT / "docs" / "M4.1" / "release-candidate" / "compact-index-v2-off.zip"
SAMPLE_ZIP_SHA = "dd7696955d495455119a4aa02203ad4e2bdc18cc40f84d739ecc6b53ce9eb65a"
OFF_ZIP_SHA = "c2d9ae5c8d8092aa33b35b795fb2dded018a646d1b5d8e9fdeced72e3ebcc282"

results: dict = {
    "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "a21": [], "production_guard": [], "builds": {}, "build_checks": [], "packages": {}, "package_checks": [], "ui": [], "exports": [],
    "legacy": [], "commerce": [], "summary": {},
}
failures: list[str] = []


def check(section: str, name: str, ok: bool, detail: object = "") -> bool:
    entry = {"name": name, "pass": bool(ok), "detail": detail}
    results.setdefault(section, []).append(entry)
    print(("PASS " if ok else "FAIL ") + f"[{section}] {name}" + ("" if ok else f" :: {detail}"))
    if not ok:
        failures.append(f"{section}:{name}")
    return bool(ok)


def clean_env(**extra: str | None) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPACT_")}
    for k, v in extra.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    return env


def run_build(dist: Path, **env_extra: str | None) -> subprocess.CompletedProcess:
    env = clean_env(COMPACT_DIST_DIR=str(dist), **env_extra)
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(ROOT / "site" / "build.py")],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=300,
    )


def run_gate_cli(args: list[str], **env_extra: str | None) -> subprocess.CompletedProcess:
    env = clean_env(**env_extra)
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(ROOT / "tools" / "production_commerce_gate.py")] + args,
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )


# ---------------------------------------------------------------------------
# A21 fixture builders
# ---------------------------------------------------------------------------
def pass_task(tid: str, seconds: float, purposes=(True, True)) -> dict:
    rec = {"status": "pass", "seconds": f"{seconds:.1f}", "correct": True}
    if tid == "t1":
        rec["purposes"] = {"license": bool(purposes[0]), "jobs": bool(purposes[1])}
    return rec


def fail_task(seconds: float | str = 4.0) -> dict:
    return {"status": "fail", "seconds": f"{seconds:.1f}" if isinstance(seconds, (int, float)) else str(seconds), "correct": False}


def timeout_task(seconds: float | str = 10.5) -> dict:
    rec = {"status": "timeout", "seconds": f"{seconds:.1f}" if isinstance(seconds, (int, float)) else str(seconds), "correct": False}
    return rec


def untested_task(tid: str, seconds: str = "", correct: bool = False) -> dict:
    rec = {"status": "untested", "seconds": seconds, "correct": correct}
    if tid == "t1":
        rec["purposes"] = {"license": False, "jobs": False}
    return rec


def make_participant(t1: dict, t2: dict, t3: dict, mis: dict | None = None, mis_reviewed: bool = True, notes: str = "",
                     obs: dict | None = None, legacy: bool = False) -> dict:
    p = {
        "tasks": {"t1": t1, "t2": t2, "t3": t3},
        "mis": {"gov": False, "license": False, "hiring": False, "product": False},
        "misReviewed": bool(mis_reviewed), "notes": notes,
        "mobileObs": {"knowsJobs": "", "neededScroll": "", "foundViaMenu": "", "foundWithin10s": ""},
        "legacy": bool(legacy),
    }
    if mis:
        for k, v in mis.items():
            p["mis"][k] = bool(v)
    if obs:
        p["mobileObs"].update(obs)
    return p


def pass_participant(t1s=3.0, t2s=6.0, t3s=7.0, **kw) -> dict:
    return make_participant(pass_task("t1", t1s), pass_task("t2", t2s), pass_task("t3", t3s), **kw)


def make_state(parts: dict, **extra) -> dict:
    st = {"schema": SCHEMA, "schemaVersion": 2, "fixture": True, "tester": "automated-fixture",
          "testDate": "2026-12-19", "legacyImported": False, "participants": {}}
    for n in range(1, 6):
        pid = f"P{n}"
        st["participants"][pid] = parts.get(pid, make_participant(untested_task("t1"), untested_task("t2"), untested_task("t3"), mis_reviewed=False))
    st.update(extra)
    return st


# ---------------------------------------------------------------------------
# A21 real Chrome harness
# ---------------------------------------------------------------------------
class Page:
    def __init__(self, cdp: CDP, url: str):
        self.cdp = cdp
        self.url = url

    def js(self, expr: str, await_promise: bool = False):
        return self.cdp.evaluate(expr, await_promise=await_promise)

    def wait_ready(self, timeout: float = 15.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                ok = self.js("document.readyState === 'complete' && window.__A21_READY__ === true")
                if ok:
                    time.sleep(0.08)
                    return
            except Exception:
                pass
            time.sleep(0.08)
        raise RuntimeError("A21 page did not become ready")

    def goto(self, url: str) -> None:
        self.cdp.call("Page.navigate", {"url": url})
        time.sleep(0.15)
        self.wait_ready()

    def reload(self) -> None:
        self.cdp.call("Page.reload", {"ignoreCache": True})
        time.sleep(0.15)
        self.wait_ready()

    def seed(self, state: dict, key: str | None = None) -> None:
        payload = json.dumps(state, ensure_ascii=False)
        key_js = json.dumps(key) if key else "window.__A21__.storageKey"
        self.js(
            "(() => { const s = " + payload + "; const k = " + key_js + ";"
            " localStorage.setItem(k, JSON.stringify(s)); location.reload(); return true; })()"
        )
        time.sleep(0.25)
        self.wait_ready()

    def summary(self) -> dict:
        return json.loads(self.js("JSON.stringify(window.__A21__.summarize())"))

    def dom(self) -> dict:
        return json.loads(self.js(
            "JSON.stringify({"
            " verdict: document.getElementById('verdict').textContent,"
            " verdictClass: document.getElementById('verdict').className,"
            " sCompleted: document.getElementById('sCompleted').textContent,"
            " sFullPass: document.getElementById('sFullPass').textContent,"
            " sT1: document.getElementById('sT1').textContent,"
            " sT2: document.getElementById('sT2').textContent,"
            " sT3: document.getElementById('sT3').textContent,"
            " sMis: document.getElementById('sMis').textContent,"
            " misSummary: document.getElementById('misSummary').textContent,"
            " criteria: document.getElementById('criteria').textContent,"
            " fixtureBannerHidden: document.getElementById('fixtureBanner').hidden"
            "})"
        ))


def dom_consistent(dom: dict, s: dict) -> bool:
    return (
        dom["sCompleted"] == f"{s['completed']} / 5"
        and dom["sFullPass"] == f"{s['fullPass']} / 5"
        and dom["sT1"] == f"{s['perTaskPass']['t1']} / 5"
        and dom["sT2"] == f"{s['perTaskPass']['t2']} / 5"
        and dom["sT3"] == f"{s['perTaskPass']['t3']} / 5"
        and dom["sMis"] == str(s["misconceptions"]["confirmedItems"])
        and ("状态：PASS" in dom["verdict"] if s["status"] == "PASS" else
             ("状态：FAIL" in dom["verdict"] if s["status"] == "FAIL" else "状态：PENDING" in dom["verdict"]))
    )


def download_and_parse(page: Page, cdp: CDP, dl_dir: Path, kind: str) -> tuple[dict | None, list[list[str]] | None, str | None]:
    """Click the real export button, wait for the file, parse it."""
    for f in dl_dir.glob("*"):
        f.unlink()
    btn = "btnExportJson" if kind == "json" else "btnExportCsv"
    page.js(f"document.getElementById('{btn}').click(); true")
    ext = "json" if kind == "json" else "csv"
    deadline = time.time() + 8
    target = None
    while time.time() < deadline:
        files = list(dl_dir.glob(f"fixture-*.{ext}"))
        if files and files[0].stat().st_size > 0:
            target = files[0]
            break
        time.sleep(0.1)
    if target is None:
        return None, None, f"download not found in {dl_dir}: {[p.name for p in dl_dir.glob('*')]}"
    time.sleep(0.15)
    text = target.read_text(encoding="utf-8-sig")
    if kind == "json":
        return json.loads(text), None, target.name
    rows = list(csv.reader(text.splitlines()))
    return None, rows, target.name


def csv_consistent_with_payload(rows: list[list[str]], payload: dict) -> tuple[bool, str]:
    if not rows:
        return False, "empty csv"
    header = rows[0]
    if len(rows) != 16:
        return False, f"expected 16 lines (header+15), got {len(rows)}"
    idx = {name: i for i, name in enumerate(header)}
    s = payload["summary"]
    for row in rows[1:]:
        if len(row) != len(header):
            return False, "column count mismatch"
        if row[idx["overall_status"]] != payload["status"]:
            return False, "overall_status mismatch"
        if row[idx["fixture"]] != ("true" if payload["fixture"] else "false"):
            return False, "fixture flag mismatch"
        if row[idx["completed"]] != str(s["completed"]) or row[idx["full_pass"]] != str(s["fullPass"]):
            return False, "completed/full_pass mismatch"
        if row[idx["t1_pass"]] != str(s["perTaskPass"]["t1"]) or row[idx["t2_pass"]] != str(s["perTaskPass"]["t2"]) or row[idx["t3_pass"]] != str(s["perTaskPass"]["t3"]):
            return False, "per-task counts mismatch"
        if row[idx["mis_confirmed_items"]] != str(s["misconceptions"]["confirmedItems"]):
            return False, "misconception count mismatch"
        if row[idx["missing_total"]] != str(s["missing"]["total"]):
            return False, "missing total mismatch"
        pid = row[idx["participant"]]
        tid = row[idx["task"]]
        cp = payload["participants"][pid]
        ct = cp["tasks"][tid]
        if row[idx["participant_complete"]] != ("yes" if cp["complete"] else "no"):
            return False, "participant_complete mismatch"
        if row[idx["participant_full_pass"]] != ("yes" if cp["fullPass"] else "no"):
            return False, "participant_full_pass mismatch"
        if row[idx["task_status"]] != ct["status"] or row[idx["task_pass"]] != ("yes" if ct["pass"] else "no") or row[idx["task_valid"]] != ("yes" if ct["valid"] else "no"):
            return False, f"task row mismatch {pid}/{tid}"
        if row[idx["task_seconds"]] != ("" if ct["seconds"] is None else str(ct["seconds"])):
            return False, f"seconds mismatch {pid}/{tid}: {row[idx['task_seconds']]} vs {ct['seconds']}"
    return True, "ok"


def chrome_a21(cdp: CDP, base: str) -> None:
    fixture_url = base + "/M4.1/User-Test.html?fixture=1"
    real_url = base + "/M4.1/User-Test.html"
    page = Page(cdp, fixture_url)
    dl_dir = WORK / "downloads"
    dl_dir.mkdir(parents=True, exist_ok=True)
    try:
        cdp.call("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(dl_dir), "eventsEnabled": True})
    except Exception:
        cdp.call("Page.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(dl_dir)})

    page.goto(fixture_url)
    check("a21", "fixture_banner_visible_and_key_isolated",
          page.js("document.getElementById('fixtureBanner').hidden === false && window.__A21__.storageKey === '" + FIXTURE_KEY + "' && window.__A21__.fixture === true"))
    blank = page.summary()
    check("a21", "blank_page_has_no_fake_records",
          blank["status"] == "PENDING" and blank["completed"] == 0 and blank["fullPass"] == 0
          and blank["missing"]["taskRecords"] == 15 and blank["missing"]["misReviews"] == 5, blank["missing"])
    check("a21", "blank_dom_consistent", dom_consistent(page.dom(), blank), page.dom())

    def scenario(name: str, state: dict, expect: dict) -> dict:
        page.seed(state)
        s = page.summary()
        dom = page.dom()
        meta = {"perTaskPass", "misItems", "missingTotal", "missingTask", "missingMis"}
        ok = all(s.get(k) == v for k, v in expect.items() if k not in meta)
        if "perTaskPass" in expect:
            ok = ok and s["perTaskPass"] == expect["perTaskPass"]
        if "misItems" in expect:
            ok = ok and s["misconceptions"]["confirmedItems"] == expect["misItems"]
        if "missingTotal" in expect:
            ok = ok and s["missing"]["total"] == expect["missingTotal"]
        if "missingTask" in expect:
            ok = ok and s["missing"]["taskRecords"] == expect["missingTask"]
        if "missingMis" in expect:
            ok = ok and s["missing"]["misReviews"] == expect["missingMis"]
        ok = ok and dom_consistent(dom, s)
        check("a21", name, ok, {"summary": {k: s.get(k) for k in ("status", "completed", "fullPass", "perTaskPass", "misconceptions", "missing", "criteria", "failReasons")}, "dom": dom})
        return s

    # 1. 5/5 all pass -> PASS
    all_pass = {f"P{n}": pass_participant(3.0 + n * 0.1, 6.0 + n * 0.1, 7.0 + n * 0.1) for n in range(1, 6)}
    scenario("five_all_pass_PASS", make_state(all_pass),
             {"status": "PASS", "completed": 5, "fullPass": 5, "perTaskPass": {"t1": 5, "t2": 5, "t3": 5},
              "misItems": 0, "missingTotal": 0})

    # 2. 4 full pass, 1 explicit fail -> PASS (>=4 full pass, all complete, no missing)
    four_one_fail = {f"P{n}": pass_participant(3.0, 6.0, 7.0) for n in range(1, 5)}
    four_one_fail["P5"] = make_participant(pass_task("t1", 3.0), pass_task("t2", 6.0), pass_task("t3", 7.0))
    four_one_fail["P5"] = make_participant(fail_task(4.0), pass_task("t2", 6.0), pass_task("t3", 7.0))
    scenario("four_full_pass_one_explicit_fail_PASS", make_state(four_one_fail),
             {"status": "PASS", "completed": 5, "fullPass": 4, "perTaskPass": {"t1": 4, "t2": 5, "t3": 5},
              "misItems": 0, "missingTotal": 0})

    # 3. each task 4 pass but only 2 participants full pass -> FAIL
    mixed = {
        "P1": pass_participant(3.0, 6.0, 7.0),
        "P2": pass_participant(3.0, 6.0, 7.0),
        "P3": make_participant(pass_task("t1", 3.0), fail_task(6.0), pass_task("t3", 7.0)),
        "P4": make_participant(pass_task("t1", 3.0), pass_task("t2", 6.0), fail_task(7.0)),
        "P5": make_participant(fail_task(3.0), pass_task("t2", 6.0), pass_task("t3", 7.0)),
    }
    s3 = scenario("per_task_4_but_full_pass_only_2_FAIL", make_state(mixed),
                  {"status": "FAIL", "completed": 5, "fullPass": 2, "perTaskPass": {"t1": 4, "t2": 4, "t3": 4},
                   "misItems": 0, "missingTotal": 0})

    # 4. 4 complete + P5 notes only -> PENDING (notes never count)
    four_notes = {f"P{n}": pass_participant(3.0, 6.0, 7.0) for n in range(1, 5)}
    four_notes["P5"] = make_participant(untested_task("t1"), untested_task("t2"), untested_task("t3"), mis_reviewed=False,
                                        notes="only a note, no tasks, no mis check")
    s4 = scenario("four_complete_fifth_notes_only_PENDING", make_state(four_notes),
                  {"status": "PENDING", "completed": 4, "fullPass": 4, "missingTotal": 4, "missingTask": 3, "missingMis": 1})
    check("a21", "notes_only_participant_flagged", s4["participants"]["P5"]["notesOnly"] is True and s4["participants"]["P5"]["complete"] is False)

    # 5. missing task result -> PENDING
    missing_task = {f"P{n}": pass_participant(3.0, 6.0, 7.0) for n in range(1, 5)}
    missing_task["P5"] = make_participant(pass_task("t1", 3.0), untested_task("t2", seconds="6.0", correct=True), pass_task("t3", 7.0))
    scenario("missing_task_result_PENDING", make_state(missing_task),
             {"status": "PENDING", "completed": 4, "fullPass": 4, "missingTotal": 1, "missingTask": 1, "missingMis": 0})

    # 6. missing misconception check -> PENDING (even with all tasks pass)
    missing_mis = {f"P{n}": pass_participant(3.0, 6.0, 7.0) for n in range(1, 5)}
    missing_mis["P5"] = pass_participant(3.0, 6.0, 7.0, mis_reviewed=False)
    s6 = scenario("missing_misconception_check_PENDING", make_state(missing_mis),
                  {"status": "PENDING", "completed": 4, "fullPass": 4, "missingTotal": 1, "missingTask": 0, "missingMis": 1})
    check("a21", "missing_mis_state_unchecked", s6["participants"]["P5"]["misState"] == "unchecked")

    # 7. boundaries 5.0 / 10.0 pass; 5.1 / 10.1 recorded as pass are inconsistent -> not pass & missing
    bound_ok = {f"P{n}": pass_participant(5.0, 10.0, 10.0) for n in range(1, 6)}
    scenario("boundary_exact_5s_10s_PASS", make_state(bound_ok),
             {"status": "PASS", "completed": 5, "fullPass": 5, "missingTotal": 0})
    bound_over = {f"P{n}": pass_participant(3.0, 6.0, 7.0) for n in range(1, 5)}
    bound_over["P5"] = make_participant(pass_task("t1", 5.1), pass_task("t2", 10.1), pass_task("t3", 10.1))
    s7 = scenario("boundary_over_limit_marked_pass_is_inconsistent", make_state(bound_over),
                  {"status": "PENDING", "completed": 4, "fullPass": 4, "missingTotal": 3, "missingTask": 3, "missingMis": 0})
    p5t = s7["participants"]["P5"]["tasks"]
    check("a21", "over_limit_not_pass", (p5t["t1"]["pass"] is False and p5t["t1"]["valid"] is False and p5t["t2"]["valid"] is False and p5t["t3"]["valid"] is False))

    # 7b. direct boundary/invalid-time unit checks through the page's own functions
    direct = json.loads(page.js(
        "JSON.stringify({"
        " p50: window.__A21__.evaluateTask({id:'t1',limit:5,type:'purposes'},{status:'pass',seconds:'5.0',purposes:{license:true,jobs:true}}),"
        " p50x: window.__A21__.evaluateTask({id:'t1',limit:5,type:'purposes'},{status:'pass',seconds:'5.00',purposes:{license:true,jobs:true}}),"
        " p51: window.__A21__.evaluateTask({id:'t1',limit:5,type:'purposes'},{status:'pass',seconds:'5.1',purposes:{license:true,jobs:true}}),"
        " t2_100: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'pass',seconds:'10.0',correct:true}),"
        " t2_101: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'pass',seconds:'10.1',correct:true}),"
        " t1_one_purpose: window.__A21__.evaluateTask({id:'t1',limit:5,type:'purposes'},{status:'pass',seconds:'3.0',purposes:{license:true,jobs:false}}),"
        " to_ok: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'timeout',seconds:'10.1'}),"
        " to_empty: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'timeout',seconds:''}),"
        " to_bad: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'timeout',seconds:'9.9'}),"
        " fail_empty: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'fail',seconds:''}),"
        " neg: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'fail',seconds:'-1'}),"
        " zero: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'pass',seconds:'0',correct:true}),"
        " empty_pass: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'pass',seconds:'',correct:true}),"
        " abc: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'pass',seconds:'abc',correct:true}),"
        " js_sec: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'fail',seconds:'1e2'}),"
        " empty: window.__A21__.parseSeconds(''), neg1: window.__A21__.parseSeconds('-1'), inf: window.__A21__.parseSeconds('Infinity'),"
        " untested: window.__A21__.evaluateTask({id:'t2',limit:10,type:'correct'},{status:'untested',seconds:'',correct:false})"
        "})"
    ))
    check("a21", "boundary_5_0_and_5_00_pass", direct["p50"]["pass"] is True and direct["p50x"]["pass"] is True)
    check("a21", "boundary_5_1_pass_invalid", direct["p51"]["pass"] is False and direct["p51"]["valid"] is False)
    check("a21", "boundary_10_0_pass_10_1_invalid", direct["t2_100"]["pass"] is True and direct["t2_101"]["pass"] is False and direct["t2_101"]["valid"] is False)
    check("a21", "t1_requires_both_purposes", direct["t1_one_purpose"]["pass"] is False and direct["t1_one_purpose"]["valid"] is False)
    check("a21", "timeout_valid_only_when_over_limit",
          direct["to_ok"]["valid"] is True and direct["to_ok"]["pass"] is False and direct["to_ok"]["status"] == "timeout"
          and direct["to_empty"]["valid"] is True and direct["to_bad"]["valid"] is False)
    check("a21", "fail_empty_seconds_valid", direct["fail_empty"]["valid"] is True and direct["fail_empty"]["pass"] is False)
    check("a21", "invalid_times_rejected",
          direct["neg"]["valid"] is False and direct["zero"]["valid"] is False and direct["empty_pass"]["valid"] is False
          and direct["abc"]["valid"] is False and direct["js_sec"]["valid"] is False
          and direct["empty"]["valid"] is False and direct["neg1"]["valid"] is False and direct["inf"]["valid"] is False)
    check("a21", "untested_not_recorded", direct["untested"]["recorded"] is False and direct["untested"]["valid"] is False and direct["untested"]["status"] == "untested")

    # 8. timeout records: explicit timeout counts as complete record but not pass
    timeout_state = {f"P{n}": pass_participant(3.0, 6.0, 7.0) for n in range(1, 5)}
    timeout_state["P5"] = make_participant(timeout_task(10.4), pass_task("t2", 6.0), pass_task("t3", 7.0))
    scenario("explicit_timeout_is_complete_but_not_pass", make_state(timeout_state),
             {"status": "PASS", "completed": 5, "fullPass": 4, "perTaskPass": {"t1": 4, "t2": 5, "t3": 5},
              "missingTotal": 0})

    # 9. key misconception triggers FAIL (even if all tasks pass and all complete)
    mis_state = {f"P{n}": pass_participant(3.0, 6.0, 7.0) for n in range(1, 6)}
    mis_state["P3"] = pass_participant(3.0, 6.0, 7.0, mis={"gov": True}, mis_reviewed=True)
    s9 = scenario("confirmed_key_misconception_FAIL", make_state(mis_state),
                  {"status": "FAIL", "completed": 5, "fullPass": 4, "misItems": 1, "missingTotal": 0})
    check("a21", "misconception_stats",
          s9["misconceptions"]["participantsWithMisconception"] == 1 and s9["misconceptions"]["checkedClear"] == 4
          and s9["participants"]["P3"]["misState"] == "misconception" and s9["participants"]["P3"]["fullPass"] is False)
    # misconception flagged but review not completed -> still FAIL and missing mis review
    mis_unrev = make_state(mis_state)
    mis_unrev["participants"]["P3"]["misReviewed"] = False
    s9b = scenario("misconception_without_review_still_FAIL", mis_unrev,
                   {"status": "FAIL", "misItems": 1, "missingMis": 1, "missingTotal": 1})
    check("a21", "mis_state_distinct_unchecked", s9b["misconceptions"]["unchecked"] == 0 and s9b["participants"]["P3"]["misState"] == "misconception")

    # 10. export consistency for PASS / FAIL / PENDING (JSON + CSV vs page)
    for label, payload_state, expect_status in (
        ("export_pass", make_state(all_pass), "PASS"),
        ("export_fail", make_state(mixed), "FAIL"),
        ("export_pending", make_state(four_notes), "PENDING"),
    ):
        page.seed(payload_state)
        s = page.summary()
        payload, _, fname_j = download_and_parse(page, cdp, dl_dir, "json")
        _, rows, fname_c = download_and_parse(page, cdp, dl_dir, "csv")
        ok_json = payload is not None and payload["fixture"] is True and payload["schemaVersion"] == 2 \
            and payload["status"] == expect_status == s["status"] \
            and payload["summary"]["completed"] == s["completed"] and payload["summary"]["fullPass"] == s["fullPass"] \
            and payload["summary"]["perTaskPass"] == s["perTaskPass"] \
            and payload["summary"]["misconceptions"] == s["misconceptions"] \
            and payload["summary"]["missing"]["total"] == s["missing"]["total"]
        same_page = True
        if payload is not None:
            s_page = page.summary()
            same_page = payload["summary"]["status"] == s_page["status"] and payload["summary"]["fullPass"] == s_page["fullPass"]
        # JSON round-trip is stable (same deterministic content aside from generatedAt)
        payload2, _, _ = download_and_parse(page, cdp, dl_dir, "json")
        stable = payload is not None and payload2 is not None and {k: v for k, v in payload.items() if k != "generatedAt"} == {k: v for k, v in payload2.items() if k != "generatedAt"}
        csv_ok, csv_msg = (csv_consistent_with_payload(rows, payload) if (rows is not None and payload is not None) else (False, "missing rows/payload"))
        check("exports", f"{label}_json_matches_page_and_status", ok_json and same_page,
              {"status": payload and payload.get("status"), "page": s["status"], "file": fname_j})
        check("exports", f"{label}_json_stable_roundtrip", stable)
        check("exports", f"{label}_csv_matches_json", csv_ok, csv_msg)
        results.setdefault("export_summary", []).append({"case": label, "status": expect_status, "json_file": fname_j, "csv_file": fname_c, "csv_rows": len(rows) if rows else 0})

    # 11. UI entry: real interactions fill P1 (timer, status, purposes, mis review, notes, obs), persist across reload
    page.js("localStorage.removeItem('" + FIXTURE_KEY + "'); location.reload(); true")
    time.sleep(0.25)
    page.wait_ready()
    ui = json.loads(page.js(r"""
    (async () => {
      const sleep = ms => new Promise(r => setTimeout(r, ms));
      const root = document;
      function setInput(sel, val) {
        const el = root.querySelector(sel); el.value = val;
        el.dispatchEvent(new Event('input', {bubbles:true}));
        el.dispatchEvent(new Event('change', {bubbles:true}));
      }
      function click(sel) { const el = root.querySelector(sel); el.click(); }
      function setSelect(sel, val) {
        const el = root.querySelector(sel); el.value = val;
        el.dispatchEvent(new Event('change', {bubbles:true}));
      }
      // T1 timer real click start/stop (~0.35s), then deterministic seconds 4.5
      click('button[data-role="timer"][data-p="P1"][data-t="t1"]');
      await sleep(350);
      click('button[data-role="timer"][data-p="P1"][data-t="t1"]');
      const timerSecs = root.querySelector('input[data-role="seconds"][data-p="P1"][data-t="t1"]').value;
      setInput('input[data-role="seconds"][data-p="P1"][data-t="t1"]', '4.5');
      setSelect('select[data-role="status"][data-p="P1"][data-t="t1"]', 'pass');
      click('input[data-role="purpose"][data-p="P1"][data-t="t1"][data-purpose="license"]');
      const beforeSecondPurpose = root.querySelector('[data-result="P1-t1"]').textContent;
      click('input[data-role="purpose"][data-p="P1"][data-t="t1"][data-purpose="jobs"]');
      const afterSecondPurpose = root.querySelector('[data-result="P1-t1"]').textContent;
      // T2
      click('button[data-role="timer"][data-p="P1"][data-t="t2"]'); await sleep(250);
      click('button[data-role="timer"][data-p="P1"][data-t="t2"]');
      setInput('input[data-role="seconds"][data-p="P1"][data-t="t2"]', '6.0');
      setSelect('select[data-role="status"][data-p="P1"][data-t="t2"]', 'pass');
      click('input[data-role="correct"][data-p="P1"][data-t="t2"]');
      // T3
      click('button[data-role="timer"][data-p="P1"][data-t="t3"]'); await sleep(250);
      click('button[data-role="timer"][data-p="P1"][data-t="t3"]');
      setInput('input[data-role="seconds"][data-p="P1"][data-t="t3"]', '7.0');
      setSelect('select[data-role="status"][data-p="P1"][data-t="t3"]', 'pass');
      click('input[data-role="correct"][data-p="P1"][data-t="t3"]');
      // mis review + notes + obs
      const beforeMisReview = root.querySelector('[data-pbadge="P1"]').textContent;
      click('input[data-role="misReviewed"][data-p="P1"]');
      setInput('textarea[data-role="notes"][data-p="P1"]', 'used nav menu; note only text');
      setSelect('select[data-role="obs"][data-p="P1"][data-obs="knowsJobs"]', 'yes');
      setSelect('select[data-role="obs"][data-p="P1"][data-obs="neededScroll"]', 'yes');
      setSelect('select[data-role="obs"][data-p="P1"][data-obs="foundViaMenu"]', 'yes');
      setSelect('select[data-role="obs"][data-p="P1"][data-obs="foundWithin10s"]', 'yes');
      await sleep(50);
      return JSON.stringify({
        timerSecs: timerSecs,
        beforeSecondPurpose: beforeSecondPurpose,
        afterSecondPurpose: afterSecondPurpose,
        beforeMisReview: beforeMisReview,
        badgeAfter: root.querySelector('[data-pbadge="P1"]').textContent,
        misBadge: root.querySelector('[data-misbadge="P1"]').textContent,
        verdict: root.getElementById('verdict').textContent
      });
    })()
    """, await_promise=True))
    check("ui", "timer_click_records_seconds", bool(re.fullmatch(r"\d+\.\d", ui["timerSecs"])) and float(ui["timerSecs"]) > 0, ui["timerSecs"])
    check("ui", "t1_first_purpose_not_enough", ui["beforeSecondPurpose"] != "通过", ui["beforeSecondPurpose"])
    check("ui", "t1_two_purposes_then_pass", ui["afterSecondPurpose"] == "通过", ui["afterSecondPurpose"])
    check("ui", "misreview_required_before_complete", "已完成" not in ui["beforeMisReview"], ui["beforeMisReview"])
    check("ui", "p1_ui_complete_full_pass", ui["badgeAfter"] == "已完成 · 完整通过" and ui["misBadge"] == "已检查 · 无误解", (ui["badgeAfter"], ui["misBadge"]))
    s_ui = page.summary()
    check("ui", "ui_summary_1_of_5", s_ui["status"] == "PENDING" and s_ui["completed"] == 1 and s_ui["fullPass"] == 1
          and s_ui["perTaskPass"] == {"t1": 1, "t2": 1, "t3": 1}, s_ui["perTaskPass"])
    # persist across reload and read back from real DOM inputs
    page.reload()
    restored = json.loads(page.js(
        "JSON.stringify({"
        " sec1: document.querySelector('input[data-role=\"seconds\"][data-p=\"P1\"][data-t=\"t1\"]').value,"
        " st1: document.querySelector('select[data-role=\"status\"][data-p=\"P1\"][data-t=\"t1\"]').value,"
        " p1l: document.querySelector('input[data-role=\"purpose\"][data-p=\"P1\"][data-t=\"t1\"][data-purpose=\"license\"]').checked,"
        " p1j: document.querySelector('input[data-role=\"purpose\"][data-p=\"P1\"][data-t=\"t1\"][data-purpose=\"jobs\"]').checked,"
        " cor2: document.querySelector('input[data-role=\"correct\"][data-p=\"P1\"][data-t=\"t2\"]').checked,"
        " misrev: document.querySelector('input[data-role=\"misReviewed\"][data-p=\"P1\"]').checked,"
        " notes: document.querySelector('textarea[data-role=\"notes\"][data-p=\"P1\"]').value,"
        " obs: document.querySelector('select[data-role=\"obs\"][data-p=\"P1\"][data-obs=\"foundWithin10s\"]').value,"
        " badge: document.querySelector('[data-pbadge=\"P1\"]').textContent,"
        " verdict: document.getElementById('verdict').textContent"
        "})"
    ))
    check("ui", "form_values_restored_after_reload",
          restored["sec1"] == "4.5" and restored["st1"] == "pass" and restored["p1l"] is True and restored["p1j"] is True
          and restored["cor2"] is True and restored["misrev"] is True and restored["notes"] == "used nav menu; note only text"
          and restored["obs"] == "yes" and restored["badge"] == "已完成 · 完整通过", restored)
    # build full PASS state from P1 (as persisted by UI) + P2..P5 fixtures, then export and check
    persisted = json.loads(page.js("JSON.stringify(window.__A21__.getState())"))
    full = json.loads(json.dumps(persisted))
    for n in range(2, 6):
        full["participants"][f"P{n}"] = pass_participant(3.0, 6.0, 7.0)
    page.seed(full)
    s_full = page.summary()
    payload, _, _ = download_and_parse(page, cdp, dl_dir, "json")
    check("ui", "completed_state_reloads_as_PASS", s_full["status"] == "PASS" and s_full["completed"] == 5 and s_full["fullPass"] == 5
          and payload is not None and payload["status"] == "PASS" and payload["participants"]["P1"]["notes"] == "used nav menu; note only text"
          and payload["participants"]["P1"]["mobileObs"]["foundViaMenu"] == "yes", payload and payload["summary"])

    # fixture isolation: earlier fixture activity must not have touched real/legacy keys
    check("a21", "fixture_mode_never_writes_real_keys",
          page.js("localStorage.getItem('" + REAL_KEY + "') === null && localStorage.getItem('" + LEGACY_KEY + "') === null"))

    # fixture isolation: earlier fixture activity must not have touched real/legacy keys
    check("a21", "fixture_mode_never_writes_real_keys",
          page.js("localStorage.getItem('" + REAL_KEY + "') === null && localStorage.getItem('" + LEGACY_KEY + "') === null"))

    # 12. legacy migration (real mode, real key): old records preserved, never auto-passed
    page.goto(real_url)
    page.js("localStorage.removeItem('" + REAL_KEY + "'); localStorage.removeItem('" + LEGACY_KEY + "'); true")
    legacy = {
        "tester": "站长旧测试", "testDate": "2026-12-18",
        "participants": {
            "P1": {"tasks": {"t1": {"seconds": "3.0", "correct": True}, "t2": {"seconds": "6.0", "correct": True}, "t3": {"seconds": "7.0", "correct": True}},
                   "mis": {"gov": False, "license": False, "hiring": False, "product": False}, "notes": "legacy note P1"},
            "P2": {"tasks": {"t1": {"seconds": "", "correct": False}, "t2": {"seconds": "", "correct": False}, "t3": {"seconds": "", "correct": False}},
                   "mis": {"gov": False, "license": False, "hiring": False, "product": False}, "notes": "only a legacy note"},
        },
    }
    legacy_raw = json.dumps(legacy, ensure_ascii=False)
    page.js("localStorage.setItem('" + LEGACY_KEY + "', " + json.dumps(legacy_raw) + "); location.reload(); true")
    time.sleep(0.25)
    page.wait_ready()
    mig = json.loads(page.js(
        "JSON.stringify({"
        " fixture: window.__A21__.fixture, key: window.__A21__.storageKey, state: window.__A21__.getState(),"
        " summary: window.__A21__.summarize(), newRaw: localStorage.getItem('" + REAL_KEY + "'),"
        " legacyRaw: localStorage.getItem('" + LEGACY_KEY + "')"
        "})"
    ))
    st = mig["state"]
    p1 = st["participants"]["P1"]
    p2 = st["participants"]["P2"]
    sm = mig["summary"]
    check("legacy", "real_mode_key_and_schema", mig["fixture"] is False and mig["key"] == REAL_KEY and st["schemaVersion"] == 2)
    check("legacy", "legacy_records_preserved",
          st["legacyImported"] is True and p1["legacy"] is True and p1["notes"] == "legacy note P1"
          and p1["tasks"]["t1"]["seconds"] == "3.0" and p1["tasks"]["t2"]["correct"] is True
          and p2["notes"] == "only a legacy note" and p2["legacy"] is True, p1)
    check("legacy", "legacy_fields_marked_pending_not_auto_passed",
          all(p1["tasks"][t]["status"] == "untested" for t in ("t1", "t2", "t3")) and p1["misReviewed"] is False
          and sm["completed"] == 0 and sm["fullPass"] == 0 and sm["status"] == "PENDING"
          and sm["participants"]["P1"]["complete"] is False and sm["participants"]["P1"]["legacyPending"] is True)
    check("legacy", "legacy_key_untouched_new_key_persisted",
          mig["legacyRaw"] == legacy_raw and mig["newRaw"] is not None and json.loads(mig["newRaw"])["schemaVersion"] == 2)
    dom_legacy = page.dom()
    check("legacy", "legacy_dom_pending_and_consistent", dom_consistent(dom_legacy, sm) and "PENDING" in dom_legacy["verdict"], dom_legacy["verdict"])
    # cleanup real keys in the throwaway test profile
    page.js("localStorage.removeItem('" + REAL_KEY + "'); localStorage.removeItem('" + LEGACY_KEY + "'); true")


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)

    # ---------------- B. production guard unit + CLI ----------------
    unit_cases = [
        (None, "off", None), ("", "off", None), ("   ", "off", None),
        ("off", "off", None), ("OFF", "off", None), (" off ", "off", None),
        ("sample", "sample", None), ("Sample", "sample", None),
        ("live", "live", None), ("LIVE", "live", None),
        ("examples", None, "alias"), ("bogus", None, "unapproved"), ("true", None, "unapproved"),
    ]
    for raw, exp_mode, exp_err in unit_cases:
        mode, err = resolve_production_jobs_mode(raw)
        ok = (mode == exp_mode) and ((err is None and exp_err is None) or (err is not None and exp_err is not None and exp_err in err.lower()))
        check("production_guard", f"resolver_{raw!r}", ok, {"mode": mode, "err": err})

    for raw, exp_rc, exp_out in ((None, 0, "off"), ("", 0, "off"), ("off", 0, "off"), ("sample", 0, "sample"),
                                 ("live", 0, "live"), ("examples", 1, None), ("bogus", 1, None)):
        proc = run_gate_cli(["--production-mode"], COMPACT_JOBS_MODE=raw)
        ok = proc.returncode == exp_rc and (proc.stdout.strip() == exp_out if exp_out else "FAILED" in (proc.stderr + proc.stdout))
        check("production_guard", f"cli_mode_{raw!r}", ok, {"rc": proc.returncode, "out": proc.stdout.strip(), "err": proc.stderr.strip()[:160]})
    proc_ex = run_gate_cli(["--production-mode"], COMPACT_JOBS_MODE="examples")
    check("production_guard", "cli_examples_rejected_with_alias_reason",
          proc_ex.returncode == 1 and "alias" in proc_ex.stderr.lower() and "off" in proc_ex.stderr and "sample" in proc_ex.stderr,
          proc_ex.stderr.strip())

    # workflow structure
    wf_path = ROOT / ".github" / "workflows" / "deploy.yml"
    wf = wf_path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore
        wfd = yaml.safe_load(wf)
        steps = wfd["jobs"]["build-and-verify"]["steps"]
    except Exception as exc:  # pragma: no cover
        wfd, steps = None, []
        check("production_guard", "workflow_yaml_parse", False, str(exc))
    guard_idx = next((i for i, s in enumerate(steps) if isinstance(s, dict) and s.get("id") == "jobs_mode"), -1)
    build_idx = next((i for i, s in enumerate(steps) if isinstance(s, dict) and s.get("run") == "python site/build.py"), -1)
    dist_idx = next((i for i, s in enumerate(steps) if isinstance(s, dict) and s.get("run") == "python tools/production_commerce_gate.py site/dist"), -1)
    guard = steps[guard_idx] if guard_idx >= 0 else {}
    build = steps[build_idx] if build_idx >= 0 else {}
    dist_step = steps[dist_idx] if dist_idx >= 0 else {}
    check("production_guard", "workflow_guard_exists_before_build_and_deploy", 0 <= guard_idx < build_idx < dist_idx, (guard_idx, build_idx, dist_idx))
    check("production_guard", "workflow_guard_only_reads_repo_variable",
          guard.get("env", {}).get("COMPACT_JOBS_MODE") == "${{ vars.COMPACT_JOBS_MODE }}"
          and "python tools/production_commerce_gate.py --production-mode" in guard.get("run", "")
          and "if" not in guard and guard.get("continue-on-error") in (None, False), guard)
    job_env = wfd["jobs"]["build-and-verify"].get("env", {}) if wfd else {}
    build_env = {**job_env, **(build.get("env", {}) or {})}
    check("production_guard", "workflow_build_uses_validated_output_only",
          build_env.get("COMPACT_JOBS_MODE") == "${{ steps.jobs_mode.outputs.mode }}"
          and build_env.get("COMPACT_RELEASE_BUILD") == "1"
          and build_env.get("COMPACT_PRODUCTION_RELEASE") == "1"
          and "vars.COMPACT_JOBS_MODE" not in json.dumps(build_env), build_env)
    check("production_guard", "workflow_dist_gate_rechecks_mode_with_production_flag",
          dist_step.get("env", {}).get("COMPACT_PRODUCTION_RELEASE") == "1"
          and dist_step.get("env", {}).get("COMPACT_JOBS_MODE") == "${{ steps.jobs_mode.outputs.mode }}"
          and "python tools/production_commerce_gate.py site/dist" in dist_step.get("run", ""), dist_step.get("env"))
    deploy_job = wfd["jobs"]["deploy-pages"] if wfd else {}
    check("production_guard", "deploy_job_depends_on_build_job",
          "build-and-verify" in str(deploy_job.get("needs", "")) and "always()" not in str(deploy_job.get("if", "")), deploy_job.get("needs"))
    check("production_guard", "workflow_no_raw_jobs_mode_env_bypass",
          wf.count("vars.COMPACT_JOBS_MODE") == 1 and wf.count("steps.jobs_mode.outputs.mode") == 4,
          {"vars_count": wf.count("vars.COMPACT_JOBS_MODE"), "step_output_count": wf.count("steps.jobs_mode.outputs.mode")})
    # simulate workflow guard+deploy gating: guard result gates build/deploy
    sim = {}
    for raw in (None, "off", "sample", "live", "examples", "bogus"):
        proc = run_gate_cli(["--production-mode"], COMPACT_JOBS_MODE=raw)
        sim[str(raw)] = {"exit": proc.returncode, "resolved": proc.stdout.strip() if proc.returncode == 0 else None}
    check("production_guard", "simulated_workflow_gate_allows_approved_modes_and_blocks_invalid",
          sim["None"] == {"exit": 0, "resolved": "off"} and sim["off"] == {"exit": 0, "resolved": "off"}
          and sim["sample"] == {"exit": 0, "resolved": "sample"} and sim["live"] == {"exit": 0, "resolved": "live"}
          and sim["examples"]["exit"] == 1 and sim["bogus"]["exit"] == 1, sim)

    # ---------------- C. builds ----------------
    bdir = WORK / "builds"
    if bdir.exists():
        shutil.rmtree(bdir)
    bdir.mkdir(parents=True)
    builds = {}
    release_env = dict(COMPACT_RELEASE_BUILD="1", COMPACT_PRODUCTION_RELEASE="1", COMPACT_CHECKOUT_PLAYBOOK_URL=APPROVED_PLAYBOOK_URL)

    # off: unset mode (simulate repo variable unset -> guard resolves off) + production release
    p_off = run_build(bdir / "off", COMPACT_JOBS_MODE="", **release_env)
    builds["off"] = {"rc": p_off.returncode, "html": len(list((bdir / "off").rglob("*.html"))) if (bdir / "off").exists() else 0,
                     "jobs_page": (bdir / "off" / "jobs" / "remote-rn" / "index.html").is_file(), "stderr": p_off.stderr[-400:]}
    check("build_checks", "off_release_build_ok", p_off.returncode == 0 and builds["off"]["html"] == 382 and not builds["off"]["jobs_page"], builds["off"])

    p_sample = run_build(bdir / "sample", COMPACT_JOBS_MODE="sample", **release_env)
    builds["sample"] = {"rc": p_sample.returncode, "html": len(list((bdir / "sample").rglob("*.html"))) if (bdir / "sample").exists() else 0,
                        "jobs_page": (bdir / "sample" / "jobs" / "remote-rn" / "index.html").is_file(), "stderr": p_sample.stderr[-400:]}
    check("build_checks", "sample_release_build_ok", p_sample.returncode == 0 and builds["sample"]["html"] == 387 and builds["sample"]["jobs_page"], builds["sample"])
    check("build_checks", "sample_release_mode_gate_pass",
          check_release_mode(bdir / "sample", "sample") == [] and check_release_dist(bdir / "sample")["ok"])

    # Regression for CI test_gates failures found on 2026-12-19 sample build:
    # the sample jobs HTML must not carry raw schema field names or banned public terms.
    raw_schema = ("application_fee_usd", "state_fee_usd", "special_role", "compact_slug", "state_code", "data_as_of")
    def jobs_html_clean(jobs_html: Path) -> dict:
        t = jobs_html.read_text(encoding="utf-8")
        return {"schema": [n for n in raw_schema if n in t], "banned": re.findall(r"\b(coverage|manifest|verbatim|internal)\b", t, re.I)[:5]}
    hs = jobs_html_clean(bdir / "sample" / "jobs" / "remote-rn" / "index.html")
    check("build_checks", "sample_jobs_html_no_raw_schema_or_banned_terms", not hs["schema"] and not hs["banned"], hs)
    # The embedded sample payload uses presentation-level residence keys; the old schema keys must be gone.
    sample_jobs_text = (bdir / "sample" / "jobs" / "remote-rn" / "index.html").read_text(encoding="utf-8")
    check("build_checks", "sample_jobs_payload_uses_presentation_residence_keys",
          '"residence_allowed_codes"' in sample_jobs_text and "allowed_residence_state_codes" not in sample_jobs_text and "excluded_residence_state_codes" not in sample_jobs_text)

    # M5.2: production channel + live is approved and must produce the exact route contract
    p_live_prod = run_build(bdir / "live-prod", COMPACT_JOBS_MODE="live", **release_env)
    builds["live_prod"] = {"rc": p_live_prod.returncode, "html": len(list((bdir / "live-prod").rglob("*.html"))) if (bdir / "live-prod").exists() else 0,
                           "jobs_page": (bdir / "live-prod" / "jobs" / "remote-rn" / "index.html").is_file(), "stderr": p_live_prod.stderr[-500:]}
    check("build_checks", "production_release_live_build_ok", p_live_prod.returncode == 0 and builds["live_prod"]["html"] == 387 and builds["live_prod"]["jobs_page"], builds["live_prod"])
    live_routes = json.loads((bdir / "live-prod" / "_routes.json").read_text(encoding="utf-8"))
    check("build_checks", "production_live_routes_exact", live_routes == {"version": 1, "include": ["/api/jobs/remote-rn", "/jobs/remote-rn/", "/jobs/remote-rn/utilization-review/", "/jobs/remote-rn/case-management/", "/jobs/remote-rn/triage/", "/jobs/remote-rn/job/*", "/jobs/remote-rn/sitemap.xml"], "exclude": []}, live_routes)
    check("build_checks", "production_live_dist_gate_rechecks",
          check_release_mode(bdir / "live-prod", "live", env={"COMPACT_PRODUCTION_RELEASE": "1"}) == [])
    # workflow dist CLI with live mode must pass too
    proc_live_dist = run_gate_cli([str(bdir / "live-prod")], COMPACT_JOBS_MODE="live", COMPACT_PRODUCTION_RELEASE="1")
    check("build_checks", "dist_cli_allows_live_production", proc_live_dist.returncode == 0 and "jobs.mode=live" in proc_live_dist.stdout, proc_live_dist.stdout[:200])
    # off/sample _routes.json must never route the API to a Function
    for m in ("off", "sample"):
        rts = json.loads((bdir / m / "_routes.json").read_text(encoding="utf-8"))
        check("build_checks", f"{m}_routes_no_function_intercept",
              rts.get("version") == 1 and "/api/jobs/remote-rn" not in rts.get("include", []) and not rts.get("exclude"), rts)

    # local live build remains available (no production-release flag) + passes mode contract
    p_live = run_build(bdir / "live-local", COMPACT_RELEASE_BUILD="1", COMPACT_CHECKOUT_PLAYBOOK_URL=APPROVED_PLAYBOOK_URL, COMPACT_JOBS_MODE="live")
    builds["live_local"] = {"rc": p_live.returncode, "html": len(list((bdir / "live-local").rglob("*.html"))) if (bdir / "live-local").exists() else 0,
                            "jobs_page": (bdir / "live-local" / "jobs" / "remote-rn" / "index.html").is_file(), "stderr": p_live.stderr[-400:]}
    check("build_checks", "local_live_build_still_available", p_live.returncode == 0 and builds["live_local"]["html"] == 387 and builds["live_local"]["jobs_page"], builds["live_local"])
    check("build_checks", "local_live_mode_contract_pass", check_release_mode(bdir / "live-local", "live") == [] and check_release_dist(bdir / "live-local")["ok"])
    hl = jobs_html_clean(bdir / "live-local" / "jobs" / "remote-rn" / "index.html")
    check("build_checks", "local_live_jobs_html_no_raw_schema_or_banned_terms", not hl["schema"] and not hl["banned"], hl)
    results["builds"] = builds

    # ---------------- C2. package consistency ----------------
    def sha256_file(p: Path) -> str:
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    def zip_hashes(zp: Path) -> dict:
        out = {}
        with zipfile.ZipFile(zp) as zf:
            for zi in zf.infolist():
                if zi.is_dir():
                    continue
                out[zi.filename] = hashlib.sha256(zf.read(zi)).hexdigest()
        return out

    def dist_hashes(d: Path) -> dict:
        out = {}
        for p in sorted(d.rglob("*")):
            if p.is_file():
                out[p.relative_to(d).as_posix()] = sha256_file(p)
        return out

    pk = {}
    for mode, zp, expected_sha in (("off", OFF_ZIP, OFF_ZIP_SHA), ("sample", SAMPLE_ZIP, SAMPLE_ZIP_SHA)):
        actual_zip_sha = sha256_file(zp)
        zh = zip_hashes(zp)
        dh = dist_hashes(bdir / mode)
        only_zip = sorted(set(zh) - set(dh))
        only_dist = sorted(set(dh) - set(zh))
        differing = sorted(k for k in set(zh) & set(dh) if zh[k] != dh[k])
        same = not only_zip and not only_dist and not differing
        root_ok = "index.html" in zh and not any(k.startswith("site-dist/") for k in zh)
        pk[mode] = {"zip": zp.relative_to(ROOT).as_posix(), "zip_sha256": actual_zip_sha, "zip_sha_unchanged": actual_zip_sha == expected_sha,
                    "entries": len(zh), "dist_files": len(dh), "identical_to_fresh_build": same,
                    "only_in_zip": only_zip[:10], "only_in_dist": only_dist[:10], "differing": differing[:10], "root_ok": root_ok}
        check("package_checks", f"{mode}_zip_sha256_unchanged", actual_zip_sha == expected_sha, actual_zip_sha)
        check("package_checks", f"{mode}_fresh_build_matches_candidate_zip", same, pk[mode])
        # M5.2 + funnel.js + 4 funnel beacon endpoints: dist ships _routes.json (401/402 entries)
        check("package_checks", f"{mode}_zip_root_and_entries", root_ok and len(zh) == (429 if mode == "off" else 434) and "_routes.json" in zh, {"root_ok": root_ok, "entries": len(zh)})
    results["packages"] = pk
    # build outputs must be byte-identical to M4.1 prebuilt dirs if they exist
    for mode in ("off", "sample"):
        old_dir = ROOT / ".tmp" / "m41-release" / mode
        if old_dir.is_dir():
            same_old = dist_hashes(old_dir) == dist_hashes(bdir / mode)
            check("package_checks", f"{mode}_build_matches_m41_prebuilt", same_old)
            pk[mode]["matches_m41_prebuilt"] = same_old

    # ---------------- A. Chrome A21 ----------------
    # serve docs/ so localStorage works on http://127.0.0.1 (isolated temp profile, separate CDP port)
    server, _thread, base = start_server(ROOT / "docs")
    try:
        with ChromeSession(port=CDP_PORT):
            cdp = CDP(port=CDP_PORT)
            try:
                chrome_a21(cdp, base)
            finally:
                cdp.close()
    finally:
        server.shutdown()
        server.server_close()

    # ---------------- D. commerce gate still effective ----------------
    ok_cfg = clean_env(COMPACT_CHECKOUT_PLAYBOOK_URL=APPROVED_PLAYBOOK_URL)
    cfg = json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))
    check("commerce", "release_config_valid_approved", check_release_config(cfg, ok_cfg) == [])
    check("commerce", "release_config_missing_rejected", bool(check_release_config(cfg, clean_env())))
    cfg19 = json.loads(json.dumps(cfg))
    cfg19["monetization"]["paid_products"].append({"id": "reminder", "price_usd": 19, "status": "live"})
    check("commerce", "release_config_19_rejected", any("$19" in e for e in check_release_config(cfg19, ok_cfg)))
    p_gate_cfg = run_gate_cli(["--release-config"], COMPACT_CHECKOUT_PLAYBOOK_URL=APPROVED_PLAYBOOK_URL)
    check("commerce", "cli_release_config_pass", p_gate_cfg.returncode == 0 and "PASS" in p_gate_cfg.stdout, p_gate_cfg.stdout.strip())
    p_gate_dist = run_gate_cli([str(bdir / "sample")], COMPACT_JOBS_MODE="sample", COMPACT_PRODUCTION_RELEASE="1")
    check("commerce", "cli_dist_gate_sample_pass", p_gate_dist.returncode == 0 and "MODE DIST GATE PASS" in p_gate_dist.stdout, p_gate_dist.stdout.strip())

    # ---------------- finalize ----------------
    results["finished_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    total = sum(1 for v in results.values() if isinstance(v, list) for x in v if isinstance(x, dict) and "pass" in x)
    results["summary"] = {"total_checks": total, "failures": failures, "ok": not failures}
    out = EVID / "test-m411.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"total_checks": total, "failures": failures, "ok": not failures}, ensure_ascii=False))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
