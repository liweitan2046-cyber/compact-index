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
import inspect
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
    r"\b(?:must|required to|need to|needs to|have to)\s+(?:reside|live|be located|be based)\b|"
    r"\b(?:reside|live)\s+in\s+(?:a\s+|an\s+|the\s+|one\s+of\s+the\s+)?(?:compact|nlc|multistate)\b|"
    r"\bresidents?\s+of\b[^.]{0,80}\b(?:only|required|must)\b|"
    r"\b(?:eligible|open)\s+to\s+residents?\s+of\b|"
    r"\ball\s+(?:u\.?s\.?\s+|united\s+states\s+)?states?\s+except\b|"
    r"\bmust\s+live\s+in\b", re.I)

WEEKEND_FREE_RE = re.compile(
    r"\bno\s+(?:weekends?|evenings?)|weekends?\s+(?:off|not required)|"
    r"\bmonday\s*(?:-|\u2013|\u2014|to|through)\s*friday\b|\bmon\.?\s*-\s*fri\.?\b|"
    r"\bweekdays?\s+only\b", re.I)
WEEKEND_REQ_RE = re.compile(
    r"rotating weekend|weekend\s+(?:rotation|coverage|shift|availability|commitment)|"
    r"\binclude[s]?\s+(?:rotating\s+)?weekends?|\bweekends?\s+(?:are\s+)?required|"
    r"every\s+(?:other\s+)?weekend|must\s+be\s+available[^.]{0,40}weekend|"
    r"holidays?\s*(?:and|&|/)\s*weekends?|weekends?\s*(?:and|&|/)\s*holidays?|"
    r"weekends?\s+may\s+be\s+required", re.I)
TIMEZONE_RE = re.compile(
    r"\b(Eastern|Central|Mountain|Pacific|Alaska|Hawaii)\s*"
    r"(?:Standard\s+|Daylight\s+)?(?:Time|Time\s+Zone|TZ)?\b", re.I)
TZ_EXPLICIT_RE = re.compile(
    r"\b(Eastern|Central|Mountain|Pacific|Alaska|Hawaii)\s*"
    r"(?:Standard\s+|Daylight\s+)?(?:Time|Time\s+Zone|TZ)\b", re.I)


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
    if not remote:
        if FIELD_RE.search(title) or FIELD_RE.search(loc):
            return "auto_exclude", "field_role_not_fully_remote"
        if HOME_CARE_RE.search(title):
            return "auto_exclude", "home_health_or_hospice_no_remote_signal"
        if ONSITE_ADDR_RE.search(loc):
            return "auto_exclude", "onsite_address_no_remote_signal"
        return "human_review", "multi_location_no_remote_signal"
    if not (RN_TITLE_RE.search(title) or re.search(r"nurse|clinical|triage|review", title, re.I)):
        return "human_review", "non_rn_title"
    return "auto_enrich", "explicit_remote_signal"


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


def pick_remote_quote(current_text, structured, site):
    """Return a verbatim remote sentence or the structured remote field."""
    cands = []
    for s in sentences(current_text):
        if not verify.REMOTE_RE.search(s):
            continue
        ok, ev, _note = verify.remote_semantic_ok(s, current_text, structured, site)
        if ok and ev:
            score = 0
            if re.search(r"fully remote|100%\s*remote|100 percent remote|completely remote", s, re.I):
                score += 3
            elif re.search(r"remote", s, re.I):
                score += 2
            if verify.hybrid_matches(s):
                score -= 5
            cands.append((score, -len(s), s))
    if cands:
        cands.sort(reverse=True)
        return cands[0][2]
    ok, ev, _note = verify.remote_semantic_ok("", current_text, structured, site)
    if ok and ev:
        return ev
    return ""


def pick_license_quotes(current_text):
    """Return (license_quote, license_block_quote, combined, error)."""
    cands = []
    for s in sentences(current_text):
        ok, _note = verify.rn_semantic_ok(s, current_text)
        if not ok:
            continue
        rule, pref, conflict, _notes = verify.classify_compact(s)
        if conflict:
            continue
        compact = bool(re.search(r"compact|multistate|multi-state|\bnlc\b|\benlc\b", s, re.I))
        qualify = bool(re.search(r"\b(active|current|unrestricted|required|must|hold)\b", s, re.I))
        score = (4 if compact else 0) + (1 if qualify else 0)
        cands.append((score, -len(s), s))
    if not cands:
        return "", "", "", "rn_evidence_insufficient"
    cands.sort(reverse=True)
    best = cands[0][2]
    block = ""
    for _score, _neg, s in cands[1:]:
        if s == best:
            continue
        if not re.search(r"compact|multistate|multi-state|\bnlc\b|\benlc\b", s, re.I):
            continue
        combo = best + " " + s
        _rule, _pref, conflict, _notes = verify.classify_compact(combo)
        if not conflict:
            block = s
            break
    combined = best + (" " + block if block else "")
    _rule, _pref, conflict, _notes = verify.classify_compact(combined)
    if conflict:
        return "", "", "", "compact_statement_conflict"
    return best, block, combined, ""


def pick_residence(text):
    """Derive (rule, allowed_residence_states) from fresh text using residence.py."""
    parsed_hits = []
    for s in sentences(text):
        if not RESIDENCE_STRONG_RE.search(s):
            continue
        if re.search(r"\b(?:ability|able|preferred|preferably|may|might)\b", s, re.I):
            continue
        m = re.search(
            r"(?:reside|live|be located|be based|residents?\s+of|"
            r"all\s+(?:u\.?s\.?\s+|united\s+states\s+)?states?\s+except|states?\s+except)\b.*$",
            s, re.I)
        phrase = (m.group(0) if m else s).strip(" .;:-")
        phrase = re.sub(r"^(?:reside|live|be located|be based)\s+in\s+", "", phrase, flags=re.I)
        phrase = re.sub(r"^residents?\s+of\s+", "", phrase, flags=re.I)
        phrase = re.sub(r"^(?:one\s+of\s+the|a|an|the)\s+", "", phrase, flags=re.I)
        phrase = phrase.strip(" .;:-")
        variants = [phrase]
        if " and " in phrase:
            variants.append(phrase.split(" and ", 1)[0].strip(" .;:-"))
        if "," in phrase:
            variants.append(phrase.split(",", 1)[0].strip(" .;:-"))
        parsed = None
        used = ""
        for cand in variants:
            if not cand:
                continue
            res = residence_mod.parse_residence(cand, "restricted_states")
            if res.get("residence_parse_status") == "parsed":
                parsed = res
                used = cand
                break
        if parsed is None:
            return {"error": "residence_ambiguous", "rule": "", "allowed": ""}
        parsed_hits.append((s, used, parsed))
    if not parsed_hits:
        return {"error": None, "rule": "not_stated", "allowed": ""}
    rules = set()
    allowed_texts = set()
    for s, used, parsed in parsed_hits:
        scope = parsed.get("residence_scope")
        codes = parsed.get("allowed_residence_state_codes") or []
        if scope == "listed_states" and len(codes) == 1 and re.search(r"must\s+(?:live|reside)", s, re.I):
            rule = "required_in_state"
        else:
            rule = "restricted_states"
        rules.add(rule)
        allowed_texts.add(used)
    if len(rules) > 1 or len(allowed_texts) > 1:
        return {"error": "residence_ambiguous", "rule": "", "allowed": ""}
    return {"error": None, "rule": next(iter(rules)), "allowed": next(iter(allowed_texts))}


def weekend_rule(text):
    t = verify.norm(text)
    if not t:
        return "unclear"
    if WEEKEND_REQ_RE.search(t):
        return "required"
    if WEEKEND_FREE_RE.search(t):
        return "explicitly_free"
    return "unclear"


def extract_timezone(text):
    m = TZ_EXPLICIT_RE.search(text or "")
    if m:
        return f"{m.group(1).title()} Time"
    return ""


def extract_shift(text):
    for s in sentences(text):
        if re.search(r"\b(shift|schedule|hours)\b", s, re.I) and len(s) <= 220:
            return s
    return ""


def extract_salary(text):
    for s in sentences(text):
        if re.search(r"\$\s?\d[\d,.]*", s) and re.search(
                r"hour|hourly|/hr|salary|annually|per year|/year|a year|week|pay range|compensation", s, re.I):
            return s[:200]
    m = re.search(
        r"\$\s?\d[\d,.]*(?:\s*(?:-|\u2013|to)\s*\$?\s?\d[\d,.]*)?\s*"
        r"(?:per hour|/hour|/hr|hourly|per year|/year|annually|a year)", text or "", re.I)
    return m.group(0) if m else ""


def extract_experience(text):
    req = ""
    pref = ""
    for s in sentences(text):
        low = s.lower()
        if not re.search(r"\b(?:\d+\+?|\d+\s*-\s*\d+)\s*years?\b|years?\s+of\s+(?:recent\s+)?experience", low):
            continue
        if ("preferred" in low or "a plus" in low) and not req:
            pref = s[:180]
            continue
        if not req and not ("preferred" in low or "a plus" in low):
            req = s[:180]
    return req, pref


def extract_travel(text):
    t = text or ""
    if re.search(r"\bno\s+travel\b|\btravel\s+(?:is\s+)?not\s+required\b|\bno\s+travel\s+required\b", t, re.I):
        return "not required"
    if re.search(r"\btravel\s+(?:is\s+)?required\b|\bup\s+to\s+\d+\s*%\s*travel\b|\b\d+\s*%\s*travel\b", t, re.I):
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
    remote_quote = pick_remote_quote(text, structured, site)
    if not remote_quote:
        return {"ann": None, "reason": "remote_evidence_insufficient"}
    license_quote, license_block_quote, combined, err = pick_license_quotes(text)
    if err:
        return {"ann": None, "reason": err}
    derived_rule, derived_pref, conflict, _notes = verify.classify_compact(combined)
    if conflict:
        return {"ann": None, "reason": "compact_statement_conflict"}
    res = pick_residence(text)
    if res.get("error"):
        return {"ann": None, "reason": res["error"]}
    req_exp, pref_exp = extract_experience(text)
    role_family = infer_role_family(rec.get("title") or "", text)
    title = rec.get("title") or ""
    posted = str(rec.get("posted_at") or "").strip()
    now_dt = models.parse_utc(now_s)
    pd = models.parse_utc(posted) if posted else None
    if pd is None or (now_dt is not None and pd > now_dt):
        posted = (now_s or "")[:10]
    ann = {
        "role_family": role_family,
        "remote_quote": remote_quote,
        "license_quote": license_quote,
        "rn_quote": license_quote,
        "license_block_quote": license_block_quote,
        "compact_evidence_quote": "",
        "compact_rule": derived_rule,
        "compact_preferred": bool(derived_pref),
        "specified_licenses": (
            "RN with Compact / multistate license evidence in posting"
            if re.search(r"compact|multistate|multi-state|\bnlc\b|\benlc\b", license_quote, re.I)
            else "Registered Nurse (RN) license"
        ),
        "conflict": "",
        "location_label": extract_location_label(rec, structured),
        "residence_rule": res["rule"],
        "allowed_residence_states": res["allowed"],
        "weekend_rule": weekend_rule(text),
        "work_timezone": extract_timezone(text) or "not stated",
        "shift_text": extract_shift(text) or "not stated",
        "required_experience": req_exp or "not stated",
        "preferred_experience": pref_exp or "not stated",
        "specialty": {
            "utilization_review": "Utilization review",
            "telephone_triage": "Telephone triage",
            "case_management": "Case management",
        }.get(role_family, "Case management"),
        "travel": extract_travel(text),
        "salary_text": extract_salary(text) or "not stated",
        "posted_at": posted,
        "expires_at": rec.get("expires_at") or "",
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
    progressed = True
    while len(selected) < max_per_run and progressed:
        progressed = False
        for emp in order:
            if len(selected) >= max_per_run:
                break
            if emp in paused or not buckets[emp]:
                continue
            # Concentration is judged against the actual verified baseline of
            # this run (picked-but-unverified candidates must not dilute it).
            cv = counts.get(emp, 0)
            if concentration_blocked(cv, total, min_verified, cap_share):
                paused.add(emp)
                continue
            selected.append(buckets[emp].pop(0))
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
    current_text = evd.get("current_text") or ""
    structured = evd.get("structured") or {}
    built = build_annotations(rec, src, evd, now_s)
    ann = built.get("ann")
    rec_eval = dict(rec)
    rec_eval["current_text"] = current_text
    rec_eval["structured"] = structured
    rec_eval["allowed_hosts"] = rec.get("allowed_hosts") or src_mod.allowed_hosts_for_source(
        src or {}, rec.get("source_job_id") or "")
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
