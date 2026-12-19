# -*- coding: utf-8 -*-
"""Authorization-B daily sync wrapper (M5.2, schedule engineering only).

This module is the single controlled entry point for running the existing
single-instance cycle and then (only when every hard gate passes) syncing the
sanitized public snapshot to a Cloudflare KV namespace.

Safety boundaries:
  * Reuses run_cycle's exclusive lock (Windows process-handle liveness probe,
    never os.kill(pid, 0) misuse) across the whole pipeline.
  * Fail-closed gates: quality critical issues, duplicate job keys, leaked
    internal fields, non-https URLs, degraded/empty payloads, and B01 minimum
    job/employer thresholds all abort BEFORE any KV write.
  * Employer concentration: >55% WARNING, >60% PARTIAL warning; by default
    >60% blocks the overwrite, configurable via data/jobs/config.json
    `daily_sync.block_on_employer_concentration` (never silently released).
  * Tracks consecutive time without valid supply in a local state file:
    >24h WARNING, >=48h CRITICAL with a downgrade recommendation (see
    M5.2-Production-Runbook.md §5-§6); this script never modifies GitHub
    repository variables automatically.
  * Target isolation: production refuses the preview KV id and preview refuses
    the production KV id (strictly requires each env's own namespace id).
  * --dry-run runs validation and payload build with zero cloud writes and no
    state-file update.
  * Writes a sanitized structured run summary JSON under data/jobs/logs/
    (gitignored). Tokens / account ids / credentials are never read or stored.

Exit codes:
  0 success (or partial with warning-only concentration per config)
  1 runtime / cycle / sync error
  2 another cycle holds the single-instance lock
  3 blocked by a fail-closed gate (no KV write)
  4 target environment / KV namespace isolation error
"""
import argparse
import collections
import json
import os
import sys
import time

from . import cloudflare_sync, config, models, quality_check, run_cycle

PREVIEW_KV_ID = "be2c0ab71dbf46cb92e1511ea313c95b"
PRODUCTION_KV_ID = "a48e5b4229e34eb3ac7fb21f2366e118"
TARGET_ENV_KV = {"preview": PREVIEW_KV_ID, "production": PRODUCTION_KV_ID}

STATE_FILENAME = "daily_sync_state.json"
SUMMARY_PREFIX = "daily-sync-"


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _scrub(text):
    text = str(text or "")
    env_token = os.environ.get("CLOUDFLARE_API_TOKEN") or ""
    secrets = [env_token] if env_token else []
    return cloudflare_sync.scrub_secrets(text, secrets)[:500]


def resolve_namespace(target_env, provided=None):
    """Return (namespace_id, error_code_or_None) with strict env isolation."""
    if target_env not in TARGET_ENV_KV:
        return None, "invalid_target_env"
    expected = TARGET_ENV_KV[target_env]
    if not provided:
        return expected, None
    provided = str(provided).strip()
    if target_env == "production" and provided == PREVIEW_KV_ID:
        return None, "preview_kv_id_rejected_for_production"
    if target_env == "preview" and provided == PRODUCTION_KV_ID:
        return None, "production_kv_id_rejected_for_preview"
    if provided != expected:
        return None, "kv_namespace_id_not_authorized_for_target_env"
    return provided, None


def default_state_path(target_env="production"):
    # Separate state per target env so a preview sync can never mask production
    # supply-staleness tracking (and vice versa).
    return os.path.join(config.DATA_DIR, "schedule", f"daily_sync_state_{target_env}.json")


def read_state(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def write_state(path, state):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def assess_supply_freshness(state, now_dt, cfg=None):
    """Compute consecutive time without valid supply from the local state file."""
    cfg = cfg or {}
    ds = cfg.get("daily_sync") or {}
    warn_h = float(ds.get("stale_supply_warn_hours", 24))
    crit_h = float(ds.get("stale_supply_critical_hours", 48))
    last_raw = (state or {}).get("last_valid_supply_at")
    last_dt = models.parse_utc(last_raw) if last_raw else None
    out = {
        "last_valid_supply_at": last_raw or "",
        "stale_hours": None,
        "level": "ok",
        "message": "",
        "downgrade_recommendation": False,
        "warn_threshold_hours": warn_h,
        "critical_threshold_hours": crit_h,
    }
    if last_dt is None:
        out["message"] = "no_previous_valid_supply_timestamp"
        return out
    stale_h = max(0.0, (now_dt - last_dt).total_seconds() / 3600.0)
    out["stale_hours"] = round(stale_h, 2)
    if stale_h >= crit_h:
        out["level"] = "critical"
        out["downgrade_recommendation"] = True
        out["message"] = (
            f"no valid supply for {stale_h:.2f}h (>= {crit_h:g}h CRITICAL): evaluate manual "
            "downgrade to sample/off per M5.2-Production-Runbook.md §5-§6; "
            "script never changes GitHub repo variables"
        )
    elif stale_h > warn_h:
        out["level"] = "warning"
        out["message"] = f"no valid supply for {stale_h:.2f}h (> {warn_h:g}h WARNING)"
    else:
        out["message"] = f"valid supply age {stale_h:.2f}h within {warn_h:g}h"
    return out


def _classify_payload_errors(errors):
    failures = []
    for e in errors or []:
        e = str(e)
        if e.startswith("forbidden_fields") or e.startswith("non_whitelist_fields"):
            failures.append("INTERNAL_FIELD_LEAK")
        elif e.startswith("non_https_url"):
            failures.append("NON_HTTPS")
        elif e.startswith("duplicate_job"):
            failures.append("DUPLICATE_JOB")
        else:
            failures.append("PAYLOAD_INVALID")
    return failures


def evaluate_gates(quality_report, payload, payload_errors, cfg):
    """Fail-closed gate evaluation. Returns (gates, concentration, alerts)."""
    failures, warnings, alerts = [], [], []
    report = quality_report or {}
    payload = payload if isinstance(payload, dict) else {}

    critical = int(report.get("critical_issue_count") or 0)
    if critical > 0:
        failures.append("QUALITY_CRITICAL")
    for issue in report.get("issues") or []:
        itype = issue.get("type") if isinstance(issue, dict) else ""
        if itype == "duplicate_job":
            failures.append("DUPLICATE_JOB")
        elif itype == "published_store_mismatch":
            failures.append("PUBLISHED_STORE_MISMATCH")
    failures.extend(_classify_payload_errors(payload_errors))

    if payload.get("status") != "ok":
        failures.append("PAYLOAD_STATUS_NOT_OK")

    jobs = payload.get("jobs") if isinstance(payload.get("jobs"), list) else []
    total = len(jobs)
    emp_counts = collections.Counter(
        str(j.get("employer_id")) for j in jobs if isinstance(j, dict) and j.get("employer_id"))
    emp_count = len(emp_counts)
    max_employer, max_count = (emp_counts.most_common(1)[0] if emp_counts else ("", 0))
    max_share = round(max_count / total, 4) if total else 0.0

    th = cfg.get("thresholds") or {}
    min_jobs = int(th.get("min_verified_jobs", 15))
    min_emp = int(th.get("min_verified_employers", 5))
    if total < min_jobs:
        failures.append("MIN_VERIFIED_JOBS")
    if emp_count < min_emp:
        failures.append("MIN_VERIFIED_EMPLOYERS")

    ds = cfg.get("daily_sync") or {}
    warn_share = float(ds.get("max_employer_share_warn", 0.55))
    block_share = float(th.get("max_single_employer_share", 0.60))
    block_enabled = bool(ds.get("block_on_employer_concentration", True))
    if not total or not emp_counts:
        concentration = {"max_employer": None, "max_count": 0, "max_share": 0.0,
                         "level": "ok", "action": "none",
                         "warn_threshold": warn_share, "block_threshold": block_share}
    elif max_share > block_share:
        if block_enabled:
            concentration = {"max_employer": max_employer, "max_count": max_count,
                             "max_share": max_share, "level": "blocked", "action": "blocked",
                             "warn_threshold": warn_share, "block_threshold": block_share}
            failures.append("EMPLOYER_CONCENTRATION_EXCEEDED")
            alerts.append({"code": "EMPLOYER_CONCENTRATION_EXCEEDED", "level": "critical",
                           "message": f"max employer {max_employer} share {max_share:.2%} > {block_share:.0%}; overwrite blocked"})
        else:
            concentration = {"max_employer": max_employer, "max_count": max_count,
                             "max_share": max_share, "level": "partial", "action": "warn_only",
                             "warn_threshold": warn_share, "block_threshold": block_share}
            warnings.append("EMPLOYER_CONCENTRATION_EXCEEDED_WARN_ONLY")
            alerts.append({"code": "EMPLOYER_CONCENTRATION_PARTIAL", "level": "critical",
                           "message": f"max employer {max_employer} share {max_share:.2%} > {block_share:.0%}; PARTIAL (warn-only by config)"})
    elif max_share > warn_share:
        concentration = {"max_employer": max_employer, "max_count": max_count,
                         "max_share": max_share, "level": "warning", "action": "warn",
                         "warn_threshold": warn_share, "block_threshold": block_share}
        warnings.append("EMPLOYER_CONCENTRATION_WARNING")
        alerts.append({"code": "EMPLOYER_CONCENTRATION_WARNING", "level": "warning",
                       "message": f"max employer {max_employer} share {max_share:.2%} > {warn_share:.0%} warning"})
    else:
        concentration = {"max_employer": max_employer, "max_count": max_count,
                         "max_share": max_share, "level": "ok", "action": "none",
                         "warn_threshold": warn_share, "block_threshold": block_share}

    failures = list(dict.fromkeys(failures))
    warnings = list(dict.fromkeys(warnings))
    gates = {"passed": not failures, "failures": failures, "warnings": warnings,
             "critical_issue_count": critical, "total_jobs": total, "employer_count": emp_count}
    return gates, concentration, alerts


def default_cycle_runner(run_id, now_dt, token, cycle_args=None):
    # Never pass a fixed --now: reverify must use per-job wall clock so freshly
    # fetched evidence is not rejected as "fetched_at_in_future".
    argv = ["--run-id", run_id] + list(cycle_args or [])
    rc = run_cycle.run_cycle(argv, preacquired_lock={"run_id": run_id, "token": token})
    lp = os.path.join(config.LOGS_DIR, f"cycle-{run_id}.json")
    cyc_summary = {}
    if os.path.exists(lp):
        try:
            with open(lp, encoding="utf-8") as fh:
                cyc_summary = json.load(fh)
        except Exception:  # noqa: BLE001
            cyc_summary = {}
    return {"rc": rc, "summary": cyc_summary, "log_path": lp}


def _write_summary(log_dir, run_id, summary):
    os.makedirs(log_dir, exist_ok=True)
    path = os.path.join(log_dir, f"{SUMMARY_PREFIX}{run_id}.json")
    summary["summary_path"] = path
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return path


def execute(*, target_env, kv_namespace_id=None, dry_run=False, now=None, run_id=None,
            cycle_runner=None, quality_fn=None, payload_builder=None, payload_validator=None,
            sync_fn=None, kv=None, state_path=None, log_dir=None, published_dir=None,
            cfg=None, cycle_args=None, skip_cycle=False, dry_run_run_cycle=False):
    """Execute one guarded daily sync run. Returns (exit_code, summary)."""
    started = time.time()
    started_wall = _now_iso()
    cfg = cfg or config.load_config()
    fixed_now = (now is not None and now != "")
    if isinstance(now, str) and now:
        now_dt = models.parse_utc(now)
    elif now is not None and not isinstance(now, str):
        now_dt = now
    else:
        now_dt = models.utc_now()
    now_s = models.iso(now_dt)
    run_id = run_id or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    state_path = state_path or default_state_path(target_env)
    log_dir = log_dir or config.LOGS_DIR
    published_dir = published_dir or config.PUBLISHED_DIR

    summary = {
        "schema": "compactindex.daily_sync.summary.v1",
        "run_id": run_id,
        "started_at_utc": started_wall,
        "finished_at_utc": "",
        "elapsed_seconds": 0.0,
        "target_env": target_env,
        "kv_namespace_id": "",
        "dry_run": bool(dry_run),
        "exit_code": None,
        "status": "running",
        "errors": [],
        "lock": {},
        "cycle": {},
        "quality": {},
        "payload": {},
        "gates": {"passed": False, "failures": [], "warnings": []},
        "concentration": {},
        "supply_freshness": {},
        "alerts": [],
        "state_written": False,
        "sync_attempted": False,
        "sync_ok": False,
    }

    def finish(code, status):
        summary["exit_code"] = code
        summary["status"] = status
        summary["finished_at_utc"] = _now_iso()
        summary["elapsed_seconds"] = round(time.time() - started, 2)
        _write_summary(log_dir, run_id, summary)
        return code, summary

    # --- target environment / KV namespace isolation (before anything else) ---
    kv_id, ns_err = resolve_namespace(target_env, kv_namespace_id)
    if ns_err:
        summary["errors"].append(ns_err)
        summary["kv_namespace_id"] = ""
        return finish(4, "config_error")
    summary["kv_namespace_id"] = kv_id

    # Pre-run staleness (based on the previous successful supply timestamp).
    state = read_state(state_path)
    freshness = assess_supply_freshness(state, now_dt, cfg)
    summary["supply_freshness"] = dict(freshness)

    # --- single-instance lock (shared with run_cycle; hold for whole pipeline) ---
    timeout = float(cfg.get("run_timeout_seconds") or 1800)
    lock_ok, lock_info, recovered = run_cycle.acquire_lock(run_id, now_s, timeout_seconds=timeout, cfg=cfg)
    summary["lock"] = {
        "acquired": bool(lock_ok),
        "recovered_stale": bool(recovered),
        "lock_path": lock_info.get("lock_path") if isinstance(lock_info, dict) else "",
    }
    if not lock_ok:
        existing = lock_info.get("existing") if isinstance(lock_info, dict) else {}
        summary["errors"].append("lock_conflict")
        summary["lock"]["existing_run_id"] = (existing or {}).get("run_id") if isinstance(existing, dict) else None
        return finish(2, "locked")
    token = lock_info.get("token")

    try:
        # --- run the normal single-instance cycle while we hold the lock ---
        # --dry-run validates the current local snapshot (quality + payload +
        # gates) without running the live network cycle or mutating the store,
        # unless dry_run_run_cycle=True explicitly asks for the full cycle.
        do_cycle = (not skip_cycle) and (not dry_run or bool(dry_run_run_cycle))
        cyc_summary = {}
        if do_cycle:
            try:
                if cycle_runner is None:
                    cyc = default_cycle_runner(run_id, now_dt, token, cycle_args=cycle_args)
                else:
                    cyc = cycle_runner(run_id, now_dt)
            except Exception as e:  # noqa: BLE001
                summary["errors"].append("cycle_exception:" + _scrub(f"{type(e).__name__}: {e}"))
                return finish(1, "error")

            cyc_summary = (cyc or {}).get("summary") or {}
            cyc_rc = (cyc or {}).get("rc")
            summary["cycle"] = {
                "rc": cyc_rc,
                "status": cyc_summary.get("status"),
                "log_path": (cyc or {}).get("log_path", ""),
                "steps": [
                    {"name": st.get("name"), "status": st.get("status"), "elapsed_seconds": st.get("elapsed_seconds")}
                    for st in (cyc_summary.get("steps") or []) if isinstance(st, dict)
                ],
            }
            if cyc_rc == 2:
                summary["errors"].append("cycle_locked")
                return finish(2, "locked")
            if cyc_rc != 0:
                summary["errors"].append(f"cycle_failed_rc_{cyc_rc}")
                return finish(1, "error")
            if not cyc_summary:
                summary["errors"].append("cycle_summary_missing")
                return finish(1, "error")
        else:
            summary["cycle"] = {"rc": 0, "status": "skipped", "skipped": True, "log_path": "", "steps": []}

        # Refresh the evaluation clock after the cycle: reverify writes fresh
        # last_verified_at timestamps with real wall clock, so reusing the
        # start-time clock would falsely flag them as fetched_at_in_future /
        # invalid_last_verified_at. An explicit fixed --now stays fixed
        # (matches run_cycle.py summary_now semantics).
        eval_dt = now_dt if fixed_now else models.utc_now()
        eval_s = models.iso(eval_dt)

        # --- independent quality check (writes its own local JSON report) ---
        try:
            q_run_id = f"{run_id}-gate"
            report = (quality_fn(eval_dt, q_run_id) if quality_fn
                      else quality_check.run_check(now=eval_dt, run_id=q_run_id))
        except Exception as e:  # noqa: BLE001
            summary["errors"].append("quality_exception:" + _scrub(f"{type(e).__name__}: {e}"))
            return finish(1, "error")
        report = report or {}
        summary["quality"] = {
            "critical_issue_count": int(report.get("critical_issue_count") or 0),
            "verified_count": int(report.get("verified_count") or 0),
            "verified_employers": int(report.get("verified_employers") or 0),
            "max_employer_share": report.get("max_employer_share"),
            "issue_count": len(report.get("issues") or []),
            "log_path": report.get("log_path") or "",
        }

        # --- build + validate the sanitized public sync payload ---
        payload = None
        payload_errors = []
        try:
            if payload_builder is not None:
                payload = payload_builder(eval_dt, published_dir)
            else:
                payload = cloudflare_sync.build_sync_payload(published_dir, now=eval_dt)
        except Exception as e:  # noqa: BLE001
            msg = _scrub(f"{type(e).__name__}: {e}")
            summary["errors"].append("payload_build_failed:" + msg)
            if "forbidden" in msg or "non_whitelist" in msg:
                payload_errors.append("forbidden_fields:build_failed")
            else:
                payload_errors.append("payload_build_failed")
        if payload is not None:
            try:
                errors = (payload_validator(payload, cfg) if payload_validator
                          else cloudflare_sync.validate_sync_payload(payload, cfg))
                payload_errors.extend(errors or [])
            except Exception as e:  # noqa: BLE001
                payload_errors.append("payload_validate_failed:" + _scrub(f"{type(e).__name__}: {e}"))
        errors = list(dict.fromkeys(str(e) for e in payload_errors))

        # --- gate evaluation (fail-closed) ---
        gates, concentration, alerts = evaluate_gates(report, payload or {}, errors, cfg)
        # staleness alert is independent of gate pass/fail
        if freshness.get("level") in ("warning", "critical"):
            alerts.append({
                "code": "SUPPLY_STALE_" + freshness["level"].upper(),
                "level": freshness["level"],
                "message": _scrub(freshness.get("message", "")),
                "downgrade_recommendation": bool(freshness.get("downgrade_recommendation")),
            })
        summary["gates"] = gates
        summary["concentration"] = concentration
        summary["alerts"] = alerts
        if payload is not None:
            summary["payload"] = {
                "version": payload.get("version", ""),
                "status": payload.get("status", ""),
                "generated_at": payload.get("generated_at", ""),
                "total": len(payload.get("jobs") or []),
                "employer_count": len({j.get("employer_id") for j in payload.get("jobs") or []
                                       if isinstance(j, dict)}),
                "validated": not errors,
                "validation_error_count": len(errors),
                "sync_attempted": False,
                "sync_ok": False,
            }
        if do_cycle and cyc_summary.get("status") != "ok":
            gates["failures"] = list(dict.fromkeys(gates["failures"] + ["CYCLE_STATUS_DEGRADED"]))
            gates["passed"] = False

        if not gates["passed"]:
            return finish(3, "blocked")

        if dry_run:
            status = "partial" if concentration.get("level") == "partial" else "success"
            return finish(0, status)

        # --- KV sync (only after every gate passes) ---
        summary["payload"]["sync_attempted"] = True
        summary["sync_attempted"] = True
        try:
            if kv is not None:
                if sync_fn is not None:
                    res = sync_fn(payload, kv)
                else:
                    res = cloudflare_sync.sync_payload(payload, kv, synced_at=eval_s)
            else:
                client = cloudflare_sync.CloudflareKV(kv_id)
                if sync_fn is not None:
                    res = sync_fn(payload, client)
                else:
                    res = cloudflare_sync.sync_payload(payload, client, synced_at=eval_s)
            res = res or {}
        except Exception as e:  # noqa: BLE001
            summary["errors"].append("sync_exception:" + _scrub(f"{type(e).__name__}: {e}"))
            return finish(1, "error")
        if not res.get("ok"):
            summary["errors"].append("sync_failed:" + _scrub(res.get("error") or "unknown"))
            return finish(1, "error")
        manifest = res.get("manifest") if isinstance(res.get("manifest"), dict) else {}
        summary["sync"] = {
            "attempted": True,
            "ok": True,
            "version": manifest.get("version", ""),
            "sha256": manifest.get("sha256", ""),
            "bytes": manifest.get("bytes"),
            "total": manifest.get("total"),
            "previous_saved": bool(manifest.get("previous_saved")),
        }
        summary["sync_ok"] = True
        summary["payload"]["sync_ok"] = True

        # successful valid supply -> update local state timestamp
        new_state = dict(state)
        new_state.update({
            "last_valid_supply_at": eval_s,
            "last_success_at": eval_s,
            "last_run_id": run_id,
            "last_verified_count": summary["payload"].get("total"),
            "last_employer_count": summary["payload"].get("employer_count"),
            "last_max_employer_share": concentration.get("max_share"),
        })
        write_state(state_path, new_state)
        summary["state_written"] = True
        summary["supply_freshness"]["last_valid_supply_at_after"] = eval_s
        if freshness.get("level") in ("warning", "critical"):
            summary["supply_freshness"]["recovered_by_this_run"] = True

        status = "partial" if concentration.get("level") == "partial" else "success"
        return finish(0, status)
    finally:
        run_cycle.release_lock(run_id, token=token)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Guarded Authorization-B daily jobs sync wrapper")
    ap.add_argument("--target-env", choices=["preview", "production"], required=True)
    ap.add_argument("--kv-namespace-id", default="",
                    help="Must match the target environment's own KV namespace id")
    ap.add_argument("--dry-run", action="store_true",
                    help="Validate current local snapshot + gates + payload build; zero cloud writes, no store mutation")
    ap.add_argument("--with-cycle", action="store_true",
                    help="With --dry-run, also run the live cycle (slow; still zero cloud writes)")
    ap.add_argument("--skip-cycle", action="store_true",
                    help="Skip run_cycle and gate/sync the current local snapshot (manual retry)")
    ap.add_argument("--now", default="")
    ap.add_argument("--run-id", default="")
    ap.add_argument("--no-sleep", action="store_true")
    ap.add_argument("--timeout", type=float, default=0.0)
    args = ap.parse_args(argv)
    cycle_args = []
    if args.no_sleep:
        cycle_args.append("--no-sleep")
    if args.timeout:
        cycle_args.append("--timeout")
        cycle_args.append(str(args.timeout))
    code, summary = execute(
        target_env=args.target_env,
        kv_namespace_id=args.kv_namespace_id or None,
        dry_run=args.dry_run,
        now=args.now or None,
        run_id=args.run_id or None,
        cycle_args=cycle_args,
        skip_cycle=args.skip_cycle,
        dry_run_run_cycle=args.with_cycle,
    )
    print(f"DAILY_SYNC {summary.get('run_id')} env={summary.get('target_env')} "
          f"dry_run={summary.get('dry_run')} exit={code} status={summary.get('status')} "
          f"total={(summary.get('payload') or {}).get('total')} "
          f"employers={(summary.get('payload') or {}).get('employer_count')} "
          f"max_share={(summary.get('concentration') or {}).get('max_share')} "
          f"failures={','.join((summary.get('gates') or {}).get('failures') or []) or '-'}")
    for a in summary.get("alerts") or []:
        print(f"ALERT [{a.get('level')}] {a.get('code')}: {a.get('message')}")
    for e in summary.get("errors") or []:
        print(f"ERROR {e}")
    print("SUMMARY:", summary.get("summary_path"))
    return code


if __name__ == "__main__":
    sys.exit(main())
