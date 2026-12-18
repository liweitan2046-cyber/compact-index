# -*- coding: utf-8 -*-
"""M2 data-contract tests: explicit public business fields added for the
/jobs/remote-rn/ comparison page.

These fields extend the M5.1.1 whitelist without breaking compatibility:
  location_label, remote_evidence_short, rn_evidence_short, patient_states,
  compact_conflict
The raw internal conflict note, verification method and audit fields must stay
private.
"""
import json
import os
import tempfile
import unittest

from tools.jobs import config, models, publish, public_api, store as store_mod
from tools.jobs.tests.helpers import T0, make_record, make_store


class M2PublicFieldContractTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        root = self._td.name
        self.store_path = os.path.join(root, "store", "jobs.json")
        self.pub_dir = os.path.join(root, "published")
        os.makedirs(os.path.dirname(self.store_path), exist_ok=True)
        os.makedirs(self.pub_dir, exist_ok=True)
        self.cfg = config.load_config()
        self.now = models.parse_utc(T0)

    def _publish(self, *records):
        store = make_store(*records)
        store_mod.save_store(store, self.store_path)
        res = publish.publish(store, now=self.now, out_dir=self.pub_dir, cfg=self.cfg,
                              generated_at=models.iso(self.now), store_path=self.store_path)
        self.assertTrue(res["ok"], res)
        return store, res

    def test_01_new_fields_are_in_whitelist_and_not_forbidden(self):
        fields = set(self.cfg["public_fields"])
        forbidden = set(self.cfg["forbidden_public_keys"])
        for f in ("location_label", "remote_evidence_short", "rn_evidence_short", "patient_states", "compact_conflict"):
            self.assertIn(f, fields, f)
            self.assertNotIn(f, forbidden, f)
        self.assertFalse(fields & forbidden)
        self.assertIn("conflict", forbidden, "raw internal conflict notes must stay forbidden")
        self.assertNotIn("conflict", fields)

    def test_02_payload_exposes_explicit_public_fields_only(self):
        rec = make_record(jid="1676761", lv=T0, conflict="internal note: summary differs from qualification block")
        rec["rn_license_evidence"] = "Requires an active RN license or Compact license."
        rec["remote_evidence"] = "This is a fully remote position."
        rec["location_label"] = "Remote - TX"
        rec["patient_states"] = "TX; OK"
        _store, res = self._publish(rec)
        job = res["payload"]["jobs"][0]
        self.assertEqual(set(job.keys()), set(self.cfg["public_fields"]))
        self.assertEqual(job["location_label"], "Remote - TX")
        self.assertEqual(job["remote_evidence_short"], "This is a fully remote position.")
        self.assertEqual(job["rn_evidence_short"], "Requires an active RN license or Compact license.")
        self.assertEqual(job["patient_states"], "TX; OK")
        self.assertIs(job["compact_conflict"], True)
        raw = json.dumps(res["payload"], ensure_ascii=False)
        self.assertNotIn("internal note", raw)
        self.assertNotIn("verification_method", raw)
        self.assertNotIn("evidence_path", raw)

    def test_03_compact_conflict_false_when_no_conflict(self):
        rec = make_record(jid="1676762", lv=T0, conflict="")
        _store, res = self._publish(rec)
        self.assertIs(res["payload"]["jobs"][0]["compact_conflict"], False)

    def test_04_read_time_api_keeps_new_fields(self):
        rec = make_record(jid="1676763", lv=T0)
        self._publish(rec)
        code, _headers, payload = public_api.public_response(
            self.pub_dir, now=self.now, cfg=self.cfg, store_path=self.store_path)
        self.assertEqual(code, 200)
        job = payload["jobs"][0]
        self.assertEqual(set(job.keys()), set(self.cfg["public_fields"]))
        self.assertEqual(job["location_label"], "Remote-TX")
        self.assertTrue(job["remote_evidence_short"])
        self.assertTrue(job["rn_evidence_short"])
        self.assertEqual(job["patient_states"], "unknown")
        self.assertIs(job["compact_conflict"], False)

    def test_05_legacy_snapshot_mode_preserves_new_fields(self):
        rec = make_record(jid="1676764", lv=T0, conflict="x")
        self._publish(rec)
        # legacy isolated mode: no live store path passed
        code, _headers, payload = public_api.public_response(
            self.pub_dir, now=self.now, cfg=self.cfg)
        self.assertEqual(code, 200)
        job = payload["jobs"][0]
        self.assertEqual(job["location_label"], "Remote-TX")
        self.assertIs(job["compact_conflict"], True)
        self.assertNotIn("conflict", job)

    def test_06_forbidden_internal_fields_never_projected(self):
        rec = make_record(jid="1676765", lv=T0, review_reason="private reviewer note",
                          evidence_path="research/rn-supply/evidence/x.html",
                          verification_method="live_web", notes="secret")
        _store, res = self._publish(rec)
        raw = json.dumps(res["payload"], ensure_ascii=False)
        for bad in ("private reviewer note", "research/rn-supply", "verification_method", "live_web", "secret"):
            self.assertNotIn(bad, raw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
