# -*- coding: utf-8 -*-
"""Sprint 2A deterministic auto-annotator for pending job records.

Design:
  * Reuses the pending_review classification approach: unambiguous conflicts
    (non-RN primary credential, field / home-health / hospice / onsite-address
    roles with no remote signal) are auto-excluded as ``rejected``; records with
    an explicit remote signal are candidates for deterministic evidence-driven
    annotation.
  * Annotations are extracted ONLY from the freshly fetched official/apply
    evidence: every quote is a verbatim substring of the fresh current text,
    compact_rule / compact_preferred come straight from
    ``verify.classify_compact()`` and residence rules from ``residence.parse_residence()``.
  * The final verdict ALWAYS comes from the unmodified
    ``verify.evaluate_bundle()`` fail-closed 12-check gate. Annotations are
    written and the record becomes ``verified`` only when all 12 checks pass.
    Anything unclear stays ``pending`` with the exact pending reason codes; an
    explicit closed posting becomes ``closed``/``expired``; a hybrid/onsite
    conflict becomes ``rejected``.
  * Single-run fairness: candidates are picked round-robin across employers,
    favouring employers with fewer verified roles and the telephone_triage /
    utilization_review families. A soft concentration guard pauses any employer
    that already has >= 10 verified roles once one more would push its share
    above 38% of all verified roles.
"""
import html
import inspect
import json
import os
import re
import threading

from . import config, models, residence as residence_mod, sources as src_mod, store as store_mod, verify

ANNOTATION_METHOD = "deterministic_auto_annotation_v1"
CONCENTRATION_MIN_VERIFIED = 10
CONCENTRATION_CAP_SHARE = 0.38
PREFERRED_ROLE_FAMILIES = ("telephone_triage", "utilization_review")

REMOTE_SIGNAL_RE = re.compile(
    r"\b(remote|remotely|work from home|work at home|working at home|wfh|telecommut\w*|"
    r"virtual|virtually|telehealth|telephonic)\b", re.I)
RN_TITLE_RE = re.compile(r"\b(rn|registered nurse)\b", re.I)
NON_RN_CREDENTIAL_RE = re.compile(
    r"\b(nurse practitioner|aprn|arnp|fnp|pmhnp|agnp|crna|nurse anesthetist|"
    r"physician assistant|pa-c|lpn|lvn|licensed practical nurse|licensed vocational nurse|"
    r"medical doctor|physician|\bmd\b|\bdo\b|lcsw|lmsw|lmhc|lpc|therapist|counselor|"
    r"psychologist|pharmacist|sales)\b", re.I)
FIELD_RE = re.compile(r"\bfield\b", re.I)
HOME_CARE_RE = re.compile(r"\b(home[\s-]?health|hospice)\b", re.I)
ONSITE_ADDR_RE = re.compile(
    r"\d{2,}\s+[A-Za-z0-9 .]+?\b(street|st|avenue|ave|road|rd|boulevard|blvd|drive|dr|"
    r"lane|ln|way|highway|hwy|parkway|pkwy|suite|ste)\b", re.I)

RESIDENCE_STRONG_RE = re.compile(
    r"\b(?:must|required\s+to|need\s+to|needs\s+to|have\s+to)\s+(?:reside|live|be\s+located|be\s+based)\s+(?:in|within)\b|"
    r"\b(?:reside|live)\s+in\s+(?:a\s+|an\s+|the\s+|one\s+of\s+the\s+)?(?:compact|nlc|enlc|multistate)\b|"
    r"\bresidents?\s+of\b[^.]{0,80}\b(?:only|required|must)\b|"
    r"\b(?:eligible|open)\s+to\s+residents?\s+of\b|"
    r"\ball\s+(?:u\.?s\.?\s+|united\s+states\s+)?states?\s+except\b|"
    r"\bstates?\s+except\b|"
    r"\bmust\s+live\s+in\b|"
    r"\b(?:open|eligible)\s+to\s+candidates?\s+who\s+reside\s+in\b|"
    r"\bcandidates?\s+who\s+reside\s+in\b|"
    r"\brequired\s+to\s+reside\s+in\b|"
    r"\b(?:can'?t|cannot|can\u2019t|may\s+not)\s+(?:live|reside)\s+in\b|"
    r"\breside\s+in\s+a\s+(?:nlc\s+|enlc\s+)?compact\s+state\b|"
    r"\brequir(?:ing|es?)\s+(?:[a-z][a-z.]*\s+){0,2}residency\b|"
    r"\brequir(?:ing|es?)\s+residency\s+in\b|"
    r"\bresidency\s+in\s+(?:the\s+state\s+of\s+)?[a-z]|"
    r"\bresidency\s+(?:is\s+)?required\b|"
    r"\b(?:[a-z][a-z.]+\s+){1,2}residency\s+(?:is\s+)?required\b|"
    r"\b(?:looking\s+for\s+)?applicants?\s+who\s+reside\s+in\b",
    re.I)
RESIDENCE_SOFT_RE = re.compile(
    r"\b(?:prefer(?:red|s|ably)?|desired|bonus|nice\s+to\s+have|a\s+plus|encouraged|optional|may|might|ideally)\b"
    r"[^.]{0,40}\b(?:reside|residing|live|living|relocate)\b|"
    r"\b(?:reside|residing|live|living)\b[^.]{0,40}\b(?:is|are)\s+(?:preferred|desired|a\s+plus)\b|"
    r"\bability\s+to\s+relocate\b|\bpreferred\s+to\s+(?:reside|live)\b|"
    r"\bprefer\s+candidates?\s+who\s+(?:reside|live)\b", re.I)
COMPACT_STATE_CLAUSE_RE = re.compile(
    r"\b(?:must\s+)?(?:reside|live)\s+in\s+(?:an?\s+)?(?:nlc\s+|enlc\s+)?compact\s+state\b", re.I)
COMPACT_EXCLUDE_RE = re.compile(
    r"\b(?:can'?t|cannot|can\u2019t|may\s+not|not\s+able\s+to)\s+(?:live|reside)\s+in\s+"
    r"([A-Z]{2}|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b")

# Block-level clause splitting / section isolation (Sprint 2A-fix)
CLAUSE_MIN_LEN = 12
CLAUSE_MAX_LEN = 450
BLOCK_BREAK_RE = re.compile(
    r"</?(?:p|div|li|ul|ol|h[1-6]|tr|td|th|br|hr|section|article|blockquote|table|thead|tbody)\b[^>]*>",
    re.I)
PREF_HEAD_RE = re.compile(
    r"^\s*(?:[-*\u2022\d.)]+\s*)?"
    r"(preferred\s+qualifications?|preferred|desired(?:\s+qualifications?)?|bonus\s+points?|nice\s+to\s+have)"
    r"\s*:?\s*(.*)$", re.I)
EXIT_HEAD_RE = re.compile(
    r"^\s*(?:[-*\u2022\d.)]+\s*)?"
    r"(?P<head>required\s+qualifications?|required|minimum\s+qualifications?|minimum\s+requirements?|minimum|"
    r"additional\s+information|"
    r"location|schedule|duties|responsibilities|about|benefits|requirements|qualifications|"
    r"workstyle|training|basic\s+qualifications)"
    # A heading word only resets the section when it is followed by a colon, a
    # capitalised/digit content start ("Required Current State RN ..."), or the
    # end of line; "Minimum of 3 years ..." is prose, not a heading.
    r"(?:\s*:\s*(?P<rem>.*)|\s*$|\s+(?=(?-i:[A-Z0-9]))(?P<rem2>.*))", re.I)
STRONG_HEAD_SPLIT_RE = re.compile(
    r"(?=(?:Preferred\s+Qualifications|Required\s+Qualifications|Minimum\s+Qualifications|"
    r"Minimum\s+Requirements|Additional\s+Information)\b)", re.I)

# Full-text conflict guards
HYBRID_BOILERPLATE_EXTRA_RE = re.compile(
    r"to\s+ensure\s+home\s+or\s+hybrid\s+home/office\s+employees|"
    r"self-provided\s+internet\s+service\s+of\s+home\s+or\s+hybrid\s+home/office\s+employees|"
    r"home\s+or\s+hybrid\s+home/office\s+employees", re.I)
HYBRID_PHRASE_RE = re.compile(
    r"\bhybrid\s+workforce\s+strategy\b|\bpolicy\s+on\s+hybrid\s*/\s*virtual\s+work\b|"
    r"\bcommuting\s+distance\b|"
    r"\bexpectations?\s+for\s+time\s+onsite\b|"
    r"\b(?:required\s+)?in[- ]person\s+training(?:\s+sessions?)?\b", re.I)
# JSON key/value pairs inside embedded page state (not natural-language prose).
_JSON_KV_RE = re.compile(r'"[A-Za-z_][A-Za-z0-9_ -]{0,40}"\s*:\s*"(?:[^"\\]|\\.)*"')
OFFSHORE_RE = re.compile(
    r"\bregistered\s+indian\s+nurse\b|\bhyderabad\b|\bbengaluru\b|\bbangalore\b|\bmumbai\b|"
    r"\bpune\b|\bchennai\b|\bgurgaon\b|\bnoida\b|\boffice\s+in\s+india\b|\bbased\s+in\s+india\b|"
    r"\blocated\s+in\s+india\b|\bphilippines\b|\bmanila\b|\bcebu\b|\boutside\s+the\s+united\s+states\b|"
    r"\bcanada\s+only\b|\bunited\s+kingdom\s+only\b", re.I)
DRIVING_TRAVEL_RE = re.compile(
    r"\btravel[^.]{0,50}(?:up\s+to\s+)?(?:25|30|40|50|60|75|80|100)\s*%|"
    r"\btravel[^.]{0,40}\bof\s+the\s+day\b", re.I)
# Sprint 2A-hotfix2: explicit field-responsibility / face-to-face / high-travel
# hard guards (independent of driver's license wording).
FIELD_TRAVEL_HARD_RE = re.compile(
    r"\bwith\s+field\s+responsibilities\b|"
    r"\bfield[\s-]*based\s+travel\b|"
    r"\bfield\s+visits?\s+(?:may\s+)?take\s+place\b|"
    r"\bface[\s-]*to[\s-]*face\s+(?:member|patient|enrollee|client)\s+(?:visits?|assessments?|meetings?)\b|"
    r"\btravel\s+for\s+(?:face[\s-]*to[\s-]*face\s+)?(?:member|patient|enrollee|client)\s+visits?\b",
    re.I)
LOW_TRAVEL_PCT_RE = re.compile(
    r"\bless\s+than\s+25\s*%|"
    r"\bup\s+to\s+(?:10|15|20)\s*%|"
    r"\b0\s*%\s*(?:-|to)\s*(?:10|15|20|24|25)\s*%", re.I)
# Plan-specific conditional note lines, e.g. "For YouthCare Illinois plan only: ...".
PLAN_CONDITIONAL_HEAD_RE = re.compile(r"^\s*For\s+.+?\s+(?:plan\s+)?only\s*:", re.I)
# Generic bottom-of-posting license template that must not downgrade explicit
# compact mandates or explicit single non-active-NLC state license requirements.
GENERIC_STATE_LICENSE_TEMPLATE_RE = re.compile(
    r"\bstate\s+licens(?:e|ure)\s+and/or\s+compact\s+state\s+licens(?:e|ure)\b", re.I)
COMPACT_MANDATE_RE = re.compile(
    r"\b(?:requires?|requiring|must\s+(?:have|hold|possess)|shall\s+(?:have|hold)|"
    r"required\s+to\s+(?:have|hold)|needs?\s+to\s+(?:have|hold))\b[^.;]{0,60}"
    r"\b(?:compact|multistate|multi-state|\bnlc\b|\benlc\b)\b[^.;]{0,45}"
    r"\b(?:licen[sc]e|licensure)\b|"
    r"\b(?:compact|multistate|multi-state|\bnlc\b|\benlc\b)\s+"
    r"(?:registered\s+nurse\s*(?:\(\s*rn\s*\))?\s*|rn\s+|r\.n\.\s+|nursing\s+)?"
    r"(?:licen[sc]e|licensure)\s+(?:is\s+)?required\b", re.I)
DRIVER_LICENSE_RE = re.compile(
    r"\bdriver['\u2019]?s?\s+licen[sc]e\b|\bvalid\s+state\s+driver\b", re.I)
PERSONAL_VEHICLE_RE = re.compile(
    r"\bpersonal\s+vehicle\b|\bauto\s+insurance\b|\bvehicle\s+liability\s+insurance\b", re.I)
# Sprint 2A VPS hotfix: field / face-to-face / TB-screening / MVR driving guards.
FIELD_TITLE_EXEMPT_RE = re.compile(r"\b(?:in\s+the\s+field\s+of|related\s+field|field\s+of\s+study)\b", re.I)
DRIVING_EXTRA_RE = re.compile(
    r"\bmotor\s+vehicle\s+record\b|\bmvr\b|\bfrequent\s+travel\b|"
    r"\bface[\s-]*to[\s-]*face\b", re.I)
FACE_TO_FACE_OR_TB_RE = re.compile(
    r"\bperforms?\s+(?:telephonic\s+and\s+)?face[\s-]*to[\s-]*face\s+"
    r"(?:assessments?|visits?|interactions?|evaluations?)\b|"
    r"\bface[\s-]*to[\s-]*face\s+(?:interactions?|assessments?|visits?|meetings?)\s+"
    r"(?:with\s+)?(?:injured\s+workers?|members?|patients?|enrollees?|clients?)\b|"
    r"\brole\s+is\s+considered\s+member[\s-]*facing\b|"
    r"\b(?:tuberculosis|tb)\s*(?:\(\s*tb\s*\))?\s*screening\s+program\b|"
    r"\brequired\s+to\s+be\s+screened\s+for\s+(?:tb|tuberculosis)\b|"
    # Wave 1 #04: telephonic/in-person member contact, home visits and scheduled
    # in-person meetings/training/commuting requirements are not fully remote.
    r"\b(?:telephonically|telephone|by\s+phone)\s+or\s+in[\s-]?person\b|"
    r"\bin[\s-]?person\s+(?:visits?|meetings?|assessments?|evaluations?|"
    r"encounters?|interactions?|appointments?|training(?:\s+sessions?)?)\b|"
    r"\bin[\s-]?person\b[^.;]{0,80}\b(?:meet(?:ing)?s?|visit(?:s|ing)?|"
    r"assess(?:ment)?s?|evaluat(?:e|ions?)|interact(?:s|ions?)?|counsel(?:ing)?)\b"
    r"[^.;]{0,80}\b(?:members?|clients?|patients?|enrollees?)\b|"
    r"\b(?:members?|clients?|patients?|enrollees?)\b[^.;]{0,80}\bin[\s-]?person\b"
    r"[^.;]{0,60}\b(?:visits?|meetings?|assessments?|evaluations?|interactions?)\b|"
    r"\bmeet\s+(?:with\s+)?(?:members?|clients?|patients?|enrollees?)"
    r"(?:\s*/\s*(?:members?|clients?|patients?|enrollees?))?\s+"
    r"(?:in|at)\s+(?:their\s+)?(?:homes?|worksites?|"
    r"physician['\u2019]?s?\s+offices?|doctor['\u2019]?s?\s+offices?)\b", re.I)
# Sprint 2A VPS hotfix: generic "Office-Based or Remote Position" template wording.
GENERIC_OFFICE_REMOTE_TEMPLATE_RE = re.compile(
    r"\boffice[\s-]*based\s+or\s+remote\b", re.I)
# Sprint 2A VPS hotfix: RN only mentioned as preferred / desired / a plus.
RN_PREF_AFTER_RE = re.compile(
    r"\b(?:registered\s+nurse(?:\s*\(\s*rn\s*\))?|rn)\b([^.;]{0,60}?)"
    r"\b(?:preferred|desired|a\s+plus|nice\s+to\s+have|bonus)\b", re.I)
RN_PREF_BEFORE_RE = re.compile(
    r"\b(?:preferred|desired|a\s+plus)\b[^.;]{0,25}?\b(?:registered\s+nurse|rn)\b", re.I)
RN_REQ_BETWEEN_RE = re.compile(
    r"\b(?:required|requires?|must|shall|need(?:s|ed)?|hold|holds|active|current|"
    r"unrestricted|licensed)\b", re.I)
RN_OTHER_PREF_TARGET_RE = re.compile(
    r"\b(?:compact|multistate|multi-state|\bnlc\b|\benlc\b|state\s+licen[sc]e)\b", re.I)
REMOTE_BANNED_RE = re.compile(
    r"\b(?:salary|salaries|pay\s+range|base\s+pay|pay\s+transparency|compensation|wages?|"
    r"stipend|reimbursement|allowance)\b|"
    r"\bworking\s+in\s+person\s+or\s+virtually\b|\bacross\s+remote\s+teams\b", re.I)
REMOTE_EXPLICIT_RE = re.compile(
    r"\b(?:fully\s+remote|100\s*%\s*remote|100\s+percent\s+remote|completely\s+remote|"
    r"work\s+from\s+home|work\s+at\s+home|working\s+at\s+home|remote\s+position|remote\s+role|"
    r"remote\s+work\s+in\s+the\s+united\s+states|this\s+is\s+a\s+remote\s+position)\b", re.I)
WEEKEND_TITLE_RE = re.compile(
    r"\bweekends?\b|\bsunday\s*(?:-|\u2013|\u2014|to|through)\s*thursday\b|"
    r"\btuesday\s*(?:-|\u2013|\u2014|to|through)\s*saturday\b", re.I)
WEEKEND_NEGATED_RE = re.compile(
    r"\b(?:no|not|never|without|except(?:\s+for)?|excluding)\s+"
    r"(?:work(?:ing)?\s+(?:on\s+)?)?(?:weekends?|saturdays?|sundays?)\b"
    r"(?:(?:\s*[,/&]\s*|\s+(?:or|and|nor)\s+)(?:weekends?|saturdays?|sundays?)\b)*|"
    r"\bnot\s+required\s+to\s+work\s+(?:on\s+)?(?:weekends?|saturdays?|sundays?)\b"
    r"(?:(?:\s*[,/&]\s*|\s+(?:or|and)\s+)(?:weekends?|saturdays?|sundays?)\b)*|"
    r"\b(?:off|closed)\s+(?:on\s+)?(?:weekends?|saturdays?|sundays?)\b"
    r"(?:(?:\s*[,/&]\s*|\s+(?:or|and)\s+)(?:weekends?|saturdays?|sundays?)\b)*|"
    r"\b(?:weekends?|saturdays?|sundays?)"
    r"(?:\s*[,/&]\s*(?:weekends?|saturdays?|sundays?))*\s+"
    r"(?:off|not\s+required|are\s+not\s+required|optional)\b|"
    r"\bmonday\s*(?:-|\u2013|\u2014|to|through)\s*friday\b|\bmon\.?\s*-\s*fri\.?\b|"
    r"\bweekdays?\s+only\b", re.I)
WEEKEND_EXTRA_REQ_RE = re.compile(
    r"\bweekends?\s+as\s+needed\b|\bweekends?\s+(?:required|may\s+be\s+required)\b|"
    r"\bsaturday\b[^.]{0,45}\bsunday\b|\bsunday\b[^.]{0,45}\bsaturday\b", re.I)
# Wave 1 #03: conditional / occasional / on-call weekend requirements must win
# over a "Monday-Friday" schedule phrase (never explicitly_free).
WEEKEND_CONDITIONAL_REQ_RE = re.compile(
    r"\bwith\s+some\s+weekends?\b|"
    r"\bsome\s+weekends?\b|"
    r"\b(?:occasional|periodic|infrequent|intermittent|rotating|possible)\s+weekends?\b|"
    r"\bon[- ]call\s+weekends?\b|\bweekends?\s+on[- ]call\b|"
    r"\bweekends?\s+(?:depending\s+on|based\s+on)\s+business\s+needs?\b|"
    r"\bweekends?\s+(?:depending\s+on|based\s+on)\s+(?:the\s+)?business\b|"
    r"\bweekends?\s+as\s+(?:business\s+needs?\s+require|required|needed)\b|"
    r"\bweekends?\s+(?:when|if)\s+needed\b|"
    r"\b(?:may|might|could)\s+(?:require|include|need|work)\s+"
    r"(?:some\s+|occasional\s+|possible\s+)?weekends?\b|"
    r"\bpossible\s+weekends?\b", re.I)

# Wave 1.1: negated in-person phrasing ("No in-person visits required",
# "not required to attend in-person training") is not a field/hybrid requirement.
IN_PERSON_NEGATED_RE = re.compile(
    r"\b(?:no|not|never|zero|without|none)\s+(?:any\s+)?(?:required\s+)?in[\s-]?person\s+"
    r"(?:visits?|meetings?|assessments?|evaluations?|encounters?|interactions?|"
    r"appointments?|training(?:\s+sessions?)?)\b|"
    r"\bnot\s+required\s+to\s+(?:attend|complete|conduct|perform)\s+in[\s-]?person\b|"
    r"\b(?:does|do|will|would|is|are)\s+not\s+(?:require|need)\s+(?:any\s+)?in[\s-]?person\b|"
    r"\bin[\s-]?person\s+(?:visits?|meetings?|assessments?|evaluations?|encounters?|"
    r"interactions?|appointments?|training(?:\s+sessions?)?)\s+(?:are|is)\s+not\s+required\b",
    re.I)
WEEKEND_FREE_RE = re.compile(
    r"\b(?:no|off|closed)\s+(?:on\s+)?(?:weekends?|evenings?|saturdays?|sundays?)\b"
    r"(?:(?:\s*[,/&]\s*|\s+(?:or|and)\s+)(?:weekends?|saturdays?|sundays?)\b)*|"
    r"\bnot\s+required\s+to\s+work\s+(?:on\s+)?(?:weekends?|saturdays?|sundays?)\b"
    r"(?:(?:\s*[,/&]\s*|\s+(?:or|and)\s+)(?:weekends?|saturdays?|sundays?)\b)*|"
    r"\b(?:weekends?|saturdays?|sundays?)"
    r"(?:\s*[,/&]\s*(?:weekends?|saturdays?|sundays?))*\s+(?:off|not\s+required)\b|"
    r"\bmonday\s*(?:-|\u2013|\u2014|to|through)\s*friday\b|\bmon\.?\s*-\s*fri\.?\b|"
    r"\bweekdays?\s+only\b", re.I)
WEEKEND_REQ_RE = re.compile(
    r"rotating weekend|weekend\s+(?:rotation|coverage|shift|availability|commitment)|"
    r"\binclude[s]?\s+(?:rotating\s+)?weekends?|\bweekends?\s+(?:are\s+)?required|"
    r"every\s+(?:other\s+)?weekend|must\s+be\s+available[^.]{0,40}weekend|"
    r"holidays?\s*(?:and|&|/)\s*weekends?|weekends?\s*(?:and|&|/)\s*holidays?|"
    r"weekends?\s+may\s+be\s+required|"
    r"\btuesday\s*(?:-|\u2013|\u2014|to|through)\s*saturday\b|"
    r"\bsunday\s*(?:-|\u2013|\u2014|to|through)\s*thursday\b|"
    r"\bwork(?:ing|s)?\s+(?:on\s+)?(?:saturdays?|sundays?)\b|"
    r"\bavailable[^.]{0,40}(?:saturdays?|sundays?)\b|"
    r"\b(?:saturdays?|sundays?)\s+(?:shifts?|schedule|hours|coverage|rotation|required|availability)\b|"
    r"\binclude[s]?\s+(?:saturdays?|sundays?)\b|"
    r"\bevery\s+(?:other\s+)?(?:saturday|sunday)\b", re.I)
SALARY_LABEL_RE = re.compile(
    r"\b(?:pay\s+range|salary(?:\s+range)?|compensation(?:\s+range)?|base\s+pay|"
    r"pay\s+rate|rate\s+of\s+pay)\s*:", re.I)
NON_SALARY_LABEL_RE = re.compile(
    r"\b(?:licen[sc]e(?:\s*/\s*certification)?|certifications?|qualifications?|"
    r"requirements?|benefits?|schedule|shift|location|travel)\s*:", re.I)
NON_SALARY_SEGMENT_START_RE = re.compile(
    r"^\s*(?:licen[sc]e(?:\s*/\s*certification)?|certifications?|qualifications?|"
    r"requirements?|benefits?|schedule|shift|location|travel)\s*:", re.I)
SALARY_SPLIT_LABEL_RE = re.compile(
    r"\s*(?=\b(?:Pay\s+Range|Salary(?:\s+Range)?|Compensation(?:\s+Range)?|"
    r"Base\s+Pay|Pay\s+Rate|Licen[sc]e(?:\s*/\s*Certification)?|Certifications?|"
    r"Qualifications?|Requirements?)\s*:)", re.I)
SALARY_AMOUNT_RE = re.compile(
    r"\$\s?\d[\d,.]*(?:\s*(?:-|\u2013|\u2014|to)\s*\$?\s?\d[\d,.]*)?\s*"
    r"(?:per\s+hour|/\s*hour|/\s*hr\b|hourly|per\s+year|/\s*year|annually|"
    r"a\s+year|per\s+week|/\s*week)?", re.I)
SALARY_UNIT_RE = re.compile(
    r"hour|hourly|/\s*hr|salary|annually|per\s+year|/\s*year|a\s+year|"
    r"per\s+week|/\s*week|pay\s+range|compensation", re.I)
# Short label allowed immediately before the dollar amount (never a preceding
# sentence fragment such as "knowledge, experience, ..." or "events.").
SALARY_PREFIX_RE = re.compile(
    r"(?:(?:the\s+)?(?:typical\s+)?pay\s+range(?:\s+for\s+this\s+role)?(?:\s+is)?\s*:?|"
    r"(?:the\s+)?base\s+pay(?:\s+for\s+this\s+role)?(?:\s+is)?\s*:?|"
    r"pay\s+rate\s*:?|pay\s+transparency\s*:?|"
    r"compensation(?:\s+range)?\s*:?|salary(?:\s+range)?\s*:?|"
    r"rate\s+of\s+pay\s*:?)\s*$", re.I)
# Salary amount + range + optional currency/period suffix; matched standalone so
# trailing company blurbs, bonus notes or benefit paragraphs are never absorbed.
_SALARY_UNIT_FRAG = (
    r"(?:per\s+(?:hour|year|week|month)|an?\s+(?:hour|year|week)|"
    r"/\s*(?:hr|hour|yr|year|wk|week)|hourly|annually|yearly|monthly|weekly|USD)")
# Wave 1 #6: allow an optional unit after the first amount before a range
# separator, e.g. "$38.50/hr - $45.00/hr" / "$38.50 per hour to $45.00 per hour".
SALARY_CORE_RE = re.compile(
    r"(?:(?:USD\s+)?\$\s?\d[\d,.]*(?:\s*[Kk])?"
    r"(?:\s*" + _SALARY_UNIT_FRAG + r"\b)?"
    r"(?:\s*(?:-|\u2013|\u2014|to)\s*(?:USD\s+)?\$?\s?\d[\d,.]*(?:\s*[Kk])?"
    r"(?:\s*" + _SALARY_UNIT_FRAG + r"\b)?)?"
    r"|\bUSD\s+\d[\d,.]*(?:\s*[Kk])?"
    r"(?:\s*" + _SALARY_UNIT_FRAG + r"\b)?"
    r"(?:\s*(?:-|\u2013|\u2014|to)\s*(?:USD\s+)?\$?\s?\d[\d,.]*(?:\s*[Kk])?"
    r"(?:\s*" + _SALARY_UNIT_FRAG + r"\b)?)?)"
    r"(?P<unit>\s*" + _SALARY_UNIT_FRAG + r"\b)?", re.I)
TIMEZONE_RE = re.compile(
    r"\b(Eastern|Central|Mountain|Pacific|Alaska|Hawaii)\s*"
    r"(?:Standard\s+|Daylight\s+)?(?:Time|Time\s+Zone|TZ)?\b", re.I)
TZ_EXPLICIT_RE = re.compile(
    r"\b(Eastern|Central|Mountain|Pacific|Alaska|Hawaii)\s*"
    r"(?:Standard\s+|Daylight\s+)?(?:Time|Time\s+Zone|TZ)\b", re.I)
TZ_SHIFT_ABBREV_RE = re.compile(
    r"\b(?:\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?)|\d{1,2}:\d{2})"
    r"(?:\s*(?:[-\u2013\u2014]|to)\s*\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?)?)?\s+"
    r"(EST|EDT|CST|CDT|MST|MDT|PST|PDT|ET|CT|MT|PT)\b"
    r"|\b(EST|EDT|CST|CDT|MST|MDT|PST|PDT)\b")
TZ_ABBREV_TO_NAME = {
    "EST": "Eastern Time", "EDT": "Eastern Time", "ET": "Eastern Time",
    "CST": "Central Time", "CDT": "Central Time", "CT": "Central Time",
    "MST": "Mountain Time", "MDT": "Mountain Time", "MT": "Mountain Time",
    "PST": "Pacific Time", "PDT": "Pacific Time", "PT": "Pacific Time",
}


def sentences(text):
    t = verify.norm(text)
    if not t:
        return []
    parts = re.split(r"(?<=[.!?])\s+", t)
    out = []
    for p in parts:
        s = p.strip(" -;\u2022*")
        # Long bullet blocks (no sentence punctuation between list items) must
        # stay eligible: license/qualification clauses often live inside them.
        if 12 <= len(s) <= 3000 and s not in out:
            out.append(s)
    return out


# ---------------------------------------------------------------------------
# Block-level clause extraction with Required / Preferred section isolation
# ---------------------------------------------------------------------------
def _decode_block_html(raw):
    """HTML (or escaped JSON string) -> non-empty block-level text lines."""
    b = re.sub(r"<style\b.*?</style>", " ", raw or "", flags=re.S | re.I)
    b = re.sub(r"<(noscript|template)\b.*?</\1>", " ", b, flags=re.S | re.I)
    # Site chrome (mega-menu country lists, nav, footers) is never job evidence.
    # Script bodies are kept: legacy Phenom pages carry the job description there.
    for tag in ("header", "nav", "footer"):
        b = re.sub(r"<" + tag + r"\b.*?</" + tag + r">", " ", b, flags=re.S | re.I)
    b = re.sub(r"</?script\b[^>]*>", " ", b, flags=re.I)
    b = verify.decode_escapes(b)
    for _ in range(2):
        b = html.unescape(b)
    b = BLOCK_BREAK_RE.sub("\n", b)
    b = re.sub(r"<[^>]+>", " ", b)
    out = []
    for ln in b.split("\n"):
        n = verify.norm(ln)
        if n:
            out.append(n)
    return out


def _is_heading_line(line):
    """Standalone section heading line (e.g. 'Required', 'Preferred', 'Minimum')."""
    s = (line or "").strip()
    if not s:
        return False
    m = PREF_HEAD_RE.match(s)
    if m and not (m.group(2) or "").strip():
        return True
    m = EXIT_HEAD_RE.match(s)
    if m:
        gd = m.groupdict()
        rest = gd.get("rem") if gd.get("rem") is not None else gd.get("rem2")
        if not (rest or "").strip():
            return True
    return False


def _is_label_line(line):
    """A short heading/label line (colon-terminated or ALL-CAPS) that owns the next value."""
    s = (line or "").strip()
    if not s:
        return False
    if s.endswith(":"):
        return True
    letters = [ch for ch in s if ch.isalpha()]
    return bool(letters) and s.isupper() and len(s) <= 60


def _merge_short_lines(lines):
    """Attach sub-minimum fragment lines to their label or next clause.

    HTML blocks split labels and values across separate lines
    ("Pay Range Minimum:" / "$72,700.00", "Minimum" / "of 3 years ...") and the
    min-length filter would otherwise drop the values. Merged text stays a
    verbatim substring of the normalized current_text (adjacent DOM text).
    Standalone section-heading lines are never merged: split_clauses toggles
    required/preferred section state on them.
    """
    out = []
    pending = ""
    for idx, ln in enumerate(lines):
        nxt = lines[idx + 1] if idx + 1 < len(lines) else ""
        # "Minimum" / "of 3 years ..." is a split sentence, not a heading.
        split_label = len(ln) < CLAUSE_MIN_LEN and nxt[:1].islower()
        if _is_heading_line(ln) and not split_label:
            if pending:
                out.append(pending)
                pending = ""
            out.append(ln)
            continue
        if len(ln) < CLAUSE_MIN_LEN:
            if pending:
                pending = pending + " " + ln
            elif out and _is_label_line(out[-1]):
                out[-1] = out[-1] + " " + ln
            else:
                pending = ln
            continue
        text = (pending + " " + ln).strip() if pending else ln
        pending = ""
        out.append(text)
    if pending:
        if out:
            out[-1] = out[-1] + " " + pending
        else:
            out.append(pending)
    return out


def _chunk_long_text(s, limit=CLAUSE_MAX_LEN):
    """Split one clause into verbatim substrings each <= ``limit`` chars."""
    s = (s or "").strip()
    if not s:
        return []
    if len(s) <= limit:
        return [s]
    pieces = []
    for seg in re.split(r"(?<=;)\s+", s):
        seg = seg.strip()
        if not seg:
            continue
        if len(seg) <= limit:
            pieces.append(seg)
            continue
        for sub in re.split(r"(?<=[.!?])\s+", seg):
            sub = sub.strip()
            if not sub:
                continue
            if len(sub) <= limit:
                pieces.append(sub)
                continue
            start = 0
            while start < len(sub):
                end = min(len(sub), start + limit)
                if end < len(sub):
                    cut = sub.rfind(" ", start + 40, end)
                    if cut > start:
                        end = cut
                chunk = sub[start:end].strip(" ,;")
                if len(chunk) >= CLAUSE_MIN_LEN:
                    pieces.append(chunk)
                start = end + 1 if end < len(sub) and sub[end] == " " else end
    return pieces


def _split_line_clauses(line, section):
    out = []
    for part in re.split(r"(?<=[.!?])\s+", line):
        part = part.strip(" -;\u2022*")
        if len(part) < CLAUSE_MIN_LEN:
            continue
        for chunk in _chunk_long_text(part):
            if len(chunk) >= CLAUSE_MIN_LEN:
                out.append({"text": chunk, "section": section})
    return out


def _states_in_text(text):
    """Return US state codes explicitly mentioned (full names, (XX), XX RN/license)."""
    t = verify.norm(text or "")
    codes = set()
    for m in re.finditer(r"\(([A-Z]{2})\)", t):
        if m.group(1) in residence_mod.STATE_NAMES:
            codes.add(m.group(1))
    for code, name in residence_mod.STATE_NAMES.items():
        if re.search(r"\b" + re.escape(name) + r"\b", t, re.I):
            codes.add(code)
    for m in re.finditer(r"\b([A-Z]{2})\s+(?:RN\b|Registered\b|licen[sc]e\b|licensure\b)", t):
        if m.group(1) in residence_mod.STATE_NAMES:
            codes.add(m.group(1))
    return codes


def _location_states(loc):
    """US state codes present in a job location label (e.g. 'Remote-WI')."""
    t = verify.norm(loc or "")
    codes = set()
    for m in re.finditer(r"\b([A-Z]{2})\b", t):
        if m.group(1) in residence_mod.STATE_NAMES:
            codes.add(m.group(1))
    for code, name in residence_mod.STATE_NAMES.items():
        if re.search(r"\b" + re.escape(name) + r"\b", t, re.I):
            codes.add(code)
    return codes


def _high_travel_hit(text):
    """True when text states 25%-100% travel/field travel (low-frequency exempt)."""
    t = text or ""
    if not t:
        return False
    for seg in re.split(r"(?<=[.!?])\s+|\n+", t):
        cleaned = LOW_TRAVEL_PCT_RE.sub(" ", seg)
        for m in re.finditer(r"(?<![\d.])(\d{1,3})\s*%", cleaned):
            try:
                pct = int(m.group(1))
            except ValueError:
                continue
            if pct < 25 or pct > 100:
                continue
            # "100% remote" / "50% onsite" describe work location, not travel.
            if re.match(r"\s*(?:remote|virtual|telehealth|telecommut|work\s+from\s+home|wfh|"
                        r"hybrid|on[- ]?site|in[- ]office|in[- ]person)\b",
                        cleaned[m.end():m.end() + 24], re.I):
                continue
            window = cleaned[max(0, m.start() - 70):min(len(cleaned), m.end() + 70)]
            # "related field" / "field of study" are degree wording, not field travel.
            window = re.sub(r"\b(?:related\s+field|in\s+the\s+field\s+of|field\s+of\s+study)\b",
                            " ", window, flags=re.I)
            if re.search(r"\btravel|\bfield\b", window, re.I):
                return True
    return False


def _official_raw_sources(official, site):
    """Extract raw HTML/text payloads from fresh official evidence."""
    kind = (official or {}).get("kind") or ""
    body = (official or {}).get("body") or ""
    if kind == "workday_cxs_record":
        try:
            j = (json.loads(body).get("jobPostingInfo") or {})
        except Exception:  # noqa: BLE001
            j = {}
        return [str(j.get("jobDescription") or "")]
    if kind == "ats_api":
        try:
            j = json.loads(body)
        except Exception:  # noqa: BLE001
            j = {}
        if not isinstance(j, dict):
            return []
        site = site or ""
        if "greenhouse" in site:
            return [str(j.get("content") or "")]
        if site == "lever":
            parts = [str(j.get("description") or "")]
            for lst in (j.get("lists") or []):
                if isinstance(lst, dict):
                    parts.append(str(lst.get("content") or ""))
            parts.append(str(j.get("additionalPlain") or ""))
            return parts
        if "ashby" in site:
            return [str(j.get("descriptionHtml") or ""), str(j.get("descriptionPlain") or "")]
        return [str(j.get("content") or ""), str(j.get("description") or "")]
    return [body]


def split_clauses(evd, rec=None):
    """Return ordered block-level clauses ``{"text", "section"}`` from fresh evidence.

    Each clause is a verbatim substring of ``verify.norm(current_text)`` and is
    at most ``CLAUSE_MAX_LEN`` chars. Section state tracks entry into Preferred /
    Desired / Bonus points areas and exit back to Required / Additional info.
    """
    official = (evd or {}).get("official") or {}
    site = (rec or {}).get("source_site_key") or (rec or {}).get("employer_id") or ""
    clauses = []
    seen = set()
    section = "required"
    decoded_lines = []
    for raw in _official_raw_sources(official, site):
        decoded_lines.extend(_decode_block_html(raw))
    decoded_lines = _merge_short_lines(decoded_lines)
    # Isolate multi-sub-plan conditional notes ("For <Plan> Only: ...") whose
    # mentioned state(s) do not match this job's location (or when the posting
    # carries conditional notes for several different states).
    plan_conditional_lines = set()
    cond_lines = [(i, _states_in_text(ln)) for i, ln in enumerate(decoded_lines)
                  if PLAN_CONDITIONAL_HEAD_RE.match(ln)]
    if cond_lines:
        job_states = _location_states(
            (rec or {}).get("location_label") or (rec or {}).get("raw_location") or "")
        all_cond_states = set()
        for _i, st in cond_lines:
            all_cond_states |= st
        multi_distinct = len(all_cond_states) > 1
        for i, st in cond_lines:
            if job_states:
                mismatch = not bool(st & job_states)
            else:
                mismatch = multi_distinct or bool(st)
            if mismatch:
                plan_conditional_lines.add(i)
    for line_idx, line in enumerate(decoded_lines):
        if line_idx in plan_conditional_lines:
            for c in _split_line_clauses(line, "plan_conditional"):
                key = (c["text"], c["section"])
                if key not in seen:
                    seen.add(key)
                    clauses.append(c)
            continue
        for seg in [x.strip() for x in STRONG_HEAD_SPLIT_RE.split(line) if x.strip()]:
            m = PREF_HEAD_RE.match(seg)
            if m:
                section = "preferred"
                rem = (m.group(2) or "").strip()
            else:
                m = EXIT_HEAD_RE.match(seg)
                if m:
                    section = "required"
                    gd = m.groupdict()
                    rest_head = gd.get("rem") if gd.get("rem") is not None else gd.get("rem2")
                    rem = (rest_head or "").strip()
                else:
                    rem = seg
            if not rem:
                continue
            for c in _split_line_clauses(rem, section):
                key = (c["text"], c["section"])
                if key in seen:
                    continue
                seen.add(key)
                clauses.append(c)
    if not clauses:
        for s in sentences((evd or {}).get("current_text") or ""):
            for chunk in _chunk_long_text(s):
                if len(chunk) >= CLAUSE_MIN_LEN:
                    clauses.append({"text": chunk, "section": "required"})
    return clauses


def _clause_texts(clauses):
    out = []
    for c in clauses or []:
        t = c.get("text") if isinstance(c, dict) else str(c or "")
        if t:
            out.append(t)
    return out


def _offshore_hit(rec, clauses):
    hay = [rec.get("title") or "", rec.get("location_label") or "", rec.get("raw_location") or ""]
    hay.extend(_clause_texts(clauses))
    for h in hay:
        if not isinstance(h, str):
            h = str(h)
        if OFFSHORE_RE.search(h):
            return h
    return ""


def _hybrid_hit(clauses):
    for s in _clause_texts(clauses):
        # Embedded JSON metadata ("remote":"Remote/Hybrid") is not posting prose.
        s = _JSON_KV_RE.sub(" ", s)
        s = _in_person_negation_cleaned(s)
        if HYBRID_PHRASE_RE.search(s):
            return s
        if HYBRID_BOILERPLATE_EXTRA_RE.search(s) or verify.HYBRID_BOILERPLATE_RE.search(s):
            continue
        if verify.hybrid_matches(s):
            return s
    return ""


def _title_field_hit(title):
    t = FIELD_TITLE_EXEMPT_RE.sub(" ", title or "")
    return bool(FIELD_RE.search(t))


def _in_person_negation_cleaned(text):
    return IN_PERSON_NEGATED_RE.sub(" ", text or "")


def _field_driving_hit(text):
    t = _in_person_negation_cleaned(text)
    if FIELD_TRAVEL_HARD_RE.search(t):
        return True
    if _high_travel_hit(t):
        return True
    if FACE_TO_FACE_OR_TB_RE.search(t):
        return True
    if not DRIVER_LICENSE_RE.search(t):
        return False
    if DRIVING_EXTRA_RE.search(t):
        return True
    return bool(DRIVING_TRAVEL_RE.search(t) and PERSONAL_VEHICLE_RE.search(t))


def _rn_preferred_only_clause(s):
    """True when a clause only mentions RN as preferred / desired / a plus."""
    t = verify.norm(s or "")
    for m in RN_PREF_AFTER_RE.finditer(t):
        between = m.group(1) or ""
        if RN_REQ_BETWEEN_RE.search(between):
            continue
        if RN_OTHER_PREF_TARGET_RE.search(between):
            continue
        return True
    if RN_PREF_BEFORE_RE.search(t):
        return True
    return False


# ---------------------------------------------------------------------------
# Classification (auto_exclude / auto_enrich / human_review)
# ---------------------------------------------------------------------------
def classify_candidate(rec, src=None):
    """Return (category, reason_code) for one pending record."""
    if (src or {}).get("status") == "manual_only":
        return "human_required", "manual_only_source"
    title = rec.get("title") or ""
    loc = rec.get("location_label") or ""
    raw = f"{title} {loc}"
    remote = bool(REMOTE_SIGNAL_RE.search(raw))
    if NON_RN_CREDENTIAL_RE.search(title) and not RN_TITLE_RE.search(title):
        return "auto_exclude", "non_rn_primary_credential"
    # Field / home-health / hospice titles are field roles regardless of a
    # Remote / Telecommuter location label ("RN Field Case Manager").
    if _title_field_hit(title):
        return "auto_exclude", "field_role_not_fully_remote"
    if HOME_CARE_RE.search(title):
        return "auto_exclude", "home_health_or_hospice_no_remote_signal"
    if not remote:
        if FIELD_RE.search(loc):
            return "auto_exclude", "field_role_not_fully_remote"
        if ONSITE_ADDR_RE.search(loc):
            return "auto_exclude", "onsite_address_no_remote_signal"
        return "human_review", "multi_location_no_remote_signal"
    if not (RN_TITLE_RE.search(title) or re.search(r"nurse|clinical|triage|review", title, re.I)):
        return "human_review", "non_rn_title"
    return "auto_enrich", "explicit_remote_signal"


def full_text_conflict(rec, evd):
    """Return {"reason": code} for offshore / hybrid-onsite / field-driving conflicts.

    Uses block clauses with ``plan_conditional`` excluded; shared by
    auto_annotate and verify.evaluate_bundle (reverify path).
    """
    clauses = split_clauses(evd or {}, rec or {})
    main_clauses = [c for c in clauses if c.get("section") != "plan_conditional"]
    main_text = " ".join(_clause_texts(main_clauses))
    if _offshore_hit(rec or {}, main_clauses):
        return {"reason": "non_us_offshore_role"}
    if _hybrid_hit(main_clauses):
        return {"reason": "remote_hybrid_or_onsite_conflict"}
    if _field_driving_hit(main_text):
        return {"reason": "field_driving_travel_required"}
    return {"reason": ""}


# ---------------------------------------------------------------------------
# Deterministic extraction from fresh official evidence
# ---------------------------------------------------------------------------
def infer_role_family(title, text=""):
    def scan_title(t):
        if re.search(r"utilization\s*(review|management)|\butilization\b|prior\s*auth|"
                     r"concurrent\s*review|clinical\s*review|medical\s*review|review\s*nurse|"
                     r"nurse\s*reviewer|\breviewer\b|clinical\s*reviewer|medical\s*reviewer", t, re.I):
            return "utilization_review"
        if re.search(r"\btriage\b|nurse\s*line|telephonic\s*triage|triage\s*nurse", t, re.I):
            return "telephone_triage"
        if re.search(r"case\s*manager|care\s*manager|case\s*management|care\s*management|"
                     r"care\s*coordinator|discharge|transitions?\s+of\s+care|nurse\s+case", t, re.I):
            return "case_management"
        return ""

    hit = scan_title(title or "")
    if hit:
        return hit
    for s in sentences(text):
        low = s.lower()
        if re.search(r"utilization review|utilization management|prior authorization|"
                     r"concurrent review|clinical review|medical review", low):
            return "utilization_review"
        if re.search(r"\btriage\b|nurse line|telephonic triage", low):
            return "telephone_triage"
        if re.search(r"case management|care management|discharge planning|transition of care|"
                     r"transitions of care", low):
            return "case_management"
    return "case_management"


def _clip_remote_evidence(ev, limit=CLAUSE_MAX_LEN):
    """Keep structured remote evidence quotes (e.g. Workday multi-location) <= limit."""
    ev = str(ev or "")
    if len(ev) <= limit:
        return ev
    prefix = "Official Workday location '"
    if ev.startswith(prefix):
        inner = ev[len(prefix):]
        if inner.endswith("'"):
            inner = inner[:-1]
        first = inner.split(";")[0].strip()
        cand = f"{prefix}{first}'"
        if len(cand) <= limit:
            return cand
    cut = ev[:limit]
    idx = max(cut.rfind("; "), cut.rfind(", "), cut.rfind(" "))
    if idx > 60:
        cut = cut[:idx]
    return cut.rstrip(" ;,")


def pick_remote_quote(clauses, current_text, structured, site):
    """Return a verbatim remote arrangement clause (<=450 chars) or structured field.

    Salary / pay-transparency disclaimers, generic collaboration phrases and
    "working in person or virtually" wording are never chosen as remote proof.
    """
    cands = []
    for c in clauses or []:
        s = c.get("text") if isinstance(c, dict) else str(c or "")
        if not (CLAUSE_MIN_LEN <= len(s) <= CLAUSE_MAX_LEN):
            continue
        if REMOTE_BANNED_RE.search(s):
            continue
        if GENERIC_OFFICE_REMOTE_TEMPLATE_RE.search(s):
            continue
        if not verify.REMOTE_RE.search(s):
            continue
        ok, ev, _note = verify.remote_semantic_ok(s, current_text, structured, site)
        if not (ok and ev):
            continue
        score = 0
        if REMOTE_EXPLICIT_RE.search(s):
            score += 4
        elif re.search(r"remote", s, re.I):
            score += 2
        if HYBRID_PHRASE_RE.search(_in_person_negation_cleaned(s)):
            continue
        if verify.hybrid_matches(s) and not HYBRID_BOILERPLATE_EXTRA_RE.search(s):
            score -= 5
        cands.append((score, -len(s), s))
    if cands:
        cands.sort(reverse=True)
        return cands[0][2]
    ok, ev, _note = verify.remote_semantic_ok("", current_text, structured, site)
    if ok and ev:
        return _clip_remote_evidence(ev)
    return ""


def _compact_mandate_clause(s):
    """True for an explicit non-template mandate like 'requires a compact RN license'."""
    t = verify.norm(s or "")
    if GENERIC_STATE_LICENSE_TEMPLATE_RE.search(t):
        return False
    if not re.search(r"\b(?:compact|multistate|multi-state|\bnlc\b|\benlc\b)", t, re.I):
        return False
    if re.search(r"\b(?:preferred|desired|a\s+plus|nice\s+to\s+have|bonus)\b", t, re.I):
        return False
    if not COMPACT_MANDATE_RE.search(t):
        return False
    rule, _pref, conflict, _notes = verify.classify_compact(t)
    return rule == "required" and not conflict


def _non_active_single_state_clause(s):
    """True for explicit single non-active-NLC state RN license requirement."""
    t = verify.norm(s or "")
    if re.search(r"compact|multistate|multi-state|\bnlc\b|\benlc\b", t, re.I):
        return False
    if not re.search(r"\brn\b|registered\s+nurse", t, re.I):
        return False
    if not re.search(r"licen[sc]e|licensure", t, re.I):
        return False
    if not re.search(r"\b(?:must|requires?|required|shall|hold|holds)\b", t, re.I):
        return False
    states = _states_in_text(t)
    if not states:
        return False
    active = set(residence_mod.nlc_active_states())
    non_active = {c for c in states if c not in active}
    return bool(non_active) and non_active == set(states)


def pick_license_quotes(clauses, current_text):
    """Return (license_quote, license_block_quote, combined, error).

    Main quote must come from a non-Preferred / non-plan_conditional clause;
    Preferred-area clauses may only be added as a supporting block when
    classify_compact(combined) stays ``unclear`` with ``preferred == True``
    (never escalating to required/accepted). Explicit compact mandates and
    explicit single non-active-NLC state license requirements in the main text
    take precedence over the generic bottom-of-posting license template.
    """
    main_cands = []
    mandate_ok = []
    mandate_bad = []
    single_state_ok = []
    single_state_bad = []
    for c in clauses or []:
        s = c.get("text") if isinstance(c, dict) else str(c or "")
        sec = c.get("section") if isinstance(c, dict) else "required"
        if sec in ("preferred", "plan_conditional"):
            continue
        if _rn_preferred_only_clause(s):
            continue
        if not (CLAUSE_MIN_LEN <= len(s) <= CLAUSE_MAX_LEN):
            continue
        is_mandate = _compact_mandate_clause(s)
        is_single = _non_active_single_state_clause(s)
        ok, _note = verify.rn_semantic_ok(s, current_text)
        if is_mandate:
            if ok:
                mandate_ok.append(s)
            else:
                mandate_bad.append(s)
            continue
        if is_single:
            if ok:
                single_state_ok.append(s)
            else:
                single_state_bad.append(s)
            continue
        if not ok:
            continue
        _rule, _pref, conflict, _notes = verify.classify_compact(s)
        if conflict:
            continue
        compact = bool(re.search(r"compact|multistate|multi-state|\bnlc\b|\benlc\b", s, re.I))
        qualify = bool(re.search(r"\b(active|current|unrestricted|required|must|hold)\b", s, re.I))
        score = (4 if compact else 0) + (1 if qualify else 0)
        main_cands.append((score, -len(s), s))
    if mandate_ok or mandate_bad:
        if not mandate_ok:
            return "", "", "", "compact_statement_conflict"
        best = sorted(mandate_ok, key=lambda x: -len(x))[0]
    elif single_state_ok or single_state_bad:
        if not single_state_ok:
            return "", "", "", "rn_evidence_insufficient"
        best = sorted(single_state_ok, key=lambda x: -len(x))[0]
    elif main_cands:
        main_cands.sort(reverse=True)
        best = main_cands[0][2]
    else:
        return "", "", "", "rn_evidence_insufficient"
    main_rule, _main_pref, _mc, _mn = verify.classify_compact(best)
    block = ""
    norm_current = verify.norm(current_text)
    for c in clauses or []:
        s = c.get("text") if isinstance(c, dict) else str(c or "")
        sec = c.get("section") if isinstance(c, dict) else "required"
        if sec == "plan_conditional":
            continue
        if s == best or not (CLAUSE_MIN_LEN <= len(s) <= CLAUSE_MAX_LEN):
            continue
        if not re.search(r"compact|multistate|multi-state|\bnlc\b|\benlc\b", s, re.I):
            continue
        if verify.norm(s) not in norm_current:
            continue
        combo = best + "; " + s
        crate, cpref, conflict, _notes = verify.classify_compact(combo)
        if conflict:
            continue
        if sec == "preferred":
            if not (crate == "unclear" and cpref):
                continue
        else:
            if crate == "required" and main_rule != "required":
                continue
            if main_rule == "unclear" and crate != "unclear":
                continue
        block = s
        break
    combined = best + ("; " + block if block else "")
    _rule, _pref, conflict, _notes = verify.classify_compact(combined)
    if conflict:
        return "", "", "", "compact_statement_conflict"
    return best, block, combined, ""

def _residence_phrases(s):
    """Candidate residence phrases (verbatim-derived) for residence.parse_residence()."""
    out = []
    if COMPACT_STATE_CLAUSE_RE.search(s):
        excl = [m.group(1) for m in COMPACT_EXCLUDE_RE.finditer(s)]
        out.append("Compact states" + (" except " + ", ".join(excl) if excl else ""))

    def add(m):
        if m:
            obj = (m.group(1) or "").strip(" .;:,")
            if obj:
                out.append(obj)

    add(re.search(
        r"\b(?:must\s+reside|must\s+live|required\s+to\s+reside(?:\s+and\s+perform\s+work)?|required\s+to\s+live)"
        r"\s+(?:in|within)\s+(?:and\s+perform\s+work\s+in\s+)?(?:the\s+state\s+of\s+)?(.+)$", s, re.I))
    add(re.search(r"\b(?:open|eligible)\s+to\s+candidates?\s+who\s+reside\s+in\s*:?\s*(.+)$", s, re.I))
    add(re.search(r"\bcandidates?\s+who\s+reside\s+in\s*:?\s*(.+)$", s, re.I))
    add(re.search(r"\b(?:looking\s+for\s+)?applicants?\s+who\s+reside\s+in\s*:?\s*(.+)$", s, re.I))
    # "requiring <State> residency" / "requiring residency in <State>"
    add(re.search(r"\brequir(?:ing|es?)\s+(?:an?\s+|the\s+)?(.+?)\s+residency\b", s, re.I))
    add(re.search(r"\brequir(?:ing|es?)\s+residency\s+in\s+(.+)$", s, re.I))
    add(re.search(r"\bresidency\s+in\s+(.+?)\s+(?:is\s+)?required\b", s, re.I))
    add(re.search(r"\bresidency\s+in\s+(.+)$", s, re.I))
    add(re.search(r"\b(.+?)\s+residency\s+(?:is\s+)?required\b", s, re.I))
    add(re.search(r"\bresidents?\s+of\s+(.+)$", s, re.I))
    m = re.search(r"\b(?:all\s+(?:u\.?s\.?\s+|united\s+states\s+)?states?|states?)\s+except\s+(.+)$", s, re.I)
    if m:
        out.append("All states except " + (m.group(1) or "").strip(" .;:,"))
    add(re.search(r"\b(?:reside|live)\s+in\s+(?:the\s+state\s+of\s+)?(.+)$", s, re.I))
    cleaned = []
    for p in out:
        p = re.sub(r"\s+", " ", (p or "").replace(";", ",")).strip(" .;:,")
        p = re.sub(r"\s+(?:only|is\s+required|are\s+required)\b.*$", "", p, flags=re.I).strip(" .;:,")
        p = re.sub(r"\s+or\s+(?:be\s+)?willing\s+to\s+relocate\b.*$", "", p, flags=re.I).strip(" .;:,")
        p = re.sub(r"^(?:either|both)\s+", "", p, flags=re.I)
        p = re.sub(r"^(?:the\s+)?state\s+of\s+", "", p, flags=re.I)
        # normalize trailing duplicate state code in parentheses: "North Carolina (NC)"
        p = re.sub(r"\s*\([A-Z]{2}\)\s*$", "", p).strip(" .;:,")
        p = re.sub(r"\s+states?$", "", p, flags=re.I).strip(" .;:,")
        if len(p) >= 2:
            cleaned.append(p)
    return cleaned


def pick_residence(clauses):
    """Derive (rule, allowed_residence_states) from block clauses using residence.py.

    Fail-closed: any strong residence signal that cannot be parsed cleanly returns
    ``residence_ambiguous`` (record stays pending); never silently ``not_stated``.
    """
    parsed_hits = []
    if clauses and isinstance(clauses[0], dict):
        clauses = [c for c in clauses if c.get("section") != "plan_conditional"]
    for s in _clause_texts(clauses) or [text for text in (clauses or []) if isinstance(text, str)]:
        if not RESIDENCE_STRONG_RE.search(s):
            continue
        if RESIDENCE_SOFT_RE.search(s):
            continue
        parsed = None
        used = ""
        for cand in _residence_phrases(s):
            variants = [cand]
            if " and " in cand:
                variants.append(cand.split(" and ", 1)[0].strip(" .;:,"))
            if "," in cand:
                variants.append(cand.split(",", 1)[0].strip(" .;:,"))
            for v in variants:
                if not v:
                    continue
                res = residence_mod.parse_residence(v, "restricted_states")
                if res.get("residence_parse_status") == "parsed":
                    parsed = res
                    used = v
                    break
            if parsed is not None:
                break
        if parsed is None:
            return {"error": "residence_ambiguous", "rule": "", "allowed": ""}
        parsed_hits.append((s, used, parsed))
    if not parsed_hits:
        return {"error": None, "rule": "not_stated", "allowed": ""}
    rules = set()
    allowed_texts = {}
    for s, used, parsed in parsed_hits:
        scope = parsed.get("residence_scope")
        codes = parsed.get("allowed_residence_state_codes") or []
        if scope == "listed_states" and len(codes) == 1:
            rule = "required_in_state"
        else:
            rule = "restricted_states"
        rules.add(rule)
        allowed_texts.setdefault(used.lower(), used)
    if len(rules) > 1 or len(allowed_texts) > 1:
        return {"error": "residence_ambiguous", "rule": "", "allowed": ""}
    return {"error": None, "rule": next(iter(rules)), "allowed": next(iter(allowed_texts.values()))}


def weekend_rule(text, title=""):
    t = verify.norm(text or "")
    ti = verify.norm(title or "")
    if ti and WEEKEND_TITLE_RE.search(ti):
        return "required"
    if not t:
        return "unclear"
    # Remove negated weekend/day phrases before looking for mandatory weekend work.
    positive = WEEKEND_NEGATED_RE.sub(" ", t)
    # Conditional / occasional weekend wording takes precedence over a
    # Monday-Friday schedule phrase: never return explicitly_free here.
    if WEEKEND_CONDITIONAL_REQ_RE.search(positive):
        return "required"
    if WEEKEND_REQ_RE.search(positive) or WEEKEND_EXTRA_REQ_RE.search(positive):
        return "required"
    if _weekend_free_hit(t):
        return "explicitly_free"
    return "unclear"


# Wave 1.1: support/help-line hours ("Recruitment Services hours of operation
# are 7 a.m. to 7 p.m. CT, Monday through Friday", ADA accommodation hotlines)
# are not the job's work schedule.
WEEKEND_FREE_NON_SCHEDULE_RE = re.compile(
    r"\brecruitment\s+services?\b|\bapplicant\s+services?\b|\bhours?\s+of\s+operation\b|"
    r"\bfor\s+assistance\b|\breasonable\s+accommodation\b|\bcall\s+1?-?8\d{2}\b|"
    r"\btoll[- ]free\b|\bcontact\s+(?:hr|human\s+resources|recruiting|recruitment|support)\b",
    re.I)


def _weekend_free_hit(text):
    """True for real weekend-free wording; ignores support hours and training-only M-F."""
    t = text or ""
    for m in WEEKEND_FREE_RE.finditer(t):
        ctx = t[max(0, m.start() - 120):min(len(t), m.end() + 60)]
        if WEEKEND_FREE_NON_SCHEDULE_RE.search(ctx):
            continue
        nearby = t[max(0, m.start() - 70):m.start()]
        if re.search(r"\b(?:training|orientation|onboarding)\s+"
                     r"(?:schedule|period|hours|program|week)\b|"
                     r"\b(?:training|orientation|onboarding)\s+"
                     r"(?:is|are|will\s+be|may\s+be|would\s+be|runs?)\s*$", nearby, re.I):
            # "training schedule is Monday-Friday ... before switching to the
            # main schedule" does not make the regular shifts weekend-free.
            continue
        return True
    return False


def extract_timezone(text):
    m = TZ_EXPLICIT_RE.search(text or "")
    if m:
        return f"{m.group(1).title()} Time"
    m2 = TZ_SHIFT_ABBREV_RE.search(text or "")
    if m2:
        code = (m2.group(1) or m2.group(2) or "").upper()
        return TZ_ABBREV_TO_NAME.get(code, "")
    return ""


def extract_shift(text):
    for s in sentences(text):
        if re.search(r"\b(shift|schedule|hours)\b", s, re.I) and len(s) <= 220:
            return s
    return ""


def _truncate_words(value, limit=200):
    """Trim text to <= limit chars on a word boundary, marking truncation with an ellipsis."""
    s = (value or "").strip()
    if len(s) <= limit:
        return s
    budget = max(1, limit - 1)
    cut = s[:budget]
    space = cut.rfind(" ")
    if space >= max(1, budget // 3):
        cut = cut[:space]
    cut = cut.rstrip(" ,;:-.\u2026")
    return cut + "\u2026"


def extract_salary(text):
    """Extract only the salary label (if adjacent) plus amount/range/unit.

    Stops immediately after the amount + currency/period suffix, so trailing
    company blurbs, bonus notes and benefit paragraphs never leak into the
    160-char published field. Preceding sentence fragments are never included.
    """
    raw = text or ""
    if not raw:
        return ""
    # Split-label form used by some Workday tenants:
    # "Pay Range Minimum: $72,700.00 Pay Range Maximum: $118,900.00 per year".
    m_minmax = re.search(
        r"\bpay\s+range\s+min(?:imum)?\s*:\s*(?P<lo>(?:USD\s+)?\$?\s?\d[\d,.]*(?:\s*[Kk])?)"
        r"(?:\s*(?P<u1>" + _SALARY_UNIT_FRAG + r")\b)?"
        r"[^$]{0,120}?"
        r"\bpay\s+range\s+max(?:imum)?\s*:\s*(?P<hi>(?:USD\s+)?\$?\s?\d[\d,.]*(?:\s*[Kk])?)"
        r"(?:\s*(?P<u2>" + _SALARY_UNIT_FRAG + r")\b)?",
        raw, re.I)
    if m_minmax:
        lo = re.sub(r"\s+", "", m_minmax.group("lo"))
        hi = re.sub(r"\s+", "", m_minmax.group("hi"))
        unit = (m_minmax.group("u2") or m_minmax.group("u1") or "").strip()
        if "$" in lo and "$" not in hi:
            hi = "$" + hi
        if "$" in hi and "$" not in lo:
            lo = "$" + lo
        clause = f"{lo} - {hi}" + (f" {unit}" if unit else "")
        return _truncate_words(clause, 200)
    for m in SALARY_CORE_RE.finditer(raw):
        core = m.group(0).strip()
        if not core:
            continue
        unit = (m.group("unit") or "").strip()
        prefix_match = SALARY_PREFIX_RE.search(raw[:m.start()])
        prefix = prefix_match.group(0).strip() if prefix_match else ""
        has_unit = bool(unit) or bool(SALARY_UNIT_RE.search(core)) or bool(re.search(r"\d\s*[Kk]\b", core))
        if not (has_unit or prefix):
            continue
        if "$" not in core and "USD" not in core:
            continue
        clause = ((prefix + " ") if prefix else "") + core
        clause = clause.strip(" -;:,")
        if len(clause) < 2:
            continue
        return _truncate_words(clause, 200)
    return ""


_EXPERIENCE_YEARS_RE = re.compile(
    r"(?<!\blast )(?<!\bpast )(?<!\bnext )(?:"
    r"\b(?:\d+\+?|\d+\s*-\s*\d+)\s*\+?\s*years?\b|"
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten)\s*(?:\(\d+\)\s*)?\+?\s*years?\b"
    r"(?=[^.;]{0,90}\bexperience\b)|"
    r"\byears?\s+of\s+(?:recent\s+)?experience\b)",
    re.I)
# Residency / background-check tenure is not clinical experience.
_EXPERIENCE_NON_REQ_RE = re.compile(
    r"\bresidency\s+(?:rule|requirement)\b|\blived\s+in\s+the\s+united\s+states\b|"
    r"\bout\s+of\s+the\s+last\s+\d+\s+years\b", re.I)


def _experience_units(text, clauses=None):
    """Split block/clause-level segments so license lists never glue onto years."""
    raw_units = []
    if clauses:
        for c in clauses:
            t = c.get("text") if isinstance(c, dict) else str(c or "")
            if t:
                raw_units.append(t)
    if not raw_units:
        raw = str(text or "")
        raw = re.sub(r"</?(?:p|div|li|ul|ol|h[1-6]|tr|td|th|br|hr|section|article|"
                     r"blockquote|table|thead|tbody)\b[^>]*>", "\n", raw, flags=re.I)
        raw_units = re.split(r"\n+", raw)
    units = []
    for chunk in raw_units:
        chunk = verify.norm(chunk)
        if not chunk:
            continue
        # HTML list/block residues and bullets are hard boundaries.
        for part in re.split(r"(?<=[.!?])\s+|\s*[\u2022]\s*|\s*\|\s*", chunk):
            part = part.strip(" -;\u2022*")
            if not part:
                continue
            for sub in re.split(r"\s*;\s*", part):
                sub = sub.strip(" -;\u2022*")
                if sub:
                    units.append(sub)
    return units


def _clip_experience_clause(unit, match, limit=180):
    """Keep <= limit chars and guarantee the years expression stays inside."""
    u = (unit or "").strip()
    if len(u) <= limit:
        return u
    # Prefer starting at the sub-clause boundary containing the years phrase.
    boundary = -1
    for sep in (";", ":", "\u2022", "\n", "|"):
        idx = u.rfind(sep, 0, match.start())
        if idx > boundary:
            boundary = idx
    start = boundary + 1 if boundary >= 0 and (match.start() - boundary) <= 120 else match.start()
    # Never start on a dangling connective ("of 3 years ...", "and 2+ years ...").
    while start < match.start():
        m_conn = re.match(r"(?:of|in|on|at|the|with|and|or|a|an|to|minimum|least)\s+",
                          u[start:], re.I)
        if m_conn and start + m_conn.end() <= match.start():
            start += m_conn.end()
        else:
            break
    while start < len(u) and u[start] in " \t-*\u2022":
        start += 1
    if start > match.start():
        start = match.start()
    # If the tail from `start` is too long, cut on a word boundary near limit.
    seg = u[start:]
    suffix = "\u2026" if len(seg) > limit else ""
    if suffix:
        budget = max(1, limit - 1)
        cut = seg[:budget]
        sp = cut.rfind(" ")
        if sp > max(20, budget // 2):
            cut = cut[:sp]
        cut = cut.rstrip(" ,;:-.")
        seg = cut + suffix
    if not _EXPERIENCE_YEARS_RE.search(seg):
        seg = u[match.start():match.start() + limit - 1].rstrip() + "\u2026"
    if len(seg) > limit:
        seg = seg[:limit - 1].rstrip() + "\u2026"
    return seg


def extract_experience(text, clauses=None):
    req = ""
    pref = ""
    for s in _experience_units(text, clauses=clauses):
        if _EXPERIENCE_NON_REQ_RE.search(s):
            continue
        m = _EXPERIENCE_YEARS_RE.search(s)
        if not m:
            continue
        low = s.lower()
        # Prefer the sub-clause that actually carries the years requirement
        # when one long block contains several list items.
        is_pref = ("preferred" in low or "a plus" in low) and "required" not in low
        if is_pref:
            if not pref:
                pref = _clip_experience_clause(s, m, 180)
        elif not req:
            req = _clip_experience_clause(s, m, 180)
        if req and pref:
            break
    return req, pref


def extract_travel(text):
    t = text or ""
    if re.search(r"\bno\s+travel\b|\btravel\s+(?:is\s+)?not\s+(?:required|expected)\b|\bno\s+travel\s+required\b|"
                 r"\bnot\s+required\s+to\s+travel\b", t, re.I):
        return "not required"
    for pat in (
        r"\bup\s+to\s+\d+\s*%\s*travel\b",
        r"\btravel[^.]{0,40}(?:up\s+to\s+)?\d+\s*%",
        r"\btravel\s+requirements?\s*[: ]\s*\d+\s*%?\s*(?:-|\u2013|\u2014|to)\s*\d+\s*%",
        r"\btravel\s+required\s*[: ]\s*less\s+than\s+\d+\s*%",
        r"\boccasional\s+travel\b",
        r"\btravel\s+(?:is\s+)?required\b",
        r"\b\d+\s*%\s*travel\b",
    ):
        if re.search(pat, t, re.I):
            return "required"
    return "not stated"


def extract_location_label(rec, structured):
    loc = rec.get("location_label") or ""
    if loc:
        return loc
    st = structured or {}
    if "workday" in st:
        return st["workday"].get("location") or "Remote"
    if "greenhouse" in st:
        raw = st["greenhouse"].get("location") or ""
        if isinstance(raw, dict):
            raw = raw.get("name") or ""
        return str(raw) or "Remote"
    if "lever" in st:
        return st["lever"].get("location") or "Remote"
    if "ashby" in st:
        return st["ashby"].get("location") or "Remote"
    return "Remote"


def build_annotations(rec, src, evd, now_s):
    """Build annotations dict from fresh evidence. Return {"ann": dict|None, "reason": str}."""
    site = rec.get("source_site_key") or rec.get("employer_id") or ""
    text = evd.get("current_text") or ""
    structured = evd.get("structured") or {}
    if not text:
        return {"ann": None, "reason": "official_text_empty"}
    clauses = split_clauses(evd, rec)
    # Conditional sub-plan notes that do not apply to this job (e.g. another
    # state's "For <Plan> Only:" block) never enter this job's guards/evidence.
    main_clauses = [c for c in clauses if c.get("section") != "plan_conditional"]
    main_text = " ".join(_clause_texts(main_clauses))
    # 1) deterministic full-text guards (offshore / hybrid-onsite / field driving)
    conflict = full_text_conflict(rec, evd)
    if conflict.get("reason"):
        return {"ann": None, "reason": conflict["reason"], "reject": True}
    remote_quote = pick_remote_quote(main_clauses, text, structured, site)
    if not remote_quote:
        return {"ann": None, "reason": "remote_evidence_insufficient"}
    license_quote, license_block_quote, combined, err = pick_license_quotes(main_clauses, text)
    if err:
        return {"ann": None, "reason": err}
    derived_rule, derived_pref, conflict, _notes = verify.classify_compact(combined)
    if conflict:
        return {"ann": None, "reason": "compact_statement_conflict"}
    compact_evidence_quote = ""
    if derived_rule == "unclear":
        title_norm = verify.norm(rec.get("title") or "")
        if (title_norm and CLAUSE_MIN_LEN <= len(title_norm) <= CLAUSE_MAX_LEN
                and title_norm in verify.norm(text)):
            r2, p2, c2, _n2 = verify.classify_compact(combined + "; " + title_norm)
            if r2 in ("required", "accepted") and not c2:
                compact_evidence_quote = (rec.get("title") or "").strip()
                derived_rule = r2
                derived_pref = p2
                combined = combined + "; " + title_norm
    res = pick_residence(main_clauses)
    if res.get("error"):
        return {"ann": None, "reason": res["error"]}
    req_exp, pref_exp = extract_experience(main_text, main_clauses)
    role_family = infer_role_family(rec.get("title") or "", main_text)
    title = rec.get("title") or ""
    now_dt = models.parse_utc(now_s)
    # Employer real dates only; never synthesize today's date / last_verified_at.
    dates = verify.employer_dates(structured, rec, now_dt)
    ann = {
        "role_family": role_family,
        "remote_quote": remote_quote,
        "license_quote": license_quote,
        "rn_quote": license_quote,
        "license_block_quote": license_block_quote,
        "compact_evidence_quote": compact_evidence_quote,
        "compact_rule": derived_rule,
        "compact_preferred": bool(derived_pref),
        "specified_licenses": (
            "RN with Compact / multistate license evidence in posting"
            if re.search(r"compact|multistate|multi-state|\bnlc\b|\benlc\b", combined, re.I)
            else "Registered Nurse (RN) license"
        ),
        "conflict": "",
        "location_label": extract_location_label(rec, structured),
        "residence_rule": res["rule"],
        "allowed_residence_states": res["allowed"],
        "weekend_rule": weekend_rule(main_text, title),
        "work_timezone": extract_timezone(main_text) or "not stated",
        "shift_text": extract_shift(main_text) or "not stated",
        "required_experience": req_exp or "not stated",
        "preferred_experience": pref_exp or "not stated",
        "specialty": {
            "utilization_review": "Utilization review",
            "telephone_triage": "Telephone triage",
            "case_management": "Case management",
        }.get(role_family, "Case management"),
        "travel": extract_travel(main_text),
        "salary_text": extract_salary(main_text) or "not stated",
        "posted_at": dates.get("posted_at") or "",
        "expires_at": dates.get("expires_at") or "",
        "review_reason": ANNOTATION_METHOD,
    }
    return {"ann": ann, "reason": ""}


# ---------------------------------------------------------------------------
# Concentration guard + round-robin quota selection
# ---------------------------------------------------------------------------
def concentration_blocked(employer_verified, total_verified, min_verified=CONCENTRATION_MIN_VERIFIED,
                          cap_share=CONCENTRATION_CAP_SHARE):
    """True when one more verified role would push an employer above the soft cap."""
    if employer_verified < min_verified:
        return False
    return (employer_verified + 1) / float(total_verified + 1) > cap_share


def select_candidates(items, verified_counts, max_per_run,
                      min_verified=CONCENTRATION_MIN_VERIFIED,
                      cap_share=CONCENTRATION_CAP_SHARE):
    """Round-robin across employers, preferring low-volume employers and UR/triage roles."""
    counts = dict(verified_counts or {})
    total = sum(counts.values())
    buckets = {}
    for it in items:
        buckets.setdefault(it["employer_id"], []).append(it)
    for emp in buckets:
        buckets[emp].sort(key=lambda x: (
            0 if x.get("role_family") in PREFERRED_ROLE_FAMILIES else 1, x["job_key"]))
    order = sorted(buckets, key=lambda e: (counts.get(e, 0), e))
    selected = []
    paused = set()
    picked_by_emp = {}
    progressed = True
    while len(selected) < max_per_run and progressed:
        progressed = False
        for emp in order:
            if len(selected) >= max_per_run:
                break
            if emp in paused or not buckets[emp]:
                continue
            # Pessimistic worst-case upper bound: assume every candidate already
            # picked this round for this employer becomes verified and no other
            # employer's picks verify. This guarantees the single-run share of
            # any employer never crosses cap_share (0.38 < 0.40).
            picked = picked_by_emp.get(emp, 0)
            if concentration_blocked(counts.get(emp, 0) + picked,
                                     total + picked, min_verified, cap_share):
                paused.add(emp)
                continue
            selected.append(buckets[emp].pop(0))
            picked_by_emp[emp] = picked + 1
            progressed = True
    deferred_quota = sum(len(v) for e, v in buckets.items() if e not in paused)
    return selected, {
        "paused_employers": sorted(paused),
        "deferred_quota": deferred_quota,
    }


def verified_counts_for(store, now_dt=None):
    """Stored verified roles per employer (the quota baseline for this run).

    Uses the stored ``verified`` status so a long-interval run does not treat
    every previously verified role as absent just because its 48h TTL lapsed
    before the re-verification pass refreshed it.
    """
    counts = {}
    for r in store.get("records", {}).values():
        if r.get("status") == "verified":
            emp = r.get("employer_id") or ""
            counts[emp] = counts.get(emp, 0) + 1
    return counts


def max_employer_share(counts):
    total = sum((counts or {}).values())
    if not total:
        return 0.0
    return round(max(counts.values()) / float(total), 4)


# ---------------------------------------------------------------------------
# Applying a verdict to the store (always via verify.evaluate_bundle)
# ---------------------------------------------------------------------------
def _ev_meta(evd, current_text):
    import hashlib
    off, ap, fb = evd.get("official") or {}, evd.get("apply") or {}, evd.get("fallback") or {}
    return {
        "official": {
            "http_status": off.get("http_status"), "fetched_at": off.get("fetched_at"),
            "evidence_path": off.get("evidence_file"),
            "content_hash": hashlib.sha256(models.norm_text(current_text).encode("utf-8")).hexdigest(),
        },
        "apply": {"http_status": ap.get("http_status"), "fetched_at": ap.get("fetched_at")},
        "fallback": {"http_status": fb.get("http_status")} if fb else {},
        "paths": list(evd.get("paths") or []),
    }


def _is_workday_cxs_gone(http_status, body):
    """True only for deterministic Workday CXS gone responses (404/410 or 403 S22)."""
    if http_status in (404, 410):
        return True
    if http_status == 403:
        try:
            d = json.loads(body or "")
        except Exception:  # noqa: BLE001
            return False
        return isinstance(d, dict) and str(d.get("errorCode") or "") == "S22"
    return False


def merge_allowed_hosts(existing, computed):
    """Ordered deduplicated union of allowed_hosts maps per key (official/apply/...)."""
    existing = existing if isinstance(existing, dict) else {}
    computed = computed if isinstance(computed, dict) else {}
    out = {}
    keys = list(existing.keys()) + [k for k in computed.keys() if k not in existing]
    for k in keys:
        vals = []
        for src_map in (existing, computed):
            v = src_map.get(k)
            if isinstance(v, str):
                v = [v]
            for h in (v or []):
                if h and h not in vals:
                    vals.append(h)
        out[k] = vals
    return out


def _record_closed(rec, now_s, code, evd):
    """Mark a pending record closed on conclusive Workday CXS gone evidence."""
    before = rec.get("status")
    off = (evd or {}).get("official") or {}
    rec["status"] = "closed"
    rec["review_reason"] = code
    rec["pending_reason_codes"] = []
    rec["verification_errors"] = [code]
    rec["last_seen_at"] = now_s
    rec["source_http_status"] = off.get("http_status")
    if off.get("evidence_file"):
        rec["evidence_path"] = off.get("evidence_file")
    rec.setdefault("change_history", []).append(
        {"at": now_s, "type": "status_change", "from": before, "to": "closed",
         "reason": code, "source_http_status": off.get("http_status")})


def _record_pending_attempt(rec, now_s, ev, evd):
    rec["pending_reason_codes"] = list(ev.get("reasons") or [])
    rec["verification_errors"] = list(ev.get("reasons") or [])
    rec["last_seen_at"] = now_s
    rec["auto_annotation_attempt"] = {
        "at": now_s, "status": ev.get("status"), "reasons": list(ev.get("reasons") or []),
        "checks": dict(ev.get("checks") or {}),
        "official_http_status": (evd.get("official") or {}).get("http_status"),
        "apply_http_status": (evd.get("apply") or {}).get("http_status"),
    }


def _record_rejected(rec, now_s, code, ev=None):
    before = rec.get("status")
    rec["status"] = "rejected"
    rec["review_reason"] = code
    rec["pending_reason_codes"] = []
    rec["verification_errors"] = [code]
    rec["last_seen_at"] = now_s
    if ev is not None:
        rec["auto_annotation_attempt"] = {
            "at": now_s, "status": "rejected", "reasons": list(ev.get("reasons") or []),
            "checks": dict(ev.get("checks") or {}),
            "notes": {"remote": ((ev.get("details") or {}).get("quotes") or {}).get("remote", {}).get("note")},
        }
    rec.setdefault("change_history", []).append(
        {"at": now_s, "type": "status_change", "from": before, "to": "rejected",
         "reason": code})


def evaluate_and_apply(rec, src, evd, now_s, cfg=None):
    """Evaluate fresh evidence with the original gate and mutate rec accordingly.

    Return a small result dict: {"status": ..., "reason": ..., "ann": ...}.
    """
    cfg = cfg or config.load_config()
    site = rec.get("source_site_key") or rec.get("employer_id") or ""
    official = (evd or {}).get("official") or {}
    if official.get("kind") == "workday_cxs_record":
        off_status = official.get("http_status")
        if _is_workday_cxs_gone(off_status, official.get("body")):
            code = ("workday_cxs_permission_denied_s22" if off_status == 403
                    else f"workday_cxs_http_{off_status}")
            _record_closed(rec, now_s, code, evd)
            return {"status": "closed", "reason": code, "ann": None, "ev": {}}
    current_text = evd.get("current_text") or ""
    structured = evd.get("structured") or {}
    built = build_annotations(rec, src, evd, now_s)
    ann = built.get("ann")
    if built.get("reject"):
        code = built.get("reason") or "auto_rejected"
        _record_rejected(rec, now_s, code)
        return {"status": "rejected", "reason": code, "ann": None, "ev": {}}
    rec_eval = dict(rec)
    rec_eval["current_text"] = current_text
    rec_eval["structured"] = structured
    merged_hosts = merge_allowed_hosts(
        rec.get("allowed_hosts"),
        src_mod.allowed_hosts_for_source(src or {}, rec.get("source_job_id") or ""))
    rec_eval["allowed_hosts"] = merged_hosts
    ann_eval = ann if ann is not None else {
        "role_family": "", "remote_quote": "", "license_quote": "", "rn_quote": "",
        "compact_rule": "", "compact_preferred": False, "residence_rule": "",
        "allowed_residence_states": "", "weekend_rule": "", "location_label": "",
        "specified_licenses": "", "posted_at": "", "review_reason": "", "conflict": "",
    }
    bundle = {
        "site": site, "jid": str(rec.get("source_job_id") or ""),
        "employer_id": rec.get("employer_id") or "",
        "rec": rec_eval, "ann": ann_eval,
        "official": evd.get("official") or {}, "apply": evd.get("apply") or {},
        "fallback": evd.get("fallback") or {}, "probes": evd.get("probes") or {},
        "evidence_files": list(evd.get("paths") or []),
        "evidence_root": config.ROOT, "now": now_s, "last_verified_at": now_s,
        "require_last_verified": True, "config": cfg,
        "resolved_apply_url": evd.get("resolved_apply_url") or "",
    }
    ev = verify.evaluate_bundle(bundle)
    meta = _ev_meta(evd, current_text)
    status = ev.get("status")
    if status == "verified" and ann is not None:
        rec["allowed_hosts"] = merged_hosts
        rec["annotations"] = dict(ann)
        store_mod.apply_evaluation(rec, ev, now_s, meta, cfg,
                                   verification_method="live_web", annotations=ann)
        rec.setdefault("annotations", {}).update(dict(ann))
        return {"status": "verified", "reason": "", "ann": ann, "ev": ev}
    if status in ("closed", "expired"):
        store_mod.apply_evaluation(rec, ev, now_s, meta, cfg,
                                   verification_method="live_web", annotations=None)
        return {"status": status, "reason": ",".join(ev.get("reasons") or []), "ann": None, "ev": ev}
    # hybrid / onsite conflict is a deterministic rejection, not a deadlock
    quote_note = (((ev.get("details") or {}).get("quotes") or {}).get("remote") or {}).get("note")
    if built.get("reason") == "remote_evidence_insufficient":
        # inspect the raw gate result: only reject when the gate itself says hybrid/onsite
        if quote_note in ("structured_hybrid", "quote_hybrid"):
            _record_rejected(rec, now_s, "remote_hybrid_or_onsite_conflict", ev)
            return {"status": "rejected", "reason": "remote_hybrid_or_onsite_conflict", "ann": None, "ev": ev}
    elif quote_note in ("structured_hybrid", "quote_hybrid"):
        _record_rejected(rec, now_s, "remote_hybrid_or_onsite_conflict", ev)
        return {"status": "rejected", "reason": "remote_hybrid_or_onsite_conflict", "ann": None, "ev": ev}
    _record_pending_attempt(rec, now_s, ev, evd)
    reason = built.get("reason") or ",".join(ev.get("reasons") or [])
    return {"status": "pending", "reason": reason, "ann": None, "ev": ev}


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
def auto_annotate(store, sources_map, run_dir, stats, now_dt, log=None, sleep_ok=True,
                  max_per_run=None, only=None, fetch_fn=None, list_cache=None,
                  list_cache_lock=None, fixed_now=False, skip_exclude=False):
    """Auto-exclude clear conflicts and deterministically annotate fresh evidence."""
    log = log if log is not None else []
    if max_per_run is None:
        try:
            max_per_run = int(os.environ.get("AUTO_ANNOTATE_MAX_PER_RUN", "50"))
        except Exception:  # noqa: BLE001
            max_per_run = 50
    now_s = models.iso(now_dt)
    cfg = config.load_config()
    result = {
        "enabled": max_per_run > 0, "max_per_run": max_per_run,
        "pending_before": 0, "auto_excluded": 0, "auto_exclude_by_code": {},
        "candidates": 0, "selected": 0, "attempted": 0,
        "verified": 0, "pending": 0, "closed": 0, "expired": 0, "rejected": 0, "errors": 0,
        "paused_employers": [], "deferred_quota": 0,
        "max_employer_share": max_employer_share(verified_counts_for(store, now_dt)),
        "verified_by_employer": {}, "newly_verified": [],
    }
    pending_keys = sorted(
        k for k, r in store.get("records", {}).items()
        if r.get("status") == "pending" and not (r.get("annotations") or {}).get("license_quote")
        and (not only or k in only))
    result["pending_before"] = len(pending_keys)
    if not result["enabled"]:
        log.append("AUTO_ANNOTATE disabled (max_per_run=0)")
        return result

    # 1) deterministic auto-exclude pass (no network)
    enrich_items = []
    for key in pending_keys:
        rec = store["records"][key]
        src = sources_map.get(rec.get("employer_id")) or {}
        cat, code = classify_candidate(rec, src)
        if cat == "auto_exclude" and not skip_exclude:
            _record_rejected(rec, now_s, code)
            result["auto_excluded"] += 1
            result["auto_exclude_by_code"][code] = result["auto_exclude_by_code"].get(code, 0) + 1
            log.append(f"AUTO_EXCLUDE {key}: {code}")
            continue
        if cat != "auto_enrich":
            continue
        enrich_items.append({
            "job_key": key, "employer_id": rec.get("employer_id") or "",
            "role_family": rec.get("role_family") or "",
            "title": rec.get("title") or "",
        })
    result["candidates"] = len(enrich_items)
    if not enrich_items:
        log.append(f"AUTO_ANNOTATE pending={result['pending_before']} excluded={result['auto_excluded']} candidates=0")
        return result

    counts = verified_counts_for(store, now_dt)
    selected, quota = select_candidates(enrich_items, counts, max_per_run)
    result["selected"] = len(selected)
    result["paused_employers"] = quota["paused_employers"]
    result["deferred_quota"] = quota["deferred_quota"]
    if quota["paused_employers"]:
        log.append(f"AUTO_ANNOTATE concentration guard paused employers: {','.join(quota['paused_employers'])}")
    if not selected:
        return result

    # 2) fetch fresh evidence with per-host serial execution (bucketed concurrency)
    if fetch_fn is None:
        from . import collect as collect_mod
        fetch_fn = collect_mod.fetch_job_evidence
        bucket_fn = collect_mod.source_bucket
        run_bucketed = collect_mod.run_bucketed
    else:
        bucket_fn = lambda rec, src: (src or {}).get("employer_id") or rec.get("employer_id") or "x"  # noqa: E731
        run_bucketed = lambda items, bucket_fn_, worker: [worker(x) for x in items]  # noqa: E731

    try:
        supports_cache = "list_cache" in inspect.signature(fetch_fn).parameters
    except Exception:  # noqa: BLE001
        supports_cache = False
    lock = threading.Lock()
    outcome = {"verified": 0, "pending": 0, "closed": 0, "expired": 0, "rejected": 0,
               "errors": 0, "verified_by_employer": {}, "newly_verified": []}
    lc = list_cache if list_cache is not None else {}
    lc_lock = list_cache_lock or threading.Lock()

    def process(item):
        key = item["job_key"]
        rec = store["records"][key]
        src = sources_map.get(rec.get("employer_id")) or {}
        rec_now = now_s if fixed_now else models.iso(models.utc_now())
        try:
            if supports_cache:
                evd = fetch_fn(rec, src, run_dir, stats, rec_now, sleep_ok=sleep_ok,
                               list_cache=lc, list_cache_lock=lc_lock)
            else:
                evd = fetch_fn(rec, src, run_dir, stats, rec_now, sleep_ok=sleep_ok)
        except Exception as e:  # noqa: BLE001 - one job failure must not stop the run
            with lock:
                outcome["errors"] += 1
                log.append(f"AUTO_ANNOTATE {key}: fetch_error={type(e).__name__}")
            return
        with lock:
            res = evaluate_and_apply(rec, src, evd, rec_now, cfg)
            status = res["status"]
            if status in outcome:
                outcome[status] += 1
            if status == "verified":
                emp = rec.get("employer_id") or ""
                outcome["verified_by_employer"][emp] = outcome["verified_by_employer"].get(emp, 0) + 1
                outcome["newly_verified"].append({
                    "job_key": key, "employer_id": emp, "title": rec.get("title"),
                    "role_family": rec.get("role_family"),
                    "compact_rule": rec.get("compact_rule"),
                    "residence_rule": rec.get("residence_rule"),
                })
                log.append(f"AUTO_VERIFIED {key}: 12/12 verified role={rec.get('role_family')} "
                           f"compact={rec.get('compact_rule')}")
            else:
                log.append(f"AUTO_ANNOTATE {key}: {status} reason={res.get('reason')}")

    run_bucketed(selected, lambda it: bucket_fn(store["records"][it["job_key"]],
                                                sources_map.get(store["records"][it["job_key"]].get("employer_id")) or {}),
                 process)
    result["attempted"] = len(selected)
    for k in ("verified", "pending", "closed", "expired", "rejected", "errors"):
        result[k] = outcome[k]
    result["verified_by_employer"] = outcome["verified_by_employer"]
    result["newly_verified"] = outcome["newly_verified"]
    result["max_employer_share"] = max_employer_share(verified_counts_for(store, now_dt))
    log.append(
        f"AUTO_ANNOTATE done pending_before={result['pending_before']} excluded={result['auto_excluded']} "
        f"selected={result['selected']} verified={result['verified']} pending={result['pending']} "
        f"closed={result['closed']} rejected={result['rejected']} errors={result['errors']} "
        f"max_share={result['max_employer_share']}")
    return result
