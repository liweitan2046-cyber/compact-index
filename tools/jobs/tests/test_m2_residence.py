# -*- coding: utf-8 -*-
"""M2.3 P0-02 residence parsing and public-field tests.

Covers the structured residence contract (parse -> publish -> whitelist ->
validate) plus the minimum 20-case matrix and real-snapshot checks.  The
structured fields are computed in the data layer so the browser never guesses
residence scope from raw prose with a regex.
"""
import copy
import json
import os
import unittest

from tools.jobs import config, publish, residence
from tools.jobs.residence_cases import CASES
from tools.jobs.tests.helpers import make_record


PUBLISHED = os.path.join(config.PUBLISHED_DIR, "remote-rn.json")
STRUCTURED_FIELDS = (
    "residence_scope",
    "allowed_residence_state_codes",
    "excluded_residence_state_codes",
    "residence_restrictions_text",
    "residence_evidence",
    "residence_parse_status",
)


class M23ResidenceMatrixTests(unittest.TestCase):
    def test_matrix_has_at_least_20_cases_and_covers_required_domains(self):
        self.assertGreaterEqual(len(CASES), 20)
        ids = [c["id"] for c in CASES]
        self.assertEqual(len(ids), len(set(ids)))
        scopes = {c["expect_scope"] for c in CASES}
        self.assertTrue({"all_us_except", "nlc_states", "nlc_states_except",
                         "listed_states", "unknown", "not_stated"} <= scopes)
        self.assertTrue(any(c["expect_status"] == "ambiguous" for c in CASES))
        self.assertTrue(any("commuting" in (c.get("restrictions", "") + c.get("note", ""))
                            for c in CASES))
        self.assertTrue(any("Region" in c.get("restrictions", "") for c in CASES))

    def test_all_20_matrix_cases_match_expected_structured_output(self):
        for case in CASES:
            with self.subTest(case=case["id"]):
                got = residence.parse_residence(case["input"], case["rule"])
                self.assertEqual(got["residence_scope"], case["expect_scope"])
                self.assertEqual(got["residence_parse_status"], case["expect_status"])
                self.assertEqual(len(got["allowed_residence_state_codes"]), case["allowed_count"])
                self.assertEqual(
                    sorted(got["excluded_residence_state_codes"]), sorted(case["excluded"])
                )
                for code in case["match"]:
                    self.assertTrue(residence.state_matches(got, code),
                                    f'{case["id"]} should match {code}')
                for code in case["exclude"]:
                    self.assertFalse(residence.state_matches(got, code),
                                     f'{case["id"]} should exclude {code}')
                if case.get("restrictions"):
                    self.assertIn(case["restrictions"], got["residence_restrictions_text"])

    def test_nlc_scope_uses_only_traceable_active_members(self):
        with open(residence.COMPACT_STATES_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        raw_states = data["records"]
        active = {s["state_code"] for s in raw_states
                  if s.get("compact_slug") == "nlc" and s.get("status") == "active"}
        self.assertEqual(len(active), 40)
        self.assertEqual(set(residence.nlc_active_states()), active)
        parsed = residence.parse_residence("NLC states", "restricted_states")
        self.assertEqual(set(parsed["allowed_residence_state_codes"]), active)
        self.assertNotIn("CA", parsed["allowed_residence_state_codes"])
        non_active = {s["state_code"] for s in raw_states
                      if s.get("compact_slug") == "nlc" and s.get("status") != "active"}
        self.assertTrue(non_active)
        self.assertFalse(active & non_active)
        for code in non_active:
            self.assertFalse(residence.state_matches(parsed, code))

    def test_unparseable_or_unknown_never_matches_any_state(self):
        for raw, rule in (("unknown", "not_stated"), ("", "not_stated"),
                          ("Remote United States", "not_stated"),
                          ("Prefer candidates in TX, may consider CA depending on shift",
                           "restricted_states"),
                          ("Must be able to work IN the office OR remotely; contact ME by email; HI and OK",
                           "restricted_states")):
            with self.subTest(raw=raw):
                parsed = residence.parse_residence(raw, rule)
                self.assertNotEqual(parsed["residence_parse_status"], "parsed")
                self.assertEqual(parsed["allowed_residence_state_codes"], [])
                for code in residence.ALL_STATE_CODES:
                    self.assertFalse(residence.state_matches(parsed, code))
                viewed = dict(parsed, residence_rule=rule)
                self.assertEqual(
                    residence.describe_residence(viewed),
                    "Not stated" if parsed["residence_parse_status"] == "not_stated"
                    else "Wording unclear \u2014 confirm with employer")

    def test_restricted_time_zones_rule_never_reports_not_stated(self):
        # M5.2 expansion: Devoted Health restricts candidates to CT/MT/PT time
        # zones and stores no state list (schema requires allowed states to be
        # unknown for this rule). The parser must fail closed as ambiguous
        # instead of claiming the residence requirement is "not stated".
        for raw in ("", "unknown", "CT/MT/PT time zones",
                    "Pacific, Mountain, or Central Time Zone regions within the U.S."):
            with self.subTest(raw=raw):
                parsed = residence.parse_residence(raw, "restricted_time_zones")
                self.assertEqual(parsed["residence_parse_status"], "ambiguous")
                self.assertEqual(parsed["residence_scope"], "unknown")
                self.assertEqual(parsed["allowed_residence_state_codes"], [])
                self.assertEqual(parsed["excluded_residence_state_codes"], [])
                for code in residence.ALL_STATE_CODES:
                    self.assertFalse(residence.state_matches(parsed, code))
                viewed = dict(parsed, residence_rule="restricted_time_zones")
                self.assertEqual(residence.describe_residence(viewed),
                                 "Wording unclear \u2014 confirm with employer")
        # empty wording under other rules still means genuinely not stated
        plain = residence.parse_residence("", "not_stated")
        self.assertEqual(plain["residence_parse_status"], "not_stated")
        self.assertEqual(residence.describe_residence(dict(plain, residence_rule="not_stated")),
                         "Not stated")

    def test_exclusion_wins_over_allow_list_and_common_words_are_safe(self):
        parsed = residence.parse_residence("All U.S. states except California and Texas",
                                           "restricted_states")
        self.assertEqual(parsed["residence_parse_status"], "parsed")
        self.assertEqual(parsed["residence_scope"], "all_us_except")
        self.assertIn("CA", parsed["excluded_residence_state_codes"])
        self.assertIn("TX", parsed["excluded_residence_state_codes"])
        self.assertNotIn("CA", parsed["allowed_residence_state_codes"])
        self.assertFalse(residence.state_matches(parsed, "CA"))
        self.assertFalse(residence.state_matches(parsed, "TX"))
        self.assertTrue(residence.state_matches(parsed, "FL"))
        # Ordinary English words that double as state codes are not states.
        for word in ("IN", "OR", "ME", "HI", "OK"):
            got = residence.parse_residence(
                f"Must be able to work {word} the office OR remotely; contact ME by email",
                "restricted_states")
            self.assertEqual(got["residence_parse_status"], "ambiguous")
            self.assertNotIn(word, got["allowed_residence_state_codes"])
            self.assertNotIn(word, got["excluded_residence_state_codes"])

    def test_region_and_commuting_limits_keep_original_evidence(self):
        for raw, code, note in (
            ("TX (El Paso area)", "TX", "El Paso area"),
            ("WA (within reasonable commuting distance of Seattle office)", "WA",
             "within reasonable commuting distance of Seattle office"),
            ("LA (Region 2)", "LA", "Region 2"),
            ("CA; NV (within reasonable commuting distance of posted office locations)", "CA",
             "within reasonable commuting distance of posted office locations"),
        ):
            with self.subTest(raw=raw):
                parsed = residence.parse_residence(raw, "required_in_state")
                self.assertEqual(parsed["residence_parse_status"], "parsed")
                self.assertIn(note, parsed["residence_restrictions_text"])
                self.assertEqual(parsed["residence_evidence"], raw)
                self.assertIn(code, parsed["allowed_residence_state_codes"])
                summary = residence.describe_residence(parsed)
                self.assertIn(note, summary)

    def test_territory_only_note_does_not_grant_states(self):
        parsed = residence.parse_residence(
            "must reside in the United States; U.S. Territories excluded", "restricted_states")
        self.assertEqual(parsed["residence_scope"], "unknown")
        self.assertEqual(parsed["residence_parse_status"], "ambiguous")
        self.assertEqual(parsed["allowed_residence_state_codes"], [])
        self.assertIn("U.S. Territories excluded", parsed["residence_restrictions_text"])
        self.assertEqual(parsed["residence_evidence"],
                         "must reside in the United States; U.S. Territories excluded")
        for code in residence.ALL_STATE_CODES:
            self.assertFalse(residence.state_matches(parsed, code))

    def test_oregon_code_in_exclusion_list_is_preserved(self):
        raw = ("All U.S. states except CA, CO, CT, DC, HI, IL, MD, MA, NJ, NY, ND, OH, "
               "OR, RI, WA, WY")
        parsed = residence.parse_residence(raw, "restricted_states")
        self.assertEqual(parsed["residence_parse_status"], "parsed")
        self.assertEqual(parsed["residence_scope"], "all_us_except")
        self.assertIn("OR", parsed["excluded_residence_state_codes"])
        self.assertNotIn("OR", parsed["allowed_residence_state_codes"])
        self.assertEqual(len(parsed["allowed_residence_state_codes"]), 35)
        self.assertFalse(residence.state_matches(parsed, "OR"))
        self.assertTrue(residence.state_matches(parsed, "FL"))


class M23ParentheticalExclusionFixTests(unittest.TestCase):
    """M2.3 final fix: 12 parenthetical exclusion / negation / complex-note counterexamples."""

    def _case(self, cid):
        return [c for c in CASES if c["id"] == cid][0]

    def _check(self, cid):
        case = self._case(cid)
        got = residence.parse_residence(case["input"], case["rule"])
        self.assertEqual(got["residence_scope"], case["expect_scope"])
        self.assertEqual(got["residence_parse_status"], case["expect_status"])
        self.assertEqual(len(got["allowed_residence_state_codes"]), case["allowed_count"])
        self.assertEqual(sorted(got["excluded_residence_state_codes"]), sorted(case["excluded"]))
        for code in case["match"]:
            self.assertTrue(residence.state_matches(got, code))
        for code in case["exclude"]:
            self.assertFalse(residence.state_matches(got, code))
        self.assertIn(case["restrictions"], got["residence_restrictions_text"])
        self.assertEqual(got["residence_evidence"], case["input"])
        return got

    def test_m22_nlc_states_parenthetical_except_tx(self):
        got = self._check("M22")
        self.assertNotIn("TX", got["allowed_residence_state_codes"])
        self.assertIn("TX", got["excluded_residence_state_codes"])

    def test_m23_nlc_states_parenthetical_except_full_name(self):
        got = self._check("M23")
        self.assertNotIn("TX", got["allowed_residence_state_codes"])

    def test_m24_tx_not_eligible_fails_closed(self):
        got = self._check("M24")
        self.assertEqual(got["allowed_residence_state_codes"], [])
        self.assertFalse(residence.state_matches(got, "TX"))

    def test_m25_tx_not_permitted_fails_closed(self):
        self._check("M25")

    def test_m26_all_us_except_ca_also_excludes_tx(self):
        got = self._check("M26")
        self.assertNotIn("TX", got["allowed_residence_state_codes"])
        self.assertNotIn("CA", got["allowed_residence_state_codes"])

    def test_m27_all_states_parenthetical_excluding_ca_tx(self):
        self._check("M27")

    def test_m28_compact_states_tx_excluded_postfix(self):
        self._check("M28")

    def test_m29_florida_miami_area_is_restriction_not_exclusion(self):
        got = self._check("M29")
        self.assertTrue(residence.state_matches(got, "FL"))
        self.assertEqual(got["residence_scope"], "listed_states")

    def test_m30_texas_el_paso_area_only(self):
        got = self._check("M30")
        self.assertIn("El Paso area only", got["residence_restrictions_text"])

    def test_m31_washington_state_seattle_commuting_distance(self):
        got = self._check("M31")
        self.assertIn("WA", got["allowed_residence_state_codes"])
        self.assertNotIn("DC", got["allowed_residence_state_codes"])

    def test_m32_allowed_and_excluded_conflict_exclusion_wins(self):
        got = self._check("M32")
        self.assertEqual(got["allowed_residence_state_codes"], ["CA"])
        self.assertEqual(got["excluded_residence_state_codes"], ["TX"])

    def test_m33_complex_parenthetical_returns_ambiguous(self):
        got = self._check("M33")
        self.assertEqual(got["allowed_residence_state_codes"], [])
        self.assertEqual(got["residence_parse_status"], "ambiguous")


class M23ResidencePublishTests(unittest.TestCase):
    def _payload(self, job):
        return {
            "generated_at": "2026-12-18T01:30:00Z",
            "valid_until": "2026-12-20T01:00:00Z",
            "status": "ok",
            "total": 1,
            "employer_count": 1,
            "jobs": [job],
        }

    def test_public_job_emits_six_structured_fields_from_raw_wording(self):
        rec = make_record(allowed_residence_states="All U.S. states except California and Texas",
                          residence_rule="restricted_states")
        job = publish.public_job(rec)
        for f in STRUCTURED_FIELDS:
            self.assertIn(f, job)
        self.assertEqual(job["residence_scope"], "all_us_except")
        self.assertEqual(job["residence_parse_status"], "parsed")
        self.assertNotIn("CA", job["allowed_residence_state_codes"])
        self.assertEqual(sorted(job["excluded_residence_state_codes"]), ["CA", "TX"])
        self.assertEqual(job["residence_evidence"],
                         "All U.S. states except California and Texas")
        self.assertEqual(job["residence_restrictions_text"], "")
        self.assertEqual(publish.validate_payload(self._payload(job)), [])

    def test_validate_payload_rejects_invalid_residence_enums_and_codes(self):
        base = publish.public_job(make_record())
        self.assertEqual(publish.validate_payload(self._payload(base)), [])
        bad_status = copy.deepcopy(base)
        bad_status["residence_parse_status"] = "guessed"
        self.assertTrue(any("invalid_residence_parse_status" in e
                            for e in publish.validate_payload(self._payload(bad_status))))
        bad_scope = copy.deepcopy(base)
        bad_scope["residence_scope"] = "usa_all"
        self.assertTrue(any("invalid_residence_scope" in e
                            for e in publish.validate_payload(self._payload(bad_scope))))
        bad_code = copy.deepcopy(base)
        bad_code["allowed_residence_state_codes"] = ["XX"]
        self.assertTrue(any("invalid_state_codes" in e
                            for e in publish.validate_payload(self._payload(bad_code))))
        bad_excl = copy.deepcopy(base)
        bad_excl["excluded_residence_state_codes"] = "CA"
        self.assertTrue(any("invalid_state_codes" in e
                            for e in publish.validate_payload(self._payload(bad_excl))))

    def test_public_fields_whitelist_includes_structured_residence_and_blocks_private(self):
        cfg = config.load_config()
        fields = set(cfg["public_fields"])
        self.assertEqual(len(fields), 36)
        for f in STRUCTURED_FIELDS:
            self.assertIn(f, fields)
        job = publish.public_job(make_record(
            allowed_residence_states="WA (within commuting distance of Seattle office)",
            residence_rule="required_in_state"))
        for f in STRUCTURED_FIELDS:
            self.assertIn(f, job)
        for private in ("verification_method", "change_history", "pending_reason_codes",
                        "review_reason", "evidence_path", "source_http_status"):
            self.assertNotIn(private, job)

    def test_real_snapshot_structured_residence_counts_and_examples(self):
        if not os.path.exists(PUBLISHED):
            self.skipTest("local gitignored published snapshot not present in clean checkout")
        with open(PUBLISHED, encoding="utf-8") as fh:
            payload = json.load(fh)
        jobs = payload["jobs"]
        self.assertEqual(len(jobs), 43)
        self.assertEqual(publish.validate_payload(payload), [])
        statuses = {}
        for j in jobs:
            statuses[j["residence_parse_status"]] = statuses.get(j["residence_parse_status"], 0) + 1
            for f in STRUCTURED_FIELDS:
                self.assertIn(f, j)
            if j["residence_parse_status"] == "parsed":
                self.assertNotEqual(j["residence_scope"], "not_stated")
                self.assertTrue(j["allowed_residence_state_codes"])
        self.assertEqual(statuses, {"parsed": 20, "not_stated": 21, "ambiguous": 2})
        by_key = {(j["employer_id"], j["source_job_id"]): j for j in jobs}
        broadway = by_key[("broadwayventures", "5405918008")]
        self.assertEqual(broadway["residence_scope"], "all_us_except")
        self.assertEqual(len(broadway["allowed_residence_state_codes"]), 35)
        self.assertEqual(sorted(broadway["excluded_residence_state_codes"]),
                         ["CA", "CO", "CT", "DC", "HI", "IL", "MA", "MD", "ND", "NJ", "NY", "OH", "OR", "RI", "WA", "WY"])
        seattle = by_key[("elevance", "JR212506")]
        self.assertIn("Seattle office", seattle["residence_restrictions_text"])
        self.assertIn(seattle["residence_scope"], ("listed_states", "restricted_to_posting_locations"))
        self.assertEqual(seattle["allowed_residence_state_codes"], ["WA"])
        commuting = by_key[("elevance", "JR213546")]
        self.assertEqual(sorted(commuting["allowed_residence_state_codes"]), ["CA", "NV"])
        self.assertIn("posted office locations", commuting["residence_restrictions_text"])
        nlc_jobs = [j for j in jobs if j["residence_scope"] == "nlc_states"]
        self.assertEqual(len(nlc_jobs), 3)
        for j in nlc_jobs:
            self.assertEqual(len(j["allowed_residence_state_codes"]), 40)
            self.assertNotIn("CA", j["allowed_residence_state_codes"])
        tz_jobs = [j for j in jobs if j["residence_rule"] == "restricted_time_zones"]
        self.assertEqual(len(tz_jobs), 2)
        for j in tz_jobs:
            self.assertEqual(j["residence_parse_status"], "ambiguous")
            self.assertEqual(j["residence_scope"], "unknown")
            self.assertEqual(j["allowed_residence_state_codes"], [])

    def test_clean_checkout_structured_residence_fixture_patterns(self):
        # Pure in-memory fixture (no disk snapshot): keeps coverage of the
        # structured residence patterns exercised by the real snapshot even
        # when the gitignored local published file is absent in CI.
        broadway = publish.public_job(make_record(
            jid="fixture-all-us-except", employer_id="fixture-broadway",
            employer_name="Fixture Broadway",
            residence_rule="restricted_states",
            allowed_residence_states=("All U.S. states except CA, CO, CT, DC, HI, IL, "
                                      "MD, MA, NJ, NY, ND, OH, OR, RI, WA, WY")))
        self.assertEqual(broadway["residence_scope"], "all_us_except")
        self.assertEqual(broadway["residence_parse_status"], "parsed")
        self.assertEqual(len(broadway["allowed_residence_state_codes"]), 35)
        self.assertEqual(sorted(broadway["excluded_residence_state_codes"]),
                         ["CA", "CO", "CT", "DC", "HI", "IL", "MA", "MD", "ND", "NJ", "NY",
                          "OH", "OR", "RI", "WA", "WY"])
        self.assertEqual(broadway["residence_restrictions_text"], "")
        self.assertEqual(publish.validate_payload(self._payload(broadway)), [])

        seattle = publish.public_job(make_record(
            jid="fixture-seattle-commute", employer_id="fixture-elevance",
            employer_name="Fixture Elevance",
            residence_rule="restricted_to_posting_locations",
            allowed_residence_states="WA (within reasonable commuting distance of Seattle office)"))
        self.assertEqual(seattle["residence_parse_status"], "parsed")
        self.assertIn(seattle["residence_scope"], ("listed_states", "restricted_to_posting_locations"))
        self.assertEqual(seattle["allowed_residence_state_codes"], ["WA"])
        self.assertIn("Seattle office", seattle["residence_restrictions_text"])
        self.assertIn("commuting", seattle["residence_restrictions_text"])
        self.assertEqual(publish.validate_payload(self._payload(seattle)), [])

        offices = publish.public_job(make_record(
            jid="fixture-posted-offices", employer_id="fixture-elevance",
            employer_name="Fixture Elevance",
            residence_rule="restricted_to_posting_locations",
            allowed_residence_states=("CA; NV (within reasonable commuting distance of "
                                      "posted office locations)")))
        self.assertEqual(offices["residence_parse_status"], "parsed")
        self.assertEqual(sorted(offices["allowed_residence_state_codes"]), ["CA", "NV"])
        self.assertIn("posted office locations", offices["residence_restrictions_text"])
        self.assertEqual(publish.validate_payload(self._payload(offices)), [])

        nlc = publish.public_job(make_record(
            jid="fixture-nlc", employer_id="fixture-nlc", employer_name="Fixture NLC",
            residence_rule="restricted_states",
            allowed_residence_states="NLC member states (must reside in a compact NLC state)"))
        self.assertEqual(nlc["residence_scope"], "nlc_states")
        self.assertEqual(nlc["residence_parse_status"], "parsed")
        self.assertEqual(len(nlc["allowed_residence_state_codes"]), 40)
        self.assertNotIn("CA", nlc["allowed_residence_state_codes"])
        self.assertEqual(publish.validate_payload(self._payload(nlc)), [])

        tz = publish.public_job(make_record(
            jid="fixture-time-zones", employer_id="fixture-devoted",
            employer_name="Fixture Devoted",
            residence_rule="restricted_time_zones",
            allowed_residence_states=""))
        self.assertEqual(tz["residence_parse_status"], "ambiguous")
        self.assertEqual(tz["residence_scope"], "unknown")
        self.assertEqual(tz["allowed_residence_state_codes"], [])
        self.assertEqual(tz["excluded_residence_state_codes"], [])
        self.assertEqual(publish.validate_payload(self._payload(tz)), [])


if __name__ == "__main__":
    unittest.main()
