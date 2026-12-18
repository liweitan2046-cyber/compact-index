# -*- coding: utf-8 -*-
"""Bootstrap the M5.1 store from the RN-SUPPLY-01.1 curated annotations.

The research scripts and deliverables are not modified; M5.1 corrections to
license classification (derived from the same verbatim quotes) are applied here
and recorded in each record's change_history.
"""
import json
import os
import sys

from . import config, models, sources as src_mod, store as store_mod, verify

ROOT = config.ROOT
RESEARCH_SCRIPTS = os.path.join(ROOT, "research", "rn-supply", "scripts")

# M5.1 reclassifications required by the stricter Compact License semantics
OVERRIDES = {
    ("workday", "JR212506"): {
        "compact_rule": "unclear", "compact_preferred": True,
        "compact_evidence_quote": "RN multi-state compact license is highly preferred",
        "note": "M5.1: 'RN multi-state compact license is highly preferred' is a preference, not acceptance/requirement.",
    },
    ("uhg", "104387978656"): {
        "compact_rule": "unclear", "compact_preferred": False,
        "note": "M5.1: license quote does not mention Compact/multistate licensure.",
    },
    ("direct", "imagine360-1919284"): {
        "compact_rule": "unclear", "compact_preferred": False,
        "note": "M5.1: 'License in eNLC compact state' describes a location, not a multistate license requirement.",
    },
    ("uhg", "102882853232"): {
        "compact_rule": "unclear", "compact_preferred": False,
        "note": "M5.1: 'Ability to obtain multi-state RN Licensure' is not an explicit acceptance.",
    },
    ("cvs", "R1121198"): {
        "compact_rule": "required", "compact_preferred": False,
        "license_quote": "Active, unrestricted multi-state RN license in the state of residence is required.",
        "rn_quote": "Active, unrestricted multi-state RN license in the state of residence is required.",
        "note": "M5.1: official page lists 'Active, unrestricted multi-state RN license in the state of residence is required.'",
    },
    ("centene", "1679899"): {
        "license_block_quote": "RN - Registered Nurse - State Licensure and/or Compact State Licensure required",
        "rn_quote": "RN - Registered Nurse - State Licensure and/or Compact State Licensure required",
        "note": "M5.1: added License/Certification block that explicitly names RN licensure; compact classification stays accepted.",
    },
    ("centene", "1679594"): {
        "license_block_quote": "or RN - Registered Nurse - State Licensure and/or Compact State Licensure required",
        "note": "M5.1: added the License/Certification block that carries the compact wording.",
    },
}


def employer_for(site, jid):
    if site == "workday":
        return "highmark" if jid == "J289852" else "elevance"
    if site == "lever":
        return "includedhealth"
    if site == "greenhouse-oscar":
        return "oscar"
    if site == "greenhouse-pointc":
        return "pointc"
    if site == "direct":
        if jid.startswith("imagine360"):
            return "imagine360"
        if jid.startswith("nyl"):
            return "newyorklife"
        if jid.startswith("corvel"):
            return "corvel"
    return site


def site_key_for(emp):
    return {"oscar": "greenhouse-oscar", "pointc": "greenhouse-pointc"}.get(emp, emp)


def bootstrap(store_path=None):
    if RESEARCH_SCRIPTS not in sys.path:
        sys.path.insert(0, RESEARCH_SCRIPTS)
    import curated  # noqa: E402
    import sources as research_sources  # noqa: E402

    cfg = config.load_config()
    sources_map, _ = config.load_sources()
    names = {e["employer_id"]: e["employer_name"] for e in
             [{"employer_id": s["employer_id"], "employer_name": s["employer_name"]}
              for s in sources_map.values()]}
    recs = research_sources.load_all()
    store = store_mod.empty_store()
    now_s = store_mod.now_iso()

    for (site, jid), ann in curated.VERIFIED.items():
        emp = employer_for(site, jid)
        skey = site
        rec = recs[(site, jid)]
        a = dict(ann)
        override = OVERRIDES.get((site, str(jid)))
        if override:
            for k, v in override.items():
                if k != "note":
                    a[k] = v
        # derive preferred flag from the evidence text when not explicitly given
        combined = " ".join(str(a.get(k) or "") for k in
                            ("license_quote", "license_block_quote", "compact_evidence_quote", "rn_quote"))
        derived_rule, derived_pref, _, _ = verify.classify_compact(combined)
        if "compact_preferred" not in a or override is None:
            a["compact_preferred"] = bool(derived_pref)
        if override:
            a["compact_preferred"] = bool(a.get("compact_preferred", derived_pref))
        src = sources_map.get(emp, {})
        hosts = src_mod.allowed_hosts_for_source(src, jid) if src else {}
        rec_out = models.new_record(
            employer_id=emp, employer_name=names.get(emp, emp), source_job_id=str(jid),
            title=rec.get("title") or "", canonical_url=rec.get("canonical_url") or "",
            apply_url=rec.get("apply_url") or "", role_family=a.get("role_family") or "",
            source_site_key=skey, now_iso=rec.get("checked_at") or now_s,
            evidence_path="",
            posted_at=str(a.get("posted_at") or rec.get("posted_at") or ""),
            expires_at=str(a.get("expires_at") or rec.get("expires_at") or ""),
            location_label=a.get("location_label") or "", raw_location=rec.get("location") or "")
        rec_out.update({
            "remote_type": "fully_remote",
            "remote_evidence": a.get("remote_quote") or a.get("remote_basis") or "",
            "license_text": a.get("license_quote") or "",
            "rn_license_evidence": a.get("rn_quote") or "",
            "compact_rule": a.get("compact_rule") or "",
            "compact_preferred": bool(a.get("compact_preferred")),
            "compact_license_evidence": combined.strip()[:300],
            "specified_licenses": a.get("specified_licenses") or "",
            "conflict": a.get("conflict") or "",
            "residence_rule": a.get("residence_rule") or "",
            "allowed_residence_states": a.get("allowed_residence_states") or "",
            "work_timezone": a.get("work_timezone") or "unknown",
            "shift_text": a.get("shift_text") or "unknown",
            "weekend_rule": a.get("weekend_rule") or "",
            "required_experience": a.get("required_experience") or "unknown",
            "preferred_experience": a.get("preferred_experience") or "unknown",
            "specialty": a.get("specialty") or "unknown",
            "travel": a.get("travel") or "unknown",
            "salary_text": a.get("salary_text") or "unknown",
            "review_reason": a.get("review_reason") or "",
            "status": "pending",
            "pending_reason_codes": ["not_yet_reverified_in_m51"],
            "verification_method": "seeded_from_qa_01_1_annotations",
            "allowed_hosts": hosts,
            "annotations": {
                "remote_quote": a.get("remote_quote") or "",
                "license_quote": a.get("license_quote") or "",
                "license_block_quote": a.get("license_block_quote") or "",
                "compact_evidence_quote": a.get("compact_evidence_quote") or "",
                "rn_quote": a.get("rn_quote") or "",
                "compact_rule": a.get("compact_rule") or "",
                "compact_preferred": bool(a.get("compact_preferred")),
                "conflict": a.get("conflict") or "",
            },
            "first_seen_at": rec.get("checked_at") or now_s,
            "last_seen_at": rec.get("checked_at") or now_s,
            "qa_01_1_status": "verified" if (site, jid) not in (
                ("acentra", "9321"), ("newport", "21486"), ("direct", "nyl-44702261"),
                ("direct", "corvel-TELEP012169"), ("centene", "1680106"), ("centene", "1678861"),
                ("uhg", "104387978656")) else "pending_or_rejected",
        })
        rec_out["change_history"].append({
            "at": now_s, "type": "bootstrap", "from": None, "to": "pending",
            "reason": "Seeded from RN-SUPPLY-01.1 annotations; M5.1 live re-verification required.",
        })
        if override:
            rec_out["change_history"].append({
                "at": now_s, "type": "reclassification_m51",
                "from": ann.get("compact_rule"), "to": a.get("compact_rule"),
                "reason": override["note"],
            })
        store["records"][models.job_key(emp, jid)] = rec_out

    store["meta"]["bootstrap_at"] = now_s
    store["meta"]["bootstrap_source"] = "research/rn-supply/scripts/curated.py"
    store_mod.save_store(store, store_path or config.STORE_PATH)
    print(f"bootstrapped {len(store['records'])} records")
    return store


if __name__ == "__main__":
    bootstrap()
