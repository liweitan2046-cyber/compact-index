# -*- coding: utf-8 -*-
"""Independent QA-01.1 evaluation rules (RN-SUPPLY-01.1).

Every check is computed from raw evidence (official page/CXS response, apply
entry response, saved evidence files) and from candidate annotations. Nothing
here trusts a previously assigned `status == verified`; the verified status is
an OUTPUT of these rules, never an input.

Core checks (all required for status == verified):
  1. official_source     official URL / domain / saved evidence exists
  2. official_identity   job id + title match the official posting record
  3. open_status         posting is live (not closed / not expired)
  4. apply_entry         application entry confirmed (form/flow or Workday CXS)
  5. apply_identity      apply entry belongs to the same job (id/title/req)
  6. apply_flow          application form or accessible apply flow present
  7. remote_evidence     explicit remote quote or structured remote field
  8. rn_evidence         RN acceptance quote found verbatim in raw evidence
  9. compact_evidence    Compact License quote supports compact_rule
 10. fields_consistent   enum values + cross-field consistency
 11. evidence_exists     every referenced evidence file exists and is non-empty
"""
import gzip
import html
import json
import os
import re
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

WORKDAY_SITES = ("workday", "centene", "cvs", "magellan")
JP_REQUIRED_SITES = ("centene", "cvs", "uhg", "acentra", "newport", "magellan")

ROLE_FAMILIES = {"utilization_review", "case_management", "telephone_triage"}
REMOTE_TYPES = {"fully_remote"}
COMPACT_RULES = {"required", "accepted", "not_accepted", "unclear"}
RESIDENCE_RULES = {
    "not_stated", "required_in_state", "restricted_to_posting_locations",
    "restricted_states", "restricted_time_zones",
}
WEEKEND_RULES = {"required", "explicitly_free", "unclear"}
STATUSES = {"verified", "pending", "rejected"}

CLOSED_PATTERNS = [
    "has been filled", "position has been filled", "no longer accepting applications",
    "no longer available", "job is no longer", "this job is no longer",
    "job posting has closed", "posting is closed", "this posting is closed",
    "job not found", "the job you are looking for", "job you are trying to apply for",
]
CLOSED_TITLE_PATTERNS = [
    "has been filled", "no longer available", "no longer accepting", "job not found",
    "position has been filled", "page not found", "404", "search jobs", "job search",
]

OFFICIAL_HOSTS = {
    "centene": ["jobs.centene.com"],
    "cvs": ["jobs.cvshealth.com"],
    "uhg": ["careers.unitedhealthgroup.com"],
    "magellan": ["careers.magellanhealth.com"],
    "acentra": ["careers.acentra.com", "careers-acentra.icims.com"],
    "newport": ["careers.newporthealthcare.com", "careers-newportacademy.icims.com"],
    "lever": ["jobs.lever.co"],
    "greenhouse-oscar": ["oscarhealth.com", "job-boards.greenhouse.io"],
    "greenhouse-pointc": ["job-boards.greenhouse.io"],
}

APPLY_HOSTS = {
    "centene": ["centene.wd5.myworkdayjobs.com"],
    "cvs": ["cvshealth.wd1.myworkdayjobs.com"],
    "magellan": ["magellanhealth.wd5.myworkdayjobs.com"],
    "uhg": ["uhg.taleo.net"],
    "acentra": ["careers-acentra.icims.com"],
    "newport": ["careers-newportacademy.icims.com"],
    "lever": ["jobs.lever.co"],
    "greenhouse-oscar": ["job-boards.greenhouse.io"],
    "greenhouse-pointc": ["job-boards.greenhouse.io"],
}


def now_utc():
    return datetime.now(timezone.utc)


def iso_now():
    return now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")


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
    """Extract text for quote matching; keeps script-embedded JSON-LD text."""
    b = re.sub(r"<style.*?</style>", " ", body or "", flags=re.S | re.I)
    b = re.sub(r"</?script[^>]*>", " ", b, flags=re.I)
    b = decode_escapes(b)
    for _ in range(2):
        b = html.unescape(b)
    b = re.sub(r"<[^>]+>", " ", b)
    return norm(b)


def visible_text(body):
    """Visible page text for closed-posting detection (scripts/styles removed)."""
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


def official_hosts(site, jid, employer_id):
    if site == "workday":
        if employer_id == "elevance":
            return ["elevancehealth.wd1.myworkdayjobs.com"]
        if employer_id == "highmark":
            return ["highmarkhealth.wd1.myworkdayjobs.com"]
        return []
    if site == "direct":
        if jid.startswith("imagine360"):
            return ["imagine360.isolvedhire.com"]
        if jid.startswith("nyl"):
            return ["careers.newyorklife.com"]
        if jid.startswith("corvel"):
            return ["recruiting2.ultipro.com", "signin-us.ultipro.com"]
        return []
    return OFFICIAL_HOSTS.get(site, [])


def apply_hosts(site, jid, employer_id):
    if site == "workday":
        return official_hosts(site, jid, employer_id)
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


def closed_in_title(t):
    low = (t or "").lower()
    return [p for p in CLOSED_TITLE_PATTERNS if p in low]


def closed_in_text(t):
    low = (t or "").lower()
    return [p for p in CLOSED_PATTERNS if p in low]


def raw_evidence_files(site, jid, rec):
    """Base raw evidence file(s) used for quote/structured verification."""
    if site in ("centene", "cvs", "uhg", "acentra", "newport", "magellan"):
        return [f"evidence/pages/{site}/{jid}.html.gz"]
    if site == "workday":
        tenant = rec.get("tenant") or ""
        return [f"evidence/raw/workday/{tenant}__{jid}.json"]
    if site == "lever":
        return ["evidence/raw/lever-raw__includedhealth.json"]
    if site == "greenhouse-oscar":
        return ["evidence/raw/greenhouse__oscar.json"]
    if site == "greenhouse-pointc":
        return ["evidence/raw/greenhouse__pointc.json"]
    if site == "direct":
        if jid.startswith("imagine360"):
            return ["evidence/raw/direct-imagine360.html"]
        if jid.startswith("nyl"):
            return ["evidence/raw/direct-newyorklife.html"]
        if jid.startswith("corvel"):
            return ["evidence/raw/direct-corvel.html"]
    return []


def load_base_evidence(site, jid, rec, root=None):
    """Load raw text and structured fields from the saved base evidence files."""
    root = root or ROOT
    out = {"raw_text": "", "structured": {}, "files": raw_evidence_files(site, jid, rec)}
    if site in ("centene", "cvs", "uhg", "acentra", "newport", "magellan"):
        p = os.path.join(root, out["files"][0])
        if os.path.exists(p):
            body = gzip.open(p, "rt", encoding="utf-8", errors="replace").read()
            out["raw_text"] = html_to_text(body)
            jps = extract_jobpostings(body)
            out["structured"] = {
                "jobpostings": [
                    {"title": j.get("title"), "identifier": identifier_values(j),
                     "url": j.get("url"), "validThrough": j.get("validThrough"),
                     "jobLocationType": j.get("jobLocationType"),
                     "jobLocation": j.get("jobLocation")}
                    for j in jps
                ],
                "page_title": page_title(body),
                "visible_text": visible_text(body),
            }
    elif site == "workday":
        p = os.path.join(root, out["files"][0])
        if os.path.exists(p):
            d = json.load(open(p, encoding="utf-8"))
            j = (d.get("response") or {}).get("jobPostingInfo") or {}
            parts = [j.get("title", ""), j.get("jobDescription", ""), j.get("jobReqId", ""),
                     j.get("location", ""), json.dumps(j.get("additionalLocations") or [], ensure_ascii=False)]
            out["raw_text"] = norm(html_to_text(" ".join(str(x) for x in parts)))
            out["structured"] = {
                "workday": {
                    "jobReqId": j.get("jobReqId"), "title": j.get("title"),
                    "location": j.get("location"), "additionalLocations": j.get("additionalLocations"),
                    "canApply": j.get("canApply"), "externalUrl": j.get("externalUrl"),
                    "startDate": j.get("startDate"), "postedOn": j.get("postedOn"),
                    "jobDescription": j.get("jobDescription"),
                }
            }
    elif site == "lever":
        p = os.path.join(root, out["files"][0])
        if os.path.exists(p):
            data = json.load(open(p, encoding="utf-8"))
            for j in data.get("postings", []):
                if str(j.get("id")) == str(jid):
                    lists = " ".join(html_to_text(l.get("content", "")) for l in j.get("lists", []))
                    out["raw_text"] = norm(html_to_text(j.get("description", "")) + " " + lists + " " +
                                           html_to_text(j.get("additionalPlain", "")))
                    out["structured"] = {
                        "lever": {
                            "title": j.get("text"), "workplaceType": j.get("workplaceType"),
                            "location": (j.get("categories") or {}).get("location"),
                            "allLocations": (j.get("categories") or {}).get("allLocations"),
                            "createdAt": j.get("createdAt"), "hostedUrl": j.get("hostedUrl"),
                        }
                    }
                    break
    elif site in ("greenhouse-oscar", "greenhouse-pointc"):
        p = os.path.join(root, out["files"][0])
        if os.path.exists(p):
            data = json.load(open(p, encoding="utf-8"))
            for j in data.get("jobs", []):
                if str(j.get("id")) == str(jid):
                    out["raw_text"] = html_to_text(j.get("content", ""))
                    out["structured"] = {
                        "greenhouse": {
                            "title": j.get("title"), "location": j.get("location"),
                            "updated_at": j.get("updated_at"), "url": j.get("url"),
                        }
                    }
                    break
    elif site == "direct":
        p = os.path.join(root, out["files"][0])
        if os.path.exists(p):
            body = open(p, encoding="utf-8", errors="replace").read()
            out["raw_text"] = html_to_text(body)
            jps = extract_jobpostings(body)
            out["structured"] = {
                "jobpostings": [
                    {"title": j.get("title"), "identifier": identifier_values(j),
                     "url": j.get("url"), "validThrough": j.get("validThrough"),
                     "jobLocationType": j.get("jobLocationType"),
                     "jobLocation": j.get("jobLocation")}
                    for j in jps
                ],
                "page_title": page_title(body),
                "visible_text": visible_text(body),
            }
    return out


def jid_tokens(jid):
    """Candidate identity tokens for a source_job_id."""
    toks = [str(jid)]
    s = str(jid)
    for prefix in ("imagine360-", "nyl-", "corvel-"):
        if s.startswith(prefix):
            toks.append(s[len(prefix):])
    return [t for t in toks if t]


def contains_any(text, tokens):
    low = (text or "").lower()
    return any(t and t.lower() in low for t in tokens)


def structured_remote_evidence(site, structured):
    """Return (ok, evidence_string) from structured official fields."""
    st = structured or {}
    if "workday" in st:
        w = st["workday"]
        title = w.get("title") or ""
        locs = [w.get("location") or ""] + [str(x) for x in (w.get("additionalLocations") or [])]
        loc_txt = "; ".join(l for l in locs if l)
        if re.search(r"\(\s*remote\s*\)|\bremote\b", title, re.I) and re.search(
                r"remote|working at home|work at home|virtual", loc_txt, re.I):
            return True, f"Official Workday title '{title}' + location '{loc_txt}'"
        if re.search(r"remote|working at home|work at home|virtual", loc_txt, re.I):
            return True, f"Official Workday location '{loc_txt}'"
        return False, ""
    if "lever" in st:
        lv = st["lever"]
        loc = lv.get("location") or ""
        if (lv.get("workplaceType") or "").lower() == "remote" or re.search(r"remote", loc, re.I):
            return True, f"Official Lever workplaceType '{lv.get('workplaceType')}' / location '{loc}'"
        return False, ""
    if "greenhouse" in st:
        gh = st["greenhouse"]
        loc = gh.get("location") or ""
        if re.search(r"remote", loc, re.I):
            return True, f"Official Greenhouse location '{loc}'"
        return False, ""
    jps = st.get("jobpostings") or []
    for j in jps:
        jlt = str(j.get("jobLocationType") or "")
        loc = norm(json.dumps(j.get("jobLocation") or "", ensure_ascii=False))
        if "telecommute" in jlt.lower() and re.search(r"remote|work at home|working at home|virtual", loc, re.I):
            m = re.search(r"Remote[-A-Za-z ]*|Work at Home|Working at Home", loc, re.I)
            return True, f"Official JSON-LD jobLocationType={jlt}; jobLocation={m.group(0) if m else loc[:80]}"
        if re.search(r"remote|work at home|working at home|virtual", loc, re.I):
            return True, f"Official JSON-LD jobLocation={loc[:120]}"
    return False, ""


def find_compact_snippet(raw_text):
    m = re.search(r".{0,140}(compact|multi-state|multistate|eNLC|\bNLC\b).{0,140}", raw_text or "", re.I)
    if not m:
        return ""
    s = m.group(0)
    # trim to sentence-ish boundaries
    s = re.sub(r"^\S*\s+", "", s) if len(s) > 280 else s
    return s.strip()[:300]


def compact_rule_supported(rule, raw_text, ann):
    """Check compact_rule against verbatim raw evidence."""
    if rule in ("required", "accepted"):
        combined = " ".join(str(ann.get(k, "")) for k in ("license_quote", "license_block_quote", "compact_evidence_quote"))
        snippet = find_compact_snippet(raw_text)
        if not snippet and not re.search(r"compact|multi-state|multistate|eNLC|\bNLC\b", combined, re.I):
            return False, ""
        evidence = snippet or combined
        # the quote actually used must exist verbatim in raw text
        for k in ("license_quote", "license_block_quote", "compact_evidence_quote"):
            q = norm(ann.get(k, ""))
            if q and q not in norm(raw_text):
                return False, evidence
        if not re.search(r"compact|multi-state|multistate|eNLC|\bNLC\b", evidence, re.I):
            return False, evidence
        if rule == "required":
            if not re.search(r"required|must|hold|active|current|good standing|license in", evidence, re.I):
                return False, evidence
        return True, evidence
    if rule == "not_accepted":
        q = norm(ann.get("license_quote", ""))
        ok = bool(q) and q in norm(raw_text) and bool(re.search(r"not accept|will not accept|does not accept|no compact", q, re.I))
        return ok, q
    if rule == "unclear":
        q = norm(ann.get("license_quote", ""))
        # "multi-state licensure" without naming Compact/eNLC stays unclear
        ok = bool(q) and q in norm(raw_text) and not re.search(r"compact|eNLC|\bNLC\b", q, re.I)
        return ok, q
    return False, ""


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
            "apply now", "upload resume", "cover letter",
        )),
    }


def flow_ok(markers):
    return bool(markers["has_form"] and (markers["file_input"] or markers["password_input"]
                                         or markers["email_input"] or markers["app_fields"]))


def evaluate_bundle(b):
    """Evaluate one job bundle; returns dict with status/checks/reasons/details."""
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
    now = parse_iso_flexible(b.get("now")) or now_utc()
    expected_title = rec.get("title") or ""
    raw_text = rec.get("raw_text") or ""
    structured = rec.get("structured") or {}

    checks = {k: False for k in (
        "official_source", "official_identity", "open_status",
        "apply_entry", "apply_identity", "apply_flow",
        "remote_evidence", "rn_evidence", "compact_evidence",
        "fields_consistent", "evidence_exists",
    )}
    reasons = []
    hard_invalid = []
    details = {"official": {}, "apply": {}, "quotes": {}, "fields": {}}

    # ---------------- evidence file existence ----------------
    ev_files = list(b.get("evidence_files") or [])
    missing_files = []
    empty_files = []
    for rel in ev_files:
        if not rel:
            continue
        p = rel if os.path.isabs(rel) else os.path.join(root, rel)
        if not os.path.exists(p):
            missing_files.append(rel)
        elif os.path.getsize(p) == 0:
            empty_files.append(rel)
    checks["evidence_exists"] = bool(ev_files) and not missing_files and not empty_files
    details["evidence_files"] = {"checked": len(ev_files), "missing": missing_files, "empty": empty_files}
    if not checks["evidence_exists"]:
        reasons.append("evidence_file_missing")

    # ---------------- official posting ----------------
    off_status = off.get("http_status")
    off_body = off.get("body") or ""
    off_final = off.get("final_url") or off.get("url") or ""
    off_kind = off.get("kind") or ""
    off_hosts = official_hosts(site, jid, emp)
    off_host_ok = host_allowed(off_final, off_hosts)
    details["official"].update({"http_status": off_status, "final_url": off_final,
                                "kind": off_kind, "host_ok": off_host_ok})

    explicit_closed = False
    expired = False
    if site in WORKDAY_SITES and (off_kind == "workday_cxs_record" or off_body.lstrip().startswith("{")):
        j = {}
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
        ext_ok = bool(ext_url) and host_allowed(ext_url, apply_hosts(site, jid, emp)) and contains_any(ext_url, jid_tokens(jid))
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
    else:
        jps = extract_jobpostings(off_body)
        chosen = None
        for j in jps:
            if title_matches(expected_title, j.get("title") or ""):
                chosen = j
                break
        if chosen is None and jps:
            chosen = jps[0]
        jp_title = (chosen or {}).get("title") or ""
        jp_ids = identifier_values(chosen or {})
        jp_url = (chosen or {}).get("url") or ""
        jp_valid = (chosen or {}).get("validThrough")
        jp_jlt = (chosen or {}).get("jobLocationType")
        pt = page_title(off_body)
        vis = visible_text(off_body)
        tokens = jid_tokens(jid)
        id_in_url = contains_any(off_final, tokens)
        id_in_jp = contains_any(" ".join(jp_ids) + " " + jp_url, tokens)
        id_in_body = contains_any(off_body, tokens)
        title_ok = bool((jp_title and title_matches(expected_title, jp_title))
                        or title_matches(expected_title, pt)
                        or (expected_title and norm_title(expected_title) in norm_title(vis))
                        or (expected_title and norm_title(expected_title) in norm_title(html_to_text(off_body))))
        identity_ok = bool(title_ok and (id_in_url or id_in_jp or id_in_body))
        jp_required = site in JP_REQUIRED_SITES
        has_jp = bool(jps)
        closed_title = closed_in_title(pt)
        closed_text = closed_in_text(vis)
        vt = parse_iso_flexible(jp_valid)
        expired = bool(vt and vt < now)
        if off_status == 200 and jp_required and not has_jp:
            explicit_closed = True
        if off_status in (404, 410):
            explicit_closed = True
        if closed_title and off_status == 200:
            explicit_closed = True
        if closed_text and off_status == 200 and not (has_jp and jp_title and title_matches(expected_title, jp_title)):
            explicit_closed = True
        if expired:
            explicit_closed = True
        checks["official_source"] = bool(off_status == 200 and off_host_ok)
        checks["official_identity"] = bool(identity_ok)
        checks["open_status"] = bool(off_status == 200 and off_host_ok and identity_ok
                                      and (has_jp if jp_required else True)
                                      and not explicit_closed and not expired)
        details["official"].update({
            "page_title": pt, "jobposting_title": jp_title, "jobposting_ids": jp_ids,
            "jobposting_url": jp_url, "validThrough": jp_valid, "jobLocationType": jp_jlt,
            "has_jobposting": has_jp, "id_in_url": id_in_url, "id_in_jp": id_in_jp,
            "id_in_body": id_in_body, "title_match": title_ok,
            "closed_title_markers": closed_title, "closed_text_markers": closed_text[:5],
            "explicit_closed": explicit_closed, "expired": expired,
        })
        if explicit_closed:
            hard_invalid.append("closed_posting")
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

    # ---------------- application entry ----------------
    ap_status = ap.get("http_status")
    ap_body = ap.get("body") or ""
    ap_final = ap.get("final_url") or ap.get("url") or ""
    ap_hosts = apply_hosts(site, jid, emp)
    ap_host_ok = host_allowed(ap_final, ap_hosts)
    details["apply"].update({"http_status": ap_status, "final_url": ap_final,
                             "host_ok": ap_host_ok, "kind": ap.get("kind")})
    if ap_status == 429:
        details["apply"]["original_rate_limited"] = True

    if site in WORKDAY_SITES:
        fb_body = fb.get("body") or ""
        j = {}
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
        ext_ok = bool(ext_url) and host_allowed(ext_url, apply_hosts(site, jid, emp)) and contains_any(ext_url, jid_tokens(jid))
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
        if not checks["apply_entry"]:
            if ap_status == 429:
                reasons.append("rate_limited_fallback_unconfirmed" if not cxs_ok else "apply_entry_unconfirmed")
            elif ap_gone:
                reasons.append("apply_page_gone")
            else:
                reasons.append("apply_entry_unconfirmed")
        if not checks["apply_identity"]:
            reasons.append("apply_identity_mismatch")
        if not checks["apply_flow"]:
            reasons.append("apply_flow_unconfirmed")
    else:
        # Non-Workday: must be an actual job-specific form/flow page.
        ap_tokens = jid_tokens(jid)
        # UHG: job=NNNN parameter in apply URL and official meta / jobdetail
        uhg_job_param = ""
        uhg_identity_ok = False
        uhg_meta_ok = False
        if site == "uhg":
            m = re.search(r"[?&]job=(\d+)", ap_final or ap.get("url") or "")
            if not m:
                m = re.search(r"[?&]job=(\d+)", ap.get("url") or "")
            uhg_job_param = m.group(1) if m else ""
            off_meta = ""
            mm = re.search(r'<meta[^>]+name=["\']search-job-apply-url["\'][^>]+content=["\']([^"\']+)["\']',
                           off_body, re.I)
            if mm:
                off_meta = mm.group(1)
            if off_meta:
                m2 = re.search(r"[?&]job=(\d+)", off_meta)
                uhg_meta_ok = bool(m2 and m2.group(1) == uhg_job_param)
            else:
                # fall back to the apply URL recorded on the official JobPosting page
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

        # Oscar: resolved embed token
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
        # generic homepage / generic login (not job-specific)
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
            else:  # corvel
                identity_ok = bool(contains_any(ap_final, ap_tokens) and contains_any(ap_body, ap_tokens) and title_ok)
        else:  # iCIMS acentra / newport
            identity_ok = bool(contains_any(ap_final, ap_tokens)
                               and (contains_any(ap_body, ap_tokens) or title_ok))

        # flow requirement: actual form on a job-specific page; NYL/CoreVel
        # client-side/generic-login flows do not satisfy static confirmation.
        flow_required_ok = bool(f_ok and not generic_url)
        if site == "direct" and jid.startswith("nyl"):
            flow_required_ok = False  # SmartApply widget only, no form in static HTML
        if site == "direct" and jid.startswith("corvel"):
            flow_required_ok = False  # redirects to generic UltiPro login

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
            hard_invalid.append("closed_posting")
        if not checks["apply_entry"]:
            if ap_status in (404, 410):
                reasons.append("apply_entry_gone")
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

    # ---------------- evidence quotes ----------------
    # remote
    rq = norm(ann.get("remote_quote") or "")
    remote_text_ok = bool(rq) and rq in norm(raw_text)
    if not remote_text_ok:
        # allow structured official remote field (JSON-LD TELECOMMUTE, location Remote, Workday title/location)
        s_ok, s_ev = structured_remote_evidence(site, structured)
        remote_ok = bool(s_ok)
        remote_ev = s_ev if s_ok else (ann.get("remote_basis") or "")
    else:
        remote_ok = True
        remote_ev = ann.get("remote_quote")
    checks["remote_evidence"] = remote_ok
    details["quotes"]["remote"] = {"quote_found": remote_text_ok, "evidence": remote_ev[:200]}
    if not remote_ok:
        reasons.append("missing_remote_evidence")

    # RN
    rnq = norm(ann.get("rn_quote") or ann.get("license_quote") or "")
    rn_ok = bool(rnq) and rnq in norm(raw_text)
    checks["rn_evidence"] = rn_ok
    details["quotes"]["rn"] = {"quote_found": rn_ok, "quote": rnq[:200]}
    if not rn_ok:
        reasons.append("missing_rn_evidence")

    # Compact
    rule = ann.get("compact_rule") or ""
    c_ok, c_ev = compact_rule_supported(rule, raw_text, ann)
    checks["compact_evidence"] = c_ok
    details["quotes"]["compact"] = {"rule": rule, "evidence": (c_ev or "")[:220]}
    if not c_ok:
        reasons.append("compact_evidence_insufficient")

    # conflict annotation
    conflict = str(ann.get("conflict") or "").strip()
    if conflict:
        reasons.append("license_condition_conflict")
        details["quotes"]["conflict"] = conflict[:200]

    # ---------------- fields / cross-field consistency ----------------
    frow = b.get("row") or {}
    field_errors = []
    if ann.get("role_family") not in ROLE_FAMILIES:
        field_errors.append("role_family_enum")
    if ann.get("compact_rule") not in COMPACT_RULES:
        field_errors.append("compact_rule_enum")
    if ann.get("residence_rule") not in RESIDENCE_RULES:
        field_errors.append("residence_rule_enum")
    if ann.get("weekend_rule") not in WEEKEND_RULES:
        field_errors.append("weekend_rule_enum")
    if not ann.get("license_quote"):
        field_errors.append("license_text_empty")
    if not rnq:
        field_errors.append("rn_license_evidence_empty")
    if not remote_ev:
        field_errors.append("remote_evidence_empty")
    if not ann.get("location_label"):
        field_errors.append("location_label_empty")
    if not ann.get("specified_licenses"):
        field_errors.append("specified_licenses_empty")
    if not ann.get("review_reason"):
        field_errors.append("review_reason_empty")
    if ann.get("residence_rule") == "required_in_state" and not str(ann.get("allowed_residence_states") or "").strip():
        field_errors.append("allowed_residence_states_missing")
    if rule in ("required", "accepted") and not c_ok:
        field_errors.append("compact_rule_without_evidence")
    if conflict:
        field_errors.append("license_conflict_present")
    posted = ann.get("posted_at") or rec.get("posted_at")
    pd = parse_iso_flexible(posted)
    if pd is None:
        field_errors.append("posted_at_invalid")
    elif pd > now:
        field_errors.append("posted_at_future")
    exp = ann.get("expires_at") or rec.get("expires_at")
    if exp:
        ed = parse_iso_flexible(exp)
        if ed is None:
            field_errors.append("expires_at_invalid")
        elif pd and ed < pd:
            field_errors.append("expires_before_posted")
    if not str(rec.get("canonical_url") or "").strip():
        field_errors.append("canonical_url_empty")
    if not str(rec.get("apply_url") or "").strip() and not b.get("resolved_apply_url"):
        field_errors.append("apply_url_empty")
    checks["fields_consistent"] = not field_errors
    details["fields"]["errors"] = field_errors
    if field_errors:
        reasons.append("schema_invalid")

    # ---------------- final status ----------------
    reasons = list(dict.fromkeys(reasons))
    if hard_invalid:
        status = "rejected"
    elif any(not v for k, v in checks.items()):
        status = "pending"
    else:
        status = "verified"

    return {
        "status": status,
        "checks": checks,
        "reasons": reasons,
        "hard_invalid": list(dict.fromkeys(hard_invalid)),
        "details": details,
    }


def check_duplicates(rows):
    """Detect duplicate jobs, including multi-state duplicate postings.

    Rules:
      * same (employer_id, source_job_id) -> duplicate
      * same canonical URL -> duplicate
      * same employer + normalized title + same source_job_id (already above)
      * same employer + normalized title + same location label/state suffix
        across different IDs is NOT automatically duplicate (distinct reqs);
        multi-state duplicate means the same requisition/job ID published for
        several states -> same (employer_id, source_job_id) or same apply URL
        path job id. We also flag same employer + normalized title + same
        apply job key (last path segment / job id) when IDs differ.
    Returns dict: {index: [reasons]} and list of duplicate groups.
    """
    groups = {}
    flags = {}
    for i, r in enumerate(rows):
        emp = r.get("employer_id") or ""
        jid = str(r.get("source_job_id") or "")
        title = norm_title(r.get("title") or "")
        loc = norm(r.get("location_label") or r.get("location") or "")
        canon = (r.get("canonical_url") or "").strip().lower()
        apply_url = (r.get("apply_url") or "").strip().lower()
        keys = []
        if emp and jid:
            keys.append(("emp_jid", emp, jid.lower()))
        if canon:
            keys.append(("canonical", canon))
        if emp and title and apply_url:
            keys.append(("emp_title_apply", emp, title, apply_url))
        for k in keys:
            groups.setdefault(k, []).append(i)
    for k, idxs in groups.items():
        if len(idxs) > 1:
            for i in idxs:
                flags.setdefault(i, []).append(k[0])
    return flags, {str(k): v for k, v in groups.items() if len(v) > 1}
