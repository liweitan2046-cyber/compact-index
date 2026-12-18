#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build RN-SUPPLY-01.1 deliverables from raw evidence (QA-01.1 remediation).

Key changes vs v1:
  * status is computed by qa_rules.evaluate_bundle() from raw evidence; a
    previously assigned `verified` value is never used as proof.
  * jobs that cannot be confirmed go to pending-jobs.csv and are excluded from
    verified counts; closed/invalid jobs go to rejected-jobs.csv.
  * posted-date windows use UTC calendar days: 0 <= days_ago < N; future and
    unknown dates are counted separately.
  * negative tests are executed and written to test-results.json.

Outputs in research/rn-supply/:
  verified-jobs.csv, pending-jobs.csv, rejected-jobs.csv, employers.csv,
  summary.json, test-results.json
"""
import csv
import gzip
import html as htmllib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import curated  # noqa: E402
import employers_data  # noqa: E402
import qa_rules  # noqa: E402
import qa_tests  # noqa: E402
import rejections  # noqa: E402
import sources  # noqa: E402

EVID = os.path.join(ROOT, "evidence")
QA_DIR = os.path.join(EVID, "qa-01.1")
TODAY = "2026-12-18"

REASON_TEXT = {
    "evidence_file_missing": "证据文件缺失或为空",
    "official_source_unverified": "官方来源无法核验（HTTP 状态或域名不符）",
    "official_identity_mismatch": "官方职位身份不一致（职位 ID 或标题不匹配）",
    "posting_not_open": "官方职位未确认在招（缺少有效 JobPosting 或状态异常）",
    "apply_entry_unconfirmed": "申请入口无法确认",
    "apply_identity_mismatch": "申请入口职位身份不一致",
    "apply_flow_unconfirmed": "申请表单或可进入的申请流程未确认",
    "rate_limited_fallback_unconfirmed": "原始 HTTP 429 且官方备用接口无法确认",
    "apply_page_gone": "申请页返回 404/410",
    "apply_entry_gone": "申请入口返回 404/410",
    "missing_remote_evidence": "缺少明确远程原文证据",
    "missing_rn_evidence": "缺少 RN 接受原文证据",
    "compact_evidence_insufficient": "Compact License 原文证据不足或与判定不一致",
    "license_condition_conflict": "执照条件存在冲突",
    "schema_invalid": "字段枚举或跨字段一致性不通过",
    "duplicate_job": "重复职位或多州重复发布",
    "closed_posting": "职位已关闭或过期",
}


def load_jsonl(path):
    out = []
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def utc_iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def file_mtime(path):
    return utc_iso(os.path.getmtime(path)) if os.path.exists(path) else ""


def employer_of(site, jid, rec):
    if site == "workday":
        tenant = (rec.get("tenant") or "").lower()
        if "elevance" in tenant:
            return "elevance"
        if "highmark" in tenant:
            return "highmark"
        return tenant or "workday"
    if site == "lever":
        return "includedhealth"
    if site == "greenhouse-oscar":
        return "oscar"
    if site == "greenhouse-pointc":
        return "pointc"
    if site == "direct":
        if jid.startswith("imagine360"):
            return "imagine360"
        if jid.startswith("nyl"):
            return "newyorklife"
        if jid.startswith("corvel"):
            return "corvel"
    return site


def clean_expires(s):
    if not s:
        return ""
    s = str(s).strip()
    s = s.replace(" 00:00:00T23:59", "")
    if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", s):
        s = s[:10]
    return s


def clean_posted(s):
    if not s:
        return ""
    s = str(s).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", s):
        s = s[:10]
    return s


def evidence_path(site, jid, rec):
    if site in ("centene", "cvs", "uhg", "acentra", "newport", "magellan"):
        return f"evidence/pages/{site}/{jid}.html.gz"
    if site == "workday":
        tenant = rec.get("tenant") or ""
        return f"evidence/raw/workday/{tenant}__{jid}.json"
    if site == "lever":
        return "evidence/raw/lever-raw__includedhealth.json"
    if site in ("greenhouse-oscar", "greenhouse-pointc"):
        return f"evidence/raw/greenhouse__{site.split('-')[1]}.json"
    if site == "direct":
        if jid.startswith("imagine360"):
            return "evidence/raw/direct-imagine360.html"
        if jid.startswith("nyl"):
            return "evidence/raw/direct-newyorklife.html"
        if jid.startswith("corvel"):
            return "evidence/raw/direct-corvel.html"
    return ""


def first_seen(site, jid, rec):
    if rec.get("checked_at"):
        return rec["checked_at"]
    rel = evidence_path(site, jid, rec)
    p = os.path.join(ROOT, rel)
    if site == "direct":
        p = os.path.join(EVID, "parsed", "direct.jsonl")
    return file_mtime(p)


def read_ev_body(ev):
    if not ev:
        return ""
    if ev.get("body"):
        return ev["body"]
    rel = ev.get("evidence_file")
    if rel:
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            return open(p, encoding="utf-8", errors="replace").read()
    return ""


def normalize_loc(loc):
    if not loc:
        return ""
    if isinstance(loc, str):
        return loc
    if isinstance(loc, list):
        parts = []
        for x in loc[:3]:
            if isinstance(x, dict):
                name = x.get("name")
                if not name:
                    addr = x.get("address") or {}
                    name = ", ".join(v for v in [addr.get("addressLocality"), addr.get("addressRegion")] if v)
                if name:
                    parts.append(name)
            else:
                parts.append(str(x))
        more = f" (+{len(loc) - 3} more)" if len(loc) > 3 else ""
        return "; ".join(parts) + more
    return str(loc)


def build_row(site, jid, ann, rec, live, emp, ev, resolved_apply):
    off = live.get("official") or {}
    ap = live.get("apply") or {}
    fb = live.get("fallback") or {}
    checks = ev["checks"]
    details = ev["details"]
    q = details.get("quotes", {})
    remote_ev = ann.get("remote_quote") or q.get("remote", {}).get("evidence") or ann.get("remote_basis") or ""
    compact_ev = q.get("compact", {}).get("evidence") or ""
    if site in qa_rules.WORKDAY_SITES:
        if ev["status"] == "verified":
            apply_evidence = "workday_cxs_jobPostingInfo(canApply=true;jobReqId match;title match)"
        elif checks.get("apply_entry"):
            apply_evidence = "workday_cxs_jobPostingInfo(canApply=true;jobReqId match;title match)"
        else:
            apply_evidence = "not_verified"
        can_apply = details.get("apply", {}).get("cxs_canApply")
    else:
        apply_evidence = "apply_form_or_flow_http_200" if checks.get("apply_entry") else "not_verified"
        can_apply = True if checks.get("apply_entry") else False
    failed = [k for k, v in checks.items() if not v]
    live_paths = []
    for x in (off, ap, fb):
        if x.get("evidence_file"):
            live_paths.append(x["evidence_file"])
    for pr in (live.get("probes") or {}).values():
        if pr.get("evidence_file"):
            live_paths.append(pr["evidence_file"])
    row = {
        "employer_id": emp,
        "employer_name": employers_data.NAME_BY_ID.get(emp, emp),
        "source_job_id": jid,
        "canonical_url": rec.get("canonical_url") or "",
        "apply_url": resolved_apply or rec.get("apply_url") or "",
        "title": rec.get("title") or "",
        "role_family": ann.get("role_family", ""),
        "remote_type": "fully_remote",
        "remote_evidence": remote_ev,
        "license_text": ann.get("license_quote", ""),
        "compact_rule": ann.get("compact_rule", ""),
        "specified_licenses": ann.get("specified_licenses", ""),
        "conflict": ann.get("conflict", ""),
        "rn_license_evidence": ann.get("rn_quote", ""),
        "location_label": ann.get("location_label", ""),
        "residence_rule": ann.get("residence_rule", ""),
        "allowed_residence_states": ann.get("allowed_residence_states", ""),
        "patient_states": ann.get("patient_states", ""),
        "work_timezone": ann.get("work_timezone", ""),
        "shift_text": ann.get("shift_text", ""),
        "weekend_rule": ann.get("weekend_rule", ""),
        "required_experience": ann.get("required_experience", ""),
        "preferred_experience": ann.get("preferred_experience", ""),
        "specialty": ann.get("specialty", ""),
        "travel": ann.get("travel", ""),
        "salary_text": ann.get("salary_text", ""),
        "posted_at": clean_posted(ann.get("posted_at") or rec.get("posted_at")),
        "expires_at": clean_expires(ann.get("expires_at") or rec.get("expires_at")),
        "first_seen_at": first_seen(site, jid, rec),
        "last_verified_at": live.get("checked_at") or "",
        "status": ev["status"],
        "review_reason": ann.get("review_reason", ""),
        "official_page_http_status": off.get("http_status") if live else "",
        "apply_entry_http_status": ap.get("http_status") if live else "",
        "apply_entry_evidence": apply_evidence,
        "apply_entry_can_apply": can_apply if live else "",
        "evidence_checked_at": live.get("checked_at") or "",
        "evidence_path": evidence_path(site, jid, rec),
        "source_site_key": site,
        # QA-01.1 audit columns
        "official_page_final_url": off.get("final_url") or "",
        "official_identity_match": checks.get("official_identity"),
        "official_jobposting_title": details.get("official", {}).get("jobposting_title")
        or details.get("official", {}).get("workday_title") or "",
        "apply_entry_final_url": ap.get("final_url") or "",
        "apply_entry_fallback_http_status": fb.get("http_status") if fb else "",
        "apply_entry_identity_match": checks.get("apply_identity"),
        "apply_entry_flow_evidence": (
            "workday_cxs_canApply=" + str(details.get("apply", {}).get("cxs_canApply"))
            if site in qa_rules.WORKDAY_SITES else
            ",".join(k for k, v in (details.get("apply", {}).get("flow_markers") or {}).items() if v)
        ),
        "compact_license_evidence": compact_ev,
        "qa_checked_at": live.get("checked_at") or "",
        "qa_checks_passed": f"{len(checks) - len(failed)}/{len(checks)}",
        "qa_failed_checks": ";".join(failed),
        "live_evidence_paths": "; ".join(live_paths),
    }
    return row, failed


def main():
    recs = sources.load_all()
    live = {}
    for r in load_jsonl(os.path.join(QA_DIR, "live-check.jsonl")):
        live[r["job_key"]] = r
    employers_meta = {e["employer_id"]: e for e in employers_data.EMPLOYERS}
    run_meta = {}
    rm_path = os.path.join(QA_DIR, "run-meta.json")
    if os.path.exists(rm_path):
        run_meta = json.load(open(rm_path, encoding="utf-8"))
    manual_path = os.path.join(QA_DIR, "manual-review.json")
    manual_meta = json.load(open(manual_path, encoding="utf-8")) if os.path.exists(manual_path) else {}

    # ------------------------------------------------------------------
    # 1. evaluate all 47 curated jobs from raw evidence
    # ------------------------------------------------------------------
    all_rows = []
    pending_rows = []
    qa_rejected_rows = []
    verified_rows = []
    eval_by_key = {}
    for (site, jid), ann in curated.VERIFIED.items():
        jk = f"{site}:{jid}"
        rec = recs[(site, jid)]
        base = qa_rules.load_base_evidence(site, jid, rec)
        rec_b = dict(rec)
        rec_b["raw_text"] = base["raw_text"]
        rec_b["structured"] = base["structured"]
        lv = live.get(jk) or {}
        emp = employer_of(site, jid, rec)
        resolved_apply = lv.get("resolved_apply_url") or rec.get("apply_url") or ""
        off = dict(lv.get("official") or {})
        ap = dict(lv.get("apply") or {})
        fb = dict(lv.get("fallback") or {})
        probes = {}
        for k, pr in (lv.get("probes") or {}).items():
            pr2 = dict(pr)
            pr2["body"] = read_ev_body(pr)
            probes[k] = pr2
        off["body"] = read_ev_body(off)
        ap["body"] = read_ev_body(ap)
        if fb:
            fb["body"] = read_ev_body(fb)
        evidence_files = list(base["files"])
        for x in (off, ap, fb):
            if x.get("evidence_file"):
                evidence_files.append(x["evidence_file"])
        for pr in probes.values():
            if pr.get("evidence_file"):
                evidence_files.append(pr["evidence_file"])
        bundle = {
            "site": site, "jid": jid, "employer_id": emp,
            "rec": rec_b, "ann": ann,
            "official": off, "apply": ap, "fallback": fb, "probes": probes,
            "evidence_files": evidence_files,
            "evidence_root": ROOT,
            "now": lv.get("checked_at") or qa_rules.iso_now(),
            "resolved_apply_url": resolved_apply,
        }
        if not lv:
            # no live evidence at all -> pending, never verified
            ev = {"status": "pending", "checks": {k: False for k in (
                "official_source", "official_identity", "open_status", "apply_entry",
                "apply_identity", "apply_flow", "remote_evidence", "rn_evidence",
                "compact_evidence", "fields_consistent", "evidence_exists")},
                "reasons": ["evidence_file_missing"], "hard_invalid": [], "details": {}}
        else:
            ev = qa_rules.evaluate_bundle(bundle)
        eval_by_key[jk] = ev
        row, failed = build_row(site, jid, ann, rec, lv, emp, ev, resolved_apply)
        all_rows.append(row)
        if ev["status"] == "verified":
            verified_rows.append(row)
        elif ev["status"] == "pending":
            prow = dict(row)
            prow["pending_reason_codes"] = ";".join(ev["reasons"])
            prow["pending_reasons"] = "; ".join(REASON_TEXT.get(r, r) for r in ev["reasons"])
            pending_rows.append(prow)
        else:  # rejected by QA live recheck
            code = (ev.get("hard_invalid") or ev.get("reasons") or ["qa_invalid"])[0]
            detail_bits = [REASON_TEXT.get(c, c) for c in ev.get("hard_invalid", [])]
            detail_bits += [REASON_TEXT.get(r, r) for r in ev["reasons"]]
            qa_rejected_rows.append({
                "employer_id": emp,
                "employer_name": employers_data.NAME_BY_ID.get(emp, emp),
                "source_job_id": jid,
                "title": rec.get("title") or "",
                "canonical_url": rec.get("canonical_url") or "",
                "role_family": ann.get("role_family", ""),
                "location": ann.get("location_label", ""),
                "rejection_stage": "qa_live_recheck",
                "rejection_reason_code": code,
                "rejection_reason": "; ".join(dict.fromkeys(detail_bits)) or "QA live recheck failed",
                "evidence_quote": "",
                "source_checked_at": lv.get("checked_at") or qa_rules.iso_now(),
            })

    # duplicate check on verified rows (same job ID / canonical / apply URL)
    dup_flags, dup_groups = qa_rules.check_duplicates(verified_rows)
    if dup_flags:
        keep = []
        for i, row in enumerate(verified_rows):
            if i in dup_flags:
                row = dict(row)
                row["status"] = "pending"
                row["qa_failed_checks"] = (row.get("qa_failed_checks", "") + ";duplicate_job").strip(";")
                prow = dict(row)
                prow["pending_reason_codes"] = "duplicate_job"
                prow["pending_reasons"] = REASON_TEXT["duplicate_job"]
                pending_rows.append(prow)
            else:
                keep.append(row)
        verified_rows = keep

    # ------------------------------------------------------------------
    # 2. rejected jobs (historical screening + manual + CVS + Bayada)
    # ------------------------------------------------------------------
    screened = json.load(open(os.path.join(EVID, "screened-candidates.json"), encoding="utf-8"))
    rejected_rows = []
    ver_keys = set(curated.VERIFIED.keys())
    manual_list = rejections.manual_rejections()
    manual_emp_ids = {(m["employer_id"], str(m["source_job_id"])) for m in manual_list}
    for item in screened:
        key = (item["site"], str(item["id"]))
        if key in ver_keys:
            continue
        if (employer_of(item["site"], str(item["id"]), recs[key]), str(item["id"])) in manual_emp_ids:
            continue
        rec = recs[key]
        code, detail, quote = rejections.classify_screened(rec, item)
        if code == "unclassified":
            print("UNCLASSIFIED", key, rec["title"])
        locs = item.get("locations") or []
        loc_str = "; ".join(locs[:2]) + (f" (+{len(locs) - 2} more)" if len(locs) > 2 else "")
        if code == "onsite_or_field_location" and loc_str:
            quote = locs[0]
        emp = employer_of(item["site"], str(item["id"]), rec)
        rejected_rows.append({
            "employer_id": emp,
            "employer_name": employers_data.NAME_BY_ID.get(emp, emp),
            "source_job_id": str(item["id"]),
            "title": rec["title"] or "",
            "canonical_url": rec["canonical_url"] or "",
            "role_family": item.get("family") or "",
            "location": loc_str,
            "rejection_stage": "keyword_screen",
            "rejection_reason_code": code,
            "rejection_reason": detail,
            "evidence_quote": quote or "",
            "source_checked_at": rec.get("checked_at") or "",
        })

    board_cache = {}

    def board_text(fname, jid):
        if not fname.endswith(".json"):
            fname = fname + ".json"
        if fname not in board_cache:
            board_cache[fname] = json.load(open(os.path.join(EVID, "raw", fname), encoding="utf-8"))
        data = board_cache[fname]
        if fname.startswith("greenhouse__"):
            for j in data["jobs"]:
                if str(j["id"]) == str(jid):
                    return sources.plain_html(j.get("content", ""))
        if fname.startswith("lever-raw__"):
            for j in data["postings"]:
                if str(j["id"]) == str(jid):
                    lists = " ".join(sources.plain_html(l.get("content", "")) for l in j.get("lists", []))
                    return sources.norm(sources.plain_html(j.get("description", "")) + " " + lists)
        return ""

    manual_errors = []
    for m in manual_list:
        tk = m.get("text_key")
        text = ""
        if tk and tk[0] == "board":
            text = board_text(tk[1], tk[2])
        elif tk:
            text = recs[(tk[0], tk[1])]["text"]
        q = m.get("quote") or ""
        if q and text and q not in text:
            manual_errors.append((m["source_job_id"], q[:70]))
        rejected_rows.append({
            "employer_id": m["employer_id"],
            "employer_name": employers_data.NAME_BY_ID.get(m["employer_id"], m["employer_id"]),
            "source_job_id": m["source_job_id"],
            "title": m["title"],
            "canonical_url": m["canonical_url"],
            "role_family": m.get("role_family", ""),
            "location": m.get("location", ""),
            "rejection_stage": m.get("stage", "manual_review"),
            "rejection_reason_code": m["code"],
            "rejection_reason": m["detail"],
            "evidence_quote": q,
            "source_checked_at": TODAY,
        })
    if manual_errors:
        print("MANUAL QUOTE ERRORS:")
        for e in manual_errors:
            print("  ", e)
        raise SystemExit(1)

    cvs_rows = [r for r in load_jsonl(os.path.join(EVID, "parsed", "cvs.jsonl")) if not r.get("jobposting")]
    for r in cvs_rows:
        key = r.get("key") or (re.search(r"/job/(R\d+)/", r.get("url") or "") or [None, "unknown"])[1]
        title = ""
        p = os.path.join(EVID, "pages", "cvs", f"{key}.html.gz")
        if os.path.exists(p):
            page = gzip.open(p, "rt", encoding="utf-8", errors="replace").read()
            mm = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
            if mm:
                title = sources.norm(htmllib.unescape(mm.group(1)))
                title = re.sub(r"\s+in\s+.*$", "", title)
        if not title:
            slug = (r.get("url") or "").rstrip("/").split("/")[-1]
            title = slug.replace("-", " ")
        rejected_rows.append({
            "employer_id": "cvs",
            "employer_name": "CVS Health",
            "source_job_id": key,
            "title": title,
            "canonical_url": r.get("url") or "",
            "role_family": "",
            "location": "Work at Home / Field (per posting title)",
            "rejection_stage": "closed_page_check",
            "rejection_reason_code": "closed_posting",
            "rejection_reason": "CVS job page returns HTTP 200 but shows 'the job you are trying to apply for has been filled' and contains no JobPosting data.",
            "evidence_quote": "the job you are trying to apply for has been filled",
            "source_checked_at": r.get("checked_at") or TODAY,
        })

    probe = json.load(open(os.path.join(EVID, "board-probe-summary.json"), encoding="utf-8"))
    for b in probe:
        if b["slug"] == "bayada" and b["status"] == "ok":
            for m in b["match_list"]:
                loc = (m.get("location") or "").split("|")[0].strip()
                rejected_rows.append({
                    "employer_id": "bayada",
                    "employer_name": "Bayada Home Health Care",
                    "source_job_id": str(m["id"]),
                    "title": m["title"],
                    "canonical_url": m["url"],
                    "role_family": "",
                    "location": loc,
                    "rejection_stage": "board_screening",
                    "rejection_reason_code": "onsite_or_field_location",
                    "rejection_reason": "Greenhouse board location is a specific city/ZIP service area; title describes home-care or school nursing, not a remote role.",
                    "evidence_quote": loc,
                    "source_checked_at": TODAY,
                })

    # append jobs that failed QA live recheck (closed / invalid)
    rejected_rows.extend(qa_rejected_rows)

    # ------------------------------------------------------------------
    # 3. negative tests
    # ------------------------------------------------------------------
    test_out = qa_tests.run_all()
    json.dump(test_out, open(os.path.join(ROOT, "test-results.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"negative tests: {test_out['passed']}/{test_out['total']} passed")

    # ------------------------------------------------------------------
    # 4. employers
    # ------------------------------------------------------------------
    v_by_emp = defaultdict(list)
    for r in verified_rows:
        v_by_emp[r["employer_id"]].append(r)
    p_by_emp = defaultdict(list)
    for r in pending_rows:
        p_by_emp[r["employer_id"]].append(r)
    rej_by_emp = Counter(r["employer_id"] for r in rejected_rows)
    employer_rows = []
    for e in employers_data.EMPLOYERS:
        eid = e["employer_id"]
        vj = v_by_emp.get(eid, [])
        pj = p_by_emp.get(eid, [])
        employer_rows.append({
            "employer_id": eid,
            "employer_name": e["employer_name"],
            "official_careers_url": e["official_careers_url"],
            "ats_platform": e["ats_platform"],
            "discovery_channel": e["discovery_channel"],
            "official_entry_verified": e.get("official_entry_verified", "yes"),
            "investigated_at": "2026-12-17",
            "verified_jobs": len(vj),
            "verified_job_ids": "; ".join(r["source_job_id"] for r in vj),
            "pending_jobs": len(pj),
            "pending_job_ids": "; ".join(r["source_job_id"] for r in pj),
            "rejected_or_excluded_jobs": rej_by_emp.get(eid, 0),
            "notes": e["notes"],
        })

    # ------------------------------------------------------------------
    # 5. summary
    # ------------------------------------------------------------------
    n_verified = len(verified_rows)
    n_pending = len(pending_rows)
    n_qa_rejected = len(qa_rejected_rows)
    n_ver_emp = len(v_by_emp)
    emp_counts = Counter(r["employer_id"] for r in verified_rows)
    top_emp, top_n = emp_counts.most_common(1)[0] if emp_counts else ("", 0)
    share = round(top_n / n_verified, 4) if n_verified else 0
    dup_keys = Counter((r["employer_id"], r["source_job_id"]) for r in verified_rows)
    duplicates = sum(1 for k, c in dup_keys.items() if c > 1)

    req_fields = ["employer_id", "employer_name", "source_job_id", "canonical_url", "apply_url", "title",
                  "role_family", "remote_type", "remote_evidence", "license_text", "compact_rule",
                  "specified_licenses", "rn_license_evidence", "location_label", "residence_rule",
                  "work_timezone", "shift_text", "weekend_rule", "required_experience", "preferred_experience",
                  "specialty", "travel", "posted_at", "first_seen_at", "last_verified_at", "status",
                  "review_reason", "evidence_path", "source_site_key"]
    conform = sum(1 for r in verified_rows if all(str(r.get(f, "")).strip() for f in req_fields))
    checks_keys = ["official_source", "official_identity", "open_status", "apply_entry",
                   "apply_identity", "apply_flow", "remote_evidence", "rn_evidence",
                   "compact_evidence", "fields_consistent", "evidence_exists"]
    check_counts = {k: 0 for k in checks_keys}
    all_check_counts = {k: 0 for k in checks_keys}
    for row in all_rows:
        jk = f"{row['source_site_key']}:{row['source_job_id']}"
        ev = eval_by_key.get(jk) or {}
        for k in checks_keys:
            if (ev.get("checks") or {}).get(k):
                all_check_counts[k] += 1
    for row in verified_rows:
        jk = f"{row['source_site_key']}:{row['source_job_id']}"
        ev = eval_by_key.get(jk) or {}
        for k in checks_keys:
            if (ev.get("checks") or {}).get(k):
                check_counts[k] += 1

    apply_ok_n = sum(1 for r in verified_rows
                     if eval_by_key.get(f"{r['source_site_key']}:{r['source_job_id']}", {}).get("checks", {}).get("apply_entry"))
    remote_rn_n = sum(1 for r in verified_rows
                      if eval_by_key.get(f"{r['source_site_key']}:{r['source_job_id']}", {}).get("checks", {}).get("remote_evidence")
                      and eval_by_key.get(f"{r['source_site_key']}:{r['source_job_id']}", {}).get("checks", {}).get("rn_evidence"))
    official_n = sum(1 for r in verified_rows
                     if eval_by_key.get(f"{r['source_site_key']}:{r['source_job_id']}", {}).get("checks", {}).get("official_source")
                     and r.get("evidence_path"))
    schema_n = sum(1 for r in verified_rows
                   if eval_by_key.get(f"{r['source_site_key']}:{r['source_job_id']}", {}).get("checks", {}).get("fields_consistent"))
    evid_n = sum(1 for r in verified_rows
                 if eval_by_key.get(f"{r['source_site_key']}:{r['source_job_id']}", {}).get("checks", {}).get("evidence_exists"))

    # compact stats
    compact_counts = Counter(r["compact_rule"] for r in verified_rows)
    compact_explicit = compact_counts.get("required", 0) + compact_counts.get("accepted", 0)
    conflict_rows = [r for r in verified_rows if str(r.get("conflict", "")).strip()]
    explicit_no_conflict = sum(1 for r in verified_rows
                               if r["compact_rule"] in ("required", "accepted") and not str(r.get("conflict", "")).strip())

    # posted windows: UTC calendar day, 0 <= days_ago < N
    today_utc = datetime.now(timezone.utc).date()
    posted_known = posted_unknown = posted_future = 0
    w7 = w14 = w30 = older = 0
    for r in verified_rows:
        p = r["posted_at"]
        if not p:
            posted_unknown += 1
            continue
        try:
            d = datetime.strptime(p[:10], "%Y-%m-%d").date()
        except Exception:
            posted_unknown += 1
            continue
        days = (today_utc - d).days
        if days < 0:
            posted_future += 1
            continue
        posted_known += 1
        if 0 <= days < 7:
            w7 += 1
        if 0 <= days < 14:
            w14 += 1
        if 0 <= days < 30:
            w30 += 1
        if days >= 30:
            older += 1

    fam = Counter(r["role_family"] for r in verified_rows)
    res = Counter(r["residence_rule"] for r in verified_rows)
    tz_stated = sum(1 for r in verified_rows if r["work_timezone"] and r["work_timezone"].lower() != "not stated")
    wk = Counter(r["weekend_rule"] for r in verified_rows)
    salary_public = sum(1 for r in verified_rows if r["salary_text"].strip())
    ats_api_sites = {"workday", "centene", "cvs", "magellan", "lever", "greenhouse-oscar", "greenhouse-pointc"}
    api_jobs = sum(1 for r in verified_rows if r["source_site_key"] in ats_api_sites)
    html_jobs = n_verified - api_jobs
    workday_jobs = sum(1 for r in verified_rows if r["source_site_key"] in {"workday", "centene", "cvs", "magellan"})
    other_jobs = n_verified - workday_jobs
    est_minutes = round(workday_jobs * 1.0 + other_jobs * 0.4 + n_verified * 0.3, 1)

    rej_codes = Counter(r["rejection_reason_code"] for r in rejected_rows)
    pending_codes = Counter()
    for r in pending_rows:
        for c in (r.get("pending_reason_codes") or "").split(";"):
            if c:
                pending_codes[c] += 1

    # maintenance measurement (P1-02)
    live_rows = list(live.values())
    rate_limited_jobs = []
    for lv in live_rows:
        ap = lv.get("apply") or {}
        fb = lv.get("fallback") or {}
        off = lv.get("official") or {}
        rl = (ap.get("http_status") == 429 or fb.get("rate_limited") or off.get("rate_limited")
              or any(a.get("http_status") == 429 for a in (fb.get("attempts") or [])))
        if rl:
            rate_limited_jobs.append(lv["job_key"])
    automation_seconds = run_meta.get("automation_elapsed_seconds")
    automation_minutes = round(automation_seconds / 60.0, 2) if automation_seconds is not None else None
    manual_minutes = manual_meta.get("manual_minutes")
    total_actual_minutes = round((automation_minutes or 0) + (manual_minutes or 0), 2) if (automation_minutes is not None or manual_minutes is not None) else None
    maintenance = {
        "run_started_at_utc": run_meta.get("started_at_utc"),
        "run_finished_at_utc": run_meta.get("finished_at_utc"),
        "automation_elapsed_seconds": automation_seconds,
        "automation_elapsed_minutes": automation_minutes,
        "manual_intervention_minutes": manual_minutes,
        "manual_intervention_notes": manual_meta.get("notes", ""),
        "manual_intervention_actions": manual_meta.get("actions", []),
        "actual_total_minutes": total_actual_minutes,
        "success_verified_jobs": n_verified,
        "pending_jobs": n_pending,
        "invalid_jobs": n_qa_rejected,
        "rate_limited_jobs": len(rate_limited_jobs),
        "rate_limited_job_keys": rate_limited_jobs,
        "requests_issued": run_meta.get("requests_issued_this_run"),
        "http_429_responses": run_meta.get("http_429_responses_this_run"),
        "network_errors": run_meta.get("network_errors_this_run"),
        "jobs_checked": len(live_rows),
    }

    hard = {
        "employers_investigated_min_20": {"value": len(employer_rows), "target_min": 20,
                                          "pass": len(employer_rows) >= 20},
        "verified_jobs_min_15": {"value": n_verified, "target_min": 15, "ideal": 50,
                                 "pass": n_verified >= 15},
        "verified_employers_min_5": {"value": n_ver_emp, "target_min": 5, "ideal": 15,
                                     "pass": n_ver_emp >= 5},
        "top_employer_share_max_60pct": {"value": share, "top_employer": top_emp, "top_employer_jobs": top_n,
                                         "target_max": 0.60, "ideal_max": 0.30, "pass": share <= 0.60},
        "duplicate_jobs_zero": {"value": duplicates, "pass": duplicates == 0},
        "apply_entry_verification_100pct": {
            "value": round(apply_ok_n / n_verified, 4) if n_verified else 0,
            "verified_jobs": n_verified, "passed": apply_ok_n,
            "pass": n_verified > 0 and apply_ok_n == n_verified,
        },
        "remote_and_rn_evidence_100pct": {
            "value": round(remote_rn_n / n_verified, 4) if n_verified else 0,
            "verified_jobs": n_verified, "passed": remote_rn_n,
            "pass": n_verified > 0 and remote_rn_n == n_verified,
        },
        "official_source_traceable_100pct": {
            "value": round(official_n / n_verified, 4) if n_verified else 0,
            "verified_jobs": n_verified, "passed": official_n,
            "pass": n_verified > 0 and official_n == n_verified and evid_n == n_verified,
        },
        "schema_conformance_100pct": {
            "value": round(schema_n / n_verified, 4) if n_verified else 0,
            "verified_jobs": n_verified, "passed": schema_n,
            "pass": n_verified > 0 and schema_n == n_verified and conform == n_verified,
        },
        "manual_review_minutes_max_120": {
            "value": manual_minutes if manual_minutes is not None else est_minutes,
            "measured_manual_minutes": manual_minutes,
            "automation_minutes": automation_minutes,
            "actual_total_minutes": total_actual_minutes,
            "estimate_minutes": est_minutes,
            "target_max": 120, "ideal_max": 30,
            "pass": (manual_minutes if manual_minutes is not None else est_minutes) <= 120,
        },
        "negative_tests_all_passed": {
            "value": f"{test_out['passed']}/{test_out['total']}",
            "passed": test_out["passed"], "total": test_out["total"],
            "pass": bool(test_out["all_passed"]),
        },
    }
    all_pass = all(v["pass"] for v in hard.values())
    if all_pass:
        verdict = "PASS"
    elif n_verified >= 8:
        verdict = "PARTIAL"
    else:
        verdict = "FAIL"

    summary = {
        "generated_at": utc_iso(time.time()),
        "verification_date_utc": today_utc.isoformat(),
        "qa_round": "RN-SUPPLY-01.1",
        "verdict": verdict,
        "hard_criteria": hard,
        "counts": {
            "employers_investigated": len(employer_rows),
            "verified_jobs": n_verified,
            "verified_employers": n_ver_emp,
            "pending_jobs": n_pending,
            "qa_rejected_jobs": n_qa_rejected,
            "rejected_or_excluded_jobs": len(rejected_rows),
            "total_job_records_considered": len(rejected_rows) + n_verified + n_pending,
            "live_verified_jobs": n_verified,
        },
        "employer_distribution": dict(emp_counts.most_common()),
        "pending_by_reason": dict(pending_codes.most_common()),
        "pending_job_keys": [f"{r['source_site_key']}:{r['source_job_id']}" for r in pending_rows],
        "qa_checks": {
            "all_47_jobs": all_check_counts,
            "verified_jobs": check_counts,
            "checks_total": len(checks_keys),
        },
        "compact_license": {
            "required": compact_counts.get("required", 0),
            "accepted": compact_counts.get("accepted", 0),
            "not_accepted": compact_counts.get("not_accepted", 0),
            "unclear": compact_counts.get("unclear", 0),
            "explicit_required_or_accepted": compact_explicit,
            "explicit_share": round(compact_explicit / n_verified, 4) if n_verified else 0,
            "required_share": round(compact_counts.get("required", 0) / n_verified, 4) if n_verified else 0,
            "jobs_with_license_conflict": len(conflict_rows),
            "explicit_excluding_conflicts": explicit_no_conflict,
            "explicit_excluding_conflicts_share": round(explicit_no_conflict / n_verified, 4) if n_verified else 0,
        },
        "posted_within_days": {
            "as_of_utc_date": today_utc.isoformat(),
            "definition": "UTC calendar day; within N days = 0 <= (as_of_date - posted_date).days < N",
            "posted_known": posted_known,
            "posted_unknown": posted_unknown,
            "posted_future_excluded": posted_future,
            "within_7_days": w7,
            "within_14_days": w14,
            "within_30_days": w30,
            "older_than_30_days": older,
        },
        "role_family": dict(fam),
        "residence_rule": dict(res),
        "work_timezone_stated": tz_stated,
        "work_timezone_not_stated": n_verified - tz_stated,
        "weekend_rule": dict(wk),
        "salary_public": salary_public,
        "salary_public_share": round(salary_public / n_verified, 4) if n_verified else 0,
        "automation": {
            "ats_api_jobs": api_jobs,
            "html_or_embedded_jobs": html_jobs,
            "ats_api_share": round(api_jobs / n_verified, 4) if n_verified else 0,
            "workday_hosted_jobs": workday_jobs,
        },
        "daily_review_estimate_minutes": {
            "total": est_minutes,
            "formula": "workday_hosted_jobs*1.0 + other_jobs*0.4 + verified_jobs*0.3",
            "workday_hosted_jobs": workday_jobs,
            "other_jobs": other_jobs,
        },
        "maintenance_measurement": maintenance,
        "historical_snapshot": {
            "path": "evidence/snapshots/2026-12-17/",
            "note": "2026-12-17 v1 deliverables and live-check preserved unchanged; this summary is the 2026-12-18 QA-01.1 snapshot.",
            "manifest": "evidence/snapshots/2026-12-17/manifest.json",
        },
        "rejected_by_reason": dict(rej_codes.most_common()),
        "qa_artifacts": {
            "pending_jobs_csv": "pending-jobs.csv",
            "qa_report": "QA-01.1.md",
            "test_results": "test-results.json",
            "live_check_evidence": "evidence/qa-01.1/live-check.jsonl",
            "run_meta": "evidence/qa-01.1/run-meta.json",
        },
    }

    # ------------------------------------------------------------------
    # 6. write files
    # ------------------------------------------------------------------
    def write_csv(name, rows, cols):
        p = os.path.join(ROOT, name)
        with open(p, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow(r)
        print("wrote", p, len(rows), "rows")

    v_cols = ["employer_id", "employer_name", "source_job_id", "canonical_url", "apply_url", "title", "role_family",
              "remote_type", "remote_evidence", "license_text", "compact_rule", "specified_licenses", "conflict",
              "rn_license_evidence", "location_label", "residence_rule", "allowed_residence_states", "patient_states",
              "work_timezone", "shift_text", "weekend_rule", "required_experience", "preferred_experience", "specialty",
              "travel", "salary_text", "posted_at", "expires_at", "first_seen_at", "last_verified_at", "status",
              "review_reason", "official_page_http_status", "apply_entry_http_status", "apply_entry_evidence",
              "apply_entry_can_apply", "evidence_checked_at", "evidence_path", "source_site_key",
              "official_page_final_url", "official_identity_match", "official_jobposting_title",
              "apply_entry_final_url", "apply_entry_fallback_http_status", "apply_entry_identity_match",
              "apply_entry_flow_evidence", "compact_license_evidence", "qa_checked_at", "qa_checks_passed",
              "qa_failed_checks", "live_evidence_paths"]
    write_csv("verified-jobs.csv", verified_rows, v_cols)

    p_cols = ["employer_id", "employer_name", "source_job_id", "canonical_url", "apply_url", "title", "role_family",
              "location_label", "posted_at", "status", "pending_reason_codes", "pending_reasons",
              "official_page_http_status", "official_page_final_url", "apply_entry_http_status",
              "apply_entry_final_url", "apply_entry_fallback_http_status", "last_verified_at",
              "evidence_path", "source_site_key", "qa_failed_checks", "live_evidence_paths"]
    write_csv("pending-jobs.csv", pending_rows, p_cols)

    r_cols = ["employer_id", "employer_name", "source_job_id", "title", "canonical_url", "role_family", "location",
              "rejection_stage", "rejection_reason_code", "rejection_reason", "evidence_quote", "source_checked_at"]
    write_csv("rejected-jobs.csv", rejected_rows, r_cols)

    e_cols = ["employer_id", "employer_name", "official_careers_url", "ats_platform", "discovery_channel",
              "official_entry_verified", "investigated_at", "verified_jobs", "verified_job_ids",
              "pending_jobs", "pending_job_ids", "rejected_or_excluded_jobs", "notes"]
    write_csv("employers.csv", employer_rows, e_cols)

    sp = os.path.join(ROOT, "summary.json")
    json.dump(summary, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("wrote", sp)
    print("VERDICT:", verdict)
    print("counts:", summary["counts"])
    print("top employer:", top_emp, top_n, share)
    print("posted:", summary["posted_within_days"])
    print("manual minutes:", manual_minutes, "automation minutes:", automation_minutes)
    if pending_rows:
        print("PENDING:", [(r["source_site_key"], r["source_job_id"], r["pending_reason_codes"]) for r in pending_rows])
    if qa_rejected_rows:
        print("QA REJECTED:", [(r["employer_id"], r["source_job_id"], r["rejection_reason_code"]) for r in qa_rejected_rows])


if __name__ == "__main__":
    main()
