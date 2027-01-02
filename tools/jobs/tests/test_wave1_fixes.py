# -*- coding: utf-8 -*-
"""Wave 1 regression tests (issues #02, #03, #04, #06, #10, #11).

Covers:
  - employer-stated posted_at / expires_at extraction (Workday startDate /
    endDate, Greenhouse publishedAt/updated_at, Ashby, Lever ms timestamp,
    JSON-LD validThrough) and no synthetic backfill;
  - conditional / occasional / on-call weekend requirements;
  - fake-remote hard guards (telephonic/in-person member contact, home visits,
    in-person training, commuting distance) on build_annotations and on the
    reverify path (verify.evaluate_bundle + collect.reverify);
  - block/clause-level experience extraction (license list before years);
  - dual-unit salary ranges ($38.50/hr - $45.00/hr);
  - expires_at as a public field.
"""
import copy
import datetime
import json
import os
import tempfile
import unittest
from unittest import mock

from tools.jobs import auto_annotate, collect, config, http_client, models, publish, verify
from tools.jobs.tests import fixtures, helpers


T0 = helpers.T0


class Wave1DateExtractionTests(unittest.TestCase):
    def test_workday_structured_from_official_keeps_end_date(self):
        cxs = {"jobPostingInfo": {
            "jobReqId": "R1", "title": "Remote RN", "startDate": "2026-12-18",
            "endDate": "2027-01-08", "jobDescription": "<p>Fully remote RN role.</p>",
        }}
        off = {"kind": "workday_cxs_record", "body": json.dumps(cxs), "http_status": 200}
        st = verify.structured_from_official(off, "cvs")
        self.assertEqual(st["workday"]["startDate"], "2026-12-18")
        self.assertEqual(st["workday"]["endDate"], "2027-01-08")
        dates = verify.employer_structured_dates(st)
        self.assertEqual(dates["posted_at"], "2026-12-18")
        self.assertEqual(dates["expires_at"], "2027-01-08")
        self.assertEqual(dates["posted_source"], "workday")

    def test_greenhouse_prefers_published_at_then_updated_at(self):
        st = {"greenhouse": {"first_published": "2026-12-01T10:00:00Z",
                             "updated_at": "2026-12-05T10:00:00Z"}}
        dates = verify.employer_structured_dates(st)
        self.assertEqual(dates["posted_at"], "2026-12-01")
        self.assertEqual(dates["posted_source"], "greenhouse_published")
        # updated_at only when rec.posted_at is missing; an existing real
        # posted_at is preserved over a later updated_at.
        st_upd = {"greenhouse": {"first_published": None, "publishedAt": None,
                                 "updated_at": "2026-12-05T10:00:00Z"}}
        rec = {"posted_at": "2026-11-20", "review_reason": "human"}
        d = verify.employer_dates(st_upd, rec, models.parse_utc(T0))
        self.assertEqual(d["posted_at"], "2026-11-20")
        rec_missing = {"posted_at": "", "review_reason": "human"}
        d2 = verify.employer_dates(st_upd, rec_missing, models.parse_utc(T0))
        self.assertEqual(d2["posted_at"], "2026-12-05")

    def test_ashby_lever_jsonld_and_merge_expiry(self):
        ash = {"ashby": {"publishedAt": "2026-12-04T23:30:00Z"}}
        self.assertEqual(verify.employer_structured_dates(ash)["posted_at"], "2026-12-04")
        # 1767225600000 ms = 2026-01-01T00:00:00Z
        lev = {"lever": {"createdAt": "1767225600000"}}
        self.assertEqual(verify.employer_structured_dates(lev)["posted_at"], "2026-01-01")
        jp = {"jobpostings": [{"validThrough": "2027-02-01T00:00:00Z"}]}
        self.assertEqual(verify.employer_structured_dates(jp)["expires_at"], "2027-02-01")
        # Never overwrite an earlier employer deadline; invalid dates drop.
        self.assertEqual(verify.merge_expiry_date("2027-01-15", "2027-02-01"), "2027-01-15")
        self.assertEqual(verify.merge_expiry_date("", "2027-02-01"), "2027-02-01")
        self.assertEqual(verify.merge_expiry_date("2027-01-15", ""), "2027-01-15")
        self.assertEqual(verify.date_from_value("2026-02-30"), "")
        self.assertEqual(verify.date_from_value("unknown"), "")
        self.assertEqual(verify.date_from_value("2026-12-08T23:30:00-05:00"), "2026-12-09")

    def test_forged_posted_at_is_never_backfilled(self):
        rec = {"posted_at": "2026-12-18", "last_verified_at": "2026-12-18T01:00:00Z",
               "expires_at": "", "review_reason": "deterministic_auto_annotation_v1"}
        d = verify.employer_dates({}, rec, models.parse_utc("2026-12-27T00:00:00Z"))
        self.assertEqual(d["posted_at"], "")
        # Future or non-real dates are ignored.
        rec_future = {"posted_at": "2027-01-01", "review_reason": "human"}
        d2 = verify.employer_dates({}, rec_future, models.parse_utc("2026-12-27T00:00:00Z"))
        self.assertEqual(d2["posted_at"], "")

    def test_build_annotations_uses_employer_dates_never_today(self):
        text = ("Fully remote position. Active RN license required. Compact RN license accepted. "
                "2 years of nursing experience required. Salary: $80,000 per year. "
                "Monday-Friday, no weekends. No travel required for this position.")
        off = {"kind": "official_page", "body": "<html><body><p>" + text + "</p></body></html>",
               "http_status": 200}
        rec = {"source_site_key": "centene", "employer_id": "centene",
               "title": "Remote RN", "location_label": "Remote"}
        res = auto_annotate.build_annotations(
            rec, {}, {"official": off, "current_text": text,
                      "structured": {"workday": {"startDate": "2026-12-16",
                                                 "endDate": "2027-01-08"}}},
            "2026-12-27T10:00:00Z")
        self.assertEqual(res["reason"], "")
        ann = res["ann"]
        self.assertEqual(ann["posted_at"], "2026-12-16")
        self.assertEqual(ann["expires_at"], "2027-01-08")
        self.assertEqual(ann["weekend_rule"], "explicitly_free")
        self.assertEqual(ann["travel"], "not required")
        self.assertEqual(ann["salary_text"], "Salary: $80,000 per year")

        res_no_date = auto_annotate.build_annotations(
            rec, {}, {"official": off, "current_text": text, "structured": {}},
            "2026-12-27T10:00:00Z")
        self.assertEqual(res_no_date["reason"], "")
        self.assertEqual(res_no_date["ann"]["posted_at"], "")
        self.assertEqual(res_no_date["ann"]["expires_at"], "")


class Wave1WeekendRuleTests(unittest.TestCase):
    def test_real_cvs_r1127193_schedule_requires_weekends(self):
        text = ("Working Hours: Monday-Friday 9:30am \u2013 6:00pm EST with some weekends "
                "depending on business needs.")
        self.assertEqual(auto_annotate.weekend_rule(text), "required")

    def test_conditional_weekend_variants_require_weekends(self):
        variants = [
            "Monday-Friday with some weekends.",
            "Monday-Friday with occasional weekends.",
            "Monday-Friday with periodic weekend coverage.",
            "Monday-Friday, infrequent weekends.",
            "Weekends depending on business needs.",
            "Weekends based on business needs.",
            "Weekends as business needs require.",
            "Weekends as required.",
            "Weekends when needed.",
            "May require weekends.",
            "May include some weekends.",
            "May work occasional weekends.",
            "Possible weekend availability needed.",
            "On-call weekends required.",
            "Weekend on-call rotation.",
            "Monday-Friday, occasional weekend on-call.",
        ]
        for text in variants:
            with self.subTest(text=text):
                self.assertEqual(auto_annotate.weekend_rule(text), "required")

    def test_true_monday_friday_no_weekends_stays_explicitly_free(self):
        for text in ("Monday-Friday, no weekends.",
                     "Monday-Friday, no weekends or holidays.",
                     "No weekends required.",
                     "Weekends off.",
                     "Not required to work weekends."):
            with self.subTest(text=text):
                self.assertEqual(auto_annotate.weekend_rule(text), "explicitly_free")

    def test_support_hotline_and_accommodation_hours_are_not_schedule(self):
        # Wave 1.1: UHG recruitment help-line hours must not mark the role weekend-free.
        non_schedule = [
            "Recruitment Services hours of operation are 7 a.m. to 7 p.m. CT, "
            "Monday through Friday.",
            "If you believe you have received a suspicious communication, please call "
            "1-800-561-0861 between 7 a.m. and 7 p.m. CT, Monday \u2013 Friday, for assistance.",
            "If you need a reasonable accommodation to complete the application process, "
            "please call 1-866-566-8715 Monday through Friday, 8 a.m. to 5 p.m. CT.",
            "For assistance, contact HR toll-free Monday-Friday 8am-5pm.",
        ]
        for text in non_schedule:
            with self.subTest(text=text):
                self.assertEqual(auto_annotate.weekend_rule(text), "unclear")
        # Real job schedule wording is still explicitly_free.
        for text in ("Work schedule is Monday through Friday, 8am-5pm.",
                     "The schedule is Monday through Friday, 8-5 pm eastern or central."):
            with self.subTest(text=text):
                self.assertEqual(auto_annotate.weekend_rule(text), "explicitly_free")


class Wave1FakeRemoteGuardTests(unittest.TestCase):
    def _conflict(self, text):
        off = {"kind": "official_page", "body": "<html><body><p>" + text + "</p></body></html>"}
        return auto_annotate.full_text_conflict(
            {"title": "Remote RN", "location_label": "Remote"},
            {"official": off, "current_text": text, "structured": {}})["reason"]

    def test_field_driving_and_in_person_phrases_are_rejected(self):
        cases = {
            "Interacts with members/clients telephonically or in person to assess needs.":
                "field_driving_travel_required",
            "Will meet with members/clients in their homes, worksites, or physician\u2019s office.":
                "field_driving_travel_required",
            "Conducts in-person visits with enrollees.":
                "field_driving_travel_required",
            "Required in-person training sessions are provided.":
                "remote_hybrid_or_onsite_conflict",
            "Must reside within commuting distance of the posting location.":
                "remote_hybrid_or_onsite_conflict",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self._conflict(text), expected)

    def test_negated_in_person_phrases_are_not_conflicts(self):
        # Wave 1.1: explicit negation of in-person visits/training is allowed.
        for text in ("No in-person visits required; 100% telephonic.",
                     "No in-person training required.",
                     "Without any in-person visits.",
                     "No any in-person meetings.",
                     "This role does not require in-person visits.",
                     "In-person visits are not required.",
                     "Employees are not required to attend in-person training sessions."):
            with self.subTest(text=text):
                self.assertEqual(self._conflict(text), "")

    def test_positive_in_person_still_blocked_even_beside_negation(self):
        cases = {
            "No in-person visits required for some tasks. The nurse interacts with members "
            "telephonically or in person to assess needs.": "field_driving_travel_required",
            "No in-person visits required. Required in-person training sessions are provided.":
                "remote_hybrid_or_onsite_conflict",
            "No in-person training required. Conducts in-person visits with enrollees.":
                "field_driving_travel_required",
            "In-person visits required.":
                "field_driving_travel_required",
            "Occasional in-person visits to patient homes.":
                "field_driving_travel_required",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self._conflict(text), expected)

    def test_evaluate_bundle_rejects_verified_record_with_conflict_text(self):
        root = tempfile.mkdtemp()
        b = fixtures.centene_bundle(root)
        html = b["official"]["body"].replace(
            "</body>",
            "<p>Interacts with members/clients telephonically or in person. "
            "Will meet with members in their homes.</p></body>")
        fixtures.rewrite_official(b, html, root)
        ev = verify.evaluate_bundle(b)
        self.assertEqual(ev["status"], "rejected")
        self.assertIn("field_driving_travel_required", ev["reasons"])
        self.assertEqual(ev["details"]["conflict_guard"]["reject"],
                         "field_driving_travel_required")

    def test_evaluate_bundle_rejects_hybrid_onsite_conflict(self):
        root = tempfile.mkdtemp()
        b = fixtures.centene_bundle(root)
        html = b["official"]["body"].replace(
            "</body>",
            "<p>Required in-person training sessions; must reside within commuting "
            "distance of posting location.</p></body>")
        fixtures.rewrite_official(b, html, root)
        ev = verify.evaluate_bundle(b)
        self.assertEqual(ev["status"], "rejected")
        self.assertIn("remote_hybrid_or_onsite_conflict", ev["reasons"])


class Wave1ExperienceAndSalaryTests(unittest.TestCase):
    def test_cvs_r1113812_style_long_clause_clips_around_years(self):
        text = ("Candidate must have active and unrestricted Compact Registered Nurse (RN) "
                "Licensure in Alabama, Arkansas, Maryland, Mississippi, North Carolina, "
                "South Carolina, Tennessee, Virginia, Georgia, or Florida "
                "2+ years of case management, discharge planning and/or home health care "
                "coordination experience")
        req, pref = auto_annotate.extract_experience(text, [{"text": text, "section": "required"}])
        self.assertIn("2+ years", req)
        self.assertLessEqual(len(req), 180)
        self.assertNotIn("Alabama, Arkansas", req)
        self.assertNotIn("Licensure in Alabama", req)
        self.assertEqual(pref, "")
        # Also works without explicit clauses (long block with no sentence break).
        req2, _ = auto_annotate.extract_experience(text)
        self.assertIn("2+ years", req2)
        self.assertLessEqual(len(req2), 180)

    def test_experience_extraction_handles_real_bullet_text(self):
        text = ("Required Qualifications Active, unrestricted RN license in your state of "
                "residence. 3+ years clinical nursing experience. Experience demonstrating "
                "knowledge of ICD-9/10, CPT coding and HCPC.")
        req, _ = auto_annotate.extract_experience(text)
        self.assertIn("3+ years", req)
        self.assertLessEqual(len(req), 180)

    def test_dual_unit_salary_range_not_truncated(self):
        cases = [
            ("Pay Range: $38.50/hr - $45.00/hr Join our company which offers great benefits.",
             "Pay Range: $38.50/hr - $45.00/hr"),
            ("The pay range for this role is $38.50 per hour to $45.00 per hour. Benefits include medical.",
             "The pay range for this role is $38.50 per hour to $45.00 per hour"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                got = auto_annotate.extract_salary(text)
                self.assertEqual(got, expected)
                self.assertIn("$38.50", got)
                self.assertIn("$45.00", got)
                self.assertNotIn("Join our company", got)
                self.assertNotIn("Benefits", got)

    def test_extract_timezone_handles_shift_abbreviations(self):
        cases = [
            ("Position Summary Available shift: 11:30am-8:00pm EST.", "Eastern Time"),
            ("Schedule is Monday through Friday, 8:00 AM to 5:00 PM EST.", "Eastern Time"),
            ("Working hours 9:00 AM - 5:30 PM CST.", "Central Time"),
            ("Shift 8:30am-5:00pm PT Monday-Friday.", "Pacific Time"),
            ("Must live in Connecticut (CT) to apply.", ""),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(auto_annotate.extract_timezone(text), expected)


class Wave1PublishAndReverifyTests(unittest.TestCase):
    def test_public_job_and_config_include_expires_at(self):
        cfg = config.load_config()
        self.assertIn("expires_at", cfg["public_fields"])
        rec = helpers.make_record(expires_at="2027-01-08")
        pj = publish.public_job(rec)
        self.assertEqual(pj["expires_at"], "2027-01-08")
        rec_no = helpers.make_record(expires_at="")
        self.assertEqual(publish.public_job(rec_no)["expires_at"], "")

    def test_reverify_syncs_fresh_workday_dates_and_clears_forged(self):
        root = tempfile.mkdtemp()
        b = fixtures.centene_bundle(root)
        ann = copy.deepcopy(b["ann"])
        ann["posted_at"] = T0[:10]
        ann["expires_at"] = ""
        ann["review_reason"] = "deterministic_auto_annotation_v1"
        rec = helpers.make_record(annotations=ann,
                                  review_reason="deterministic_auto_annotation_v1",
                                  posted_at=T0[:10], expires_at="")
        store = helpers.make_store(rec)
        paths = [p if os.path.isabs(p) else os.path.join(root, p) for p in b["evidence_files"]]
        evd = {"official": b["official"], "apply": b["apply"], "fallback": b["fallback"],
               "probes": {}, "paths": paths, "current_text": b["rec"]["current_text"],
               "structured": {"workday": {"startDate": "2026-12-16",
                                          "endDate": "2027-01-08"}}, "errors": []}
        with mock.patch.object(collect, "fetch_job_evidence", return_value=evd):
            rows = collect.reverify(store, {"centene": {"employer_id": "centene", "status": "active"}},
                                    tempfile.mkdtemp(dir=root), http_client.Stats(),
                                    models.parse_utc(T0), sleep_ok=False, fixed_now=True)
        self.assertEqual(rows[0]["status"], "verified", msg=rows[0])
        r = store["records"]["centene:1676761"]
        self.assertEqual(r["posted_at"], "2026-12-16")
        self.assertEqual(r["expires_at"], "2027-01-08")
        self.assertEqual(r["valid_until"], models.iso(
            models.parse_utc(T0) + datetime.timedelta(hours=48)))

        # No fresh structured dates -> forged posted_at is cleared, never kept.
        store2 = helpers.make_store(copy.deepcopy(rec))
        store2["records"]["centene:1676761"]["posted_at"] = T0[:10]
        store2["records"]["centene:1676761"]["annotations"]["posted_at"] = T0[:10]
        evd2 = dict(evd)
        evd2["structured"] = {}
        with mock.patch.object(collect, "fetch_job_evidence", return_value=evd2):
            rows2 = collect.reverify(store2, {"centene": {"employer_id": "centene", "status": "active"}},
                                     tempfile.mkdtemp(dir=root), http_client.Stats(),
                                     models.parse_utc(T0), sleep_ok=False, fixed_now=True)
        self.assertEqual(rows2[0]["status"], "verified", msg=rows2[0])
        r2 = store2["records"]["centene:1676761"]
        self.assertEqual(r2["posted_at"], "")
        self.assertEqual(r2["expires_at"], "")

    def test_reverify_downgrades_existing_verified_with_conflict(self):
        root = tempfile.mkdtemp()
        b = fixtures.centene_bundle(root)
        off = copy.deepcopy(b["official"])
        off["body"] = off["body"].replace(
            "</body>",
            "<p>Required in-person training sessions; must reside within commuting "
            "distance of posting location.</p></body>")
        ann = copy.deepcopy(b["ann"])
        ann["posted_at"] = "2026-12-08"
        ann["expires_at"] = ""
        rec = helpers.make_record(annotations=ann, posted_at="2026-12-08", expires_at="")
        store = helpers.make_store(rec)
        paths = [p if os.path.isabs(p) else os.path.join(root, p) for p in b["evidence_files"]]
        evd = {"official": off, "apply": b["apply"], "fallback": b["fallback"], "probes": {},
               "paths": paths, "current_text": b["rec"]["current_text"],
               "structured": {"workday": {"startDate": "2026-12-16"}}, "errors": []}
        with mock.patch.object(collect, "fetch_job_evidence", return_value=evd):
            rows = collect.reverify(store, {"centene": {"employer_id": "centene", "status": "active"}},
                                    tempfile.mkdtemp(dir=root), http_client.Stats(),
                                    models.parse_utc(T0), sleep_ok=False, fixed_now=True)
        self.assertEqual(rows[0]["status"], "rejected", msg=rows[0])
        self.assertIn("remote_hybrid_or_onsite_conflict", rows[0]["reasons"])
        r = store["records"]["centene:1676761"]
        self.assertEqual(r["status"], "rejected")
        self.assertIn("remote_hybrid_or_onsite_conflict", r["verification_errors"])
        self.assertEqual(r["posted_at"], "2026-12-16")


class Wave1ExtractionRobustnessTests(unittest.TestCase):
    """Clause extraction guards regression-found while cleaning the stored data."""

    @staticmethod
    def _evd(body_html):
        body = "<html><body>" + body_html + "</body></html>"
        return {"official": {"kind": "official_page", "body": body, "http_status": 200},
                "current_text": verify.html_to_text(body), "structured": {}}

    def test_split_label_and_short_value_lines_are_merged(self):
        evd = self._evd(
            "<p><b>Pay Range Minimum:</b></p><p>$72,700.00</p>"
            "<p><b>Pay Range Maximum:</b></p><p>$118,900.00</p>"
            "<p><b>TRAVEL REQUIREMENT</b></p><p>0% - 25%</p>")
        clauses = auto_annotate.split_clauses(evd, {"source_site_key": "highmark"})
        main = " ".join(auto_annotate._clause_texts(clauses))
        self.assertIn("Pay Range Minimum: $72,700.00", main)
        self.assertIn("Pay Range Maximum: $118,900.00", main)
        self.assertIn("TRAVEL REQUIREMENT 0% - 25%", main)
        self.assertEqual(auto_annotate.extract_salary(main), "$72,700.00 - $118,900.00")
        self.assertEqual(auto_annotate.extract_travel(main), "required")

    def test_minimum_prose_not_stripped_and_standalone_heading_kept(self):
        evd = self._evd(
            "<p><b>Minimum</b></p><p>of 3 years of clinical experience</p>"
            "<p><b>Preferred</b></p><p>Bachelor's degree in Nursing</p>"
            "<p><b>Required</b></p><p>Current State of PA RN licensure OR Current multi-state "
            "licensure through the enhanced Nurse Licensure Compact (eNLC) is required.</p>")
        clauses = auto_annotate.split_clauses(evd, {"source_site_key": "highmark"})
        texts = [c["text"] for c in clauses]
        exp = [t for t in texts if "of 3 years" in t][0]
        self.assertTrue(exp.startswith("Minimum of 3 years"), msg=exp)
        lic = [c for c in clauses if "Current State of PA RN licensure" in c["text"]][0]
        self.assertEqual(lic["section"], "required", msg=lic)
        self.assertTrue(lic["text"].startswith("Current State of PA RN licensure"), msg=lic)
        req, _ = auto_annotate.extract_experience(" ".join(texts), clauses)
        self.assertIn("Minimum of 3 years of clinical experience", req)

    def test_embedded_json_and_site_chrome_do_not_fake_conflicts(self):
        html = ("<header><div class='menu'>Ireland &amp; UK / India / Philippines</div></header>"
                "<script>window.s = {\"remote\":\"Remote/Hybrid\",\"type\":\"Full time\"};</script>"
                "<p>This is a 100% remote role. Active RN license required. "
                "Bachelor's degree in Nursing, Business, or related field. "
                "This is a 100% remote role, and requires robust internet speeds (above 50 "
                "megabytes/second).</p>")
        evd = self._evd(html)
        rec = {"title": "Utilization Management Nurse", "location_label": "Remote-PA",
               "source_site_key": "cvs"}
        self.assertEqual(auto_annotate.full_text_conflict(rec, evd)["reason"], "")
        self.assertFalse(auto_annotate._field_driving_hit(
            "This is a 100% remote role, and requires robust internet speeds (above 50 "
            "megabytes/second), related field preferred."))
        self.assertTrue(auto_annotate._field_driving_hit("Up to 50% travel required."))

    def test_number_word_experience_and_residency_years_guard(self):
        req, _ = auto_annotate.extract_experience(
            "Active unrestricted RN compact licensure required along with two (2) years of "
            "recent clinical practice experience.")
        self.assertIn("two (2) years", req)
        req2, pref2 = auto_annotate.extract_experience(
            "Minimum two years of clinical experience plus at least two years in one of the "
            "following. Three years of clinical nursing experience in Inpatient/Outpatient "
            "settings preferred. CMS Residency Rule : Must have lived in the United States "
            "for at least 3 out of the last 5 years to pass the required background check.")
        self.assertEqual(req2, "Minimum two years of clinical experience plus at least two "
                               "years in one of the following.")
        self.assertIn("Three years", pref2)
        self.assertNotIn("Residency", req2)
        # Non-requirement tenure copy is not an experience requirement.
        req3, _ = auto_annotate.extract_experience(
            "We've been successfully operating in 16 states for almost six years and we're "
            "excited to continue our growth.")
        self.assertEqual(req3, "")

    def test_training_only_monday_friday_is_not_explicitly_free(self):
        training_only = ("The schedule is full time, available first, second, and third shift. "
                         "Note: the training schedule is Monday through Friday 8-5 pm and may "
                         "last the first few months before switching to the main schedule "
                         "listed above.")
        self.assertEqual(auto_annotate.weekend_rule(training_only), "unclear")
        self.assertEqual(
            auto_annotate.weekend_rule(
                "Training schedule is Monday-Friday. Regular schedule is Monday-Friday, "
                "no weekends."),
            "explicitly_free")


class Wave1CompactTitleFallbackTests(unittest.TestCase):
    """P2-A: Greenhouse title carrying an explicit Compact license requirement.

    Mirrors Ophelia job 4813741008 (title requires a Compact State RN License
    while body wording alone must remain fail-closed unclear).
    """

    OPHELIA_TITLE = ("Weekend Part-Time Telehealth Triage Registered Nurse "
                     "(New York + Compact State RN License Required) - 20 hours")
    OPHELIA_BODY = ("Active License in Compact State; Active NY License (can't live in NY); "
                    "must reside in a compact state")
    REMOTE_SENT = "This is a fully remote position working from home."
    RN_SENT = "Active unrestricted Registered Nurse (RN) license required."

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def _write(self, name, body):
        p = os.path.join(self.root, name)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(body)
        return p

    def _case(self, title, extra_html, jid="4813741008"):
        slug = "ophelia"
        canon = f"https://job-boards.greenhouse.io/{slug}/jobs/{jid}"
        body_html = (f"<p>{self.REMOTE_SENT} {self.RN_SENT}</p>"
                     f"<ul><li>{extra_html}</li></ul>")
        job = {
            "id": int(jid), "title": title, "location": {"name": "Remote"},
            "content": body_html, "absolute_url": canon, "updated_at": T0,
        }
        body = json.dumps(job)
        off = {"_site": f"greenhouse-{slug}", "kind": "ats_api", "http_status": 200,
               "final_url": f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
               "body": body, "error": None, "fetched_at": T0, "evidence_file": ""}
        apply_html = (f"<html><head><title>{title}</title></head><body>"
                      f"<form><input type='file' name='resume'><input name='email'></form>"
                      f"<p>{jid}</p></body></html>")
        ap = {"kind": "apply_entry", "http_status": 200, "final_url": canon,
              "body": apply_html, "error": None, "fetched_at": T0, "evidence_file": ""}
        p1 = self._write("gh_official.json", body)
        p2 = self._write("gh_apply.html", apply_html)
        off["evidence_file"] = p1
        ap["evidence_file"] = p2
        site = f"greenhouse-{slug}"
        off_clean = {k: v for k, v in off.items() if not k.startswith("_")}
        evd = {
            "official": off_clean,
            "apply": dict(ap), "fallback": {}, "probes": {},
            "paths": [p1, p2],
            "current_text": verify.text_from_official(off_clean, site),
            "structured": verify.structured_from_official(off_clean, site),
            "resolved_apply_url": "", "errors": [],
        }
        src = {"employer_id": slug, "status": "active",
               "fetch": {"mode": "greenhouse", "greenhouse_slug": slug}}
        rec = models.new_record(
            employer_id=slug, employer_name="Ophelia", source_job_id=jid,
            title=title, canonical_url=canon, apply_url=canon,
            role_family="telephone_triage", source_site_key=site,
            now_iso=T0, posted_at="2026-12-20",
            location_label="Remote", raw_location="Remote")
        rec["status"] = "pending"
        rec["pending_reason_codes"] = ["new_discovery_requires_manual_annotation"]
        rec["allowed_hosts"] = {"official": ["boards-api.greenhouse.io", "job-boards.greenhouse.io"],
                                "apply": ["job-boards.greenhouse.io"]}
        rec["evidence_path"] = p1
        return rec, src, evd

    def test_ophelia_4813741008_title_compact_requirement_verified(self):
        rec, src, evd = self._case(self.OPHELIA_TITLE, self.OPHELIA_BODY)
        # Greenhouse text now includes the official job title.
        self.assertIn("compact state rn license required", verify.norm(evd["current_text"]).lower())
        # Body wording alone stays fail-closed unclear.
        body_rule, _p, _c, notes = verify.classify_compact(
            "Active License in Compact State; must reside in a compact state")
        self.assertEqual(body_rule, "unclear")
        self.assertIn("license_in_compact_state_ignored", notes)
        self.assertIn("residence_in_compact_state_ignored", notes)

        built = auto_annotate.build_annotations(rec, src, evd, T0)
        self.assertEqual(built["reason"], "", msg=built)
        ann = built["ann"]
        self.assertIsNotNone(ann)
        self.assertEqual(ann["compact_rule"], "required", msg=ann)
        self.assertEqual(ann["compact_evidence_quote"], self.OPHELIA_TITLE)
        self.assertIn("Compact", ann["specified_licenses"])

        res = auto_annotate.evaluate_and_apply(rec, src, evd, T0)
        self.assertEqual(res["status"], "verified", msg=res)
        checks = res["ev"]["checks"]
        self.assertEqual(len(checks), 12)
        self.assertTrue(all(checks.values()), msg=checks)
        self.assertEqual(res["ev"]["derived"]["compact_rule"], "required")
        self.assertEqual(rec["compact_rule"], "required")

    def test_title_compact_state_nurse_without_license_requirement_stays_unclear(self):
        title = "Telehealth Triage Registered Nurse - Compact State Remote Nurse"
        body = "Must reside in a compact state."
        # Title + body alone stays fail-closed unclear (no compact license wording).
        self.assertEqual((verify.classify_compact(title + " " + body)[0]), "unclear")
        rec, src, evd = self._case(title, body)
        built = auto_annotate.build_annotations(rec, src, evd, T0)
        if built["ann"] is not None:
            self.assertEqual(built["ann"]["compact_rule"], "unclear", msg=built["ann"])
            self.assertEqual(built["ann"]["compact_evidence_quote"], "")
        else:
            # fail-closed residence guard may hold the record pending; never "required"
            self.assertEqual(built["reason"], "residence_ambiguous", msg=built)
        # With a parseable residence clause the annotation completes as unclear.
        rec2, src2, evd2 = self._case(
            title, "Must reside in a compact state (can't live in NY).")
        built2 = auto_annotate.build_annotations(rec2, src2, evd2, T0)
        self.assertEqual(built2["reason"], "", msg=built2)
        ann2 = built2["ann"]
        self.assertIsNotNone(ann2)
        self.assertEqual(ann2["compact_rule"], "unclear", msg=ann2)
        self.assertEqual(ann2["compact_evidence_quote"], "")

    def test_body_license_in_compact_state_only_stays_unclear(self):
        title = "Weekend Part-Time Telehealth Triage Registered Nurse - 20 hours"
        body = "Active RN license in a compact state."
        rec, src, evd = self._case(title, body)
        built = auto_annotate.build_annotations(rec, src, evd, T0)
        self.assertEqual(built["reason"], "", msg=built)
        ann = built["ann"]
        self.assertIsNotNone(ann)
        self.assertEqual(ann["compact_rule"], "unclear", msg=ann)
        self.assertEqual(ann["compact_evidence_quote"], "")
        self.assertEqual(
            verify.classify_compact(body)[0], "unclear")
        self.assertIn("license_in_compact_state_ignored",
                      verify.classify_compact(body)[3])

    def test_compact_not_accepted_body_overrides_title_requirement(self):
        title = "Telehealth Triage RN - Compact RN License Required"
        body = "Compact RN license not accepted."
        self.assertEqual(verify.classify_compact(body)[0], "not_accepted")
        rec, src, evd = self._case(title, body)
        built = auto_annotate.build_annotations(rec, src, evd, T0)
        self.assertEqual(built["reason"], "", msg=built)
        ann = built["ann"]
        self.assertIsNotNone(ann)
        self.assertNotEqual(ann["compact_rule"], "required", msg=ann)
        self.assertIn(ann["compact_rule"], ("not_accepted", "unclear"), msg=ann)
        self.assertNotEqual(ann["compact_evidence_quote"], title)


if __name__ == "__main__":
    unittest.main()
