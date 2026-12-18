# -*- coding: utf-8 -*-
"""Minimum 20-case residence parsing matrix (M2.3 P0-02).

Each case records raw employer wording, structured parse result, sample states
that must match, sample states that must be excluded, restriction/unknown notes
and the actual result.  Used by tests, docs and the delivery matrix.
"""
from __future__ import annotations

CASES = [
    {
        "id": "M01", "input": "All U.S. states except CA, TX", "rule": "restricted_states",
        "expect_scope": "all_us_except", "expect_status": "parsed",
        "allowed_count": 49, "excluded": ["CA", "TX"], "match": ["FL"], "exclude": ["CA", "TX"],
        "unknown": "none", "note": "baseline exclusion by codes",
    },
    {
        "id": "M02", "input": "All U.S. states except California and Texas", "rule": "restricted_states",
        "expect_scope": "all_us_except", "expect_status": "parsed",
        "allowed_count": 49, "excluded": ["CA", "TX"], "match": ["FL"], "exclude": ["CA", "TX"],
        "unknown": "none", "note": "independent finding: full state names in exclusion",
    },
    {
        "id": "M03", "input": "All US states except Texas", "rule": "restricted_states",
        "expect_scope": "all_us_except", "expect_status": "parsed",
        "allowed_count": 50, "excluded": ["TX"], "match": ["CA"], "exclude": ["TX"],
        "unknown": "none", "note": "no periods in U.S.",
    },
    {
        "id": "M04", "input": "All states excluding California", "rule": "restricted_states",
        "expect_scope": "all_us_except", "expect_status": "parsed",
        "allowed_count": 50, "excluded": ["CA"], "match": ["TX"], "exclude": ["CA"],
        "unknown": "none", "note": "excluding synonym",
    },
    {
        "id": "M05", "input": "NLC states except TX", "rule": "restricted_states",
        "expect_scope": "nlc_states_except", "expect_status": "parsed",
        "allowed_count": 39, "excluded": ["TX"], "match": ["FL"], "exclude": ["TX", "CA"],
        "unknown": "none", "note": "independent finding: NLC scope minus TX; CA is not an active NLC state",
    },
    {
        "id": "M06", "input": "NLC member states excluding Texas", "rule": "restricted_states",
        "expect_scope": "nlc_states_except", "expect_status": "parsed",
        "allowed_count": 39, "excluded": ["TX"], "match": ["FL"], "exclude": ["TX", "CA"],
        "unknown": "none", "note": "full state name with excluding",
    },
    {
        "id": "M07", "input": "Compact states except California and Texas", "rule": "restricted_states",
        "expect_scope": "nlc_states_except", "expect_status": "parsed",
        "allowed_count": 39, "excluded": ["CA", "TX"], "match": ["FL"], "exclude": ["CA", "TX"],
        "unknown": "none", "note": "Compact states resolved to active NLC list only",
    },
    {
        "id": "M08", "input": "Explicitly restricted to Texas", "rule": "required_in_state",
        "expect_scope": "listed_states", "expect_status": "parsed",
        "allowed_count": 1, "excluded": [], "match": ["TX"], "exclude": ["CA", "FL"],
        "unknown": "none", "note": "explicit single state",
    },
    {
        "id": "M09", "input": "Texas or Florida", "rule": "restricted_states",
        "expect_scope": "listed_states", "expect_status": "parsed",
        "allowed_count": 2, "excluded": [], "match": ["TX", "FL"], "exclude": ["CA"],
        "unknown": "none", "note": "full names joined by or",
    },
    {
        "id": "M10", "input": "TX; FL; GA", "rule": "restricted_states",
        "expect_scope": "listed_states", "expect_status": "parsed",
        "allowed_count": 3, "excluded": [], "match": ["TX", "FL", "GA"], "exclude": ["CA"],
        "unknown": "none", "note": "semicolon list",
    },
    {
        "id": "M11", "input": "District of Columbia", "rule": "restricted_states",
        "expect_scope": "listed_states", "expect_status": "parsed",
        "allowed_count": 1, "excluded": [], "match": ["DC"], "exclude": ["VA", "MD"],
        "unknown": "none", "note": "DC official name",
    },
    {
        "id": "M12", "input": "Washington, D.C.", "rule": "restricted_states",
        "expect_scope": "listed_states", "expect_status": "parsed",
        "allowed_count": 1, "excluded": [], "match": ["DC"], "exclude": ["WA"],
        "unknown": "none", "note": "DC alias with punctuation must not become WA",
    },
    {
        "id": "M13", "input": "Washington state", "rule": "restricted_states",
        "expect_scope": "listed_states", "expect_status": "parsed",
        "allowed_count": 1, "excluded": [], "match": ["WA"], "exclude": ["DC"],
        "unknown": "none", "note": "explicit state suffix disambiguates WA",
    },
    {
        "id": "M14", "input": "TX (El Paso area)", "rule": "required_in_state",
        "expect_scope": "listed_states", "expect_status": "parsed",
        "allowed_count": 1, "excluded": [], "match": ["TX"], "exclude": ["CA"],
        "unknown": "none", "restrictions": "El Paso area",
        "note": "regional note kept; TX candidate matches but card must say not all of TX",
    },
    {
        "id": "M15", "input": "WA (within commuting distance of Seattle)", "rule": "restricted_to_posting_locations",
        "expect_scope": "listed_states", "expect_status": "parsed",
        "allowed_count": 1, "excluded": [], "match": ["WA"], "exclude": ["OR"],
        "unknown": "none", "restrictions": "within commuting distance of Seattle",
        "note": "commuting limit kept verbatim",
    },
    {
        "id": "M16", "input": "LA (Region 2)", "rule": "required_in_state",
        "expect_scope": "listed_states", "expect_status": "parsed",
        "allowed_count": 1, "excluded": [], "match": ["LA"], "exclude": ["TX"],
        "unknown": "none", "restrictions": "Region 2",
        "note": "region note kept; not statewide unrestricted",
    },
    {
        "id": "M17", "input": "Residence not stated", "rule": "not_stated",
        "expect_scope": "not_stated", "expect_status": "not_stated",
        "allowed_count": 0, "excluded": [], "match": [], "exclude": ["TX", "CA"],
        "unknown": "residence not stated", "note": "unknown never matches a state filter",
    },
    {
        "id": "M18", "input": "Remote United States", "rule": "not_stated",
        "expect_scope": "not_stated", "expect_status": "not_stated",
        "allowed_count": 0, "excluded": [], "match": [], "exclude": ["TX", "CA"],
        "unknown": "remote wording alone does not grant state eligibility", "note": "no residence permission stated",
    },
    {
        "id": "M19", "input": "Must be able to work IN the office OR remotely; contact ME by email; HI and OK",
        "rule": "restricted_states",
        "expect_scope": "unknown", "expect_status": "ambiguous",
        "allowed_count": 0, "excluded": [], "match": [], "exclude": ["IN", "OR", "ME", "HI", "OK"],
        "unknown": "sentence contains state-like uppercase words but is not a state list",
        "note": "ordinary English uppercase words are not residence state codes",
    },
    {
        "id": "M20", "input": "Prefer candidates in TX, may consider CA depending on shift",
        "rule": "restricted_states",
        "expect_scope": "unknown", "expect_status": "ambiguous",
        "allowed_count": 0, "excluded": [], "match": [], "exclude": ["TX", "CA"],
        "unknown": "mixed conditional limitation; needs human review", "note": "ambiguous wording fails closed and enters review",
    },
    {
        "id": "M21", "input": "NLC member states", "rule": "restricted_states",
        "expect_scope": "nlc_states", "expect_status": "parsed",
        "allowed_count": 40, "excluded": [], "match": ["TX", "FL"], "exclude": ["CA", "NY", "DC"],
        "unknown": "none", "note": "NLC scope limited to active members; CA/NY are not active NLC states",
    },
]
