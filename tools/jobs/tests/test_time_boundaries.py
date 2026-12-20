# -*- coding: utf-8 -*-
"""M5.1 time-boundary acceptance tests B01-B10 with fixed simulated clocks."""
import copy
import json
import os
import tempfile
import unittest

from tools.jobs import config, models, publish, public_api, store as store_mod, verify
from tools.jobs.tests import fixtures as fx
from tools.jobs.tests.helpers import T0, iso_after, make_record, make_store


def pub_response(out_dir, now, cfg=None):
    return public_api.public_response(out_dir, now=models.parse_utc(now), cfg=cfg, mode=None)


class TimeBoundaries(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.out = os.path.join(self._td.name, "published")
        os.makedirs(self.out, exist_ok=True)

    def tearDown(self):
        self._td.cleanup()

    def _publish_one(self, rec, now=T0, generated_at=None):
        store = make_store(rec)
        return publish.publish(store, now=models.parse_utc(now), out_dir=self.out,
                               generated_at=generated_at or now)

    def test_B01_47h59m59s_still_displayed(self):
        rec = make_record(lv=T0)
        self.assertEqual(rec["valid_until"], iso_after(T0, hours=48))
        res = self._publish_one(rec, now=T0)
        self.assertTrue(res["ok"], msg=res.get("errors"))
        t = iso_after(T0, hours=47, minutes=59, seconds=59)
        self.assertEqual(models.effective_status(rec, models.parse_utc(t)), "verified")
        code, headers, payload = pub_response(self.out, t)
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["jobs"][0]["source_job_id"], "1676761")

    def test_B02_48h_exact_removed_immediately(self):
        rec = make_record(lv=T0)
        self._publish_one(rec, now=T0)
        t = iso_after(T0, hours=48)
        self.assertEqual(models.effective_status(rec, models.parse_utc(t)), "expired")
        code, headers, payload = pub_response(self.out, t)
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["status"], "empty")
        self.assertEqual(payload["jobs"], [])

    def test_B03_48h_plus_one_second_never_shown(self):
        rec = make_record(lv=T0)
        self._publish_one(rec, now=T0)
        t = iso_after(T0, hours=48, seconds=1)
        self.assertEqual(models.effective_status(rec, models.parse_utc(t)), "expired")
        code, headers, payload = pub_response(self.out, t)
        self.assertEqual(payload["total"], 0)

    def test_B04_employer_early_deadline_wins(self):
        deadline = iso_after(T0, hours=24)
        rec = make_record(lv=T0, expires_at=deadline)
        self.assertEqual(rec["valid_until"], deadline)
        self._publish_one(rec, now=T0)
        before = iso_after(deadline, seconds=-1)
        self.assertEqual(pub_response(self.out, before)[2]["total"], 1)
        at = deadline
        self.assertEqual(models.effective_status(rec, models.parse_utc(at)), "expired")
        self.assertEqual(pub_response(self.out, at)[2]["total"], 0)

    def test_B04b_date_only_deadline_conservative_utc_midnight(self):
        rec = make_record(lv=T0, expires_at="2026-12-19")
        self.assertEqual(rec["valid_until"], "2026-12-19T00:00:00Z")
        self.assertEqual(models.deadline_utc("2026-12-19").strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "2026-12-19T00:00:00Z")
        self.assertEqual(models.effective_status(rec, models.parse_utc("2026-12-19T00:00:00Z")), "expired")

    def test_B05_stale_cache_payload_cannot_show_expired_jobs(self):
        rec = make_record(lv=T0)
        self._publish_one(rec, now=T0)
        # Simulate a stale CDN/browser cache that still serves the old JSON bytes
        stale = json.load(open(os.path.join(self.out, publish.PUBLIC_FILENAME), encoding="utf-8"))
        self.assertEqual(stale["total"], 1)
        self.assertTrue(all(j["valid_until"] == iso_after(T0, hours=48) for j in stale["jobs"]))
        # API re-filters at read time against the current clock
        t = iso_after(T0, hours=49)
        code, headers, payload = pub_response(self.out, t)
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["jobs"], [])
        self.assertIn("must-revalidate", headers.get("Cache-Control", ""))
        # And a stale file with a job whose last_verified_at+TTL passed is also filtered
        stale2 = copy.deepcopy(stale)
        stale2["jobs"][0]["valid_until"] = iso_after(T0, hours=100)
        with open(os.path.join(self.out, publish.PUBLIC_FILENAME), "w", encoding="utf-8") as fh:
            json.dump(stale2, fh)
        t2 = iso_after(T0, hours=48, minutes=1)
        self.assertEqual(pub_response(self.out, t2)[2]["total"], 0)

    def test_B06_expiry_during_open_page_is_handled_client_side(self):
        # M1.3 (P0-01): the browser-clock validity predicate lives in the shared
        # core jobs-validity.js (used by both /jobs/remote-rn/ and the homepage);
        # jobs.js keeps the rendering, expiry scheduling and refresh triggers.
        # Read the client code as one unit so the boundary assertions stay intact.
        js = ""
        for client_file in ("jobs.js", "jobs-validity.js"):
            js += open(os.path.join(config.ROOT, "site", "static", "jobs", client_file), encoding="utf-8").read()
        # static contract checks: client prunes by valid_until and TTL and schedules exact expiry
        self.assertIn("now >= vu", js)
        self.assertIn("now >= lv + TTL_MS", js)
        self.assertIn("scheduleExpiry", js)
        self.assertIn("visibilitychange", js)
        self.assertIn("pageshow", js)
        self.assertIn("no-store", js)
        self.assertNotIn("localStorage", js)
        self.assertNotIn("sessionStorage", js)
        # exact expiry instant via fixed clock
        rec = make_record(lv=T0)
        self.assertEqual(models.effective_status(rec, models.parse_utc(iso_after(T0, hours=47, minutes=59, seconds=59))), "verified")
        self.assertEqual(models.effective_status(rec, models.parse_utc(iso_after(T0, hours=48))), "expired")

    def test_B07_future_verification_time_never_passes(self):
        d = os.path.join(self._td.name, "b07")
        b = fx.centene_bundle(d)
        b["official"]["fetched_at"] = iso_after(T0, hours=3)
        b["apply"]["fetched_at"] = iso_after(T0, hours=3)
        b["fallback"]["fetched_at"] = iso_after(T0, hours=3)
        b["last_verified_at"] = iso_after(T0, hours=3)
        res = verify.evaluate_bundle(b)
        self.assertNotEqual(res["status"], "verified")
        self.assertIn("last_verified_at_in_future", res["reasons"])
        # Even if a forged record with future last_verified_at is in the store, publish/API exclude it
        future = iso_after(T0, hours=3)
        forged = make_record(lv=future, valid_until=iso_after(future, hours=48))
        self.assertNotEqual(models.effective_status(forged, models.parse_utc(T0)), "verified")
        r = self._publish_one(forged, now=T0)
        self.assertTrue(r["ok"])
        self.assertEqual(r["payload"]["total"], 0)

    def test_B08_rebuild_does_not_change_last_verified_at(self):
        rec = make_record(lv=T0)
        self._publish_one(rec, now=T0, generated_at=iso_after(T0, hours=1))
        first = json.load(open(os.path.join(self.out, publish.PUBLIC_FILENAME), encoding="utf-8"))
        store = store_mod.load_store(os.path.join(self.out, "nonexistent.json")) if False else make_store(rec)
        publish.publish(store, now=models.parse_utc(iso_after(T0, hours=20)), out_dir=self.out,
                        generated_at=iso_after(T0, hours=20))
        second = json.load(open(os.path.join(self.out, publish.PUBLIC_FILENAME), encoding="utf-8"))
        self.assertEqual(first["jobs"][0]["last_verified_at"], T0)
        self.assertEqual(second["jobs"][0]["last_verified_at"], T0)
        self.assertEqual(first["jobs"][0]["valid_until"], second["jobs"][0]["valid_until"])
        self.assertEqual(second["jobs"][0]["last_verified_at"], second["jobs"][0]["last_verified_at"])
        self.assertNotEqual(first["generated_at"], second["generated_at"])

    def test_B09_rollback_does_not_revive_expired_jobs(self):
        rec_a = make_record(jid="1676761", lv=T0)
        self._publish_one(rec_a, now=T0, generated_at=iso_after(T0, hours=1))
        # second publish with a different job B
        rec_b = make_record(jid="1679594", lv=iso_after(T0, hours=10), title="RN Care Manager")
        store_b = make_store(rec_b)
        publish.publish(store_b, now=models.parse_utc(iso_after(T0, hours=10)), out_dir=self.out,
                        generated_at=iso_after(T0, hours=10))
        cur = json.load(open(os.path.join(self.out, publish.PUBLIC_FILENAME), encoding="utf-8"))
        self.assertEqual([j["source_job_id"] for j in cur["jobs"]], ["1679594"])
        # rollback restores previous (job A)
        rb = publish.rollback(self.out, now=models.parse_utc(iso_after(T0, hours=10)))
        self.assertTrue(rb["ok"], msg=rb)
        restored = json.load(open(os.path.join(self.out, publish.PUBLIC_FILENAME), encoding="utf-8"))
        self.assertEqual([j["source_job_id"] for j in restored["jobs"]], ["1676761"])
        # after T0+48h, the restored snapshot must not show job A
        t = iso_after(T0, hours=48, seconds=1)
        code, headers, payload = pub_response(self.out, t)
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["jobs"], [])

    def test_B10_official_closed_overrides_historical_valid_record(self):
        d = os.path.join(self._td.name, "b10")
        rec = make_record(lv=T0)
        self._publish_one(rec, now=T0)
        self.assertEqual(pub_response(self.out, iso_after(T0, hours=1))[2]["total"], 1)
        b = fx.centene_bundle(d)
        closed = ("<html><head><title>Clinical Review Nurse - Concurrent Review NICU</title></head>"
                  "<body><h1>This job is no longer accepting applications</h1></body></html>")
        fx.rewrite_official(b, closed, d)
        ev = verify.evaluate_bundle(b)
        self.assertEqual(ev["status"], "closed")
        store = make_store(rec)
        r = store["records"]["centene:1676761"]
        store_mod.apply_evaluation(r, ev, iso_after(T0, hours=1), {"official": {"http_status": 200, "fetched_at": iso_after(T0, hours=1), "evidence_path": "x", "content_hash": "h"}, "apply": {}, "fallback": {}, "paths": []}, {"verification_ttl_hours": 48})
        self.assertEqual(r["status"], "closed")
        self.assertEqual(models.effective_status(r, models.parse_utc(iso_after(T0, hours=1))), "closed")
        res = publish.publish(store, now=models.parse_utc(iso_after(T0, hours=1)), out_dir=self.out)
        self.assertTrue(res["ok"])
        self.assertEqual(res["payload"]["total"], 0)
        # manual confirm cannot bypass closed
        ok, msg, _ = store_mod.manual_action(store, "centene:1676761", "confirm", "try to bypass",
                                             now=models.parse_utc(iso_after(T0, hours=1)))
        self.assertFalse(ok)
        self.assertEqual(msg, "hard_rule_closed_or_rejected")


if __name__ == "__main__":
    unittest.main()
