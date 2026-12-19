# -*- coding: utf-8 -*-
"""M5.2 P0 gap regression tests: lock safety, manual revocation coverage,
read-time expiry, B03 verification failures and frontend contract."""
import inspect
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tools.jobs import admin, build_public, collect, config, models, publish, public_api, run_cycle, store as store_mod, verify
from tools.jobs.tests import fixtures as fx
from tools.jobs.tests.helpers import T0, iso_after, make_record, make_store


class LockAndRevocation(unittest.TestCase):
    def test_windows_pid_probe_uses_process_handle_not_os_kill(self):
        src = inspect.getsource(run_cycle._pid_alive)
        self.assertIn("OpenProcess", src)
        self.assertIn("GetExitCodeProcess", src)
        self.assertIn("STILL_ACTIVE", src)
        # os.kill(pid, 0) must only appear in the POSIX branch, after the nt return
        nt_idx = src.index('if os.name == "nt"')
        kill_idx = src.index("os.kill(pid, 0)")
        self.assertGreater(kill_idx, nt_idx)
        self.assertNotIn("os.kill", src[nt_idx:kill_idx])
        self.assertTrue(run_cycle._pid_alive(os.getpid()))

    def test_manual_close_filters_api_list_detail_history_and_rollback(self):
        td = tempfile.TemporaryDirectory()
        try:
            root = td.name
            data_root = os.path.join(root, "data")
            store_path = os.path.join(data_root, "store", "jobs.json")
            pub_dir = os.path.join(data_root, "published")
            bundle_dir = os.path.join(root, "bundle")
            reviews = os.path.join(data_root, "audit", "reviews.jsonl")
            os.makedirs(os.path.dirname(store_path), exist_ok=True)
            os.makedirs(pub_dir, exist_ok=True)
            rec1 = make_record(jid="1676761", lv=T0)
            rec2 = make_record(jid="1679594", lv=T0, title="RN Care Manager")
            pending = make_record(jid="1680001", lv=T0, status="pending", valid_until="",
                                  pending_reason_codes=["missing_rn_evidence"],
                                  verification_errors=["missing_rn_evidence"])
            store = make_store(rec1, rec2, pending)
            store_mod.save_store(store, store_path)
            with mock.patch.object(config, "STORE_PATH", store_path), \
                 mock.patch.object(config, "PUBLISHED_DIR", pub_dir), \
                 mock.patch.object(config, "REVIEWS_PATH", reviews), \
                 mock.patch.object(build_public, "DEFAULT_BUNDLE", bundle_dir):
                res = build_public.build_bundle(out_dir=bundle_dir, now=models.parse_utc(T0))
                self.assertTrue(res["ok"], msg=res)
                code, headers, payload = public_api.public_response(pub_dir, now=models.parse_utc(T0))
                self.assertEqual(payload["total"], 2)
                self.assertEqual(headers.get("X-Robots-Tag"), "noindex, nofollow")
                # manual close is effective on the next read even WITHOUT rebuilding
                ok, msg, _ = store_mod.manual_action(store, "centene:1676761", "close",
                                                     "filled by employer", now=models.parse_utc(T0))
                self.assertTrue(ok, msg)
                store_mod.save_store(store, store_path)
                code, headers, payload2 = public_api.public_response(pub_dir, now=models.parse_utc(T0))
                self.assertEqual(payload2["total"], 1)
                self.assertNotIn("1676761", [j["source_job_id"] for j in payload2["jobs"]])
                # auto sync publishes updated snapshot and local bundle
                sync_res = build_public.sync_after_state_change(now=models.parse_utc(T0),
                                                                reason="manual_close")
                self.assertTrue(sync_res.get("ok"), msg=sync_res)
                snap = json.load(open(os.path.join(pub_dir, publish.PUBLIC_FILENAME), encoding="utf-8"))
                self.assertEqual(snap["total"], 1)
                # admin list/detail/audit all reflect the close
                now_dt = models.parse_utc(T0)
                verified_html = admin._render_jobs(store, now_dt, "verified")
                self.assertNotIn("1676761", verified_html)
                self.assertIn("1679594", verified_html)
                detail = admin._render_job(store, now_dt, "centene:1676761")
                self.assertIn("closed", detail)
                self.assertIn("Change history", detail)
                self.assertIn("manual_close", detail)
                audit = admin._render_audit(store, now_dt)
                self.assertIn("1676761", audit)
                # pending queue is separate and still shows the pending record only
                pending_html = admin._render_jobs(store, now_dt, "pending")
                self.assertIn("1680001", pending_html)
                self.assertNotIn("1676761", pending_html)
                # old previous snapshot cannot revive closed job via rollback
                rb = publish.rollback(pub_dir, now=now_dt)
                self.assertTrue(rb.get("ok"), msg=rb)
                _, _, payload3 = public_api.public_response(pub_dir, now=now_dt)
                self.assertEqual(payload3["total"], 1)
                self.assertNotIn("1676761", [j["source_job_id"] for j in payload3["jobs"]])
                # revocation ledger contains the closed key
                ledger = json.load(open(os.path.join(pub_dir, publish.REVOCATIONS_FILENAME), encoding="utf-8"))
                self.assertIn("centene:1676761", ledger.get("revoked", {}))
        finally:
            td.cleanup()

    def test_valid_until_is_earlier_of_deadline_and_ttl_and_read_time_filters(self):
        deadline = iso_after(T0, hours=12)
        rec_deadline = make_record(jid="A1", lv=T0, expires_at=deadline)
        rec_ttl = make_record(jid="B2", lv=T0, expires_at="")
        self.assertEqual(rec_deadline["valid_until"], deadline)
        self.assertEqual(rec_ttl["valid_until"], iso_after(T0, hours=48))
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "published")
            os.makedirs(out)
            res = publish.publish(make_store(rec_deadline, rec_ttl), now=models.parse_utc(T0), out_dir=out)
            self.assertTrue(res["ok"], msg=res)
            _, _, before = public_api.public_response(out, now=models.parse_utc(iso_after(deadline, seconds=-1)),
                                                      store=make_store(rec_deadline, rec_ttl),
                                                      store_path=os.path.join(td, "store.json"))
            self.assertEqual(before["total"], 2)
            _, _, at_deadline = public_api.public_response(out, now=models.parse_utc(deadline),
                                                           store=make_store(rec_deadline, rec_ttl),
                                                           store_path=os.path.join(td, "store.json"))
            self.assertEqual(at_deadline["total"], 1)
            self.assertEqual(at_deadline["jobs"][0]["source_job_id"], "B2")
            _, _, at_ttl = public_api.public_response(out, now=models.parse_utc(iso_after(T0, hours=48)),
                                                      store=make_store(rec_deadline, rec_ttl),
                                                      store_path=os.path.join(td, "store.json"))
            self.assertEqual(at_ttl["total"], 0)
            self.assertEqual(at_ttl["status"], "empty")

    def test_frontend_contract_covers_expiry_refresh_timeout_states_and_late_response(self):
        js = open(os.path.join(config.ROOT, "site", "static", "jobs", "remote-rn.js"),
                  encoding="utf-8").read()
        checks = [
            ("5-minute refresh", "data-jobs-refresh-minutes"),
            ("10s timeout", "timeoutFrom"),
            ("timeout default", "10000"),
            ("visibilitychange", "visibilitychange"),
            ("pageshow", "pageshow"),
            ("focus", "focus"),
            ("online", "online"),
            ("auto expiry timer", "scheduleExpiry"),
            ("clear expiry on failure", "clearExpiry"),
            ("failure clears card list", 'if (els.list) els.list.textContent = "";'),
            ("filter-empty state", '"no-results"'),
            ("zero-inventory state", '"No recently verified openings."'),
            ("api error state", '"unavailable"'),
            ("late response guard", "if (mySeq !== requestSeq) return;"),
            ("request invalidation", "invalidateInflight"),
            ("inflight guard", "if (mySeq === requestSeq) inflight = false;"),
        ]
        for label, needle in checks:
            self.assertIn(needle, js, msg=f"frontend contract missing: {label} ({needle})")
        # no job payload persisted to browser storage
        self.assertNotIn("localStorage", js)
        self.assertNotIn("jobs = JSON.parse(sessionStorage", js)


class B03VerificationFailures(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def run_b(self, b):
        return verify.evaluate_bundle(b)

    def test_200_closed_is_closed_not_recommended(self):
        d = os.path.join(self.root, "closed")
        b = fx.centene_bundle(d)
        html = ("<html><head><title>Job has been filled</title></head><body>"
                "<h1>This job has been filled</h1></body></html>")
        fx.rewrite_official(b, html, d, final_url=b["rec"]["canonical_url"].replace("clinical-review", "closed"))
        res = self.run_b(b)
        self.assertEqual(res["status"], "closed")
        self.assertIn("posting_closed", res["hard_invalid"])

    def test_404_official_is_closed_not_recommended(self):
        d = os.path.join(self.root, "404")
        b = fx.centene_bundle(d)
        fx.rewrite_official(b, "<html><body>Not found</body></html>", d, final_url=b["rec"]["canonical_url"])
        b["official"]["http_status"] = 404
        res = self.run_b(b)
        self.assertEqual(res["status"], "closed")
        self.assertIn("official_source_unverified", res["reasons"])

    def test_redirect_to_careers_homepage_not_recommended(self):
        d = os.path.join(self.root, "redir")
        b = fx.lever_bundle(d)
        b["apply"]["final_url"] = "https://jobs.lever.co/includedhealth"
        res = self.run_b(b)
        self.assertNotEqual(res["status"], "verified")
        self.assertIn(res["status"], ("pending", "closed", "expired"))
        self.assertFalse(res["checks"]["apply_entry"])

    def test_403_official_or_apply_stays_pending_not_verified(self):
        d = os.path.join(self.root, "403")
        b = fx.centene_bundle(d)
        b["official"]["http_status"] = 403
        b["official"]["body"] = "<html><body>Forbidden</body></html>"
        b["apply"]["http_status"] = 403
        b["apply"]["body"] = "<html><body>Forbidden</body></html>"
        res = self.run_b(b)
        self.assertEqual(res["status"], "pending")
        self.assertNotIn("verified", res["status"])
        self.assertFalse(res["checks"]["official_source"])
        # closed vs pending are recorded separately
        self.assertNotIn("posting_closed", res["hard_invalid"])

    def test_timeout_stays_pending_not_verified(self):
        d = os.path.join(self.root, "timeout")
        b = fx.centene_bundle(d)
        b["official"]["http_status"] = None
        b["official"]["error"] = "TimeoutError: timed out"
        b["official"]["body"] = ""
        b["apply"]["http_status"] = None
        b["apply"]["error"] = "TimeoutError: timed out"
        b["apply"]["body"] = ""
        res = self.run_b(b)
        self.assertEqual(res["status"], "pending")
        self.assertFalse(res["checks"]["official_source"])
        self.assertIn("official_source_unverified", res["reasons"])

    def test_job_id_change_not_recommended(self):
        d = os.path.join(self.root, "idchange")
        b = fx.centene_bundle(d)
        cxs = json.loads(b["fallback"]["body"])
        cxs["jobPostingInfo"]["jobReqId"] = "9999999"
        cxs["jobPostingInfo"]["externalUrl"] = ("https://centene.wd5.myworkdayjobs.com/Centene_External/"
                                                "job/Remote-TX/Other_9999999")
        fx.rewrite_fallback(b, cxs, d)
        html = b["official"]["body"].replace("1676761", "9999999")
        fx.rewrite_official(b, html, d, final_url="https://jobs.centene.com/us/en/jobs/9999999/other/")
        res = self.run_b(b)
        self.assertNotEqual(res["status"], "verified")
        self.assertIn("official_identity_mismatch", res["reasons"])


class SourceHealth(unittest.TestCase):
    def test_closed_posting_404_410_does_not_degrade_source(self):
        src = {"consecutive_failures": 3, "last_error": "official_http_404"}
        collect.record_source_outcome(src, 404, T0)
        self.assertEqual(src["consecutive_failures"], 0)
        self.assertIsNone(src["last_error"])
        self.assertEqual(src["last_success_at"], T0)
        collect.record_source_outcome(src, 410, T0)
        self.assertEqual(src["consecutive_failures"], 0)
        collect.record_source_outcome(src, 403, T0)
        self.assertEqual(src["consecutive_failures"], 1)
        self.assertEqual(src["last_error"], "official_http_403")
        collect.record_source_outcome(src, 200, T0)
        self.assertEqual(src["consecutive_failures"], 0)
        self.assertIsNone(src["last_error"])


if __name__ == "__main__":
    unittest.main()
