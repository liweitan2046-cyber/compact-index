# -*- coding: utf-8 -*-
"""Structured residence-requirement parsing for remote RN job records.

This module lives in the *data processing layer* so neither the static
builder nor the browser has to guess residence rules from raw employer prose
with a single regex.  ``publish.public_job`` projects the structured fields
below into the public payload:

    residence_scope               not_stated | all_us_except | nlc_states |
                                  nlc_states_except | listed_states | unknown
    allowed_residence_state_codes list of two-letter state/DC codes
    excluded_residence_state_codes list of explicitly excluded codes
    residence_restrictions_text   regional / commute limitation (verbatim note)
    residence_evidence            original employer residence wording
    residence_parse_status        parsed | not_stated | ambiguous

Design rules
------------
* Exclusion wins over a broad scope: ``All U.S. states except California and
  Texas`` excludes both; ``NLC states except TX`` excludes Texas.
* NLC scope uses only *active* NLC members from ``data/compact-states.json``
  (never implementing / pending / non-member jurisdictions).
* Full official state names, two-letter codes, District of Columbia aliases
  and case differences are supported.
* Ordinary English sentences are never mined for two-letter codes: a value is
  only parsed as an explicit list when the *entire* cleaned wording is a list
  of states (plus connectors and parenthetical notes).  Anything else is
  ``ambiguous`` with no allowed states, so it can never match a state filter.
* A parenthetical note such as ``TX (El Paso area)`` keeps the state candidate
  and preserves the restriction text separately; the UI must show the limit
  and must not present it as unrestricted statewide eligibility.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPACT_STATES_PATH = ROOT / "data" / "compact-states.json"

STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana",
    "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
    "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming",
}
ALL_STATE_CODES = sorted(STATE_NAMES.keys())
ALL_STATE_CODES_DISPLAY = [c for c in STATE_NAMES if c != "DC"]  # preserves insertion order

# Full-name lookup (lowercase, punctuation-free) -> code.
_NAME_TO_CODE: dict[str, str] = {}
for _code, _name in STATE_NAMES.items():
    _NAME_TO_CODE[_name.lower()] = _code
_NAME_TO_CODE["washington dc"] = "DC"
_NAME_TO_CODE["washington d c"] = "DC"
_NAME_TO_CODE["washington dc."] = "DC"
_NAME_TO_CODE["district of columbia"] = "DC"
_NAME_TO_CODE["d c"] = "DC"
_NAME_TO_CODE["d.c."] = "DC"
_NAME_TO_CODE["dc"] = "DC"

# Lowercase two-letter tokens that are ordinary English words; they must never
# be read as state codes unless the entire value is an unambiguous code list
# and the token was written in uppercase in the source.
COMMON_WORD_CODES = {"in", "or", "me", "hi", "ok", "la", "de", "id", "oh", "no", "co", "ma", "pa", "md", "ms", "mt", "ne", "nd", "nv", "ny", "ri", "sc", "sd", "tn", "tx", "ut", "va", "vt", "wa", "wi", "wv", "wy", "al", "ak", "az", "ar", "ca", "ct", "fl", "ga", "ia", "il", "ks", "ky", "mi", "mn", "mo", "nc", "nh", "nj", "nm"}
# True English words that collide with state codes (used to reject lowercase
# prose tokens); other lowercase codes such as "tx" are accepted in lists.
ENGLISH_WORD_CODES = {"in", "or", "me", "hi", "ok", "la", "de", "id", "oh", "no", "as", "at", "be", "by", "do", "go", "he", "if", "is", "it", "my", "of", "on", "so", "to", "up", "us", "we"}

UNCERTAIN_RE = re.compile(
    r"\b(prefer(?:red|s)?|preferably|may|might|depending|flexible|negotiable|possibly|ideally|encouraged|not\s+required|optional)\b",
    re.I,
)
NOT_STATED_RE = re.compile(
    r"^(?:residence(?:\s+requirement)?\s*[:\-]?\s*)?(?:not\s+stated|not\s+specified|not\s+listed|none(?:\s+stated)?|n/?a|unknown|"
    r"remote(?:\s*[-–—]?\s*(?:u\.?s\.?a?\.?|united\s+states))?|"
    r"(?:u\.?s\.?|united\s+states)(?:\s+(?:only|remote))?)$",
    re.I,
)
TERRITORY_NOTE_RE = re.compile(
    r"^(?:u\.?s\.?|united\s+states)\s+territories?\s*(?:are\s+|is\s+)?(?:excluded|not\s+included|excluded\s+from\s+scope)?\.?$|"
    r"^(?:excluding|excludes?)\s+(?:u\.?s\.?|united\s+states)\s+territories?\.?$",
    re.I,
)
ALL_EXCEPT_RE = re.compile(
    r"^(?:all\s+)?(?:(?:u\.?s\.?|united\s+states)\s+)?states?\s+"
    r"(?:except(?:\s+for)?|excluding|other\s+than|but\s+not|minus|outside(?:\s+of)?)\s+(.+)$",
    re.I,
)
NLC_HEAD_RE = re.compile(
    r"^(?:the\s+)?(?:e?nlc|nurse\s+licensure\s+compact|compact(?:\s+(?:nlc|enlc))?)\s+"
    r"(?:member\s+)?(?:compact\s+)?states?$",
    re.I,
)
NLC_EXCEPT_SPLIT_RE = re.compile(
    r"^(?P<head>.*?)\s+(?:except(?:\s+for)?|excluding|other\s+than|but\s+not|minus|without)\s+(?P<tail>.+)$",
    re.I,
)
LEADING_PREFIX_RE = re.compile(
    r"^(?:explicitly\s+|only\s+|strictly\s+)?(?:"
    r"restricted\s+to|limited\s+to|open\s+only\s+to|only\s+open\s+to|only\s+for|only\s+residents?\s+of|"
    r"must\s+(?:live|reside)\s+in|reside\s+in|residents?\s+of|residence\s+(?:is\s+)?(?:limited\s+to|restricted\s+to)|"
    r"available\s+to\s+residents?\s+of|candidates?\s+must\s+(?:live|reside)\s+in)\s+"
    r"|^only\s+",
    re.I,
)

# ---------------------------------------------------------------------------
# Parenthetical note classification (M2.3 final fix)
#
# A parenthetical is NOT automatically a harmless remark.  It may carry a
# regional/commuting limit, a state exclusion, an eligibility negation, an
# extra allowed-state condition, or wording too complex to parse reliably.
# Exclusions always win over the surrounding allowed scope; anything we cannot
# classify safely fails closed (ambiguous, matches no state filter).
# ---------------------------------------------------------------------------
ALL_STATES_ONLY_RE = re.compile(
    r"^(?:all|any|the)\s+(?:(?:u\.?s\.?|united\s+states)\s+)?states?"
    r"(?:\s+(?:only|nationwide|in\s+the\s+u\.?s\.?))?$",
    re.I,
)
BARE_NEGATION_NOTE_RE = re.compile(
    r"^(?:not\s+(?:eligible|available|permitted|allowed|open|accepted)|ineligible|"
    r"cannot\s+reside(?:\s+here)?|can't\s+reside|no\s+residents?)[.!]?$",
    re.I,
)
NOTE_NEGATION_RE = re.compile(
    r"\b(?:except(?:\s+for)?|excluding|excluded|excludes?|other\s+than|but\s+not|minus|without|"
    r"not\s+eligible|ineligible|not\s+available|not\s+permitted|not\s+allowed|not\s+open|"
    r"cannot\s+reside|can't\s+reside|not\s+accept(?:ed|ing)?|no\s+longer\s+available)\b",
    re.I,
)
NOTE_ALLOW_RE = re.compile(
    r"^(?:also\s+)?(?:allows?|accepts?|permits?|eligible\s+in|open\s+to|includes?|plus|or)\s+(.+)$",
    re.I,
)
NOTE_RESTRICTION_RE = re.compile(
    r"\b(?:area|region|county|city|metro(?:politan)?|commut(?:e|ing)|distance|miles?|near|office|"
    r"locations?|radius|local|zip|campus|site|territor(?:y|ies))\b|"
    r"must\s+reside\s+in\s+a\s+compact(?:\s+nlc)?\s+state",
    re.I,
)
NOTE_COMPLEX_RE = re.compile(
    r"\b(?:if|unless|only\s+if|provided|subject|depending|prefer(?:red|s)?|may|might|consider|"
    r"license|licence|hours?|shift|case|required|requires|certification|experience|degree|conditional)\b",
    re.I,
)


def _classify_note(note: str):
    """Classify a parenthetical note -> (kind, codes).

    kind is one of:
      exclude       codes explicitly excluded by the note (exclusion wins)
      allow         codes explicitly added by the note
      head_excluded bare eligibility negation applying to the head state list
      restriction   regional / commuting / scope remark kept verbatim
      unknown       cannot be classified reliably -> fail closed
      empty         blank note
    """
    text = _collapse(note).strip(" .;")
    if not text:
        return "empty", []
    if BARE_NEGATION_NOTE_RE.match(text):
        return "head_excluded", []
    if NOTE_NEGATION_RE.search(text):
        stripped = text
        stripped = re.sub(
            r"\b(?:also\s+)?(?:except(?:\s+for)?|excluding|other\s+than|but\s+not|minus|without)\b",
            " ", stripped, flags=re.I)
        stripped = re.sub(r"\b(?:also\s+)?(?:excludes?|excluded)\b", " ", stripped, flags=re.I)
        stripped = re.sub(
            r"\b(?:not\s+(?:eligible|available|permitted|allowed|open|accepted)|ineligible|"
            r"cannot\s+reside(?:\s+here)?|can't\s+reside)(?:\s+(?:in|to|for|from))?\b",
            " ", stripped, flags=re.I)
        stripped = re.sub(
            r"^(?:residents?\s+of|applicants?\s+(?:in|from|residing\s+in))\s+",
            " ", stripped, flags=re.I)
        stripped = re.sub(
            r"\b(?:residents?|applicants?|candidates?|employees?|workers?)\b",
            " ", stripped, flags=re.I)
        stripped = re.sub(r"^(?:the\s+)?states?\s+of\s+", " ", stripped, flags=re.I)
        stripped = _collapse(stripped).strip(" :;,-\u2013\u2014.!")
        codes, err = _parse_state_list(stripped)
        if not err and codes:
            return "exclude", codes
        return "unknown", []
    if NOTE_COMPLEX_RE.search(text):
        return "unknown", []
    m = NOTE_ALLOW_RE.match(text)
    if m:
        codes, err = _parse_state_list(m.group(1))
        if not err and codes:
            return "allow", codes
        return "unknown", []
    if NOTE_RESTRICTION_RE.search(text):
        return "restriction", []
    return "unknown", []


def _collapse(value) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


@lru_cache(maxsize=1)
def nlc_active_states() -> tuple[str, ...]:
    """Active NLC member state codes from the project's own dataset only."""
    try:
        payload = json.loads(COMPACT_STATES_PATH.read_text(encoding="utf-8"))
        records = payload.get("records") or []
        codes = sorted({
            str(r.get("state_code") or "").upper()
            for r in records
            if str(r.get("compact_slug") or "") == "nlc"
            and str(r.get("status") or "") == "active"
            and str(r.get("state_code") or "").upper() in STATE_NAMES
        })
        return tuple(codes)
    except Exception:
        return tuple()


def _replace_names(text: str) -> str:
    """Replace full state names (and DC aliases) with codes."""
    s = text
    # DC aliases with punctuation first.
    s = re.sub(r"\bwashington\s*,?\s*d\.?\s*c\.?\b", " DC ", s, flags=re.I)
    s = re.sub(r"\bdistrict\s+of\s+columbia\b", " DC ", s, flags=re.I)
    # "Washington state" -> WA; plain "Washington" stays unresolved (ambiguous
    # between the state and Washington, D.C.).
    s = re.sub(r"\bwashington\s+state\b", " WA ", s, flags=re.I)
    # Full names, longest first, on word boundaries.
    for name in sorted(_NAME_TO_CODE, key=len, reverse=True):
        if len(name) <= 3:
            continue
        code = _NAME_TO_CODE[name]
        s = re.sub(r"(?<![A-Za-z])" + re.escape(name) + r"(?![A-Za-z])", f" {code} ", s, flags=re.I)
    return s


def _parse_state_list(text: str):
    """Parse a pure list of states; return (codes, error) preserving order.

    Returns ``(None, reason)`` if any meaningful token is not a state.
    """
    raw = _collapse(text)
    if not raw:
        return None, "empty"
    if UNCERTAIN_RE.search(raw):
        return None, "uncertain_wording"
    s = _replace_names(raw)
    # Remove list connectors and punctuation. "OR" in upper case is the
    # two-letter code for Oregon after state-name replacement, so only the
    # lower-case English conjunction is removed.
    s = re.sub(r"\band\b", ",", s, flags=re.I)
    s = re.sub(r"\bor\b", ",", s)
    s = re.sub(r"[\/|&]+", ",", s)
    tokens = [t.strip(" .") for t in re.split(r"[,;]+", s)]
    tokens = [t for t in tokens if t]
    if not tokens:
        return None, "no_tokens"
    codes: list[str] = []
    for tok in tokens:
        t = tok.strip()
        # A token may contain multiple codes separated by whitespace after
        # full-name replacement (e.g. " CA  TX "), but raw multi-word prose
        # must not be accepted unless every word is itself a code.
        parts = t.split()
        if not parts:
            continue
        for i, p in enumerate(parts):
            if p == "DC":
                code = "DC"
            elif len(p) == 2 and p.isalpha() and p.upper() in STATE_NAMES:
                up = p.upper()
                if p.isupper() or p.istitle():
                    code = up
                else:
                    # lower-case code token: accept only non-English-word codes
                    if p.lower() in ENGLISH_WORD_CODES:
                        return None, "ambiguous_word:" + p
                    code = up
                if code == "WA" and p.lower() == "washington":
                    return None, "ambiguous_washington"
            else:
                return None, "not_a_state:" + p[:24]
            # After name replacement a single token can only be one code; a raw
            # two-letter token is checked for original uppercase above.
            if code not in ALL_STATE_CODES:
                return None, "unknown_code:" + p[:12]
            if code not in codes:
                codes.append(code)
    if not codes:
        return None, "no_codes"
    return codes, None


def _strip_parentheticals(segment: str):
    notes = []

    def repl(m):
        note = _collapse(m.group(1))
        if note:
            notes.append(note)
        return " "

    cleaned = re.sub(r"\(([^()]*)\)", repl, segment)
    return _collapse(cleaned), notes


def parse_residence(allowed_residence_states, residence_rule="not_stated", nlc_active=None) -> dict:
    """Parse employer residence wording into the structured contract fields."""
    raw = _collapse(allowed_residence_states)
    rule = _collapse(residence_rule).lower() or "not_stated"
    active = list(nlc_active) if nlc_active is not None else list(nlc_active_states())

    def result(scope, allowed, excluded, restrictions, status, evidence=None):
        return {
            "residence_scope": scope,
            "allowed_residence_state_codes": list(allowed),
            "excluded_residence_state_codes": list(excluded),
            "residence_restrictions_text": restrictions or "",
            "residence_evidence": raw if evidence is None else evidence,
            "residence_parse_status": status,
        }

    if rule == "restricted_time_zones":
        # A time-zone residence restriction is not a state list. Because the
        # public schema requires allowed_residence_states to stay unknown for
        # this rule, returning "not_stated" here would hide an explicit
        # restriction; fail closed as ambiguous so no state filter matches.
        return result("unknown", [], [], "", "ambiguous", raw)

    if not raw or NOT_STATED_RE.match(raw) or raw.strip(" .").lower() in {"unknown", "not stated", "not_stated", "n/a"}:
        return result("not_stated", [], [], "", "not_stated", raw)

    # Split top-level segments on semicolons, keeping parenthetical notes per
    # segment so "CA; NV (within ...)" attaches the note to the whole list.
    segments = [seg.strip() for seg in raw.split(";") if seg.strip()]
    notes_all: list[str] = []
    cleaned_segments: list[str] = []
    note_exclusions: list[str] = []
    note_allows: list[str] = []
    note_head_excluded = False
    note_unknown = False
    for seg in segments:
        cleaned, notes = _strip_parentheticals(seg)
        for note in notes:
            kind, codes = _classify_note(note)
            if kind == "exclude":
                for c in codes:
                    if c not in note_exclusions:
                        note_exclusions.append(c)
            elif kind == "allow":
                for c in codes:
                    if c not in note_allows:
                        note_allows.append(c)
            elif kind == "head_excluded":
                note_head_excluded = True
            elif kind == "unknown":
                note_unknown = True
            notes_all.append(note)
        if cleaned:
            cleaned_segments.append(cleaned)
    restrictions = "; ".join(notes_all)

    if any(UNCERTAIN_RE.search(seg) for seg in cleaned_segments) or UNCERTAIN_RE.search(" ".join(notes_all)):
        return result("unknown", [], [], restrictions, "ambiguous")

    def apply_notes(scope, allowed, excluded, kind):
        """Apply classified parenthetical facts to a parsed base scope."""
        allowed = list(allowed)
        excluded = list(excluded)
        if note_unknown:
            for c in note_exclusions:
                if c not in excluded:
                    excluded.append(c)
            return result("unknown", [], excluded, restrictions, "ambiguous")
        if note_head_excluded:
            if kind == "listed":
                for c in allowed:
                    if c not in excluded:
                        excluded.append(c)
            return result("unknown", [], excluded, restrictions, "ambiguous")
        for c in note_exclusions:
            if c not in excluded:
                excluded.append(c)
        for c in note_allows:
            if c not in allowed:
                allowed.append(c)
        allowed = [c for c in allowed if c not in excluded]
        if not allowed:
            return result("unknown", [], excluded, restrictions, "ambiguous")
        if kind == "nlc":
            scope = "nlc_states_except" if excluded else "nlc_states"
        elif kind == "all":
            scope = "all_us_except"
        else:
            scope = "listed_states"
        return result(scope, allowed, excluded, restrictions, "parsed")

    territory_notes = []
    substantive = []
    for seg in cleaned_segments:
        if TERRITORY_NOTE_RE.match(seg):
            territory_notes.append(seg.strip(" ."))
            continue
        # "U.S. Territories excluded" inside a segment after a comma.
        subparts = [p.strip() for p in re.split(r",(?![^()]*\))", seg) if p.strip()]
        if len(subparts) > 1 and subparts[0].lower().startswith(("all u.s. states except", "all us states except", "all united states except")):
            # Keep the exclusion tail together; don't split "All U.S. states except AK, DE".
            substantive.append(seg)
        else:
            kept = []
            for p in subparts:
                if TERRITORY_NOTE_RE.match(p):
                    territory_notes.append(p.strip(" ."))
                else:
                    kept.append(p)
            if kept:
                substantive.append(", ".join(kept))
    if territory_notes:
        extra = "; ".join(territory_notes)
        restrictions = (restrictions + "; " if restrictions else "") + extra

    if not substantive:
        return result("unknown", [], [], restrictions, "ambiguous")

    # 1) All U.S. states except ... / All states (excluding ...)
    if len(substantive) == 1:
        m = ALL_EXCEPT_RE.match(substantive[0])
        if m:
            tail = m.group(1).strip()
            excluded, err = _parse_state_list(tail)
            if err or not excluded:
                return result("unknown", [], [], restrictions, "ambiguous")
            allowed = [c for c in ALL_STATE_CODES if c not in excluded]
            return apply_notes("all_us_except", allowed, excluded, "all")
        if ALL_STATES_ONLY_RE.match(substantive[0]):
            return apply_notes("all_us_except", list(ALL_STATE_CODES), [], "all")

    # 2) NLC / compact states [except ...]
    nlc_segments = []
    non_nlc_segments = []
    for seg in substantive:
        # NLC wording may carry "except ..." after the head.
        head_candidate = seg
        if NLC_HEAD_RE.match(seg):
            nlc_segments.append((seg, None))
            continue
        m = NLC_EXCEPT_SPLIT_RE.match(seg)
        if m and NLC_HEAD_RE.match(m.group("head").strip()):
            nlc_segments.append((m.group("head").strip(), m.group("tail").strip()))
            continue
        non_nlc_segments.append(seg)

    if nlc_segments:
        if non_nlc_segments:
            return result("unknown", [], [], restrictions, "ambiguous")
        excluded: list[str] = []
        for _head, tail in nlc_segments:
            if tail is None:
                continue
            ex, err = _parse_state_list(tail)
            if err or not ex:
                return result("unknown", [], [], restrictions, "ambiguous")
            for c in ex:
                if c not in excluded:
                    excluded.append(c)
        base = list(active)
        allowed = [c for c in base if c not in excluded]
        if not allowed:
            return result("unknown", [], excluded, restrictions, "ambiguous")
        return apply_notes("nlc", allowed, excluded, "nlc")

    # 3) Explicit list (possibly multiple semicolon segments)
    all_codes: list[str] = []
    for seg in substantive:
        s = LEADING_PREFIX_RE.sub("", seg, count=1).strip()
        codes, err = _parse_state_list(s)
        if err or not codes:
            return result("unknown", [], [], restrictions, "ambiguous")
        for c in codes:
            if c not in all_codes:
                all_codes.append(c)
    if not all_codes:
        return result("unknown", [], [], restrictions, "ambiguous")
    # If the rule says not_stated but the wording is a clear state list, the
    # employer wording wins (structured from evidence, not guessed).
    return apply_notes("listed", all_codes, [], "listed")


def enrich_job_residence(job: dict, nlc_active=None) -> dict:
    """Return a copy of ``job`` with derived residence fields filled in."""
    out = dict(job or {})
    parsed = parse_residence(out.get("allowed_residence_states"), out.get("residence_rule", "not_stated"), nlc_active)
    out.update(parsed)
    return out


def describe_residence(job: dict, short: bool = True) -> str:
    """Human-readable residence summary consistent with remote-rn.js."""
    status = str(job.get("residence_parse_status") or "")
    rule = str(job.get("residence_rule") or "not_stated")
    scope = str(job.get("residence_scope") or "")
    allowed = job.get("allowed_residence_state_codes") or []
    excluded = job.get("excluded_residence_state_codes") or []
    restrictions = str(job.get("residence_restrictions_text") or "").strip()
    if status in ("", "not_stated") or (not scope or scope == "not_stated"):
        return "Not stated"
    if status == "ambiguous" or scope == "unknown":
        return "Wording unclear \u2014 confirm with employer" if rule != "not_stated" else "Not stated"
    codes = ", ".join(str(c) for c in allowed)
    exc = ", ".join(str(c) for c in excluded)
    if scope == "all_us_except":
        base = "All states except " + (exc or "none listed")
        return base + (" (" + restrictions + ")" if restrictions else "")
    if scope == "nlc_states":
        base = "Restricted to: NLC member states"
        return base + (" (" + restrictions + ")" if restrictions else "")
    if scope == "nlc_states_except":
        base = "Restricted to: NLC member states except " + (exc or "none listed")
        return base + (" (" + restrictions + ")" if restrictions else "")
    base = {
        "required_in_state": "Must live in: ",
        "restricted_states": "Restricted to: ",
        "restricted_to_posting_locations": "Near posted locations: ",
    }.get(rule, "Listed states: ")
    if restrictions:
        return base + codes + " \u2014 " + restrictions + " (not all of " + codes + ")"
    return base + codes


def state_matches(parsed: dict, code: str) -> bool:
    """State-filter matching over structured facts; exclusion wins, unknown fails closed."""
    if not code:
        return True
    if not isinstance(parsed, dict):
        return False
    if parsed.get("residence_parse_status") != "parsed":
        return False
    if code in (parsed.get("excluded_residence_state_codes") or []):
        return False
    return code in (parsed.get("allowed_residence_state_codes") or [])
