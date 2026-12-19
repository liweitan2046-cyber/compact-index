# -*- coding: utf-8 -*-
"""Same-origin public job API (read-time validity + live-state enforcement).

M5.1.1: the response is recomputed from the published snapshot AND the latest
trusted internal store + revocation ledger + current time on every request.
A closed / expired / pending / rejected / archived / revoked job can never be
served from an old snapshot or cache. If the live state cannot be confirmed
(missing/corrupt store, corrupt published file) the API fails safe with
status=unavailable and no jobs.

Cache-Control is bounded by the nearest job's remaining validity (and never
exceeds `api_cache_max_age_seconds`), always with must-revalidate.
"""
import json
import os

from . import config, models, publish

API_HEADERS = {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "public, max-age=0, must-revalidate",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
}


def cache_control_for(remaining_seconds, cfg=None):
    """Cache TTL must never cross the nearest job's remaining validity."""
    cfg = cfg or config.load_config()
    max_cfg = int(cfg.get("api_cache_max_age_seconds", 30))
    if remaining_seconds is None:
        max_age = 0
    elif remaining_seconds <= 2:
        max_age = 0
    else:
        max_age = min(max_cfg, int(remaining_seconds) - 1)
    max_age = max(0, max_age)
    return f"public, max-age={max_age}, must-revalidate"


def load_published(out_dir=None):
    out_dir = out_dir or config.PUBLISHED_DIR
    p = os.path.join(out_dir, publish.PUBLIC_FILENAME)
    if not os.path.exists(p):
        return None, "published_file_missing"
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as e:  # noqa: BLE001
        return None, f"published_file_invalid:{e}"
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        return None, "published_file_invalid_shape"
    return data, None


def _unavailable(generated_at=""):
    return 503, dict(API_HEADERS, **{"Cache-Control": "no-store"}), {
        "generated_at": generated_at, "valid_until": "", "status": "unavailable",
        "total": 0, "employer_count": 0, "jobs": []}


def public_response(out_dir=None, now=None, cfg=None, mode=None, store=None, store_path=None):
    """Return (http_status, headers, payload_dict).

    mode is only used by the local verification server to exercise UI states
    (normal / empty / error); production callers pass mode=None.
    """
    cfg = cfg or config.load_config()
    out_dir = out_dir or config.PUBLISHED_DIR
    now = now or models.utc_now()
    if mode == "error":
        return _unavailable()
    if mode == "empty":
        data, _err = load_published(out_dir)
        return 200, dict(API_HEADERS, **{"Cache-Control": "public, max-age=0, must-revalidate"}), {
            "generated_at": (data or {}).get("generated_at", ""),
            "valid_until": "", "status": "empty", "total": 0, "employer_count": 0, "jobs": []}
    data, err = load_published(out_dir)
    if data is None:
        return _unavailable()
    jobs, info, _filtered = publish.evaluate_public_jobs(
        data.get("jobs") or [], out_dir, now, cfg, store=store, store_path=store_path)
    if info.get("live") and not info.get("store_ok"):
        return _unavailable(data.get("generated_at", ""))
    ttl = cfg.get("verification_ttl_hours", 48)
    remainings = []
    for j in jobs:
        vu = models.parse_utc(j.get("valid_until"))
        lv = models.parse_utc(j.get("last_verified_at"))
        if vu is None or lv is None:
            continue
        rem_vu = (vu - now).total_seconds()
        rem_lv = (lv + __import__("datetime").timedelta(hours=ttl) - now).total_seconds()
        remainings.append(min(rem_vu, rem_lv))
    remaining = min(remainings) if remainings else 0
    employers = sorted({j.get("employer_id") for j in jobs})
    if jobs:
        status = "degraded" if (data.get("status") == "degraded" or info.get("degraded")) else "ok"
    else:
        status = "degraded" if info.get("degraded") else "empty"
    payload = {
        "generated_at": data.get("generated_at", ""),
        "valid_until": min([j["valid_until"] for j in jobs if j.get("valid_until")] or [""]) if jobs else "",
        "status": status,
        "total": len(jobs),
        "employer_count": len(employers),
        "jobs": jobs,
    }
    headers = dict(API_HEADERS)
    headers["Cache-Control"] = cache_control_for(remaining, cfg)
    return 200, headers, payload


def cache_headers_for(path, remaining_seconds=None, cfg=None):
    if path.startswith("/api/jobs/"):
        h = dict(API_HEADERS)
        if remaining_seconds is not None:
            h["Cache-Control"] = cache_control_for(remaining_seconds, cfg)
        return h
    return {}
