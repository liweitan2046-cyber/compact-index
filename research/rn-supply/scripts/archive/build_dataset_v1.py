#!/usr/bin/env python3
"""Build the RN supply validation deliverables from saved evidence.

Outputs (in research/rn-supply/):
  employers.csv, verified-jobs.csv, rejected-jobs.csv, summary.json

Every quote in curated.py / rejections.py is asserted to appear in the saved
source text before any file is written. No network access is performed.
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import curated  # noqa: E402
import employers_data  # noqa: E402
import rejections  # noqa: E402
import sources  # noqa: E402

EVID = os.path.join(ROOT, "evidence")
TODAY = "2026-12-17"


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
    # fall back to the saved evidence file's modification time (UTC)
    rel = evidence_path(site, jid, rec)
    p = os.path.join(ROOT, rel)
    if site == "direct":
        p = os.path.join(EVID, "parsed", "direct.jsonl")
    return file_mtime(p)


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


def main():
    recs = sources.load_all()
    live = {}
    for r in load_jsonl(os.path.join(EVID, "live-check.jsonl")):
        live[r["job_key"]] = r
    employers_meta = {e["employer_id"]: e for e in employers_data.EMPLOYERS}

    # ------------------------------------------------------------------
    # 1. verified jobs
    # ------------------------------------------------------------------
    quote_errors = []
    verified_rows = []
    for (site, jid), ann in curated.VERIFIED.items():
        rec = recs[(site, jid)]
        text = rec["text"]
        for f in ("remote_quote", "license_quote", "rn_quote", "license_block_quote"):
            q = ann.get(f) or ""
            if q and q not in text:
                quote_errors.append((site, jid, f, q[:60]))
        if not (ann.get("remote_quote") or ann.get("remote_basis")):
            quote_errors.append((site, jid, "remote", "missing"))
        if not ann.get("role_family") or not ann.get("review_reason"):
            quote_errors.append((site, jid, "fields", "missing role_family/review_reason"))
        emp = employer_of(site, jid, rec)
        lv = live.get(f"{site}:{jid}")
        if lv:
            off = lv.get("official") or {}
            ap = lv.get("apply") or {}
            fb = ap.get("fallback") or {}
            off_ok = bool(off.get("ok"))
            ap_ok = bool(ap.get("ok"))
            fb_ok = bool(fb.get("ok"))
            if ap_ok:
                apply_evidence = "apply_url_http_200"
                can_apply = True
                apply_status = ap.get("http_status")
            elif fb_ok:
                apply_evidence = "workday_cxs_jobPostingInfo.canApply"
                can_apply = fb.get("can_apply")
                apply_status = fb.get("http_status")
            else:
                apply_evidence = "not_verified"
                can_apply = False
                apply_status = ap.get("http_status") or fb.get("http_status")
            last_verified = lv.get("checked_at") or ""
            status = "verified" if (off_ok and (ap_ok or fb_ok)) else "pending_recheck"
        else:
            off_ok = False
            off = {}
            apply_evidence = "pending"
            can_apply = False
            apply_status = None
            last_verified = ""
            status = "pending_recheck"
        verified_rows.append({
            "employer_id": emp,
            "employer_name": employers_data.NAME_BY_ID.get(emp, emp),
            "source_job_id": jid,
            "canonical_url": rec["canonical_url"] or "",
            "apply_url": rec["apply_url"] or "",
            "title": rec["title"] or "",
            "role_family": ann.get("role_family", ""),
            "remote_type": "fully_remote",
            "remote_evidence": ann.get("remote_quote") or ann.get("remote_basis") or "",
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
            "last_verified_at": last_verified,
            "status": status,
            "review_reason": ann.get("review_reason", ""),
            "official_page_http_status": off.get("http_status") if lv else "",
            "apply_entry_http_status": apply_status if lv else "",
            "apply_entry_evidence": apply_evidence,
            "apply_entry_can_apply": can_apply if lv else "",
            "evidence_checked_at": lv.get("checked_at") if lv else "",
            "evidence_path": evidence_path(site, jid, rec),
            "source_site_key": site,
        })
    if quote_errors:
        print("QUOTE ERRORS:")
        for e in quote_errors:
            print("  ", e)
        raise SystemExit(1)

    # ------------------------------------------------------------------
    # 2. rejected jobs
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

    # manual rejections (outside keyword screen)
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

    # CVS closed postings (no JobPosting JSON-LD; page text confirms filled)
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

    # Bayada: every keyword match is a location-based home-care role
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

    # ------------------------------------------------------------------
    # 3. employers
    # ------------------------------------------------------------------
    v_by_emp = defaultdict(list)
    for r in verified_rows:
        v_by_emp[r["employer_id"]].append(r)
    rej_by_emp = Counter(r["employer_id"] for r in rejected_rows)
    employer_rows = []
    for e in employers_data.EMPLOYERS:
        eid = e["employer_id"]
        vj = v_by_emp.get(eid, [])
        employer_rows.append({
            "employer_id": eid,
            "employer_name": e["employer_name"],
            "official_careers_url": e["official_careers_url"],
            "ats_platform": e["ats_platform"],
            "discovery_channel": e["discovery_channel"],
            "official_entry_verified": e.get("official_entry_verified", "yes"),
            "investigated_at": TODAY,
            "verified_jobs": len(vj),
            "verified_job_ids": "; ".join(r["source_job_id"] for r in vj),
            "rejected_or_excluded_jobs": rej_by_emp.get(eid, 0),
            "notes": e["notes"],
        })

    # ------------------------------------------------------------------
    # 4. summary
    # ------------------------------------------------------------------
    n_verified = len(verified_rows)
    n_ver_emp = len(v_by_emp)
    emp_counts = Counter(r["employer_id"] for r in verified_rows)
    top_emp, top_n = emp_counts.most_common(1)[0]
    share = round(top_n / n_verified, 4) if n_verified else 0
    dup_keys = Counter((r["employer_id"], r["source_job_id"]) for r in verified_rows)
    duplicates = sum(1 for k, c in dup_keys.items() if c > 1)

    req_fields = ["employer_id", "employer_name", "source_job_id", "canonical_url", "apply_url", "title", "role_family",
                  "remote_type", "remote_evidence", "license_text", "compact_rule", "specified_licenses", "location_label",
                  "residence_rule", "work_timezone", "weekend_rule", "required_experience", "specialty", "travel",
                  "posted_at", "first_seen_at", "last_verified_at", "status", "review_reason", "evidence_path"]
    conform = sum(1 for r in verified_rows if all(str(r.get(f, "")).strip() for f in req_fields))
    live_ok = sum(1 for r in verified_rows if r["status"] == "verified")

    # compact stats
    compact_counts = Counter(r["compact_rule"] for r in verified_rows)
    compact_explicit = compact_counts.get("required", 0) + compact_counts.get("accepted", 0)
    conflict_rows = [r for r in verified_rows if str(r.get("conflict", "")).strip()]
    explicit_no_conflict = sum(1 for r in verified_rows
                               if r["compact_rule"] in ("required", "accepted") and not str(r.get("conflict", "")).strip())

    # posted windows
    def days_ago(posted):
        if not posted or len(posted) < 10:
            return None
        try:
            t = time.mktime(time.strptime(posted[:10], "%Y-%m-%d"))
        except Exception:
            return None
        now = time.mktime(time.strptime(TODAY, "%Y-%m-%d"))
        return int(round((now - t) / 86400))
    posted_known = 0
    w7 = w14 = w30 = 0
    for r in verified_rows:
        d = days_ago(r["posted_at"])
        if d is None:
            continue
        posted_known += 1
        if d <= 7:
            w7 += 1
        if d <= 14:
            w14 += 1
        if d <= 30:
            w30 += 1

    fam = Counter(r["role_family"] for r in verified_rows)
    res = Counter(r["residence_rule"] for r in verified_rows)
    tz_stated = sum(1 for r in verified_rows if r["work_timezone"] and r["work_timezone"].lower() != "not stated")
    wk = Counter(r["weekend_rule"] for r in verified_rows)
    salary_public = sum(1 for r in verified_rows if r["salary_text"].strip())
    ats_api_sites = {"workday", "centene", "cvs", "magellan", "lever", "greenhouse-oscar", "greenhouse-pointc"}
    api_jobs = sum(1 for r in verified_rows if r["source_site_key"] in ats_api_sites)
    html_jobs = n_verified - api_jobs

    # review time estimate (documented formula)
    #   Workday-hosted checks: 1.0 min/job (rate-limited, fallback CXS)
    #   Other ATS / HTML checks: 0.4 min/job
    #   Manual spot review: 0.3 min/job
    workday_jobs = sum(1 for r in verified_rows if r["source_site_key"] in {"workday", "centene", "cvs", "magellan"})
    other_jobs = n_verified - workday_jobs
    est_minutes = round(workday_jobs * 1.0 + other_jobs * 0.4 + n_verified * 0.3, 1)

    rej_codes = Counter(r["rejection_reason_code"] for r in rejected_rows)

    hard = {
        "employers_investigated_min_20": {"value": len(employer_rows), "target_min": 20, "pass": len(employer_rows) >= 20},
        "verified_jobs_min_15": {"value": n_verified, "target_min": 15, "ideal": 50, "pass": n_verified >= 15},
        "verified_employers_min_5": {"value": n_ver_emp, "target_min": 5, "ideal": 15, "pass": n_ver_emp >= 5},
        "top_employer_share_max_60pct": {"value": share, "top_employer": top_emp, "top_employer_jobs": top_n,
                                         "target_max": 0.60, "ideal_max": 0.30, "pass": share <= 0.60},
        "remote_explicit_and_rn_accepted_100pct": {
            "value": round(sum(1 for r in verified_rows if r["remote_type"] == "fully_remote" and r["remote_evidence"] and r["license_text"]) / n_verified, 4) if n_verified else 0,
            "pass": n_verified > 0 and all(r["remote_type"] == "fully_remote" and r["remote_evidence"] and r["license_text"] for r in verified_rows)},
        "official_source_traceable_100pct": {
            "value": round(sum(1 for r in verified_rows if r["canonical_url"] and r["evidence_path"]) / n_verified, 4) if n_verified else 0,
            "pass": n_verified > 0 and all(r["canonical_url"] and r["evidence_path"] for r in verified_rows)},
        "apply_entry_valid_100pct": {"value": round(live_ok / n_verified, 4) if n_verified else 0,
                                     "verified_live": live_ok, "pass": live_ok == n_verified and n_verified > 0},
        "duplicate_jobs_zero": {"value": duplicates, "pass": duplicates == 0},
        "schema_conformance_100pct": {"value": round(conform / n_verified, 4) if n_verified else 0,
                                      "pass": conform == n_verified and n_verified > 0},
        "daily_review_minutes_max_120": {"value": est_minutes, "target_max": 120, "ideal_max": 30, "pass": est_minutes <= 120},
    }
    all_pass = all(v["pass"] for v in hard.values())
    if all_pass:
        verdict = "PASS"
    elif n_verified >= 8 and all(v["pass"] for k, v in hard.items() if k != "verified_jobs_min_15"):
        verdict = "PARTIAL"
    elif n_verified >= 8:
        verdict = "PARTIAL"
    else:
        verdict = "FAIL"

    summary = {
        "generated_at": utc_iso(time.time()),
        "verification_date_utc": TODAY,
        "verdict": verdict,
        "hard_criteria": hard,
        "counts": {
            "employers_investigated": len(employer_rows),
            "verified_jobs": n_verified,
            "verified_employers": n_ver_emp,
            "rejected_or_excluded_jobs": len(rejected_rows),
            "total_job_records_considered": len(rejected_rows) + n_verified,
            "live_verified_jobs": live_ok,
        },
        "employer_distribution": dict(emp_counts.most_common()),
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
            "posted_known": posted_known,
            "posted_unknown": n_verified - posted_known,
            "within_7_days": w7,
            "within_14_days": w14,
            "within_30_days": w30,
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
        "rejected_by_reason": dict(rej_codes.most_common()),
    }

    # ------------------------------------------------------------------
    # 5. write files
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
              "apply_entry_can_apply", "evidence_checked_at", "evidence_path"]
    write_csv("verified-jobs.csv", verified_rows, v_cols)

    r_cols = ["employer_id", "employer_name", "source_job_id", "title", "canonical_url", "role_family", "location",
              "rejection_stage", "rejection_reason_code", "rejection_reason", "evidence_quote", "source_checked_at"]
    write_csv("rejected-jobs.csv", rejected_rows, r_cols)

    e_cols = ["employer_id", "employer_name", "official_careers_url", "ats_platform", "discovery_channel",
              "official_entry_verified", "investigated_at", "verified_jobs", "verified_job_ids",
              "rejected_or_excluded_jobs", "notes"]
    write_csv("employers.csv", employer_rows, e_cols)

    sp = os.path.join(ROOT, "summary.json")
    json.dump(summary, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("wrote", sp)
    print("VERDICT:", verdict)
    print("counts:", summary["counts"])
    print("top employer:", top_emp, top_n, share)
    print("compact:", summary["compact_license"])
    print("posted:", summary["posted_within_days"])
    print("est minutes:", est_minutes)
    print("live_ok:", live_ok, "of", n_verified)
    pending = [r["employer_id"] + ":" + r["source_job_id"] for r in verified_rows if r["status"] != "verified"]
    if pending:
        print("PENDING:", pending)


if __name__ == "__main__":
    main()
