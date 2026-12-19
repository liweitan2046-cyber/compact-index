# -*- coding: utf-8 -*-
"""Safe public snapshot sync from the local review pipeline to Cloudflare KV.

Cloudflare Pages Functions cannot read local files, so the local pipeline
publishes a *sanitized public-only* payload to a KV namespace that the Pages
Function (`functions/api/jobs/remote-rn.js`) reads at request time.

Security boundary:
  * Input is the already-published public snapshot (data/jobs/published/
    remote-rn.json) plus the revocation key list. The internal store, raw
    evidence, review log, lock files and credentials are never read or sent.
  * Every job is re-validated against the public whitelist; unknown/forbidden
    keys abort the sync instead of being uploaded.
  * Each KV value is one JSON document written with a single PUT (atomic at the
    key level). The previous valid document is kept under a separate key so
    `rollback` can restore it after validation.
  * The Pages Function still enforces the 48h TTL / valid_until / revocation
    filters at request time against the current UTC clock.

Usage:
    python -m tools.jobs.cloudflare_sync sync --namespace-id <kv-id>
    python -m tools.jobs.cloudflare_sync rollback --namespace-id <kv-id>
    python -m tools.jobs.cloudflare_sync status --namespace-id <kv-id>
    ... --dry-run   (build + validate only; no network)
"""
import argparse
import copy
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, models, publish

SCHEMA = "compactindex.jobs.public_sync.v1"
ACTIVE_KEY = "remote-rn.active"
PREVIOUS_KEY = "remote-rn.previous"
MANIFEST_KEY = "remote-rn.manifest"
API_BASE = "https://api.cloudflare.com/client/v4"


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def canonical_json(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_json(path, default=None):
    if not path or not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def validate_sync_payload(payload, cfg=None):
    """Hard validation before a payload may leave the local machine.

    Returns a list of error strings (empty == valid)."""
    cfg = cfg or config.load_config()
    allowed = set(cfg.get("public_fields") or [])
    forbidden = set(cfg.get("forbidden_public_keys") or [])
    errors = []
    if not isinstance(payload, dict):
        return ["payload_not_object"]
    required_top = ("schema", "version", "generated_at", "published_at", "status",
                    "revocations_version", "revoked_job_keys", "jobs")
    for k in required_top:
        if k not in payload:
            errors.append(f"missing_top_key:{k}")
    if errors:
        return errors
    if payload["schema"] != SCHEMA:
        errors.append("invalid_schema")
    if payload["status"] not in ("ok", "empty", "degraded"):
        errors.append("invalid_status")
    if not isinstance(payload["jobs"], list):
        return errors + ["jobs_not_list"]
    if not isinstance(payload["revoked_job_keys"], list):
        errors.append("revoked_job_keys_not_list")
    if any(not isinstance(k, str) or not k for k in payload["revoked_job_keys"] or []):
        errors.append("revoked_job_key_invalid")
    if models.parse_utc(payload.get("generated_at")) is None:
        errors.append("generated_at_invalid")
    seen = set()
    for j in payload["jobs"]:
        if not isinstance(j, dict):
            errors.append("job_not_object")
            continue
        keys = set(j.keys())
        leaked = keys & forbidden
        if leaked:
            errors.append(f"forbidden_fields:{sorted(leaked)}")
        extra = keys - allowed
        if extra:
            errors.append(f"non_whitelist_fields:{sorted(extra)}")
        key = (j.get("employer_id"), j.get("source_job_id"))
        if not isinstance(key[0], str) or not key[0] or not isinstance(key[1], str) or not key[1]:
            errors.append("missing_identity")
        elif key in seen:
            errors.append(f"duplicate_job:{key[0]}:{key[1]}")
        else:
            seen.add(key)
        for f in ("title", "employer_name", "source_job_id", "canonical_url", "apply_url",
                  "last_verified_at", "valid_until"):
            if not isinstance(j.get(f), str) or not j.get(f).strip():
                errors.append(f"empty_public_field:{f}")
        for f in ("canonical_url", "apply_url"):
            if not str(j.get(f, "")).startswith("https://"):
                errors.append(f"non_https_url:{f}")
        if j.get("remote_type") != "fully_remote":
            errors.append("not_fully_remote")
        for f, v in j.items():
            if isinstance(v, str):
                low = v.lower()
                if "<script" in low or "javascript:" in low or "onerror=" in low:
                    errors.append(f"unsafe_text:{f}")
    return sorted(set(errors))


def build_sync_payload(published_dir=None, now=None):
    """Build the sanitized KV payload from published public data only."""
    published_dir = published_dir or config.PUBLISHED_DIR
    now = now or models.utc_now()
    cfg = config.load_config()
    pub = _read_json(os.path.join(published_dir, publish.PUBLIC_FILENAME))
    if not isinstance(pub, dict):
        raise ValueError("published_snapshot_missing_or_invalid")
    if not isinstance(pub.get("jobs"), list):
        raise ValueError("published_jobs_not_list")
    if pub.get("status") not in ("ok", "empty", "degraded"):
        raise ValueError("published_status_invalid")
    allowed = set(cfg.get("public_fields") or [])
    forbidden = set(cfg.get("forbidden_public_keys") or [])
    jobs = []
    for j in pub["jobs"]:
        if not isinstance(j, dict):
            raise ValueError("published_job_not_object")
        keys = set(j.keys())
        if keys & forbidden:
            raise ValueError(f"published_job_contains_forbidden:{sorted(keys & forbidden)}")
        extra = keys - allowed
        if extra:
            raise ValueError(f"published_job_non_whitelist:{sorted(extra)}")
        # preserve canonical key order from config
        jobs.append({k: copy.deepcopy(j.get(k)) for k in cfg.get("public_fields") or [] if k in keys})
    ledger = _read_json(os.path.join(published_dir, publish.REVOCATIONS_FILENAME), {}) or {}
    revoked = sorted((ledger.get("revoked") or {}).keys())
    manifest = _read_json(os.path.join(published_dir, publish.MANIFEST_FILENAME), {}) or {}
    payload = {
        "schema": SCHEMA,
        "version": f"sync-{models.iso(now)}-{sha256_text(canonical_json(jobs))[:12]}",
        "generated_at": pub.get("generated_at", ""),
        "published_at": manifest.get("published_at") or pub.get("generated_at", ""),
        "synced_at": models.iso(now),
        "status": pub.get("status"),
        "revocations_version": int(ledger.get("version") or 0),
        "revoked_job_keys": revoked,
        "jobs": jobs,
    }
    errors = validate_sync_payload(payload, cfg)
    if errors:
        raise ValueError("sync_payload_validation_failed:" + ",".join(errors))
    return payload


# ---------------------------------------------------------------------------
# KV backends
# ---------------------------------------------------------------------------
class MemoryKV:
    def __init__(self, initial=None):
        self.data = dict(initial or {})

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = value


class FileKV:
    """Tiny local JSON map backend for offline verification/dry tests."""

    def __init__(self, path):
        self.path = path
        self.data = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.data = json.load(fh) or {}

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = value
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)


def _wrangler_config_paths():
    home = os.path.expanduser("~")
    return [
        os.path.join(home, "AppData", "Roaming", "xdg.config", ".wrangler", "config", "default.toml"),
        os.path.join(home, ".config", ".wrangler", "config", "default.toml"),
    ]


def _read_wrangler_oauth():
    for p in _wrangler_config_paths():
        if not os.path.exists(p):
            continue
        text = open(p, encoding="utf-8").read()
        m = re.search(r'oauth_token\s*=\s*"([^"]+)"', text)
        if m:
            return m.group(1)
    raise RuntimeError("wrangler_oauth_token_not_found")


class CloudflareKV:
    """Cloudflare KV REST backend (uses the local wrangler OAuth token)."""

    def __init__(self, namespace_id, account_id=None, token=None, timeout=30):
        self.namespace_id = namespace_id
        self.account_id = account_id or os.environ.get("CLOUDFLARE_ACCOUNT_ID")
        self.token = token
        self.timeout = timeout
        if not self.token:
            self.token = _read_wrangler_oauth()
        if not self.account_id:
            self.account_id = self._fetch_account_id()

    def _headers(self):
        return {"Authorization": "Bearer " + self.token}

    def _fetch_account_id(self):
        req = urllib.request.Request(API_BASE + "/accounts", headers=self._headers())
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        accounts = data.get("result") or []
        if not accounts:
            raise RuntimeError("cloudflare_account_not_found")
        return accounts[0]["id"]

    def _value_url(self, key):
        return (API_BASE + "/accounts/" + self.account_id + "/storage/kv/namespaces/"
                + self.namespace_id + "/values/" + urllib.parse.quote(key, safe=""))

    def get(self, key):
        req = urllib.request.Request(self._value_url(key), headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise RuntimeError(f"kv_get_failed_http_{e.code}")

    def put(self, key, value):
        data = value.encode("utf-8")
        req = urllib.request.Request(self._value_url(key), data=data, method="PUT",
                                     headers=dict(self._headers(),
                                                  **{"Content-Type": "text/plain; charset=utf-8"}))
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"kv_put_failed_http_{e.code}")
        try:
            parsed = json.loads(body)
            if parsed.get("success") is False:
                raise RuntimeError("kv_put_rejected")
        except json.JSONDecodeError:
            pass


# ---------------------------------------------------------------------------
# Atomic sync / rollback
# ---------------------------------------------------------------------------
def _parse_valid(raw):
    if not raw:
        return None
    try:
        obj = json.loads(raw)
    except Exception:  # noqa: BLE001
        return None
    return obj if not validate_sync_payload(obj) else None


def sync_payload(payload, kv, active_key=ACTIVE_KEY, previous_key=PREVIOUS_KEY,
                 manifest_key=MANIFEST_KEY, synced_at=None):
    """Validate then write one atomic active-key document, keeping previous."""
    errors = validate_sync_payload(payload)
    if errors:
        raise ValueError("sync_payload_validation_failed:" + ",".join(errors))
    body = canonical_json(payload)
    digest = sha256_text(body)
    synced_at = synced_at or now_iso()
    old_raw = kv.get(active_key)
    old_obj = _parse_valid(old_raw)
    previous_sha = sha256_text(old_raw) if old_raw else ""
    if old_obj is not None:
        # Keep the last valid active document for rollback.
        if old_raw != body:
            kv.put(previous_key, old_raw)
    # Single-key PUT is atomic: readers see either the old or new document.
    kv.put(active_key, body)
    manifest = {
        "schema": SCHEMA,
        "version": payload.get("version", ""),
        "sha256": digest,
        "bytes": len(body.encode("utf-8")),
        "generated_at": payload.get("generated_at", ""),
        "synced_at": synced_at,
        "status": payload.get("status", ""),
        "total": len(payload.get("jobs") or []),
        "revoked_count": len(payload.get("revoked_job_keys") or []),
        "previous_sha256": previous_sha if old_obj is not None else "",
        "previous_saved": bool(old_obj is not None and old_raw != body),
    }
    kv.put(manifest_key, canonical_json(manifest))
    return {"ok": True, "action": "sync", "manifest": manifest}


def rollback(kv, active_key=ACTIVE_KEY, previous_key=PREVIOUS_KEY,
             manifest_key=MANIFEST_KEY, now=None):
    prev_raw = kv.get(previous_key)
    prev = _parse_valid(prev_raw)
    if prev_raw is None:
        return {"ok": False, "action": "rollback", "error": "previous_missing"}
    if prev is None:
        return {"ok": False, "action": "rollback", "error": "previous_invalid"}
    old_raw = kv.get(active_key)
    old_valid = _parse_valid(old_raw) if old_raw else None
    kv.put(active_key, prev_raw)
    manifest = {
        "schema": SCHEMA,
        "version": prev.get("version", ""),
        "sha256": sha256_text(prev_raw),
        "bytes": len(prev_raw.encode("utf-8")),
        "generated_at": prev.get("generated_at", ""),
        "synced_at": now or now_iso(),
        "status": prev.get("status", ""),
        "total": len(prev.get("jobs") or []),
        "revoked_count": len(prev.get("revoked_job_keys") or []),
        "rolled_back": True,
        "replaced_sha256": sha256_text(old_raw) if old_raw else "",
        "replaced_valid": bool(old_valid),
    }
    kv.put(manifest_key, canonical_json(manifest))
    return {"ok": True, "action": "rollback", "manifest": manifest}


def status(kv, active_key=ACTIVE_KEY, manifest_key=MANIFEST_KEY):
    raw = kv.get(active_key)
    if not raw:
        return {"ok": False, "error": "active_missing"}
    obj = _parse_valid(raw)
    if obj is None:
        return {"ok": False, "error": "active_invalid"}
    manifest = None
    try:
        mraw = kv.get(manifest_key)
        manifest = json.loads(mraw) if mraw else None
    except Exception:  # noqa: BLE001
        manifest = None
    return {
        "ok": True,
        "sha256": sha256_text(raw),
        "bytes": len(raw.encode("utf-8")),
        "version": obj.get("version"),
        "generated_at": obj.get("generated_at"),
        "status": obj.get("status"),
        "total": len(obj.get("jobs") or []),
        "revoked_count": len(obj.get("revoked_job_keys") or []),
        "manifest": manifest,
    }


def _make_kv(args):
    if args.file_kv:
        return FileKV(args.file_kv)
    if not args.namespace_id:
        raise SystemExit("--namespace-id is required for remote KV (or use --file-kv / --dry-run)")
    return CloudflareKV(args.namespace_id, account_id=args.account_id)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Sync sanitized public jobs snapshot to Cloudflare KV")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("sync", "rollback", "status"):
        p = sub.add_parser(name)
        p.add_argument("--namespace-id", default=os.environ.get("COMPACT_JOBS_KV_NAMESPACE_ID", ""))
        p.add_argument("--account-id", default="")
        p.add_argument("--published-dir", default="")
        p.add_argument("--active-key", default=ACTIVE_KEY)
        p.add_argument("--previous-key", default=PREVIOUS_KEY)
        p.add_argument("--manifest-key", default=MANIFEST_KEY)
        p.add_argument("--file-kv", default="", help="local JSON map backend for offline tests")
        p.add_argument("--dry-run", action="store_true")
        p.add_argument("--out-payload", default="", help="write built payload JSON to this path (no secrets)")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help()
        return 2
    try:
        if args.cmd == "sync":
            payload = build_sync_payload(args.published_dir or None)
            if args.out_payload:
                os.makedirs(os.path.dirname(args.out_payload) or ".", exist_ok=True)
                with open(args.out_payload, "w", encoding="utf-8", newline="\n") as fh:
                    json.dump(payload, fh, ensure_ascii=False, indent=1)
            if args.dry_run:
                body = canonical_json(payload)
                print(json.dumps({
                    "ok": True, "action": "sync_dry_run", "sha256": sha256_text(body),
                    "bytes": len(body.encode("utf-8")), "generated_at": payload["generated_at"],
                    "status": payload["status"], "total": len(payload["jobs"]),
                    "revoked_count": len(payload["revoked_job_keys"]),
                    "schema": payload["schema"], "version": payload["version"],
                }, ensure_ascii=False, indent=1))
                return 0
            kv = _make_kv(args)
            res = sync_payload(payload, kv, args.active_key, args.previous_key, args.manifest_key)
        elif args.cmd == "rollback":
            if args.dry_run:
                print(json.dumps({"ok": True, "action": "rollback_dry_run"}, indent=1))
                return 0
            kv = _make_kv(args)
            res = rollback(kv, args.active_key, args.previous_key, args.manifest_key)
        else:
            kv = _make_kv(args)
            res = status(kv, args.active_key, args.manifest_key)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if res.get("ok") else 1
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
