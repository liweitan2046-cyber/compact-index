# -*- coding: utf-8 -*-
"""M5.1 independent verification rules.

Every conclusion is computed from the FRESH raw evidence bundle (official page /
ATS record, apply entry response, saved evidence files) plus candidate
annotations. A stored `status == verified` is never used as proof.

Semantic fixes vs QA-01.1:
  * RN evidence must be an RN qualification sentence (not a remote sentence).
  * Remote evidence must be a remote work arrangement sentence/structured field
    (not an RN license sentence), and hybrid/onsite wording blocks it.
  * Compact License classification is DERIVED from the license evidence text and
    compared with the annotation: required / accepted / not_accepted / unclear,
    plus an independent `compact_preferred` flag. "preferred", "ability to
    obtain", "license in a compact state", NLC membership and remote location
    never imply required/accepted.
  * Employer deadlines (`expires_at`) and 48h verification TTL are enforced.
  * Evidence must be fresh: fetched_at must not be in the future, must be within
    the TTL, and quotes must appear in the freshly fetched official content
    (historical snapshots cannot prove current requirements).
"""
import gzip
import html
import json
import os
import re
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKDAY_SITES = ("workday", "centene", "cvs", "magellan")
JP_REQUIRED_SITES = ("centene", "cvs", "uhg", "acentra", "newport", "magellan")
ATS_API_KINDS = ("ats_api", "workday_cxs_record")

ROLE_FAMILIES = ("utilization_review", "case_management", "telephone_triage")
REMOTE_TYPES = ("fully_remote",)
COMPACT_RULES = ("required", "accepted", "not_accepted", "unclear")
RESIDENCE_RULES = ("not_stated", "required_in_state", "restricted_to_posting_locations",
                   "restricted_states", "restricted_time_zones")
WEEKEND_RULES = ("required", "explicitly_free", "unclear")

CLOSED_PATTERNS = [
    "has been filled", "position has been filled", "no longer accepting applications",
    "no longer available", "job is no longer", "this job is no longer",
    "job posting has closed", "posting is closed", "this posting is closed",
    "job not found", "the job you are looking for", "job you are trying to apply for",
]
CLOSED_TITLE_PATTERNS = [
    "has been filled", "no longer available", "no longer accepting", "job not found",
    "position has been filled", "page not found", "404", "search jobs", "job search",
    "custom job error",
]

OFFICIAL_HOSTS = {
    "centene": ["jobs.centene.com"],
    "cvs": ["jobs.cvshealth.com"],
    "uhg": ["careers.unitedhealthgroup.com"],
    "magellan": ["careers.magellanhealth.com"],
    "acentra": ["careers.acentra.com", "careers-acentra.icims.com"],
    "newport": ["careers.newporthealthcare.com", "careers-newportacademy.icims.com"],
    "lever": ["jobs.lever.co", "api.lever.co"],
    "greenhouse-oscar": ["oscarhealth.com", "job-boards.greenhouse.io", "boards-api.greenhouse.io"],
    "greenhouse-pointc": ["job-boards.greenhouse.io", "boards-api.greenhouse.io"],
    "workday": ["elevancehealth.wd1.myworkdayjobs.com", "highmarkhealth.wd1.myworkdayjobs.com"],
}
APPLY_HOSTS = {
    "centene": ["centene.wd5.myworkdayjobs.com"],
    "cvs": ["cvshealth.wd1.myworkdayjobs.com"],
    "magellan": ["magellanhealth.wd5.myworkdayjobs.com"],
    "workday": ["elevancehealth.wd1.myworkdayjobs.com", "highmarkhealth.wd1.myworkdayjobs.com"],
    "uhg": ["uhg.taleo.net"],
    "acentra": ["careers-acentra.icims.com"],
    "newport": ["careers-newportacademy.icims.com"],
    "lever": ["jobs.lever.co"],
    "greenhouse-oscar": ["job-boards.greenhouse.io"],
    "greenhouse-pointc": ["job-boards.greenhouse.io"],
}

REMOTE_RE = re.compile(
    r"\b(remote|remotely|work from home|working at home|work at home|telecommute|telecommuting|virtual|virtually)\b", re.I)
REMOTE_CARE_ONLY_RE = re.compile(
    r"\bremote\s+(care|medical|clinical|health|monitoring|patient|support services|treatment)\b", re.I)
HYBRID_RE = re.compile(
    r"\bhybrid\b|in[- ]office|\bon[- ]?site\s+(required|work|position)|\bonsite\s+(required|work|position)|"
    r"\b\d+\s*days?\s*(a|per)\s*week\s+(in|at)\s+(the\s+)?office|\brelocation\s+required", re.I)
# Generic employer benefits boilerplate that lists possible work-schedule types
# (e.g. "a flexible approach to work with remote, hybrid, field or office work
# schedules") is not a job-specific onsite/hybrid requirement.
HYBRID_BOILERPLATE_RE = re.compile(
    r"flexible approach to work|remote,\s*hybrid,\s*field\s+or\s+office|hybrid,\s*field\s+or\s+office|"
    r"remote,\s*hybrid,\s*(field|office)", re.I)


def hybrid_matches(text):
    """Return job-specific hybrid/onsite requirement matches (boilerplate excluded)."""
    t = norm(text)
    out = []
    for m in HYBRID_RE.finditer(t):
        ctx = t[max(0, m.start() - 160):min(len(t), m.end() + 160)]
        if HYBRID_BOILERPLATE_RE.search(ctx):
            continue
        out.append(m.group(0))
    return out
RN_RE = re.compile(r"\b(registered nurse|rn)\b", re.I)
RN_QUAL_RE = re.compile(
    r"(licen[sc]e|licensure|licensed|degree|diploma|"
    r"must|required|current|active|unrestricted|standing|hold|qualif|certification)", re.I)
RN_PREFERRED_ONLY_RE = re.compile(r"\brn\b[^.]{0,50}\bpreferred\b", re.I)


def norm(s):
    s = html.unescape(str(s or ""))
    s = (s.replace("\u202f", " ").replace("\xa0", " ").replace("\u200b", "")
         .replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"')
         .replace("\u201d", '"').replace("\u2013", "-").replace("\u2014", "-"))
    return re.sub(r"\s+", " ", s).strip()


def norm_title(s):
    s = norm(s).lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def title_matches(expected, candidate):
    a, b = norm_title(expected), norm_title(candidate)
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    ta, tb = a.split(), set(b.split())
    hit = sum(1 for w in ta if w in tb)
    return (hit / max(1, len(ta))) >= 0.85


def page_title(body):
    m = re.search(r"<title[^>]*>(.*?)</title>", body or "", re.S | re.I)
    return norm(m.group(1)) if m else ""


def decode_escapes(s):
    s = (s.replace("\\/", "/").replace('\\"', '"').replace("\\n", " ")
         .replace("\\t", " ").replace("\\r", " "))
    s = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), s)
    return s


def html_to_text(body):
    b = re.sub(r"<style.*?</style>", " ", body or "", flags=re.S | re.I)
    b = re.sub(r"</?script[^>]*>", " ", b, flags=re.I)
    b = decode_escapes(b)
    for _ in range(2):
        b = html.unescape(b)
    b = re.sub(r"<[^>]+>", " ", b)
    return norm(b)


def visible_text(body):
    b = re.sub(r"<!--.*?-->", " ", body or "", flags=re.S)
    b = re.sub(r"<script.*?</script>", " ", b, flags=re.S | re.I)
    b = re.sub(r"<style.*?</style>", " ", b, flags=re.S | re.I)
    b = re.sub(r"<[^>]+>", " ", b)
    for _ in range(2):
        b = html.unescape(b)
    return norm(b)


def extract_jobpostings(body):
    body = re.sub(r"<!--.*?-->", " ", body or "", flags=re.S)
    out = []
    for m in re.finditer(r"<script\b[^>]*>(.*?)</script>", body, re.S | re.I):
        raw = m.group(1).strip()
        if not raw or raw[0] not in "[{":
            continue
        d = None
        for cand in (raw, html.unescape(raw)):
            try:
                d = json.loads(cand)
                break
            except Exception:
                pass
        if d is None:
            continue

        def walk(x):
            if isinstance(x, dict):
                t = x.get("@type")
                if ((isinstance(t, str) and t.lower() == "jobposting") or
                        (isinstance(t, list) and any(str(y).lower() == "jobposting" for y in t))):
                    out.append(x)
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(d)
    return out


def identifier_values(jp):
    vals = []
    ident = jp.get("identifier")
    if isinstance(ident, dict):
        v = ident.get("value")
        if v:
            vals.append(str(v))
    elif isinstance(ident, list):
        for it in ident:
            vals.extend(identifier_values({"identifier": it}))
    elif ident:
        vals.append(str(ident))
    return vals


def host_of(url):
    try:
        import urllib.parse
        return (urllib.parse.urlparse(url or "").netloc or "").lower()
    except Exception:
        return ""


def host_allowed(url, hosts):
    h = host_of(url)
    if not h:
        return False
    for a in hosts or []:
        a = a.lower()
        if h == a or h.endswith("." + a):
            return True
    return False


def official_hosts(site, jid, employer_id, rec=None):
    if rec and rec.get("allowed_hosts"):
        return rec["allowed_hosts"].get("official") or []
    if site == "workday":
        return OFFICIAL_HOSTS["workday"]
    if site.startswith("greenhouse-"):
        return ["boards-api.greenhouse.io", "job-boards.greenhouse.io"]
    if site.startswith("ashby-"):
        return ["api.ashbyhq.com", "jobs.ashbyhq.com"]
    if site == "lever":
        return ["api.lever.co", "jobs.lever.co"]
    if site == "direct":
        if jid.startswith("imagine360"):
            return ["imagine360.isolvedhire.com"]
        if jid.startswith("nyl"):
            return ["careers.newyorklife.com"]
        if jid.startswith("corvel"):
            return ["recruiting2.ultipro.com", "signin-us.ultipro.com"]
        return []
    return OFFICIAL_HOSTS.get(site, [])


def apply_hosts(site, jid, employer_id, rec=None):
    if rec and rec.get("allowed_hosts"):
        return rec["allowed_hosts"].get("apply") or []
    if site == "workday":
        return OFFICIAL_HOSTS["workday"]
    if site.startswith("greenhouse-"):
        return ["job-boards.greenhouse.io"]
    if site.startswith("ashby-"):
        return ["jobs.ashbyhq.com"]
    if site == "lever":
        return ["jobs.lever.co"]
    if site == "direct":
        if jid.startswith("imagine360"):
            return ["imagine360.isolvedhire.com"]
        if jid.startswith("nyl"):
            return ["careers.newyorklife.com"]
        if jid.startswith("corvel"):
            return ["recruiting2.ultipro.com", "signin-us.ultipro.com"]
        return []
    return APPLY_HOSTS.get(site, [])


def parse_iso_flexible(s):
    if not s:
        return None
    s = str(s).strip()
    s = s.replace("Z", "+00:00")
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)
    try:
        d = datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc)
    except Exception:
        pass
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).replace(tzinfo=timezone.utc)
        except Exception:
            pass
    return None


def jid_tokens(jid):
    toks = [str(jid)]
    s = str(jid)
    for prefix in ("imagine360-", "nyl-", "corvel-"):
        if s.startswith(prefix):
            toks.append(s[len(prefix):])
    return [t for t in toks if t]


def contains_any(text, tokens):
    low = (text or "").lower()
    return any(t and t.lower() in low for t in tokens)


def closed_in_title(t):
    low = (t or "").lower()
    return [p for p in CLOSED_TITLE_PATTERNS if p in low]


def closed_in_text(t):
    low = (t or "").lower()
    return [p for p in CLOSED_PATTERNS if p in low]


def text_from_official(official, site, structured=None):
    """Derive current official text from a freshly fetched official response."""
    kind = (official or {}).get("kind") or ""
    body = (official or {}).get("body") or ""
    if kind == "ats_api":
        try:
            d = json.loads(body)
        except Exception:
            return ""
        return text_from_ats_job(site, d)
    if kind == "workday_cxs_record":
        try:
            j = (json.loads(body).get("jobPostingInfo") or {})
        except Exception:
            j = {}
        parts = [j.get("title", ""), j.get("jobDescription", ""), j.get("jobReqId", ""),
                 j.get("location", ""), json.dumps(j.get("additionalLocations") or [], ensure_ascii=False)]
        return norm(html_to_text(" ".join(str(x) for x in parts)))
    return html_to_text(body)


def text_from_ats_job(site, j):
    if "greenhouse" in site:
        parts = [j.get("title") or "", html_to_text(j.get("content") or "")]
        return norm(" ".join(str(x) for x in parts if x))
    if site == "lever":
        lists = " ".join(html_to_text(l.get("content", "")) for l in (j.get("lists") or []))
        return norm(html_to_text(j.get("description") or "") + " " + lists + " " +
                    html_to_text(j.get("additionalPlain") or ""))
    if "ashby" in site:
        parts = [j.get("title") or "", j.get("location") or "",
                 html_to_text(j.get("descriptionHtml") or ""),
                 j.get("descriptionPlain") or ""]
        return norm(" ".join(str(x) for x in parts if x))
    return ""


def structured_from_official(official, site):
    kind = (official or {}).get("kind") or ""
    body = (official or {}).get("body") or ""
    st = {}
    if kind == "ats_api":
        try:
            j = json.loads(body)
        except Exception:
            j = {}
        if "greenhouse" in site:
            loc_raw = j.get("location")
            if isinstance(loc_raw, dict):
                loc_raw = loc_raw.get("name") or ""
            st["greenhouse"] = {"title": j.get("title"), "location": loc_raw or "",
                                "updated_at": j.get("updated_at"),
                                "first_published": j.get("first_published") or j.get("publishedAt"),
                                "id": str(j.get("id") or ""),
                                "absolute_url": j.get("absolute_url") or j.get("url")}
        elif site == "lever":
            st["lever"] = {"title": j.get("text"), "workplaceType": j.get("workplaceType"),
                           "location": (j.get("categories") or {}).get("location"),
                           "allLocations": (j.get("categories") or {}).get("allLocations"),
                           "createdAt": j.get("createdAt"), "hostedUrl": j.get("hostedUrl"),
                           "id": str(j.get("id") or "")}
        elif "ashby" in site:
            st["ashby"] = {"title": j.get("title"), "location": j.get("location"),
                           "secondaryLocations": j.get("secondaryLocations"),
                           "isRemote": j.get("isRemote"),
                           "employmentType": j.get("employmentType"),
                           "publishedAt": j.get("publishedAt"),
                           "jobUrl": j.get("jobUrl"), "applyUrl": j.get("applyUrl"),
                           "id": str(j.get("id") or "")}
        return st
    if kind == "workday_cxs_record":
        try:
            j = (json.loads(body).get("jobPostingInfo") or {})
        except Exception:
            j = {}
        st["workday"] = {
            "jobReqId": j.get("jobReqId"), "title": j.get("title"),
            "location": j.get("location"), "additionalLocations": j.get("additionalLocations"),
            "canApply": j.get("canApply"), "externalUrl": j.get("externalUrl"),
            "startDate": j.get("startDate"), "endDate": j.get("endDate"),
            "postedOn": j.get("postedOn"),
            "jobDescription": j.get("jobDescription"),
        }
        return st
    jps = extract_jobpostings(body)
    st["jobpostings"] = [
        {"title": j.get("title"), "identifier": identifier_values(j), "url": j.get("url"),
         "validThrough": j.get("validThrough"), "jobLocationType": j.get("jobLocationType"),
         "jobLocation": j.get("jobLocation")} for j in jps]
    st["page_title"] = page_title(body)
    st["visible_text"] = visible_text(body)
    return st


# ---------------------------------------------------------------------------
# Employer date extraction (posted_at / expires_at) and normalization
# ---------------------------------------------------------------------------
_DATE_ONLY_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def _valid_date_only(value):
    """Return canonical YYYY-MM-DD only for a real calendar date, else ''."""
    if value is None:
        return ""
    s = str(value).strip()
    m = _DATE_ONLY_RE.match(s)
    if not m:
        return ""
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        dt = datetime(y, mo, d, tzinfo=timezone.utc)
    except Exception:
        return ""
    return dt.strftime("%Y-%m-%d")


def date_from_value(value, ms_timestamp=False):
    """Normalize an ISO date/timestamp or epoch-ms value to a UTC YYYY-MM-DD."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)) or (isinstance(value, str) and re.match(r"^\d{10,}$", value.strip())):
        try:
            ts = float(value)
            if ts > 1e11:
                ts = ts / 1000.0
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
            return dt.strftime("%Y-%m-%d")
        except Exception:
            return ""
    s = str(value).strip()
    if not s or s.lower() in ("unknown", "unclear", "null", "none", "not stated", "not_stated"):
        return ""
    direct = _valid_date_only(s)
    if direct:
        return direct
    # A bare ISO date with an invalid calendar day (2026-02-30) must never be
    # rolled into the next month by date parsing.
    if len(s) >= 10 and _DATE_ONLY_RE.match(s[:10]) and (
            len(s) == 10 or s[10] in ("T", " ")):
        if not _valid_date_only(s[:10]):
            return ""
    dt = parse_iso_flexible(s)
    if dt is None:
        return ""
    return dt.strftime("%Y-%m-%d")


def normalize_expiry_date(value):
    return date_from_value(value)


def merge_expiry_date(existing, candidate):
    """Keep the earliest valid employer deadline; never overwrite an earlier one."""
    e = normalize_expiry_date(existing)
    c = normalize_expiry_date(candidate)
    if e and c:
        return e if e <= c else c
    if c:
        return c
    if e:
        return e
    return str(existing or "").strip()


def _posted_is_forged(rec, value):
    """True for the old auto_annotate synthetic fallback (today's date)."""
    if not rec:
        return False
    method = str(rec.get("review_reason") or "")
    if not method:
        ann = rec.get("annotations") or {}
        method = str(ann.get("review_reason") or "")
    if method != "deterministic_auto_annotation_v1":
        return False
    lv = parse_iso_flexible(rec.get("last_verified_at") or "")
    pd = date_from_value(value)
    if lv is None or not pd:
        return False
    return pd == lv.strftime("%Y-%m-%d")


def employer_structured_dates(structured):
    """Extract employer-stated (posted_at, expires_at) dates from structured data only.

    Returns {"posted_at": "YYYY-MM-DD"|"", "expires_at": "YYYY-MM-DD"|"",
             "posted_source": "workday|greenhouse_published|greenhouse_updated|ashby|lever|"}.
    Priority for posted date: Workday startDate -> Greenhouse publishedAt /
    first_published (then updated_at) -> Ashby publishedAt -> Lever createdAt
    (epoch ms). Expiry comes from Workday endDate or JSON-LD validThrough.
    """
    st = structured or {}
    posted = ""
    posted_source = ""
    expires = ""
    if isinstance(st.get("workday"), dict):
        w = st["workday"]
        posted = date_from_value(w.get("startDate"))
        if posted:
            posted_source = "workday"
        expires = normalize_expiry_date(w.get("endDate"))
    if not posted and isinstance(st.get("greenhouse"), dict):
        gh = st["greenhouse"]
        pub = date_from_value(gh.get("first_published") or gh.get("publishedAt")
                              or gh.get("published_at"))
        if pub:
            posted = pub
            posted_source = "greenhouse_published"
        else:
            upd = date_from_value(gh.get("updated_at"))
            if upd:
                posted = upd
                posted_source = "greenhouse_updated"
    if not posted and isinstance(st.get("ashby"), dict):
        posted = date_from_value((st["ashby"] or {}).get("publishedAt"))
        if posted:
            posted_source = "ashby"
    if not posted and isinstance(st.get("lever"), dict):
        posted = date_from_value((st["lever"] or {}).get("createdAt"), ms_timestamp=True)
        if posted:
            posted_source = "lever"
    if not expires:
        for jp in st.get("jobpostings") or []:
            if not isinstance(jp, dict):
                continue
            e = normalize_expiry_date(jp.get("validThrough"))
            if e:
                expires = e
                break
    return {"posted_at": posted, "expires_at": expires, "posted_source": posted_source}


def employer_dates(structured, rec=None, now_dt=None):
    """Employer dates with conservative fallback to a non-forged rec.posted_at.

    Never synthesizes today's date or last_verified_at. Missing/invalid dates
    stay "". Greenhouse ``updated_at`` is only a last resort: an existing
    non-forged rec.posted_at wins over it, and publishedAt/first_published
    always wins over it.
    """
    rec = rec or {}
    st_dates = employer_structured_dates(structured)
    posted = st_dates["posted_at"]
    source = st_dates.get("posted_source") or ""
    existing_posted = str(rec.get("posted_at") or "").strip()
    existing_ok = ""
    if existing_posted:
        cand = date_from_value(existing_posted)
        if cand and not _posted_is_forged(rec, existing_posted):
            if now_dt is None:
                existing_ok = cand
            else:
                pd = parse_iso_flexible(cand)
                if pd is not None and pd <= now_dt:
                    existing_ok = cand
    if existing_ok and (not posted or source == "greenhouse_updated"):
        posted = existing_ok
    exp = merge_expiry_date(rec.get("expires_at"), st_dates["expires_at"])
    return {"posted_at": posted, "expires_at": exp}


def structured_remote_evidence(site, structured):
    """Return (ok, evidence_string, hybrid_flag) from official structured fields."""
    st = structured or {}
    if "workday" in st:
        w = st["workday"]
        title = w.get("title") or ""
        locs = [w.get("location") or ""] + [str(x) for x in (w.get("additionalLocations") or [])]
        loc_txt = "; ".join(l for l in locs if l)
        if HYBRID_RE.search(title + " " + loc_txt):
            return False, "", True
        if re.search(r"remote|working at home|work at home|virtual", loc_txt, re.I):
            if re.search(r"remote|work at home|working at home|virtual", loc_txt, re.I):
                return True, f"Official Workday location '{loc_txt}'", False
        if re.search(r"\(\s*remote\s*\)|\bremote\b", title, re.I) and re.search(
                r"working at home|work at home|virtual|remote", loc_txt, re.I):
            return True, f"Official Workday title '{title}' + location '{loc_txt}'", False
        return False, "", False
    if "lever" in st:
        lv = st["lever"]
        loc = lv.get("location") or ""
        wt = (lv.get("workplaceType") or "").lower()
        if "hybrid" in wt or HYBRID_RE.search(loc):
            return False, "", True
        if wt == "remote":
            return True, f"Official Lever workplaceType '{lv.get('workplaceType')}' / location '{loc}'", False
        if re.search(r"remote", loc, re.I):
            return True, f"Official Lever location '{loc}'", False
        return False, "", False
    if "greenhouse" in st:
        gh = st["greenhouse"]
        loc = gh.get("location") or ""
        if isinstance(loc, dict):
            loc = loc.get("name") or json.dumps(loc, ensure_ascii=False)
        loc = str(loc)
        if HYBRID_RE.search(loc):
            return False, "", True
        if re.search(r"remote", loc, re.I):
            return True, f"Official Greenhouse location '{loc}'", False
        return False, "", False
    if "ashby" in st:
        az = st["ashby"]
        loc = str(az.get("location") or "")
        title = str(az.get("title") or "")
        if HYBRID_RE.search(loc + " " + title):
            return False, "", True
        if az.get("isRemote") is True:
            return True, f"Official Ashby isRemote={az.get('isRemote')} / location '{loc}'", False
        if re.search(r"remote", loc, re.I):
            return True, f"Official Ashby location '{loc}'", False
        return False, "", False
    jps = st.get("jobpostings") or []
    for j in jps:
        jlt = str(j.get("jobLocationType") or "")
        loc = norm(json.dumps(j.get("jobLocation") or "", ensure_ascii=False))
        if HYBRID_RE.search(loc):
            return False, "", True
        if "telecommute" in jlt.lower() and re.search(r"remote|work at home|working at home|virtual", loc, re.I):
            m = re.search(r"Remote[-A-Za-z ]*|Work at Home|Working at Home|Virtual[-A-Za-z ]*", loc, re.I)
            return True, f"Official JSON-LD jobLocationType={jlt}; jobLocation={m.group(0) if m else loc[:80]}", False
        if "telecommute" in jlt.lower() and re.search(r"remote", jlt, re.I):
            return True, f"Official JSON-LD jobLocationType={jlt}", False
        # Official structured location field explicitly designating work-at-home / remote
        m = re.search(r"work\s+at\s+home|working\s+at\s+home|fully\s+remote|remote\s+[a-z]{2,}|\bremote\b|\bvirtual\b",
                      loc, re.I)
        if m:
            return True, f"Official JSON-LD jobLocation={m.group(0)}", False
    return False, "", False


# ---------------------------------------------------------------------------
# Semantic evidence checks
# ---------------------------------------------------------------------------
def remote_semantic_ok(quote, current_text, structured, site):
    """Remote arrangement evidence: quote must state a remote work arrangement."""
    q = norm(quote)
    q_in = bool(q) and q in norm(current_text)
    s_ok, s_ev, s_hybrid = structured_remote_evidence(site, structured)
    if s_hybrid:
        return False, "", "structured_hybrid"
    if q_in:
        if hybrid_matches(q):
            return False, q, "quote_hybrid"
        if REMOTE_RE.search(q) and not REMOTE_CARE_ONLY_RE.search(q):
            return True, q, ""
        # quote may describe remote care only; structured field may still confirm
        if REMOTE_RE.search(q) and REMOTE_CARE_ONLY_RE.search(q) and s_ok:
            return True, s_ev, "structured"
    if s_ok:
        # a location label mentioning Remote/Work at Home cannot override an official
        # page that also requires onsite/hybrid attendance
        if hybrid_matches(current_text):
            return False, "", "structured_hybrid"
        return True, s_ev, "structured"
    if q and not q_in:
        return False, q, "quote_not_in_current_official"
    return False, "", "no_remote_evidence"


def rn_semantic_ok(quote, current_text):
    q = norm(quote)
    if not q or q not in norm(current_text):
        return False, "quote_not_in_current_official"
    if not RN_RE.search(q):
        return False, "no_rn_term"
    if not RN_QUAL_RE.search(q):
        return False, "no_qualification_context"
    if RN_PREFERRED_ONLY_RE.search(q) and not re.search(
            r"\b(required|must|hold|current|active|unrestricted|or)\b", q, re.I):
        return False, "rn_preferred_only"
    # pure LPN/LVN/MD/DO/LCSW requirement with an RN mention only as an alternative is OK;
    # a quote that requires LPN/LVN without RN is rejected by the RN_RE check above.
    return True, ""


def _split_sentences(text):
    t = norm(text).replace("multi-state", "multistate").replace("multi state", "multistate")
    parts = re.split(r"(?<=[.;])\s+|\s{2,}|\n+", t)
    return [p.strip() for p in parts if p.strip()]


def classify_compact(text):
    """Derive (rule, preferred, conflict, notes) from license evidence text."""
    preferred = False
    accepted_sents, required_sents, notes = [], [], []
    not_accepted = False
    conflict = False
    for s in _split_sentences(text):
        low = s.lower()
        if not re.search(r"compact|multistate|enlc|\bnlc\b", low):
            continue
        if re.search(r"ability to obtain|able to obtain|obtain (a |an |the )?(multistate|compact)|obtain within", low):
            notes.append("ability_to_obtain_ignored")
            continue
        if re.search(r"licen[sc]e\s+in\s+(a\s+|an\s+|the\s+)?(enlc\s+|nlc\s+)?compact\s+state", low):
            notes.append("license_in_compact_state_ignored")
            continue
        if (re.search(r"(reside|live|located|residency|resident)\b[^.]{0,50}(compact|nlc)", low) or
                (re.search(r"compact (nlc )?state\b", low)
                 and not re.search(r"compact\s+state\s+(?:registered\s+nurse\s+|rn\s+|nursing\s+|multistate\s+)?licen[sc]", low)
                 and not re.search(r"compact (rn|nursing|multistate)?\s*licen[sc]e", low))):
            notes.append("residence_in_compact_state_ignored")
            continue
        if re.search(r"if\b[^.]{0,90}(multiple states|more than one state)", low):
            notes.append("conditional_multistate_ignored")
            continue
        if re.search(r"not accept|does not accept|will not accept|cannot accept|no compact|compact[^.]{0,20}not accepted", low):
            not_accepted = True
            continue
        pref = bool(re.search(r"\bpreferred\b|\bprefer\b", low))
        if pref:
            preferred = True
        alt = bool(
            re.search(r"and/or\b[^.]{0,50}(compact|multistate)", low)
            or re.search(r"(compact|multistate)[^.]{0,50}\band/or\b", low)
            or re.search(r"\bor\b[^.]{0,80}(compact|multistate)", low)
            or re.search(r"(compact|multistate)[^.]{0,80}\bor\b", low)
            or re.search(r"(compact|multistate)[^.]{0,35}\b(accepted|acceptable|qualifies|satisfies|in lieu of)\b", low)
        )
        req_word = bool(re.search(r"\brequired\b|\brequires?\b|\bmust\b", low))
        standalone = bool(
            re.search(r"\b(active|current)[^.]{0,40}compact (rn|nursing)?\s*licen[sc]e\b", low)
            or re.search(r"\bcompact (?:state )?(rn|nursing) licen[sc]e\b", low)
        )
        if alt:
            accepted_sents.append(s)
        elif pref and not req_word:
            notes.append("preferred_only")
        elif req_word or standalone:
            required_sents.append(s)
        else:
            notes.append("mentioned_without_relation")
    if not_accepted:
        return "not_accepted", preferred, False, notes
    if accepted_sents and required_sents:
        conflict = True
        return "unclear", preferred, conflict, notes
    if accepted_sents:
        return "accepted", preferred, conflict, notes
    if required_sents:
        return "required", preferred, conflict, notes
    return "unclear", preferred, conflict, notes


def flow_markers(body):
    low = (body or "").lower()
    return {
        "has_form": "<form" in low,
        "file_input": bool(re.search(r'type\s*=\s*["\']file["\']', low)),
        "password_input": bool(re.search(r'type\s*=\s*["\']password["\']', low)),
        "email_input": bool(re.search(r'type\s*=\s*["\']email["\']', low)) or ("name=\"email\"" in low) or ("name='email'" in low),
        "app_fields": any(k in low for k in (
            "resume", "firstname", "lastname", "first name", "last name", "candidate",
            "applicant", "privacy agreement", "i accept", "i agree", "start application",
            "apply now", "upload resume", "cover letter", "apply for this job",
        )),
    }


def flow_ok(markers):
    return bool(markers["has_form"] and (markers["file_input"] or markers["password_input"]
                                         or markers["email_input"] or markers["app_fields"]))


# ---------------------------------------------------------------------------
# Main evaluator
# ---------------------------------------------------------------------------
def evaluate_bundle(b):
    site = b["site"]
    jid = str(b["jid"])
    emp = b.get("employer_id") or ""
    rec = b["rec"]
    ann = b.get("ann") or {}
    off = b.get("official") or {}
    ap = b.get("apply") or {}
    fb = b.get("fallback") or {}
    probes = b.get("probes") or {}
    root = b.get("evidence_root") or ROOT
    cfg = b.get("config") or {}
    ttl_hours = cfg.get("verification_ttl_hours", 48)
    skew = cfg.get("clock_skew_seconds", 300)
    now = parse_iso_flexible(b.get("now")) or datetime.now(timezone.utc)
    expected_title = rec.get("title") or ""

    checks = {k: False for k in (
        "evidence_exists", "freshness", "official_source", "official_identity", "open_status",
        "apply_entry", "apply_identity", "apply_flow",
        "remote_evidence", "rn_evidence", "compact_evidence", "fields_consistent",
    )}
    reasons = []
    hard_invalid = []
    details = {"official": {}, "apply": {}, "quotes": {}, "fields": {}, "timing": {}}

    # ---------- evidence files ----------
    ev_files = list(b.get("evidence_files") or [])
    missing, empty = [], []
    for rel in ev_files:
        if not rel:
            continue
        p = rel if os.path.isabs(rel) else os.path.join(root, rel)
        if not os.path.exists(p):
            missing.append(rel)
        elif os.path.getsize(p) == 0:
            empty.append(rel)
    checks["evidence_exists"] = bool(ev_files) and not missing and not empty
    details["evidence_files"] = {"checked": len(ev_files), "missing": missing, "empty": empty}
    if not checks["evidence_exists"]:
        reasons.append("evidence_file_missing")

    # ---------- freshness / verification time ----------
    def _ts(ev):
        return parse_iso_flexible(ev.get("fetched_at"))
    off_t, ap_t, fb_t = _ts(off), _ts(ap), _ts(fb)
    lv_t = parse_iso_flexible(b.get("last_verified_at") or rec.get("last_verified_at"))
    timing_errors = []
    if off_t is None:
        timing_errors.append("official_fetched_at_missing")
    else:
        if off_t > now + timedelta(seconds=skew):
            timing_errors.append("official_fetched_at_in_future")
        if now - off_t > timedelta(hours=ttl_hours):
            timing_errors.append("official_evidence_older_than_ttl")
    if ap_t is not None and ap_t > now + timedelta(seconds=skew):
        timing_errors.append("apply_fetched_at_in_future")
    if fb_t is not None and fb_t > now + timedelta(seconds=skew):
        timing_errors.append("fallback_fetched_at_in_future")
    if lv_t is not None:
        if lv_t > now + timedelta(seconds=skew):
            timing_errors.append("last_verified_at_in_future")
        if off_t is not None and abs((lv_t - off_t).total_seconds()) > 3600:
            timing_errors.append("last_verified_at_not_matching_evidence")
    elif b.get("require_last_verified"):
        timing_errors.append("last_verified_at_missing")
    # employer deadline (annotation or record)
    expires_at = ann.get("expires_at") or rec.get("expires_at")
    exp_dl = parse_iso_flexible(expires_at) if expires_at else None
    deadline_expired = bool(exp_dl and now >= exp_dl)
    checks["freshness"] = not timing_errors and not deadline_expired
    details["timing"] = {"now": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "official_fetched_at": off.get("fetched_at"),
                         "last_verified_at": b.get("last_verified_at") or rec.get("last_verified_at"),
                         "expires_at": expires_at, "deadline_utc": exp_dl.strftime("%Y-%m-%dT%H:%M:%SZ") if exp_dl else None,
                         "errors": timing_errors, "deadline_expired": deadline_expired}
    if timing_errors:
        reasons.extend(timing_errors)
    if deadline_expired:
        hard_invalid.append("posting_expired")
        reasons.append("posting_expired")

    # ---------- current official text (fresh evidence only) ----------
    current_text = rec.get("current_text")
    if not current_text:
        current_text = text_from_official(off, site)
    structured = rec.get("structured") or structured_from_official(off, site)
    details["quotes"]["current_text_len"] = len(current_text)

    # ---------- official posting ----------
    off_status = off.get("http_status")
    off_body = off.get("body") or ""
    off_final = off.get("final_url") or off.get("url") or ""
    off_kind = off.get("kind") or ""
    off_hosts = official_hosts(site, jid, emp, rec)
    off_host_ok = host_allowed(off_final, off_hosts)
    details["official"].update({"http_status": off_status, "final_url": off_final,
                                "kind": off_kind, "host_ok": off_host_ok})
    explicit_closed = False
    expired_official = False

    if site in WORKDAY_SITES and (off_kind == "workday_cxs_record" or off_body.lstrip().startswith("{")):
        try:
            j = (json.loads(off_body).get("jobPostingInfo") or {})
        except Exception:
            j = {}
        jp_title = j.get("title") or ""
        req_id = j.get("jobReqId") or ""
        ext_url = j.get("externalUrl") or ""
        desc = j.get("jobDescription") or ""
        jid_ok = str(req_id).lower() == jid.lower()
        title_ok = title_matches(expected_title, jp_title)
        ext_ok = bool(ext_url) and host_allowed(ext_url, apply_hosts(site, jid, emp, rec)) and contains_any(ext_url, jid_tokens(jid))
        desc_ok = len(desc) > 100
        checks["official_source"] = bool(off_status == 200 and off_host_ok)
        checks["official_identity"] = bool(jid_ok and title_ok)
        checks["open_status"] = bool(off_status == 200 and jid_ok and title_ok and desc_ok)
        details["official"].update({
            "workday_jobReqId": req_id, "workday_title": jp_title,
            "workday_external_url": ext_url, "canApply": j.get("canApply"),
            "jobReqId_match": jid_ok, "title_match": title_ok,
            "external_url_match": ext_ok, "description_present": desc_ok,
        })
        if not checks["open_status"]:
            reasons.append("posting_not_open")
        # Workday-native official record is the posting; apply page 404/410 closes it
        if off_status in (404, 410):
            explicit_closed = True
    else:
        is_ats = off_kind == "ats_api"
        jps = [] if is_ats else extract_jobpostings(off_body)
        chosen = None
        if not is_ats:
            for j in jps:
                if title_matches(expected_title, j.get("title") or ""):
                    chosen = j
                    break
            if chosen is None and jps:
                chosen = jps[0]
        jp_title = (chosen or {}).get("title") or ""
        if is_ats:
            st_off = structured_from_official(off, site)
            if "greenhouse" in st_off:
                jp_title = st_off["greenhouse"].get("title") or ""
            elif "lever" in st_off:
                jp_title = st_off["lever"].get("title") or ""
            elif "ashby" in st_off:
                jp_title = st_off["ashby"].get("title") or ""
        jp_ids = identifier_values(chosen or {})
        jp_url = (chosen or {}).get("url") or ""
        jp_valid = (chosen or {}).get("validThrough")
        jp_jlt = (chosen or {}).get("jobLocationType")
        pt = page_title(off_body) if not is_ats else ""
        vis = visible_text(off_body) if not is_ats else ""
        tokens = jid_tokens(jid)
        id_in_url = contains_any(off_final, tokens)
        id_in_jp = contains_any(" ".join(jp_ids) + " " + jp_url, tokens)
        id_in_body = contains_any(off_body, tokens)
        title_ok = bool((jp_title and title_matches(expected_title, jp_title))
                        or (not is_ats and title_matches(expected_title, pt))
                        or (not is_ats and expected_title and norm_title(expected_title) in norm_title(vis))
                        or (not is_ats and expected_title and norm_title(expected_title) in norm_title(html_to_text(off_body))))
        identity_ok = bool(title_ok and (id_in_url or id_in_jp or id_in_body))
        jp_required = site in JP_REQUIRED_SITES and not is_ats
        has_jp = bool(jps)
        closed_title = closed_in_title(pt) if not is_ats else []
        closed_text = closed_in_text(vis) if not is_ats else []
        vt = parse_iso_flexible(jp_valid) if jp_valid else None
        expired_official = bool(vt and vt < now)
        if off_status == 200 and jp_required and not has_jp:
            explicit_closed = True
        if off_status in (404, 410):
            explicit_closed = True
        if closed_title and off_status == 200:
            explicit_closed = True
        if closed_text and off_status == 200 and not (has_jp and jp_title and title_matches(expected_title, jp_title)):
            explicit_closed = True
        if expired_official:
            explicit_closed = True
        checks["official_source"] = bool(off_status == 200 and off_host_ok)
        checks["official_identity"] = bool(identity_ok)
        checks["open_status"] = bool(off_status == 200 and off_host_ok and identity_ok
                                      and (has_jp if jp_required else True)
                                      and not explicit_closed and not expired_official)
        details["official"].update({
            "page_title": pt, "jobposting_title": jp_title, "jobposting_ids": jp_ids,
            "jobposting_url": jp_url, "validThrough": jp_valid, "jobLocationType": jp_jlt,
            "has_jobposting": has_jp, "id_in_url": id_in_url, "id_in_jp": id_in_jp,
            "id_in_body": id_in_body, "title_match": title_ok,
            "closed_title_markers": closed_title, "closed_text_markers": closed_text[:5],
            "explicit_closed": explicit_closed, "expired_official": expired_official,
        })
        if explicit_closed:
            hard_invalid.append("posting_closed" if not expired_official else "posting_expired")
        elif not checks["open_status"]:
            reasons.append("posting_not_open")
        if not checks["official_source"]:
            reasons.append("official_source_unverified")
        if not checks["official_identity"]:
            reasons.append("official_identity_mismatch")

    if not checks["official_source"] and "official_source_unverified" not in reasons:
        reasons.append("official_source_unverified")
    if not checks["official_identity"] and "official_identity_mismatch" not in reasons:
        reasons.append("official_identity_mismatch")

    # ---------- application entry ----------
    ap_status = ap.get("http_status")
    ap_body = ap.get("body") or ""
    ap_final = ap.get("final_url") or ap.get("url") or ""
    ap_hosts = apply_hosts(site, jid, emp, rec)
    ap_host_ok = host_allowed(ap_final, ap_hosts)
    details["apply"].update({"http_status": ap_status, "final_url": ap_final,
                             "host_ok": ap_host_ok, "kind": ap.get("kind")})
    if ap_status == 429:
        details["apply"]["original_rate_limited"] = True

    if site in WORKDAY_SITES:
        fb_body = fb.get("body") or ""
        try:
            j = (json.loads(fb_body).get("jobPostingInfo") or {})
        except Exception:
            j = {}
        fb_status = fb.get("http_status")
        req_id = j.get("jobReqId") or ""
        title = j.get("title") or ""
        can_apply = j.get("canApply")
        ext_url = j.get("externalUrl") or ""
        desc = j.get("jobDescription") or ""
        jid_ok = str(req_id).lower() == jid.lower()
        title_ok = title_matches(expected_title, title)
        ext_ok = bool(ext_url) and host_allowed(ext_url, apply_hosts(site, jid, emp, rec)) and contains_any(ext_url, jid_tokens(jid))
        cxs_ok = bool(fb_status == 200 and j and jid_ok and title_ok and can_apply is True
                      and ext_ok and len(desc) > 100)
        ap_gone = ap_status in (404, 410)
        checks["apply_identity"] = bool(jid_ok and title_ok and ext_ok)
        checks["apply_flow"] = bool(can_apply is True and bool(j) and len(desc) > 100)
        checks["apply_entry"] = bool(cxs_ok and not ap_gone)
        details["apply"].update({
            "fallback_http_status": fb_status, "cxs_jobReqId": req_id, "cxs_title": title,
            "cxs_canApply": can_apply, "cxs_external_url": ext_url,
            "cxs_jobReqId_match": jid_ok, "cxs_title_match": title_ok,
            "cxs_external_url_match": ext_ok, "cxs_ok": cxs_ok,
            "apply_page_gone": ap_gone,
        })
        if ap_gone:
            hard_invalid.append("apply_entry_gone")
            reasons.append("apply_page_gone")
        if not checks["apply_entry"]:
            if ap_status == 429:
                reasons.append("rate_limited_fallback_unconfirmed" if not cxs_ok else "apply_entry_unconfirmed")
            elif not ap_gone:
                reasons.append("apply_entry_unconfirmed")
        if not checks["apply_identity"]:
            reasons.append("apply_identity_mismatch")
        if not checks["apply_flow"]:
            reasons.append("apply_flow_unconfirmed")
    else:
        ap_tokens = jid_tokens(jid)
        uhg_job_param = ""
        uhg_identity_ok = False
        uhg_meta_ok = False
        if site == "uhg":
            m = re.search(r"[?&]job=(\d+)", ap_final or ap.get("url") or "")
            if not m:
                m = re.search(r"[?&]job=(\d+)", ap.get("url") or "")
            uhg_job_param = m.group(1) if m else ""
            mm = re.search(r'<meta[^>]+name=["\']search-job-apply-url["\'][^>]+content=["\']([^"\']+)["\']',
                           off_body, re.I)
            off_meta = mm.group(1) if mm else ""
            if off_meta:
                m2 = re.search(r"[?&]job=(\d+)", off_meta)
                uhg_meta_ok = bool(m2 and m2.group(1) == uhg_job_param)
            else:
                uhg_meta_ok = bool(uhg_job_param)
            jd = probes.get("uhg_jobdetail") or {}
            jd_body = jd.get("body") or ""
            og = re.search(r'property=["\']og:title["\'][^>]*content=["\']([^"\']+)["\']', jd_body, re.I)
            if not og:
                og = re.search(r'content=["\']([^"\']+)["\'][^>]*property=["\']og:title["\']', jd_body, re.I)
            og_title = og.group(1) if og else ""
            jd_title_ok = bool(title_matches(expected_title, og_title)
                               or (expected_title and norm_title(expected_title) in norm_title(html_to_text(jd_body))))
            jd_ok = bool(jd.get("http_status") == 200 and uhg_job_param
                         and uhg_job_param in jd_body and jd_title_ok)
            uhg_identity_ok = bool(uhg_job_param and uhg_meta_ok and jd_ok)
            details["apply"].update({"uhg_job_param": uhg_job_param, "uhg_meta_ok": uhg_meta_ok,
                                     "uhg_jobdetail_ok": bool(jd_ok), "uhg_jobdetail_title": og_title})

        oscar_token_ok = False
        if site == "greenhouse-oscar":
            m = re.search(r"token=(\d+)", ap_final or "")
            oscar_token_ok = bool(m and m.group(1) == jid)

        raw_id = ap_tokens[-1]
        id_in_apply_url = contains_any(ap_final, ap_tokens) or (site == "uhg" and bool(uhg_job_param))
        id_in_apply_body = contains_any(ap_body, ap_tokens) or (site == "uhg" and bool(uhg_job_param) and uhg_job_param in ap_body)
        ap_pt = page_title(ap_body)
        ap_vis = visible_text(ap_body)
        title_ok = bool(title_matches(expected_title, ap_pt)
                        or (expected_title and norm_title(expected_title) in norm_title(ap_vis)))
        closed_title = closed_in_title(ap_pt)
        closed_text = closed_in_text(ap_vis)
        explicit_closed_apply = bool(closed_title or closed_text)
        generic_url = bool(re.match(r"^https?://[^/]+/?$", ap_final or "")) or bool(
            re.search(r"/(careers|jobs|login|signin)/?(\?.*)?$", ap_final or "", re.I)
            and not contains_any(ap_final, ap_tokens))
        markers = flow_markers(ap_body)
        f_ok = flow_ok(markers)

        if site == "uhg":
            identity_ok = uhg_identity_ok
        elif site == "greenhouse-oscar":
            identity_ok = bool(oscar_token_ok and title_ok and contains_any(ap_body, [jid]))
        elif site == "lever":
            identity_ok = bool(contains_any(ap_final, ap_tokens) and contains_any(ap_body, ap_tokens) and title_ok)
        elif site == "greenhouse-pointc":
            identity_ok = bool(contains_any(ap_final, ap_tokens) and contains_any(ap_body, ap_tokens) and title_ok)
        elif site == "direct":
            if jid.startswith("imagine360"):
                identity_ok = bool(contains_any(ap_final, ap_tokens) and title_ok)
            elif jid.startswith("nyl"):
                api = probes.get("nyl_api") or {}
                api_ok = False
                try:
                    d = json.loads(api.get("body") or "{}")
                    api_ok = bool(api.get("http_status") == 200 and str(d.get("id")) == raw_id
                                  and title_matches(expected_title, d.get("name") or ""))
                except Exception:
                    api_ok = False
                identity_ok = bool(contains_any(ap_final, ap_tokens) and title_ok and api_ok)
                details["apply"]["nyl_api_ok"] = api_ok
            else:
                identity_ok = bool(contains_any(ap_final, ap_tokens) and contains_any(ap_body, ap_tokens) and title_ok)
        else:
            identity_ok = bool(contains_any(ap_final, ap_tokens)
                               and (contains_any(ap_body, ap_tokens) or title_ok))

        flow_required_ok = bool(f_ok and not generic_url)
        if site == "direct" and jid.startswith("nyl"):
            flow_required_ok = False
        if site == "direct" and jid.startswith("corvel"):
            flow_required_ok = False

        apply_ok = bool(ap_status == 200 and ap_host_ok and identity_ok and flow_required_ok
                        and not explicit_closed_apply and not generic_url)
        checks["apply_identity"] = identity_ok
        checks["apply_flow"] = flow_required_ok
        checks["apply_entry"] = apply_ok
        details["apply"].update({
            "page_title": ap_pt, "id_in_apply_url": id_in_apply_url,
            "id_in_apply_body": id_in_apply_body, "title_match": title_ok,
            "flow_markers": markers, "flow_ok": flow_required_ok,
            "generic_url": generic_url, "closed_title_markers": closed_title,
            "closed_text_markers": closed_text[:5],
            "explicit_closed_apply": explicit_closed_apply,
        })
        if explicit_closed_apply:
            hard_invalid.append("posting_closed")
        if ap_status in (404, 410):
            hard_invalid.append("apply_entry_gone")
            reasons.append("apply_entry_gone")
        if not checks["apply_entry"]:
            if ap_status in (404, 410):
                pass
            elif explicit_closed_apply:
                pass
            elif not flow_required_ok:
                reasons.append("apply_flow_unconfirmed")
            else:
                reasons.append("apply_entry_unconfirmed")
        if not checks["apply_identity"]:
            reasons.append("apply_identity_mismatch")
        if not checks["apply_flow"]:
            reasons.append("apply_flow_unconfirmed")

    # ---------- remote evidence ----------
    remote_ok, remote_ev, remote_note = remote_semantic_ok(
        ann.get("remote_quote") or "", current_text, structured, site)
    checks["remote_evidence"] = remote_ok
    details["quotes"]["remote"] = {"ok": remote_ok, "note": remote_note, "evidence": (remote_ev or "")[:220]}
    if not remote_ok:
        reasons.append("remote_not_fully_remote" if remote_note in ("structured_hybrid", "quote_hybrid") else "missing_remote_evidence")

    # ---------- RN evidence ----------
    rnq = ann.get("rn_quote") or ann.get("license_quote") or ""
    rn_ok, rn_note = rn_semantic_ok(rnq, current_text)
    checks["rn_evidence"] = rn_ok
    details["quotes"]["rn"] = {"ok": rn_ok, "note": rn_note, "quote": norm(rnq)[:220]}
    if not rn_ok:
        reasons.append("rn_evidence_not_qualification" if rn_note not in ("quote_not_in_current_official",) else "missing_rn_evidence")

    # ---------- Compact License evidence (semantic derivation) ----------
    lq = norm(ann.get("license_quote") or "")
    lbq = norm(ann.get("license_block_quote") or "")
    ceq = norm(ann.get("compact_evidence_quote") or "")
    rnq_for_compact = norm(rnq) if norm(rnq) != lq else ""
    quote_parts = [q for q in (lq, lbq, ceq, rnq_for_compact) if q]
    quote_texts_ok = bool(lq) and all(q in norm(current_text) for q in quote_parts)
    combined = "; ".join(quote_parts)
    derived_rule, derived_pref, compact_conflict, cnotes = classify_compact(combined)
    rule = ann.get("compact_rule") or ""
    ann_pref = bool(ann.get("compact_preferred"))
    compact_errors = []
    if not quote_texts_ok:
        compact_errors.append("license_quote_not_in_current_official")
    if compact_conflict:
        compact_errors.append("compact_statement_conflict")
    if derived_rule != rule:
        compact_errors.append(f"compact_classification_mismatch(annotated={rule},derived={derived_rule})")
    if ann_pref != derived_pref:
        compact_errors.append(f"compact_preferred_mismatch(annotated={ann_pref},derived={derived_pref})")
    checks["compact_evidence"] = bool(quote_texts_ok and not compact_errors)
    details["quotes"]["compact"] = {
        "annotated_rule": rule, "derived_rule": derived_rule,
        "annotated_preferred": ann_pref, "derived_preferred": derived_pref,
        "notes": cnotes, "errors": compact_errors, "evidence": combined[:260],
    }
    if not checks["compact_evidence"]:
        if any(e.startswith("compact_classification_mismatch") or e.startswith("compact_preferred_mismatch")
               for e in compact_errors):
            reasons.append("compact_classification_mismatch")
        elif "compact_statement_conflict" in compact_errors:
            reasons.append("compact_statement_conflict")
        else:
            reasons.append("compact_evidence_insufficient")

    conflict = str(ann.get("conflict") or "").strip()
    if conflict:
        reasons.append("license_condition_conflict")
        details["quotes"]["conflict"] = conflict[:220]

    # ---------- full-text conflict guards (fresh official text) ----------
    # Re-verification of existing annotated records must apply the same
    # offshore / hybrid-onsite / field-driving guards as auto_annotate; a
    # fresh posting text that contradicts fully-remote can never stay verified.
    conflict_code = ""
    try:
        from . import auto_annotate as _aa
        conflicts = _aa.full_text_conflict(rec, {"official": off, "current_text": current_text,
                                                 "structured": structured})
        conflict_code = (conflicts or {}).get("reason") or ""
    except Exception:  # noqa: BLE001 - guard failure must not crash evaluation
        conflict_code = ""
    details["conflict_guard"] = {"reject": conflict_code}
    if conflict_code:
        reasons.append(conflict_code)

    # ---------- fields / cross-field consistency ----------
    field_errors = []
    if ann.get("role_family") not in ROLE_FAMILIES:
        field_errors.append("role_family_enum")
    if rule not in COMPACT_RULES:
        field_errors.append("compact_rule_enum")
    if ann.get("residence_rule") not in RESIDENCE_RULES:
        field_errors.append("residence_rule_enum")
    if ann.get("weekend_rule") not in WEEKEND_RULES:
        field_errors.append("weekend_rule_enum")
    if not lq:
        field_errors.append("license_text_empty")
    if not norm(rnq):
        field_errors.append("rn_license_evidence_empty")
    if not remote_ev:
        field_errors.append("remote_evidence_empty")
    if not ann.get("location_label"):
        field_errors.append("location_label_empty")
    if not ann.get("specified_licenses"):
        field_errors.append("specified_licenses_empty")
    if not ann.get("review_reason"):
        field_errors.append("review_reason_empty")
    if ann.get("residence_rule") in ("required_in_state", "restricted_states") and not str(ann.get("allowed_residence_states") or "").strip():
        field_errors.append("allowed_residence_states_missing")
    if ann.get("residence_rule") == "not_stated" and str(ann.get("allowed_residence_states") or "").strip():
        field_errors.append("allowed_residence_states_unexpected")
    if rule in ("required", "accepted") and not checks["compact_evidence"]:
        field_errors.append("compact_rule_without_valid_evidence")
    if conflict:
        field_errors.append("license_conflict_present")
    posted = str(ann.get("posted_at") if ann.get("posted_at") is not None
                 else (rec.get("posted_at") or "")).strip()
    pd = parse_iso_flexible(posted) if posted else None
    if posted:
        if pd is None:
            field_errors.append("posted_at_invalid")
        elif pd > now:
            field_errors.append("posted_at_future")
    else:
        pd = None
    if expires_at:
        ed = parse_iso_flexible(expires_at)
        if ed is None:
            field_errors.append("expires_at_invalid")
        elif pd and ed < pd:
            field_errors.append("expires_before_posted")
    if not str(rec.get("canonical_url") or "").strip():
        field_errors.append("canonical_url_empty")
    if not str(rec.get("apply_url") or "").strip() and not b.get("resolved_apply_url"):
        field_errors.append("apply_url_empty")
    if ann.get("compact_preferred") and not isinstance(ann.get("compact_preferred"), bool):
        field_errors.append("compact_preferred_type")
    checks["fields_consistent"] = not field_errors
    details["fields"]["errors"] = field_errors
    if field_errors:
        reasons.append("schema_invalid")

    # ---------- status ----------
    reasons = list(dict.fromkeys(reasons))
    if "posting_expired" in hard_invalid or "posting_expired" in reasons:
        status = "expired"
    elif hard_invalid:
        status = "closed"
    elif any(not v for k, v in checks.items()):
        status = "pending"
    else:
        status = "verified"
    # A deterministic full-text conflict is a rejection, never a pending or
    # verified remote role (closed postings keep their terminal state).
    if conflict_code and status != "closed":
        status = "rejected"

    return {
        "status": status,
        "checks": checks,
        "reasons": reasons,
        "hard_invalid": list(dict.fromkeys(hard_invalid)),
        "derived": {"compact_rule": derived_rule, "compact_preferred": derived_pref,
                    "compact_conflict": compact_conflict},
        "details": details,
    }


def extract_apply_job_key(apply_url):
    """Normalized job key embedded in an apply URL (for duplicate detection)."""
    u = str(apply_url or "").rstrip("/")
    m = re.search(r"_([A-Za-z0-9-]+?)(?:/apply)?$", u)
    if m and ("myworkdayjobs" in u or "taleo" in u):
        return m.group(1).lower()
    m = re.search(r"/jobs/([A-Za-z0-9-]+)", u)
    if m:
        return m.group(1).lower()
    return u.lower()


def check_duplicates(rows):
    """Detect duplicate jobs, including multi-state duplicate postings.

    Keys:
      * (employer_id, source_job_id)
      * canonical_url
      * (employer_id, normalized title, apply job key) -- catches the same
        requisition re-published under several states with a shared apply key;
        never merges different requisitions by title alone.
    """
    groups = {}
    flags = {}
    for i, r in enumerate(rows):
        emp = r.get("employer_id") or ""
        jid = str(r.get("source_job_id") or "")
        title = norm_title(r.get("title") or "")
        canon = (r.get("canonical_url") or "").strip().lower()
        apply_key = extract_apply_job_key(r.get("apply_url") or "")
        keys = []
        if emp and jid:
            keys.append(("emp_jid", emp, jid.lower()))
        if canon:
            keys.append(("canonical", canon))
        if emp and title and apply_key:
            keys.append(("emp_title_applykey", emp, title, apply_key))
        for k in keys:
            groups.setdefault(k, []).append(i)
    for k, idxs in groups.items():
        if len(idxs) > 1:
            for i in idxs:
                flags.setdefault(i, []).append(k[0])
    return flags, {str(k): v for k, v in groups.items() if len(v) > 1}
