# -*- coding: utf-8 -*-
"""M5.2 safe public snapshot sync tests (KV boundary, whitelist, rollback)."""
import copy
import json
import os
import tempfile
import unittest

from tools.jobs import cloudflare_sync as sync_mod, config, models, publish
from tools.jobs.tests.helpers import T0, make_record, make_store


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
        rb = sync_mod.rollback(kv, now="2026-12-18T02:01:00Z")
        self.assertTrue(rb["ok"])
        self.assertEqual(json.loads(kv.get(sync_mod.ACTIVE_KEY))["version"], p1["version"])
        self.assertTrue(rb["manifest"]["rolled_back"])
        # rollback again would restore previous (which is p1 itself? previous stayed p1). status still valid
        st = sync_mod.status(kv)
        self.assertTrue(st["ok"])
        self.assertEqual(st["total"], 1)

    def test_rollback_refuses_missing_or_corrupt_previous(self):
        kv = sync_mod.MemoryKV()
        r = sync_mod.rollback(kv)
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "previous_missing")
        kv.put(sync_mod.PREVIOUS_KEY, "{not valid json")
        r2 = sync_mod.rollback(kv)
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
