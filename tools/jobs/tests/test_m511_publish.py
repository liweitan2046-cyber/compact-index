# -*- coding: utf-8 -*-
"""M5.1.1 P0-01 / P0-02 tests: publish consistency (live state enforcement,
revocation ledger, fail-safe) and safe rollback.

Every test uses isolated temporary directories; no real store / published /
snapshot / evidence files are read or modified.
"""
import hashlib
import json
import os
import tempfile
import unittest
from datetime import timedelta
from unittest import mock

from tools.jobs import build_public, config, models, publish, public_api, store as store_mod
from tools.jobs.tests.helpers import T0, iso_after, make_record, make_store


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


class PublishBase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = self._td.name
        self.data_root = os.path.join(self.root, "data")
        self.store_path = os.path.join(self.data_root, "store", "jobs.json")
        self.pub_dir = os.path.join(self.data_root, "published")
        self.reviews_path = os.path.join(self.data_root, "audit", "reviews.jsonl")
        os.makedirs(os.path.dirname(self.store_path), exist_ok=True)
        os.makedirs(self.pub_dir, exist_ok=True)
        os.makedirs(os.path.dirname(self.reviews_path), exist_ok=True)
        self.cfg = config.load_config()
        self.now = models.parse_utc(T0)
        self.ttl = self.cfg.get("verification_ttl_hours", 48)

    def key(self, jid, emp="centene"):
        return models.job_key(emp, str(jid))

    def records(self, n, start=1001, **kw):
        return [make_record(jid=str(start + i), lv=T0, **kw) for i in range(n)]

    def write_store(self, store, path=None):
        p = path or self.store_path
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(store, fh, ensure_ascii=False)

    def publish_store(self, store, now=None, out_dir=None, store_path=None, **kw):
        now_dt = now or self.now
        self.write_store(store)
        return publish.publish(store, now=now_dt, out_dir=out_dir or self.pub_dir, cfg=self.cfg,
                               generated_at=models.iso(now_dt),
                               store_path=store_path or self.store_path, **kw)

    def api(self, now=None, out_dir=None, **kw):
        return public_api.public_response(out_dir=out_dir or self.pub_dir,
                                          now=now or self.now, cfg=self.cfg, **kw)

    def read_pub(self, out_dir=None):
        with open(os.path.join(out_dir or self.pub_dir, publish.PUBLIC_FILENAME), encoding="utf-8") as fh:
            return json.load(fh)

    def keys_of(self, payload):
        return {models.job_key(j["employer_id"], j["source_job_id"]) for j in payload["jobs"]}

    def close(self, store, jid):
        store["records"][self.key(jid)]["status"] = "closed"
        self.write_store(store)


class P0_01_PublishConsistency(PublishBase):
    def test_A01_close_one_withdraws_immediately_without_rebuild(self):
        store = make_store(*self.records(3))
        res = self.publish_store(store)
        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(res["payload"]["total"], 3)
        self.assertEqual(self.read_pub()["total"], 3)
        # close one job in the authoritative store, do NOT rebuild
        self.close(store, 1001)
        code, headers, payload = self.api()
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 2)
        self.assertEqual(payload["status"], "ok")
        self.assertNotIn(self.key(1001), self.keys_of(payload))
        self.assertIn(self.key(1002), self.keys_of(payload))
        self.assertIn("must-revalidate", headers["Cache-Control"])
        # the snapshot file itself was not rebuilt, proving read-time enforcement
        self.assertEqual(self.read_pub()["total"], 3)

    def test_A02_close_all_returns_empty_zero(self):
        store = make_store(*self.records(3))
        self.publish_store(store)
        for jid in (1001, 1002, 1003):
            store["records"][self.key(jid)]["status"] = "closed"
        self.write_store(store)
        code, headers, payload = self.api()
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["status"], "empty")
        self.assertEqual(payload["jobs"], [])
        self.assertEqual(payload["employer_count"], 0)
        self.assertIn("max-age=0", headers["Cache-Control"])
        # rebuilding also yields 0
        res = self.publish_store(store)
        self.assertTrue(res["ok"])
        self.assertEqual(res["payload"]["total"], 0)
        self.assertEqual(self.read_pub()["status"], "empty")

    def test_A03_admin_state_change_auto_syncs_published(self):
        store = make_store(*self.records(2))
        bundle_dir = os.path.join(self.root, "bundle")
        with mock.patch.object(config, "STORE_PATH", self.store_path), \
             mock.patch.object(config, "PUBLISHED_DIR", self.pub_dir), \
             mock.patch.object(config, "REVIEWS_PATH", self.reviews_path), \
             mock.patch.object(build_public, "DEFAULT_BUNDLE", bundle_dir):
            store_mod.save_store(store)
            res = build_public.sync_after_state_change(now=self.now, reason="manual_seed")
            self.assertTrue(res["ok"], msg=res)
            self.assertEqual(self.read_pub()["total"], 2)
            # manual close through the same path admin.py uses, then auto sync
            ok, msg, _rec = store_mod.manual_action(store, self.key(1001), "close",
                                                    "closed by operator", now=self.now, cfg=self.cfg)
            self.assertTrue(ok, msg=msg)
            store_mod.save_store(store)
            res2 = build_public.sync_after_state_change(now=self.now, reason="manual_close")
            self.assertTrue(res2["ok"], msg=res2)
            self.assertEqual(self.read_pub()["total"], 1)
            self.assertTrue(os.path.exists(os.path.join(self.pub_dir, publish.STATE_LINK_FILENAME)))
            ledger, err = publish.load_revocations(self.pub_dir)
            self.assertIsNone(err)
            self.assertIn(self.key(1001), ledger["revoked"])
        code, _h, payload = self.api()
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 1)
        self.assertNotIn(self.key(1001), self.keys_of(payload))

    def test_A03b_sync_refuses_data_root_mismatch(self):
        other_pub = os.path.join(self.root, "other_root", "published")
        os.makedirs(other_pub, exist_ok=True)
        store = make_store(*self.records(2))
        self.write_store(store)
        with mock.patch.object(config, "STORE_PATH", self.store_path), \
             mock.patch.object(config, "PUBLISHED_DIR", other_pub):
            res = build_public.sync_after_state_change(now=self.now, reason="mismatch_test")
            self.assertFalse(res["ok"])
            self.assertEqual(res["error"], "data_root_mismatch")
            self.assertFalse(os.path.exists(os.path.join(other_pub, publish.PUBLIC_FILENAME)))

    def test_A04_repeated_close_no_duplicate_ledger_or_count(self):
        store = make_store(*self.records(2))
        self.publish_store(store)
        self.close(store, 1001)
        led1, changed1 = publish.update_revocations(self.pub_dir, store, now=self.now, reason="close")
        self.assertTrue(changed1)
        self.assertEqual(len(led1["revoked"]), 1)
        self.assertIn(self.key(1001), led1["revoked"])
        v1 = led1["version"]
        later = self.now + timedelta(seconds=30)
        led2, changed2 = publish.update_revocations(self.pub_dir, store, now=later, reason="close_again")
        self.assertFalse(changed2)
        self.assertEqual(led2["version"], v1)
        self.assertEqual(len(led2["revoked"]), 1)
        # repeated publish does not duplicate ledger entries or distort counts
        for _ in range(2):
            res = self.publish_store(store)
            self.assertTrue(res["ok"])
            self.assertEqual(res["payload"]["total"], 1)
        ledger, err = publish.load_revocations(self.pub_dir)
        self.assertIsNone(err)
        self.assertEqual(len(ledger["revoked"]), 1)
        self.assertEqual(ledger["version"], v1)
        code, _h, payload = self.api()
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 1)

    def test_A05a_corrupt_store_fails_safe_unavailable(self):
        store = make_store(*self.records(3))
        self.publish_store(store)
        with open(self.store_path, "w", encoding="utf-8") as fh:
            fh.write("{not valid json")
        code, headers, payload = self.api()
        self.assertEqual(code, 503)
        self.assertEqual(payload["status"], "unavailable")
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["jobs"], [])
        self.assertEqual(headers["Cache-Control"], "no-store")
        os.remove(self.store_path)
        code2, headers2, payload2 = self.api()
        self.assertEqual(code2, 503)
        self.assertEqual(payload2["total"], 0)
        self.assertEqual(headers2["Cache-Control"], "no-store")

    def test_A05b_corrupt_ledger_still_filters_closed(self):
        store = make_store(*self.records(3))
        self.publish_store(store)
        self.close(store, 1001)
        with open(os.path.join(self.pub_dir, publish.REVOCATIONS_FILENAME), "w", encoding="utf-8") as fh:
            fh.write("<<<corrupt>>>")
        code, headers, payload = self.api()
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 2)
        self.assertEqual(payload["status"], "degraded")
        self.assertNotIn(self.key(1001), self.keys_of(payload))
        self.assertIn("must-revalidate", headers["Cache-Control"])

    def test_A05c_corrupt_state_link_fails_safe(self):
        store = make_store(*self.records(2))
        self.publish_store(store)
        with open(os.path.join(self.pub_dir, publish.STATE_LINK_FILENAME), "w", encoding="utf-8") as fh:
            fh.write("{broken")
        code, headers, payload = self.api()
        self.assertEqual(code, 503)
        self.assertEqual(payload["status"], "unavailable")
        self.assertEqual(payload["total"], 0)
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_A05d_build_failure_cannot_revive_closed_job(self):
        store = make_store(*self.records(3))
        self.publish_store(store)
        self.close(store, 1001)
        before_hash = sha256_file(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME))
        with mock.patch.object(publish, "build_public_payload", side_effect=RuntimeError("build boom")):
            with self.assertRaises(RuntimeError):
                self.publish_store(store)
        # published snapshot file is untouched, no candidate left behind
        self.assertEqual(before_hash, sha256_file(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME)))
        self.assertFalse(os.path.exists(os.path.join(self.pub_dir, publish.CANDIDATE_FILENAME)))
        # read path still withdraws the closed job from the old snapshot
        code, _h, payload = self.api()
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 2)
        self.assertNotIn(self.key(1001), self.keys_of(payload))
        # invalid candidate validation failure also keeps old file
        with mock.patch.object(publish, "validate_payload", return_value=["forced_invalid"]):
            res = self.publish_store(store)
            self.assertFalse(res["ok"])
            self.assertIn("forced_invalid", res["errors"])
        self.assertEqual(self.read_pub()["total"], 3)
        code2, _h2, payload2 = self.api()
        self.assertEqual(payload2["total"], 2)

    def test_A06_reverified_job_restores_with_ledger_record(self):
        store = make_store(*self.records(3))
        self.publish_store(store)
        self.close(store, 1001)
        res_closed = self.publish_store(store)
        self.assertEqual(res_closed["payload"]["total"], 2)
        ledger, _err = publish.load_revocations(self.pub_dir)
        self.assertIn(self.key(1001), ledger["revoked"])
        v_before = ledger["version"]
        # successful re-verification with a newer last_verified_at
        rec = store["records"][self.key(1001)]
        rec["status"] = "verified"
        rec["last_verified_at"] = iso_after(T0, hours=1)
        rec["valid_until"] = models.compute_valid_until(rec["last_verified_at"], "", self.ttl)
        rec["identity_match"] = True
        rec["application_available"] = True
        now2 = models.parse_utc(iso_after(T0, hours=1))
        res_restored = self.publish_store(store, now=now2)
        self.assertTrue(res_restored["ok"])
        self.assertEqual(res_restored["payload"]["total"], 3)
        ledger2, _err2 = publish.load_revocations(self.pub_dir)
        self.assertNotIn(self.key(1001), ledger2["revoked"])
        self.assertIn(self.key(1001), ledger2["restored"])
        self.assertEqual(ledger2["restored"][self.key(1001)]["reason"], "reverified_after_revoke")
        self.assertGreater(ledger2["version"], v_before)
        code, _h, payload = self.api(now=now2)
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 3)
        self.assertIn(self.key(1001), self.keys_of(payload))

    def test_A07a_manual_confirm_blocked_by_hard_rules(self):
        recs = [
            make_record(jid="3001", lv=T0, status="pending", valid_until="",
                        identity_match=True, application_available=False),
            make_record(jid="3002", lv=T0, status="pending", valid_until="",
                        identity_match=False, application_available=True),
            make_record(jid="3003", lv=iso_after(T0, hours=-49), status="verified"),
            make_record(jid="3004", lv=T0, status="closed"),
        ]
        store = make_store(*recs)
        cases = [
            ("3001", "hard_rule_application_unavailable"),
            ("3002", "hard_rule_missing_identity"),
            ("3003", "hard_rule_expired"),
            ("3004", "hard_rule_closed_or_rejected"),
        ]
        with mock.patch.object(config, "REVIEWS_PATH", self.reviews_path):
            for jid, expected in cases:
                ok, msg, rec = store_mod.manual_action(store, self.key(jid), "confirm",
                                                       "operator tries to force public", now=self.now, cfg=self.cfg)
                self.assertFalse(ok, msg=f"{jid} unexpectedly confirmed")
                self.assertEqual(msg, expected)
                self.assertNotEqual(models.effective_status(rec, self.now), "verified")
        self.publish_store(store)
        code, _h, payload = self.api()
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["status"], "empty")

    def test_A07b_manual_confirm_cannot_bypass_official_closed(self):
        rec = make_record(jid="3010", lv=T0, status="pending", valid_until="")
        rec["evaluation_details"] = {"official": {"explicit_closed": True, "expired_official": False},
                                     "apply": {}}
        store = make_store(rec)
        with mock.patch.object(config, "REVIEWS_PATH", self.reviews_path):
            ok, msg, _r = store_mod.manual_action(store, self.key(3010), "confirm",
                                                  "official says closed", now=self.now, cfg=self.cfg)
        self.assertFalse(ok)
        self.assertEqual(msg, "hard_rule_official_closed")
        self.assertEqual(store["records"][self.key(3010)]["status"], "pending")
        res = self.publish_store(store)
        self.assertEqual(res["payload"]["total"], 0)

    def test_A08_api_and_bundle_consistent_no_internal_leak(self):
        store = make_store(*self.records(2))
        self.publish_store(store)
        self.close(store, 1001)
        code, _h, payload = self.api()
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 1)
        bundle = os.path.join(self.root, "bundle")
        with mock.patch.object(config, "STORE_PATH", self.store_path), \
             mock.patch.object(config, "PUBLISHED_DIR", self.pub_dir):
            res = build_public.build_bundle(out_dir=bundle, now=self.now, cfg=self.cfg)
        self.assertTrue(res["ok"], msg=res)
        with open(os.path.join(bundle, "api", "jobs", "remote-rn"), encoding="utf-8") as fh:
            snap = json.load(fh)
        self.assertEqual(snap["total"], 1)
        self.assertEqual(self.keys_of(snap), self.keys_of(payload))
        self.assertEqual(snap["total"], res["manifest"]["total"])
        raw = json.dumps(snap, ensure_ascii=False)
        for bad in ("review_reason", "evidence_path", "verification_errors", "change_history",
                    "pending_reason", "operator", "allowed_hosts"):
            self.assertNotIn(bad, raw)
        allowed = set(self.cfg["public_fields"])
        for j in snap["jobs"]:
            self.assertEqual(set(j.keys()), allowed)
        headers = open(os.path.join(bundle, "_headers"), encoding="utf-8").read()
        self.assertIn("Cache-Control: no-store, must-revalidate", headers)


class P0_02_SafeRollback(PublishBase):
    def _seed_two_versions(self, n=3):
        """Publish version 1 (all n verified), then a second publish so
        previous.json holds the n-job snapshot."""
        store = make_store(*self.records(n))
        self.assertTrue(self.publish_store(store)["ok"])
        self.assertTrue(self.publish_store(store)["ok"])
        self.assertEqual(self.read_pub()["total"], n)
        with open(os.path.join(self.pub_dir, publish.PREVIOUS_FILENAME), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["total"], n)
        return store

    def test_B01_rollback_after_all_closed_yields_zero(self):
        store = self._seed_two_versions(3)
        for jid in (1001, 1002, 1003):
            store["records"][self.key(jid)]["status"] = "closed"
        self.write_store(store)
        res_pub = self.publish_store(store)
        self.assertEqual(res_pub["payload"]["total"], 0)
        res = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=self.now)
        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(res["payload"]["total"], 0)
        self.assertEqual(res["payload"]["status"], "empty")
        self.assertEqual(res["payload"]["jobs"], [])
        self.assertEqual(res["entry"]["restored_total"], 0)
        self.assertEqual(res["entry"]["target_total"], 3)
        self.assertEqual(len(res["filtered"]), 3)
        self.assertTrue(res["entry"]["live_store_checked"])
        self.assertEqual(self.read_pub()["total"], 0)
        code, _h, payload = self.api()
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 0)

    def test_B02_rollback_filters_closed_jobs(self):
        store = self._seed_two_versions(6)
        for jid in (1001, 1002, 1003, 1004, 1005):
            store["records"][self.key(jid)]["status"] = "closed"
        self.write_store(store)
        res_pub = self.publish_store(store)
        self.assertEqual(res_pub["payload"]["total"], 1)
        res = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=self.now)
        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(res["payload"]["total"], 1)
        self.assertEqual(self.keys_of(res["payload"]), {self.key(1006)})
        self.assertEqual(res["payload"]["employer_count"], 1)
        self.assertEqual(len(res["filtered"]), 5)
        self.assertTrue(all(f["reason"] == "live_status_closed" for f in res["filtered"]))

    def test_B03_rollback_filters_expired_target_jobs(self):
        rec_a = make_record(jid="1001", lv=T0)
        rec_b = make_record(jid="1002", lv=T0, expires_at=iso_after(T0, hours=1))
        store = make_store(rec_a, rec_b)
        self.assertTrue(self.publish_store(store)["ok"])
        self.assertEqual(self.read_pub()["total"], 2)
        now2 = models.parse_utc(iso_after(T0, hours=2))
        res_pub = self.publish_store(store, now=now2)
        self.assertEqual(res_pub["payload"]["total"], 1)
        with open(os.path.join(self.pub_dir, publish.PREVIOUS_FILENAME), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["total"], 2)
        res = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=now2)
        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(res["payload"]["total"], 1)
        self.assertEqual(self.keys_of(res["payload"]), {self.key(1001)})
        self.assertEqual([f["job_key"] for f in res["filtered"]], [self.key(1002)])
        self.assertEqual(res["filtered"][0]["reason"], "live_status_expired")

    def test_B04_rollback_filters_ledger_revoked_jobs(self):
        store = self._seed_two_versions(2)
        # manual revocation recorded in the ledger after the last verification
        rev_at = iso_after(T0, minutes=1)
        ledger = {"version": 1, "updated_at": rev_at,
                  "revoked": {self.key(1001): {"at": rev_at, "status": "closed", "reason": "manual_revoke"}},
                  "restored": {}}
        with open(os.path.join(self.pub_dir, publish.REVOCATIONS_FILENAME), "w", encoding="utf-8") as fh:
            json.dump(ledger, fh)
        now2 = models.parse_utc(iso_after(T0, minutes=2))
        res = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=now2)
        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(res["payload"]["total"], 1)
        self.assertEqual(self.keys_of(res["payload"]), {self.key(1002)})
        reasons = {f["job_key"]: f["reason"] for f in res["filtered"]}
        self.assertEqual(reasons.get(self.key(1001)), "revoked_in_ledger")

    def test_B05_rollback_filters_pending_jobs(self):
        store = self._seed_two_versions(2)
        store["records"][self.key(1001)]["status"] = "pending"
        self.write_store(store)
        res = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=self.now)
        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(res["payload"]["total"], 1)
        self.assertEqual(self.keys_of(res["payload"]), {self.key(1002)})
        reasons = {f["job_key"]: f["reason"] for f in res["filtered"]}
        self.assertEqual(reasons.get(self.key(1001)), "live_status_pending")

    def test_B06_rollback_filters_application_unavailable_jobs(self):
        store = self._seed_two_versions(2)
        store["records"][self.key(1001)]["application_available"] = False
        self.write_store(store)
        res = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=self.now)
        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(res["payload"]["total"], 1)
        self.assertEqual(self.keys_of(res["payload"]), {self.key(1002)})
        entry = [f for f in res["filtered"] if f["job_key"] == self.key(1001)][0]
        self.assertEqual(entry["reason"], "field_compliance")
        self.assertIn("cross:verified_without_application", entry["errors"])

    def test_B07a_rollback_corrupt_previous_keeps_current(self):
        store = self._seed_two_versions(2)
        # current version is the safe 2-job snapshot; corrupt previous.json
        cur = os.path.join(self.pub_dir, publish.PUBLIC_FILENAME)
        h_before = sha256_file(cur)
        with open(os.path.join(self.pub_dir, publish.PREVIOUS_FILENAME), "w", encoding="utf-8") as fh:
            fh.write("{corrupt")
        res = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=self.now)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "previous_corrupt")
        self.assertEqual(sha256_file(cur), h_before)
        self.assertEqual(self.read_pub()["total"], 2)
        log_path = os.path.join(self.pub_dir, publish.ROLLBACK_LOG)
        self.assertFalse(os.path.exists(log_path) and os.path.getsize(log_path) > 0)

    def test_B07b_rollback_invalid_previous_keeps_current(self):
        self._seed_two_versions(2)
        cur = os.path.join(self.pub_dir, publish.PUBLIC_FILENAME)
        h_before = sha256_file(cur)
        with open(os.path.join(self.pub_dir, publish.PREVIOUS_FILENAME), "w", encoding="utf-8") as fh:
            json.dump({"generated_at": T0, "status": "ok", "total": 99, "employer_count": 1, "jobs": []}, fh)
        res = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=self.now)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "previous_invalid")
        self.assertTrue(res.get("errors"))
        self.assertEqual(sha256_file(cur), h_before)
        self.assertEqual(self.read_pub()["total"], 2)

    def test_B08_consecutive_rollbacks_never_reintroduce_invalid(self):
        store = self._seed_two_versions(3)
        store["records"][self.key(1001)]["status"] = "closed"
        store["records"][self.key(1002)]["status"] = "closed"
        self.write_store(store)
        res_pub = self.publish_store(store)
        self.assertEqual(res_pub["payload"]["total"], 1)
        r1 = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=self.now)
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["payload"]["total"], 1)
        self.assertEqual(self.keys_of(r1["payload"]), {self.key(1003)})
        r2 = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=self.now)
        self.assertTrue(r2["ok"])
        self.assertEqual(r2["payload"]["total"], 1)
        self.assertEqual(self.keys_of(r2["payload"]), {self.key(1003)})
        with open(os.path.join(self.pub_dir, publish.ROLLBACK_LOG), encoding="utf-8") as fh:
            entries = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(entries), 2)
        self.assertTrue(all(e["restored_total"] == 1 for e in entries))
        self.assertTrue(all(self.key(1001) not in e["restored_keys"] for e in entries))

    def test_B09_rollback_log_is_traceable(self):
        store = self._seed_two_versions(2)
        store["records"][self.key(1001)]["status"] = "closed"
        self.write_store(store)
        self.publish_store(store)
        res = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=self.now)
        self.assertTrue(res["ok"], msg=res)
        log_path = os.path.join(self.pub_dir, publish.ROLLBACK_LOG)
        self.assertTrue(os.path.exists(log_path))
        with open(log_path, encoding="utf-8") as fh:
            entries = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(entries), 1)
        e = entries[0]
        for field in ("at", "action", "target_previous_generated_at", "target_total",
                      "before_generated_at", "before_total", "restored_total",
                      "restored_employer_count", "restored_keys", "filtered",
                      "live_store_checked", "store_path", "sha256"):
            self.assertIn(field, e)
        self.assertEqual(e["action"], "rollback")
        self.assertEqual(e["restored_total"], 1)
        self.assertEqual(e["restored_keys"], [self.key(1002)])
        self.assertEqual(e["live_store_checked"], True)
        self.assertEqual(e["sha256"], sha256_file(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME)))
        self.assertEqual(res["entry"]["sha256"], e["sha256"])
        with open(os.path.join(self.pub_dir, publish.MANIFEST_FILENAME), encoding="utf-8") as fh:
            manifest = json.load(fh)
        self.assertTrue(manifest.get("rollback"))
        self.assertEqual(manifest["total"], 1)

    def test_B10_rollback_does_not_touch_snapshots_or_evidence(self):
        self._seed_two_versions(2)
        snap_dir = os.path.join(self.root, "research", "snapshots")
        ev_dir = os.path.join(self.root, "research", "evidence")
        os.makedirs(snap_dir, exist_ok=True)
        os.makedirs(ev_dir, exist_ok=True)
        snap_file = os.path.join(snap_dir, "2026-12-18-m51.json")
        ev_file = os.path.join(ev_dir, "official.html")
        with open(snap_file, "w", encoding="utf-8") as fh:
            fh.write('{"immutable": true}')
        with open(ev_file, "w", encoding="utf-8") as fh:
            fh.write("<html>original evidence</html>")
        sentinel = os.path.join(self.pub_dir, "keep-me.txt")
        with open(sentinel, "w", encoding="utf-8") as fh:
            fh.write("keep")
        before = {p: sha256_file(p) for p in (snap_file, ev_file, sentinel)}
        res = publish.rollback(out_dir=self.pub_dir, cfg=self.cfg, now=self.now)
        self.assertTrue(res["ok"], msg=res)
        for p, h in before.items():
            self.assertTrue(os.path.exists(p), msg=p)
            self.assertEqual(sha256_file(p), h, msg=p)
        self.assertTrue(os.path.exists(os.path.join(self.pub_dir, "before-rollback.json")))

    def test_B11_legacy_isolated_rollback_filters_expired(self):
        out = os.path.join(self.root, "legacy", "published")
        os.makedirs(out, exist_ok=True)
        rec_a = make_record(jid="1001", lv=T0)
        rec_b = make_record(jid="1002", lv=T0, expires_at=iso_after(T0, hours=1))
        store = make_store(rec_a, rec_b)
        self.assertTrue(publish.publish(store, now=self.now, out_dir=out, cfg=self.cfg,
                                        generated_at=T0)["ok"])
        now2 = models.parse_utc(iso_after(T0, hours=2))
        res_pub = publish.publish(store, now=now2, out_dir=out, cfg=self.cfg,
                                  generated_at=iso_after(T0, hours=2))
        self.assertEqual(res_pub["payload"]["total"], 1)
        res = publish.rollback(out_dir=out, cfg=self.cfg, now=now2)
        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(res["payload"]["total"], 1)
        self.assertEqual(self.keys_of(res["payload"]), {self.key(1001)})
        reasons = {f["job_key"]: f["reason"] for f in res["filtered"]}
        self.assertEqual(reasons.get(self.key(1002)), "expired_valid_until")
        self.assertFalse(res["entry"]["live_store_checked"])


if __name__ == "__main__":
    unittest.main()
