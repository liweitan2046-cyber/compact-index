# -*- coding: utf-8 -*-
"""M5.2 safe public snapshot sync tests (KV boundary, whitelist, rollback)."""
import copy
import datetime
import json
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

from tools.jobs import cloudflare_sync as sync_mod, config, models, publish
from tools.jobs.tests.helpers import T0, make_record, make_store


def _write_default_toml(path, token, expiration_iso=None):
    lines = ['oauth_token = "%s"' % token]
    if expiration_iso:
        lines.append('expiration_time = "%s"' % expiration_iso)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


class _FakeResp:
    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _http_error(code):
    return urllib.error.HTTPError("https://api.cloudflare.com/client/v4/x", code, "err", {}, None)


class CloudflareAuth(unittest.TestCase):
    """Offline tests for KV auth priority and wrangler OAuth refresh (no network)."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.toml = os.path.join(self._td.name, "default.toml")
        _write_default_toml(self.toml, "oauth-token-from-toml", "2099-01-01T00:00:00.000Z")

    def _kv(self, **kw):
        kw.setdefault("env", {})
        kw.setdefault("wrangler_config", self.toml)
        kw.setdefault("oauth_refresher", lambda: self.fail("unexpected oauth refresh"))
        return sync_mod.CloudflareKV("ns-test", **kw)

    def test_env_token_takes_priority_over_wrangler_toml(self):
        env = {"CLOUDFLARE_API_TOKEN": "cf-env-token-value", "CLOUDFLARE_ACCOUNT_ID": "acc-1"}
        kv = sync_mod.CloudflareKV("ns-test", env=env, wrangler_config=self.toml,
                                   oauth_refresher=lambda: self.fail("must not refresh"))
        self.assertEqual(kv.token, "cf-env-token-value")
        self.assertEqual(kv._auth_source, sync_mod.AUTH_SOURCE_ENV)
        self.assertEqual(kv.account_id, "acc-1")
        self.assertEqual(kv._headers(), {"Authorization": "Bearer cf-env-token-value"})

    def test_explicit_token_takes_priority_over_env_and_toml(self):
        env = {"CLOUDFLARE_API_TOKEN": "cf-env-token-value", "CLOUDFLARE_ACCOUNT_ID": "acc-1"}
        kv = sync_mod.CloudflareKV("ns-test", token="explicit-token-value", env=env,
                                   wrangler_config=self.toml,
                                   oauth_refresher=lambda: self.fail("must not refresh"))
        self.assertEqual(kv.token, "explicit-token-value")
        self.assertEqual(kv._auth_source, sync_mod.AUTH_SOURCE_EXPLICIT)

    def test_expired_oauth_expiration_triggers_one_refresh_and_reread(self):
        _write_default_toml(self.toml, "stale-oauth-token", "2020-01-01T00:00:00.000Z")
        calls = []

        def refresh():
            calls.append(1)
            _write_default_toml(self.toml, "fresh-oauth-token", "2099-01-01T00:00:00.000Z")

        kv = self._kv(account_id="acc-1", oauth_refresher=refresh)
        self.assertEqual(calls, [1])
        self.assertEqual(kv.token, "fresh-oauth-token")
        self.assertEqual(kv._auth_source, sync_mod.AUTH_SOURCE_WRANGLER)

    def test_oauth_expiring_within_120s_triggers_refresh(self):
        exp = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=30)
        iso = exp.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        _write_default_toml(self.toml, "near-expiry-token", iso)
        calls = []

        def refresh():
            calls.append(1)
            _write_default_toml(self.toml, "renewed-token", "2099-01-01T00:00:00.000Z")

        kv = self._kv(account_id="acc-1", oauth_refresher=refresh)
        self.assertEqual(calls, [1])
        self.assertEqual(kv.token, "renewed-token")

    def test_valid_oauth_expiration_does_not_refresh(self):
        kv = self._kv(account_id="acc-1")
        self.assertEqual(kv.token, "oauth-token-from-toml")
        self.assertEqual(kv._auth_source, sync_mod.AUTH_SOURCE_WRANGLER)

    def test_missing_expiration_time_does_not_proactively_refresh(self):
        _write_default_toml(self.toml, "token-without-expiry")
        kv = self._kv(account_id="acc-1")
        self.assertEqual(kv.token, "token-without-expiry")
        self.assertIsNone(kv._oauth_expiration_time)

    def test_wrangler_403_triggers_one_refresh_and_retry_succeeds(self):
        calls = []

        def refresh():
            calls.append(1)
            _write_default_toml(self.toml, "refreshed-token-2", "2099-01-01T00:00:00.000Z")

        kv = self._kv(account_id="acc-1", oauth_refresher=refresh)
        auth_headers = []

        def fake_urlopen(req, timeout=30):
            auth_headers.append(req.get_header("Authorization"))
            if len(auth_headers) == 1:
                raise _http_error(403)
            return _FakeResp(b'{"value":"ok"}')

        with mock.patch.object(sync_mod.urllib.request, "urlopen", side_effect=fake_urlopen):
            raw = kv.get("remote-rn.active")
        self.assertEqual(raw, '{"value":"ok"}')
        self.assertEqual(len(calls), 1)
        self.assertEqual(auth_headers,
                         ["Bearer oauth-token-from-toml", "Bearer refreshed-token-2"])

    def test_wrangler_401_on_put_refreshes_and_retries_once(self):
        calls = []

        def refresh():
            calls.append(1)
            _write_default_toml(self.toml, "refreshed-token-put", "2099-01-01T00:00:00.000Z")

        kv = self._kv(account_id="acc-1", oauth_refresher=refresh)
        auth_headers = []

        def fake_urlopen(req, timeout=30):
            auth_headers.append(req.get_header("Authorization"))
            if len(auth_headers) == 1:
                raise _http_error(401)
            return _FakeResp(b'{"success":true}')

        with mock.patch.object(sync_mod.urllib.request, "urlopen", side_effect=fake_urlopen):
            kv.put("remote-rn.active", '{"a":1}')
        self.assertEqual(len(calls), 1)
        self.assertEqual(auth_headers,
                         ["Bearer oauth-token-from-toml", "Bearer refreshed-token-put"])

    def test_wrangler_401_on_fetch_account_refreshes_and_retries_once(self):
        calls = []

        def refresh():
            calls.append(1)
            _write_default_toml(self.toml, "refreshed-account-token", "2099-01-01T00:00:00.000Z")

        attempts = []

        def fake_urlopen(req, timeout=30):
            attempts.append(req.get_header("Authorization"))
            if len(attempts) == 1:
                raise _http_error(401)
            return _FakeResp(json.dumps({"result": [{"id": "acc-from-api"}]}).encode("utf-8"))

        with mock.patch.object(sync_mod.urllib.request, "urlopen", side_effect=fake_urlopen):
            kv = self._kv(oauth_refresher=refresh)
        self.assertEqual(kv.account_id, "acc-from-api")
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[1], "Bearer refreshed-account-token")

    def test_wrangler_403_retries_at_most_once_per_request(self):
        calls = []

        def refresh():
            calls.append(1)
            _write_default_toml(self.toml, "refreshed-token-2", "2099-01-01T00:00:00.000Z")

        kv = self._kv(account_id="acc-1", oauth_refresher=refresh)
        attempts = []

        def fake_urlopen(req, timeout=30):
            attempts.append(req.get_header("Authorization"))
            raise _http_error(403)

        with mock.patch.object(sync_mod.urllib.request, "urlopen", side_effect=fake_urlopen):
            with self.assertRaises(RuntimeError) as ctx:
                kv.get("k")
        self.assertIn("kv_get_failed_http_403", str(ctx.exception))
        self.assertEqual(len(attempts), 2)
        self.assertEqual(len(calls), 1)

    def test_env_token_403_does_not_trigger_wrangler_refresh(self):
        env = {"CLOUDFLARE_API_TOKEN": "cf-env-token-value", "CLOUDFLARE_ACCOUNT_ID": "acc-1"}
        kv = sync_mod.CloudflareKV("ns-test", env=env, wrangler_config=self.toml,
                                   oauth_refresher=lambda: self.fail("must not refresh on API token"))
        attempts = []

        def fake_urlopen(req, timeout=30):
            attempts.append(req.get_header("Authorization"))
            raise _http_error(403)

        with mock.patch.object(sync_mod.urllib.request, "urlopen", side_effect=fake_urlopen):
            with self.assertRaises(RuntimeError) as ctx:
                kv.put("k", "v")
        self.assertIn("kv_put_failed_http_403", str(ctx.exception))
        self.assertEqual(attempts, ["Bearer cf-env-token-value"])

    def test_refresh_failure_error_is_scrubbed_no_token_plaintext(self):
        _write_default_toml(self.toml, "stale-secret-token", "2020-01-01T00:00:00.000Z")

        def refresh():
            raise RuntimeError(
                'wrangler failed: oauth_token = "stale-secret-token" '
                'Bearer super-secret-bearer refresh_token = "refresh-secret-value" '
                'CLOUDFLARE_API_TOKEN=cf-plain-token')

        with self.assertRaises(RuntimeError) as ctx:
            sync_mod.CloudflareKV("ns-test", account_id="acc-1", env={},
                                  wrangler_config=self.toml, oauth_refresher=refresh)
        msg = str(ctx.exception)
        self.assertIn("oauth_refresh_failed", msg)
        self.assertIn("[REDACTED]", msg)
        for secret in ("stale-secret-token", "super-secret-bearer",
                       "refresh-secret-value", "cf-plain-token"):
            self.assertNotIn(secret, msg)

    def test_scrub_secrets_redacts_env_bearer_and_oauth_values(self):
        raw = ('Authorization: Bearer abc.def-123 CLOUDFLARE_API_TOKEN=env-secret '
               'oauth_token = "oauth-secret" refresh_token = "refresh-secret"')
        out = sync_mod.scrub_secrets(raw, ["env-secret"])
        for secret in ("abc.def-123", "env-secret", "oauth-secret", "refresh-secret"):
            self.assertNotIn(secret, out)
        self.assertIn("[REDACTED]", out)

    def test_refresh_subprocess_is_shell_free_and_scrubbed(self):
        seen = {}

        class _Proc:
            returncode = 0
            stdout = b"ok"
            stderr = b""

        def runner(cmd, **kw):
            seen["cmd"] = cmd
            seen["kw"] = kw
            return _Proc()

        def fake_which(name, path=None):
            return r"C:\tools\wrangler.cmd" if name == "wrangler" else None

        with mock.patch.object(sync_mod.shutil, "which", side_effect=fake_which):
            ok = sync_mod._refresh_wrangler_oauth(env={"ComSpec": "cmd.exe"}, runner=runner)
        self.assertTrue(ok)
        self.assertEqual(seen["cmd"], ["cmd.exe", "/d", "/s", "/c", r"C:\tools\wrangler.cmd", "whoami"])
        self.assertIs(seen["kw"].get("shell"), False)
        self.assertEqual(seen["kw"].get("timeout"), 60)

        class _FailProc:
            returncode = 1
            stdout = b""
            stderr = b'failed Bearer secret-in-stderr oauth_token = "secret-in-file"'

        with mock.patch.object(sync_mod.shutil, "which", side_effect=fake_which):
            with self.assertRaises(RuntimeError) as ctx:
                sync_mod._refresh_wrangler_oauth(env={"ComSpec": "cmd.exe"},
                                                 runner=lambda cmd, **kw: _FailProc())
        msg = str(ctx.exception)
        for secret in ("secret-in-stderr", "secret-in-file"):
            self.assertNotIn(secret, msg)
        self.assertIn("wrangler_oauth_refresh_failed_rc_1", msg)

        with mock.patch.object(sync_mod.shutil, "which", return_value=None):
            with self.assertRaises(RuntimeError) as ctx2:
                sync_mod._refresh_wrangler_oauth(env={}, runner=runner)
        self.assertIn("wrangler_cli_not_found", str(ctx2.exception))


class SyncPayload(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name
        self.pub = os.path.join(self.root, "published")
        os.makedirs(self.pub)
        rec_ok = make_record(jid="1676761", lv=T0)
        rec_closed = make_record(jid="1699999", lv=T0, status="closed", valid_until="")
        self.store = make_store(rec_ok, rec_closed)
        res = publish.publish(self.store, now=models.parse_utc(T0), out_dir=self.pub)
        self.assertTrue(res["ok"], msg=res.get("errors"))

    def tearDown(self):
        self._td.cleanup()

    def test_build_payload_public_only_and_revoked_keys(self):
        payload = sync_mod.build_sync_payload(self.pub, now=models.parse_utc(T0))
        self.assertEqual(payload["schema"], sync_mod.SCHEMA)
        self.assertEqual(len(payload["jobs"]), 1)
        self.assertEqual(payload["jobs"][0]["source_job_id"], "1676761")
        self.assertEqual(payload["status"], "ok")
        self.assertIn("centene:1699999", payload["revoked_job_keys"])
        raw = json.dumps(payload, ensure_ascii=False)
        for forbidden in ("review_reason", "synthetic verified fixture", "evidence_path",
                          "verification_errors", "change_history", "allowed_hosts",
                          "research/rn-supply", "pending_reason_codes", "raw_text"):
            self.assertNotIn(forbidden, raw)
        self.assertEqual(sync_mod.validate_sync_payload(payload), [])

    def test_internal_field_in_published_file_aborts_sync(self):
        path = os.path.join(self.pub, publish.PUBLIC_FILENAME)
        data = json.load(open(path, encoding="utf-8"))
        data["jobs"][0]["review_reason"] = "internal note must never leave"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        with self.assertRaises(ValueError) as ctx:
            sync_mod.build_sync_payload(self.pub, now=models.parse_utc(T0))
        self.assertIn("forbidden", str(ctx.exception))

    def test_validate_rejects_forbidden_and_non_whitelist(self):
        payload = sync_mod.build_sync_payload(self.pub, now=models.parse_utc(T0))
        bad = copy.deepcopy(payload)
        bad["jobs"][0]["evidence_path"] = "research/x"
        errs = sync_mod.validate_sync_payload(bad)
        self.assertTrue(any("forbidden_fields" in e for e in errs), errs)
        bad2 = copy.deepcopy(payload)
        bad2["jobs"][0]["extra_unknown"] = "x"
        errs2 = sync_mod.validate_sync_payload(bad2)
        self.assertTrue(any("non_whitelist_fields" in e for e in errs2), errs2)
        bad3 = copy.deepcopy(payload)
        bad3["jobs"].append(copy.deepcopy(payload["jobs"][0]))
        self.assertTrue(any("duplicate_job" in e for e in sync_mod.validate_sync_payload(bad3)))
        bad4 = copy.deepcopy(payload)
        bad4["jobs"][0]["apply_url"] = "http://insecure.example/apply"
        self.assertTrue(any("non_https_url" in e for e in sync_mod.validate_sync_payload(bad4)))

    def test_sync_previous_rollback_roundtrip(self):
        kv = sync_mod.MemoryKV()
        p1 = sync_mod.build_sync_payload(self.pub, now=models.parse_utc(T0))
        r1 = sync_mod.sync_payload(p1, kv, synced_at=T0)
        self.assertTrue(r1["ok"])
        self.assertEqual(kv.get(sync_mod.PREVIOUS_KEY), None)
        active1 = json.loads(kv.get(sync_mod.ACTIVE_KEY))
        self.assertEqual(active1["version"], p1["version"])
        # second payload (newer timestamp) saves active1 -> previous
        p2 = copy.deepcopy(p1)
        p2["version"] = "sync-test-v2"
        p2["generated_at"] = "2026-12-18T02:00:00Z"
        r2 = sync_mod.sync_payload(p2, kv, synced_at="2026-12-18T02:00:00Z")
        self.assertTrue(r2["ok"])
        self.assertTrue(r2["manifest"]["previous_saved"])
        self.assertEqual(json.loads(kv.get(sync_mod.PREVIOUS_KEY))["version"], p1["version"])
        self.assertEqual(json.loads(kv.get(sync_mod.ACTIVE_KEY))["version"], "sync-test-v2")
        # rollback restores previous after validation
        rb = sync_mod.rollback(kv, now="2026-12-18T02:01:00Z", published_dir=self.pub)
        self.assertTrue(rb["ok"])
        self.assertEqual(json.loads(kv.get(sync_mod.ACTIVE_KEY))["version"], p1["version"])
        self.assertTrue(rb["manifest"]["rolled_back"])
        # rollback again would restore previous (which is p1 itself? previous stayed p1). status still valid
        st = sync_mod.status(kv)
        self.assertTrue(st["ok"])
        self.assertEqual(st["total"], 1)

    def _two_job_payload(self):
        p1 = sync_mod.build_sync_payload(self.pub, now=models.parse_utc(T0))
        first = copy.deepcopy(p1["jobs"][0])
        second = copy.deepcopy(first)
        second["source_job_id"] = "1688888"
        second["canonical_url"] = "https://jobs.centene.com/us/en/jobs/1688888/clinical-review-nurse/"
        second["apply_url"] = ("https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-TX/"
                               "Clinical-Review-Nurse_1688888/apply")
        second["title"] = "Clinical Review Nurse - Concurrent Review NICU II"
        p1["jobs"] = [first, second]
        p1["version"] = "sync-two-jobs"
        self.assertEqual(sync_mod.validate_sync_payload(p1), [])
        return p1

    def test_rollback_does_not_resurrect_revoked_jobs(self):
        kv = sync_mod.MemoryKV()
        p1 = self._two_job_payload()
        r1 = sync_mod.sync_payload(p1, kv, synced_at=T0)
        self.assertTrue(r1["ok"])
        # Newer payload revokes job B (removed from jobs + listed revoked).
        p2 = copy.deepcopy(p1)
        p2["version"] = "sync-v2"
        p2["generated_at"] = "2026-12-18T02:00:00Z"
        revoked_key = "centene:1688888"
        p2["jobs"] = [j for j in p2["jobs"] if j["source_job_id"] != "1688888"]
        p2["revoked_job_keys"] = sorted(set(p2["revoked_job_keys"]) | {revoked_key})
        p2["revocations_version"] = int(p2.get("revocations_version") or 0) + 1
        self.assertEqual(sync_mod.validate_sync_payload(p2), [])
        r2 = sync_mod.sync_payload(p2, kv, synced_at="2026-12-18T02:00:00Z")
        self.assertTrue(r2["ok"])
        # Rollback restores p1 as previous (it still contains job B) but must
        # union revoked keys from active + previous + local ledger and drop B.
        rb = sync_mod.rollback(kv, now="2026-12-18T02:01:00Z", published_dir=self.pub)
        self.assertTrue(rb["ok"])
        active = json.loads(kv.get(sync_mod.ACTIVE_KEY))
        self.assertEqual([j["source_job_id"] for j in active["jobs"]], ["1676761"])
        self.assertIn(revoked_key, active["revoked_job_keys"])
        self.assertEqual(active["revocations_version"], p2["revocations_version"])
        self.assertEqual(sync_mod.validate_sync_payload(active), [])
        self.assertEqual(rb["manifest"]["total"], 1)
        self.assertEqual(rb["manifest"]["employer_count"], 1)
        self.assertEqual(rb["manifest"]["revoked_count"], len(active["revoked_job_keys"]))
        self.assertEqual(rb["manifest"]["revoked_jobs_dropped"], 1)
        manifest = json.loads(kv.get(sync_mod.MANIFEST_KEY))
        self.assertEqual(manifest["total"], 1)
        self.assertEqual(manifest["revoked_jobs_dropped"], 1)
        st = sync_mod.status(kv)
        self.assertTrue(st["ok"])
        self.assertEqual(st["total"], 1)

    def test_rollback_reads_revoked_keys_from_corrupt_active(self):
        kv = sync_mod.MemoryKV()
        p1 = self._two_job_payload()
        self.assertTrue(sync_mod.sync_payload(p1, kv, synced_at=T0)["ok"])
        p2 = copy.deepcopy(p1)
        p2["version"] = "sync-v2"
        p2["generated_at"] = "2026-12-18T02:00:00Z"
        self.assertTrue(sync_mod.sync_payload(p2, kv, synced_at="2026-12-18T02:00:00Z")["ok"])
        # Active is now a corrupt document (fails validation, so _parse_valid
        # returns None) yet still a JSON object carrying revocations.
        revoked_key = "centene:1688888"
        corrupt = {
            "schema": "not-the-sync-schema",
            "version": "corrupt",
            "revocations_version": 9,
            "revoked_job_keys": [revoked_key],
            "jobs": "not-a-list",
        }
        kv.put(sync_mod.ACTIVE_KEY, json.dumps(corrupt))
        self.assertIsNone(sync_mod._parse_valid(kv.get(sync_mod.ACTIVE_KEY)))
        rb = sync_mod.rollback(kv, now="2026-12-18T02:01:00Z", published_dir=self.pub)
        self.assertTrue(rb["ok"], rb)
        active = json.loads(kv.get(sync_mod.ACTIVE_KEY))
        self.assertEqual([j["source_job_id"] for j in active["jobs"]], ["1676761"])
        self.assertIn(revoked_key, active["revoked_job_keys"])
        self.assertEqual(active["revocations_version"], 9)
        self.assertEqual(rb["manifest"]["revoked_jobs_dropped"], 1)
        self.assertEqual(rb["manifest"]["total"], 1)
        self.assertFalse(rb["manifest"]["replaced_valid"])
        # Non-list revoked_job_keys in a corrupt active is ignored, never
        # iterated character by character.
        kv.put(sync_mod.ACTIVE_KEY, json.dumps({
            "revoked_job_keys": "not-a-list", "revocations_version": 2,
        }))
        rb2 = sync_mod.rollback(kv, now="2026-12-18T02:02:00Z", published_dir=self.pub)
        self.assertTrue(rb2["ok"], rb2)
        active2 = json.loads(kv.get(sync_mod.ACTIVE_KEY))
        self.assertEqual(len(active2["jobs"]), 2)
        self.assertNotIn("o", active2["revoked_job_keys"])

    def test_rollback_all_jobs_revoked_marks_status_empty(self):
        kv = sync_mod.MemoryKV()
        p1 = self._two_job_payload()
        self.assertEqual(p1["status"], "ok")
        self.assertTrue(sync_mod.sync_payload(p1, kv, synced_at=T0)["ok"])
        p2 = copy.deepcopy(p1)
        p2["version"] = "sync-v2-revoke-all"
        p2["generated_at"] = "2026-12-18T02:00:00Z"
        keys = [sync_mod._job_revocation_key(j) for j in p2["jobs"]]
        p2["jobs"] = []
        p2["status"] = "empty"
        p2["revoked_job_keys"] = sorted(set(p2["revoked_job_keys"]) | set(keys))
        p2["revocations_version"] = int(p2.get("revocations_version") or 0) + 1
        self.assertEqual(sync_mod.validate_sync_payload(p2), [])
        self.assertTrue(sync_mod.sync_payload(p2, kv, synced_at="2026-12-18T02:00:00Z")["ok"])
        rb = sync_mod.rollback(kv, now="2026-12-18T02:01:00Z", published_dir=self.pub)
        self.assertTrue(rb["ok"], rb)
        active = json.loads(kv.get(sync_mod.ACTIVE_KEY))
        self.assertEqual(active["jobs"], [])
        self.assertEqual(active["status"], "empty")
        self.assertEqual(sync_mod.validate_sync_payload(active), [])
        self.assertEqual(rb["manifest"]["total"], 0)
        self.assertEqual(rb["manifest"]["status"], "empty")
        self.assertEqual(rb["manifest"]["revoked_jobs_dropped"], 2)
        self.assertNotEqual(kv.get(sync_mod.ACTIVE_KEY), kv.get(sync_mod.PREVIOUS_KEY))
        self.assertEqual(json.loads(kv.get(sync_mod.PREVIOUS_KEY))["status"], "ok")

    def test_rollback_honors_local_revocations_ledger(self):
        kv = sync_mod.MemoryKV()
        p1 = self._two_job_payload()
        self.assertTrue(sync_mod.sync_payload(p1, kv, synced_at=T0)["ok"])
        p2 = copy.deepcopy(p1)
        p2["version"] = "sync-v2-no-revocation-field"
        p2["generated_at"] = "2026-12-18T02:00:00Z"
        self.assertTrue(sync_mod.sync_payload(p2, kv, synced_at="2026-12-18T02:00:00Z")["ok"])
        # Local revocations.json marks job B closed after the rollback target
        # was built; active/previous payloads do not mention that key yet.
        ledger_path = os.path.join(self.pub, publish.REVOCATIONS_FILENAME)
        with open(ledger_path, encoding="utf-8") as fh:
            ledger = json.load(fh)
        ledger.setdefault("revoked", {})["centene:1688888"] = {
            "at": "2026-12-19T00:00:00Z", "status": "closed", "reason": "test_rollback",
        }
        ledger["version"] = int(ledger.get("version") or 0) + 1
        with open(ledger_path, "w", encoding="utf-8") as fh:
            json.dump(ledger, fh)
        rb = sync_mod.rollback(kv, now="2026-12-19T00:01:00Z", published_dir=self.pub)
        self.assertTrue(rb["ok"])
        active = json.loads(kv.get(sync_mod.ACTIVE_KEY))
        self.assertEqual([j["source_job_id"] for j in active["jobs"]], ["1676761"])
        self.assertIn("centene:1688888", active["revoked_job_keys"])
        self.assertEqual(rb["manifest"]["total"], 1)
        self.assertEqual(rb["manifest"]["revoked_jobs_dropped"], 1)

    def test_rollback_refuses_missing_or_corrupt_previous(self):
        kv = sync_mod.MemoryKV()
        r = sync_mod.rollback(kv, published_dir=self.pub)
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "previous_missing")
        kv.put(sync_mod.PREVIOUS_KEY, "{not valid json")
        r2 = sync_mod.rollback(kv, published_dir=self.pub)
        self.assertFalse(r2["ok"])
        self.assertEqual(r2["error"], "previous_invalid")

    def test_corrupt_active_does_not_replace_good_previous(self):
        kv = sync_mod.MemoryKV()
        p1 = sync_mod.build_sync_payload(self.pub, now=models.parse_utc(T0))
        sync_mod.sync_payload(p1, kv, synced_at=T0)
        p2 = copy.deepcopy(p1)
        p2["version"] = "sync-v2"
        sync_mod.sync_payload(p2, kv, synced_at=T0)
        prev_before = kv.get(sync_mod.PREVIOUS_KEY)
        # corrupt active then sync a new valid payload: previous should keep the last valid active (p2)
        kv.put(sync_mod.ACTIVE_KEY, "corrupt")
        p3 = copy.deepcopy(p1)
        p3["version"] = "sync-v3"
        sync_mod.sync_payload(p3, kv, synced_at=T0)
        self.assertEqual(json.loads(kv.get(sync_mod.ACTIVE_KEY))["version"], "sync-v3")
        # previous remains a valid document (not corrupt)
        self.assertEqual(sync_mod.validate_sync_payload(json.loads(kv.get(sync_mod.PREVIOUS_KEY))), [])
        self.assertNotEqual(kv.get(sync_mod.PREVIOUS_KEY), "corrupt")
        # corrupt previous itself was never introduced
        self.assertTrue(prev_before)

    def test_file_kv_backend_roundtrip(self):
        path = os.path.join(self.root, "kv.json")
        kv = sync_mod.FileKV(path)
        p1 = sync_mod.build_sync_payload(self.pub, now=models.parse_utc(T0))
        sync_mod.sync_payload(p1, kv, synced_at=T0)
        kv2 = sync_mod.FileKV(path)
        self.assertEqual(sync_mod.status(kv2)["total"], 1)


if __name__ == "__main__":
    unittest.main()
