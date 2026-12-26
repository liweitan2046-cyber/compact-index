# -*- coding: utf-8 -*-
"""Sprint 2A offline tests: deterministic auto-annotator, fail-closed gate,
per-host concurrency, list_cache reuse, concentration guard."""
import copy
import json
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from tools.jobs import auto_annotate, collect, http_client, models, sources, verify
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
        self.assertGreater(len(res.get("ann", {}).get("license_quote") or ""), 700)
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


if __name__ == "__main__":
    unittest.main()
