# -*- coding: utf-8 -*-
"""M5.1.1 P0-03 tests: unified ordered run cycle, exclusive run lock, timeout,
failure isolation, schedule examples and cycle logs.

All paths are redirected to isolated temporary directories; discover/reverify/
quality are mocked so no network requests or real data writes happen.
"""
import hashlib
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from datetime import timedelta
from unittest import mock

from tools.jobs import build_public, collect as collect_mod, config, models, publish
from tools.jobs import public_api, quality_check, run_cycle, schedule, store as store_mod
from tools.jobs.tests.helpers import T0, iso_after, make_record, make_store


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


class CycleBase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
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
                 "fetch": {"mode": "workday_phenom"}}]}, fh)
        self.cfg = config.load_config()
        self.now = models.parse_utc(T0)
        self.patchers = [
            mock.patch.object(config, "STORE_PATH", self.store_path),
            mock.patch.object(config, "PUBLISHED_DIR", self.pub_dir),
            mock.patch.object(config, "SOURCES_PATH", self.sources_path),
            mock.patch.object(config, "LOGS_DIR", self.logs_dir),
            mock.patch.object(config, "SNAPSHOTS_DIR", self.snap_dir),
            mock.patch.object(config, "M51_EVIDENCE", self.evidence_dir),
            mock.patch.object(config, "REVIEWS_PATH", self.audit_path),
            mock.patch.object(run_cycle, "LOCK_PATH", self.lock_path),
            mock.patch.object(build_public, "DEFAULT_BUNDLE", self.bundle_dir),
        ]
        for p in self.patchers:
            p.start()
            self.addCleanup(p.stop)

    # -- helpers -----------------------------------------------------------
    def write_store(self, store):
        os.makedirs(os.path.dirname(self.store_path), exist_ok=True)
        with open(self.store_path, "w", encoding="utf-8") as fh:
            json.dump(store, fh, ensure_ascii=False)

    def base_store(self, n=2):
        return make_store(*[make_record(jid=str(1000 + i), lv=T0) for i in range(1, n + 1)])

    def seed_published(self, store, now=None):
        self.write_store(store)
        now_dt = now or self.now
        res = publish.publish(store, now=now_dt, out_dir=self.pub_dir, cfg=self.cfg,
                              generated_at=models.iso(now_dt), store_path=self.store_path)
        self.assertTrue(res["ok"], msg=res)
        return res

    def fake_quality(self, now=None, run_id=None):
        return {"critical_issue_count": 0, "issues": [], "source_degraded": [],
                "log_path": "", "verified_count": 0, "verified_employers": 0}

    def run_one(self, run_id, reverify=None, discover=None, extra=None):
        args = ["--now", T0, "--run-id", run_id, "--no-sleep"] + (extra or [])
        with mock.patch.object(collect_mod, "discover", discover or (lambda *a, **k: ({}, {}))), \
             mock.patch.object(collect_mod, "reverify", reverify or (lambda *a, **k: [])), \
             mock.patch.object(quality_check, "run_check", self.fake_quality):
            return run_cycle.run_cycle(args)

    def read_log(self, run_id):
        with open(os.path.join(self.logs_dir, f"cycle-{run_id}.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def read_pub(self):
        with open(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME), encoding="utf-8") as fh:
            return json.load(fh)

    def api_keys(self, now=None):
        code, _h, payload = public_api.public_response(self.pub_dir, now=now or self.now, cfg=self.cfg)
        return code, {models.job_key(j["employer_id"], j["source_job_id"]) for j in payload["jobs"]}, payload


class P0_03_Cycle(CycleBase):
    def test_C01_cycle_order_and_publish_uses_reverify_result(self):
        store = self.base_store(2)
        self.seed_published(store)
        self.assertEqual(self.read_pub()["total"], 2)

        def close_a(st, *a, **k):
            key = "centene:1001"
            st["records"][key]["status"] = "closed"
            return [{"job_key": key, "status": "closed"}]

        rc = self.run_one("t-order-01", reverify=close_a)
        self.assertEqual(rc, 0)
        log = self.read_log("t-order-01")
        self.assertEqual(log["status"], "ok")
        names = [s["name"] for s in log["steps"]]
        self.assertEqual(names, ["load", "discover", "reverify", "auto_annotate", "persist",
                                 "revocations", "quality", "publish"])
        self.assertLess(names.index("reverify"), names.index("publish"))
        self.assertLess(names.index("revocations"), names.index("publish"))
        self.assertTrue(all(s["status"] == "ok" for s in log["steps"]), msg=log["steps"])
        self.assertTrue(log["publish"]["ok"])
        self.assertEqual(log["publish"]["total"], 1)
        pub = self.read_pub()
        self.assertEqual(pub["total"], 1)
        self.assertEqual([j["source_job_id"] for j in pub["jobs"]], ["1002"])
        code, keys, payload = self.api_keys()
        self.assertEqual(code, 200)
        self.assertEqual(keys, {"centene:1002"})
        self.assertEqual(payload["total"], 1)
        # store persisted with the reverified status and ledger recorded the revocation
        with open(self.store_path, encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["records"]["centene:1001"]["status"], "closed")
        ledger, err = publish.load_revocations(self.pub_dir)
        self.assertIsNone(err)
        self.assertIn("centene:1001", ledger["revoked"])
        self.assertFalse(os.path.exists(self.lock_path))

    def test_C02_running_cycle_blocks_second_trigger_no_early_publish(self):
        store = self.base_store(2)
        self.seed_published(store)
        before = sha256_file(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME))
        ok, info, rec = run_cycle.acquire_lock("other-cycle", models.iso(models.utc_now()), cfg=self.cfg)
        self.assertTrue(ok, msg=info)
        self.assertFalse(rec)
        try:
            rc = self.run_one("t-locked-01")
        finally:
            run_cycle.release_lock("other-cycle", token=info["token"])
        self.assertEqual(rc, 2)
        log = self.read_log("t-locked-01")
        self.assertEqual(log["status"], "locked")
        self.assertEqual(log["steps"], [])
        self.assertEqual(before, sha256_file(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME)))
        self.assertEqual(self.read_pub()["total"], 2)

    def test_C03_two_simultaneous_cycles_single_publish(self):
        # Use wall-clock-fresh records: the lock age check compares the lock's
        # started_at against time.time(), so a pinned --now would look stale.
        now_iso = models.iso(models.utc_now())
        store = make_store(*[make_record(jid=str(1000 + i), lv=now_iso) for i in range(1, 3)])
        self.write_store(store)
        started = threading.Event()
        release = threading.Event()

        def slow_discover(*a, **k):
            started.set()
            release.wait(5)
            return ({}, {})

        calls = []
        orig_build = build_public.build_bundle

        def wrapped(*a, **k):
            calls.append(1)
            return orig_build(*a, **k)

        out = {}
        with mock.patch.object(collect_mod, "discover", slow_discover), \
             mock.patch.object(collect_mod, "reverify", lambda *a, **k: []), \
             mock.patch.object(quality_check, "run_check", self.fake_quality), \
             mock.patch.object(build_public, "build_bundle", wrapped):
            def run_a():
                out["a"] = run_cycle.run_cycle(["--run-id", "t-conc-a", "--no-sleep"])
            t = threading.Thread(target=run_a)
            t.start()
            self.assertTrue(started.wait(5), "cycle A never reached discover")
            rc_b = run_cycle.run_cycle(["--run-id", "t-conc-b", "--no-sleep"])
            release.set()
            t.join(15)
        self.assertFalse(t.is_alive())
        self.assertEqual(out.get("a"), 0)
        self.assertEqual(rc_b, 2)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.read_log("t-conc-a")["status"], "ok")
        self.assertEqual(self.read_log("t-conc-b")["status"], "locked")
        self.assertEqual(self.read_pub()["total"], 2)
        code, keys, _payload = self.api_keys(now=models.parse_utc(now_iso))
        self.assertEqual(code, 200)
        self.assertEqual(len(keys), 2)
        self.assertFalse(os.path.exists(self.lock_path))

    def test_C04_reverify_failure_does_not_publish(self):
        store = self.base_store(2)
        self.seed_published(store)
        before = sha256_file(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME))

        def fail_reverify(*a, **k):
            raise RuntimeError("upstream down")

        rc = self.run_one("t-rev-fail-01", reverify=fail_reverify)
        self.assertEqual(rc, 0)  # degraded, not fatal
        log = self.read_log("t-rev-fail-01")
        self.assertEqual(log["status"], "degraded")
        rev = [s for s in log["steps"] if s["name"] == "reverify"][0]
        self.assertEqual(rev["status"], "error")
        self.assertIn("upstream down", rev["error"])
        pub_step = [s for s in log["steps"] if s["name"] == "publish"][0]
        self.assertEqual(pub_step["status"], "skipped")
        self.assertEqual(pub_step["reason"], "reverify_failed")
        self.assertFalse(log["publish"]["attempted"])
        self.assertEqual(before, sha256_file(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME)))
        self.assertEqual(self.read_pub()["total"], 2)
        self.assertFalse(os.path.exists(self.lock_path))

    def test_C05a_known_closed_withdrawn_when_reverify_fails(self):
        store = self.base_store(2)
        self.seed_published(store)
        store["records"]["centene:1001"]["status"] = "closed"
        self.write_store(store)
        # published snapshot still contains both jobs
        self.assertEqual(self.read_pub()["total"], 2)

        def fail_reverify(*a, **k):
            raise RuntimeError("reverify failed")

        rc = self.run_one("t-closed-fail-01", reverify=fail_reverify)
        self.assertEqual(rc, 0)
        log = self.read_log("t-closed-fail-01")
        self.assertEqual(log["status"], "degraded")
        # revocation ledger updated even though publish was skipped
        ledger, err = publish.load_revocations(self.pub_dir)
        self.assertIsNone(err)
        self.assertIn("centene:1001", ledger["revoked"])
        code, keys, payload = self.api_keys()
        self.assertEqual(code, 200)
        self.assertEqual(keys, {"centene:1002"})
        self.assertEqual(payload["total"], 1)

    def test_C05b_known_closed_withdrawn_when_publish_fails(self):
        store = self.base_store(2)
        self.seed_published(store)
        store["records"]["centene:1001"]["status"] = "closed"
        self.write_store(store)
        with mock.patch.object(build_public, "build_bundle",
                               return_value={"ok": False, "error": "disk_full"}):
            rc = self.run_one("t-closed-pubfail-01")
        self.assertEqual(rc, 0)
        log = self.read_log("t-closed-pubfail-01")
        self.assertEqual(log["status"], "degraded")
        pub_step = [s for s in log["steps"] if s["name"] == "publish"][0]
        self.assertEqual(pub_step["status"], "error")
        self.assertIn("disk_full", pub_step["error"])
        ledger, _err = publish.load_revocations(self.pub_dir)
        self.assertIn("centene:1001", ledger["revoked"])
        code, keys, _payload = self.api_keys()
        self.assertEqual(code, 200)
        self.assertEqual(keys, {"centene:1002"})
        self.assertFalse(os.path.exists(self.lock_path))

    def test_C06_next_cycle_recovers_after_failure(self):
        store = self.base_store(2)
        self.seed_published(store)

        def fail_reverify(*a, **k):
            raise RuntimeError("transient failure")

        rc1 = self.run_one("t-recover-01", reverify=fail_reverify)
        self.assertEqual(rc1, 0)
        self.assertEqual(self.read_log("t-recover-01")["status"], "degraded")
        self.assertEqual(self.read_pub()["total"], 2)

        def close_a(st, *a, **k):
            st["records"]["centene:1001"]["status"] = "closed"
            return [{"job_key": "centene:1001", "status": "closed"}]

        rc2 = self.run_one("t-recover-02", reverify=close_a)
        self.assertEqual(rc2, 0)
        log2 = self.read_log("t-recover-02")
        self.assertEqual(log2["status"], "ok")
        self.assertTrue(log2["publish"]["ok"])
        self.assertEqual(log2["publish"]["total"], 1)
        self.assertEqual(self.read_pub()["total"], 1)
        self.assertTrue(os.path.exists(os.path.join(self.logs_dir, "cycle-t-recover-01.json")))
        self.assertTrue(os.path.exists(os.path.join(self.logs_dir, "cycle-t-recover-02.json")))
        self.assertFalse(os.path.exists(self.lock_path))

    def test_C07_schedule_examples_use_unified_entry(self):
        s = schedule.build_schedule(self.cfg)
        active_cron = [ln for ln in s["cron"].splitlines()
                       if ln.strip() and not ln.strip().startswith("#")]
        self.assertTrue(any("tools.jobs.run_cycle" in ln for ln in active_cron), msg=active_cron)
        self.assertFalse(any("tools.jobs.build_public" in ln for ln in active_cron), msg=active_cron)
        self.assertFalse(any("tools.jobs.collect" in ln for ln in active_cron), msg=active_cron)
        xml = s["windows_task_xml"]
        self.assertIn("<Arguments>-m tools.jobs.run_cycle</Arguments>", xml)
        self.assertNotIn("tools.jobs.build_public", xml)
        self.assertNotIn("tools.jobs.collect", xml)
        self.assertIn("PT12H", xml)
        readme = s["readme"].lower()
        self.assertIn("not registered", readme)
        self.assertIn("run_cycle", readme)
        # manual entries are retained as comments / readme
        self.assertIn("--mode discover", s["cron"])
        self.assertIn("--mode reverify", s["cron"])
        self.assertIn("build_public", s["cron"])
        self.assertEqual(s["frequencies"]["frontend_refresh_minutes"], 5)

    def test_C08_cycle_log_contains_required_fields(self):
        store = self.base_store(2)
        self.seed_published(store)
        rc = self.run_one("t-log-01")
        self.assertEqual(rc, 0)
        log = self.read_log("t-log-01")
        for field in ("run_id", "mode", "status", "started_at_utc", "finished_at_utc",
                      "elapsed_seconds", "now_utc", "summary_now_utc", "timeout_seconds",
                      "timed_out", "lock", "steps", "requests", "discovery",
                      "discovery_by_source", "verification", "verification_counts",
                      "store_statuses", "store_total_records", "publish", "quality", "log"):
            self.assertIn(field, log, msg=field)
        self.assertEqual(log["run_id"], "t-log-01")
        self.assertEqual(log["mode"], "cycle")
        self.assertEqual(log["status"], "ok")
        self.assertEqual(log["started_at_utc"], T0)
        self.assertTrue(log["finished_at_utc"])
        self.assertGreaterEqual(log["elapsed_seconds"], 0)
        for st in log["steps"]:
            for k in ("name", "status", "elapsed_seconds", "started_at_utc", "finished_at_utc"):
                self.assertIn(k, st, msg=st)
        self.assertTrue(log["lock"]["acquired"])
        self.assertFalse(log["lock"]["recovered_stale"])
        self.assertTrue(log["lock"]["lock_path"].endswith("run.lock"))
        with open(os.path.join(self.logs_dir, "cycle-t-log-01.log"), encoding="utf-8") as fh:
            txt = fh.read()
        self.assertIn("CYCLE t-log-01 start=", txt)
        self.assertIn("DONE status=ok", txt)
        self.assertEqual(txt.strip().splitlines(), log["log"])
        # store snapshot written for this run
        self.assertTrue(os.path.exists(os.path.join(self.snap_dir, "t-log-01", "store.json")))

    def test_timeout_skips_publish_and_releases_lock(self):
        store = self.base_store(2)
        self.seed_published(store)
        before = sha256_file(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME))

        def slow_discover(*a, **k):
            time.sleep(0.6)
            return ({}, {})

        with mock.patch.object(collect_mod, "discover", slow_discover), \
             mock.patch.object(collect_mod, "reverify", lambda *a, **k: []), \
             mock.patch.object(quality_check, "run_check", self.fake_quality):
            rc = run_cycle.run_cycle(["--now", T0, "--run-id", "t-timeout-01",
                                      "--timeout", "0.3", "--no-sleep"])
        self.assertEqual(rc, 1)
        log = self.read_log("t-timeout-01")
        self.assertEqual(log["status"], "timeout")
        self.assertTrue(log["timed_out"])
        pub_step = [s for s in log["steps"] if s["name"] == "publish"][0]
        self.assertEqual(pub_step["status"], "skipped")
        self.assertEqual(pub_step["reason"], "timed_out")
        self.assertFalse(log["publish"]["attempted"])
        self.assertEqual(before, sha256_file(os.path.join(self.pub_dir, publish.PUBLIC_FILENAME)))
        self.assertFalse(os.path.exists(self.lock_path))

    def test_cycle_error_releases_lock_and_logs_error(self):
        with open(self.store_path, "w", encoding="utf-8") as fh:
            fh.write("{broken store")
        rc = self.run_one("t-err-01")
        self.assertEqual(rc, 1)
        log = self.read_log("t-err-01")
        self.assertEqual(log["status"], "error")
        self.assertIn("error", log)
        self.assertIn("JSONDecodeError", log["error"])
        self.assertEqual(log["steps"][0]["name"], "load")
        self.assertEqual(log["steps"][0]["status"], "error")
        self.assertFalse(os.path.exists(self.lock_path))


class RunLockTests(CycleBase):
    def test_active_lock_blocks_and_release_requires_token(self):
        ok, info, rec = run_cycle.acquire_lock("holder", models.iso(models.utc_now()), cfg=self.cfg)
        self.assertTrue(ok, msg=info)
        self.assertFalse(rec)
        ok2, info2, rec2 = run_cycle.acquire_lock("intruder", models.iso(models.utc_now()), cfg=self.cfg)
        self.assertFalse(ok2)
        self.assertFalse(rec2)
        self.assertEqual(info2["existing"]["run_id"], "holder")
        self.assertFalse(run_cycle.release_lock("intruder", token=info["token"]))
        self.assertFalse(run_cycle.release_lock("holder", token="wrong-token"))
        self.assertTrue(os.path.exists(self.lock_path))
        self.assertTrue(run_cycle.release_lock("holder", token=info["token"]))
        self.assertFalse(os.path.exists(self.lock_path))

    def test_stale_lock_recovered_by_age_corrupt_and_dead_pid(self):
        # 1) age-stale lock from a previous run
        old_start = models.iso(models.utc_now() - timedelta(hours=2))
        with open(self.lock_path, "w", encoding="utf-8") as fh:
            json.dump({"pid": os.getpid(), "host": socket.gethostname(), "run_id": "old",
                       "started_at": old_start, "token": "oldtok"}, fh)
        ok, info, rec = run_cycle.acquire_lock("new-1", models.iso(models.utc_now()), cfg=self.cfg)
        self.assertTrue(ok)
        self.assertTrue(rec)
        self.assertTrue(info["recovered_stale"])
        self.assertTrue(run_cycle.release_lock("new-1", token=info["token"]))
        # 2) corrupt lock file older than stale threshold
        with open(self.lock_path, "w", encoding="utf-8") as fh:
            fh.write("not-json")
        old_ts = time.time() - 4000
        os.utime(self.lock_path, (old_ts, old_ts))
        ok2, info2, rec2 = run_cycle.acquire_lock("new-2", models.iso(models.utc_now()), cfg=self.cfg)
        self.assertTrue(ok2)
        self.assertTrue(rec2)
        self.assertTrue(run_cycle.release_lock("new-2", token=info2["token"]))
        # 3) fresh lock left by a dead process on this host
        with open(self.lock_path, "w", encoding="utf-8") as fh:
            json.dump({"pid": 999999, "host": socket.gethostname(), "run_id": "dead",
                       "started_at": models.iso(models.utc_now()), "token": "deadtok"}, fh)
        ok3, info3, rec3 = run_cycle.acquire_lock("new-3", models.iso(models.utc_now()), cfg=self.cfg)
        self.assertTrue(ok3, msg=info3)
        self.assertTrue(rec3)
        self.assertTrue(run_cycle.release_lock("new-3", token=info3["token"]))
        self.assertFalse(os.path.exists(self.lock_path))


if __name__ == "__main__":
    unittest.main()
