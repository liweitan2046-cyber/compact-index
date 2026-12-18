# -*- coding: utf-8 -*-
"""Rejection rules and manually reviewed rejections (2026-12-17).

Two sources of rejected records:
  1. classify_screened(): keyword-screened candidates that did not pass manual
     verification, classified by explicit textual evidence.
  2. manual_rejections(): postings reviewed outside the keyword screen
     (missed-parser pages, closed postings, other ATS boards).
Every rejection carries a reason code, a human-readable detail and, where
available, a verbatim quote that build_dataset.py verifies against saved text.
"""

BOILER = "remote, hybrid, field or office work schedules"

CODES = {
    "hybrid_role": "Hybrid role",
    "field_travel_required": "Field work / travel required",
    "onsite_or_field_location": "Onsite or field-territory location",
    "remote_not_stated": "Remote status not stated",
    "license_excludes_rn": "License requirement excludes RN",
    "rn_conditional_license": "RN accepted only conditionally",
    "rn_not_required": "RN only preferred, not required",
    "non_licensed_role": "Non-licensed / non-clinical role",
    "closed_posting": "Posting closed / filled",
    "expired_application_window": "Application window expired",
}


def _clean(t):
    return t or ""


def classify_screened(rec, item):
    """Return (code, detail, quote) for a screened-but-unverified candidate."""
    site = item["site"]
    jid = str(item["id"])
    t = rec["text"]
    tl = t.lower()
    loc = rec.get("location")
    import json as _json
    locs = loc if isinstance(loc, str) else _json.dumps(loc, ensure_ascii=False)

    if site == "cvs":
        if "work at home" in locs.lower():
            if "03/06/2026" in t:
                return ("expired_application_window",
                        "Posting states the application window closed on 03/06/2026 (before verification date).",
                        "We anticipate the application window for this opening will close on: 03/06/2026")
            return ("remote_not_stated", "Work-at-home location label but no remote statement in text.", "")
        return ("onsite_or_field_location",
                "Posting location is a field territory or city list, not a remote designation.",
                "")

    # hybrid (ignore the generic Centene benefits boilerplate)
    for m in __import__("re").finditer(r"hybrid", tl):
        seg = t[max(0, m.start() - 130):m.end() + 110]
        if BOILER not in seg:
            q = __import__("re").search(r"[^.]*hybrid[^.]*\.", t[max(0, m.start() - 160):m.end() + 160], __import__("re").I)
            return ("hybrid_role", "Posting describes a hybrid role.", q.group(0).strip() if q else seg.strip())

    import re
    for pat, label in [
        (r"(?:up to|approximately)\s+\d+%[^.]{0,50}travel", "percentage travel"),
        (r"\d+% travel[^.]{0,60}", "percentage travel"),
        (r"field[- ]based", "field-based role"),
        (r"home visits", "home visits required"),
        (r"in-home (?:member )?visits", "in-home member visits required"),
        (r"in-home assessments", "in-home assessments required"),
        (r"face-to-face assessments", "face-to-face assessments required"),
        (r"in person assessments", "in-person assessments required"),
        (r"site visits", "site visits required"),
    ]:
        m = re.search(pat, t, re.I)
        if m:
            seg = t[max(0, m.start() - 70):m.end() + 50]
            return ("field_travel_required",
                    f"Posting requires field/home-visit work or travel ({label}).",
                    seg.strip())

    if "must hold an active bcba" in tl:
        return ("license_excludes_rn",
                "Posting requires BCBA certification; RN is not listed as a qualifying credential.",
                "Candidates must hold an active BCBA certification")
    if "or rn based on state contract requirements" in tl:
        return ("rn_conditional_license",
                "RN accepted only conditionally ('based on state contract requirements'); primary credential is a behavioral health license.",
                "or RN based on state contract requirements")
    if "rn licensure highly preferred" in tl:
        return ("rn_not_required",
                "RN licensure is only preferred, not required.",
                "RN licensure highly preferred")
    if re.search(r"care management support coordinator|care coordinator", rec["title"].lower()):
        return ("non_licensed_role",
                "Non-licensed coordination/support position; no RN license requirement.",
                "")
    if site == "acentra" and jid in ("5860", "6412"):
        q = ""
        if "Current, unrestricted license or certification to practice a health or human services discipline in the State of Oregon" in t:
            q = "Current, unrestricted license or certification to practice a health or human services discipline in the State of Oregon"
        return ("license_excludes_rn",
                "Posting requires LMHP/LCSW/QMHP or equivalent behavioral health licensure; RN is not named.",
                q)
    tclean = re.sub(r"flexible approach to work with remote, hybrid, field or office work schedules", "", t, flags=re.I)
    if not re.search(r"\bremote\b", tclean, re.I):
        return ("remote_not_stated",
                "Posting text does not state the role is remote (only generic work-schedule boilerplate or no remote mention).",
                "")
    return ("unclassified", "Needs manual review.", "")


def manual_rejections():
    """Manually reviewed rejections outside the keyword screen."""
    return [
        # --- Closed during the live validation window ---
        dict(employer_id="centene", source_job_id="1678061",
             title="Clinical Review Nurse - Concurrent Review NICU",
             canonical_url="https://jobs.centene.com/us/en/jobs/1678061/clinical-review-nurse-concurrent-review-nicu/",
             role_family="utilization_review", location="Remote-FL",
             stage="live_recheck", code="closed_posting",
             detail="Official Centene page returned HTTP 200 with JobPosting at 13:43 UTC on 2026-12-17 and HTTP 404 (posting removed) at 14:04-14:09 UTC the same day; withdrawn from the verified set under the immediate-withdrawal rule.",
             quote="", text_key=None),
        # --- UnitedHealth Group pages missed by first JSON-LD pass ---
        dict(employer_id="uhg", source_job_id="104145366304",
             title="Maternal Child RN Care Manager - Remote in Western or Foot Hills of North Carolina",
             canonical_url="https://careers.unitedhealthgroup.com/job/104145366304/maternal-child-rn-care-manager-remote-in-western-or-foot-hills-of-north-carolina/",
             role_family="case_management", location="Raleigh, NC (remote in Western NC / Foothills)",
             stage="manual_review", code="field_travel_required",
             detail="Posting states the role works in the field and requires travel to visit members in their homes.",
             quote="In this role, you'll work in the field and coordinate the care needs for members in the local community.",
             text_key=("uhg", "104145366304")),
        dict(employer_id="uhg", source_job_id="103385456784",
             title="RN Care Manager - Remote in Columbus County, NC and Surrounding Areas",
             canonical_url="https://careers.unitedhealthgroup.com/job/103385456784/rn-care-manager-remote-in-columbus-county-nc-and-surrounding-areas/",
             role_family="case_management", location="Whiteville, NC (Columbus County and surrounding counties)",
             stage="manual_review", code="field_travel_required",
             detail="Posting requires ability to travel up to 25% within the assigned territory to meet members and providers.",
             quote="the ability to travel up to 25% within assigned territory to meet with members and providers",
             text_key=("uhg", "103385456784")),
        dict(employer_id="uhg", source_job_id="104053681200",
             title="RN Clinical Reviewer (CPC Coding Academy) - San Juan, PR - Remote",
             canonical_url="https://careers.unitedhealthgroup.com/job/104053681200/rn-clinical-reviewer-cpc-coding-academy-san-juan-pr-remote/",
             role_family="utilization_review", location="San Juan, Puerto Rico",
             stage="manual_review", code="remote_not_stated",
             detail="Remote status is ambiguous: posting requires 'Ability to observe an on-site work model', is restricted to San Juan, PR, and lists RN licensure as only one of several alternative coding credentials.",
             quote="Ability to observe an on-site work model",
             text_key=("uhg", "104053681200")),
        dict(employer_id="uhg", source_job_id="104651208048",
             title="Autism Care Advocate - ABA Utilization Management - Remote",
             canonical_url="https://careers.unitedhealthgroup.com/job/104651208048/autism-care-advocate-aba-utilization-management-remote/",
             role_family="utilization_review", location="Remote (Eden Prairie, MN listed)",
             stage="manual_review", code="license_excludes_rn",
             detail="Required credentials are an independent clinical mental health license, LBA, or BCBA; RN is not listed.",
             quote="Independent clinical mental health license (Social Worker, Counselor, Therapist, or Psychologist)",
             text_key=("uhg", "104651208048")),
        dict(employer_id="uhg", source_job_id="104486889264",
             title="LVN Service Coordinator - Telephonic Role - Remote TX",
             canonical_url="https://careers.unitedhealthgroup.com/job/104486889264/lvn-service-coordinator-telephonic-role-remote-tx/",
             role_family="case_management", location="Remote TX (Sugar Land, TX listed)",
             stage="manual_review", code="license_excludes_rn",
             detail="Requires an LPN/LVN license in Texas; RN is not accepted for this posting.",
             quote="Current, unrestricted LPN/LVN license in the state of Texas",
             text_key=("uhg", "104486889264")),
        dict(employer_id="uhg", source_job_id="104494808672",
             title="LVN Service Coordinator - Telephonic Role - Remote TX",
             canonical_url="https://careers.unitedhealthgroup.com/job/104494808672/lvn-service-coordinator-telephonic-role-remote-tx/",
             role_family="case_management", location="Remote TX (Sugar Land, TX listed)",
             stage="manual_review", code="license_excludes_rn",
             detail="Requires an LPN/LVN license in Texas; RN is not accepted for this posting (separate requisition from 104486889264).",
             quote="Current, unrestricted LPN/LVN license in the state of Texas",
             text_key=("uhg", "104494808672")),
        dict(employer_id="uhg", source_job_id="104441194976",
             title="Medical Director - Inpatient Clinical Review Physician - CA license preferred - Remote",
             canonical_url="https://careers.unitedhealthgroup.com/job/104441194976/medical-director-inpatient-clinical-review-physician-ca-license-preferred-remote/",
             role_family="utilization_review", location="Irvine, CA (Remote)",
             stage="manual_review", code="license_excludes_rn",
             detail="Physician (Medical Director) role; requires MD/DO degree and active medical license, not RN.",
             quote="MD or DO degree Active, unrestricted medical license", text_key=("uhg", "104441194976")),
        dict(employer_id="uhg", source_job_id="101002092144",
             title="Appeals M.D. - Radiation Oncology - Remote",
             canonical_url="https://careers.unitedhealthgroup.com/job/101002092144/appeals-md-radiation-oncology-remote/",
             role_family="utilization_review", location="Cypress, CA (Remote)",
             stage="manual_review", code="license_excludes_rn",
             detail="Physician (M.D.) appeals reviewer role; requires MD/DO and board certification, not RN.",
             quote="MD or DO with an active, unrestricted license", text_key=("uhg", "101002092144")),
        dict(employer_id="uhg", source_job_id="99185820832",
             title="Healthcare Manager, Payment Model Implementation (CMMI) - Remote",
             canonical_url="https://careers.unitedhealthgroup.com/job/99185820832/healthcare-manager-payment-model-implementation-cmmi-remote/",
             role_family="", location="Washington, DC (Remote)",
             stage="manual_review", code="non_licensed_role",
             detail="Non-clinical analytics/policy role; requires SQL, R, Python or SAS and federal health policy experience; no RN licensure requirement.",
             quote="6+ years of experience using SQL, R, Python, or SAS in a research, consulting, or business environment", text_key=("uhg", "99185820832")),
        dict(employer_id="uhg", source_job_id="104359931776",
             title="Appeals and Grievances Coordinator - Remote in TX - Kelsey Seybold",
             canonical_url="https://careers.unitedhealthgroup.com/job/104359931776/appeals-and-grievances-coordinator-remote-in-tx-kelsey-seybold/",
             role_family="", location="Pearland, TX (Remote in TX)",
             stage="manual_review", code="non_licensed_role",
             detail="Non-licensed appeals and grievances coordinator role; requires an associate or bachelor\u2019s degree, no RN license requirement.",
             quote="Associate or bachelor's Degree Medicare Advantage experience processing quality of care complaints", text_key=("uhg", "104359931776")),
        # --- Acentra / Newport pages re-parsed from cache ---
        dict(employer_id="acentra", source_job_id="9059",
             title="Clinical Reviewer", canonical_url="https://careers.acentra.com/jobs/9059?lang=en-us",
             role_family="utilization_review", location="UNAVAILABLE (US)",
             stage="manual_review", code="license_excludes_rn",
             detail="Requires a social work license issued by the Minnesota Board of Social Work (or eligible for MN licensure); RN is not listed.",
             quote="issued by the Minnesota Board of Social Work", text_key=("acentra", "9059")),
        dict(employer_id="acentra", source_job_id="6360",
             title="Medical Coder - Inpatient (DRG Reviewer)", canonical_url="https://careers.acentra.com/jobs/6360?lang=en-us",
             role_family="", location="UNAVAILABLE (US)",
             stage="manual_review", code="non_licensed_role",
             detail="Inpatient medical coding / DRG review role; coding credentials, no RN license requirement.",
             quote="Acentra Health is looking for a Medical Coder-Inpatient to join our growing team", text_key=("acentra", "6360")),
        dict(employer_id="acentra", source_job_id="6909",
             title="Project Manager, Senior", canonical_url="https://careers.acentra.com/jobs/6909?lang=en-us",
             role_family="", location="UNAVAILABLE (US)",
             stage="manual_review", code="non_licensed_role",
             detail="Senior project manager role; no RN license requirement.",
             quote="Acentra Health is looking for a Project Manager, Senior to join our growing team", text_key=("acentra", "6909")),
        dict(employer_id="acentra", source_job_id="6228",
             title="Test Automation Engineer, Senior", canonical_url="https://careers.acentra.com/jobs/6228?lang=en-us",
             role_family="", location="UNAVAILABLE (US)",
             stage="manual_review", code="non_licensed_role",
             detail="Software test automation engineering role; no RN license requirement.",
             quote="Acentra Health is looking for a Test Automation Engineer, Senior to join our growing team", text_key=("acentra", "6228")),
        dict(employer_id="newport", source_job_id="21070",
             title="Social Worker - Inpatient", canonical_url="https://careers.newporthealthcare.com/jobs/21070?lang=en-us",
             role_family="", location="Brooklyn Park, MN (onsite inpatient)",
             stage="manual_review", code="license_excludes_rn",
             detail="Inpatient social worker at a psychiatric hospital; requires Minnesota social work licensure (LGSW required, LICSW preferred), onsite.",
             quote="Requires licensure in the State of Minnesota, LGSW required", text_key=("newport", "21070")),
        # --- Other ATS boards ---
        dict(employer_id="oscar", source_job_id="8379997",
             title="Behavioral Health Care Manager - VUC (5x8) 11a-7p",
             canonical_url="https://www.oscarhealth.com/careers/jobs/8379997",
             role_family="case_management", location="Remote",
             stage="board_screening", code="license_excludes_rn",
             detail="Requires a behavioral health license (LMSW/LCSW, PhD/PsyD, LMFT, LPC/MHC); RN is not listed.",
             quote="Behavioral Health Care Manager is a licensed mental health professional",
             text_key=("board", "greenhouse__oscar", "8379997")),
        dict(employer_id="oscar", source_job_id="8380019",
             title="Bilingual Behavioral Health Care Manager",
             canonical_url="https://www.oscarhealth.com/careers/jobs/8380019",
             role_family="case_management", location="Remote",
             stage="board_screening", code="license_excludes_rn",
             detail="Requires a behavioral health license (LMSW/LCSW, PhD/PsyD, LMFT, LPC/MHC); RN is not listed.",
             quote="Behavioral Health Care Manager is a licensed mental health professional",
             text_key=("board", "greenhouse__oscar", "8380019")),
        dict(employer_id="oscar", source_job_id="8470894",
             title="Associate Medical Director, Utilization Review",
             canonical_url="https://www.oscarhealth.com/careers/jobs/8470894",
             role_family="utilization_review", location="New York, NY",
             stage="board_screening", code="license_excludes_rn",
             detail="Physician reviewer leadership role; not an RN position.",
             quote="Associate Medical Director to join our Physician Reviewer team",
             text_key=("board", "greenhouse__oscar", "8470894")),
        dict(employer_id="oscar", source_job_id="8304945",
             title="Physician Reviewer - Utilization Management",
             canonical_url="https://www.oscarhealth.com/careers/jobs/8304945",
             role_family="utilization_review", location="New York, NY",
             stage="board_screening", code="license_excludes_rn",
             detail="Physician reviewer role; not an RN position.",
             quote="We're hiring a Physician Reviewer to join our Utilization Management team",
             text_key=("board", "greenhouse__oscar", "8304945")),
        dict(employer_id="oscar", source_job_id="8178715",
             title="Clinical Pharmacist Supervisor - Prior Authorization",
             canonical_url="https://www.oscarhealth.com/careers/jobs/8178715",
             role_family="utilization_review", location="New York, NY",
             stage="board_screening", code="license_excludes_rn",
             detail="Pharmacist supervisor role; not an RN position.",
             quote="Clinical Pharmacist Supervisor - Prior Authorization",
             text_key=("board", "greenhouse__oscar", "8178715")),
        dict(employer_id="cloverhealth", source_job_id="8355493",
             title="Lead Medical Director, Utilization Management",
             canonical_url="https://job-boards.greenhouse.io/cloverhealth/jobs/8355493",
             role_family="utilization_review", location="Remote - USA",
             stage="board_screening", code="license_excludes_rn",
             detail="Requires MD or DO degree and active medical license; not an RN position.",
             quote="You have an MD or DO degree and an active, unrestricted medical license.",
             text_key=("board", "greenhouse__cloverhealth", "8355493")),
        dict(employer_id="cloverhealth", source_job_id="8469696",
             title="Medical Director, Utilization Management (Inpatient)",
             canonical_url="https://job-boards.greenhouse.io/cloverhealth/jobs/8469696",
             role_family="utilization_review", location="Remote - USA",
             stage="board_screening", code="license_excludes_rn",
             detail="Requires MD or DO degree and board certification; not an RN position.",
             quote="You have an MD or DO degree.",
             text_key=("board", "greenhouse__cloverhealth", "8469696")),
        dict(employer_id="cloverhealth", source_job_id="8469843",
             title="Medical Director, Utilization Management (Outpatient)",
             canonical_url="https://job-boards.greenhouse.io/cloverhealth/jobs/8469843",
             role_family="utilization_review", location="Remote - USA",
             stage="board_screening", code="license_excludes_rn",
             detail="Requires MD or DO degree and board certification; not an RN position.",
             quote="You have an MD or DO degree.",
             text_key=("board", "greenhouse__cloverhealth", "8469843")),
        dict(employer_id="aledade", source_job_id="89f54de8-c80a-412e-b37d-123ab7b372d1",
             title="Care Manager, Remote in Maryland",
             canonical_url="https://jobs.lever.co/aledade/89f54de8-c80a-412e-b37d-123ab7b372d1",
             role_family="case_management", location="Bethesda, MD (primarily remote)",
             stage="board_screening", code="hybrid_role",
             detail="Posting states the role is only 'primarily' remote and in-person practice check-ins are essential.",
             quote="This is primarily a remote role, though in-person practice check-ins are essential.",
             text_key=("board", "lever-raw__aledade", "89f54de8-c80a-412e-b37d-123ab7b372d1")),
    ]
