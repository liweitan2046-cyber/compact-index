# -*- coding: utf-8 -*-
"""M5.1.1 P1-02: pending queue classification and optional live sample review.

Read-only with respect to the job store. Two modes:

  python -m tools.jobs.pending_review --classify
      Classify every pending record into: auto_exclude / auto_enrich /
      auto_recheck / human_required, write a structured report under
      data/jobs/logs/pending-classification-<run_id>.json.

  python -m tools.jobs.pending_review --sample 20 --run-id m511-pending-review-01
      Select a stratified sample of at least 20 pending records, fetch fresh
      official/apply evidence for them (saving evidence under
      research/rn-supply/evidence/m51/m511-pending-review-<run_id>/), extract
      the key license/remote/flow facts, and write a review worksheet under
      data/jobs/logs/pending-review-<run_id>.json.

The script never marks records verified/rejected and never edits the store.
Timings record script time separately; human review time is explicitly marked
"not_measured" because no human operator performed the sample review.
"""
import argparse
import json
import os
import re
import time

from . import collect as collect_mod, config, http_client, models, store as store_mod, verify


REMOTE_RE = re.compile(r"remote|work from home|work at home|working at home|\bwfh\b|telecommut", re.I)
ONSITE_ADDR_RE = re.compile(r"\d{3,}.*\b(rd|st|street|hwy|blvd|ave|ste|suite|west|east|north|south)\b", re.I)
FIELD_RE = re.compile(r"\bfield\b", re.I)
MULTI_CRED_RE = re.compile(r"\b(lpc|lcsw|lmsw|lmhc|psychologist)\b", re.I)


def remote_signal(text):
    return bool(REMOTE_RE.search(text or ""))


def classify_record(key, rec, src):
    """Return (category, reason_code, detail)."""
    codes = rec.get("pending_reason_codes") or []
    src_status = (src or {}).get("status") or ""
    title = rec.get("title") or ""
    loc = rec.get("location_label") or ""
    text = f"{title} {loc}"
    if src_status == "manual_only":
        return ("human_required", "manual_only_source",
                "source is manual_only (WAF/TLS blocked); automated fetch is not possible")
    if codes == ["new_discovery_requires_manual_annotation"]:
        if FIELD_RE.search(title) or loc.lower().startswith("field-"):
            return ("auto_exclude", "field_role_not_fully_remote",
                    "title/location marks a field role; not a fully remote opening")
        if ONSITE_ADDR_RE.search(loc) and not remote_signal(text):
            return ("auto_exclude", "onsite_address_no_remote_signal",
                    "specific office/street address with no remote signal")
        if MULTI_CRED_RE.search(title) and not re.search(r"\brn\b", title, re.I):
            return ("auto_exclude", "non_rn_primary_credential",
                    "primary credential is not RN")
        if remote_signal(title) or remote_signal(loc):
            return ("auto_enrich", "explicit_remote_signal",
                    "RN title + explicit remote/work-from-home signal; auto-fetch evidence and annotate")
        return ("human_review", "multi_location_no_remote_signal",
                "multi-location posting without explicit remote wording")
    # baseline 6 pending from M5.1
    if "license_condition_conflict" in codes:
        return ("human_review", "license_condition_conflict",
                "summary vs qualification license wording conflict requires human decision")
    if "apply_flow_unconfirmed" in codes and "apply_identity_mismatch" not in codes:
        return ("auto_recheck", "apply_flow_unconfirmed",
                "only the apply flow was unconfirmed; can be re-checked automatically")
    if "apply_identity_mismatch" in codes:
        return ("human_review", "apply_identity_mismatch",
                "apply page identity does not match the official posting")
    return ("human_review", "baseline_other", "requires human review")


def classify_all(store, sources_map):
    rows = []
    counts = {}
    for key in sorted(store.get("records") or {}):
        rec = store["records"][key]
        if rec.get("status") != "pending":
            continue
        cat, reason, detail = classify_record(key, rec, sources_map.get(rec.get("employer_id")))
        counts[cat] = counts.get(cat, 0) + 1
        rows.append({
            "job_key": key, "employer_id": rec.get("employer_id"),
            "title": rec.get("title"), "location_label": rec.get("location_label"),
            "category": cat, "reason_code": reason, "detail": detail,
            "pending_reason_codes": rec.get("pending_reason_codes") or [],
            "has_last_verified_at": bool(rec.get("last_verified_at")),
            "is_new_discovery": (rec.get("pending_reason_codes") or []) == ["new_discovery_requires_manual_annotation"],
        })
    return rows, counts


def select_sample(rows, n=20):
    """Stratified deterministic sample: all baseline, then spread across
    categories and employers."""
    chosen = []
    seen = set()

    def add(r):
        if r["job_key"] not in seen and len(chosen) < n:
            chosen.append(r)
            seen.add(r["job_key"])

    for r in rows:
        if not r["is_new_discovery"]:
            add(r)
    buckets = {}
    for r in rows:
        if r["is_new_discovery"]:
            buckets.setdefault(r["category"], []).append(r)
    # round-robin across categories, preferring distinct employers first
    order = ["auto_exclude", "auto_enrich", "human_review", "auto_recheck"]
    idx = {k: 0 for k in order}
    while len(chosen) < n:
        progressed = False
        for cat in order:
            items = buckets.get(cat, [])
            while idx[cat] < len(items):
                cand = items[idx[cat]]
                idx[cat] += 1
                if cand["job_key"] in seen:
                    continue
                add(cand)
                progressed = True
                break
            if len(chosen) >= n:
                break
        if not progressed:
            break
    return chosen


def _strip_html(text):
    try:
        return verify.html_to_text(text or "")
    except Exception:  # noqa: BLE001
        return re.sub(r"<[^>]+>", " ", text or "")


def _workday_description(body):
    try:
        d = json.loads(body or "{}")
        jp = d.get("jobPostingInfo") or {}
        return _strip_html(jp.get("jobDescription") or ""), jp.get("title") or "", jp.get("location") or "", jp.get("remoteType") or ""
    except Exception:  # noqa: BLE001
        return "", "", "", ""


def _sentences_with(text, pattern, limit=3, max_len=320):
    out = []
    for s in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        s = re.sub(r"\s+", " ", s).strip()
        if not s or len(s) > 600:
            continue
        if re.search(pattern, s, re.I):
            out.append(s[:max_len])
            if len(out) >= limit:
                break
    return out


def review_extract(evd, rec):
    """Build a compact, human-readable review extract from fetched evidence."""
    official = evd.get("official") or {}
    apply_p = evd.get("apply") or {}
    fallback = evd.get("fallback") or {}
    wd_desc, wd_title, wd_loc, wd_remote = _workday_description(fallback.get("body"))
    body_text = _strip_html(official.get("body"))
    apply_text = _strip_html(apply_p.get("body"))
    full = "\n".join(t for t in (evd.get("current_text") or "", wd_desc, body_text) if t)
    compact_rule, compact_pref, conflict, notes = verify.classify_compact(full)
    markers = verify.flow_markers(apply_p.get("body") or "")
    return {
        "official_http": official.get("http_status"),
        "official_kind": official.get("kind"),
        "official_final_url": official.get("final_url"),
        "apply_http": apply_p.get("http_status"),
        "apply_final_url": apply_p.get("final_url"),
        "fallback_http": fallback.get("http_status"),
        "errors": evd.get("errors") or [],
        "wd_title": wd_title,
        "wd_location": wd_loc,
        "wd_remote_type": wd_remote,
        "description_chars": len(full),
        "remote_sentences": _sentences_with(full, r"remote|work from home|work at home|telecommut|hybrid|on-?site", 3),
        "license_sentences": _sentences_with(full, r"compact|multistate|\brn\b|registered nurse|licen[sc]e|residency|reside", 4),
        "compact_rule_derived": compact_rule,
        "compact_preferred_derived": compact_pref,
        "compact_conflict_derived": conflict,
        "compact_notes": notes[:6],
        "apply_flow_markers": markers,
        "apply_flow_ok": verify.flow_ok(markers),
        "closed_in_title": verify.closed_in_title(full[:400]),
        "evidence_paths": evd.get("paths") or [],
    }


def run_sample(rows, store, sources_map, n, run_id, do_fetch=True):
    sample = select_sample(rows, n)
    run_dir = os.path.join(config.M51_EVIDENCE, f"m511-pending-review-{run_id}")
    stats = http_client.Stats()
    now_s = models.iso(models.utc_now())
    out = []
    t_all = time.time()
    for idx, row in enumerate(sample, 1):
        key = row["job_key"]
        rec = store["records"][key]
        src = sources_map.get(rec.get("employer_id")) or {}
        t0 = time.time()
        item = dict(row)
        if not do_fetch or src.get("status") == "manual_only":
            item["fetch_skipped"] = "manual_only_source" if src.get("status") == "manual_only" else "no_fetch"
            item["script_ms"] = int((time.time() - t0) * 1000)
            out.append(item)
            continue
        try:
            evd = collect_mod.fetch_job_evidence(rec, src, run_dir, stats, now_s, sleep_ok=True)
            item["extract"] = review_extract(evd, rec)
        except Exception as e:  # noqa: BLE001
            item["fetch_error"] = f"{type(e).__name__}: {e}"
        item["script_ms"] = int((time.time() - t0) * 1000)
        out.append(item)
        print(f"[{idx}/{len(sample)}] {key} script_ms={item['script_ms']} "
              f"off={(item.get('extract') or {}).get('official_http')} "
              f"apply={(item.get('extract') or {}).get('apply_http')}", flush=True)
    return {
        "run_id": run_id,
        "generated_at": models.iso(models.utc_now()),
        "sample_size": len(out),
        "script_total_seconds": round(time.time() - t_all, 2),
        "requests": stats.as_dict(),
        "evidence_dir": run_dir,
        "timings": {
            "script_seconds": round(time.time() - t_all, 2),
            "ai_review_seconds": "not_separately_measured_by_script",
            "human_seconds": "not_measured (no human operator performed this sample review)",
        },
        "items": out,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Classify pending jobs and optionally review a live sample")
    ap.add_argument("--classify", action="store_true")
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--run-id", default=time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    ap.add_argument("--no-fetch", action="store_true")
    ap.add_argument("--out-dir", default=config.LOGS_DIR)
    args = ap.parse_args(argv)
    store = store_mod.load_store()
    sources_map, _ = config.load_sources()
    rows, counts = classify_all(store, sources_map)
    os.makedirs(args.out_dir, exist_ok=True)
    if args.classify or not args.sample:
        report = {
            "run_id": args.run_id,
            "generated_at": models.iso(models.utc_now()),
            "pending_total": len(rows),
            "counts": counts,
            "by_employer": {},
            "rows": rows,
        }
        for r in rows:
            emp = report["by_employer"].setdefault(r["employer_id"], {})
            emp[r["category"]] = emp.get(r["category"], 0) + 1
        path = os.path.join(args.out_dir, f"pending-classification-{args.run_id}.json")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
        print(f"PENDING {len(rows)} counts={counts}")
        print("REPORT:", path)
        if not args.sample:
            return 0
    res = run_sample(rows, store, sources_map, args.sample, args.run_id, do_fetch=not args.no_fetch)
    path2 = os.path.join(args.out_dir, f"pending-review-{args.run_id}.json")
    with open(path2, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    print(f"SAMPLE {res['sample_size']} script_total={res['script_total_seconds']}s")
    print("REVIEW:", path2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
