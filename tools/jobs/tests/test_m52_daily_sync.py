# -*- coding: utf-8 -*-
"""M5.2 Authorization-B daily_sync_job tests (no network, no real KV/store).

Covers: run_cycle lock conflict, quality critical block, production/preview KV
id isolation, >55% warning / >60% block + warn-only PARTIAL, 24h/48h stale
supply alert levels, payload leakage/non-https/duplicate gates, minimum
thresholds, dry-run zero-writes, and successful sync + state bookkeeping.
"""
import copy
import json
import os
import tempfile
import unittest
from datetime import timedelta
from unittest import mock

from tools.jobs import cloudflare_sync, config, daily_sync_job, models, publish, run_cycle
from tools.jobs.tests.helpers import T0, iso_after, make_record, make_store


class DailySyncBase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = self._td.name
        self.pub_dir = os.path.join(self.root, "published")
        self.log_dir = os.path.join(self.root, "logs")
        self.state_path = os.path.join(self.root, "schedule", "daily_sync_state.json")
        self.lock_path = os.path.join(self.root, "locks", "run.lock")
        os.makedirs(self.log_dir, exist_ok=True)
        self.cfg = copy.deepcopy(config.load_config())
        self.now = models.parse_utc(T0)

    def make_published(self, distribution, tag="v1"):
        records = []
        n = 0
        for emp, count in distribution.items():
            for i in range(count):
                n += 1
                jid = f"{tag}{n:04d}"
                rec = make_record(
                    jid=jid, employer_id=emp, employer_name=emp.title(),
                    lv=T0, title=f"Utilization Review Nurse {emp} {i}")
                records.append(rec)
        store = make_store(*records)
        out = os.path.join(self.root, f"pub-{tag}")
        res = publish.publish(store, now=self.now, out_dir=out)
        self.assertTrue(res.get("ok"), msg=res.get("errors"))
        self.pub_dir = out
        return out

    def quality_ok(self, verified, employers, issues=None, critical=0):
        return {
            "critical_issue_count": critical,
            "verified_count": verified,
            "verified_employers": employers,
            "max_employer_share": 0.0,
            "issues": issues or [],
            "log_path": os.path.join(self.log_dir, "quality-fake.json"),
        }

    def runner_ok(self, called=None):
        def _run(rid, nd):
            if called is not None:
                called.append((rid, nd))
            return {"rc": 0, "summary": {"status": "ok", "steps": [
                {"name": "load", "status": "ok", "elapsed_seconds": 0.01}]},
                "log_path": os.path.join(self.log_dir, f"cycle-{rid}.json")}
        return _run

    def run_job(self, **kw):
        params = dict(
            target_env="production",
            kv_namespace_id=daily_sync_job.PRODUCTION_KV_ID,
            dry_run=False,
            now=self.now,
            run_id=kw.pop("run_id", "daily-test"),
            cycle_runner=self.runner_ok(),
            quality_fn=kw.pop("quality_fn", lambda nd, rid: self.quality_ok(15, 5)),
            kv=kw.pop("kv", cloudflare_sync.MemoryKV()),
            state_path=self.state_path,
            log_dir=self.log_dir,
            published_dir=self.pub_dir,
            cfg=self.cfg,
            cycle_args=[],
        )
        params.update(kw)
        with mock.patch.object(run_cycle, "LOCK_PATH", self.lock_path):
            return daily_sync_job.execute(**params)


class LockAndConflicts(DailySyncBase):
    def test_lock_conflict_exits_2_without_running_cycle_or_sync(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        called = []
        kv = cloudflare_sync.MemoryKV({"remote-rn.active": "KEEP"})
        holder_now = daily_sync_job._now_iso()
        with mock.patch.object(run_cycle, "LOCK_PATH", self.lock_path):
            ok, info, _ = run_cycle.acquire_lock("holder-run", holder_now, cfg=self.cfg)
            self.assertTrue(ok, info)
            try:
                code, summary = daily_sync_job.execute(
                    target_env="production",
                    kv_namespace_id=daily_sync_job.PRODUCTION_KV_ID,
                    dry_run=True, now=self.now, run_id="daily-lock-test",
                    cycle_runner=self.runner_ok(called),
                    quality_fn=lambda nd, rid: self.quality_ok(15, 5),
                    kv=kv, state_path=self.state_path, log_dir=self.log_dir,
                    published_dir=self.pub_dir, cfg=self.cfg)
            finally:
                run_cycle.release_lock("holder-run", token=info.get("token"))
        self.assertEqual(code, 2)
        self.assertEqual(summary["status"], "locked")
        self.assertEqual(summary["errors"], ["lock_conflict"])
        self.assertEqual(called, [])
        self.assertEqual(kv.get(cloudflare_sync.ACTIVE_KEY), "KEEP")
        self.assertFalse(summary["sync_attempted"])
        self.assertFalse(os.path.exists(self.state_path))

    def test_lock_is_released_after_successful_run(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        code, summary = self.run_job()
        self.assertEqual(code, 0, msg=summary)
        self.assertFalse(os.path.exists(self.lock_path))
        self.assertTrue(summary["lock"]["acquired"])

    def test_cycle_failure_or_degraded_blocks_sync(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        kv = cloudflare_sync.MemoryKV()
        code, summary = self.run_job(
            cycle_runner=lambda rid, nd: {"rc": 1, "summary": {"status": "error"}, "log_path": ""}, kv=kv)
        self.assertEqual(code, 1)
        self.assertEqual(summary["status"], "error")
        self.assertIn("cycle_failed_rc_1", summary["errors"])
        self.assertEqual(kv.data, {})
        code2, summary2 = self.run_job(
            cycle_runner=lambda rid, nd: {"rc": 0, "summary": {"status": "degraded"}, "log_path": ""},
            kv=cloudflare_sync.MemoryKV())
        self.assertEqual(code2, 3)
        self.assertIn("CYCLE_STATUS_DEGRADED", summary2["gates"]["failures"])


class GateBlocks(DailySyncBase):
    def test_quality_critical_blocks_overwrite_and_kv_unchanged(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        kv = cloudflare_sync.MemoryKV({"remote-rn.active": "OLD-VALID"})
        rep = self.quality_ok(15, 5, issues=[
            {"job_key": "e1:v10001", "type": "duplicate_job"},
            {"job_key": "e2:v10004", "type": "field_compliance"}], critical=2)
        code, summary = self.run_job(quality_fn=lambda nd, rid: rep, kv=kv)
        self.assertEqual(code, 3)
        self.assertEqual(summary["status"], "blocked")
        self.assertIn("QUALITY_CRITICAL", summary["gates"]["failures"])
        self.assertIn("DUPLICATE_JOB", summary["gates"]["failures"])
        self.assertEqual(kv.get(cloudflare_sync.ACTIVE_KEY), "OLD-VALID")
        self.assertFalse(summary["sync_attempted"])
        self.assertFalse(os.path.exists(self.state_path))

    def test_payload_internal_field_leak_non_https_and_duplicate_blocked(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        base = cloudflare_sync.build_sync_payload(self.pub_dir, now=self.now)

        leak = copy.deepcopy(base)
        leak["jobs"][0]["review_reason"] = "internal review notes"
        code, summary = self.run_job(payload_builder=lambda nd, pd: leak)
        self.assertEqual(code, 3)
        self.assertIn("INTERNAL_FIELD_LEAK", summary["gates"]["failures"])

        http = copy.deepcopy(base)
        http["jobs"][0]["apply_url"] = "http://insecure.example.com/apply"
        code, summary = self.run_job(payload_builder=lambda nd, pd: http)
        self.assertEqual(code, 3)
        self.assertIn("NON_HTTPS", summary["gates"]["failures"])

        dup = copy.deepcopy(base)
        dup["jobs"].append(copy.deepcopy(dup["jobs"][0]))
        code, summary = self.run_job(payload_builder=lambda nd, pd: dup)
        self.assertEqual(code, 3)
        self.assertIn("DUPLICATE_JOB", summary["gates"]["failures"])

        bad_status = copy.deepcopy(base)
        bad_status["status"] = "degraded"
        code, summary = self.run_job(payload_builder=lambda nd, pd: bad_status)
        self.assertEqual(code, 3)
        self.assertIn("PAYLOAD_STATUS_NOT_OK", summary["gates"]["failures"])

    def test_published_store_mismatch_issue_blocks(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        rep = self.quality_ok(15, 5, issues=[{"type": "published_store_mismatch"}], critical=0)
        code, summary = self.run_job(quality_fn=lambda nd, rid: rep)
        self.assertEqual(code, 3)
        self.assertIn("PUBLISHED_STORE_MISMATCH", summary["gates"]["failures"])

    def test_minimum_jobs_and_employers_thresholds(self):
        self.make_published({"e1": 2, "e2": 2, "e3": 2, "e4": 2, "e5": 2}, tag="small")
        code, summary = self.run_job()
        self.assertEqual(code, 3)
        self.assertIn("MIN_VERIFIED_JOBS", summary["gates"]["failures"])
        self.make_published({"e1": 8, "e2": 8}, tag="fewemp")
        code2, summary2 = self.run_job()
        self.assertEqual(code2, 3)
        self.assertIn("MIN_VERIFIED_EMPLOYERS", summary2["gates"]["failures"])
        self.assertNotIn("EMPLOYER_CONCENTRATION_EXCEEDED", summary2["gates"]["failures"])  # 50%


class EmployerConcentration(DailySyncBase):
    def test_above_55_warns_and_still_syncs(self):
        # 16 jobs, 6 employers, max = 9/16 = 56.25% (>55%, <=60%)
        self.make_published({"big": 9, "a": 2, "b": 2, "c": 1, "d": 1, "e": 1}, tag="w55")
        kv = cloudflare_sync.MemoryKV()
        code, summary = self.run_job(kv=kv)
        self.assertEqual(code, 0, msg=summary)
        self.assertEqual(summary["concentration"]["level"], "warning")
        self.assertEqual(summary["concentration"]["action"], "warn")
        self.assertIn("EMPLOYER_CONCENTRATION_WARNING", summary["gates"]["warnings"])
        self.assertTrue(any(a["code"] == "EMPLOYER_CONCENTRATION_WARNING" for a in summary["alerts"]))
        self.assertEqual(kv.get(cloudflare_sync.ACTIVE_KEY) is None, False)
        self.assertEqual(summary["status"], "success")

    def test_above_60_blocks_by_default(self):
        # 15 jobs, 6 employers, max = 10/15 = 66.67% (>60%)
        self.make_published({"big": 10, "a": 1, "b": 1, "c": 1, "d": 1, "e": 1}, tag="b60")
        kv = cloudflare_sync.MemoryKV({"remote-rn.active": "OLD"})
        code, summary = self.run_job(kv=kv)
        self.assertEqual(code, 3)
        self.assertEqual(summary["concentration"]["level"], "blocked")
        self.assertEqual(summary["concentration"]["action"], "blocked")
        self.assertIn("EMPLOYER_CONCENTRATION_EXCEEDED", summary["gates"]["failures"])
        self.assertEqual(kv.get(cloudflare_sync.ACTIVE_KEY), "OLD")
        self.assertFalse(summary["sync_attempted"])

    def test_above_60_warn_only_config_marks_partial_and_never_silent(self):
        self.make_published({"big": 10, "a": 1, "b": 1, "c": 1, "d": 1, "e": 1}, tag="p60")
        self.cfg["daily_sync"]["block_on_employer_concentration"] = False
        kv = cloudflare_sync.MemoryKV()
        code, summary = self.run_job(kv=kv)
        self.assertEqual(code, 0, msg=summary)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["concentration"]["level"], "partial")
        self.assertEqual(summary["concentration"]["action"], "warn_only")
        self.assertIn("EMPLOYER_CONCENTRATION_EXCEEDED_WARN_ONLY", summary["gates"]["warnings"])
        self.assertTrue(any(a["code"] == "EMPLOYER_CONCENTRATION_PARTIAL" for a in summary["alerts"]))
        self.assertIsNotNone(kv.get(cloudflare_sync.ACTIVE_KEY))


class SupplyFreshness(DailySyncBase):
    def test_assess_24h_warning_48h_critical_levels(self):
        cfg = self.cfg
        s_ok = daily_sync_job.assess_supply_freshness(
            {"last_valid_supply_at": iso_after(T0, hours=-24)}, self.now, cfg)
        self.assertEqual(s_ok["level"], "ok")
        s_warn = daily_sync_job.assess_supply_freshness(
            {"last_valid_supply_at": iso_after(T0, hours=-25)}, self.now, cfg)
        self.assertEqual(s_warn["level"], "warning")
        self.assertFalse(s_warn["downgrade_recommendation"])
        self.assertGreater(s_warn["stale_hours"], 24)
        s_crit = daily_sync_job.assess_supply_freshness(
            {"last_valid_supply_at": iso_after(T0, hours=-48)}, self.now, cfg)
        self.assertEqual(s_crit["level"], "critical")
        self.assertTrue(s_crit["downgrade_recommendation"])
        self.assertIn("M5.2-Production-Runbook.md §5-§6", s_crit["message"])
        self.assertNotIn("Runbook §6", s_crit["message"])
        self.assertIn("sample/off", s_crit["message"])
        self.assertIn("never changes GitHub repo variables", s_crit["message"])
        s_none = daily_sync_job.assess_supply_freshness({}, self.now, cfg)
        self.assertEqual(s_none["level"], "ok")
        self.assertIsNone(s_none["stale_hours"])

    def test_stale_state_alert_in_summary_and_timestamp_updated_on_success(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        old = iso_after(T0, hours=-50)
        daily_sync_job.write_state(self.state_path, {"last_valid_supply_at": old})
        code, summary = self.run_job()
        self.assertEqual(code, 0, msg=summary)
        self.assertEqual(summary["supply_freshness"]["level"], "critical")
        self.assertTrue(summary["supply_freshness"]["downgrade_recommendation"])
        self.assertEqual(summary["supply_freshness"]["last_valid_supply_at"], old)
        self.assertTrue(summary["supply_freshness"]["recovered_by_this_run"])
        self.assertTrue(any(a["code"] == "SUPPLY_STALE_CRITICAL" for a in summary["alerts"]))
        new_state = daily_sync_job.read_state(self.state_path)
        self.assertEqual(new_state["last_valid_supply_at"], T0)
        self.assertEqual(new_state["last_run_id"], "daily-test")
        self.assertTrue(summary["state_written"])

    def test_failed_gate_does_not_refresh_supply_timestamp(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        old = iso_after(T0, hours=-30)
        daily_sync_job.write_state(self.state_path, {"last_valid_supply_at": old})
        rep = self.quality_ok(15, 5, critical=1)
        code, summary = self.run_job(quality_fn=lambda nd, rid: rep)
        self.assertEqual(code, 3)
        self.assertTrue(any(a["code"] == "SUPPLY_STALE_WARNING" for a in summary["alerts"]))
        self.assertEqual(daily_sync_job.read_state(self.state_path)["last_valid_supply_at"], old)
        self.assertFalse(summary["state_written"])


class TargetIsolation(DailySyncBase):
    def test_production_refuses_preview_kv_id(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        called = []
        kv = cloudflare_sync.MemoryKV({"remote-rn.active": "PROD"})
        code, summary = self.run_job(
            target_env="production", kv_namespace_id=daily_sync_job.PREVIEW_KV_ID,
            cycle_runner=self.runner_ok(called), kv=kv)
        self.assertEqual(code, 4)
        self.assertEqual(summary["status"], "config_error")
        self.assertIn("preview_kv_id_rejected_for_production", summary["errors"])
        self.assertEqual(called, [])
        self.assertEqual(kv.get(cloudflare_sync.ACTIVE_KEY), "PROD")
        self.assertFalse(summary["sync_attempted"])

    def test_preview_refuses_production_kv_id(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        called = []
        kv = cloudflare_sync.MemoryKV({"remote-rn.active": "PREVIEW-OLD"})
        code, summary = self.run_job(
            target_env="preview", kv_namespace_id=daily_sync_job.PRODUCTION_KV_ID,
            cycle_runner=self.runner_ok(called), kv=kv)
        self.assertEqual(code, 4)
        self.assertIn("production_kv_id_rejected_for_preview", summary["errors"])
        self.assertEqual(called, [])
        self.assertEqual(kv.get(cloudflare_sync.ACTIVE_KEY), "PREVIEW-OLD")

    def test_unknown_kv_id_is_rejected(self):
        id1, e1 = daily_sync_job.resolve_namespace("production", "some-other-id")
        self.assertIsNone(id1)
        self.assertEqual(e1, "kv_namespace_id_not_authorized_for_target_env")
        id2, e2 = daily_sync_job.resolve_namespace("preview", None)
        self.assertEqual(id2, daily_sync_job.PREVIEW_KV_ID)
        self.assertIsNone(e2)
        id3, e3 = daily_sync_job.resolve_namespace("production", None)
        self.assertEqual(id3, daily_sync_job.PRODUCTION_KV_ID)
        self.assertIsNone(e3)

    def test_default_namespace_ids_are_isolated(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        code, summary = self.run_job(target_env="production", kv_namespace_id=None, dry_run=True)
        self.assertEqual(code, 0, msg=summary)
        self.assertEqual(summary["kv_namespace_id"], daily_sync_job.PRODUCTION_KV_ID)
        code2, summary2 = self.run_job(target_env="preview", kv_namespace_id=None, dry_run=True)
        self.assertEqual(code2, 0, msg=summary2)
        self.assertEqual(summary2["kv_namespace_id"], daily_sync_job.PREVIEW_KV_ID)


class DryRunAndSync(DailySyncBase):
    def test_dry_run_builds_and_validates_payload_with_zero_cloud_or_state_writes(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        kv = cloudflare_sync.MemoryKV({"remote-rn.active": "UNTOUCHED"})
        called = []
        code, summary = self.run_job(dry_run=True, kv=kv, cycle_runner=self.runner_ok(called))
        self.assertEqual(code, 0, msg=summary)
        self.assertEqual(called, [])
        self.assertTrue(summary["cycle"].get("skipped"))
        self.assertTrue(summary["dry_run"])
        self.assertFalse(summary["sync_attempted"])
        self.assertFalse(summary["sync_ok"])
        self.assertTrue(summary["payload"]["validated"])
        self.assertEqual(summary["payload"]["total"], 15)
        self.assertEqual(summary["payload"]["employer_count"], 5)
        self.assertEqual(summary["payload"]["validation_error_count"], 0)
        self.assertEqual(kv.data, {"remote-rn.active": "UNTOUCHED"})
        self.assertFalse(os.path.exists(self.state_path))
        self.assertFalse(summary["state_written"])
        with open(summary["summary_path"], encoding="utf-8") as fh:
            raw = fh.read()
        for secret_marker in ("Bearer ", "oauth_token", "api.cloudflare.com", "Authorization"):
            self.assertNotIn(secret_marker, raw)

    def test_successful_sync_writes_memory_kv_updates_state_and_summary_is_sanitized(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        kv = cloudflare_sync.MemoryKV()
        code, summary = self.run_job(kv=kv)
        self.assertEqual(code, 0, msg=summary)
        self.assertEqual(summary["status"], "success")
        self.assertTrue(summary["sync_attempted"])
        self.assertTrue(summary["sync_ok"])
        self.assertTrue(summary["payload"]["sync_ok"])
        active = json.loads(kv.get(cloudflare_sync.ACTIVE_KEY))
        self.assertEqual(len(active["jobs"]), 15)
        self.assertEqual(summary["sync"]["total"], 15)
        self.assertTrue(os.path.exists(summary["summary_path"]))
        with open(summary["summary_path"], encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["exit_code"], 0)
        self.assertEqual(saved["status"], "success")
        self.assertNotIn("token", json.dumps(saved, ensure_ascii=False).lower())
        st = daily_sync_job.read_state(self.state_path)
        self.assertEqual(st["last_valid_supply_at"], T0)
        self.assertEqual(st["last_verified_count"], 15)
        self.assertEqual(st["last_employer_count"], 5)
        # no lock left behind
        self.assertFalse(os.path.exists(self.lock_path))

    def test_sync_exception_is_nonzero_and_does_not_update_state(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        kv = cloudflare_sync.MemoryKV()

        def boom(payload, client):
            raise RuntimeError(
                "kv_put_failed_http_500 Bearer super-secret-token "
                "CLOUDFLARE_API_TOKEN=env-leak-value refresh_token=\"refresh-leak-value\"")
        code, summary = self.run_job(kv=kv, sync_fn=boom)
        self.assertEqual(code, 1)
        self.assertEqual(summary["status"], "error")
        self.assertFalse(summary["sync_ok"])
        self.assertFalse(os.path.exists(self.state_path))
        with open(summary["summary_path"], encoding="utf-8") as fh:
            raw = fh.read()
        for secret_marker in ("super-secret-token", "env-leak-value", "refresh-leak-value",
                              "CLOUDFLARE_API_TOKEN=env"):
            self.assertNotIn(secret_marker, raw)
        self.assertIn("[REDACTED]", raw)


class PostCycleClock(DailySyncBase):
    def _store_with_fresh_verification(self, lv_iso):
        records = []
        n = 0
        for emp in ("centene", "e2", "e3", "e4", "e5"):
            for i in range(3):
                n += 1
                records.append(make_record(
                    jid=f"c{n:04d}", employer_id=emp, employer_name=emp.title(),
                    lv=lv_iso, evidence_path="README.md",
                    title=f"Utilization Review Nurse {emp} {i}"))
        return make_store(*records)

    def test_post_cycle_wall_clock_refreshes_when_now_not_fixed(self):
        # Wall-clock mode (now=None): the cycle takes 15 minutes and reverify
        # writes last_verified_at mid-cycle. The post-cycle gate/payload/sync/
        # state accounting must use the refreshed wall clock, not start time.
        start = models.parse_utc(T0)
        end = start + timedelta(minutes=15)
        fresh_lv = models.iso(end - timedelta(minutes=1))
        store = self._store_with_fresh_verification(fresh_lv)
        store_path = os.path.join(self.root, "store", "jobs.json")
        os.makedirs(os.path.dirname(store_path), exist_ok=True)
        with open(store_path, "w", encoding="utf-8") as fh:
            json.dump(store, fh)
        out = os.path.join(self.root, "pub-refresh")
        res = publish.publish(store, now=end, out_dir=out, cfg=self.cfg)
        self.assertTrue(res.get("ok"), msg=res.get("errors"))
        sources_path = os.path.join(self.root, "sources.json")
        with open(sources_path, "w", encoding="utf-8") as fh:
            json.dump({"generated_at": T0, "source_count": 0, "sources": []}, fh)
        kv = cloudflare_sync.MemoryKV()
        cycle_calls = []

        def cycle_runner(rid, nd):
            cycle_calls.append((rid, nd))
            return {"rc": 0, "summary": {"status": "ok", "steps": [
                {"name": "reverify", "status": "ok", "elapsed_seconds": 900.0}]},
                "log_path": os.path.join(self.log_dir, f"cycle-{rid}.json")}

        with mock.patch.object(models, "utc_now", side_effect=[start, end]) as m_now, \
                mock.patch.object(run_cycle, "LOCK_PATH", self.lock_path), \
                mock.patch.object(config, "STORE_PATH", store_path), \
                mock.patch.object(config, "PUBLISHED_DIR", out), \
                mock.patch.object(config, "LOGS_DIR", self.log_dir), \
                mock.patch.object(config, "SOURCES_PATH", sources_path):
            code, summary = daily_sync_job.execute(
                target_env="production",
                kv_namespace_id=daily_sync_job.PRODUCTION_KV_ID,
                dry_run=False, now=None, run_id="daily-clock-refresh",
                cycle_runner=cycle_runner, kv=kv,
                state_path=self.state_path, log_dir=self.log_dir,
                published_dir=out, cfg=self.cfg)
        self.assertEqual(code, 0, msg=summary)
        self.assertEqual(summary["status"], "success")
        self.assertEqual(len(cycle_calls), 1)
        self.assertEqual(m_now.call_count, 2)
        self.assertEqual(summary["cycle"]["rc"], 0)
        self.assertEqual(summary["quality"]["critical_issue_count"], 0)
        self.assertEqual(summary["quality"]["verified_count"], 15)
        self.assertTrue(summary["gates"]["passed"], msg=summary["gates"])
        self.assertEqual(summary["gates"]["failures"], [])
        self.assertTrue(summary["sync_attempted"])
        self.assertTrue(summary["sync_ok"])
        self.assertTrue(summary["state_written"])
        self.assertEqual(summary["errors"], [])
        self.assertEqual(summary["supply_freshness"]["last_valid_supply_at_after"], models.iso(end))
        st = daily_sync_job.read_state(self.state_path)
        self.assertEqual(st["last_valid_supply_at"], models.iso(end))
        self.assertEqual(st["last_success_at"], models.iso(end))
        self.assertEqual(st["last_verified_count"], 15)
        self.assertEqual(st["last_employer_count"], 5)
        active = json.loads(kv.get(cloudflare_sync.ACTIVE_KEY))
        self.assertEqual(active["synced_at"], models.iso(end))
        self.assertIn(models.iso(end), active["version"])
        self.assertEqual(len(active["jobs"]), 15)
        self.assertFalse(os.path.exists(self.lock_path))

    def test_fixed_now_clock_does_not_drift_after_cycle(self):
        self.make_published({"e1": 3, "e2": 3, "e3": 3, "e4": 3, "e5": 3})
        kv = cloudflare_sync.MemoryKV()
        seen_quality = []
        seen_builder = []

        def quality_fn(nd, rid):
            seen_quality.append(nd)
            return self.quality_ok(15, 5)

        def payload_builder(nd, pd):
            seen_builder.append(nd)
            return cloudflare_sync.build_sync_payload(pd, now=nd)

        with mock.patch.object(models, "utc_now",
                               side_effect=AssertionError("utc_now must not be used when --now is fixed")), \
                mock.patch.object(run_cycle, "LOCK_PATH", self.lock_path):
            code, summary = daily_sync_job.execute(
                target_env="production",
                kv_namespace_id=daily_sync_job.PRODUCTION_KV_ID,
                dry_run=False, now=self.now, run_id="daily-clock-fixed",
                cycle_runner=self.runner_ok(), quality_fn=quality_fn,
                payload_builder=payload_builder, kv=kv,
                state_path=self.state_path, log_dir=self.log_dir,
                published_dir=self.pub_dir, cfg=self.cfg)
        self.assertEqual(code, 0, msg=summary)
        self.assertEqual(seen_quality, [self.now])
        self.assertEqual(seen_builder, [self.now])
        self.assertEqual(summary["supply_freshness"]["last_valid_supply_at_after"], T0)
        st = daily_sync_job.read_state(self.state_path)
        self.assertEqual(st["last_valid_supply_at"], T0)
        self.assertEqual(st["last_success_at"], T0)
        active = json.loads(kv.get(cloudflare_sync.ACTIVE_KEY))
        self.assertEqual(active["synced_at"], T0)


if __name__ == "__main__":
    unittest.main()
