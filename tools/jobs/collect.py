# -*- coding: utf-8 -*-
"""Incremental collection and live re-verification (M5.1 sections 6-7).

Usage (from repo root):
  python -m tools.jobs.collect --mode reverify
  python -m tools.jobs.collect --mode discover
  python -m tools.jobs.collect --mode all
  python -m tools.jobs.collect --mode reverify --only centene:1676761,uhg:104401357520
  python -m tools.jobs.collect --mode reverify --now 2026-12-18T02:00:00Z --no-sleep
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time

from . import config, http_client, models, sources as src_mod, store as store_mod, verify

ROLE_PATTERNS = [
    ("utilization_review", r"utilization review|utilization management|clinical review|review nurse|prior authorization|concurrent review|medical review"),
    ("telephone_triage", r"triage|telephonic triage|nurse line"),
    ("case_management", r"case manager|care manager|care management|nurse case|discharge|transitions of care|care coordinator"),
]
SCOPE_RN_RE = re.compile(r"\b(rn|registered nurse|nurse)\b", re.I)
SCOPE_REMOTE_RE = re.compile(r"remote|virtual|work from home|work at home|telecommut|telehealth", re.I)
# Discovery pre-filter: advanced-practice / practical / allied titles are outside the RN scope.
TITLE_EXCLUDE_RE = re.compile(
    r"nurse practitioner|licensed practical nurse|licensed practice nurse|practical nurse|\blpn\b|"
    r"physician assistant|\bpa-c\b|nurse anesthet|midwife|nurse aide|nurse assistant|medical assistant|"
    r"pharmacist|therapist|social worker", re.I)
ROLE_TITLE_RE = re.compile(r"utilization|review|case manager|case mgr|care manager|care mgr|triage", re.I)
REMOTE_HINT_RE = re.compile(r"remote|virtual|work from home|work at home|telecommut|telehealth", re.I)


def discovery_in_scope(title, location=""):
    """Coarse title/location pre-filter for newly discovered postings (recall-oriented, still pending)."""
    t = title or ""
    if TITLE_EXCLUDE_RE.search(t):
        return False
    if not (SCOPE_RN_RE.search(t) or ROLE_TITLE_RE.search(t)):
        return False
    hint = f"{t} {location or ''}"
    return bool(REMOTE_HINT_RE.search(hint) or ROLE_TITLE_RE.search(t))


def infer_role_family(title):
    t = (title or "").lower()
    for fam, pat in ROLE_PATTERNS:
        if re.search(pat, t):
            return fam
    return "case_management"


def sha256_text(text):
    return hashlib.sha256(models.norm_text(text).encode("utf-8")).hexdigest()


def make_run_dir(run_id):
    d = os.path.join(config.M51_EVIDENCE, run_id)
    for sub in ("official", "apply", "workday-cxs", "discovery"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    return d


def load_list_cache(run_dir, emp, fetch, stats):
    """Fetch the official list for board/Workday sources once per run."""
    mode = fetch.get("mode")
    cache = {"kind": None, "status": None, "json": None, "evidence_file": "", "fetched_at": http_client.now_iso()}
    if mode == "greenhouse":
        slug = fetch.get("greenhouse_slug")
        r = src_mod.fetch_greenhouse(slug, stats)
        path = src_mod.save_evidence(run_dir, "discovery", f"{emp}-greenhouse", "json", r.get("body") or "")
        cache.update({"kind": "greenhouse", "status": r.get("http_status"), "json": r.get("json"),
                      "evidence_file": path, "fetched_at": r.get("fetched_at"), "url": r.get("final_url")})
    elif mode == "lever":
        slug = fetch.get("lever_slug")
        r = src_mod.fetch_lever(slug, stats)
        path = src_mod.save_evidence(run_dir, "discovery", f"{emp}-lever", "json", r.get("body") or "")
        cache.update({"kind": "lever", "status": r.get("http_status"), "json": r.get("json"),
                      "evidence_file": path, "fetched_at": r.get("fetched_at"), "url": r.get("final_url")})
    elif mode == "ashby":
        slug = fetch.get("ashby_slug")
        r = src_mod.fetch_ashby(slug, stats)
        path = src_mod.save_evidence(run_dir, "discovery", f"{emp}-ashby", "json", r.get("body") or "")
        cache.update({"kind": "ashby", "status": r.get("http_status"), "json": r.get("json"),
                      "evidence_file": path, "fetched_at": r.get("fetched_at"), "url": r.get("final_url")})
    elif mode in ("workday_phenom", "workday_native"):
        wd = fetch.get("workday") or {}
        gap = float(os.environ.get("WORKDAY_GAP", "4"))
        max_pages = int(os.environ.get("WORKDAY_DISCOVERY_PAGES", "2"))
        terms = [t for t in os.environ.get("WORKDAY_DISCOVERY_TERMS", "nurse,RN").split(",") if t.strip()]
        merged, seen, pages_info, ev_files = [], set(), [], []
        first_path, first_url, first_at = "", "", ""
        last_status, last_error, last_url = None, None, None
        any_ok = False
        for term in terms:
            for page in range(max_pages):
                r = src_mod.fetch_workday_list(wd["host"], wd["tenant"], wd["site"], stats,
                                               limit=20, offset=page * 20, search_text=term)
                tag = f"{emp}-workday-list-{re.sub(r'[^A-Za-z0-9]+', '_', term).strip('_').lower()}-p{page + 1}"
                path = src_mod.save_evidence(run_dir, "discovery", tag, "json", r.get("body") or "")
                ev_files.append(path)
                if not first_path:
                    first_path, first_url, first_at = path, r.get("final_url"), r.get("fetched_at")
                last_status, last_error, last_url = r.get("http_status"), r.get("error"), r.get("final_url")
                if r.get("http_status") != 200 or r.get("json") is None:
                    pages_info.append({"term": term, "page": page + 1, "status": r.get("http_status")})
                    break
                any_ok = True
                payload = r.get("json") or {}
                postings = payload.get("jobPostings") or []
                total = payload.get("total")
                for job in postings:
                    ident = job.get("externalPath") or (job.get("bulletFields") or [""])[0]
                    if ident and ident not in seen:
                        seen.add(ident)
                        merged.append(job)
                pages_info.append({"term": term, "page": page + 1, "status": 200,
                                   "returned": len(postings), "total": total})
                if len(postings) < 20 or (total is not None and (page + 1) * 20 >= total):
                    break
                if gap:
                    time.sleep(gap)
            if gap:
                time.sleep(gap)
        cache.update({"kind": "workday", "status": 200 if any_ok else last_status,
                      "json": {"jobPostings": merged, "pages": pages_info} if any_ok else None,
                      "evidence_file": first_path, "evidence_files": ev_files,
                      "fetched_at": first_at, "url": first_url, "error": None if any_ok else last_error})
        if gap:
            time.sleep(gap)
    return cache


def board_job_to_fields(emp, fetch, job):
    """Normalize one job from a board list into (jid, title, canonical, apply, location, posted)."""
    mode = fetch.get("mode")
    if mode == "greenhouse":
        jid = str(job.get("id"))
        canon = job.get("absolute_url") or job.get("url") or ""
        if emp == "oscar":
            canon = f"https://oscarhealth.com/careers/jobs?gh_jid={jid}"
            apply = f"https://job-boards.greenhouse.io/embed/job_app?for=oscar&token={jid}"
        else:
            apply = canon
        loc_raw = job.get("location")
        if isinstance(loc_raw, dict):
            loc_raw = loc_raw.get("name") or ""
        return jid, job.get("title") or "", canon, apply, loc_raw or "", (job.get("updated_at") or "")[:10]
    if mode == "lever":
        jid = str(job.get("id"))
        canon = job.get("hostedUrl") or ""
        apply = job.get("applyUrl") or (canon + "/apply" if canon else "")
        return jid, job.get("text") or "", canon, apply, (job.get("categories") or {}).get("location") or "", ""
    if mode == "ashby":
        jid = str(job.get("id") or job.get("jobUrl") or "")
        canon = job.get("jobUrl") or job.get("applyUrl") or ""
        apply = job.get("applyUrl") or canon
        return jid, job.get("title") or "", canon, apply, job.get("location") or "", (job.get("publishedAt") or "")[:10]
    if mode in ("workday_phenom", "workday_native"):
        wd = fetch.get("workday") or {}
        ext = job.get("externalPath") or ""
        jid = str(job.get("bulletFields", [""])[0] if job.get("bulletFields") else "")
        m = re.search(r"_([A-Za-z0-9]+)$", ext.rstrip("/"))
        if m:
            jid = m.group(1)
        canon = f"https://{wd['host']}/{wd['site']}{ext}" if ext else ""
        apply = (canon + "/apply") if canon else ""
        return jid, job.get("title") or "", canon, apply, job.get("locationsText") or "", ""
    return "", "", "", "", "", ""


def discover(store, sources_map, run_dir, stats, now_s, log):
    counts = {"sources": 0, "fetched": 0, "new": 0, "new_pending": 0, "new_rejected": 0,
              "existing": 0, "errors": 0}
    per_source = {}
    for emp, src in sorted(sources_map.items()):
        if src.get("status") != "active":
            continue
        fetch = src.get("fetch") or {}
        mode = fetch.get("mode")
        if mode in ("manual_only", "direct_official", "official_taleo", "official_icims"):
            per_source[emp] = {"discovery": "manual_only", "new": 0, "existing": 0}
            continue
        counts["sources"] += 1
        try:
            cache = load_list_cache(run_dir, emp, fetch, stats)
        except Exception as e:  # noqa: BLE001 - one source failure must not stop the run
            counts["errors"] += 1
            per_source[emp] = {"discovery": "error", "exception": f"{type(e).__name__}"}
            src["last_failure_at"] = now_s
            src["consecutive_failures"] = int(src.get("consecutive_failures") or 0) + 1
            src["last_error"] = f"exception:{type(e).__name__}"
            log.append(f"DISCOVER {emp}: error {type(e).__name__}")
            continue
        if cache.get("status") != 200 or cache.get("json") is None:
            counts["errors"] += 1
            per_source[emp] = {"discovery": "error", "status": cache.get("status")}
            src["last_failure_at"] = now_s
            src["consecutive_failures"] = int(src.get("consecutive_failures") or 0) + 1
            src["last_error"] = f"list_http_{cache.get('status')}"
            continue
        jobs = []
        if cache["kind"] == "greenhouse":
            jobs = cache["json"].get("jobs") or []
        elif cache["kind"] == "lever":
            jobs = cache["json"] if isinstance(cache["json"], list) else (cache["json"].get("postings") or [])
        elif cache["kind"] == "ashby":
            jobs = cache["json"].get("jobs") or []
        elif cache["kind"] == "workday":
            jobs = (cache["json"].get("jobPostings") or [])
        new_n = exist_n = 0
        for job in jobs:
            jid, title, canon, apply, loc, posted = board_job_to_fields(emp, fetch, job)
            if not jid:
                continue
            key = models.job_key(emp, jid)
            if key in store["records"]:
                store["records"][key]["last_seen_at"] = now_s
                exist_n += 1
                continue
            rec = models.new_record(
                employer_id=emp, employer_name=src.get("employer_name") or emp, source_job_id=jid,
                title=title, canonical_url=canon, apply_url=apply,
                role_family=infer_role_family(title), source_site_key=rec_emp_to_site(emp, src),
                now_iso=now_s, posted_at=posted, location_label=loc, raw_location=loc)
            rec["allowed_hosts"] = src_mod.allowed_hosts_for_source(src, jid)
            rec["evidence_path"] = cache["evidence_file"]
            rec["content_hash"] = sha256_text(json.dumps(job, ensure_ascii=False, sort_keys=True))
            rec["verification_method"] = "discovery_list"
            text_hint = f"{title} {loc}"
            in_scope = discovery_in_scope(title, loc)
            if in_scope:
                rec["status"] = "pending"
                rec["pending_reason_codes"] = ["new_discovery_requires_manual_annotation"]
                rec["review_reason"] = "Newly discovered by scheduled source scan; awaiting evidence annotation and verification."
                counts["new_pending"] += 1
            else:
                rec["status"] = "rejected"
                rec["verification_errors"] = ["discovery_title_not_in_scope"]
                rec["review_reason"] = "Discovered posting title is outside the RN remote scope."
                counts["new_rejected"] += 1
            rec["change_history"].append({"at": now_s, "type": "discovered", "from": None, "to": rec["status"],
                                          "reason": f"Source list scan ({cache['kind']})"})
            store["records"][key] = rec
            os.makedirs(config.CANDIDATES_DIR, exist_ok=True)
            with open(os.path.join(config.CANDIDATES_DIR, re.sub(r"[^A-Za-z0-9._-]+", "__", key) + ".json"),
                      "w", encoding="utf-8") as fh:
                json.dump({"job_key": key, "source": cache["kind"], "raw": job,
                           "evidence_file": cache["evidence_file"]}, fh, ensure_ascii=False, indent=1)
            new_n += 1
        counts["fetched"] += len(jobs)
        counts["new"] += new_n
        counts["existing"] += exist_n
        src["last_success_at"] = now_s
        src["consecutive_failures"] = 0
        src["last_error"] = None
        per_source[emp] = {"discovery": cache["kind"], "listed": len(jobs), "new": new_n,
                           "existing": exist_n, "status": cache["status"]}
        log.append(f"DISCOVER {emp}: listed={len(jobs)} new={new_n} existing={exist_n}")
    return counts, per_source


def rec_emp_to_site(emp, src):
    fetch = src.get("fetch") or {}
    mode = fetch.get("mode")
    if mode in ("workday_phenom", "workday_native"):
        return "workday" if mode == "workday_native" else emp
    if mode == "greenhouse":
        return f"greenhouse-{fetch.get('greenhouse_slug')}"
    if mode == "lever":
        return "lever"
    if mode == "official_taleo":
        return "uhg"
    if mode == "official_icims":
        return emp
    return emp


def fetch_job_evidence(rec, src, run_dir, stats, now_s, sleep_ok=True):
    """Fetch fresh official/apply/fallback evidence for one record."""
    emp = rec["employer_id"]
    jid = str(rec["source_job_id"])
    site = rec.get("source_site_key") or emp
    fetch = src.get("fetch") or {}
    mode = fetch.get("mode")
    key = f"{emp}__{jid}"
    gap = float(os.environ.get("WORKDAY_GAP", "4")) if sleep_ok else 0.0
    out = {"official": {}, "apply": {}, "fallback": {}, "probes": {}, "resolved_apply_url": "",
           "paths": [], "current_text": "", "structured": {}, "errors": []}

    def add_path(p):
        if p:
            out["paths"].append(p)

    if mode == "workday_phenom":
        # official career page
        off = src_mod.fetch_page(rec.get("canonical_url"), stats, retries=2, delays=(4, 8))
        off_path = src_mod.save_evidence(run_dir, "official", key, "html", off.get("body") or "")
        add_path(off_path)
        out["official"] = {"kind": "official_page", "url": rec.get("canonical_url"),
                           "final_url": off.get("final_url"), "http_status": off.get("http_status"),
                           "error": off.get("error"), "body_bytes": off.get("body_bytes"),
                           "fetched_at": off.get("fetched_at"), "body": off.get("body") or "",
                           "evidence_file": off_path}
        if off.get("http_status") in (404, 410):
            # Official page is conclusively gone: verify.evaluate_bundle() maps
            # this to explicit_closed=True -> status "closed". Skip the apply
            # page and CXS fallback (no gap sleep, no extra requests, no 403s).
            out["errors"].append("skipped_apply_and_fallback_on_official_gone")
        else:
            # apply page (original status preserved, single request)
            if gap and sleep_ok:
                time.sleep(gap)
            ap = http_client.fetch_once(rec.get("apply_url"), accept="html", timeout=30)
            stats.record(ap)
            ap_path = src_mod.save_evidence(run_dir, "apply", key, "html", ap.get("body") or "")
            add_path(ap_path)
            out["apply"] = {"kind": "workday_apply_page", "url": rec.get("apply_url"),
                            "final_url": ap.get("final_url"), "http_status": ap.get("http_status"),
                            "error": ap.get("error"), "body_bytes": ap.get("body_bytes"),
                            "fetched_at": ap.get("fetched_at"), "body": ap.get("body") or "",
                            "evidence_file": ap_path}
            # CXS fallback
            if gap and sleep_ok:
                time.sleep(gap)
            wd = fetch.get("workday") or {}
            api, tenant, wsite, ext = src_mod.workday_cxs_url(rec.get("apply_url") or rec.get("canonical_url")) or (None, None, None, None)
            if api:
                cxs = src_mod.fetch_cxs_detail(wd["host"], wd["tenant"], wd["site"], ext, stats)
                fb_path = src_mod.save_evidence(run_dir, "workday-cxs", key, "json", cxs.get("body") or "")
                add_path(fb_path)
                out["fallback"] = {"kind": "workday_cxs_job_detail", "url": api,
                                   "final_url": cxs.get("final_url"), "http_status": cxs.get("http_status"),
                                   "error": cxs.get("error"), "body_bytes": cxs.get("body_bytes"),
                                   "fetched_at": cxs.get("fetched_at"), "attempts": cxs.get("attempts"),
                                   "body": cxs.get("body") or "", "evidence_file": fb_path}
            else:
                out["errors"].append("workday_cxs_url_unavailable")
    elif mode == "workday_native":
        wd = fetch.get("workday") or {}
        api, tenant, wsite, ext = src_mod.workday_cxs_url(rec.get("canonical_url") or rec.get("apply_url")) or (None, None, None, None)
        if api:
            cxs = src_mod.fetch_cxs_detail(wd["host"], wd["tenant"], wd["site"], ext, stats)
            off_path = src_mod.save_evidence(run_dir, "official", key, "json", cxs.get("body") or "")
            add_path(off_path)
            out["official"] = {"kind": "workday_cxs_record", "url": api,
                               "final_url": cxs.get("final_url"), "http_status": cxs.get("http_status"),
                               "error": cxs.get("error"), "body_bytes": cxs.get("body_bytes"),
                               "fetched_at": cxs.get("fetched_at"), "attempts": cxs.get("attempts"),
                               "body": cxs.get("body") or "", "evidence_file": off_path}
            out["fallback"] = {"kind": "workday_cxs_job_detail", "url": api,
                               "final_url": cxs.get("final_url"), "http_status": cxs.get("http_status"),
                               "error": cxs.get("error"), "body_bytes": cxs.get("body_bytes"),
                               "fetched_at": cxs.get("fetched_at"), "body": cxs.get("body") or "",
                               "evidence_file": off_path}
            out["paths"] = [off_path]  # same evidence file once
        if gap and sleep_ok:
            time.sleep(gap)
        ap = http_client.fetch_once(rec.get("apply_url"), accept="html", timeout=30)
        stats.record(ap)
        ap_path = src_mod.save_evidence(run_dir, "apply", key, "html", ap.get("body") or "")
        add_path(ap_path)
        out["apply"] = {"kind": "workday_apply_page", "url": rec.get("apply_url"),
                        "final_url": ap.get("final_url"), "http_status": ap.get("http_status"),
                        "error": ap.get("error"), "body_bytes": ap.get("body_bytes"),
                        "fetched_at": ap.get("fetched_at"), "body": ap.get("body") or "",
                        "evidence_file": ap_path}
    elif mode == "official_taleo":
        off = src_mod.fetch_page(rec.get("canonical_url"), stats, retries=2, delays=(4, 8))
        off_path = src_mod.save_evidence(run_dir, "official", key, "html", off.get("body") or "")
        add_path(off_path)
        out["official"] = {"kind": "official_page", "url": rec.get("canonical_url"),
                           "final_url": off.get("final_url"), "http_status": off.get("http_status"),
                           "error": off.get("error"), "body_bytes": off.get("body_bytes"),
                           "fetched_at": off.get("fetched_at"), "body": off.get("body") or "",
                           "evidence_file": off_path}
        meta_apply = src_mod.extract_uhg_apply(off.get("body") or "")
        if meta_apply:
            out["resolved_apply_url"] = meta_apply
        target = meta_apply or rec.get("apply_url")
        m = re.search(r"job=(\d+)", target or "")
        if m:
            jd_url = f"https://uhg.taleo.net/careersection/10000/jobdetail.ftl?job={m.group(1)}"
            jd = src_mod.fetch_page(jd_url, stats, retries=1, delays=(4,))
            jd_path = src_mod.save_evidence(run_dir, "apply", key + "-jobdetail", "html", jd.get("body") or "")
            add_path(jd_path)
            out["probes"]["uhg_jobdetail"] = {"url": jd_url, "http_status": jd.get("http_status"),
                                              "final_url": jd.get("final_url"), "error": jd.get("error"),
                                              "fetched_at": jd.get("fetched_at"), "body": jd.get("body") or "",
                                              "evidence_file": jd_path}
        ap = src_mod.fetch_page(target, stats, retries=2, delays=(4, 8))
        ap_path = src_mod.save_evidence(run_dir, "apply", key, "html", ap.get("body") or "")
        add_path(ap_path)
        out["apply"] = {"kind": "apply_entry", "url": target, "final_url": ap.get("final_url"),
                        "http_status": ap.get("http_status"), "error": ap.get("error"),
                        "body_bytes": ap.get("body_bytes"), "fetched_at": ap.get("fetched_at"),
                        "body": ap.get("body") or "", "evidence_file": ap_path}
    elif mode == "official_icims":
        off = src_mod.fetch_page(rec.get("canonical_url"), stats, retries=1, delays=(3,))
        off_path = src_mod.save_evidence(run_dir, "official", key, "html", off.get("body") or "")
        add_path(off_path)
        out["official"] = {"kind": "official_page", "url": rec.get("canonical_url"),
                           "final_url": off.get("final_url"), "http_status": off.get("http_status"),
                           "error": off.get("error"), "body_bytes": off.get("body_bytes"),
                           "fetched_at": off.get("fetched_at"), "body": off.get("body") or "",
                           "evidence_file": off_path}
        ap = src_mod.fetch_page(rec.get("apply_url"), stats, retries=1, delays=(3,))
        ap_path = src_mod.save_evidence(run_dir, "apply", key, "html", ap.get("body") or "")
        add_path(ap_path)
        out["apply"] = {"kind": "apply_entry", "url": rec.get("apply_url"),
                        "final_url": ap.get("final_url"), "http_status": ap.get("http_status"),
                        "error": ap.get("error"), "body_bytes": ap.get("body_bytes"),
                        "fetched_at": ap.get("fetched_at"), "body": ap.get("body") or "",
                        "evidence_file": ap_path}
    elif mode in ("greenhouse", "lever"):
        cache = load_list_cache(run_dir, emp, fetch, stats)
        job_obj = None
        if cache.get("json") is not None:
            if cache["kind"] == "greenhouse":
                for j in cache["json"].get("jobs") or []:
                    if str(j.get("id")) == jid:
                        job_obj = j
                        break
            elif cache["kind"] == "lever":
                lst = cache["json"] if isinstance(cache["json"], list) else (cache["json"].get("postings") or [])
                for j in lst:
                    if str(j.get("id")) == jid:
                        job_obj = j
                        break
        if job_obj is None:
            out["official"] = {"kind": "ats_api", "url": cache.get("url"), "final_url": cache.get("url"),
                               "http_status": cache.get("status") if cache.get("status") != 200 else 404,
                               "error": None, "body_bytes": 0, "fetched_at": cache.get("fetched_at"),
                               "body": "{}", "evidence_file": cache.get("evidence_file") or ""}
            add_path(cache.get("evidence_file") or "")
        else:
            body = json.dumps(job_obj, ensure_ascii=False)
            out["official"] = {"kind": "ats_api", "url": cache.get("url"), "final_url": cache.get("url"),
                               "http_status": cache.get("status"), "error": None,
                               "body_bytes": len(body), "fetched_at": cache.get("fetched_at"),
                               "body": body, "evidence_file": cache.get("evidence_file") or ""}
            add_path(cache.get("evidence_file") or "")
        target = rec.get("apply_url")
        if mode == "greenhouse" and emp == "oscar":
            target = f"https://job-boards.greenhouse.io/embed/job_app?for=oscar&token={jid}"
        out["resolved_apply_url"] = target
        ap = src_mod.fetch_page(target, stats, retries=2, delays=(4, 8))
        ap_path = src_mod.save_evidence(run_dir, "apply", key, "html", ap.get("body") or "")
        add_path(ap_path)
        out["apply"] = {"kind": "apply_entry", "url": target, "final_url": ap.get("final_url"),
                        "http_status": ap.get("http_status"), "error": ap.get("error"),
                        "body_bytes": ap.get("body_bytes"), "fetched_at": ap.get("fetched_at"),
                        "body": ap.get("body") or "", "evidence_file": ap_path}
    elif mode == "direct_official":
        off = src_mod.fetch_page(rec.get("canonical_url"), stats, retries=2, delays=(4, 8))
        off_path = src_mod.save_evidence(run_dir, "official", key, "html", off.get("body") or "")
        add_path(off_path)
        out["official"] = {"kind": "official_page", "url": rec.get("canonical_url"),
                           "final_url": off.get("final_url"), "http_status": off.get("http_status"),
                           "error": off.get("error"), "body_bytes": off.get("body_bytes"),
                           "fetched_at": off.get("fetched_at"), "body": off.get("body") or "",
                           "evidence_file": off_path}
        if jid.startswith("nyl-"):
            raw_id = jid.split("-", 1)[1]
            api_url = f"https://careers.newyorklife.com/api/apply/v2/jobs/{raw_id}?domain=newyorklife.com"
            api_res = http_client.fetch_retry(api_url, accept="json", retries=1, delays=(4,))
            stats.record(api_res)
            api_path = src_mod.save_evidence(run_dir, "apply", key + "-api", "json", api_res.get("body") or "")
            add_path(api_path)
            out["probes"]["nyl_api"] = {"url": api_url, "http_status": api_res.get("http_status"),
                                        "final_url": api_res.get("final_url"), "error": api_res.get("error"),
                                        "fetched_at": api_res.get("fetched_at"), "body": api_res.get("body") or "",
                                        "evidence_file": api_path}
        ap = src_mod.fetch_page(rec.get("apply_url"), stats, retries=2, delays=(4, 8))
        ap_path = src_mod.save_evidence(run_dir, "apply", key, "html", ap.get("body") or "")
        add_path(ap_path)
        out["apply"] = {"kind": "apply_entry", "url": rec.get("apply_url"),
                        "final_url": ap.get("final_url"), "http_status": ap.get("http_status"),
                        "error": ap.get("error"), "body_bytes": ap.get("body_bytes"),
                        "fetched_at": ap.get("fetched_at"), "body": ap.get("body") or "",
                        "evidence_file": ap_path}
    else:
        out["errors"].append(f"unsupported_fetch_mode:{mode}")
        return out

    # derive current text + structured fields from the fresh official evidence
    site_eval = rec.get("source_site_key") or emp
    if site_eval in ("workday", "centene", "cvs", "magellan") and out["official"].get("kind") == "workday_cxs_record":
        out["current_text"] = verify.text_from_official(out["official"], site_eval)
    elif out["official"].get("kind") == "ats_api":
        try:
            job_obj = json.loads(out["official"].get("body") or "{}")
            out["current_text"] = verify.text_from_ats_job(site_eval, job_obj)
        except Exception:
            out["current_text"] = ""
    else:
        out["current_text"] = verify.html_to_text(out["official"].get("body") or "")
    out["structured"] = verify.structured_from_official(out["official"], site_eval)
    return out


def record_source_outcome(src, http_status, now_s):
    """Update per-source health after one official/apply fetch.

    404/410 on an individual posting mean the posting is closed, not that the
    source is unhealthy; treating three closed postings as a degraded source
    would mark the whole published payload "degraded" and hide every valid job.
    Only transport/5xx/403-type failures count toward consecutive_failures.
    """
    if not src:
        return
    if http_status == 200 or http_status in (404, 410):
        src["last_success_at"] = now_s
        src["consecutive_failures"] = 0
        src["last_error"] = None
    else:
        src["last_failure_at"] = now_s
        src["consecutive_failures"] = int(src.get("consecutive_failures") or 0) + 1
        src["last_error"] = f"official_http_{http_status}"


def reverify(store, sources_map, run_dir, stats, now_dt, only=None, log=None, sleep_ok=True,
             fixed_now=False, include_closed=False):
    now_s = models.iso(now_dt)
    cfg = config.load_config()
    results = []
    keys = [k for k in sorted(store["records"]) if not only or k in only]
    # only records that carry annotations (curated / manually annotated) are re-verified here;
    # new discoveries stay pending until annotated.
    targets = [k for k in keys if (store["records"][k].get("annotations") or {}).get("license_quote")]
    for idx, key in enumerate(targets, 1):
        if not fixed_now:
            # live runs can take several minutes; evaluate each job against the real
            # wall clock at fetch time instead of the run start time
            now_dt = models.utc_now()
            now_s = models.iso(now_dt)
        rec = store["records"][key]
        if not only and not include_closed:
            # Routine full reverify: terminal records and records whose explicit
            # employer deadline has passed can never re-open; skip network work
            # and leave status/last_verified_at untouched (no resurrection).
            cur_status = rec.get("status")
            if cur_status in ("closed", "rejected"):
                if log is not None:
                    log.append(f"REVERIFY {key}: skipped (terminal status={cur_status})")
                continue
            if cur_status == "expired":
                exp_dt = models.parse_utc(rec.get("expires_at"))
                if exp_dt is not None and exp_dt <= now_dt:
                    if log is not None:
                        log.append(f"REVERIFY {key}: skipped (expired: employer deadline "
                                   f"{rec.get('expires_at')} passed)")
                    continue
        src = sources_map.get(rec["employer_id"]) or {}
        if src.get("status") == "manual_only":
            # degraded source: no automated fetch (captcha/TLS blocked); human verification only
            results.append({"job_key": key, "status": "pending", "reasons": ["manual_only_source"],
                            "official_http": None, "apply_http": None, "fallback_http": None,
                            "duration_ms": 0, "checks": {}, "details": {"skipped": "manual_only_source"}})
            if log is not None:
                log.append(f"REVERIFY {key}: skipped (manual_only source)")
            continue
        t0 = time.time()
        try:
            evd = fetch_job_evidence(rec, src, run_dir, stats, now_s, sleep_ok=sleep_ok)
        except Exception as e:  # noqa: BLE001 - one source/job failure must not stop the run
            evd = {"official": {}, "apply": {}, "fallback": {}, "probes": {}, "paths": [],
                   "current_text": "", "structured": {}, "errors": [f"exception:{type(e).__name__}:{e}"]}
        site = rec.get("source_site_key") or rec["employer_id"]
        ann = dict(rec.get("annotations") or {})
        for f in ("role_family", "residence_rule", "allowed_residence_states", "weekend_rule",
                  "location_label", "specified_licenses", "work_timezone", "shift_text",
                  "required_experience", "preferred_experience", "specialty", "travel",
                  "salary_text", "review_reason"):
            ann.setdefault(f, rec.get(f) or "")
        ann.setdefault("compact_preferred", bool(rec.get("compact_preferred")))
        ann.setdefault("posted_at", rec.get("posted_at"))
        ann.setdefault("expires_at", rec.get("expires_at"))
        rec_eval = dict(rec)
        rec_eval["current_text"] = evd["current_text"]
        rec_eval["structured"] = evd["structured"]
        rec_eval["allowed_hosts"] = rec.get("allowed_hosts") or src_mod.allowed_hosts_for_source(src, rec["source_job_id"])
        evidence_files = list(evd["paths"])
        bundle = {
            "site": site, "jid": rec["source_job_id"], "employer_id": rec["employer_id"],
            "rec": rec_eval, "ann": ann,
            "official": evd["official"], "apply": evd["apply"], "fallback": evd["fallback"],
            "probes": evd["probes"], "evidence_files": evidence_files,
            "evidence_root": config.ROOT, "now": now_s, "last_verified_at": now_s,
            "require_last_verified": True, "config": cfg,
            "resolved_apply_url": evd.get("resolved_apply_url") or "",
        }
        ev = verify.evaluate_bundle(bundle)
        # evidence metadata for store
        off, ap, fb = evd["official"], evd["apply"], evd["fallback"]
        ev_meta = {
            "official": {"http_status": off.get("http_status"), "fetched_at": off.get("fetched_at"),
                         "evidence_path": off.get("evidence_file"), "content_hash": sha256_text(evd["current_text"])},
            "apply": {"http_status": ap.get("http_status"), "fetched_at": ap.get("fetched_at")},
            "fallback": {"http_status": fb.get("http_status")} if fb else {},
            "paths": evidence_files,
        }
        old_hash = rec.get("content_hash") or ""
        new_hash = ev_meta["official"]["content_hash"]
        if old_hash and new_hash and old_hash != new_hash:
            store_mod.record_change(rec, {"at": now_s, "type": "official_content_changed",
                                          "old_hash": old_hash, "new_hash": new_hash})
        rec["content_hash"] = new_hash
        if evd.get("resolved_apply_url"):
            rec["apply_url"] = evd["resolved_apply_url"]
        store_mod.apply_evaluation(rec, ev, now_s, ev_meta, cfg, verification_method="live_web", annotations=ann)
        dur = int((time.time() - t0) * 1000)
        row = {"job_key": key, "status": ev["status"], "reasons": ev["reasons"],
               "official_http": off.get("http_status"), "apply_http": ap.get("http_status"),
               "fallback_http": fb.get("http_status") if fb else None,
               "duration_ms": dur, "checks": ev["checks"], "errors": evd.get("errors")}
        results.append(row)
        if log is not None:
            log.append(f"VERIFY [{idx}/{len(targets)}] {key}: {ev['status']} off={row['official_http']} "
                       f"apply={row['apply_http']} fb={row['fallback_http']} reasons={','.join(ev['reasons'])}")
        # per-source bookkeeping
        record_source_outcome(src, off.get("http_status"), now_s)
        if sleep_ok and site in ("centene", "cvs", "magellan"):
            time.sleep(float(os.environ.get("WORKDAY_GAP", "4")))
    return results


def _relpath_safe(p):
    try:
        return os.path.relpath(p, config.ROOT).replace("\\", "/")
    except ValueError:
        return p.replace("\\", "/")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["reverify", "discover", "all"], default="reverify")
    ap.add_argument("--only", default="")
    ap.add_argument("--now", default="")
    ap.add_argument("--run-id", default="")
    ap.add_argument("--no-sleep", action="store_true")
    ap.add_argument("--fresh-store", action="store_true", help="bootstrap store from QA-01.1 first")
    args = ap.parse_args(argv)
    cfg = config.load_config()
    now_dt = models.parse_utc(args.now) if args.now else models.utc_now()
    now_s = models.iso(now_dt)
    run_id = args.run_id or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    run_dir = make_run_dir(run_id)
    os.makedirs(config.LOGS_DIR, exist_ok=True)
    started = time.time()
    start_wall = http_client.now_iso()
    if args.fresh_store:
        from . import bootstrap
        store = bootstrap.bootstrap()
    else:
        store = store_mod.load_store()
    sources_map, sources_data = config.load_sources()
    stats = http_client.Stats()
    log = [f"RUN {run_id} mode={args.mode} now={now_s}"]
    only = {k.strip() for k in args.only.split(",") if k.strip()}
    discovery_counts, per_source = {}, {}
    verify_results = []
    if args.mode in ("discover", "all"):
        discovery_counts, per_source = discover(store, sources_map, run_dir, stats, now_s, log)
    if args.mode in ("reverify", "all"):
        verify_results = reverify(store, sources_map, run_dir, stats, now_dt, only=only or None,
                                  log=log, sleep_ok=not args.no_sleep, fixed_now=bool(args.now))
    # summary is computed against the wall clock at completion (or the fixed --now)
    summary_now = models.parse_utc(args.now) if args.now else models.utc_now()
    for emp, src in sources_map.items():
        src["verified_jobs"] = sum(1 for r in store["records"].values()
                                   if r["employer_id"] == emp
                                   and models.effective_status(r, summary_now) == "verified")
    store["meta"]["last_collect_at"] = now_s
    store["meta"]["last_run_id"] = run_id
    store["meta"]["last_mode"] = args.mode
    store_mod.save_store(store)
    config.save_sources(sources_map)
    store_snap = store_mod.snapshot_store(run_id, store)
    statuses = {}
    for r in store["records"].values():
        eff = models.effective_status(r, summary_now)
        statuses[eff] = statuses.get(eff, 0) + 1
    finished = time.time()
    summary = {
        "run_id": run_id, "mode": args.mode, "started_at_utc": models.iso(now_dt) if args.now else start_wall,
        "finished_at_utc": http_client.now_iso(),
        "elapsed_seconds": round(finished - started, 1),
        "now_utc": now_s,
        "requests": stats.as_dict(),
        "discovery": discovery_counts,
        "discovery_by_source": per_source,
        "verification": verify_results,
        "verification_counts": {
            "checked": len(verify_results),
            "verified": sum(1 for r in verify_results if r["status"] == "verified"),
            "pending": sum(1 for r in verify_results if r["status"] == "pending"),
            "expired": sum(1 for r in verify_results if r["status"] == "expired"),
            "closed": sum(1 for r in verify_results if r["status"] == "closed"),
        },
        "store_statuses": statuses,
        "store_total_records": len(store["records"]),
        "store_snapshot": _relpath_safe(store_snap),
        "evidence_dir": _relpath_safe(run_dir),
    }
    log.append(f"DONE elapsed={summary['elapsed_seconds']}s statuses={statuses}")
    log_path = os.path.join(config.LOGS_DIR, f"collect-{run_id}.json")
    with open(log_path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(config.LOGS_DIR, f"collect-{run_id}.log"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(log) + "\n")
    print("\n".join(log[-12:]))
    print("LOG:", log_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
