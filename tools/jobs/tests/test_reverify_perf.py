# -*- coding: utf-8 -*-
"""V2-JOBS-PERF regression tests (offline, mocked network).

Covers:
  * Workday CXS / list fetchers: HTTP 403 is recorded once without retry/sleep,
    while transient 429/503 responses still use bounded backoff retries.
  * workday_phenom official page 404/410: apply page and CXS fallback are
    skipped, evaluate_bundle() still yields status "closed", and source
    consecutive_failures is not polluted.
  * reverify(): routine full runs skip terminal closed/rejected and
    expired-with-past-employer-deadline records; verified/pending/TTL-expired
    records are still reverified; explicit only=... / include_closed=True still
    force a live re-check.
  * End-to-end run_cycle(): skipped closed jobs stay revoked and never enter
    the published payload.
"""
import copy
import json
import os
import tempfile
import unittest
from unittest import mock

from tools.jobs import (build_public, collect, config, http_client, models, publish,
                        quality_check, run_cycle, sources, store as store_mod, verify)
from tools.jobs.tests import fixtures as fx
from tools.jobs.tests.helpers import T0, iso_after, make_record


def _resp(status, body="", url="https://example.test/x", fetched_at=T0):
    return {
        "requested_url": url, "url": url, "final_url": url, "redirects": [],
        "http_status": status, "body": body, "body_bytes": len(body or ""),
        "error": None, "fetched_at": fetched_at, "rate_limited": status == 429,
        "elapsed_ms": 0,
    }


class RetryPolicyTests(unittest.TestCase):
    """Change 1: 403 is deterministic and never retried; 429/5xx still retry."""

    def test_fetch_cxs_detail_403_single_request_no_sleep(self):
        stats = http_client.Stats()
        calls = []

        def fake_fetch(url, **kwargs):
            calls.append(url)
            return _resp(403, "Forbidden", url)

        with mock.patch.object(sources.http_client, "fetch_once", side_effect=fake_fetch), \
             mock.patch.object(sources.time, "sleep") as sleep_mock:
            out = sources.fetch_cxs_detail("centene.wd5.myworkdayjobs.com", "centene",
                                           "Centene_External", "/job/Remote-TX/Role_1676762",
                                           stats=stats)
        self.assertEqual(len(calls), 1, msg="403 must not be retried")
        sleep_mock.assert_not_called()
        self.assertEqual(out["http_status"], 403)
        self.assertEqual(out["body"], "Forbidden")
        self.assertEqual(len(out["attempts"]), 1)
        self.assertEqual(out["attempts"][0]["http_status"], 403)
        self.assertEqual(stats.http_403, 1)
        self.assertEqual(stats.requests, 1)

    def test_fetch_cxs_detail_429_and_503_still_backoff_retry(self):
        stats = http_client.Stats()

        def fake_429_then_ok(url, **kwargs):
            statuses = [429, 200]
            status = statuses[min(len(calls_429), len(statuses) - 1)]
            calls_429.append(status)
            return _resp(status, '{"ok": true}' if status == 200 else "slow", url)

        calls_429 = []
        with mock.patch.object(sources.http_client, "fetch_once", side_effect=fake_429_then_ok), \
             mock.patch.object(sources.time, "sleep") as sleep_mock:
            out = sources.fetch_cxs_detail("h.example", "t", "s", "/job/1", stats=stats)
        self.assertEqual(len(calls_429), 2)
        sleep_mock.assert_called_once_with(15)
        self.assertEqual(out["http_status"], 200)
        self.assertEqual(len(out["attempts"]), 2)
        self.assertEqual(stats.http_429, 1)

        calls_503 = []
        with mock.patch.object(sources.http_client, "fetch_once",
                               side_effect=lambda url, **kw: (calls_503.append(url) or _resp(503, "busy", url))), \
             mock.patch.object(sources.time, "sleep") as sleep_mock:
            out2 = sources.fetch_cxs_detail("h.example", "t", "s", "/job/2", stats=http_client.Stats(),
                                            retries=2, delays=(1, 2))
        self.assertEqual(len(calls_503), 3)
        self.assertEqual([c.args[0] for c in sleep_mock.call_args_list], [1, 2])
        self.assertEqual(out2["http_status"], 503)
        self.assertEqual(len(out2["attempts"]), 3)

    def test_fetch_workday_list_403_single_request_no_sleep(self):
        stats = http_client.Stats()
        calls = []

        def fake_fetch(url, **kwargs):
            calls.append(url)
            return _resp(403, "Forbidden", url)

        with mock.patch.object(sources.http_client, "fetch_once", side_effect=fake_fetch), \
             mock.patch.object(sources.time, "sleep") as sleep_mock:
            out = sources.fetch_workday_list("centene.wd5.myworkdayjobs.com", "centene",
                                             "Centene_External", stats=stats)
        self.assertEqual(len(calls), 1, msg="403 must not be retried")
        sleep_mock.assert_not_called()
        self.assertEqual(out["http_status"], 403)
        self.assertEqual(len(out["attempts"]), 1)
        self.assertEqual(stats.http_403, 1)
        self.assertEqual(stats.requests, 1)

    def test_fetch_workday_list_429_and_503_still_retry(self):
        stats = http_client.Stats()
        statuses = [429, 503, 200]
        seen = []

        def fake_fetch(url, **kwargs):
            st = statuses[min(len(seen), len(statuses) - 1)]
            seen.append(st)
            body = '{"jobPostings": []}' if st == 200 else "busy"
            return _resp(st, body, url)

        with mock.patch.object(sources.http_client, "fetch_once", side_effect=fake_fetch), \
             mock.patch.object(sources.time, "sleep") as sleep_mock:
            out = sources.fetch_workday_list("h.example", "t", "s", stats=stats)
        self.assertEqual(seen, [429, 503, 200])
        self.assertEqual([c.args[0] for c in sleep_mock.call_args_list], [15, 30])
        self.assertEqual(out["http_status"], 200)
        self.assertEqual(len(out["attempts"]), 3)
        self.assertEqual(out["json"], {"jobPostings": []})
        self.assertEqual(stats.http_429, 1)


class OfficialGoneShortCircuitTests(unittest.TestCase):
    """Change 2: workday_phenom official 404/410 skips apply + CXS fallback."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name
        self.evroot = os.path.join(self.root, "ev")
        self.run_dir = os.path.join(self.root, "run")
        os.makedirs(self.evroot, exist_ok=True)
        os.makedirs(self.run_dir, exist_ok=True)
        self.ann = fx.centene_bundle(os.path.join(self.root, "fixture"), now=T0)["ann"]
        self.rec = make_record(jid="1676761", lv=T0)
        self.rec.update({
            "canonical_url": "https://jobs.centene.com/us/en/jobs/1676761/clinical-review-nurse-concurrent-review-nicu/",
            "apply_url": ("https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-TX/"
                          "Clinical-Review-Nurse---Concurrent-Review-NICU_1676761/apply"),
            "source_site_key": "centene",
            "allowed_hosts": {"official": ["jobs.centene.com"],
                              "apply": ["centene.wd5.myworkdayjobs.com"]},
            "annotations": copy.deepcopy(self.ann),
        })
        self.src = {
            "employer_id": "centene", "status": "active",
            "fetch": {"mode": "workday_phenom",
                      "workday": {"host": "centene.wd5.myworkdayjobs.com", "tenant": "centene",
                                  "site": "Centene_External"}},
            "consecutive_failures": 2, "last_error": "official_http_504",
        }

    def tearDown(self):
        self._td.cleanup()

    def _fake_save_evidence(self, run_dir, subdir, key, ext, body):
        d = os.path.join(self.evroot, subdir)
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, f"{key}.{ext}")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(body or "")
        return p

    def test_official_404_410_skips_apply_and_cxs_and_stays_closed(self):
        for status in (404, 410):
            with self.subTest(status=status):
                calls = []

                def fake_fetch_once(url, **kwargs):
                    calls.append(url)
                    return _resp(status, "<html><head><title>404</title></head><body>Not found</body></html>", url)

                stats = http_client.Stats()
                with mock.patch.object(http_client, "fetch_once", side_effect=fake_fetch_once), \
                     mock.patch.object(sources, "save_evidence", side_effect=self._fake_save_evidence), \
                     mock.patch.object(sources.time, "sleep") as sleep_mock:
                    out = collect.fetch_job_evidence(self.rec, self.src, self.run_dir, stats,
                                                     T0, sleep_ok=True)
                self.assertEqual(len(calls), 1, msg=f"expected 1 request for {status}, got {calls}")
                self.assertEqual(calls[0], self.rec["canonical_url"])
                self.assertEqual(out["apply"], {})
                self.assertEqual(out["fallback"], {})
                self.assertIn("skipped_apply_and_fallback_on_official_gone", out["errors"])
                sleep_mock.assert_not_called()

                rec_eval = dict(self.rec)
                rec_eval["current_text"] = out["current_text"]
                rec_eval["structured"] = out["structured"]
                bundle = {
                    "site": "centene", "jid": "1676761", "employer_id": "centene",
                    "rec": rec_eval, "ann": copy.deepcopy(self.rec["annotations"]),
                    "official": out["official"], "apply": out["apply"], "fallback": out["fallback"],
                    "probes": out["probes"], "evidence_files": list(out["paths"]),
                    "evidence_root": self.evroot, "now": T0, "last_verified_at": T0,
                    "require_last_verified": True, "config": config.load_config(),
                    "resolved_apply_url": out.get("resolved_apply_url") or "",
                }
                ev = verify.evaluate_bundle(bundle)
                self.assertEqual(ev["status"], "closed")
                self.assertFalse(ev["checks"]["open_status"])
                self.assertFalse(ev["checks"]["official_source"])
                self.assertIn("posting_closed", ev["hard_invalid"])
                self.assertNotIn(ev["status"], ("verified", "pending"))

                src = dict(self.src)
                collect.record_source_outcome(src, out["official"]["http_status"], T0)
                self.assertEqual(src["consecutive_failures"], 0)
                self.assertIsNone(src["last_error"])
                self.assertEqual(src["last_success_at"], T0)


class ReverifySkipTests(unittest.TestCase):
    """Change 3: reverify() default skips terminal + expired-deadline records."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name
        self.run_dir = os.path.join(self.root, "run")
        self.pub_dir = os.path.join(self.root, "published")
        os.makedirs(self.run_dir, exist_ok=True)
        os.makedirs(self.pub_dir, exist_ok=True)
        self.now = models.parse_utc(iso_after(T0, hours=72))
        self.deadline = iso_after(T0, hours=24)
        ann = {"license_quote": "Requires an RN Compact License or Texas RN license."}

        def mk(jid, **kw):
            r = make_record(jid=jid, lv=T0, **kw)
            r["annotations"] = copy.deepcopy(ann)
            return r

        records = [
            mk("1001", status="closed", valid_until=""),
            mk("1002", status="rejected", valid_until=""),
            mk("1003", status="expired", valid_until="", expires_at=self.deadline),
            mk("1004", status="verified"),          # 48h TTL expired at now, still verified
            mk("1005", status="pending", valid_until=""),
            mk("1006", status="expired", valid_until="", expires_at=""),  # no employer deadline
        ]
        self.store = {"schema_version": "m5.1", "updated_at": T0, "records": {}, "meta": {}}
        for r in records:
            self.store["records"][models.job_key(r["employer_id"], r["source_job_id"])] = r
        self.ledger_path = os.path.join(self.pub_dir, publish.REVOCATIONS_FILENAME)
        self.ledger_bytes = json.dumps({
            "version": 5, "updated_at": T0,
            "revoked": {"centene:1001": {"at": T0, "status": "closed", "reason": "seeded"}},
            "restored": {},
        }).encode("utf-8")
        with open(self.ledger_path, "wb") as fh:
            fh.write(self.ledger_bytes)

    def tearDown(self):
        self._td.cleanup()

    @staticmethod
    def _pending_evd(rec, now_s):
        return {
            "official": {"kind": "official_page", "url": rec["canonical_url"],
                         "final_url": rec["canonical_url"], "http_status": 403,
                         "error": None, "body_bytes": 9, "fetched_at": now_s,
                         "body": "Forbidden", "evidence_file": ""},
            "apply": {}, "fallback": {}, "probes": {}, "paths": [],
            "resolved_apply_url": "", "current_text": "", "structured": {}, "errors": [],
        }

    def _run(self, store, called, log, **kwargs):
        def fake_ev(rec, src, run_dir, stats, now_s, sleep_ok=True, **kwargs):
            key = models.job_key(rec["employer_id"], rec["source_job_id"])
            called.append(key)
            return self._pending_evd(rec, now_s)

        with mock.patch.object(collect, "fetch_job_evidence", side_effect=fake_ev):
            return collect.reverify(store, {}, self.run_dir, http_client.Stats(), self.now,
                                    log=log, sleep_ok=False, fixed_now=True, **kwargs)

    def test_default_skips_terminal_and_past_deadline_but_reverifies_others(self):
        store = copy.deepcopy(self.store)
        before = copy.deepcopy(store["records"])
        called, log = [], []
        res = self._run(store, called, log)
        # only verified, pending and TTL/other-expired-without-deadline are fetched
        self.assertEqual(set(called), {"centene:1004", "centene:1005", "centene:1006"})
        self.assertEqual(len(called), 3)
        self.assertEqual({r["job_key"] for r in res}, set(called))
        # skipped records are byte-for-byte untouched (status, last_verified_at, history)
        for key in ("centene:1001", "centene:1002", "centene:1003"):
            self.assertEqual(store["records"][key], before[key], msg=key)
        self.assertEqual(store["records"]["centene:1001"]["status"], "closed")
        self.assertEqual(store["records"]["centene:1002"]["status"], "rejected")
        self.assertEqual(store["records"]["centene:1003"]["status"], "expired")
        self.assertEqual(store["records"]["centene:1003"]["last_verified_at"], T0)
        joined = "\n".join(log)
        self.assertIn("REVERIFY centene:1001: skipped (terminal status=closed)", joined)
        self.assertIn("REVERIFY centene:1002: skipped (terminal status=rejected)", joined)
        self.assertIn("REVERIFY centene:1003: skipped (expired:", joined)
        self.assertNotIn("REVERIFY centene:1004: skipped", joined)
        # revocation ledger file is untouched by reverify
        with open(self.ledger_path, "rb") as fh:
            self.assertEqual(fh.read(), self.ledger_bytes)

    def test_explicit_only_still_forces_recheck_of_closed_record(self):
        store = copy.deepcopy(self.store)
        called, log = [], []
        res = self._run(store, called, log, only={"centene:1001"})
        self.assertEqual(called, ["centene:1001"])
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["job_key"], "centene:1001")

    def test_include_closed_true_rechecks_all_targets(self):
        store = copy.deepcopy(self.store)
        called, log = [], []
        self._run(store, called, log, include_closed=True)
        self.assertEqual(set(called), {f"centene:{j}" for j in ("1001", "1002", "1003", "1004", "1005", "1006")})
        self.assertEqual(len(called), 6)


class RunCycleNoResurrectionTests(unittest.TestCase):
    """Change 3 end-to-end: skipped closed job stays revoked and unpublished."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name
        self.data_root = os.path.join(self.root, "data")
        self.store_path = os.path.join(self.data_root, "store", "jobs.json")
        self.pub_dir = os.path.join(self.data_root, "published")
        self.sources_path = os.path.join(self.data_root, "sources.json")
        self.logs_dir = os.path.join(self.data_root, "logs")
        self.snap_dir = os.path.join(self.data_root, "snapshots")
        self.evidence_dir = os.path.join(self.data_root, "evidence")
        self.audit_path = os.path.join(self.data_root, "audit", "reviews.jsonl")
        self.lock_path = os.path.join(self.data_root, "locks", "run.lock")
        self.bundle_dir = os.path.join(self.root, "bundle")
        for d in (os.path.dirname(self.store_path), self.pub_dir, self.logs_dir,
                  self.snap_dir, self.evidence_dir, os.path.dirname(self.audit_path),
                  os.path.dirname(self.lock_path)):
            os.makedirs(d, exist_ok=True)
        with open(self.sources_path, "w", encoding="utf-8") as fh:
            json.dump({"generated_at": T0, "source_count": 1, "sources": [
                {"employer_id": "centene", "employer_name": "Centene", "status": "active",
                 "ats_platform": "workday_phenom", "automatable": True, "verified_jobs": 0,
                 "consecutive_failures": 0,
                 "fetch": {"mode": "workday_phenom",
                           "workday": {"host": "centene.wd5.myworkdayjobs.com", "tenant": "centene",
                                       "site": "Centene_External"}}}]}, fh)

        self.evroot = os.path.join(self.root, "ev")
        self.fxb = fx.centene_bundle(self.evroot, now=T0)
        ann = copy.deepcopy(self.fxb["ann"])
        open_rec = make_record(jid="1676761", lv=T0, status="verified")
        open_rec.update({
            "canonical_url": self.fxb["rec"]["canonical_url"],
            "apply_url": self.fxb["rec"]["apply_url"],
            "allowed_hosts": self.fxb["rec"]["allowed_hosts"],
            "annotations": copy.deepcopy(ann),
        })
        closed_rec = make_record(jid="1676762", lv=T0, status="closed", valid_until="")
        closed_rec["annotations"] = copy.deepcopy(ann)
        self.store_data = {
            "schema_version": "m5.1", "updated_at": T0, "meta": {},
            "records": {"centene:1676761": open_rec, "centene:1676762": closed_rec},
        }
        with open(self.store_path, "w", encoding="utf-8") as fh:
            json.dump(self.store_data, fh, ensure_ascii=False)

        self.calls = []
        self._patchers = [
            mock.patch.object(config, "STORE_PATH", self.store_path),
            mock.patch.object(config, "PUBLISHED_DIR", self.pub_dir),
            mock.patch.object(config, "SOURCES_PATH", self.sources_path),
            mock.patch.object(config, "LOGS_DIR", self.logs_dir),
            mock.patch.object(config, "SNAPSHOTS_DIR", self.snap_dir),
            mock.patch.object(config, "M51_EVIDENCE", self.evidence_dir),
            mock.patch.object(config, "REVIEWS_PATH", self.audit_path),
            mock.patch.object(run_cycle, "LOCK_PATH", self.lock_path),
            mock.patch.object(build_public, "DEFAULT_BUNDLE", self.bundle_dir),
            mock.patch.object(quality_check, "run_check", return_value={
                "critical_issue_count": 0, "issues": [], "source_degraded": [],
                "log_path": "", "verified_count": 1, "verified_employers": 1}),
        ]
        for p in self._patchers:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self._td.cleanup()

    def _evd(self, now_s):
        abs_files = [os.path.join(self.evroot, p) for p in self.fxb["evidence_files"]]
        return {
            "official": dict(self.fxb["official"]),
            "apply": dict(self.fxb["apply"]),
            "fallback": dict(self.fxb["fallback"]),
            "probes": {}, "paths": abs_files,
            "current_text": self.fxb["rec"]["current_text"],
            "structured": copy.deepcopy(self.fxb["rec"]["structured"]),
            "resolved_apply_url": "", "errors": [],
        }

    def _fake_fetch_evidence(self, rec, src, run_dir, stats, now_s, sleep_ok=True, **kwargs):
        self.calls.append(models.job_key(rec["employer_id"], rec["source_job_id"]))
        return self._evd(now_s)

    def test_cycle_keeps_closed_revoked_and_out_of_payload(self):
        with mock.patch.object(collect, "fetch_job_evidence", side_effect=self._fake_fetch_evidence):
            rc1 = run_cycle.run_cycle(["--now", T0, "--run-id", "perf-e2e-1",
                                       "--no-sleep", "--skip-discover"])
            rc2 = run_cycle.run_cycle(["--now", T0, "--run-id", "perf-e2e-2",
                                       "--no-sleep", "--skip-discover"])
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        # closed record was never fetched; only the open record was reverified twice
        self.assertEqual(self.calls, ["centene:1676761", "centene:1676761"])

        with open(os.path.join(self.logs_dir, "cycle-perf-e2e-2.json"), encoding="utf-8") as fh:
            log2 = json.load(fh)
        self.assertEqual(log2["status"], "ok")
        self.assertTrue(any("REVERIFY centene:1676762: skipped (terminal status=closed)" in ln
                            for ln in log2["log"]))

        with open(self.store_path, encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["records"]["centene:1676762"]["status"], "closed")
        self.assertEqual(saved["records"]["centene:1676762"]["last_verified_at"], T0)

        ledger, err = publish.load_revocations(self.pub_dir)
        self.assertIsNone(err)
        self.assertIn("centene:1676762", ledger["revoked"])
        self.assertNotIn("centene:1676762", ledger.get("restored") or {})

        with open(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME), encoding="utf-8") as fh:
            pub = json.load(fh)
        pub_keys = {models.job_key(j["employer_id"], j["source_job_id"]) for j in pub["jobs"]}
        self.assertEqual(pub_keys, {"centene:1676761"})
        self.assertEqual(pub["total"], 1)


if __name__ == "__main__":
    unittest.main()
