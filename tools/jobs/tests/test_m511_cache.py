# -*- coding: utf-8 -*-
"""M5.1.1 P1-01 tests: cache consistency and expiry protection (server side).

Cache-Control must never outlive the nearest job's remaining validity; expired
jobs are dropped at read time; stale snapshots/CDN copies cannot keep closed or
expired jobs public; unavailable states are no-store.
"""
import json
import os
import re
import tempfile
import unittest
from datetime import timedelta
from unittest import mock

from tools.jobs import build_public, config, models, publish, public_api
from tools.jobs.tests.helpers import T0, iso_after, make_record, make_store


def max_age_of(header):
    m = re.search(r"max-age=(\d+)", header or "")
    return int(m.group(1)) if m else None


class CacheBase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = self._td.name
        self.cfg = config.load_config()
        self.now = models.parse_utc(T0)
        self.ttl = self.cfg.get("verification_ttl_hours", 48)

    def isolated_dir(self, name="published"):
        d = os.path.join(self.root, name)
        os.makedirs(d, exist_ok=True)
        return d

    def publish_isolated(self, out_dir, store, now=None):
        now_dt = now or self.now
        res = publish.publish(store, now=now_dt, out_dir=out_dir, cfg=self.cfg,
                              generated_at=models.iso(now_dt))
        self.assertTrue(res["ok"], msg=res)
        return res

    def write_snapshot(self, out_dir, jobs):
        payload = {
            "generated_at": T0,
            "valid_until": min([j["valid_until"] for j in jobs if j.get("valid_until")] or [""]),
            "status": "ok" if jobs else "empty",
            "total": len(jobs),
            "employer_count": len({j["employer_id"] for j in jobs}),
            "jobs": jobs,
        }
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, publish.PUBLIC_FILENAME), "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        return payload


class P1_01_CacheConsistency(CacheBase):
    def test_cache_control_for_boundaries(self):
        self.assertEqual(max_age_of(public_api.cache_control_for(1, self.cfg)), 0)
        self.assertEqual(max_age_of(public_api.cache_control_for(2, self.cfg)), 0)
        self.assertEqual(max_age_of(public_api.cache_control_for(10, self.cfg)), 9)
        self.assertEqual(max_age_of(public_api.cache_control_for(29, self.cfg)), 28)
        self.assertEqual(max_age_of(public_api.cache_control_for(30, self.cfg)), 29)
        self.assertEqual(max_age_of(public_api.cache_control_for(31, self.cfg)), 30)
        self.assertEqual(max_age_of(public_api.cache_control_for(3600, self.cfg)), 30)
        self.assertEqual(max_age_of(public_api.cache_control_for(0, self.cfg)), 0)
        self.assertEqual(max_age_of(public_api.cache_control_for(-5, self.cfg)), 0)
        self.assertEqual(max_age_of(public_api.cache_control_for(None, self.cfg)), 0)
        for v in (1, 10, 29, 31):
            h = public_api.cache_control_for(v, self.cfg)
            self.assertIn("must-revalidate", h)
            self.assertLess(max_age_of(h), v)

    def test_remaining_1s_10s_29s_bounded_and_exact_expiry_drops_job(self):
        out = self.isolated_dir()
        rec = make_record(jid="4001", lv=T0, expires_at=iso_after(T0, hours=1))
        self.publish_isolated(out, make_store(rec))
        vu = models.parse_utc(iso_after(T0, hours=1))
        # remaining exactly 1s -> max-age 0
        code, hdr, payload = public_api.public_response(out, now=vu - timedelta(seconds=1), cfg=self.cfg)
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(max_age_of(hdr["Cache-Control"]), 0)
        self.assertIn("must-revalidate", hdr["Cache-Control"])
        # remaining 10s -> max-age 9 (never crosses the deadline)
        code, hdr, payload = public_api.public_response(out, now=vu - timedelta(seconds=10), cfg=self.cfg)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(max_age_of(hdr["Cache-Control"]), 9)
        # remaining 29s -> max-age 28
        code, hdr, payload = public_api.public_response(out, now=vu - timedelta(seconds=29), cfg=self.cfg)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(max_age_of(hdr["Cache-Control"]), 28)
        # exactly at expiry -> job dropped, cache zero
        code, hdr, payload = public_api.public_response(out, now=vu, cfg=self.cfg)
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["status"], "empty")
        self.assertEqual(max_age_of(hdr["Cache-Control"]), 0)
        self.assertIn("must-revalidate", hdr["Cache-Control"])

    def test_cache_bounded_by_last_verified_ttl(self):
        out = self.isolated_dir()
        rec = make_record(jid="4002", lv=T0)
        pj = publish.public_job(rec)
        pj["valid_until"] = iso_after(T0, hours=100)  # snapshot claims far future
        self.write_snapshot(out, [pj])
        lv_exp = models.parse_utc(T0) + timedelta(hours=self.ttl)
        code, hdr, payload = public_api.public_response(out, now=lv_exp - timedelta(seconds=10), cfg=self.cfg)
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(max_age_of(hdr["Cache-Control"]), 9)
        code2, hdr2, payload2 = public_api.public_response(out, now=lv_exp, cfg=self.cfg)
        self.assertEqual(payload2["total"], 0)
        self.assertEqual(max_age_of(hdr2["Cache-Control"]), 0)

    def test_cdn_stale_snapshot_cannot_serve_closed_job(self):
        data_root = os.path.join(self.root, "data")
        store_path = os.path.join(data_root, "store", "jobs.json")
        pub_dir = os.path.join(data_root, "published")
        os.makedirs(os.path.dirname(store_path), exist_ok=True)
        os.makedirs(pub_dir, exist_ok=True)
        recs = [make_record(jid="4101", lv=T0), make_record(jid="4102", lv=T0)]
        store = make_store(*recs)
        with open(store_path, "w", encoding="utf-8") as fh:
            json.dump(store, fh)
        res = publish.publish(store, now=self.now, out_dir=pub_dir, cfg=self.cfg,
                              generated_at=T0, store_path=store_path)
        self.assertTrue(res["ok"], msg=res)
        # close one job in the live store; snapshot + CDN copy stay old (total 2)
        store["records"]["centene:4101"]["status"] = "closed"
        with open(store_path, "w", encoding="utf-8") as fh:
            json.dump(store, fh)
        with open(os.path.join(pub_dir, publish.PUBLIC_FILENAME), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["total"], 2)
        code, hdr, payload = public_api.public_response(pub_dir, now=self.now, cfg=self.cfg)
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], 1)
        self.assertNotIn("centene:4101",
                         {models.job_key(j["employer_id"], j["source_job_id"]) for j in payload["jobs"]})
        self.assertIn("must-revalidate", hdr["Cache-Control"])
        # local bundle headers never edge-cache the jobs API
        bundle = os.path.join(self.root, "bundle")
        with mock.patch.object(config, "STORE_PATH", store_path), \
             mock.patch.object(config, "PUBLISHED_DIR", pub_dir):
            b = build_public.build_bundle(out_dir=bundle, now=self.now, cfg=self.cfg)
        self.assertTrue(b["ok"], msg=b)
        with open(os.path.join(bundle, "_headers"), encoding="utf-8") as fh:
            headers_txt = fh.read()
        api_block = headers_txt.split("/jobs/remote-rn/*")[0]
        self.assertIn("/api/jobs/*", api_block)
        self.assertIn("Cache-Control: no-store, must-revalidate", api_block)
        self.assertNotIn("max-age=30", api_block)

    def test_unavailable_and_empty_states_never_cached(self):
        out = self.isolated_dir("missing")
        code, hdr, payload = public_api.public_response(out, now=self.now, cfg=self.cfg)
        self.assertEqual(code, 503)
        self.assertEqual(payload["status"], "unavailable")
        self.assertEqual(payload["jobs"], [])
        self.assertEqual(hdr["Cache-Control"], "no-store")
        code_e, hdr_e, payload_e = public_api.public_response(out, now=self.now, cfg=self.cfg, mode="error")
        self.assertEqual(code_e, 503)
        self.assertEqual(hdr_e["Cache-Control"], "no-store")
        self.assertEqual(payload_e["status"], "unavailable")
        out2 = self.isolated_dir("empty_mode")
        code_m, hdr_m, payload_m = public_api.public_response(out2, now=self.now, cfg=self.cfg, mode="empty")
        self.assertEqual(code_m, 200)
        self.assertEqual(payload_m["status"], "empty")
        self.assertEqual(payload_m["total"], 0)
        self.assertEqual(max_age_of(hdr_m["Cache-Control"]), 0)
        self.assertIn("must-revalidate", hdr_m["Cache-Control"])

    def test_cache_headers_for_api_and_non_api(self):
        h = public_api.cache_headers_for("/api/jobs/remote-rn", remaining_seconds=10, cfg=self.cfg)
        self.assertEqual(max_age_of(h["Cache-Control"]), 9)
        h_default = public_api.cache_headers_for("/api/jobs/remote-rn")
        self.assertEqual(h_default["Cache-Control"], "public, max-age=0, must-revalidate")
        self.assertEqual(public_api.cache_headers_for("/api/other", remaining_seconds=10), {})
        self.assertEqual(public_api.cache_headers_for("/jobs/remote-rn/"), {})


if __name__ == "__main__":
    unittest.main()
