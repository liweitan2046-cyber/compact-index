# -*- coding: utf-8 -*-
"""Sprint 2A offline tests: deterministic auto-annotator, fail-closed gate,
per-host concurrency, list_cache reuse, concentration guard."""
import copy
import json
import os
import re
import tempfile
import threading
import time
import unittest
from unittest import mock

from tools.jobs import (auto_annotate, build_public, collect, config, http_client,
                        models, publish, quality_check, residence, run_cycle,
                        sources, store as store_mod, verify)
from tools.jobs.tests.helpers import T0 as _T0

T0 = "2026-12-26T02:00:00Z"

REMOTE_SENT = "This is a fully remote position working from home."
RN_SENT = "Active unrestricted Registered Nurse (RN) license required."
COMPACT_SENT = "Compact state license accepted or an active RN license in the state of residence."


def _write(root, name, body):
    p = os.path.join(root, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(body)
    return p


def _descr_html(extra=""):
    return f"<p>{REMOTE_SENT} {RN_SENT} {COMPACT_SENT} {extra}</p>"


def _evd(official, apply, fallback, paths):
    site = official.get("_site") or ""
    return {
        "official": {k: v for k, v in official.items() if not k.startswith("_")},
        "apply": dict(apply),
        "fallback": dict(fallback) if fallback else {},
        "probes": {},
        "paths": paths,
        "current_text": verify.text_from_official(
            {k: v for k, v in official.items() if not k.startswith("_")}, site),
        "structured": verify.structured_from_official(
            {k: v for k, v in official.items() if not k.startswith("_")}, site),
        "resolved_apply_url": "",
        "errors": [],
    }


def workday_native_case(root, jid="R-70001", title="Utilization Review Nurse"):
    host = "humana.wd5.myworkdayjobs.com"
    canon = f"https://{host}/Humana_External_Career_Site/job/Remote-US/Utilization-Review-Nurse_{jid}"
    apply_url = canon + "/apply"
    cxs = {
        "jobPostingInfo": {
            "jobReqId": jid, "title": title, "canApply": True,
            "externalUrl": canon, "location": "Remote - US",
            "jobDescription": _descr_html("This role performs concurrent review."),
        }
    }
    cxs_body = json.dumps(cxs)
    off = {"_site": "workday", "kind": "workday_cxs_record", "http_status": 200, "final_url": canon,
           "body": cxs_body, "error": None, "fetched_at": T0, "evidence_file": ""}
    ap = {"kind": "workday_apply_page", "http_status": 200, "final_url": apply_url,
          "body": "<html><body>Application</body></html>", "error": None, "fetched_at": T0,
          "evidence_file": ""}
    fb = {"kind": "workday_cxs_job_detail", "http_status": 200, "final_url": canon,
          "body": cxs_body, "error": None, "fetched_at": T0, "evidence_file": ""}
    p1 = _write(root, "wd_official.json", cxs_body)
    p2 = _write(root, "wd_apply.html", ap["body"])
    off["evidence_file"] = p1
    ap["evidence_file"] = p2
    fb["evidence_file"] = p1
    evd = _evd(off, ap, fb, [p1, p2])
    return {
        "employer_id": "humana", "employer_name": "Humana", "source_job_id": jid,
        "site": "workday", "canonical_url": canon, "apply_url": apply_url, "title": title,
        "allowed_hosts": {"official": [host], "apply": [host]},
        "src": {"employer_id": "humana", "status": "active",
                "fetch": {"mode": "workday_native",
                          "workday": {"host": host, "tenant": "humana", "site": "Humana_External_Career_Site"}}},
        "evd": evd,
    }


def greenhouse_case(root, jid="9200001", title="RN Reviewer - Remote"):
    slug = "ophelia"
    host = "boards-api.greenhouse.io"
    canon = f"https://job-boards.greenhouse.io/{slug}/jobs/{jid}"
    job = {
        "id": int(jid), "title": title, "location": {"name": "Remote"},
        "content": _descr_html(),
        "absolute_url": canon, "updated_at": T0,
    }
    body = json.dumps(job)
    off = {"_site": f"greenhouse-{slug}", "kind": "ats_api", "http_status": 200,
           "final_url": f"https://{host}/v1/boards/{slug}/jobs?content=true",
           "body": body, "error": None, "fetched_at": T0, "evidence_file": ""}
    apply_html = (f"<html><head><title>{title}</title></head><body>"
                  f"<form><input type='file' name='resume'><input name='email'></form>"
                  f"<p>{jid}</p></body></html>")
    ap = {"kind": "apply_entry", "http_status": 200, "final_url": canon, "body": apply_html,
          "error": None, "fetched_at": T0, "evidence_file": ""}
    p1 = _write(root, "gh_official.json", body)
    p2 = _write(root, "gh_apply.html", apply_html)
    off["evidence_file"] = p1
    ap["evidence_file"] = p2
    evd = _evd(off, ap, {}, [p1, p2])
    return {
        "employer_id": slug, "employer_name": "Ophelia", "source_job_id": jid,
        "site": f"greenhouse-{slug}", "canonical_url": canon, "apply_url": canon, "title": title,
        "allowed_hosts": {"official": ["boards-api.greenhouse.io", "job-boards.greenhouse.io"],
                          "apply": ["job-boards.greenhouse.io"]},
        "src": {"employer_id": slug, "status": "active",
                "fetch": {"mode": "greenhouse", "greenhouse_slug": slug}},
        "evd": evd,
    }


def lever_case(root, jid="aabbccdd-1111-2222-3333-445566778899", title="Telephonic Triage RN"):
    slug = "includedhealth"
    canon = f"https://jobs.lever.co/{slug}/{jid}"
    apply_url = canon + "/apply"
    job = {
        "id": jid, "text": title, "workplaceType": "remote",
        "categories": {"location": "Remote", "allLocations": ["Remote"]},
        "description": _descr_html(),
        "lists": [], "additionalPlain": "", "hostedUrl": canon,
    }
    body = json.dumps(job)
    off = {"_site": "lever", "kind": "ats_api", "http_status": 200,
           "final_url": f"https://api.lever.co/v0/postings/{slug}?mode=json",
           "body": body, "error": None, "fetched_at": T0, "evidence_file": ""}
    apply_html = (f"<html><head><title>{title}</title></head><body>"
                  f"<form><input type='file' name='resume'><input name='email'></form>"
                  f"<p>{jid}</p></body></html>")
    ap = {"kind": "apply_entry", "http_status": 200, "final_url": apply_url, "body": apply_html,
          "error": None, "fetched_at": T0, "evidence_file": ""}
    p1 = _write(root, "lever_official.json", body)
    p2 = _write(root, "lever_apply.html", apply_html)
    off["evidence_file"] = p1
    ap["evidence_file"] = p2
    evd = _evd(off, ap, {}, [p1, p2])
    return {
        "employer_id": slug, "employer_name": "Included Health", "source_job_id": jid,
        "site": "lever", "canonical_url": canon, "apply_url": apply_url, "title": title,
        "allowed_hosts": {"official": ["api.lever.co", "jobs.lever.co"],
                          "apply": ["jobs.lever.co"]},
        "src": {"employer_id": slug, "status": "active",
                "fetch": {"mode": "lever", "lever_slug": slug}},
        "evd": evd,
    }


def ashby_case(root, jid="ashby-1234", title="RN Care Manager (Remote)"):
    slug = "demohealth"
    canon = f"https://jobs.ashbyhq.com/{slug}/{jid}"
    apply_url = canon + "/application"
    job = {
        "id": jid, "title": title, "location": "Remote", "isRemote": True,
        "employmentType": "FullTime", "publishedAt": T0,
        "jobUrl": canon, "applyUrl": apply_url,
        "descriptionHtml": _descr_html(),
        "descriptionPlain": f"{REMOTE_SENT} {RN_SENT} {COMPACT_SENT}",
    }
    body = json.dumps(job)
    off = {"_site": f"ashby-{slug}", "kind": "ats_api", "http_status": 200,
           "final_url": f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
           "body": body, "error": None, "fetched_at": T0, "evidence_file": ""}
    apply_html = (f"<html><head><title>{title}</title></head><body>"
                  f"<form><input type='file' name='resume'><input name='email'></form>"
                  f"<p>{jid}</p></body></html>")
    ap = {"kind": "apply_entry", "http_status": 200, "final_url": apply_url, "body": apply_html,
          "error": None, "fetched_at": T0, "evidence_file": ""}
    p1 = _write(root, "ashby_official.json", body)
    p2 = _write(root, "ashby_apply.html", apply_html)
    off["evidence_file"] = p1
    ap["evidence_file"] = p2
    evd = _evd(off, ap, {}, [p1, p2])
    return {
        "employer_id": slug, "employer_name": "Demo Health", "source_job_id": jid,
        "site": f"ashby-{slug}", "canonical_url": canon, "apply_url": apply_url, "title": title,
        "allowed_hosts": {"official": ["api.ashbyhq.com", "jobs.ashbyhq.com"],
                          "apply": ["jobs.ashbyhq.com"]},
        "src": {"employer_id": slug, "status": "active",
                "fetch": {"mode": "ashby", "ashby_slug": slug}},
        "evd": evd,
    }


def make_pending(case, jid=None, title=None, location="Remote"):
    rec = models.new_record(
        employer_id=case["employer_id"], employer_name=case["employer_name"],
        source_job_id=jid or case["source_job_id"], title=title or case["title"],
        canonical_url=case["canonical_url"], apply_url=case["apply_url"],
        role_family="utilization_review", source_site_key=case["site"],
        now_iso=T0, posted_at="2026-12-20", location_label=location, raw_location=location)
    rec["status"] = "pending"
    rec["pending_reason_codes"] = ["new_discovery_requires_manual_annotation"]
    rec["allowed_hosts"] = case["allowed_hosts"]
    rec["evidence_path"] = case["evd"]["paths"][0]
    return rec


class PositiveAnnotationTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def _run_case(self, case):
        rec = make_pending(case)
        store = {"schema_version": "m5.1", "records": {rec_key(rec): rec}, "meta": {}}
        result = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        return rec, result

    def test_workday_native_verified_12_of_12(self):
        case = workday_native_case(self.root)
        rec, result = self._run_case(case)
        self.assertEqual(result["status"], "verified", msg=result)
        self.assertEqual(rec["status"], "verified")
        self.assertTrue(rec["annotations"]["license_quote"])
        self.assertEqual(rec["annotations"]["license_quote"], rec["license_text"])
        self.assertTrue(all(result["ev"]["checks"].values()), msg=result["ev"]["checks"])
        self.assertEqual(rec["review_reason"], "deterministic_auto_annotation_v1")
        self.assertEqual(rec["compact_rule"], result["ev"]["derived"]["compact_rule"])
        self.assertEqual(rec["residence_rule"], "not_stated")
        self.assertEqual(rec["allowed_residence_states"], "")
        self.assertEqual(rec["role_family"], "utilization_review")
        self.assertEqual(rec["remote_type"], "fully_remote")
        self.assertEqual(rec["verification_method"], "live_web")
        self.assertTrue(models.field_compliance(rec) == [], msg=models.field_compliance(rec))

    def test_greenhouse_verified_12_of_12(self):
        case = greenhouse_case(self.root)
        rec, result = self._run_case(case)
        self.assertEqual(result["status"], "verified", msg=result)
        self.assertEqual(rec["status"], "verified")
        self.assertEqual(rec["role_family"], "utilization_review")
        self.assertEqual(rec["compact_rule"], result["ev"]["derived"]["compact_rule"])
        self.assertEqual(rec["annotations"]["license_quote"], rec["license_text"])
        self.assertTrue(all(result["ev"]["checks"].values()), msg=result["ev"]["checks"])

    def test_lever_verified_12_of_12_and_triage_family(self):
        case = lever_case(self.root)
        rec, result = self._run_case(case)
        self.assertEqual(result["status"], "verified", msg=result)
        self.assertEqual(rec["role_family"], "telephone_triage")
        self.assertTrue(all(result["ev"]["checks"].values()), msg=result["ev"]["checks"])

    def test_ashby_verified_12_of_12(self):
        case = ashby_case(self.root)
        rec, result = self._run_case(case)
        self.assertEqual(result["status"], "verified", msg=result)
        self.assertEqual(rec["status"], "verified")
        self.assertEqual(rec["role_family"], "case_management")
        self.assertTrue(all(result["ev"]["checks"].values()), msg=result["ev"]["checks"])
        self.assertIn("remote", rec["remote_evidence"].lower())
        ok, ev, hybrid = verify.structured_remote_evidence(
            "ashby-demohealth", {"ashby": {"isRemote": True, "location": "Remote", "title": rec["title"]}})
        self.assertTrue(ok)
        self.assertIn("isRemote=True", ev)
        self.assertFalse(hybrid)

    def test_long_bullet_block_with_rn_clause_still_verified(self):
        case = greenhouse_case(self.root, jid="9200099")
        block = ("Requirements: strong clinical judgment and clear communication with members and providers " * 10 +
                 "Active unrestricted Registered Nurse (RN) license required; a compact state license accepted.")
        job = json.loads(case["evd"]["official"]["body"])
        job["content"] = f"<p>{REMOTE_SENT}</p><p>{block}</p>"
        body = json.dumps(job)
        p = _write(self.root, "gh_long.json", body)
        case["evd"]["official"]["body"] = body
        case["evd"]["paths"][0] = p
        case["evd"]["current_text"] = verify.text_from_official(case["evd"]["official"], case["site"])
        case["evd"]["structured"] = verify.structured_from_official(case["evd"]["official"], case["site"])
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertLessEqual(len(res.get("ann", {}).get("license_quote") or ""), 450)
        self.assertEqual(res["status"], "verified", msg=res)
        self.assertEqual(rec["status"], "verified")
        self.assertTrue(all(res["ev"]["checks"].values()), msg=res["ev"]["checks"])

    def test_runner_end_to_end_all_four_ats(self):
        cases = [workday_native_case(self.root), greenhouse_case(self.root),
                 lever_case(self.root), ashby_case(self.root)]
        store = {"schema_version": "m5.1", "records": {}, "meta": {}}
        sources_map = {}
        evd_by_key = {}
        for c in cases:
            rec = make_pending(c)
            key = rec_key(rec)
            store["records"][key] = rec
            sources_map[c["employer_id"]] = c["src"]
            evd_by_key[key] = c["evd"]

        def fake_fetch(rec, src, run_dir, stats, now_s, sleep_ok=True):
            return copy.deepcopy(evd_by_key[rec_key(rec)])

        log = []
        res = auto_annotate.auto_annotate(store, sources_map, self.root, http_client.Stats(),
                                          models.parse_utc(T0), log=log, sleep_ok=False,
                                          max_per_run=10, fetch_fn=fake_fetch, fixed_now=True)
        self.assertEqual(res["selected"], 4)
        self.assertEqual(res["attempted"], 4)
        self.assertEqual(res["verified"], 4, msg=log)
        self.assertEqual(res["pending"], 0)
        self.assertEqual(res["errors"], 0)
        for key, rec in store["records"].items():
            self.assertEqual(rec["status"], "verified", msg=key)
            self.assertEqual(rec["review_reason"], "deterministic_auto_annotation_v1")
            self.assertTrue(rec["annotations"]["license_quote"])
            self.assertTrue(rec["annotations"]["remote_quote"])


def rec_key(rec):
    return models.job_key(rec["employer_id"], rec["source_job_id"])


class NegativeFailClosedTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def test_hybrid_structured_conflict_rejected(self):
        case = greenhouse_case(self.root)
        job = json.loads(case["evd"]["official"]["body"])
        job["location"] = {"name": "Hybrid - New York Office"}
        body = json.dumps(job)
        p = _write(self.root, "gh_hybrid.json", body)
        case["evd"]["official"]["body"] = body
        case["evd"]["official"]["evidence_file"] = p
        case["evd"]["paths"][0] = p
        case["evd"]["current_text"] = verify.text_from_official(case["evd"]["official"], case["site"])
        case["evd"]["structured"] = verify.structured_from_official(case["evd"]["official"], case["site"])
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "rejected")
        self.assertEqual(rec["status"], "rejected")
        self.assertNotIn("annotations", rec)
        self.assertEqual(rec["review_reason"], "remote_hybrid_or_onsite_conflict")

    def test_compact_preferred_only_never_required_or_accepted(self):
        case = greenhouse_case(self.root, jid="9200002")
        text = ("This is a fully remote position working from home. "
                "Active Registered Nurse (RN) license required. "
                "A compact state license is preferred.")
        job = json.loads(case["evd"]["official"]["body"])
        job["content"] = f"<p>{text}</p>"
        body = json.dumps(job)
        p = _write(self.root, "gh_pref.json", body)
        case["evd"]["official"]["body"] = body
        case["evd"]["paths"][0] = p
        case["evd"]["current_text"] = verify.text_from_official(case["evd"]["official"], case["site"])
        case["evd"]["structured"] = verify.structured_from_official(case["evd"]["official"], case["site"])
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        if res["status"] == "verified":
            derived = res["ev"]["derived"]
            self.assertNotIn(res["ann"]["compact_rule"], ("required", "accepted"))
            self.assertEqual(res["ann"]["compact_rule"], derived["compact_rule"])
            self.assertEqual(bool(res["ann"]["compact_preferred"]), bool(derived["compact_preferred"]))
            self.assertNotIn(rec["compact_rule"], ("required", "accepted"))
            self.assertEqual(rec["compact_rule"], derived["compact_rule"])
        else:
            self.assertEqual(res["status"], "pending")
            self.assertEqual(rec["status"], "pending")
            self.assertNotIn("annotations", rec)
            self.assertNotIn(rec.get("compact_rule") or "", ("required", "accepted"))

    def test_missing_rn_quote_stays_pending(self):
        case = greenhouse_case(self.root, jid="9200003")
        job = json.loads(case["evd"]["official"]["body"])
        job["content"] = "<p>This is a fully remote position. Join our team and grow your career.</p>"
        body = json.dumps(job)
        p = _write(self.root, "gh_norn.json", body)
        case["evd"]["official"]["body"] = body
        case["evd"]["paths"][0] = p
        case["evd"]["current_text"] = verify.text_from_official(case["evd"]["official"], case["site"])
        case["evd"]["structured"] = verify.structured_from_official(case["evd"]["official"], case["site"])
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "pending")
        self.assertEqual(rec["status"], "pending")
        self.assertNotIn("annotations", rec)
        self.assertTrue(rec["pending_reason_codes"])
        self.assertIn("missing_rn_evidence", rec["pending_reason_codes"])

    def test_apply_404_lands_closed(self):
        case = greenhouse_case(self.root, jid="9200004")
        case["evd"]["apply"]["http_status"] = 404
        case["evd"]["apply"]["body"] = "<html><title>404 Not Found</title></html>"
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "closed")
        self.assertEqual(rec["status"], "closed")
        self.assertNotIn("annotations", rec)

    def test_ambiguous_residence_never_writes_allowed_states(self):
        case = greenhouse_case(self.root, jid="9200005")
        text = (REMOTE_SENT + " " + RN_SENT + " " +
                "Candidates must reside in one of the states where we currently operate or adjacent areas.")
        job = json.loads(case["evd"]["official"]["body"])
        job["content"] = f"<p>{text}</p>"
        body = json.dumps(job)
        p = _write(self.root, "gh_res.json", body)
        case["evd"]["official"]["body"] = body
        case["evd"]["paths"][0] = p
        case["evd"]["current_text"] = verify.text_from_official(case["evd"]["official"], case["site"])
        case["evd"]["structured"] = verify.structured_from_official(case["evd"]["official"], case["site"])
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "pending")
        self.assertEqual(rec["status"], "pending")
        self.assertNotIn("annotations", rec)
        self.assertEqual(rec.get("allowed_residence_states") or "", "")

    def test_auto_exclude_rules(self):
        cases = [
            ("Field RN Care Manager", "Dallas, TX", "auto_exclude", "field_role_not_fully_remote"),
            ("RN Care Manager - Field", "Texas", "auto_exclude", "field_role_not_fully_remote"),
            ("RN Case Manager", "Field - Dallas, TX", "auto_exclude", "field_role_not_fully_remote"),
            ("Home Health RN Reviewer", "Dallas, TX", "auto_exclude", "home_health_or_hospice_no_remote_signal"),
            ("Hospice RN Care Manager", "Austin, TX", "auto_exclude", "home_health_or_hospice_no_remote_signal"),
            ("RN Care Manager", "1234 Main Street, Suite 500, Austin, TX", "auto_exclude", "onsite_address_no_remote_signal"),
            ("Psychiatric Nurse Practitioner - Remote", "Remote", "auto_exclude", "non_rn_primary_credential"),
            ("LPN - Remote Care Manager", "Remote", "auto_exclude", "non_rn_primary_credential"),
            ("Remote Sales Representative", "Remote", "auto_exclude", "non_rn_primary_credential"),
            ("LCSW Remote Care Manager", "Remote", "auto_exclude", "non_rn_primary_credential"),
            ("RN Care Manager", "New York, NY", "human_review", "multi_location_no_remote_signal"),
        ]
        for title, loc, cat, code in cases:
            rec = {"title": title, "location_label": loc}
            got = auto_annotate.classify_candidate(rec, {"status": "active"})
            self.assertEqual(got, (cat, code), msg=f"{title} / {loc}")

    def test_auto_exclude_writes_rejected_without_network(self):
        store = {"schema_version": "m5.1", "records": {}, "meta": {}}
        for i, title in enumerate(["RN Care Manager - Field", "Remote LPN Care Manager",
                                   "Remote RN Care Manager"]):
            rec = models.new_record(
                employer_id="x", employer_name="X", source_job_id=str(i), title=title,
                canonical_url=f"https://jobs.example.com/{i}", apply_url=f"https://jobs.example.com/{i}/apply",
                role_family="case_management", source_site_key="x", now_iso=T0,
                posted_at="2026-12-20", location_label="Remote" if i else "Field - Dallas, TX")
            rec["status"] = "pending"
            rec["pending_reason_codes"] = ["new_discovery_requires_manual_annotation"]
            store["records"][rec_key(rec)] = rec
        called = []
        res = auto_annotate.auto_annotate(
            store, {}, self.root, http_client.Stats(), models.parse_utc(T0),
            max_per_run=10, fixed_now=True,
            fetch_fn=lambda *a, **k: called.append(a) or {})
        self.assertEqual(res["auto_excluded"], 2)
        self.assertEqual(store["records"]["x:0"]["status"], "rejected")
        self.assertEqual(store["records"]["x:1"]["status"], "rejected")
        self.assertEqual(store["records"]["x:2"]["status"], "pending")
        self.assertEqual(len(called), 1, "only the auto_enrich candidate may be fetched")


class ConcurrencyAndCacheTests(unittest.TestCase):
    def test_stats_thread_safe(self):
        stats = http_client.Stats()
        u = "https://a.example.com/x"

        def w(i):
            for _ in range(50):
                stats.record({"requested_url": u, "http_status": 200 if i % 2 else 429})
        threads = [threading.Thread(target=w, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        d = stats.as_dict()
        self.assertEqual(d["requests"], 400)
        self.assertEqual(d["http_429"], 200)
        self.assertEqual(d["by_host"]["a.example.com"]["requests"], 400)

    def test_run_bucketed_serial_within_host_concurrent_across_hosts(self):
        active = {}
        max_active = {}
        lock = threading.Lock()
        items = [(f"h{i % 4}", i) for i in range(8)]

        def worker(it):
            host = it[0]
            with lock:
                active[host] = active.get(host, 0) + 1
                max_active[host] = max(max_active.get(host, 0), active[host])
            time.sleep(0.05)
            with lock:
                active[host] -= 1

        collect.run_bucketed(items, lambda it: it[0], worker, workers=4)
        self.assertTrue(all(v == 1 for v in max_active.values()), msg=max_active)
        self.assertEqual(len(max_active), 4)

    def _fetch_cache_case(self, mode, key, extra_jobs, jid_list):
        run_dir = tempfile.mkdtemp()
        src = {"employer_id": key, "status": "active", "fetch": {"mode": mode, mode + "_slug": "acme"}}
        recs = []
        for jid in jid_list:
            recs.append({"employer_id": key, "source_job_id": jid, "title": "RN Care Manager",
                         "canonical_url": f"https://jobs.example.com/{jid}",
                         "apply_url": f"https://jobs.example.com/{jid}/apply",
                         "source_site_key": extra_jobs[0],
                         "allowed_hosts": extra_jobs[1]})
        stats = http_client.Stats()
        cache = {}
        lock = threading.Lock()
        apply_resp = {
            "requested_url": "https://jobs.example.com/x/apply",
            "url": "https://jobs.example.com/x/apply",
            "final_url": "https://jobs.example.com/x/apply",
            "redirects": [], "http_status": 200,
            "body": "<html><title>RN Care Manager</title><form><input type='file' name='resume'></form></html>",
            "body_bytes": 90, "error": None, "fetched_at": T0, "rate_limited": False, "elapsed_ms": 1,
        }
        with mock.patch.object(sources, "fetch_page", return_value=apply_resp), \
             mock.patch.object(sources, "save_evidence",
                               side_effect=lambda rd, sub, k, ext, body: os.path.join(rd, sub, f"{k}.{ext}")):
            for rec in recs:
                collect.fetch_job_evidence(rec, src, run_dir, stats, T0, sleep_ok=False,
                                           list_cache=cache, list_cache_lock=lock)
        return stats

    def test_greenhouse_list_cache_single_request(self):
        job = {"id": 101, "title": "RN Care Manager", "location": {"name": "Remote"},
               "content": "Remote", "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/101"}
        job2 = dict(job, id=102, absolute_url="https://job-boards.greenhouse.io/acme/jobs/102")
        resp = {"http_status": 200, "json": {"jobs": [job, job2]}, "body": json.dumps({"jobs": [job, job2]}),
                "final_url": "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true",
                "fetched_at": T0, "url": "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"}
        with mock.patch.object(sources, "fetch_greenhouse", return_value=resp) as fg:
            self._fetch_cache_case("greenhouse", "acme", ("greenhouse-acme",
                                                          {"official": ["boards-api.greenhouse.io"], "apply": ["job-boards.greenhouse.io"]}),
                                   ["101", "102"])
            self.assertEqual(fg.call_count, 1)

    def test_lever_list_cache_single_request(self):
        job = {"id": "abc-1", "text": "RN Care Manager", "description": "Remote",
               "categories": {"location": "Remote"}, "hostedUrl": "https://jobs.lever.co/acme/abc-1"}
        job2 = dict(job, id="abc-2", hostedUrl="https://jobs.lever.co/acme/abc-2")
        resp = {"http_status": 200, "json": [job, job2], "body": json.dumps([job, job2]),
                "final_url": "https://api.lever.co/v0/postings/acme?mode=json", "fetched_at": T0,
                "url": "https://api.lever.co/v0/postings/acme?mode=json"}
        with mock.patch.object(sources, "fetch_lever", return_value=resp) as fl:
            self._fetch_cache_case("lever", "acme", ("lever", {"official": ["api.lever.co"], "apply": ["jobs.lever.co"]}),
                                   ["abc-1", "abc-2"])
            self.assertEqual(fl.call_count, 1)

    def test_ashby_list_cache_single_request(self):
        job = {"id": "az-1", "title": "RN Care Manager", "location": "Remote", "isRemote": True,
               "descriptionHtml": "<p>Remote</p>", "jobUrl": "https://jobs.ashbyhq.com/acme/az-1",
               "applyUrl": "https://jobs.ashbyhq.com/acme/az-1/application"}
        job2 = dict(job, id="az-2", jobUrl="https://jobs.ashbyhq.com/acme/az-2",
                    applyUrl="https://jobs.ashbyhq.com/acme/az-2/application")
        resp = {"http_status": 200, "json": {"jobs": [job, job2]}, "body": json.dumps({"jobs": [job, job2]}),
                "final_url": "https://api.ashbyhq.com/posting-api/job-board/acme", "fetched_at": T0,
                "url": "https://api.ashbyhq.com/posting-api/job-board/acme"}
        with mock.patch.object(sources, "fetch_ashby", return_value=resp) as fa:
            self._fetch_cache_case("ashby", "acme", ("ashby-acme",
                                                     {"official": ["api.ashbyhq.com"], "apply": ["jobs.ashbyhq.com"]}),
                                   ["az-1", "az-2"])
            self.assertEqual(fa.call_count, 1)

    def test_reverify_concurrent_buckets_keep_per_host_serial(self):
        records = {}
        sources_map = {}
        for i in range(6):
            emp = f"emp{i % 3}"
            rec = models.new_record(
                employer_id=emp, employer_name=emp, source_job_id=str(100 + i),
                title="RN Care Manager", canonical_url=f"https://{emp}.example.com/{i}",
                apply_url=f"https://{emp}.example.com/{i}/apply", role_family="case_management",
                source_site_key=emp, now_iso=T0, posted_at="2026-12-20", location_label="Remote")
            rec["status"] = "verified"
            rec["annotations"] = {"license_quote": "Active RN license required."}
            records[rec_key(rec)] = rec
            sources_map[emp] = {"employer_id": emp, "status": "active",
                                "fetch": {"mode": "direct_official", "official_entry_url": f"https://{emp}.example.com"}}
        store = {"schema_version": "m5.1", "records": records, "meta": {}}
        active, max_active = {}, {}
        lock = threading.Lock()

        def fake_fetch(rec, src, run_dir, stats, now_s, sleep_ok=True, **kw):
            emp = rec["employer_id"]
            with lock:
                active[emp] = active.get(emp, 0) + 1
                max_active[emp] = max(max_active.get(emp, 0), active[emp])
            time.sleep(0.05)
            with lock:
                active[emp] -= 1
            return {"official": {}, "apply": {}, "fallback": {}, "probes": {}, "paths": [],
                    "current_text": "", "structured": {}, "errors": []}

        with mock.patch.object(collect, "fetch_job_evidence", side_effect=fake_fetch):
            res = collect.reverify(store, sources_map, tempfile.mkdtemp(), http_client.Stats(),
                                   models.parse_utc(T0), sleep_ok=False, fixed_now=True)
        self.assertEqual(len(res), 6)
        self.assertTrue(all(v == 1 for v in max_active.values()), msg=max_active)
        self.assertEqual(len(max_active), 3)


class ConcentrationGuardTests(unittest.TestCase):
    def test_blocked_when_at_least_ten_and_share_exceeds_cap(self):
        self.assertTrue(auto_annotate.concentration_blocked(16, 43))   # 17/44 = 38.6%
        self.assertFalse(auto_annotate.concentration_blocked(9, 10))   # below 10 floor
        self.assertFalse(auto_annotate.concentration_blocked(10, 30))  # 11/31 = 35.5%
        self.assertTrue(auto_annotate.concentration_blocked(10, 26))   # 11/27 = 40.7%

    def test_round_robin_pauses_concentrated_employer_and_serves_others(self):
        items = []
        for i in range(5):
            items.append({"job_key": f"centene:{i}", "employer_id": "centene",
                          "role_family": "utilization_review"})
        for i in range(4):
            items.append({"job_key": f"cvs:{i}", "employer_id": "cvs",
                          "role_family": "case_management"})
        for i in range(3):
            items.append({"job_key": f"newemp:{i}", "employer_id": "newemp",
                          "role_family": "telephone_triage"})
        counts = {"centene": 16, "cvs": 2, "newemp": 0}
        counts["other"] = 25  # real baseline total 43: 17/44 = 38.6% > 38% cap
        selected, info = auto_annotate.select_candidates(items, counts, max_per_run=6)
        self.assertIn("centene", info["paused_employers"])
        self.assertEqual(len(selected), 6)
        self.assertFalse(any(it["employer_id"] == "centene" for it in selected),
                         "concentrated employer must be paused for the run")
        # low-volume employers are served first and triage roles preferred within an employer
        employers = [it["employer_id"] for it in selected]
        self.assertEqual(employers.count("newemp"), 3)
        self.assertEqual(employers.count("cvs"), 3)
        self.assertEqual(selected[0]["role_family"], "telephone_triage")
        # baseline 43 (centene 16/43) must pause centene even though 40+ candidates exist
        many = [{"job_key": f"o{i}:{j}", "employer_id": f"o{i}", "role_family": "case_management"}
                for i in range(20) for j in range(3)]
        counts43 = {"centene": 16, "cvs": 2, "other": 25}
        sel2, info2 = auto_annotate.select_candidates(many + items[:5], counts43, max_per_run=40)
        self.assertIn("centene", info2["paused_employers"])
        self.assertFalse(any(it["employer_id"] == "centene" for it in sel2))
        self.assertEqual(len(sel2), 40)

    def test_max_per_run_zero_disables(self):
        store = {"schema_version": "m5.1", "records": {}, "meta": {}}
        res = auto_annotate.auto_annotate(store, {}, tempfile.mkdtemp(), http_client.Stats(),
                                          models.parse_utc(T0), max_per_run=0, fixed_now=True)
        self.assertFalse(res["enabled"])
        self.assertEqual(res["attempted"], 0)


class Sprint2AFixRegressionTests(unittest.TestCase):
    """Sprint 2A-fix: clause-level extraction and full-text conflict guards."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def _run(self, case):
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        return rec, res

    def _workday_desc(self, desc_html, title=None, jid="R-70001", name="wd_desc.json", location="Remote - US"):
        case = workday_native_case(self.root, jid=jid, title=title or "Utilization Review Nurse")
        body = json.loads(case["evd"]["official"]["body"])
        info = body["jobPostingInfo"]
        info["jobDescription"] = desc_html
        info["location"] = location
        raw = json.dumps(body)
        p = _write(self.root, name, raw)
        case["evd"]["official"]["body"] = raw
        case["evd"]["official"]["evidence_file"] = p
        case["evd"]["paths"][0] = p
        case["evd"]["fallback"]["body"] = raw
        case["evd"]["fallback"]["evidence_file"] = p
        case["evd"]["current_text"] = verify.text_from_official(case["evd"]["official"], case["site"])
        case["evd"]["structured"] = verify.structured_from_official(case["evd"]["official"], case["site"])
        return case

    def _greenhouse_html(self, html_body, title="RN Reviewer - Remote", jid="9200010",
                         slug="coherehealth", name="gh_custom.json"):
        case = greenhouse_case(self.root, jid=jid, title=title)
        case["site"] = f"greenhouse-{slug}"
        case["employer_id"] = slug
        case["employer_name"] = slug.title()
        case["allowed_hosts"] = {"official": ["boards-api.greenhouse.io", "job-boards.greenhouse.io"],
                                 "apply": ["job-boards.greenhouse.io"]}
        src = dict(case["src"])
        src["employer_id"] = slug
        src["fetch"] = {"mode": "greenhouse", "greenhouse_slug": slug}
        case["src"] = src
        job = json.loads(case["evd"]["official"]["body"])
        job["content"] = html_body
        body = json.dumps(job)
        p = _write(self.root, name, body)
        case["evd"]["official"]["body"] = body
        case["evd"]["official"]["evidence_file"] = p
        case["evd"]["paths"][0] = p
        case["evd"]["official"]["final_url"] = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
        case["canonical_url"] = f"https://job-boards.greenhouse.io/{slug}/jobs/{jid}"
        if slug == "oscar":
            case["apply_url"] = f"https://job-boards.greenhouse.io/embed/job_app?for=oscar&token={jid}"
        else:
            case["apply_url"] = case["canonical_url"]
        case["evd"]["apply"]["final_url"] = case["apply_url"]
        case["evd"]["current_text"] = verify.text_from_official(case["evd"]["official"], case["site"])
        case["evd"]["structured"] = verify.structured_from_official(case["evd"]["official"], case["site"])
        return case

    # 1) elevance: hybrid / commuting / "working in person or virtually" salary disclaimer
    def test_01_hybrid_commute_salary_disclaimer_rejected(self):
        desc = (
            "<p>This role enables associates to work virtually full-time, with the exception of "
            "required in-person training sessions.</p>"
            "<p>Alternate locations may be considered if candidates reside within a commuting "
            "distance from an office.</p>"
            "<p>Please note that per our policy on hybrid/virtual work, candidates not within a "
            "reasonable commuting distance from the posting location(s) will not be considered for "
            "employment, unless an accommodation is granted as required by law.</p>"
            "<p>Elevance Health operates in a Hybrid Workforce Strategy.</p>"
            "<p>Current, unrestricted RN license in applicable state required. Multi-state licensure "
            "is required if this individual is providing services in multiple states.</p>"
            "<p>For candidates working in person or virtually in the below locations, the salary* "
            "range for this specific position is $75,680 to $119,196.</p>")
        case = self._workday_desc(desc, title="Telephonic Nurse Case Manager II", name="wd_elevance.json")
        rec, res = self._run(case)
        self.assertEqual(res["status"], "rejected", msg=res)
        self.assertEqual(rec["status"], "rejected")
        self.assertEqual(rec["review_reason"], "remote_hybrid_or_onsite_conflict")

    # 2) coherehealth: offshore role rejected; US places / tribal terms not misflagged
    def test_02_offshore_role_rejected_without_us_false_positives(self):
        offshore_html = (
            "<p>This is a remote position.</p>"
            "<p>Must-haves: Registered Indian Nurse with active NCLEX US RN license. Minimum of 3 "
            "years of US RN clinical experience.</p>"
            "<p>Nurses opting to work out of office would work from Nacharam office in Hyderabad, India.</p>"
            "<p>Active unrestricted Registered Nurse (RN) license required.</p>")
        case = self._greenhouse_html(offshore_html, title="RN Reviewer - Prior Auth",
                                     jid="7984206003", slug="coherehealth", name="gh_offshore.json")
        rec, res = self._run(case)
        self.assertEqual(res["status"], "rejected", msg=res)
        self.assertEqual(rec["review_reason"], "non_us_offshore_role")

        safe_html = (
            f"<p>{REMOTE_SENT}</p><p>{RN_SENT} {COMPACT_SENT}</p>"
            "<p>Indianapolis, Indiana. Indian Health Service experience preferred. "
            "American Indian community outreach.</p>")
        case2 = self._greenhouse_html(safe_html, title="RN Care Manager - Remote",
                                      jid="9200011", slug="ophelia", name="gh_us_safe.json")
        rec2, res2 = self._run(case2)
        self.assertNotEqual(rec2.get("review_reason"), "non_us_offshore_role")
        self.assertEqual(res2["status"], "verified", msg=res2)

    # 3) humana: HTML <ul><li> blocks, Preferred Compact must not become required
    def test_03_humana_html_lists_section_isolation(self):
        desc = (
            "<h1><b>Use your skills to make an impact</b></h1>"
            "<p><b>Required Qualifications </b></p><ul>"
            "<li>Must reside in Louisiana</li>"
            "<li>Licensed Registered Nurse (RN) in the state of Louisiana with no disciplinary action "
            "with the ability to be licensed in multiple states</li>"
            "<li>3&#43; years of varied RN nursing experience</li>"
            "<li>Ability to work independently under general instructions and with a team</li></ul>"
            "<p><b>Preferred Qualifications</b></p><ul>"
            "<li>Education: BSN or Bachelor&#39;s degree in a related field</li>"
            "<li>Experience in Utilization Management Review and/or Prior Authorization</li>"
            "<li>Experience with MCG guidelines</li>"
            "<li>Compact Nursing License</li></ul>"
            "<p><b>Additional Information</b></p>"
            "<p><b>Workstyle: </b>Remote work at home</p>"
            "<p><b>Location: </b>Must reside in and perform work in the state of Louisiana</p>"
            "<p><b>Schedule: </b>S<b>unday-Thursday 8:00 AM to 5:00 PM Central Time</b> in most time "
            "zones, with ability to work over-time, weekends as needed to support business needs.</p>"
            "<p><b>Travel: </b>While this is a remote position, occasional travel to Humana's offices "
            "for training or meetings may be required.</p>"
            "<p><b>Work at Home Requirements: </b>To ensure Home or Hybrid Home/Office employees' "
            "ability to work effectively, the self-provided internet service of Home or Hybrid "
            "Home/Office employees must meet the following criteria: At minimum, a download speed of "
            "25 Mbps and an upload speed of 10 Mbps is required.</p>")
        case = self._workday_desc(desc, title="Utilization Management Nurse (Sunday - Thursday)",
                                  jid="R-440014", name="wd_humana.json")
        rec, res = self._run(case)
        self.assertEqual(res["status"], "verified", msg=res)
        self.assertTrue(all(res["ev"]["checks"].values()), msg=res["ev"]["checks"])
        ann = rec["annotations"]
        self.assertEqual(ann["compact_rule"], "unclear")
        self.assertNotIn(ann["compact_rule"], ("required", "accepted"))
        self.assertIsInstance(ann["compact_preferred"], bool)
        self.assertEqual(ann["residence_rule"], "required_in_state")
        self.assertEqual(ann["allowed_residence_states"], "Louisiana")
        self.assertEqual(ann["weekend_rule"], "required")
        self.assertLessEqual(len(ann["license_quote"]), 450)
        self.assertLessEqual(len(ann["remote_quote"]), 450)
        self.assertEqual(rec["compact_rule"], "unclear")

    # 4) ophelia: "can't live in NY; must reside in a compact state" + weekend schedule
    def test_04_ophelia_compact_state_residence_and_weekend(self):
        html_body = (
            "<p>Ophelia's Telehealth Triage RN are the primary point of contact for active Ophelia "
            "patients with clinical questions or needing additional support.</p>"
            "<p><strong>Training, Schedule, and License Requirements:</strong></p><ul>"
            "<li>Part-time availability at 20 hours; required consistent Saturday + Sunday availability</li>"
            "<li>Registered Nurse</li>"
            "<li>Active License in Compact State; Active NY License (can't live in NY); must reside "
            "in a compact state</li>"
            "<li>Rotating availability to support flexible scheduling needs</li></ul>"
            "<p><strong>Our Benefits For Full-Time Employees Include:</strong></p><ul>"
            "<li>Remote work in the United States</li>"
            "<li>Work From Home Stipend</li></ul>")
        case = self._greenhouse_html(
            html_body,
            title="Weekend Part-Time Telehealth Triage Registered Nurse (New York + Compact State "
                  "RN License Required) - 20 hours",
            jid="4813741008", slug="ophelia", name="gh_ophelia.json")
        rec, res = self._run(case)
        self.assertEqual(res["status"], "verified", msg=res)
        ann = rec["annotations"]
        self.assertEqual(ann["residence_rule"], "restricted_states")
        self.assertTrue(str(ann["allowed_residence_states"] or "").strip())
        self.assertNotEqual(ann["residence_rule"], "not_stated")
        parsed = residence.parse_residence(ann["allowed_residence_states"], ann["residence_rule"])
        self.assertEqual(parsed.get("residence_parse_status"), "parsed")
        self.assertEqual(ann["weekend_rule"], "required")
        self.assertLessEqual(len(ann["license_quote"]), 450)
        self.assertLessEqual(len(ann["remote_quote"]), 450)
        self.assertIn("remote work in the united states", ann["remote_quote"].lower())

    # 5) oscar: open to candidates who reside in: A; B; C...
    def test_05_oscar_residence_state_list_parsed(self):
        html_body = (
            "<p>Work Location: This is a remote position, open to candidates who reside in: "
            "Arizona; Arkansas; California; Colorado; District of Columbia.</p>"
            "<p>Requirements: Active, unrestricted Licensed Registered Nurse (RN) in the states of "
            "TX, GA, FL or a compact license covering all 3 states, with no disciplinary action.</p>"
            "<p>Working Shift: Monday through Friday, 10:00 a.m. to 7:00 p.m. ET.</p>")
        case = self._greenhouse_html(html_body, title="Bilingual Registered Nurse - Oscar Virtual Care",
                                     jid="8471265", slug="oscar", name="gh_oscar.json")
        rec, res = self._run(case)
        self.assertEqual(res["status"], "verified", msg=res)
        ann = rec["annotations"]
        self.assertEqual(ann["residence_rule"], "restricted_states")
        self.assertNotEqual(ann["residence_rule"], "not_stated")
        self.assertTrue(str(ann["allowed_residence_states"] or "").strip())
        parsed = residence.parse_residence(ann["allowed_residence_states"], ann["residence_rule"])
        self.assertEqual(parsed.get("residence_parse_status"), "parsed")
        self.assertIn("AZ", parsed.get("allowed_residence_state_codes") or [])
        self.assertIn("DC", parsed.get("allowed_residence_state_codes") or [])

    # 6) driving travel rejection + Highmark office template not killed
    def test_06_field_driving_travel_rejected_highmark_safe(self):
        drive_desc = (
            "<p><b>Workstyle: </b>Remote work at home</p>"
            "<p><b>Required Qualifications</b></p><ul>"
            "<li>Licensed Registered Nurse (RN) in the (appropriate state) with no disciplinary action "
            "and the ability to obtain an Illinois RN License</li></ul>"
            "<p><b>Preferred Qualifications</b></p><ul>"
            "<li>The potential to travel with this role up to 25% of the day.</li></ul>"
            "<p><b>Additional Information</b></p>"
            "<p>This role is part of Humana's driver safety program and therefore requires an "
            "individual to have a valid state driver's license and are expected to maintain "
            "personal vehicle liability insurance.</p>"
            "<p><b>Work at Home Requirements: </b>To ensure Home or Hybrid Home/Office employees' "
            "ability to work effectively, the self-provided internet service of Home or Hybrid "
            "Home/Office employees must meet the following criteria.</p>")
        case = self._workday_desc(drive_desc, title="Care Manager, Telephonic Nurse",
                                  jid="R-441175", name="wd_drive.json")
        rec, res = self._run(case)
        self.assertEqual(res["status"], "rejected", msg=res)
        self.assertEqual(rec["review_reason"], "field_driving_travel_required")

        hm_desc = (
            "<p>Working at Home - Pennsylvania</p>"
            "<p><b>LICENSES or CERTIFICATIONS</b></p><p><b>Required</b></p><ul>"
            "<li>Current State RN licensure OR Current multi-state licensure through the enhanced "
            "Nurse Licensure Compact (eNLC)</li></ul>"
            "<p><b>Travel Required:</b></p><ul><li>Less than 25%</li></ul>")
        case2 = self._workday_desc(hm_desc, title="Senior Case Manager RN (Remote)",
                                   jid="J292329", name="wd_highmark.json", location="PA, Working at Home")
        rec2, res2 = self._run(case2)
        self.assertEqual(res2["status"], "verified", msg=res2)
        self.assertNotEqual(rec2.get("review_reason"), "field_driving_travel_required")
        self.assertEqual(rec2["travel"], "required")

    # 7) workday_phenom: new canonical_url on Workday host uses CXS; legacy stays Phenom
    def test_07_workday_phenom_new_canonical_cxs_and_legacy_phenom(self):
        host = "cvshealth.wd1.myworkdayjobs.com"
        jid = "R1121198"
        canon = f"https://{host}/CVS_Health_Careers/job/Work-at-Home-TX/{jid}"
        apply_url = canon + "/apply"
        title = "Case Manager Registered Nurse - Work At Home"
        desc = ("<p>This is a fully remote position working from home.</p>"
                "<p>Active, unrestricted multi-state RN license in the state of residence is required.</p>")
        cxs_body = json.dumps({"jobPostingInfo": {
            "jobReqId": jid, "title": title, "canApply": True, "externalUrl": canon,
            "location": "Work at Home, Texas", "jobDescription": desc}})
        src = {"employer_id": "cvs", "employer_name": "CVS Health", "status": "active",
               "official_careers_url": "https://jobs.cvshealth.com",
               "fetch": {"mode": "workday_phenom",
                         "workday": {"host": host, "tenant": "cvshealth", "site": "CVS_Health_Careers"}}}
        rec = models.new_record(
            employer_id="cvs", employer_name="CVS Health", source_job_id=jid, title=title,
            canonical_url=canon, apply_url=apply_url, role_family="case_management",
            source_site_key="cvs", now_iso=T0, posted_at="2026-12-20",
            location_label="Work at Home, Texas", raw_location="Work at Home, Texas")
        rec["status"] = "pending"
        rec["pending_reason_codes"] = ["new_discovery_requires_manual_annotation"]
        allowed = sources.allowed_hosts_for_source(src, jid)
        self.assertIn(host, allowed["official"])
        rec["allowed_hosts"] = allowed
        apply_html = (f"<html><head><title>{title}</title></head><body><form>"
                      f"<input type='file' name='resume'><input name='email'></form>"
                      f"<p>{jid}</p></body></html>")
        ap_resp = {"requested_url": apply_url, "url": apply_url, "final_url": apply_url,
                   "redirects": [], "http_status": 200, "body": apply_html,
                   "body_bytes": len(apply_html), "error": None, "fetched_at": T0,
                   "rate_limited": False, "elapsed_ms": 1}
        cxs_resp = {"requested_url": canon, "url": canon, "final_url": canon, "redirects": [],
                    "http_status": 200, "body": cxs_body, "body_bytes": len(cxs_body),
                    "error": None, "fetched_at": T0, "rate_limited": False, "elapsed_ms": 1}
        stats = http_client.Stats()

        def _fake_save(run_dir, subdir, key, ext, body):
            d = os.path.join(run_dir, subdir)
            os.makedirs(d, exist_ok=True)
            safe = re.sub(r"[^A-Za-z0-9._-]+", "__", key)
            p = os.path.join(d, f"{safe}.{ext}")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(body or "")
            return p

        with mock.patch.object(sources, "fetch_page") as fp, \
             mock.patch.object(sources, "save_evidence", side_effect=_fake_save), \
             mock.patch.object(sources, "fetch_cxs_detail", return_value=cxs_resp) as fc, \
             mock.patch.object(collect.http_client, "fetch_once", return_value=ap_resp):
            evd = collect.fetch_job_evidence(rec, src, tempfile.mkdtemp(dir=self.root), stats, T0,
                                             sleep_ok=False)
        self.assertEqual(evd["official"].get("kind"), "workday_cxs_record")
        self.assertFalse(fp.called, "new Workday canonical must not fetch the SPA HTML page")
        self.assertTrue(fc.called)
        self.assertEqual(evd["fallback"].get("kind"), "workday_cxs_job_detail")
        res = auto_annotate.evaluate_and_apply(rec, src, evd, T0)
        self.assertEqual(res["status"], "verified", msg=res)
        self.assertEqual(rec["status"], "verified")
        self.assertTrue(all(res["ev"]["checks"].values()), msg=res["ev"]["checks"])

        # legacy Phenom URL keeps the original official_page path
        legacy = dict(rec)
        legacy_canon = "https://jobs.cvshealth.com/us/en/job/R1120993/Utilization-Management-Nurse"
        legacy["canonical_url"] = legacy_canon
        legacy["apply_url"] = legacy_canon
        legacy["allowed_hosts"] = allowed
        legacy["status"] = "pending"
        page_html = ("<html><head><title>Utilization Management Nurse</title></head><body>"
                     "Application</body></html>")
        page_resp = {"requested_url": legacy_canon, "url": legacy_canon, "final_url": legacy_canon,
                     "redirects": [], "http_status": 200, "body": page_html,
                     "body_bytes": len(page_html), "error": None, "fetched_at": T0,
                     "rate_limited": False, "elapsed_ms": 1}
        with mock.patch.object(sources, "fetch_page", return_value=page_resp) as fp2, \
             mock.patch.object(sources, "save_evidence", side_effect=_fake_save), \
             mock.patch.object(sources, "fetch_cxs_detail", return_value=cxs_resp), \
             mock.patch.object(collect.http_client, "fetch_once", return_value=ap_resp):
            evd2 = collect.fetch_job_evidence(legacy, src, tempfile.mkdtemp(dir=self.root), stats, T0,
                                              sleep_ok=False)
        self.assertTrue(fp2.called)
        self.assertEqual(fp2.call_args[0][0], legacy_canon)
        self.assertEqual(evd2["official"].get("kind"), "official_page")

    # 8) run_cycle shares one list_cache/lock between reverify and auto_annotate
    def test_08_run_cycle_shared_list_cache(self):
        root = self.root
        store_path = os.path.join(root, "store", "jobs.json")
        sources_path = os.path.join(root, "sources.json")
        logs_dir = os.path.join(root, "logs")
        evidence_dir = os.path.join(root, "evidence")
        pub_dir = os.path.join(root, "published")
        lock_path = os.path.join(root, "locks", "run.lock")
        for d in (os.path.dirname(store_path), logs_dir, evidence_dir, pub_dir, os.path.dirname(lock_path)):
            os.makedirs(d, exist_ok=True)
        store = {"schema_version": "m5.1", "records": {}, "meta": {}}
        sources_map = {"acme": {"employer_id": "acme", "status": "active",
                                "fetch": {"mode": "greenhouse", "greenhouse_slug": "acme"}}}
        captured = {}

        def fake_reverify(store_, sources_, run_dir, stats, now_dt, **kw):
            captured["reverify"] = (kw.get("list_cache"), kw.get("list_cache_lock"))
            return []

        def fake_auto(store_, sources_, run_dir, stats, now_dt, **kw):
            captured["auto"] = (kw.get("list_cache"), kw.get("list_cache_lock"))
            return {"verified": 0, "auto_excluded": 0, "selected": 0}

        quality = {"critical_issue_count": 0, "issues": [], "source_degraded": [],
                   "verified_count": 0, "verified_employers": 0}
        with mock.patch.object(config, "STORE_PATH", store_path), \
             mock.patch.object(config, "SOURCES_PATH", sources_path), \
             mock.patch.object(config, "LOGS_DIR", logs_dir), \
             mock.patch.object(config, "M51_EVIDENCE", evidence_dir), \
             mock.patch.object(config, "PUBLISHED_DIR", pub_dir), \
             mock.patch.object(run_cycle, "LOCK_PATH", lock_path), \
             mock.patch.object(store_mod, "load_store", return_value=store), \
             mock.patch.object(store_mod, "save_store", return_value=None), \
             mock.patch.object(store_mod, "snapshot_store", return_value=store_path), \
             mock.patch.object(config, "load_sources", return_value=(sources_map, {})), \
             mock.patch.object(config, "save_sources", return_value=None), \
             mock.patch.object(collect, "discover", return_value=({}, {})), \
             mock.patch.object(collect, "reverify", side_effect=fake_reverify), \
             mock.patch.object(collect, "auto_annotate", side_effect=fake_auto), \
             mock.patch.object(publish, "update_revocations", return_value=({"version": 1}, [])), \
             mock.patch.object(quality_check, "run_check", return_value=quality), \
             mock.patch.object(build_public, "build_bundle",
                               return_value={"ok": True, "manifest": {"total": 0, "employer_count": 0}}):
            rc = run_cycle.run_cycle(["--now", T0, "--run-id", "t-share-cache", "--no-sleep"])
        self.assertEqual(rc, 0)
        self.assertIn("reverify", captured)
        self.assertIn("auto", captured)
        rv_cache, rv_lock = captured["reverify"]
        aa_cache, aa_lock = captured["auto"]
        self.assertIsInstance(rv_cache, dict)
        self.assertIs(rv_cache, aa_cache, "reverify and auto_annotate must share the same list_cache")
        self.assertIs(rv_lock, aa_lock, "reverify and auto_annotate must share the same lock")


class Sprint2AHotfixRegressionTests(unittest.TestCase):
    """Sprint 2A VPS hotfix: field/face-to-face guards, RN-preferred-only,
    Highmark office/remote template avoidance, Workday CXS gone auto-close,
    and stored allowed_hosts union refresh."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def _wd_case(self, desc_html, title="Utilization Review Nurse", jid="R-70001",
                 emp="humana", host="humana.wd5.myworkdayjobs.com", tenant="humana",
                 site_name="Humana_External_Career_Site", location="Remote - US"):
        canon = f"https://{host}/{site_name}/job/{location.replace(' ', '-')}_{jid}"
        apply_url = canon + "/apply"
        cxs = {
            "jobPostingInfo": {
                "jobReqId": jid, "title": title, "canApply": True,
                "externalUrl": canon, "location": location,
                "jobDescription": desc_html,
            }
        }
        cxs_body = json.dumps(cxs)
        off = {"_site": "workday", "kind": "workday_cxs_record", "http_status": 200,
               "final_url": canon, "body": cxs_body, "error": None,
               "fetched_at": T0, "evidence_file": ""}
        ap = {"kind": "workday_apply_page", "http_status": 200, "final_url": apply_url,
              "body": f"<html><head><title>{title}</title></head><body><form>"
                      f"<input type='file' name='resume'></form><p>{jid}</p></body></html>",
              "error": None, "fetched_at": T0, "evidence_file": ""}
        fb = {"kind": "workday_cxs_job_detail", "http_status": 200, "final_url": canon,
              "body": cxs_body, "error": None, "fetched_at": T0, "evidence_file": ""}
        p1 = _write(self.root, f"wd_{emp}_{jid}_official.json", cxs_body)
        p2 = _write(self.root, f"wd_{emp}_{jid}_apply.html", ap["body"])
        off["evidence_file"] = p1
        ap["evidence_file"] = p2
        fb["evidence_file"] = p1
        evd = _evd(off, ap, fb, [p1, p2])
        src = {"employer_id": emp, "status": "active",
               "fetch": {"mode": "workday_native",
                         "workday": {"host": host, "tenant": tenant, "site": site_name}}}
        return {
            "employer_id": emp, "employer_name": emp.title(), "source_job_id": jid,
            "site": "workday", "canonical_url": canon, "apply_url": apply_url, "title": title,
            "allowed_hosts": sources.allowed_hosts_for_source(src, jid),
            "src": src, "evd": evd,
        }

    def _cxs_resp(self, status, body="", url="https://example.invalid/cxs"):
        return {"requested_url": url, "url": url, "final_url": url, "redirects": [],
                "http_status": status, "body": body, "body_bytes": len(body or ""),
                "error": None, "fetched_at": T0, "rate_limited": False, "elapsed_ms": 1,
                "attempts": [{"http_status": status}]}

    # 1) Sedgwick R62650: field title with Telecommuter location is auto_excluded;
    #    curly driver's license + MVR / frequent travel is rejected without network.
    def test_09_sedgwick_field_title_auto_exclude_and_curly_driver_mvr_rejected(self):
        rec = {"title": "RN Field Case Manager", "location_label": "US Telecommuter"}
        self.assertEqual(auto_annotate.classify_candidate(rec, {"status": "active"}),
                         ("auto_exclude", "field_role_not_fully_remote"))
        self.assertTrue(auto_annotate._title_field_hit("RN Field Case Manager"))
        self.assertFalse(auto_annotate._title_field_hit("RN Care Manager - related field"))
        self.assertFalse(auto_annotate._title_field_hit("RN Care Manager - in the field of oncology"))
        self.assertFalse(auto_annotate._field_driving_hit(
            "While this is a remote position, occasional travel to our offices for training or meetings may be required."))

        desc = (
            "<p>This is a fully remote position working from home. "
            "Active unrestricted Registered Nurse (RN) license required. "
            "Compact state license accepted or an active RN license in the state of residence. "
            "Must hold a valid driver\u2019s license, pass a motor vehicle record (MVR) check, "
            "and be available for frequent travel.</p>")
        case = self._wd_case(desc, title="RN Field Case Manager", jid="R62650", emp="sedgwick",
                             host="sedgwick.wd1.myworkdayjobs.com", tenant="sedgwick",
                             site_name="Sedgewick_Careers", location="US Telecommuter")
        rec2 = make_pending(case)
        built = auto_annotate.build_annotations(rec2, case["src"], case["evd"], T0)
        self.assertIsNone(built["ann"])
        self.assertEqual(built["reason"], "field_driving_travel_required")
        self.assertTrue(built.get("reject"))
        self.assertTrue(auto_annotate._field_driving_hit(
            "Valid driver\u2019s license and motor vehicle record required."))
        res = auto_annotate.evaluate_and_apply(rec2, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "rejected")
        self.assertEqual(rec2["status"], "rejected")
        self.assertEqual(rec2["review_reason"], "field_driving_travel_required")

    # 2) Humana R-440427: face-to-face assessments + member facing + TB screening.
    def test_10_humana_440427_face_to_face_member_facing_tb_rejected(self):
        desc = (
            "<p>This is a fully remote position working from home. "
            "Active unrestricted Registered Nurse (RN) license required. "
            "Compact state license accepted or an active RN license in the state of residence.</p>"
            "<p>Performs telephonic and face-to-face assessments with members. "
            "This role is considered member facing and requires face-to-face meetings with injured workers.</p>"
            "<p>This role is required to be screened for TB and participates in the "
            "tuberculosis (TB) screening program.</p>")
        case = self._wd_case(desc, title="Mom's First Maternity, Telephonic Nurse",
                             jid="R-440427", emp="humana", location="Remote - US")
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "rejected", msg=res)
        self.assertEqual(res["reason"], "field_driving_travel_required")
        self.assertEqual(rec["status"], "rejected")
        self.assertEqual(rec["review_reason"], "field_driving_travel_required")

    # 3) Humana R-435778: occasional office travel for training/meetings must NOT be killed.
    def test_11_humana_435778_occasional_office_training_travel_verified(self):
        desc = (
            _descr_html() +
            "<p>Travel: While this is a remote position, occasional travel to Humana's offices "
            "for training or meetings may be required.</p>")
        case = self._wd_case(desc, title="LTSS Utilization Management Nurse",
                             jid="R-435778", emp="humana", location="Remote - US")
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "verified", msg=res)
        self.assertEqual(rec["status"], "verified")
        self.assertTrue(all(res["ev"]["checks"].values()), msg=res["ev"]["checks"])

    # 4) Centene 1651697: RN only preferred (CCDS required) must stay pending.
    def test_12_centene_1651697_rn_preferred_only_stays_pending(self):
        desc = (
            "<p>This is a fully remote position working from home.</p>"
            "<p>Required Qualifications: CCDS (Certified Clinical Documentation Specialist) "
            "required or: RN (Registered Nurse) license preferred.</p>"
            "<p>Compact state license preferred.</p>")
        case = self._wd_case(desc, title="DRG Reviewer", jid="1651697", emp="centene",
                             host="centene.wd5.myworkdayjobs.com", tenant="centene",
                             site_name="Centene_External", location="Remote - US")
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "pending", msg=res)
        self.assertEqual(res["reason"], "rn_evidence_insufficient")
        self.assertEqual(rec["status"], "pending")
        self.assertNotIn("annotations", rec)
        self.assertNotIn(rec.get("compact_rule") or "", ("required", "accepted"))
        self.assertTrue(auto_annotate._rn_preferred_only_clause(
            "CCDS required or: RN (Registered Nurse) license preferred."))
        self.assertFalse(auto_annotate._rn_preferred_only_clause(
            "Active unrestricted Registered Nurse (RN) license required."))

    # 5) Highmark J286264: "Office-Based or Remote Position" template avoided -> structured.
    def test_13_highmark_office_based_or_remote_template_avoided(self):
        desc = (
            "<p>This is an Office-Based or Remote Position.</p>"
            "<p>Active unrestricted Registered Nurse (RN) license required. "
            "Compact state license accepted or an active RN license in the state of residence.</p>")
        case = self._wd_case(desc, title="Senior Case Manager RN - Oncology (Remote)",
                             jid="J286264", emp="highmark",
                             host="highmarkhealth.wd1.myworkdayjobs.com", tenant="highmarkhealth",
                             site_name="Highmark_Health_Careers", location="PA, Working at Home")
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "verified", msg=res)
        rq = rec["annotations"]["remote_quote"]
        self.assertNotIn("office-based or remote", rq.lower())
        self.assertIn("working at home", rq.lower())
        self.assertLessEqual(len(rq), 450)
        self.assertEqual(rec["status"], "verified")

    # 5b) Long Workday multi-location structured remote evidence is clipped to <=450.
    def test_18_long_structured_remote_quote_clipped_to_450(self):
        desc = (
            "<p>Active unrestricted Registered Nurse (RN) license required. "
            "Compact state license accepted or an active RN license in the state of residence.</p>")
        case = self._wd_case(desc, title="Senior Case Manager RN - Remote",
                             jid="J291817", emp="highmark",
                             host="highmarkhealth.wd1.myworkdayjobs.com", tenant="highmarkhealth",
                             site_name="Highmark_Health_Careers", location="PA, Working at Home - Pennsylvania")
        raw = json.loads(case["evd"]["official"]["body"])
        raw["jobPostingInfo"]["additionalLocations"] = [
            f"{st}, Working at Home - State {i}" for i, st in enumerate(
                ["MD", "WA", "NC", "LA", "KY", "KS", "IN", "IL", "GA", "IA", "FL", "CO",
                 "CA", "DE", "CT", "AR", "AZ", "AL", "AK", "NV", "VT", "TN", "ID", "OK",
                 "HI", "MS", "UT", "NH", "NM", "WY", "ND", "SD", "RI", "WV", "TX", "DC",
                 "OH", "NJ", "OR", "SC", "MO", "VA", "MA", "NE", "MN", "MI", "WI", "NY", "ME"])]
        body = json.dumps(raw)
        with open(case["evd"]["official"]["evidence_file"], "w", encoding="utf-8") as fh:
            fh.write(body)
        case["evd"]["official"]["body"] = body
        case["evd"]["fallback"]["body"] = body
        case["evd"]["current_text"] = verify.text_from_official(case["evd"]["official"], "workday")
        case["evd"]["structured"] = verify.structured_from_official(case["evd"]["official"], "workday")
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "verified", msg=res)
        rq = rec["annotations"]["remote_quote"]
        self.assertLessEqual(len(rq), 450)
        self.assertIn("working at home", rq.lower())
        self.assertNotIn("office-based or remote", rq.lower())

    # 6) Workday CXS 404: skip apply request and close via evaluate_and_apply.
    def test_14_workday_cxs_404_skips_apply_and_closes(self):
        case = self._wd_case(_descr_html(), jid="R-441001", emp="centene",
                             host="centene.wd5.myworkdayjobs.com", tenant="centene",
                             site_name="Centene_External")
        rec = make_pending(case)
        cxs = self._cxs_resp(404, json.dumps({"errorCode": "NOT_FOUND"}))
        with mock.patch.object(sources, "fetch_cxs_detail", return_value=cxs), \
             mock.patch.object(sources, "save_evidence", return_value="tmp/wd_cxs_gone.json"), \
             mock.patch.object(collect.http_client, "fetch_once") as fo:
            evd = collect.fetch_job_evidence(rec, case["src"], tempfile.mkdtemp(dir=self.root),
                                             http_client.Stats(), T0, sleep_ok=False)
        self.assertFalse(fo.called, "apply request must be skipped on CXS 404")
        self.assertIn("skipped_apply_on_workday_cxs_gone", evd["errors"])
        self.assertEqual(evd["official"]["http_status"], 404)
        self.assertEqual(evd.get("apply"), {})
        self.assertTrue(auto_annotate._is_workday_cxs_gone(404, ""))
        self.assertTrue(auto_annotate._is_workday_cxs_gone(410, "<html>gone</html>"))
        res = auto_annotate.evaluate_and_apply(rec, case["src"], evd, T0)
        self.assertEqual(res["status"], "closed", msg=res)
        self.assertEqual(rec["status"], "closed")
        self.assertEqual(rec["pending_reason_codes"], [])
        self.assertEqual(rec["source_http_status"], 404)
        self.assertTrue(rec["verification_errors"])
        self.assertEqual(rec["change_history"][-1]["to"], "closed")

    # 7) Workday CXS 403 with JSON errorCode=S22: skip apply and close; HTML 403 stays pending.
    def test_15_workday_cxs_403_s22_closes_but_html_403_stays_pending(self):
        case = self._wd_case(_descr_html(), jid="R-441002", emp="centene",
                             host="centene.wd5.myworkdayjobs.com", tenant="centene",
                             site_name="Centene_External")
        rec = make_pending(case)
        body = json.dumps({"errorCode": "S22", "message": "permission denied"})
        cxs = self._cxs_resp(403, body)
        with mock.patch.object(sources, "fetch_cxs_detail", return_value=cxs), \
             mock.patch.object(sources, "save_evidence", return_value="tmp/wd_cxs_gone.json"), \
             mock.patch.object(collect.http_client, "fetch_once") as fo:
            evd = collect.fetch_job_evidence(rec, case["src"], tempfile.mkdtemp(dir=self.root),
                                             http_client.Stats(), T0, sleep_ok=False)
        self.assertFalse(fo.called, "apply request must be skipped on CXS 403/S22")
        self.assertIn("skipped_apply_on_workday_cxs_gone", evd["errors"])
        self.assertTrue(auto_annotate._is_workday_cxs_gone(403, body))
        res = auto_annotate.evaluate_and_apply(rec, case["src"], evd, T0)
        self.assertEqual(res["status"], "closed", msg=res)
        self.assertEqual(rec["status"], "closed")
        self.assertEqual(rec["source_http_status"], 403)
        self.assertEqual(rec["pending_reason_codes"], [])

        # plain HTML 403 (WAF) must never be mistaken for a closed posting
        self.assertFalse(auto_annotate._is_workday_cxs_gone(403, "<html>403 Forbidden</html>"))
        self.assertFalse(collect._is_workday_cxs_gone(403, "<html>403 Forbidden</html>"))
        case2 = self._wd_case(_descr_html(), jid="R-441003", emp="centene",
                              host="centene.wd5.myworkdayjobs.com", tenant="centene",
                              site_name="Centene_External")
        case2["evd"]["official"]["http_status"] = 403
        case2["evd"]["official"]["body"] = "<html><body><h1>403 Forbidden</h1></body></html>"
        rec2 = make_pending(case2)
        res2 = auto_annotate.evaluate_and_apply(rec2, case2["src"], case2["evd"], T0)
        self.assertEqual(res2["status"], "pending", msg=res2)
        self.assertEqual(rec2["status"], "pending")
        self.assertNotEqual(rec2["status"], "closed")

    # 8) Legacy stored allowed_hosts only jobs.centene.com / jobs.cvshealth.com must be unioned
    #    with sources.json hosts and persisted when auto-annotate verifies.
    def test_16_allowed_hosts_legacy_union_fixes_existing_records(self):
        self.assertEqual(
            auto_annotate.merge_allowed_hosts(
                {"official": ["jobs.centene.com"], "apply": ["jobs.centene.com"]},
                {"official": ["centene.wd5.myworkdayjobs.com", "jobs.centene.com"],
                 "apply": ["centene.wd5.myworkdayjobs.com"]}),
            {"official": ["jobs.centene.com", "centene.wd5.myworkdayjobs.com"],
             "apply": ["jobs.centene.com", "centene.wd5.myworkdayjobs.com"]})
        case = self._wd_case(_descr_html(), jid="1652001", emp="centene",
                             host="centene.wd5.myworkdayjobs.com", tenant="centene",
                             site_name="Centene_External")
        rec = make_pending(case)
        rec["allowed_hosts"] = {"official": ["jobs.centene.com"], "apply": ["jobs.centene.com"]}
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "verified", msg=res)
        self.assertIn("centene.wd5.myworkdayjobs.com", rec["allowed_hosts"]["official"])
        self.assertIn("jobs.centene.com", rec["allowed_hosts"]["official"])
        self.assertIn("centene.wd5.myworkdayjobs.com", rec["allowed_hosts"]["apply"])
        self.assertIn("jobs.centene.com", rec["allowed_hosts"]["apply"])

    # 9) collect.reverify uses the same union and refreshes stored allowed_hosts.
    def test_17_reverify_union_allows_host_and_refreshes_record(self):
        case = self._wd_case(_descr_html(), jid="1121998", emp="cvs",
                             host="cvshealth.wd1.myworkdayjobs.com", tenant="cvshealth",
                             site_name="CVS_Health_Careers")
        rec = make_pending(case)
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "verified", msg=res)
        rec["allowed_hosts"] = {"official": ["jobs.cvshealth.com"], "apply": ["jobs.cvshealth.com"]}
        store = {"schema_version": "m5.1", "records": {rec_key(rec): rec}, "meta": {}}
        with mock.patch.object(collect, "fetch_job_evidence",
                               return_value=copy.deepcopy(case["evd"])):
            rows = collect.reverify(store, {"cvs": case["src"]}, tempfile.mkdtemp(dir=self.root),
                                    http_client.Stats(), models.parse_utc(T0),
                                    sleep_ok=False, fixed_now=True)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "verified", msg=rows[0])
        self.assertEqual(rec["status"], "verified")
        self.assertIn("cvshealth.wd1.myworkdayjobs.com", rec["allowed_hosts"]["official"])
        self.assertIn("jobs.cvshealth.com", rec["allowed_hosts"]["official"])
        self.assertIn("cvshealth.wd1.myworkdayjobs.com", rec["allowed_hosts"]["apply"])


class Sprint2AHotfix2RegressionTests(unittest.TestCase):
    """Sprint 2A-hotfix2: field/travel hard guards, residence extraction,
    plan-conditional isolation, license-quote precedence and pessimistic
    single-run concentration bound."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def _wd_case(self, desc_html, title="Care Manager (RN)", jid="1680000",
                 emp="centene", host="centene.wd5.myworkdayjobs.com",
                 tenant="centene", site_name="Centene_External",
                 location="Remote-WI"):
        canon = f"https://{host}/{site_name}/job/{location.replace(' ', '-')}_{jid}"
        apply_url = canon + "/apply"
        cxs = {"jobPostingInfo": {
            "jobReqId": jid, "title": title, "canApply": True,
            "externalUrl": canon, "location": location, "jobDescription": desc_html}}
        cxs_body = json.dumps(cxs)
        off = {"_site": "workday", "kind": "workday_cxs_record", "http_status": 200,
               "final_url": canon, "body": cxs_body, "error": None,
               "fetched_at": T0, "evidence_file": ""}
        ap = {"kind": "workday_apply_page", "http_status": 200, "final_url": apply_url,
              "body": (f"<html><head><title>{title}</title></head><body><form>"
                       f"<input type='file' name='resume'></form><p>{jid}</p></body></html>"),
              "error": None, "fetched_at": T0, "evidence_file": ""}
        fb = {"kind": "workday_cxs_job_detail", "http_status": 200, "final_url": canon,
              "body": cxs_body, "error": None, "fetched_at": T0, "evidence_file": ""}
        p1 = _write(self.root, f"wd2_{emp}_{jid}_official.json", cxs_body)
        p2 = _write(self.root, f"wd2_{emp}_{jid}_apply.html", ap["body"])
        off["evidence_file"] = p1
        ap["evidence_file"] = p2
        fb["evidence_file"] = p1
        evd = _evd(off, ap, fb, [p1, p2])
        src = {"employer_id": emp, "status": "active",
               "fetch": {"mode": "workday_native",
                         "workday": {"host": host, "tenant": tenant, "site": site_name}}}
        return {"employer_id": emp, "employer_name": emp.title(), "source_job_id": jid,
                "site": "workday", "canonical_url": canon, "apply_url": apply_url,
                "title": title, "allowed_hosts": sources.allowed_hosts_for_source(src, jid),
                "src": src, "evd": evd}

    def _run_case(self, case, loc=None):
        rec = make_pending(case, location=loc or case["evd"]["official"]["final_url"].split("/job/")[1].split("_")[0].replace("-", " "))
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        return rec, res

    def _base_html(self, extra):
        return (f"<p>{REMOTE_SENT} {RN_SENT} {COMPACT_SENT}</p>{extra}")

    # 1) centene:1680276: field responsibilities + up to 50% travel, no driver's license
    def test_01_1680276_field_responsibilities_50pct_travel_rejected(self):
        desc = self._base_html(
            "<p>Key Details: This is a remote, work-from-home role with field responsibilities, "
            "requiring up to 50% travel for face-to-face member visits throughout Kent and "
            "Sussex counties. Candidates must hold a Delaware RN license.</p>")
        case = self._wd_case(desc, jid="1680276", location="Remote-DE")
        rec = make_pending(case, location="Remote-DE")
        built = auto_annotate.build_annotations(rec, case["src"], case["evd"], T0)
        self.assertIsNone(built["ann"])
        self.assertEqual(built["reason"], "field_driving_travel_required")
        self.assertTrue(built.get("reject"))
        rec2 = make_pending(case, location="Remote-DE")
        res = auto_annotate.evaluate_and_apply(rec2, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "rejected", msg=res)
        self.assertEqual(rec2["review_reason"], "field_driving_travel_required")

    # 2) centene:1675448: 50% field-based travel + field visits may take place
    def test_02_1675448_field_based_travel_and_field_visits_rejected(self):
        desc = self._base_html(
            "<p>This primarily remote position requires up to 50% field-based travel throughout "
            "Essex and Union counties. Field visits may take place at members' residences, "
            "nursing facilities or medical day care programs.</p>")
        case = self._wd_case(desc, jid="1675448", location="Remote-NJ")
        rec = make_pending(case, location="Remote-NJ")
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "rejected", msg=res)
        self.assertEqual(res["reason"], "field_driving_travel_required")
        self.assertTrue(auto_annotate._field_driving_hit(
            "This remote position requires 50% field-based travel."))
        self.assertTrue(auto_annotate._field_driving_hit(
            "Field visits may take place at members' residences."))

    # 3) centene:1670249: approximately 50% travel for member visits / face-to-face member visits
    def test_03_1670249_approx_50pct_travel_and_face_to_face_visits_rejected(self):
        desc = self._base_html(
            "<p>This remote Care Manager (RN) position supports members in Hudson and Essex "
            "counties. The role requires approximately 50% travel for member visits.</p>")
        case = self._wd_case(desc, jid="1670249", location="Remote-NJ")
        rec = make_pending(case, location="Remote-NJ")
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "rejected", msg=res)
        self.assertEqual(res["reason"], "field_driving_travel_required")
        self.assertTrue(auto_annotate._field_driving_hit(
            "This remote role includes travel for face-to-face member visits."))
        self.assertTrue(auto_annotate._field_driving_hit(
            "This remote role requires face-to-face patient assessments."))
        self.assertTrue(auto_annotate._field_driving_hit(
            "This position requires travel up to 50% of the time."))

    # 4) Highmark "Travel Required: Less than 25%" / "TRAVEL REQUIREMENT 0% - 25%" must survive
    def test_04_highmark_low_travel_wording_not_miskilled(self):
        desc1 = (
            "<p>Working at Home - Pennsylvania</p>"
            "<p><b>LICENSES or CERTIFICATIONS</b></p><ul>"
            "<li>Current State RN licensure OR Current multi-state licensure through the "
            "enhanced Nurse Licensure Compact (eNLC)</li></ul>"
            "<p><b>Travel Required:</b></p><ul><li>Less than 25%</li></ul>")
        case1 = self._wd_case(desc1, title="Senior Case Manager RN (Remote)",
                              jid="J292329", emp="highmark",
                              host="highmarkhealth.wd1.myworkdayjobs.com",
                              tenant="highmarkhealth", site_name="Highmark_Health_Careers",
                              location="PA, Working at Home")
        self.assertFalse(auto_annotate._field_driving_hit(
            "Working at Home - Pennsylvania. Travel Required: Less than 25%."))
        rec1 = make_pending(case1, location="PA, Working at Home")
        res1 = auto_annotate.evaluate_and_apply(rec1, case1["src"], case1["evd"], T0)
        self.assertEqual(res1["status"], "verified", msg=res1)
        self.assertNotEqual(res1["reason"], "field_driving_travel_required")

        desc2 = self._base_html(
            "<p><b>TRAVEL REQUIREMENT</b></p><ul><li>0% - 25%</li></ul>"
            "<p><b>Travel: </b>0%-25%</p>")
        case2 = self._wd_case(desc2, title="Senior Case Manager RN (Remote)",
                              jid="J292330", emp="highmark",
                              host="highmarkhealth.wd1.myworkdayjobs.com",
                              tenant="highmarkhealth", site_name="Highmark_Health_Careers",
                              location="PA, Working at Home")
        self.assertFalse(auto_annotate._field_driving_hit(
            "TRAVEL REQUIREMENT 0% - 25%"))
        self.assertFalse(auto_annotate._field_driving_hit(
            "Travel: up to 10% travel; up to 20% travel"))
        self.assertFalse(auto_annotate._field_driving_hit(
            "While this is a remote position, occasional travel to our offices for training or "
            "meetings may be required."))
        rec2 = make_pending(case2, location="PA, Working at Home")
        built2 = auto_annotate.build_annotations(rec2, case2["src"], case2["evd"], T0)
        self.assertNotEqual(built2.get("reason"), "field_driving_travel_required")

    # 5) centene 1678933 / 1680410 / 1680412: requiring <State> residency / residency in <State> (NC)
    def test_05_centene_requiring_state_residency_and_parenthetical_code(self):
        variants = [
            ("1678933", "Remote-LA", "Remote role requiring Louisiana residency.", "LA", "Louisiana"),
            ("1680410", "Remote-FL", "Remote role requiring Florida residency.", "FL", "Florida"),
            ("1680412", "Remote-NC", "Remote role requiring residency in North Carolina (NC).", "NC", "North Carolina"),
        ]
        for jid, loc, sent, code, label in variants:
            desc = self._base_html(f"<p>Key Details: {sent}</p>")
            case = self._wd_case(desc, title="Utilization Review Clinician - Behavioral Health",
                                 jid=jid, location=loc)
            rec = make_pending(case, location=loc)
            built = auto_annotate.build_annotations(rec, case["src"], case["evd"], T0)
            self.assertIsNotNone(built["ann"], msg=(jid, built))
            ann = built["ann"]
            self.assertEqual(ann["residence_rule"], "required_in_state", msg=(jid, ann))
            self.assertNotEqual(ann["residence_rule"], "not_stated", msg=jid)
            parsed = residence.parse_residence(ann["allowed_residence_states"], ann["residence_rule"])
            self.assertEqual(parsed["residence_parse_status"], "parsed", msg=(jid, parsed))
            self.assertEqual(parsed["allowed_residence_state_codes"], [code], msg=(jid, parsed))
            self.assertEqual(ann["allowed_residence_states"], label, msg=(jid, ann))

    # 6) centene:1661834: applicants who reside in either Arizona, Nevada, Oregon and Washington state
    def test_06_1661834_applicants_reside_in_either_states(self):
        desc = self._base_html(
            "<p>Key Details: This role will support our Marketplace/Ambetter members in multiple "
            "states, looking for applicants who reside in either Arizona, Nevada, Oregon and "
            "Washington state. RN compact nursing licensure is preferred or the ability to "
            "achieve licensures in other states as needed.</p>")
        case = self._wd_case(desc, title="Clinical Review Nurse - Concurrent Review",
                             jid="1661834", location="Remote-AZ")
        rec = make_pending(case, location="Remote-AZ")
        built = auto_annotate.build_annotations(rec, case["src"], case["evd"], T0)
        self.assertIsNotNone(built["ann"], msg=built)
        ann = built["ann"]
        self.assertEqual(ann["residence_rule"], "restricted_states", msg=ann)
        self.assertNotEqual(ann["residence_rule"], "not_stated", msg=ann)
        parsed = residence.parse_residence(ann["allowed_residence_states"], ann["residence_rule"])
        self.assertEqual(parsed["residence_parse_status"], "parsed", msg=parsed)
        self.assertEqual(sorted(parsed["allowed_residence_state_codes"]), ["AZ", "NV", "OR", "WA"])

    # 7) centene:1679680: multi sub-plan conditional notes isolated; matching OK note retained
    def test_07_1679680_plan_conditional_notes_isolated_from_residence_and_travel(self):
        desc = self._base_html(
            "<p><b>License/Certification:</b></p><ul>"
            "<li>RN - Registered Nurse - State Licensure and/or Compact State Licensure required</li>"
            "<li>For YouthCare Illinois plan only: Bachelor's Degree and IL RN licensure required. "
            "Must reside in IL</li>"
            "<li>For Sunshine Health (FL) Only: Employees supporting Florida's Children's Medical "
            "Services (CMS) must have a minimum of two years of pediatric experience. May require "
            "up to 80% local travel required</li>"
            "<li>For Trillium Community Health Plan Only: RN (Registered Nurse) licensure in "
            "Oregon required</li></ul>")
        case = self._wd_case(desc, jid="1679680", location="Remote-WI")
        rec = make_pending(case, location="Remote-WI")
        clauses = auto_annotate.split_clauses(case["evd"], rec)
        cond_texts = [c["text"] for c in clauses if c["section"] == "plan_conditional"]
        self.assertTrue(any("Must reside in IL" in t for t in cond_texts), msg=cond_texts)
        self.assertTrue(any("80% local travel" in t for t in cond_texts), msg=cond_texts)
        built = auto_annotate.build_annotations(rec, case["src"], case["evd"], T0)
        self.assertNotEqual(built.get("reason"), "field_driving_travel_required", msg=built)
        self.assertIsNotNone(built["ann"], msg=built)
        ann = built["ann"]
        self.assertEqual(ann["residence_rule"], "not_stated", msg=ann)
        self.assertEqual(ann["allowed_residence_states"], "", msg=ann)
        self.assertNotEqual(ann["residence_rule"], "required_in_state")

        # Matching single plan note for this job state (Remote-OK) stays usable
        ok_desc = (
            f"<p>{REMOTE_SENT} {RN_SENT}</p>"
            "<p>Key Details: Must reside within Oklahoma or be willing to relocate to Oklahoma.</p>"
            "<p><b>License/Certification:</b></p><ul>"
            "<li>For Oklahoma Complete Health Only: Oklahoma Registered Nurse (RN) license or "
            "Compact Registered Nurse (RN) license required.</li></ul>")
        case2 = self._wd_case(ok_desc, title="RN Director, Care Management",
                              jid="1677160", location="Remote-OK")
        rec2 = make_pending(case2, location="Remote-OK")
        clauses2 = auto_annotate.split_clauses(case2["evd"], rec2)
        self.assertFalse(any(c["section"] == "plan_conditional" for c in clauses2), msg=clauses2)
        built2 = auto_annotate.build_annotations(rec2, case2["src"], case2["evd"], T0)
        self.assertIsNotNone(built2["ann"], msg=built2)
        self.assertIn("Oklahoma", built2["ann"]["license_quote"])
        self.assertEqual(built2["ann"]["residence_rule"], "required_in_state")

    # 8) centene:1680069: explicit single non-active-NLC state RN license beats generic template
    def test_08_1680069_new_york_single_state_license_not_template_accepted(self):
        desc = (
            f"<p>This is a fully remote position working from home. {RN_SENT} {COMPACT_SENT}</p>"
            "<p>Key Details: Candidates must have a New York RN license.</p>"
            "<p>License/Certification: RN - Registered Nurse - State Licensure and/or Compact "
            "State Licensure required</p>")
        case = self._wd_case(desc, jid="1680069", location="Remote-NY")
        rec = make_pending(case, location="Remote-NY")
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "verified", msg=res)
        self.assertEqual(rec["status"], "verified")
        self.assertEqual(rec["compact_rule"], "unclear", msg=rec.get("annotations"))
        self.assertNotEqual(rec["compact_rule"], "accepted")
        self.assertIn("New York RN license", rec["annotations"]["license_quote"])
        self.assertNotIn("State Licensure and/or Compact State Licensure",
                         rec["annotations"]["license_quote"])

    # 9) centene:1680065: explicit compact mandate beats generic template
    def test_09_1680065_compact_mandate_beats_generic_template(self):
        desc = (
            f"<p>This is a fully remote position working from home. {RN_SENT} {COMPACT_SENT}</p>"
            "<p>Key Details: This remote position is open nationwide and requires a compact RN "
            "license.</p>"
            "<p>License/Certification: RN - Registered Nurse - State Licensure and/or Compact "
            "State Licensure required</p>")
        case = self._wd_case(desc, jid="1680065", location="Remote-NJ")
        rec = make_pending(case, location="Remote-NJ")
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "verified", msg=res)
        self.assertIn("requires a compact RN license", rec["annotations"]["license_quote"])
        self.assertEqual(rec["compact_rule"], "required", msg=rec.get("annotations"))
        self.assertNotEqual(rec["compact_rule"], "accepted")

    # 10) select_candidates pessimistic upper bound: baseline 16/52 + 25 same-employer candidates
    def test_10_select_candidates_pessimistic_upper_bound_never_exceeds_cap(self):
        items = [{"job_key": f"centene:{i}", "employer_id": "centene",
                  "role_family": "case_management"} for i in range(25)]
        counts = {"centene": 16, "other": 36}
        self.assertEqual(sum(counts.values()), 52)
        selected, info = auto_annotate.select_candidates(items, counts, max_per_run=40)
        k = len(selected)
        self.assertEqual(k, 6, msg=info)
        self.assertTrue(all(it["employer_id"] == "centene" for it in selected))
        self.assertLessEqual((16 + k) / float(52 + k), 0.38)
        self.assertLessEqual((16 + k) / float(52 + k), 0.40)
        self.assertIn("centene", info["paused_employers"])
        self.assertGreater((16 + k + 1) / float(52 + k + 1), 0.38)

    # 11) Wave 1: salary extraction isolates dollar clauses and never leaks license text
    def test_11_extract_salary_returns_only_dollar_clause_and_word_boundary_truncation(self):
        long_text = (
            "License/Certification: LCSW, LMSW, LMHC, LPC or RN license required "
            "Active unrestricted Licensed Clinical Social Worker (LCSW) licensure in the state of "
            "residence and ability to obtain state licensure in good standing without disciplinary action "
            "Pay Range: $35 - $50/hr with comprehensive medical dental vision retirement benefits "
            "paid time off professional development allowance continuing education reimbursement "
            "and additional workplace support programs available to all eligible full time employees")
        out = auto_annotate.extract_salary(long_text)
        self.assertIn("$35", out, msg=out)
        self.assertIn("$50", out, msg=out)
        self.assertNotIn("LCSW", out, msg=out)
        self.assertFalse(out.lower().startswith("license"), msg=out)
        self.assertLessEqual(len(out), 200, msg=out)
        if out.endswith("\u2026"):
            # No mid-word cut: every whitespace token before the ellipsis is a full source word.
            source_words = set(re.findall(r"[A-Za-z0-9$./-]+", long_text))
            tokens = re.findall(r"[A-Za-z0-9$./-]+", out[:-1])
            self.assertTrue(tokens and tokens[-1] in source_words, msg=(tokens[-3:], out))
        # License-only text without a dollar amount never returns license text.
        self.assertEqual(
            auto_annotate.extract_salary(
                "License/Certification: LCSW, LMSW, LMHC, LPC or RN license required "
                "Active unrestricted clinical licensure in the state of residence"),
            "",
        )
        # Wave 1 comma/range parsing must not regress with the Wave 3 stop rule.
        self.assertEqual(
            auto_annotate.extract_salary("Base Pay: $72,500 - $120,000 per year plus bonus."),
            "Base Pay: $72,500 - $120,000 per year",
        )
        self.assertIn("$62-$65K", auto_annotate.extract_salary("Annual salary: $62-$65K. Apply now."))

    # 12) Wave 1: Tuesday-Saturday / Sunday-Thursday body schedules are required; negations stay free
    def test_12_weekend_rule_body_schedule_and_negations(self):
        self.assertEqual(
            auto_annotate.weekend_rule(
                "Schedule is Tuesday through Saturday, 8:00 AM to 5:00 PM.", ""),
            "required",
        )
        self.assertEqual(
            auto_annotate.weekend_rule(
                "Schedule is Sunday through Thursday, 8:00 AM to 5:00 PM Central Time.", ""),
            "required",
        )
        self.assertEqual(
            auto_annotate.weekend_rule("Must be available Saturdays and Sundays.", ""),
            "required",
        )
        for negated in ("No Saturdays.", "No weekends required.", "Not required to work weekends.",
                        "Monday through Friday, 8:00 AM to 5:00 PM.",
                        "No Saturdays or Sundays required.",
                        "Monday through Friday, no Saturday/Sunday.",
                        "Off Saturday and Sunday.",
                        "No weekends, Saturdays, or Sundays.",
                        "Posted on Sunday, Dec 15, 2026. Monday through Friday 8am-5pm.",
                        "Work hours: Monday - Friday 8am-5pm. Application closes Saturday."):
            self.assertEqual(
                auto_annotate.weekend_rule(negated, ""), "explicitly_free", msg=negated)

    # 13) Wave 1: preferred experience after required experience is still extracted + word-boundary clip
    def test_13_extract_experience_preferred_after_required_and_truncation(self):
        req, pref = auto_annotate.extract_experience(
            "3+ years of acute care RN experience required. "
            "2+ years of utilization review experience preferred.")
        self.assertIn("3+ years", req)
        self.assertNotIn("preferred", req.lower())
        self.assertIn("2+ years", pref)
        self.assertIn("preferred", pref.lower())
        # Order independent: preferred before required still works.
        req2, pref2 = auto_annotate.extract_experience(
            "2+ years of utilization review preferred. 3+ years of acute care RN experience required.")
        self.assertIn("3+ years", req2)
        self.assertIn("preferred", pref2.lower())
        long_req, _ = auto_annotate.extract_experience(
            "3+ years of " + " ".join(["experience"] * 40) + " required.")
        self.assertLessEqual(len(long_req), 180)
        self.assertTrue(long_req.endswith("\u2026") or len(long_req) <= 180)

    # 14) Wave 1: plan_conditional sub-plan text never pollutes main_clauses guards/extractors
    def test_14_plan_conditional_isolated_from_guards_and_extractors(self):
        desc = (
            f"<p>{REMOTE_SENT} {RN_SENT} {COMPACT_SENT}</p>"
            "<p>Key Details: Must reside within Oklahoma or be willing to relocate to Oklahoma.</p>"
            "<p><b>License/Certification:</b></p><ul>"
            "<li>For Oklahoma Complete Health Only: Oklahoma Registered Nurse (RN) license or "
            "Compact Registered Nurse (RN) license required.</li>"
            "<li>For Illinois Only: Must reside in Illinois. This role works Saturdays and Sundays. "
            "Pay Range: $99 - $110/hr. Required 5+ years of Illinois home health experience. "
            "This is a hybrid onsite role based in Hyderabad, India.</li></ul>")
        case = self._wd_case(desc, title="RN Care Manager", jid="1677161",
                             location="Remote-OK")
        rec = make_pending(case, location="Remote-OK")
        clauses = auto_annotate.split_clauses(case["evd"], rec)
        main_clauses = [c for c in clauses if c.get("section") != "plan_conditional"]
        self.assertFalse(
            any("Illinois" in c["text"] for c in main_clauses),
            msg=[c["text"] for c in main_clauses],
        )
        built = auto_annotate.build_annotations(rec, case["src"], case["evd"], T0)
        self.assertNotEqual(built.get("reason"), "non_us_offshore_role", msg=built)
        self.assertNotEqual(built.get("reason"), "remote_hybrid_or_onsite_conflict", msg=built)
        self.assertIsNotNone(built["ann"], msg=built)
        ann = built["ann"]
        self.assertEqual(ann["residence_rule"], "required_in_state", msg=ann)
        self.assertIn("Oklahoma", ann["allowed_residence_states"])
        self.assertNotIn("Illinois", ann["allowed_residence_states"])
        self.assertEqual(ann["weekend_rule"], "unclear", msg=ann)
        self.assertNotIn("99", ann["salary_text"], msg=ann)
        self.assertNotIn("Illinois", ann["required_experience"], msg=ann)


    # 20-24) Hotfix-1: real 160-char truncations must stop cleanly at the pay
    # unit and never absorb a preceding sentence fragment or trailing blurb.
    def test_20_extract_salary_humana_stops_after_per_year(self):
        text = (
            "knowledge, experience, education, certifications, etc. $71,100 - $97,800 per year "
            "This job is eligible for a bonus incentive plan. This incentive opportunity is "
            "available to all eligible employees.")
        out = auto_annotate.extract_salary(text)
        self.assertEqual(out, "$71,100 - $97,800 per year")
        self.assertNotIn("knowledge", out.lower())
        self.assertNotIn("bonus", out.lower())
        self.assertNotIn("incentive", out.lower())
        self.assertLess(len(out), 160)

    def test_21_extract_salary_centene_stops_after_per_hour(self):
        text = (
            "Pay Range: $27.02 - $48.55 per hour At Centene, we connect people to the care they "
            "need to live healthier lives - and the work you do here makes that impact real.")
        out = auto_annotate.extract_salary(text)
        self.assertEqual(out, "Pay Range: $27.02 - $48.55 per hour")
        self.assertNotIn("At Centene", out)
        self.assertNotIn("healthier", out)
        self.assertLess(len(out), 160)

    def test_22_extract_salary_cvs_keeps_label_range_and_drops_grade_blurb(self):
        text = (
            "Weekly Hours The typical pay range for this role is: $54,095.00 - $116,760.00 "
            "This pay range represents the base hourly rate or base annual full-time salary "
            "for all positions in the job grade within which this position falls.")
        out = auto_annotate.extract_salary(text)
        self.assertEqual(out, "The typical pay range for this role is: $54,095.00 - $116,760.00")
        self.assertNotIn("Weekly Hours", out)
        self.assertNotIn("represents", out)
        self.assertNotIn("grade", out)
        self.assertLess(len(out), 160)

    def test_23_extract_salary_oscar_drops_events_prefix_and_benefits(self):
        text = (
            "events. Pay Transparency: The base pay for this role is: $72,594 - $103,000 per year. "
            "You are also eligible for employee benefits including generous PTO, sick and safe time.")
        out = auto_annotate.extract_salary(text)
        self.assertEqual(out, "The base pay for this role is: $72,594 - $103,000 per year")
        self.assertFalse(out.lower().startswith("events"))
        self.assertNotIn("benefits", out.lower())
        self.assertNotIn("PTO", out)
        self.assertLess(len(out), 160)

    def test_24_extract_salary_ophelia_keeps_compensation_range_usd(self):
        text = (
            "questions during the interview process. Compensation Range $43.27 - $43.27 USD "
            "Interested in learning more about Ophelia and this role? Apply to work with us! "
            "A friendly recruiter will reach out.")
        out = auto_annotate.extract_salary(text)
        self.assertEqual(out, "Compensation Range $43.27 - $43.27 USD")
        self.assertNotIn("interview", out.lower())
        self.assertNotIn("Apply", out)
        self.assertLess(len(out), 160)


class Sprint2AHotfix3PhenomFallbackTests(unittest.TestCase):
    """Hotfix-2: legacy workday_phenom records fall back to the authoritative
    Workday CXS detail only when the Phenom official page failed at transport /
    5xx level AND the CXS response is conclusive (200 or deterministic gone).
    Otherwise the official failure is preserved so consecutive_failures still
    increments (fail-closed)."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def _res(self, status, body="", url="https://example.invalid/x", error=None):
        return {"requested_url": url, "url": url, "final_url": url, "redirects": [],
                "http_status": status, "body": body, "body_bytes": len(body or ""),
                "error": error, "fetched_at": T0, "rate_limited": False, "elapsed_ms": 1}

    def _legacy_urls(self, jid="1676761"):
        host = "centene.wd5.myworkdayjobs.com"
        site_name = "Centene_External"
        canon = f"https://jobs.centene.com/us/en/jobs/{jid}/clinical-review-nurse/"
        apply_url = (f"https://{host}/{site_name}/job/Remote-TX/"
                     f"Clinical-Review-Nurse---Concurrent-Review-NICU_{jid}/apply")
        return canon, apply_url

    def _good_case(self, jid="1676761"):
        host = "centene.wd5.myworkdayjobs.com"
        site_name = "Centene_External"
        canon = (f"https://{host}/{site_name}/job/Remote-TX/"
                 f"Clinical-Review-Nurse---Concurrent-Review-NICU_{jid}")
        apply_url = canon + "/apply"
        cxs_body = self._cxs_body(jid)
        ap_body = ("<html><head><title>Clinical Review Nurse - Concurrent Review NICU"
                   "</title></head><body><form><input type='file' name='resume'></form>"
                   f"<p>{jid}</p></body></html>")
        off = {"kind": "workday_cxs_record", "http_status": 200, "final_url": canon,
               "body": cxs_body, "error": None, "fetched_at": T0, "evidence_file": ""}
        ap = {"kind": "workday_apply_page", "http_status": 200, "final_url": apply_url,
              "body": ap_body, "error": None, "fetched_at": T0, "evidence_file": ""}
        fb = {"kind": "workday_cxs_job_detail", "http_status": 200, "final_url": canon,
              "body": cxs_body, "error": None, "fetched_at": T0, "evidence_file": ""}
        p1 = _write(self.root, f"good_{jid}_official.json", cxs_body)
        p2 = _write(self.root, f"good_{jid}_apply.html", ap_body)
        off["evidence_file"] = p1
        ap["evidence_file"] = p2
        fb["evidence_file"] = p1
        evd = _evd(dict(off, _site="workday"), ap, fb, [p1, p2])
        src = {"employer_id": "centene", "employer_name": "Centene", "status": "active",
               "official_careers_url": "https://jobs.centene.com",
               "fetch": {"mode": "workday_phenom",
                         "workday": {"host": host, "tenant": "centene", "site": site_name}}}
        return {"employer_id": "centene", "employer_name": "Centene", "source_job_id": jid,
                "title": "Clinical Review Nurse - Concurrent Review NICU", "site": "centene",
                "canonical_url": canon, "apply_url": apply_url,
                "allowed_hosts": sources.allowed_hosts_for_source(src, jid),
                "src": src, "evd": evd}

    def _cxs_body(self, jid="1676761"):
        return json.dumps({"jobPostingInfo": {
            "jobReqId": jid, "title": "Clinical Review Nurse - Concurrent Review NICU",
            "canApply": True,
            "externalUrl": (f"https://centene.wd5.myworkdayjobs.com/Centene_External/job/"
                            f"Remote-TX/Clinical-Review-Nurse_{jid}"),
            "location": "Remote - TX", "jobDescription": _descr_html()}})

    def _run(self, phenom_resp, cxs_resp):
        case = self._good_case()
        rec = make_pending(case, location="Remote - TX")
        res = auto_annotate.evaluate_and_apply(rec, case["src"], case["evd"], T0)
        self.assertEqual(res["status"], "verified", msg=res)
        canon, apply_url = self._legacy_urls()
        rec["canonical_url"] = canon
        rec["apply_url"] = apply_url
        src = copy.deepcopy(case["src"])
        src["consecutive_failures"] = 2
        src["last_error"] = "official_http_None"
        store = {"schema_version": "m5.1", "records": {rec_key(rec): rec}, "meta": {}}
        sources_map = {"centene": src}
        apply_html = ("<html><head><title>Clinical Review Nurse - Concurrent Review NICU"
                      "</title></head><body><form><input type='file' name='resume'>"
                      "<input name='email'></form><p>1676761</p></body></html>")
        ap_resp = self._res(200, apply_html, apply_url)

        def _fake_save(run_dir, subdir, key, ext, body):
            d = os.path.join(run_dir, subdir)
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, subdir + "." + ext)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(body or "")
            return p

        with mock.patch.object(sources, "fetch_page", return_value=phenom_resp), \
             mock.patch.object(sources, "save_evidence", side_effect=_fake_save), \
             mock.patch.object(sources, "fetch_cxs_detail", return_value=cxs_resp), \
             mock.patch.object(collect.http_client, "fetch_once", return_value=ap_resp):
            rows = collect.reverify(store, sources_map, tempfile.mkdtemp(dir=self.root),
                                    http_client.Stats(), models.parse_utc(T0),
                                    sleep_ok=False, fixed_now=True)
        return rec, src, rows

    # 25) Phenom None + CXS 200: official promoted to workday_cxs_record; source healthy.
    def test_25_phenom_none_cxs_200_promotes_and_resets_failures(self):
        canon, _ = self._legacy_urls()
        phenom = self._res(None, "", canon, error="Tunnel connection failed: 502 Bad Gateway")
        cxs = self._res(200, self._cxs_body(), "https://centene.wd5.myworkdayjobs.com/wday/cxs/centene/Centene_External/job/Remote-TX/Clinical-Review-Nurse---Concurrent-Review-NICU_1676761")
        rec, src, rows = self._run(phenom, cxs)
        self.assertEqual(len(rows), 1)
        self.assertIn("phenom_fallback_to_workday_cxs", rows[0]["errors"])
        self.assertEqual(rows[0]["official_http"], 200)
        self.assertEqual(rec["status"], "verified", msg=rows[0])
        self.assertEqual(src["consecutive_failures"], 0)
        self.assertIsNone(src["last_error"])
        self.assertEqual(src["last_success_at"], T0)

    # 26) Phenom None + CXS 403 errorCode=S22: promoted, closed, not a source failure.
    def test_26_phenom_none_cxs_403_s22_closes_without_source_failure(self):
        canon, _ = self._legacy_urls()
        phenom = self._res(None, "", canon, error="Tunnel connection failed: 502 Bad Gateway")
        cxs = self._res(403, json.dumps({"errorCode": "S22", "message": "permission denied"}))
        rec, src, rows = self._run(phenom, cxs)
        self.assertEqual(len(rows), 1)
        self.assertIn("phenom_fallback_to_workday_cxs", rows[0]["errors"])
        self.assertEqual(rows[0]["status"], "closed", msg=rows[0])
        self.assertEqual(rec["status"], "closed")
        self.assertEqual(src["consecutive_failures"], 0)
        self.assertIsNone(src["last_error"])
        self.assertEqual(src["last_success_at"], T0)

    # 27) Phenom None + CXS None / 500: no promotion, failures keep incrementing.
    def test_27_phenom_none_cxs_none_or_500_stays_failed(self):
        canon, _ = self._legacy_urls()
        phenom = self._res(None, "", canon, error="Tunnel connection failed: 502 Bad Gateway")
        cxs_none = self._res(None, "", error="getaddrinfo failed")
        _, src1, rows1 = self._run(phenom, cxs_none)
        # marker must be absent when CXS is not conclusive
        self.assertNotIn("phenom_fallback_to_workday_cxs", rows1[0]["errors"] or [])
        self.assertEqual(rows1[0]["official_http"], None)
        self.assertEqual(src1["consecutive_failures"], 3)
        self.assertEqual(src1["last_error"], "official_http_None")

        cxs_500 = self._res(500, "<html>500</html>")
        _, src2, rows2 = self._run(phenom, cxs_500)
        self.assertNotIn("phenom_fallback_to_workday_cxs", rows2[0]["errors"] or [])
        self.assertEqual(rows2[0]["official_http"], None)
        self.assertEqual(src2["consecutive_failures"], 3)

        phenom_500 = self._res(500, "<html>502 Backend</html>", canon)
        _, src3, rows3 = self._run(phenom_500, cxs_500)
        self.assertNotIn("phenom_fallback_to_workday_cxs", rows3[0]["errors"] or [])
        self.assertEqual(rows3[0]["official_http"], 500)
        self.assertEqual(src3["consecutive_failures"], 3)
        self.assertEqual(src3["last_error"], "official_http_500")

    # 28) Plain 403 WAF from CXS must never be treated as deterministic gone.
    def test_28_phenom_none_cxs_403_html_waf_stays_failed(self):
        canon, _ = self._legacy_urls()
        phenom = self._res(None, "", canon, error="Tunnel connection failed: 502 Bad Gateway")
        cxs = self._res(403, "<html>403 Forbidden</html>")
        _, src, rows = self._run(phenom, cxs)
        self.assertNotIn("phenom_fallback_to_workday_cxs", rows[0]["errors"] or [])
        self.assertEqual(rows[0]["official_http"], None)
        self.assertEqual(src["consecutive_failures"], 3)
        self.assertEqual(src["last_error"], "official_http_None")
        self.assertFalse(collect._is_workday_cxs_gone(403, "<html>403 Forbidden</html>"))


if __name__ == "__main__":
    unittest.main()
