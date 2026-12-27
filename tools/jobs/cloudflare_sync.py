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
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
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

OAUTH_REFRESH_SKEW_SECONDS = 120
AUTH_SOURCE_EXPLICIT = "explicit"
AUTH_SOURCE_ENV = "env"
AUTH_SOURCE_WRANGLER = "wrangler"

_SECRET_REDACTIONS = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-~+/=]+"), r"\1[REDACTED]"),
    (re.compile(r'(oauth_token\s*=\s*"?)[^\s"]+'), r"\1[REDACTED]"),
    (re.compile(r'(refresh_token\s*=\s*"?)[^\s"]+'), r"\1[REDACTED]"),
    (re.compile(r"(CLOUDFLARE_API_TOKEN\s*[=:]\s*)[^\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(authorization\s*[:=]\s*)[^\s\"']+"), r"\1[REDACTED]"),
)


def scrub_secrets(text, secrets=()):
    """Remove token / Bearer / oauth values from arbitrary text (errors, logs)."""
    out = str(text or "")
    for value in secrets or ():
        value = str(value or "")
        if len(value) >= 4:
            out = out.replace(value, "[REDACTED]")
    for pat, repl in _SECRET_REDACTIONS:
        out = pat.sub(repl, out)
    return out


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


def _parse_expiration_time(raw):
    """Parse wrangler's ISO-8601 expiration_time into a POSIX timestamp."""
    if raw is None:
        return None
    s = str(raw).strip().strip('"').strip("'")
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.timestamp()


def _read_wrangler_oauth_config(path=None):
    """Return (oauth_token, expiration_epoch_or_None) from default.toml."""
    paths = [path] if path else _wrangler_config_paths()
    for p in paths:
        if not p or not os.path.exists(p):
            continue
        with open(p, encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r'oauth_token\s*=\s*"([^"]+)"', text)
        if not m:
            continue
        token = m.group(1)
        em = re.search(r'expiration_time\s*=\s*"([^"]+)"', text)
        exp = _parse_expiration_time(em.group(1)) if em else None
        return token, exp
    raise RuntimeError("wrangler_oauth_token_not_found")


def _read_wrangler_oauth():
    token, _ = _read_wrangler_oauth_config()
    return token


def _oauth_token_needs_refresh(exp_epoch, now_epoch=None):
    """True when expiration_time is known and expired / within the skew window."""
    if exp_epoch is None:
        return False
    now_epoch = time.time() if now_epoch is None else now_epoch
    return (float(exp_epoch) - float(now_epoch)) < OAUTH_REFRESH_SKEW_SECONDS


def _wrangler_command(env=None):
    """Build a shell-free argv for `wrangler whoami` (safe on Windows .cmd)."""
    env = env if env is not None else os.environ
    path_env = env.get("PATH")
    exe = shutil.which("wrangler", path=path_env)
    if exe:
        low = exe.lower()
        if low.endswith((".cmd", ".bat")):
            comspec = env.get("ComSpec") or "cmd.exe"
            return [comspec, "/d", "/s", "/c", exe, "whoami"]
        if not low.endswith(".ps1"):
            return [exe, "whoami"]
    npx = shutil.which("npx", path=path_env)
    if npx:
        low = npx.lower()
        if low.endswith((".cmd", ".bat")):
            comspec = env.get("ComSpec") or "cmd.exe"
            return [comspec, "/d", "/s", "/c", npx, "--no-install", "wrangler", "whoami"]
        return [npx, "--no-install", "wrangler", "whoami"]
    return None


def _refresh_wrangler_oauth(timeout=60, env=None, runner=None):
    """Controlled `wrangler whoami` refresh (argv list, no shell string, scrubbed output)."""
    env = env if env is not None else os.environ
    cmd = _wrangler_command(env)
    if not cmd:
        raise RuntimeError("wrangler_cli_not_found")
    runner = runner or subprocess.run
    try:
        proc = runner(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                      timeout=timeout, check=False, shell=False)
    except subprocess.TimeoutExpired:
        raise RuntimeError("wrangler_oauth_refresh_timeout") from None
    except OSError as e:
        raise RuntimeError("wrangler_oauth_refresh_spawn_failed:" + type(e).__name__) from None
    rc = getattr(proc, "returncode", 1)
    if rc != 0:
        raw_err = getattr(proc, "stderr", b"") or b""
        if isinstance(raw_err, (bytes, bytearray)):
            err = raw_err.decode("utf-8", "replace")
        else:
            err = str(raw_err)
        raise RuntimeError(f"wrangler_oauth_refresh_failed_rc_{rc}:{scrub_secrets(err).strip()[:160]}")
    return True


class CloudflareKV:
    """Cloudflare KV REST backend.

    Auth priority: explicit token argument > CLOUDFLARE_API_TOKEN env var
    (recommended for unattended scheduling; least-privilege Workers KV token)
    > local wrangler OAuth (default.toml). When wrangler OAuth is used, an
    expired / near-expiry (<120s) expiration_time triggers one controlled
    `wrangler whoami` refresh before the request, and HTTP 401/403 triggers at
    most one refresh+retry for that request. API tokens never trigger OAuth
    refresh, and every raised message is scrubbed of credential values.
    """

    def __init__(self, namespace_id, account_id=None, token=None, timeout=30,
                 env=None, wrangler_config=None, oauth_refresher=None, now_fn=None):
        self.namespace_id = namespace_id
        self.timeout = timeout
        self._env = os.environ if env is None else env
        self._wrangler_config = wrangler_config
        self._oauth_refresher = oauth_refresher or _refresh_wrangler_oauth
        self._now_fn = now_fn or time.time
        self._secrets = set()
        self._auth_source = None
        self._oauth_expiration_time = None
        self.token = ""
        self.account_id = account_id or self._env.get("CLOUDFLARE_ACCOUNT_ID") or None
        self._init_auth(explicit_token=token)
        if not self.account_id:
            self.account_id = self._fetch_account_id()

    def _set_token(self, token, source):
        self.token = token
        self._auth_source = source
        if token:
            self._secrets.add(token)

    def _init_auth(self, explicit_token=None):
        if explicit_token:
            self._set_token(explicit_token, AUTH_SOURCE_EXPLICIT)
            return
        env_token = (self._env.get("CLOUDFLARE_API_TOKEN") or "").strip()
        if env_token:
            self._set_token(env_token, AUTH_SOURCE_ENV)
            return
        self._load_wrangler_oauth(allow_refresh=True)

    def _load_wrangler_oauth(self, allow_refresh=True):
        token, exp = _read_wrangler_oauth_config(self._wrangler_config)
        if allow_refresh and _oauth_token_needs_refresh(exp, self._now_fn()):
            self._refresh_oauth_once()
            token, exp = _read_wrangler_oauth_config(self._wrangler_config)
        self._set_token(token, AUTH_SOURCE_WRANGLER)
        self._oauth_expiration_time = exp

    def _refresh_oauth_once(self):
        try:
            self._oauth_refresher()
        except Exception as e:  # noqa: BLE001
            msg = scrub_secrets(f"{type(e).__name__}: {e}", self._secrets)
            raise RuntimeError("oauth_refresh_failed:" + msg) from None

    def _headers(self):
        return {"Authorization": "Bearer " + self.token}

    def _urlopen(self, request_factory):
        """urlopen with at-most-one OAuth refresh+retry on 401/403 (wrangler OAuth only)."""
        refreshed = False
        while True:
            req = request_factory()
            try:
                return urllib.request.urlopen(req, timeout=self.timeout)
            except urllib.error.HTTPError as e:
                if (not refreshed and e.code in (401, 403)
                        and self._auth_source == AUTH_SOURCE_WRANGLER):
                    refreshed = True
                    self._refresh_oauth_once()
                    self._load_wrangler_oauth(allow_refresh=False)
                    continue
                raise

    def _fetch_account_id(self):
        def factory():
            return urllib.request.Request(API_BASE + "/accounts", headers=self._headers())
        try:
            with self._urlopen(factory) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"cloudflare_account_fetch_failed_http_{e.code}") from None
        except RuntimeError:
            raise
        except Exception as e:  # noqa: BLE001
            raise RuntimeError("cloudflare_account_fetch_failed:" + type(e).__name__) from None
        accounts = data.get("result") or []
        if not accounts:
            raise RuntimeError("cloudflare_account_not_found")
        return accounts[0]["id"]

    def _value_url(self, key):
        return (API_BASE + "/accounts/" + self.account_id + "/storage/kv/namespaces/"
                + self.namespace_id + "/values/" + urllib.parse.quote(key, safe=""))

    def get(self, key):
        def factory():
            return urllib.request.Request(self._value_url(key), headers=self._headers())
        try:
            with self._urlopen(factory) as r:
                return r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise RuntimeError(f"kv_get_failed_http_{e.code}") from None
        except RuntimeError:
            raise
        except Exception as e:  # noqa: BLE001
            raise RuntimeError("kv_get_failed:" + scrub_secrets(
                f"{type(e).__name__}: {e}", self._secrets)) from None

    def put(self, key, value):
        data = value.encode("utf-8")

        def factory():
            return urllib.request.Request(self._value_url(key), data=data, method="PUT",
                                          headers=dict(self._headers(),
                                                       **{"Content-Type": "text/plain; charset=utf-8"}))
        try:
            with self._urlopen(factory) as r:
                body = r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"kv_put_failed_http_{e.code}") from None
        except RuntimeError:
            raise
        except Exception as e:  # noqa: BLE001
            raise RuntimeError("kv_put_failed:" + scrub_secrets(
                f"{type(e).__name__}: {e}", self._secrets)) from None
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


def _rollback_revoked_keys(active_obj, prev_obj, published_dir=None):
    """Union of revoked job keys that a rollback must keep enforced.

    Sources: the current active document (newest revocations), the previous
    document being restored, and the local revocations.json ledger when it
    exists. Returns (sorted_keys, max_revocations_version)."""
    keys = set()
    version = 0
    for doc in (active_obj, prev_obj):
        if not isinstance(doc, dict):
            continue
        revoked = doc.get("revoked_job_keys")
        if isinstance(revoked, list):
            for k in revoked:
                if isinstance(k, str) and k:
                    keys.add(k)
        try:
            version = max(version, int(doc.get("revocations_version") or 0))
        except (TypeError, ValueError):
            pass
    if published_dir:
        try:
            ledger = _read_json(os.path.join(published_dir, publish.REVOCATIONS_FILENAME), None)
        except Exception:  # noqa: BLE001 - unreadable local ledger must not block rollback
            ledger = None
        if isinstance(ledger, dict) and isinstance(ledger.get("revoked"), dict):
            for k in ledger.get("revoked").keys():
                if isinstance(k, str) and k:
                    keys.add(k)
            try:
                version = max(version, int(ledger.get("version") or 0))
            except (TypeError, ValueError):
                pass
    return sorted(keys), version


def _job_revocation_key(job):
    if not isinstance(job, dict):
        return ""
    emp, jid = job.get("employer_id"), job.get("source_job_id")
    if not isinstance(emp, str) or not emp or not isinstance(jid, str) or not jid:
        return ""
    return models.job_key(emp, jid)


def rollback(kv, active_key=ACTIVE_KEY, previous_key=PREVIOUS_KEY,
             manifest_key=MANIFEST_KEY, now=None, published_dir=None):
    """Restore the previous snapshot without resurrecting revoked jobs.

    Before writing remote-rn.active, the revoked_job_keys from the current
    active document, the previous document, and the local revocations.json
    ledger (when present) are unioned. Any previous job whose key is revoked
    is dropped, the revoked list/version are written back, and the manifest
    total / employer_count / revoked_count are recomputed."""
    prev_raw = kv.get(previous_key)
    prev = _parse_valid(prev_raw)
    if prev_raw is None:
        return {"ok": False, "action": "rollback", "error": "previous_missing"}
    if prev is None:
        return {"ok": False, "action": "rollback", "error": "previous_invalid"}
    dir_for_ledger = config.PUBLISHED_DIR if published_dir is None else published_dir
    old_raw = kv.get(active_key)
    old_valid = _parse_valid(old_raw) if old_raw else None
    # Read revoked keys from the current active document leniently: even a
    # partially corrupt active payload must never let a rollback resurrect a
    # revoked job. Only a dict with a list revoked_job_keys / numeric version
    # contributes keys (see _rollback_revoked_keys).
    old_loose = None
    if old_raw:
        try:
            parsed_old = json.loads(old_raw)
        except Exception:  # noqa: BLE001 - corrupt active must not block rollback
            parsed_old = None
        if isinstance(parsed_old, dict):
            old_loose = parsed_old
    revoked_keys, revoked_version = _rollback_revoked_keys(old_loose or old_valid, prev, dir_for_ledger)
    revoked_set = set(revoked_keys)
    prev_jobs = prev.get("jobs") or []
    kept_jobs = [j for j in prev_jobs if _job_revocation_key(j) not in revoked_set]
    dropped = len(prev_jobs) - len(kept_jobs)
    prev_revoked_sorted = sorted(prev.get("revoked_job_keys") or [])
    became_empty = len(kept_jobs) == 0 and prev.get("status") == "ok"
    changed = (
        dropped > 0
        or prev_revoked_sorted != revoked_keys
        or int(prev.get("revocations_version") or 0) != revoked_version
        or became_empty
    )
    if changed:
        payload = copy.deepcopy(prev)
        payload["jobs"] = kept_jobs
        payload["revoked_job_keys"] = revoked_keys
        payload["revocations_version"] = revoked_version
        if len(kept_jobs) == 0 and payload.get("status") == "ok":
            payload["status"] = "empty"
        errors = validate_sync_payload(payload)
        if errors:
            return {"ok": False, "action": "rollback",
                    "error": "rollback_payload_invalid:" + ",".join(errors)}
        body = canonical_json(payload)
        manifest_version = payload.get("version", "")
        manifest_generated = payload.get("generated_at", "")
        manifest_status = payload.get("status", "")
    else:
        body = prev_raw
        manifest_version = prev.get("version", "")
        manifest_generated = prev.get("generated_at", "")
        manifest_status = prev.get("status", "")
    kv.put(active_key, body)
    manifest = {
        "schema": SCHEMA,
        "version": manifest_version,
        "sha256": sha256_text(body),
        "bytes": len(body.encode("utf-8")),
        "generated_at": manifest_generated,
        "synced_at": now or now_iso(),
        "status": manifest_status,
        "total": len(kept_jobs),
        "employer_count": len({j.get("employer_id") for j in kept_jobs if isinstance(j, dict)}),
        "revoked_count": len(revoked_keys),
        "revoked_jobs_dropped": dropped,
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
            res = rollback(kv, args.active_key, args.previous_key, args.manifest_key,
                           published_dir=args.published_dir or config.PUBLISHED_DIR)
        else:
            kv = _make_kv(args)
            res = status(kv, args.active_key, args.manifest_key)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if res.get("ok") else 1
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": scrub_secrets(f"{type(e).__name__}: {e}")},
                         ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
