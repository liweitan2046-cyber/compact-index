# -*- coding: utf-8 -*-
"""M5.1 rule tests: migrated QA-01.1 12 cases + 15 new P0-01/P0-02 counterexamples
+ positive regressions. Pure offline synthetic bundles (no network)."""
import copy
import json
import os
import tempfile
import unittest

from tools.jobs import verify
from tools.jobs.tests import fixtures as fx


def run(b):
    return verify.evaluate_bundle(b)


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def blocked(self, res, statuses=("pending", "closed", "expired", "rejected")):
        self.assertIn(res["status"], statuses, msg=f"expected blocked, got {res['status']} reasons={res['reasons']}")


class PositiveControls(Base):
    def test_P00_positive_centene_verified(self):
        res = run(fx.centene_bundle(os.path.join(self.root, "p00")))
        self.assertEqual(res["status"], "verified", msg=res["reasons"])
        self.assertEqual(res["derived"]["compact_rule"], "accepted")
        self.assertFalse(res["derived"]["compact_preferred"])

    def test_P01_positive_lever_structured_remote_and_required_compact(self):
        b = fx.lever_bundle(os.path.join(self.root, "p01"))
        res = run(b)
        self.assertEqual(res["status"], "verified", msg=res["reasons"])
        self.assertEqual(res["derived"]["compact_rule"], "required")
        self.assertEqual(res["details"]["quotes"]["remote"]["note"], "structured")

    def test_P02_preferred_only_stays_unclear_with_preferred_flag(self):
        b = fx.centene_bundle(os.path.join(self.root, "p02"))
        lic = "Active RN license required. Compact RN license preferred."
        jp = b["rec"]["structured"]["jobpostings"][0]
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Fully remote opportunity working Central Time hours. {lic}</p></body></html>")
        fx.rewrite_official(b, html, os.path.join(self.root, "p02"))
        b["ann"]["license_quote"] = lic
        b["ann"]["rn_quote"] = "Active RN license required."
        b["ann"]["compact_rule"] = "unclear"
        b["ann"]["compact_preferred"] = True
        res = run(b)
        self.assertEqual(res["status"], "verified", msg=res["reasons"])
        self.assertEqual(res["derived"]["compact_rule"], "unclear")
        self.assertTrue(res["derived"]["compact_preferred"])

    def test_P03_ability_to_obtain_is_unclear_not_accepted(self):
        b = fx.centene_bundle(os.path.join(self.root, "p03"))
        lic = "Ability to obtain multistate RN licensure within 90 days."
        jp = b["rec"]["structured"]["jobpostings"][0]
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Fully remote opportunity working Central Time hours. {lic}</p></body></html>")
        fx.rewrite_official(b, html, os.path.join(self.root, "p03"))
        b["ann"]["license_quote"] = lic
        b["ann"]["rn_quote"] = lic
        b["ann"]["compact_rule"] = "unclear"
        b["ann"]["compact_preferred"] = False
        res = run(b)
        self.assertEqual(res["status"], "verified", msg=res["reasons"])
        self.assertEqual(res["derived"]["compact_rule"], "unclear")

    def test_P04_required_with_preferred_flag(self):
        b = fx.centene_bundle(os.path.join(self.root, "p04"))
        lic = "Compact RN license required. Compact preferred."
        jp = b["rec"]["structured"]["jobpostings"][0]
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Fully remote opportunity working Central Time hours. {lic}</p></body></html>")
        fx.rewrite_official(b, html, os.path.join(self.root, "p04"))
        b["ann"]["license_quote"] = lic
        b["ann"]["rn_quote"] = lic
        b["ann"]["compact_rule"] = "required"
        b["ann"]["compact_preferred"] = True
        res = run(b)
        self.assertEqual(res["status"], "verified", msg=res["reasons"])
        self.assertEqual(res["derived"]["compact_rule"], "required")
        self.assertTrue(res["derived"]["compact_preferred"])

    def test_P06_official_structured_work_at_home_location(self):
        d = os.path.join(self.root, "p06")
        b = fx.centene_bundle(d)
        jp = copy.deepcopy(b["rec"]["structured"]["jobpostings"][0])
        jp["jobLocationType"] = None
        jp["jobLocation"] = {"@type": "Place", "address": {"addressLocality": "Work at Home",
                                                           "addressRegion": "Louisiana"}}
        jp["description"] = "<p>Requires an RN Compact License or Texas RN license.</p>"
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Requires an RN Compact License or Texas RN license.</p></body></html>")
        fx.rewrite_official(b, html, d)
        b["ann"]["remote_quote"] = ""
        res = run(b)
        self.assertEqual(res["status"], "verified", msg=res["reasons"])
        self.assertEqual(res["details"]["quotes"]["remote"]["note"], "structured")

    def test_P05_future_employer_deadline_still_verified(self):
        b = fx.centene_bundle(os.path.join(self.root, "p05"))
        b["ann"]["expires_at"] = "2026-12-19T00:00:00Z"
        res = run(b)
        self.assertEqual(res["status"], "verified", msg=res["reasons"])


class MigratedQA01Cases(Base):
    def test_T01_http_200_blank_page(self):
        d = os.path.join(self.root, "t01")
        b = fx.centene_bundle(d)
        fx.rewrite_official(b, "", d)
        b["apply"]["body"] = ""
        fx.rewrite_apply(b, "", d)
        b["fallback"]["body"] = json.dumps({"jobPostingInfo": {}})
        fx.rewrite_fallback(b, {"jobPostingInfo": {}}, d)
        res = run(b)
        self.blocked(res)
        self.assertTrue("posting_not_open" in res["reasons"] or "posting_closed" in res["hard_invalid"]
                        or "official_identity_mismatch" in res["reasons"])

    def test_T02_http_200_closed_job(self):
        d = os.path.join(self.root, "t02")
        b = fx.centene_bundle(d)
        closed = ("<html><head><title>Job has been filled</title></head><body>"
                  "<h1>This job has been filled</h1></body></html>")
        fx.rewrite_official(b, closed, d, final_url="https://jobs.centene.com/us/en/jobs/1676761/closed/")
        res = run(b)
        self.blocked(res)
        self.assertEqual(res["status"], "closed")
        self.assertIn("posting_closed", res["hard_invalid"])

    def test_T03_redirect_to_careers_homepage(self):
        d = os.path.join(self.root, "t03")
        b = fx.lever_bundle(d)
        b["apply"]["final_url"] = "https://jobs.lever.co/includedhealth"
        res = run(b)
        self.blocked(res)
        self.assertFalse(res["checks"]["apply_entry"])

    def test_T04_job_id_mismatch(self):
        d = os.path.join(self.root, "t04")
        b = fx.centene_bundle(d)
        cxs = json.loads(b["fallback"]["body"])
        cxs["jobPostingInfo"]["jobReqId"] = "9999999"
        cxs["jobPostingInfo"]["externalUrl"] = ("https://centene.wd5.myworkdayjobs.com/Centene_External/"
                                                "job/Remote-TX/Other_9999999")
        fx.rewrite_fallback(b, cxs, d)
        html = b["official"]["body"].replace("1676761", "9999999")
        fx.rewrite_official(b, html, d, final_url="https://jobs.centene.com/us/en/jobs/9999999/other/")
        res = run(b)
        self.blocked(res)
        self.assertIn("official_identity_mismatch", res["reasons"])
        self.assertIn("apply_identity_mismatch", res["reasons"])

    def test_T05_can_apply_false(self):
        d = os.path.join(self.root, "t05")
        b = fx.centene_bundle(d)
        cxs = json.loads(b["fallback"]["body"])
        cxs["jobPostingInfo"]["canApply"] = False
        fx.rewrite_fallback(b, cxs, d)
        res = run(b)
        self.blocked(res)
        self.assertFalse(res["checks"]["apply_entry"])
        self.assertFalse(res["checks"]["apply_flow"])

    def test_T06_rate_limited_429_fallback_unconfirmed(self):
        d = os.path.join(self.root, "t06")
        b = fx.centene_bundle(d)
        fx.rewrite_apply(b, "<html><body>Too Many Requests</body></html>", d, status=429)
        fx.rewrite_fallback(b, "<html><body>Too Many Requests</body></html>", d, status=429)
        res = run(b)
        self.blocked(res)
        self.assertEqual(res["details"]["apply"].get("http_status"), 429)
        self.assertIn("rate_limited_fallback_unconfirmed", res["reasons"])

    def test_T07_missing_rn_evidence(self):
        d = os.path.join(self.root, "t07")
        b = fx.centene_bundle(d)
        b["ann"]["rn_quote"] = "This RN sentence is not present in the official page."
        res = run(b)
        self.blocked(res)
        self.assertIn("missing_rn_evidence", res["reasons"])
        self.assertFalse(res["checks"]["rn_evidence"])

    def test_T08_missing_remote_evidence(self):
        d = os.path.join(self.root, "t08")
        b = fx.centene_bundle(d)
        b["ann"]["remote_quote"] = ""
        jp = copy.deepcopy(b["rec"]["structured"]["jobpostings"][0])
        jp["jobLocationType"] = None
        jp["jobLocation"] = {"@type": "Place", "name": "Texas"}
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Requires an RN Compact License or Texas RN license.</p></body></html>")
        fx.rewrite_official(b, html, d)
        res = run(b)
        self.blocked(res)
        self.assertIn("missing_remote_evidence", res["reasons"])
        self.assertFalse(res["checks"]["remote_evidence"])

    def test_T09_license_condition_conflict(self):
        b = fx.centene_bundle(os.path.join(self.root, "t09"))
        b["ann"]["conflict"] = ("Key Details states 'An active Compact Nursing License is required' while "
                                "License/Certification lists LPN licensure.")
        res = run(b)
        self.blocked(res)
        self.assertIn("license_condition_conflict", res["reasons"])

    def test_T10_duplicate_and_multistate_duplicate(self):
        rows = [
            {"employer_id": "centene", "source_job_id": "1680106", "title": "Clinical Review Nurse",
             "location_label": "Remote-LA", "canonical_url": "https://jobs.centene.com/us/en/jobs/1680106/x/",
             "apply_url": "https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-LA/x_1680106/apply"},
            {"employer_id": "centene", "source_job_id": "1680106", "title": "Clinical Review Nurse",
             "location_label": "Remote-AR", "canonical_url": "https://jobs.centene.com/us/en/jobs/1680106/x/",
             "apply_url": "https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-AR/x_1680106/apply"},
            {"employer_id": "centene", "source_job_id": "9999999", "title": "Clinical Review Nurse",
             "location_label": "Remote-LA", "canonical_url": "https://jobs.centene.com/us/en/jobs/9999999/y/",
             "apply_url": "https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-LA/y_9999999/apply"},
        ]
        flags, groups = verify.check_duplicates(rows)
        self.assertIn(0, flags)
        self.assertIn(1, flags)
        self.assertNotIn(2, flags)

    def test_T11_workday_429_preserved_with_cxs_confirmed(self):
        d = os.path.join(self.root, "t11")
        b = fx.centene_bundle(d)
        fx.rewrite_apply(b, "<html><body>Too Many Requests</body></html>", d, status=429)
        res = run(b)
        self.assertEqual(res["status"], "verified", msg=res["reasons"])
        self.assertEqual(res["details"]["apply"].get("http_status"), 429)
        self.assertTrue(res["details"]["apply"].get("original_rate_limited"))
        self.assertTrue(res["details"]["apply"].get("cxs_canApply"))


class NewP001Counterexamples(Base):
    """At least 15 independent counterexamples required by P0-02."""

    def test_N01_remote_description_as_rn_evidence(self):
        d = os.path.join(self.root, "n01")
        b = fx.centene_bundle(d)
        fake_rn = "This is a remote RN role with flexible hours."
        jp = b["rec"]["structured"]["jobpostings"][0]
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Fully remote opportunity working Central Time hours. {fake_rn} "
                f"Requires an RN Compact License or Texas RN license.</p></body></html>")
        fx.rewrite_official(b, html, d)
        b["ann"]["rn_quote"] = fake_rn
        res = run(b)
        self.blocked(res)
        self.assertFalse(res["checks"]["rn_evidence"])
        self.assertIn("rn_evidence_not_qualification", res["reasons"])

    def test_N02_rn_license_description_as_remote_evidence(self):
        d = os.path.join(self.root, "n02")
        b = fx.centene_bundle(d)
        jp = copy.deepcopy(b["rec"]["structured"]["jobpostings"][0])
        jp["jobLocationType"] = None
        jp["jobLocation"] = {"@type": "Place", "name": "Texas"}
        lic = "Requires an RN Compact License or Texas RN license."
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>{lic}</p></body></html>")
        fx.rewrite_official(b, html, d)
        b["ann"]["remote_quote"] = lic
        res = run(b)
        self.blocked(res)
        self.assertFalse(res["checks"]["remote_evidence"])
        self.assertIn("missing_remote_evidence", res["reasons"])

    def test_N03_accepted_mislabeled_required(self):
        b = fx.centene_bundle(os.path.join(self.root, "n03"))
        b["ann"]["compact_rule"] = "required"
        res = run(b)
        self.blocked(res)
        self.assertIn("compact_classification_mismatch", res["reasons"])
        self.assertEqual(res["derived"]["compact_rule"], "accepted")

    def test_N04_expired_employer_deadline(self):
        b = fx.centene_bundle(os.path.join(self.root, "n04"))
        b["ann"]["expires_at"] = "2026-12-17"
        res = run(b)
        self.assertEqual(res["status"], "expired")
        self.assertIn("posting_expired", res["hard_invalid"])
        self.assertTrue(res["details"]["timing"]["deadline_expired"])

    def test_N05_preferred_mislabeled_required(self):
        b = fx.centene_bundle(os.path.join(self.root, "n05"))
        lic = "Compact RN license preferred."
        jp = b["rec"]["structured"]["jobpostings"][0]
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Fully remote opportunity working Central Time hours. {lic}</p></body></html>")
        fx.rewrite_official(b, html, os.path.join(self.root, "n05"))
        b["ann"]["license_quote"] = lic
        b["ann"]["rn_quote"] = lic
        b["ann"]["compact_rule"] = "required"
        b["ann"]["compact_preferred"] = True
        res = run(b)
        self.blocked(res)
        self.assertEqual(res["derived"]["compact_rule"], "unclear")
        self.assertTrue(res["derived"]["compact_preferred"])
        self.assertIn("compact_classification_mismatch", res["reasons"])

    def test_N06_preferred_mislabeled_accepted(self):
        b = fx.centene_bundle(os.path.join(self.root, "n06"))
        lic = "Compact RN license preferred."
        jp = b["rec"]["structured"]["jobpostings"][0]
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Fully remote opportunity working Central Time hours. {lic}</p></body></html>")
        fx.rewrite_official(b, html, os.path.join(self.root, "n06"))
        b["ann"]["license_quote"] = lic
        b["ann"]["rn_quote"] = lic
        b["ann"]["compact_rule"] = "accepted"
        b["ann"]["compact_preferred"] = True
        res = run(b)
        self.blocked(res)
        self.assertEqual(res["derived"]["compact_rule"], "unclear")
        self.assertIn("compact_classification_mismatch", res["reasons"])

    def test_N07_compact_state_residence_misread_as_multistate_license(self):
        b = fx.centene_bundle(os.path.join(self.root, "n07"))
        lic = "Must reside in a compact state. Active RN license required."
        jp = b["rec"]["structured"]["jobpostings"][0]
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Fully remote opportunity working Central Time hours. {lic}</p></body></html>")
        fx.rewrite_official(b, html, os.path.join(self.root, "n07"))
        b["ann"]["license_quote"] = lic
        b["ann"]["rn_quote"] = "Active RN license required."
        b["ann"]["compact_rule"] = "required"
        res = run(b)
        self.blocked(res)
        self.assertEqual(res["derived"]["compact_rule"], "unclear")
        self.assertIn("residence_in_compact_state_ignored", res["derived"]["compact_conflict"] or
                      res["details"]["quotes"]["compact"]["notes"])

    def test_N08_ability_to_obtain_misread_as_accepted(self):
        b = fx.centene_bundle(os.path.join(self.root, "n08"))
        lic = "Ability to obtain multistate RN licensure within 90 days."
        jp = b["rec"]["structured"]["jobpostings"][0]
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Fully remote opportunity working Central Time hours. {lic}</p></body></html>")
        fx.rewrite_official(b, html, os.path.join(self.root, "n08"))
        b["ann"]["license_quote"] = lic
        b["ann"]["rn_quote"] = lic
        b["ann"]["compact_rule"] = "accepted"
        res = run(b)
        self.blocked(res)
        self.assertEqual(res["derived"]["compact_rule"], "unclear")
        self.assertIn("ability_to_obtain_ignored", res["details"]["quotes"]["compact"]["notes"])

    def test_N09_hybrid_mislabeled_fully_remote(self):
        b = fx.centene_bundle(os.path.join(self.root, "n09"))
        rem = "Hybrid role: 2 days a week in office in Dallas."
        jp = copy.deepcopy(b["rec"]["structured"]["jobpostings"][0])
        jp["jobLocationType"] = None
        jp["jobLocation"] = {"@type": "Place", "name": "Dallas, TX"}
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>{rem} Requires an RN Compact License or Texas RN license.</p></body></html>")
        fx.rewrite_official(b, html, os.path.join(self.root, "n09"))
        b["ann"]["remote_quote"] = rem
        res = run(b)
        self.blocked(res)
        self.assertFalse(res["checks"]["remote_evidence"])
        self.assertIn("remote_not_fully_remote", res["reasons"])

    def test_N09b_location_says_remote_but_official_text_requires_onsite(self):
        d = os.path.join(self.root, "n09b")
        b = fx.centene_bundle(d)
        jp = copy.deepcopy(b["rec"]["structured"]["jobpostings"][0])
        jp["jobLocationType"] = None
        jp["jobLocation"] = {"@type": "Place", "address": {"addressLocality": "Remote"}}
        jp["description"] = ("<p>Requires an RN Compact License or Texas RN license. "
                             "This is a hybrid role: 2 days a week in office required.</p>")
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Requires an RN Compact License or Texas RN license. "
                f"This is a hybrid role: 2 days a week in office required.</p></body></html>")
        fx.rewrite_official(b, html, d)
        b["ann"]["remote_quote"] = ""
        res = run(b)
        self.blocked(res)
        self.assertFalse(res["checks"]["remote_evidence"])
        self.assertIn("remote_not_fully_remote", res["reasons"])

    def test_P07_generic_benefits_boilerplate_is_not_hybrid(self):
        d = os.path.join(self.root, "p07")
        b = fx.centene_bundle(d)
        jp = copy.deepcopy(b["rec"]["structured"]["jobpostings"][0])
        jp["jobLocationType"] = "TELECOMMUTE"
        jp["jobLocation"] = {"@type": "Place", "name": "Remote-LA"}
        boiler = ("Centene offers a flexible approach to work with remote, hybrid, field or office work schedules.")
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Requires an RN Compact License or Texas RN license. {boiler}</p></body></html>")
        fx.rewrite_official(b, html, d)
        b["ann"]["remote_quote"] = ""
        res = run(b)
        self.assertEqual(res["status"], "verified", msg=res["reasons"])
        self.assertEqual(res["details"]["quotes"]["remote"]["note"], "structured")

    def test_N10_stale_official_text_after_update(self):
        d = os.path.join(self.root, "n10")
        b = fx.centene_bundle(d)
        # official text was updated: the old license sentence is gone
        jp = copy.deepcopy(b["rec"]["structured"]["jobpostings"][0])
        new_lic = "Active RN license in Texas is required."
        jp["description"] = f"<p>Fully remote opportunity working Central Time hours. {new_lic}</p>"
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<script type=\"application/ld+json\">{json.dumps(jp)}</script>"
                f"<p>Fully remote opportunity working Central Time hours. {new_lic}</p></body></html>")
        fx.rewrite_official(b, html, d)
        b["official"]["fetched_at"] = "2026-12-15T00:00:00Z"
        b["last_verified_at"] = "2026-12-15T00:00:00Z"
        res = run(b)
        self.blocked(res)
        self.assertIn("official_evidence_older_than_ttl", res["reasons"])
        self.assertIn("missing_rn_evidence", res["reasons"])

    def test_N11_same_job_multi_state_duplicate(self):
        rows = [
            {"employer_id": "centene", "source_job_id": "1680106", "title": "Clinical Review Nurse",
             "canonical_url": "https://jobs.centene.com/us/en/jobs/1680106/x/",
             "apply_url": "https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-LA/x_1680106/apply"},
            {"employer_id": "centene", "source_job_id": "1680106-AR", "title": "Clinical Review Nurse",
             "canonical_url": "https://jobs.centene.com/us/en/jobs/1680106-AR/x/",
             "apply_url": "https://centene.wd5.myworkdayjobs.com/Centene_External/job/Remote-AR/x_1680106/apply"},
        ]
        flags, groups = verify.check_duplicates(rows)
        self.assertIn(0, flags)
        self.assertIn(1, flags)

    def test_N12_missing_actual_quote_text_but_bundle_passes_shape(self):
        d = os.path.join(self.root, "n12")
        b = fx.centene_bundle(d)
        html = (f"<html><head><title>{b['rec']['title']}</title></head><body>"
                f"<p>Job overview only, no license or remote details published yet.</p></body></html>")
        fx.rewrite_official(b, html, d)
        res = run(b)
        self.blocked(res)
        self.assertIn("missing_rn_evidence", res["reasons"])

    def test_N12b_missing_evidence_file(self):
        d = os.path.join(self.root, "n12b")
        b = fx.centene_bundle(d)
        os.remove(os.path.join(d, "ev/official.html"))
        res = run(b)
        self.blocked(res)
        self.assertFalse(res["checks"]["evidence_exists"])
        self.assertIn("evidence_file_missing", res["reasons"])

    def test_N13_official_closed_but_historical_can_apply_true(self):
        d = os.path.join(self.root, "n13")
        b = fx.centene_bundle(d)
        closed = ("<html><head><title>Clinical Review Nurse - Concurrent Review NICU</title></head>"
                  "<body><h1>This job is no longer accepting applications</h1></body></html>")
        fx.rewrite_official(b, closed, d)
        cxs = json.loads(b["fallback"]["body"])
        self.assertTrue(cxs["jobPostingInfo"]["canApply"])
        res = run(b)
        self.blocked(res)
        self.assertEqual(res["status"], "closed")
        self.assertIn("posting_closed", res["hard_invalid"])

    def test_N14_job_page_200_but_apply_entry_broken(self):
        d = os.path.join(self.root, "n14")
        b = fx.centene_bundle(d)
        cxs = json.loads(b["fallback"]["body"])
        cxs["jobPostingInfo"]["canApply"] = False
        fx.rewrite_fallback(b, cxs, d)
        fx.rewrite_apply(b, "<html><head><title>Sign in</title></head><body>Please sign in to continue</body></html>",
                         d, status=200)
        res = run(b)
        self.blocked(res)
        self.assertEqual(res["details"]["official"]["http_status"], 200)
        self.assertFalse(res["checks"]["apply_entry"])
        self.assertFalse(res["checks"]["apply_flow"])

    def test_N14b_apply_entry_404_closes_posting(self):
        d = os.path.join(self.root, "n14b")
        b = fx.centene_bundle(d)
        fx.rewrite_apply(b, "<html><body>Not found</body></html>", d, status=404)
        res = run(b)
        self.assertEqual(res["status"], "closed")
        self.assertIn("apply_entry_gone", res["hard_invalid"])

    def test_N15_future_verification_time_rejected(self):
        d = os.path.join(self.root, "n15")
        b = fx.centene_bundle(d)
        b["official"]["fetched_at"] = "2026-12-18T04:00:00Z"
        b["apply"]["fetched_at"] = "2026-12-18T04:00:00Z"
        b["fallback"]["fetched_at"] = "2026-12-18T04:00:00Z"
        b["last_verified_at"] = "2026-12-18T04:00:00Z"
        res = run(b)
        self.blocked(res)
        self.assertIn("official_fetched_at_in_future", res["reasons"])
        self.assertIn("last_verified_at_in_future", res["reasons"])

    def test_N15b_forged_last_verified_only(self):
        b = fx.centene_bundle(os.path.join(self.root, "n15b"))
        b["last_verified_at"] = "2026-12-18T04:00:00Z"
        res = run(b)
        self.blocked(res)
        self.assertIn("last_verified_at_in_future", res["reasons"])


class UnitSemantics(unittest.TestCase):
    def test_classify_compact_matrix(self):
        cases = [
            ("Requires an RN Compact License or Texas RN license.", "accepted", False),
            ("Active Compact RN license in good standing is required.", "required", False),
            ("Compact RN license preferred.", "unclear", True),
            ("Compact license is not accepted for this role.", "not_accepted", False),
            ("Must reside in a compact state.", "unclear", False),
            ("Ability to obtain multistate RN licensure.", "unclear", False),
            ("Current Compact RN License and compact preferred.", "unclear", True),
            ("Compact RN License required. Compact preferred.", "required", True),
            ("License in a compact state preferred.", "unclear", False),
        ]
        for text, rule, pref in cases:
            got = verify.classify_compact(text)
            self.assertEqual((got[0], got[1]), (rule, pref), msg=f"{text!r} -> {got}")

    def test_rn_semantic_matrix(self):
        txt = ("This is a remote RN role with flexible hours. "
               "Current, unrestricted independent licensure as a Registered Nurse in Arizona or compact licensure.")
        self.assertFalse(verify.rn_semantic_ok("This is a remote RN role with flexible hours.", txt)[0])
        self.assertTrue(verify.rn_semantic_ok(
            "Current, unrestricted independent licensure as a Registered Nurse in Arizona or compact licensure.",
            txt)[0])
        self.assertFalse(verify.rn_semantic_ok("RN preferred.", "RN preferred. Must have RN license.")[0])

    def test_remote_semantic_matrix(self):
        txt = ("If you reside in the state of Arizona, you will have the flexibility to work remotely* "
               "Requires an RN Compact License or Texas RN license. Hybrid role: 2 days a week in office.")
        self.assertTrue(verify.remote_semantic_ok(
            "If you reside in the state of Arizona, you will have the flexibility to work remotely*",
            txt, {}, "uhg")[0])
        self.assertFalse(verify.remote_semantic_ok(
            "Requires an RN Compact License or Texas RN license.", txt, {}, "uhg")[0])
        self.assertFalse(verify.remote_semantic_ok(
            "Hybrid role: 2 days a week in office.", txt, {}, "uhg")[0])


if __name__ == "__main__":
    unittest.main()
