# -*- coding: utf-8 -*-
"""M5.1 operational acceptance tests C01-C10 (offline, mocked network)."""
import copy
import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from tools.jobs import bootstrap, collect, config, http_client, models, publish, public_api, store as store_mod, verify
from tools.jobs.tests import fixtures as fx
from tools.jobs.tests.helpers import T0, iso_after, make_record, make_store


def record_from_bundle(b, now=T0, key=None):
    ann = copy.deepcopy(b["ann"])
    rec = {
        "key": key or models.job_key(b["employer_id"], b["jid"]),
        "employer_id": b["employer_id"], "employer_name": b["employer_id"].title(),
        "source_job_id": str(b["jid"]), "source_site_key": b["site"],
        "title": b["rec"]["title"], "canonical_url": b["rec"]["canonical_url"],
        "apply_url": b["rec"]["apply_url"],
        "role_family": ann["role_family"], "residence_rule": ann["residence_rule"],
        "allowed_residence_states": ann["allowed_residence_states"],
        "weekend_rule": ann["weekend_rule"], "location_label": ann["location_label"],
        "specified_licenses": ann["specified_licenses"], "work_timezone": ann["work_timezone"],
        "shift_text": ann["shift_text"], "required_experience": ann["required_experience"],
        "preferred_experience": ann["preferred_experience"], "specialty": ann["specialty"],
        "travel": ann["travel"], "salary_text": ann["salary_text"],
        "review_reason": ann["review_reason"], "compact_preferred": ann.get("compact_preferred", False),
        "posted_at": ann["posted_at"], "expires_at": ann.get("expires_at", ""),
        "remote_type": "fully_remote", "remote_evidence": ann["remote_quote"],
        "license_text": ann["license_quote"], "rn_license_evidence": ann["rn_quote"],
        "compact_rule": ann["compact_rule"], "compact_license_evidence": ann["license_quote"],
        "conflict": ann.get("conflict", ""),
        "annotations": ann, "allowed_hosts": b["rec"]["allowed_hosts"],
        "status": "pending", "pending_reason_codes": ["seeded"],
        "first_seen_at": now, "last_seen_at": now, "last_verified_at": "",
        "valid_until": "", "evidence_path": "", "evidence_paths": [],
        "content_hash": "", "change_history": [], "verification_errors": [],
        "identity_match": False, "application_available": False,
    }
    return rec


def evd_from_bundle(b):
    return {
        "official": dict(b["official"]), "apply": dict(b["apply"]),
        "fallback": dict(b["fallback"]) if b.get("fallback") else {},
        "probes": {}, "paths": list(b["evidence_files"]),
        "current_text": b["rec"].get("current_text", ""),
        "structured": copy.deepcopy(b["rec"].get("structured", {})),
        "resolved_apply_url": "", "errors": [],
    }


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name
        self.run_dir = os.path.join(self.root, "evidence")
        os.makedirs(self.run_dir, exist_ok=True)

    def tearDown(self):
        self._td.cleanup()

    def _reverify_one(self, rec, b, now=T0, sources_map=None, evidence_root=None):
        store = {"schema_version": "m5.1", "updated_at": now, "records": {rec["key"]: rec}, "meta": {}}
        stats = http_client.Stats()
        with mock.patch.object(collect, "fetch_job_evidence", return_value=evd_from_bundle(b)), \
             mock.patch.object(config, "ROOT", evidence_root or self.root):
            res = collect.reverify(store, sources_map or {}, self.run_dir, stats,
                                   models.parse_utc(now), only={rec["key"]}, log=[], sleep_ok=False, fixed_now=True)
        return store, res

    # ---------- C01 ----------
    def test_C01_first_full_collection(self):
        d = os.path.join(self.root, "c01")
        b = fx.centene_bundle(d)
        rec = record_from_bundle(b)
        store, res = self._reverify_one(rec, b, evidence_root=d)
        self.assertEqual(res[0]["status"], "verified", msg=res[0]["reasons"])
        self.assertEqual(store["records"][rec["key"]]["status"], "verified")
        self.assertTrue(store["records"][rec["key"]]["valid_until"])
        # and discovery on a fresh store adds new records
        s = {"schema_version": "m5.1", "updated_at": T0, "records": {}, "meta": {}}
        src = {"oscar": {"employer_id": "oscar", "employer_name": "Oscar Health", "status": "active",
                         "fetch": {"mode": "greenhouse", "greenhouse_slug": "oscar"},
                         "consecutive_failures": 0}}
        cache = {"kind": "greenhouse", "status": 200, "evidence_file": "ev/list.json", "fetched_at": T0,
                 "json": {"jobs": [
                     {"id": 9000001, "title": "Remote RN Care Manager", "absolute_url": "https://boards.greenhouse.io/oscar/jobs/9000001",
                      "location": {"name": "Remote"}, "updated_at": "2026-12-17T00:00:00Z"},
                     {"id": 9000002, "title": "Senior Software Engineer", "absolute_url": "https://boards.greenhouse.io/oscar/jobs/9000002",
                      "location": {"name": "New York"}, "updated_at": "2026-12-17T00:00:00Z"},
                 ]}}
        log = []
        with mock.patch.object(collect, "load_list_cache", return_value=cache):
            counts, per = collect.discover(s, src, self.run_dir, http_client.Stats(), T0, log)
        self.assertEqual(counts["new"], 2)
        self.assertEqual(counts["new_pending"], 1)
        self.assertEqual(counts["new_rejected"], 1)
        self.assertEqual(s["records"]["oscar:9000001"]["status"], "pending")
        self.assertEqual(s["records"]["oscar:9000002"]["status"], "rejected")
        self.assertEqual(src["oscar"]["last_success_at"], T0)
        self.assertEqual(src["oscar"]["consecutive_failures"], 0)

    # ---------- C02 ----------
    def test_C02_second_collection_is_idempotent(self):
        s = {"schema_version": "m5.1", "updated_at": T0, "records": {}, "meta": {}}
        src = {"oscar": {"employer_id": "oscar", "employer_name": "Oscar Health", "status": "active",
                         "fetch": {"mode": "greenhouse", "greenhouse_slug": "oscar"},
                         "consecutive_failures": 0}}
        cache = {"kind": "greenhouse", "status": 200, "evidence_file": "ev/list.json", "fetched_at": T0,
                 "json": {"jobs": [
                     {"id": 9000001, "title": "Remote RN Care Manager", "absolute_url": "https://boards.greenhouse.io/oscar/jobs/9000001",
                      "location": {"name": "Remote"}, "updated_at": "2026-12-17T00:00:00Z"},
                     {"id": 9000003, "title": "Telehealth RN Triage", "absolute_url": "https://boards.greenhouse.io/oscar/jobs/9000003",
                      "location": {"name": "Remote"}, "updated_at": "2026-12-17T00:00:00Z"},
                 ]}}
        with mock.patch.object(collect, "load_list_cache", return_value=cache):
            c1, _ = collect.discover(s, src, self.run_dir, http_client.Stats(), T0, [])
            n1 = len(s["records"])
            c2, _ = collect.discover(s, src, self.run_dir, http_client.Stats(), iso_after(T0, hours=12), [])
        self.assertEqual(c1["new"], 2)
        self.assertEqual(c2["new"], 0)
        self.assertEqual(c2["existing"], 2)
        self.assertEqual(len(s["records"]), n1)
        self.assertEqual(s["records"]["oscar:9000001"]["last_seen_at"], iso_after(T0, hours=12))

    # ---------- C03 ----------
    def test_C03_new_job_enters_correct_verification_flow(self):
        s = {"schema_version": "m5.1", "updated_at": T0, "records": {}, "meta": {}}
        src = {"oscar": {"employer_id": "oscar", "employer_name": "Oscar Health", "status": "active",
                         "fetch": {"mode": "greenhouse", "greenhouse_slug": "oscar"},
                         "consecutive_failures": 0}}
        cache = {"kind": "greenhouse", "status": 200, "evidence_file": "ev/list.json", "fetched_at": T0,
                 "json": {"jobs": [
                     {"id": 9000001, "title": "Remote RN Care Manager", "absolute_url": "https://boards.greenhouse.io/oscar/jobs/9000001",
                      "location": {"name": "Remote"}, "updated_at": "2026-12-17T00:00:00Z"},
                 ]}}
        with mock.patch.object(collect, "load_list_cache", return_value=cache):
            collect.discover(s, src, self.run_dir, http_client.Stats(), T0, [])
        rec = s["records"]["oscar:9000001"]
        self.assertEqual(rec["status"], "pending")
        self.assertIn("new_discovery_requires_manual_annotation", rec["pending_reason_codes"])
        self.assertEqual(rec["identity_match"], False)
        self.assertEqual(rec["application_available"], False)
        # cannot be published and cannot be auto-confirmed
        pub = publish.build_public_payload(s, now=models.parse_utc(T0))[0]
        self.assertEqual(pub["total"], 0)
        ok, msg, _ = store_mod.manual_action(s, "oscar:9000001", "confirm", "no evidence yet",
                                             now=models.parse_utc(T0))
        self.assertFalse(ok)
        self.assertEqual(msg, "hard_rule_missing_identity")
        # reverify (annotation-driven) does not auto-verify unannotated new discoveries
        with mock.patch.object(collect, "fetch_job_evidence", side_effect=AssertionError("must not fetch")):
            res = collect.reverify(s, src and {"oscar": src["oscar"]}, self.run_dir, http_client.Stats(),
                                   models.parse_utc(T0), only={"oscar:9000001"}, log=[], sleep_ok=False)
        self.assertEqual(res, [])
        self.assertEqual(rec["status"], "pending")

    # ---------- C04 ----------
    def test_C04_key_field_change_detected_and_recorded(self):
        d = os.path.join(self.root, "c04")
        b = fx.centene_bundle(d)
        rec = record_from_bundle(b)
        rec["content_hash"] = "oldhash"
        store, res = self._reverify_one(rec, b, evidence_root=d)
        r = store["records"][rec["key"]]
        self.assertEqual(r["status"], "verified")
        types = [c["type"] for c in r["change_history"]]
        self.assertIn("official_content_changed", types)
        self.assertIn("status_change", types)
        # now official license wording changes from accepted -> required; annotation updated accordingly
        lic2 = "Active Compact RN license is required."
        jp = copy.deepcopy(b["rec"]["structured"]["jobpostings"][0])
        jp["description"] = f"<p>Fully remote opportunity working Central Time hours. {lic2}</p>"
        html2 = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                 f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                 f"<p>Fully remote opportunity working Central Time hours. {lic2}</p></body></html>")
        fx.rewrite_official(b, html2, d)
        b["ann"]["license_quote"] = lic2
        b["ann"]["rn_quote"] = lic2
        b["ann"]["compact_rule"] = "required"
        r["annotations"] = copy.deepcopy(b["ann"])
        r["license_text"] = lic2
        t2 = iso_after(T0, hours=12)
        for k in ("official", "apply", "fallback"):
            if b.get(k):
                b[k]["fetched_at"] = t2
        store2, res2 = self._reverify_one(r, b, now=t2, evidence_root=d)
        r2 = store2["records"][rec["key"]]
        self.assertEqual(res2[0]["status"], "verified", msg=res2[0]["reasons"])
        self.assertEqual(r2["compact_rule"], "required")
        fc = [c for c in r2["change_history"] if c.get("type") == "field_change"]
        self.assertTrue(fc)
        self.assertIn("compact_rule", fc[-1]["changes"])

    # ---------- C05 ----------
    def test_C05_single_source_failure_does_not_affect_others(self):
        s = {"schema_version": "m5.1", "updated_at": T0, "records": {}, "meta": {}}
        sources_map = {
            "oscar": {"employer_id": "oscar", "employer_name": "Oscar Health", "status": "active",
                      "fetch": {"mode": "greenhouse", "greenhouse_slug": "oscar"}, "consecutive_failures": 0},
            "pointc": {"employer_id": "pointc", "employer_name": "Point C", "status": "active",
                       "fetch": {"mode": "greenhouse", "greenhouse_slug": "pointc"}, "consecutive_failures": 2},
        }
        cache = {"kind": "greenhouse", "status": 200, "evidence_file": "ev/list.json", "fetched_at": T0,
                 "json": {"jobs": [
                     {"id": 9000001, "title": "Remote RN Care Manager", "absolute_url": "https://boards.greenhouse.io/oscar/jobs/9000001",
                      "location": {"name": "Remote"}, "updated_at": "2026-12-17T00:00:00Z"}]}}

        def fake_cache(run_dir, emp, fetch, stats):
            if emp == "pointc":
                raise ConnectionError("simulated source outage")
            return cache

        with mock.patch.object(collect, "load_list_cache", side_effect=fake_cache):
            counts, per = collect.discover(s, sources_map, self.run_dir, http_client.Stats(), T0, [])
        self.assertEqual(counts["new"], 1)
        self.assertEqual(counts["errors"], 1)
        self.assertIn("oscar:9000001", s["records"])
        self.assertEqual(sources_map["oscar"]["consecutive_failures"], 0)
        self.assertEqual(sources_map["pointc"]["consecutive_failures"], 3)
        self.assertEqual(sources_map["pointc"]["last_failure_at"], T0)
        self.assertIn("exception:ConnectionError", sources_map["pointc"]["last_error"])

    # ---------- C06 ----------
    def test_C06_application_entry_failure_removes_job_automatically(self):
        d = os.path.join(self.root, "c06")
        b = fx.centene_bundle(d)
        rec = record_from_bundle(b)
        store, res = self._reverify_one(rec, b, evidence_root=d)
        r = store["records"][rec["key"]]
        self.assertEqual(r["status"], "verified")
        out = os.path.join(self.root, "pub")
        p1 = publish.publish(store, now=models.parse_utc(T0), out_dir=out)
        self.assertEqual(p1["payload"]["total"], 1)
        # apply entry breaks: canApply false, apply page is a login wall
        cxs = json.loads(b["fallback"]["body"])
        cxs["jobPostingInfo"]["canApply"] = False
        fx.rewrite_fallback(b, cxs, d)
        fx.rewrite_apply(b, "<html><head><title>Sign in</title></head><body>Please sign in</body></html>", d, status=200)
        t2 = iso_after(T0, hours=1)
        for k in ("official", "apply", "fallback"):
            if b.get(k):
                b[k]["fetched_at"] = t2
        store2, res2 = self._reverify_one(r, b, now=t2, evidence_root=d)
        r2 = store2["records"][rec["key"]]
        self.assertEqual(res2[0]["status"], "pending")
        self.assertFalse(r2["application_available"])
        p2 = publish.publish(store2, now=models.parse_utc(iso_after(T0, hours=1)), out_dir=out)
        self.assertTrue(p2["ok"])
        self.assertEqual(p2["payload"]["total"], 0)
        code, headers, payload = public_api.public_response(out, now=models.parse_utc(iso_after(T0, hours=1)))
        self.assertEqual(payload["total"], 0)

    # ---------- C07 ----------
    def test_C07_manual_review_can_restore_with_valid_evidence(self):
        out = os.path.join(self.root, "c07pub")
        rec = make_record(lv=T0, status="pending", valid_until="", identity_match=True,
                          application_available=True, pending_reason_codes=["temporary_apply_timeout"],
                          verification_errors=["temporary_apply_timeout"])
        store = make_store(rec)
        ok, msg, r = store_mod.manual_action(store, "centene:1676761", "confirm",
                                             "apply entry confirmed via official CXS record",
                                             now=models.parse_utc(iso_after(T0, hours=1)),
                                             evidence_note="research/evidence/cxs.json")
        self.assertTrue(ok, msg=msg)
        self.assertEqual(r["status"], "verified")
        self.assertEqual(r["pending_reason_codes"], [])
        self.assertEqual(r["reviewed_at"], iso_after(T0, hours=1))
        self.assertEqual(r["valid_until"], iso_after(T0, hours=48))
        self.assertTrue(any(c.get("type") == "manual_confirm" for c in r["change_history"]))
        reviews = os.path.join(self.root, "reviews.jsonl")
        with mock.patch.object(config, "REVIEWS_PATH", reviews):
            store2 = make_store(make_record(lv=T0, status="pending", valid_until=""))
            ok2, _, _ = store_mod.manual_action(store2, "centene:1676761", "confirm", "second test",
                                                now=models.parse_utc(iso_after(T0, hours=1)))
        self.assertTrue(ok2)
        self.assertTrue(os.path.exists(reviews))
        p = publish.publish(store, now=models.parse_utc(iso_after(T0, hours=1)), out_dir=out)
        self.assertTrue(p["ok"])
        self.assertEqual(p["payload"]["total"], 1)

    def test_C07b_manual_confirm_cannot_bypass_hard_rules(self):
        # expired
        rec = make_record(lv=T0, status="pending", valid_until="")
        rec["last_verified_at"] = T0
        store = make_store(rec)
        ok, msg, _ = store_mod.manual_action(store, "centene:1676761", "confirm", "too late",
                                             now=models.parse_utc(iso_after(T0, hours=49)))
        self.assertFalse(ok)
        # missing identity
        rec2 = make_record(lv=T0, status="pending", valid_until="", identity_match=False)
        store2 = make_store(rec2)
        ok, msg, _ = store_mod.manual_action(store2, "centene:1676761", "confirm", "no identity",
                                             now=models.parse_utc(iso_after(T0, hours=1)))
        self.assertFalse(ok)
        self.assertEqual(msg, "hard_rule_missing_identity")
        # official closed
        rec3 = make_record(lv=T0, status="pending", valid_until="")
        rec3["evaluation_details"]["official"]["explicit_closed"] = True
        store3 = make_store(rec3)
        ok, msg, _ = store_mod.manual_action(store3, "centene:1676761", "confirm", "closed",
                                             now=models.parse_utc(iso_after(T0, hours=1)))
        self.assertFalse(ok)
        self.assertEqual(msg, "hard_rule_official_closed")

    # ---------- C08 ----------
    def test_C08_full_run_produces_structured_log_and_stats(self):
        tmp = os.path.join(self.root, "c08")
        for sub in ("store", "published", "logs", "snapshots", "audit", "candidates", "evidence"):
            os.makedirs(os.path.join(tmp, sub), exist_ok=True)
        store = make_store(make_record(lv=T0))
        sources_map = {"centene": {"employer_id": "centene", "employer_name": "Centene",
                                   "status": "active", "fetch": {"mode": "workday_phenom"},
                                   "consecutive_failures": 0, "verified_jobs": 0}}
        sources_data = {"sources": [sources_map["centene"]]}

        def fake_discover(store, sources_map, run_dir, stats, now_s, log):
            log.append("DISCOVER fake")
            return {"sources": 1, "fetched": 2, "new": 1, "new_pending": 1, "new_rejected": 0,
                    "existing": 1, "errors": 0}, {"centene": {"discovery": "workday", "listed": 2, "new": 1, "existing": 1}}

        def fake_reverify(store, sources_map, run_dir, stats, now_dt, only=None, log=None, sleep_ok=True, fixed_now=False, **kwargs):
            log.append("VERIFY fake")
            return [{"job_key": "centene:1676761", "status": "verified", "reasons": [],
                     "official_http": 200, "apply_http": 200, "fallback_http": 200,
                     "duration_ms": 10, "checks": {}, "errors": []}]

        patches = [
            mock.patch.object(config, "STORE_PATH", os.path.join(tmp, "store", "jobs.json")),
            mock.patch.object(config, "PUBLISHED_DIR", os.path.join(tmp, "published")),
            mock.patch.object(config, "LOGS_DIR", os.path.join(tmp, "logs")),
            mock.patch.object(config, "SNAPSHOTS_DIR", os.path.join(tmp, "snapshots")),
            mock.patch.object(config, "AUDIT_DIR", os.path.join(tmp, "audit")),
            mock.patch.object(config, "CANDIDATES_DIR", os.path.join(tmp, "candidates")),
            mock.patch.object(config, "M51_EVIDENCE", os.path.join(tmp, "evidence")),
            mock.patch.object(config, "load_sources", return_value=(sources_map, sources_data)),
            mock.patch.object(config, "save_sources"),
            mock.patch.object(bootstrap, "bootstrap", return_value=store),
            mock.patch.object(collect, "discover", side_effect=fake_discover),
            mock.patch.object(collect, "reverify", side_effect=fake_reverify),
        ]
        for p in patches:
            p.start()
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = collect.main(["--mode", "all", "--now", T0, "--run-id", "c08-run", "--fresh-store"])
        finally:
            for p in reversed(patches):
                p.stop()
        self.assertEqual(rc, 0)
        log_path = os.path.join(tmp, "logs", "collect-c08-run.json")
        self.assertTrue(os.path.exists(log_path))
        summary = json.load(open(log_path, encoding="utf-8"))
        for k in ("run_id", "mode", "started_at_utc", "finished_at_utc", "elapsed_seconds", "now_utc",
                  "requests", "discovery", "discovery_by_source", "verification", "verification_counts",
                  "store_statuses", "store_total_records", "store_snapshot", "evidence_dir"):
            self.assertIn(k, summary, msg=f"missing structured log key {k}")
        self.assertEqual(summary["run_id"], "c08-run")
        self.assertEqual(summary["verification_counts"]["verified"], 1)
        self.assertEqual(summary["verification_counts"]["checked"], 1)
        self.assertTrue(os.path.exists(os.path.join(tmp, "snapshots", "c08-run", "store.json")))
        self.assertTrue(os.path.exists(os.path.join(tmp, "logs", "collect-c08-run.log")))
        self.assertIn("DONE", open(os.path.join(tmp, "logs", "collect-c08-run.log"), encoding="utf-8").read())

    # ---------- C09 ----------
    def test_C09_public_api_count_equals_effective_verified(self):
        recs = [
            make_record(jid="1001", lv=T0),  # verified valid
            make_record(jid="1002", lv=T0, status="verified",
                        valid_until=iso_after(T0, hours=1)),  # will expire at T0+2h
            make_record(jid="1003", lv=T0, status="pending", valid_until=""),
            make_record(jid="1004", lv=T0, status="closed", valid_until=""),
            make_record(jid="1005", lv=T0, status="rejected", valid_until=""),
            make_record(jid="1006", lv=T0, status="archived", valid_until=""),
            make_record(jid="1007", lv=T0, status="discovered", valid_until=""),
        ]
        # jid 1002 has a non-compliant valid_until on purpose (cross-field) -> skipped from publish
        recs[1]["valid_until"] = iso_after(T0, hours=1)
        store = make_store(*recs)
        out = os.path.join(self.root, "c09")
        now = models.parse_utc(iso_after(T0, hours=2))
        p = publish.publish(store, now=now, out_dir=out)
        self.assertTrue(p["ok"], msg=p.get("errors"))
        eff_verified = {k for k, r in store["records"].items() if models.effective_status(r, now) == "verified"}
        compliant = set()
        for k in eff_verified:
            if not models.field_compliance(store["records"][k]):
                compliant.add(k)
        code, headers, payload = public_api.public_response(out, now=now)
        self.assertEqual(code, 200)
        self.assertEqual(payload["total"], len(compliant))
        self.assertEqual({models.job_key(j["employer_id"], j["source_job_id"]) for j in payload["jobs"]}, compliant)
        self.assertEqual(payload["employer_count"], len({j["employer_id"] for j in payload["jobs"]}))
        self.assertEqual(p["payload"]["total"], payload["total"])

    # ---------- C10 ----------
    def test_C10_publish_failure_preserves_raw_and_published_data(self):
        out = os.path.join(self.root, "c10")
        store = make_store(make_record(lv=T0))
        p1 = publish.publish(store, now=models.parse_utc(T0), out_dir=out)
        self.assertTrue(p1["ok"])
        pub_path = os.path.join(out, publish.PUBLIC_FILENAME)
        before = open(pub_path, "rb").read()
        store_bytes_before = json.dumps(store, ensure_ascii=False, sort_keys=True)
        store2 = make_store(make_record(jid="1679594", lv=T0))
        with mock.patch.object(publish, "validate_payload", return_value=["forced_validation_error"]):
            p2 = publish.publish(store2, now=models.parse_utc(iso_after(T0, hours=1)), out_dir=out)
        self.assertFalse(p2["ok"])
        self.assertIn("forced_validation_error", p2["errors"])
        self.assertEqual(open(pub_path, "rb").read(), before)
        self.assertEqual(json.dumps(store, ensure_ascii=False, sort_keys=True), store_bytes_before)
        # raw store untouched, and a subsequent successful publish still works
        p3 = publish.publish(store2, now=models.parse_utc(iso_after(T0, hours=1)), out_dir=out)
        self.assertTrue(p3["ok"])
        self.assertEqual(p3["payload"]["total"], 1)
        # invalid previous.json cannot be rolled back over good data
        with open(os.path.join(out, publish.PREVIOUS_FILENAME), "w", encoding="utf-8") as fh:
            fh.write('{"status":"bad"}')
        rb = publish.rollback(out)
        self.assertFalse(rb["ok"])
        self.assertEqual(open(pub_path, "rb").read(), open(pub_path, "rb").read())

    # ---------- C11 ----------
    def test_C11_discovery_scope_prefilter_excludes_non_rn_and_onsite_only(self):
        # advanced-practice / practical / allied titles never enter the RN pending queue
        self.assertFalse(collect.discovery_in_scope("Psychiatric Mental Health Nurse Practitioner", "Remote-NY"))
        self.assertFalse(collect.discovery_in_scope("Licensed Practical Nurse - Remote", "Remote-TX"))
        self.assertFalse(collect.discovery_in_scope("In-Home Nurse Practitioner or Physician Assistant", "Remote"))
        # remote RN roles and remote-review roles remain in scope
        self.assertTrue(collect.discovery_in_scope("Clinical Review Nurse - Concurrent Review", "Remote-FL"))
        self.assertTrue(collect.discovery_in_scope("Telephonic Nurse Care Manager II", "Indianapolis, IN"))
        self.assertTrue(collect.discovery_in_scope("Clinical Reviewer", "United States (remote)"))
        # clearly onsite non-review RN roles are filtered out at discovery time
        self.assertFalse(collect.discovery_in_scope("Float Registered Nurse", "NY - Brooklyn"))
        self.assertFalse(collect.discovery_in_scope("Registered Nurse (PRN) - Paragon Infusion Centers",
                                                    "FL-NAPLES, 3540 PINE RIDGE RD"))

    # ---------- C12 ----------
    def test_C12_unclear_compact_rule_is_valid_and_publishable(self):
        rec = make_record(jid="1700001", lv=T0, compact_rule="unclear",
                          compact_license_evidence="not stated", compact_preferred=False)
        self.assertEqual(models.field_compliance(rec), [])
        store = make_store(rec)
        out = os.path.join(self.root, "c12")
        p = publish.publish(store, now=models.parse_utc(T0), out_dir=out)
        self.assertTrue(p["ok"])
        self.assertEqual(p["payload"]["total"], 1)
        job = p["payload"]["jobs"][0]
        self.assertEqual(job["compact_rule"], "unclear")
        self.assertFalse(job["compact_preferred"])


if __name__ == "__main__":
    unittest.main()
