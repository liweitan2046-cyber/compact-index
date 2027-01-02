/* CompactIndex Sprint 2B / Wave 2 shared Cloudflare Pages Functions edge module.
 *
 * Pure ESM, zero Node-only dependencies so it can be bundled by Wrangler
 * (Workers/esbuild) and imported by Node 22+ in local tests.
 *
 * Lives outside functions/ on purpose: Wrangler exposes every .js file under
 * functions/ as a public route. Only the explicit entry files under
 * functions/ import from here.
 *
 * Contents:
 *   - same-origin jobs API snapshot validation / projection (M5.2 contract)
 *   - role-family filtering + safe edge SSR HTML rendering (list pages)
 *   - deterministic job slug + single-job detail page SSR (Plan B)
 *   - strict fail-closed JobPosting JSON-LD for the single-job page only
 *   - dynamic jobs sitemap.xml handler
 */

export const SNAPSHOT_KEY = "remote-rn.active";
export const SNAPSHOT_SCHEMA = "compactindex.jobs.public_sync.v1";
export const TTL_MS = 48 * 3600 * 1000;
export const MAX_CLOCK_SKEW_MS = 5 * 60 * 1000;
export const API_CACHE_MAX_AGE_SECONDS = 30;
export const SITE_ORIGIN = "https://compactindex.com";
export const JOB_DETAIL_PREFIX = "/jobs/remote-rn/job/";
export const JOB_SHELL_PATH = "/jobs/remote-rn/_job-shell.html";

export const PUBLIC_FIELDS = [
  "employer_id",
  "employer_name",
  "source_job_id",
  "title",
  "role_family",
  "canonical_url",
  "apply_url",
  "remote_type",
  "compact_rule",
  "compact_preferred",
  "license_evidence_short",
  "specified_licenses",
  "residence_rule",
  "allowed_residence_states",
  "work_timezone",
  "shift_text",
  "weekend_rule",
  "required_experience",
  "preferred_experience",
  "specialty",
  "travel",
  "salary_text",
  "posted_at",
  "expires_at",
  "last_verified_at",
  "valid_until",
  "location_label",
  "remote_evidence_short",
  "rn_evidence_short",
  "patient_states",
  "compact_conflict",
  "residence_scope",
  "allowed_residence_state_codes",
  "excluded_residence_state_codes",
  "residence_restrictions_text",
  "residence_evidence",
  "residence_parse_status",
];

const ALLOWED_STATUSES = { ok: true, empty: true, degraded: true };
const RESIDENCE_SCOPES = {
  not_stated: true,
  us_nationwide: true,
  all_us_except: true,
  nlc_states: true,
  nlc_states_except: true,
  listed_states: true,
  unknown: true,
};
const RESIDENCE_PARSE_STATUSES = { parsed: true, not_stated: true, ambiguous: true };

export const ROLE_FAMILY_ROUTES = {
  utilization_review: "/jobs/remote-rn/utilization-review/",
  case_management: "/jobs/remote-rn/case-management/",
  telephone_triage: "/jobs/remote-rn/triage/",
};
export const HUB_ROUTE = "/jobs/remote-rn/";

const ROLE_FAMILY_LABELS = {
  utilization_review: "Utilization review",
  case_management: "Case management",
  telephone_triage: "Telephone triage",
};

const COMPACT_RULE_LABELS = {
  required: "Compact license required",
  accepted: "Compact license accepted",
  not_accepted: "Compact license not accepted",
  unclear: "Compact status not stated — confirm with employer",
  conflict: "License wording conflicts \u2014 verify with employer",
};
// Three distinct "unclear" situations (identical strings in remote-rn.js and
// site/build.py so SSR and hydrated cards never disagree).
const COMPACT_UNCLEAR_PREFERRED_LABEL = "Compact preferred \u2014 confirm license requirement with employer";
const COMPACT_UNCLEAR_MENTIONED_LABEL = "Compact mentioned \u2014 wording unclear, confirm with employer";

const WEEKEND_RULE_LABELS = {
  required: "Weekend availability required",
  explicitly_free: "No weekends required",
  unclear: "Weekends not stated",
};

const TIMEZONE_LABELS = {
  eastern: "Eastern Time",
  central: "Central Time",
  mountain: "Mountain Time",
  pacific: "Pacific Time",
  multiple: "Multiple time zones",
  other: "Other time-zone wording",
  not_stated: "Not stated",
};

const RESIDENCE_LABELS = {
  required_in_state: "Must live in a listed state",
  restricted_states: "Restricted to listed states",
  restricted_to_posting_locations: "Restricted to posting locations",
  restricted_time_zones: "Restricted by time zone",
  not_stated: "Not stated",
};

const STATE_NAMES = {
  AL: "Alabama", AK: "Alaska", AZ: "Arizona", AR: "Arkansas", CA: "California",
  CO: "Colorado", CT: "Connecticut", DE: "Delaware", DC: "District of Columbia",
  FL: "Florida", GA: "Georgia", HI: "Hawaii", ID: "Idaho", IL: "Illinois",
  IN: "Indiana", IA: "Iowa", KS: "Kansas", KY: "Kentucky", LA: "Louisiana",
  ME: "Maine", MD: "Maryland", MA: "Massachusetts", MI: "Michigan",
  MN: "Minnesota", MS: "Mississippi", MO: "Missouri", MT: "Montana",
  NE: "Nebraska", NV: "Nevada", NH: "New Hampshire", NJ: "New Jersey",
  NM: "New Mexico", NY: "New York", NC: "North Carolina", ND: "North Dakota",
  OH: "Ohio", OK: "Oklahoma", OR: "Oregon", PA: "Pennsylvania",
  RI: "Rhode Island", SC: "South Carolina", SD: "South Dakota",
  TN: "Tennessee", TX: "Texas", UT: "Utah", VT: "Vermont", VA: "Virginia",
  WA: "Washington", WV: "West Virginia", WI: "Wisconsin", WY: "Wyoming",
};

// ---------------------------------------------------------------------------
// Deterministic job slug (identical algorithm in edge_render.js,
// site/static/jobs/remote-rn.js and site/static/home-jobs.js).
// Format: <employer_id slug>--<source_job_id slug> (lowercase ASCII, single
// hyphens inside a part, double hyphen separating the two parts so single
// hyphens can never collide).
// ---------------------------------------------------------------------------
function slugPart(value) {
  return String(value === null || value === undefined ? "" : value)
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export function jobSlug(job) {
  if (!job || typeof job !== "object") return "";
  const employer = slugPart(job.employer_id);
  const source = slugPart(job.source_job_id);
  if (!employer || !source) return "";
  const slug = employer + "--" + source;
  return isValidJobSlug(slug) ? slug : "";
}

const JOB_SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*--[a-z0-9]+(?:-[a-z0-9]+)*$/;

export function isValidJobSlug(slug) {
  return typeof slug === "string" && slug.length > 2 && slug.length <= 200 && JOB_SLUG_RE.test(slug);
}

export function jobDetailPath(jobOrSlug) {
  const slug = typeof jobOrSlug === "string"
    ? (isValidJobSlug(jobOrSlug) ? jobOrSlug : "")
    : jobSlug(jobOrSlug);
  return slug ? JOB_DETAIL_PREFIX + slug + "/" : "";
}

export function jobDetailUrl(jobOrSlug) {
  const path = jobDetailPath(jobOrSlug);
  return path ? SITE_ORIGIN + path : "";
}

// ---------------------------------------------------------------------------
// Snapshot validation / projection (identical contract to M5.2 API)
// ---------------------------------------------------------------------------
function parseTs(value) {
  if (typeof value !== "string" || !value.trim()) return NaN;
  const t = Date.parse(value);
  return isNaN(t) ? NaN : t;
}

/* Employer deadline: date-only YYYY-MM-DD means 00:00:00Z; any other value
 * must be a valid ISO timestamp with a valid calendar date. */
function parseDeadlineDate(value) {
  if (typeof value !== "string") return NaN;
  const s = value.trim();
  if (!s) return NaN;
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) {
    const day = validDateOnly(s);
    return day ? Date.parse(day + "T00:00:00Z") : NaN;
  }
  if (/^\d{4}-\d{2}-\d{2}/.test(s) && !validDateOnly(s.slice(0, 10))) return NaN;
  return parseTs(s);
}

function isoSeconds(ms) {
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
}

function isNonEmptyString(value) {
  return typeof value === "string" && value.trim().length > 0 && !/[\u0000-\u001f]/.test(value);
}

function isHttpsUrl(value) {
  if (!isNonEmptyString(value) || value.length > 2048) return false;
  if (/[\s<>"']/.test(value)) return false;
  try {
    const u = new URL(value);
    return u.protocol === "https:" && !!u.hostname;
  } catch (e) {
    return false;
  }
}

function hasUnsafeText(value) {
  if (typeof value !== "string") return false;
  const low = value.toLowerCase();
  return low.includes("<script") || low.includes("javascript:") || low.includes("onerror=");
}

const STRICT_TRANSPORT_SECURITY = "max-age=31536000; includeSubDomains";
const PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=()";
const CONTENT_SECURITY_POLICY = "default-src 'self'; script-src 'self' https://static.cloudflareinsights.com; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' https://cloudflareinsights.com; frame-src https://www.youtube-nocookie.com; object-src 'none'; base-uri 'self'; frame-ancestors 'self'";

function publicHeaders(cacheControl) {
  return {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": cacheControl,
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
    "Strict-Transport-Security": STRICT_TRANSPORT_SECURITY,
    "Permissions-Policy": PERMISSIONS_POLICY,
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Frame-Options": "SAMEORIGIN",
  };
}

function unavailableBody(generatedAt) {
  return {
    generated_at: typeof generatedAt === "string" ? generatedAt : "",
    valid_until: "",
    status: "unavailable",
    total: 0,
    employer_count: 0,
    jobs: [],
  };
}

function unavailableResponse(generatedAt) {
  return new Response(JSON.stringify(unavailableBody(generatedAt)), {
    status: 503,
    headers: publicHeaders("no-store"),
  });
}

function cacheControlFor(remainingMs) {
  if (!isFinite(remainingMs) || remainingMs <= 0) return "public, max-age=0, must-revalidate";
  const remainingSeconds = remainingMs / 1000;
  if (remainingSeconds <= 2) return "public, max-age=0, must-revalidate";
  const maxAge = Math.max(0, Math.min(API_CACHE_MAX_AGE_SECONDS, Math.floor(remainingSeconds) - 1));
  return "public, max-age=" + maxAge + ", must-revalidate";
}

function validateSnapshot(snapshot) {
  if (!snapshot || typeof snapshot !== "object" || Array.isArray(snapshot)) return "snapshot_not_object";
  if (snapshot.schema !== SNAPSHOT_SCHEMA) return "snapshot_schema_invalid";
  if (!ALLOWED_STATUSES[snapshot.status]) return "snapshot_status_invalid";
  if (!Array.isArray(snapshot.jobs)) return "snapshot_jobs_not_array";
  if (!Array.isArray(snapshot.revoked_job_keys || [])) return "snapshot_revoked_invalid";
  if (isNaN(parseTs(snapshot.generated_at))) return "snapshot_generated_at_invalid";
  return "";
}

function cmpTimeDesc(a, b) {
  const na = isNaN(a), nb = isNaN(b);
  if (na && nb) return 0;
  if (na) return 1;
  if (nb) return -1;
  if (b !== a) return b - a;
  return 0;
}

function cmpStrAsc(a, b) {
  const sa = a || "", sb = b || "";
  return sa < sb ? -1 : (sa > sb ? 1 : 0);
}

export function evaluateSnapshot(snapshot, nowMs) {
  const now = typeof nowMs === "number" && isFinite(nowMs) ? nowMs : Date.now();
  const invalid = validateSnapshot(snapshot);
  if (invalid) {
    return {
      httpStatus: 503,
      cacheControl: "no-store",
      payload: unavailableBody(snapshot && snapshot.generated_at),
      filtered: [{ reason: invalid }],
    };
  }
  const generatedAt = parseTs(snapshot.generated_at);
  if (generatedAt > now + MAX_CLOCK_SKEW_MS) {
    return {
      httpStatus: 503,
      cacheControl: "no-store",
      payload: unavailableBody(snapshot.generated_at),
      filtered: [{ reason: "snapshot_generated_at_future" }],
    };
  }
  // An old snapshot is never served as valid, even if some job rows would
  // still pass their individual timestamps (fail closed -> 503 unavailable).
  if (now - generatedAt > TTL_MS) {
    return {
      httpStatus: 503,
      cacheControl: "no-store",
      payload: unavailableBody(snapshot.generated_at),
      filtered: [{ reason: "snapshot_generated_at_expired" }],
    };
  }
  const revoked = new Set();
  for (const k of snapshot.revoked_job_keys || []) {
    if (typeof k === "string" && k) revoked.add(k);
  }
  const seen = new Set();
  const seenSlugs = new Set();
  const out = [];
  const filtered = [];
  for (const job of snapshot.jobs) {
    if (!job || typeof job !== "object" || Array.isArray(job)) {
      filtered.push({ reason: "job_not_object" });
      continue;
    }
    const key = String(job.employer_id || "") + ":" + String(job.source_job_id || "");
    if (!isNonEmptyString(job.employer_id) || !isNonEmptyString(job.source_job_id)) {
      filtered.push({ job_key: key, reason: "missing_identity" });
      continue;
    }
    if (seen.has(key)) {
      return {
        httpStatus: 503,
        cacheControl: "no-store",
        payload: unavailableBody(snapshot.generated_at),
        filtered: [{ job_key: key, reason: "duplicate_job_key" }],
      };
    }
    seen.add(key);
    if (revoked.has(key)) {
      filtered.push({ job_key: key, reason: "revoked" });
      continue;
    }
    const slug = jobSlug(job);
    if (!slug) {
      filtered.push({ job_key: key, reason: "invalid_job_slug" });
      continue;
    }
    if (seenSlugs.has(slug)) {
      // Distinct employer/source ids can normalize to the same detail URL
      // (for example "JR_123" vs "JR-123"): fail closed rather than collide.
      return {
        httpStatus: 503,
        cacheControl: "no-store",
        payload: unavailableBody(snapshot.generated_at),
        filtered: [{ job_key: key, job_slug: slug, reason: "duplicate_job_slug" }],
      };
    }
    seenSlugs.add(slug);
    if (!isNonEmptyString(job.title) || !isNonEmptyString(job.employer_name) ||
        !isNonEmptyString(job.canonical_url) || !isNonEmptyString(job.apply_url) ||
        !isNonEmptyString(job.last_verified_at) || !isNonEmptyString(job.valid_until)) {
      filtered.push({ job_key: key, job_slug: slug, reason: "missing_public_field" });
      continue;
    }
    if (!isHttpsUrl(job.canonical_url) || !isHttpsUrl(job.apply_url)) {
      filtered.push({ job_key: key, job_slug: slug, reason: "non_https_url" });
      continue;
    }
    if (job.remote_type !== "fully_remote") {
      filtered.push({ job_key: key, job_slug: slug, reason: "not_fully_remote" });
      continue;
    }
    const lv = parseTs(job.last_verified_at);
    const vu = parseTs(job.valid_until);
    if (isNaN(lv) || isNaN(vu)) {
      filtered.push({ job_key: key, job_slug: slug, reason: "invalid_timestamp" });
      continue;
    }
    if (lv > now + MAX_CLOCK_SKEW_MS) {
      filtered.push({ job_key: key, job_slug: slug, reason: "future_verification_time" });
      continue;
    }
    if (vu <= lv) {
      filtered.push({ job_key: key, job_slug: slug, reason: "valid_until_before_verified" });
      continue;
    }
    // Employer deadline (expires_at, 410) and 48h verification TTL (503) are
    // separate clocks:
    //   - expires_at non-empty and parseable -> now >= expires_at is a real
    //     posting expiry (410 expired_valid_until, noindex follow). Date-only
    //     YYYY-MM-DD is 00:00:00Z.
    //   - expires_at empty -> valid_until smaller than lv+48h is an employer
    //     deadline (410 at now >= valid_until); otherwise now >= lv+48h
    //     (including valid_until === lv+48h) is TTL-only sync lag (503
    //     expired_ttl with Retry-After, never noindex).
    const ttlEnd = lv + TTL_MS;
    const expTs = parseDeadlineDate(job.expires_at);
    if (!isNaN(expTs)) {
      if (now >= expTs) {
        filtered.push({ job_key: key, job_slug: slug, reason: "expired_valid_until" });
        continue;
      }
      if (now >= ttlEnd) {
        filtered.push({ job_key: key, job_slug: slug, reason: "expired_ttl" });
        continue;
      }
    } else {
      if (vu < ttlEnd && now >= vu) {
        filtered.push({ job_key: key, job_slug: slug, reason: "expired_valid_until" });
        continue;
      }
      if (now >= ttlEnd) {
        filtered.push({ job_key: key, job_slug: slug, reason: "expired_ttl" });
        continue;
      }
    }
    if (Object.prototype.hasOwnProperty.call(job, "residence_parse_status") &&
        !RESIDENCE_PARSE_STATUSES[job.residence_parse_status]) {
      filtered.push({ job_key: key, reason: "invalid_residence_parse_status" });
      continue;
    }
    if (Object.prototype.hasOwnProperty.call(job, "residence_scope") &&
        !RESIDENCE_SCOPES[job.residence_scope]) {
      filtered.push({ job_key: key, reason: "invalid_residence_scope" });
      continue;
    }
    let unsafe = false;
    for (const f of PUBLIC_FIELDS) {
      if (hasUnsafeText(job[f])) { unsafe = true; break; }
    }
    if (unsafe) {
      filtered.push({ job_key: key, reason: "unsafe_text" });
      continue;
    }
    const projected = {};
    for (const f of PUBLIC_FIELDS) {
      if (Object.prototype.hasOwnProperty.call(job, f)) projected[f] = job[f];
    }
    // Always normalize valid_until to an UTC "Z" timestamp, capped by the TTL
    // computed from last_verified_at and the employer deadline (expires_at).
    projected.valid_until = isoSeconds(isNaN(expTs) ? Math.min(vu, ttlEnd) : Math.min(vu, ttlEnd, expTs));
    out.push(projected);
  }
  // Same order as the client's default "Newest posted" sort:
  // posted_at DESC -> compact_rule "unclear" last -> last_verified_at DESC
  // -> employer_name ASC -> source_job_id ASC
  out.sort(function (a, b) {
    let c = cmpTimeDesc(parseTs(a.posted_at), parseTs(b.posted_at));
    if (c) return c;
    const ua = compactRuleKey(a) === "unclear" ? 1 : 0;
    const ub = compactRuleKey(b) === "unclear" ? 1 : 0;
    if (ua !== ub) return ua - ub;
    c = cmpTimeDesc(parseTs(a.last_verified_at), parseTs(b.last_verified_at));
    if (c) return c;
    c = cmpStrAsc(a.employer_name, b.employer_name);
    if (c) return c;
    return cmpStrAsc(a.source_job_id, b.source_job_id);
  });
  const employers = new Set();
  let nearestRemaining = Infinity;
  let earliestValidMs = Infinity;
  for (const j of out) {
    employers.add(j.employer_id);
    const lv = parseTs(j.last_verified_at);
    const vu = parseTs(j.valid_until);
    if (!isNaN(lv) && !isNaN(vu)) {
      let end = Math.min(vu, lv + TTL_MS);
      const exp = parseDeadlineDate(j.expires_at);
      if (!isNaN(exp)) end = Math.min(end, exp);
      nearestRemaining = Math.min(nearestRemaining, end - now);
      earliestValidMs = Math.min(earliestValidMs, vu);
    }
  }
  let status;
  if (out.length) status = snapshot.status === "degraded" ? "degraded" : "ok";
  else status = snapshot.status === "degraded" ? "degraded" : "empty";
  const validUntil = earliestValidMs === Infinity ? "" : isoSeconds(earliestValidMs);
  const payload = {
    generated_at: snapshot.generated_at,
    valid_until: validUntil,
    status: status,
    total: out.length,
    employer_count: employers.size,
    jobs: out,
  };
  return {
    httpStatus: 200,
    cacheControl: cacheControlFor(nearestRemaining === Infinity ? 0 : nearestRemaining),
    payload: payload,
    filtered: filtered,
  };
}

/* Same-origin API handler. `method` is the already-resolved HTTP method. */
export async function handleApiRequest(context, method) {
  const m = String(method || "GET").toUpperCase();
  if (m !== "GET" && m !== "HEAD") {
    return new Response(JSON.stringify({
      generated_at: "", valid_until: "", status: "method_not_allowed",
      total: 0, employer_count: 0, jobs: [],
    }), {
      status: 405,
      headers: Object.assign(publicHeaders("no-store"), { Allow: "GET, HEAD" }),
    });
  }
  const env = context && context.env ? context.env : {};
  try {
    const kv = env.JOBS_SNAPSHOT;
    if (!kv || typeof kv.get !== "function") {
      return unavailableResponse("");
    }
    const raw = await kv.get(SNAPSHOT_KEY);
    if (raw === null || raw === undefined || raw === "") {
      return unavailableResponse("");
    }
    let snapshot;
    try {
      snapshot = JSON.parse(typeof raw === "string" ? raw : String(raw));
    } catch (e) {
      return unavailableResponse("");
    }
    const result = evaluateSnapshot(snapshot, Date.now());
    if (result.httpStatus !== 200) {
      return new Response(JSON.stringify(result.payload), {
        status: result.httpStatus,
        headers: publicHeaders("no-store"),
      });
    }
    const headers = publicHeaders(result.cacheControl);
    const body = m === "HEAD" ? null : JSON.stringify(result.payload);
    return new Response(body, { status: 200, headers: headers });
  } catch (e) {
    return unavailableResponse("");
  }
}

// ---------------------------------------------------------------------------
// Role-family filtering and metadata helpers
// ---------------------------------------------------------------------------
export function isKnownRoleFamily(roleFamily) {
  return typeof roleFamily === "string" && Object.prototype.hasOwnProperty.call(ROLE_FAMILY_ROUTES, roleFamily);
}

export function filterJobsByRole(jobs, roleFamily) {
  const list = Array.isArray(jobs) ? jobs : [];
  if (roleFamily === null || roleFamily === undefined || roleFamily === "") return list.slice();
  if (!isKnownRoleFamily(roleFamily)) return [];
  return list.filter(function (j) { return j && j.role_family === roleFamily; });
}

function routeForRole(roleFamily) {
  if (isKnownRoleFamily(roleFamily)) return ROLE_FAMILY_ROUTES[roleFamily];
  return HUB_ROUTE;
}

// ---------------------------------------------------------------------------
// Safe escaping / formatting helpers
// ---------------------------------------------------------------------------
function escapeHtml(value) {
  return String(value === null || value === undefined ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function escapeXml(value) {
  return String(value === null || value === undefined ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

function safeText(value) {
  return typeof value === "string" ? value.trim() : "";
}

function isUnknownValue(value) {
  const t = safeText(value).toLowerCase();
  return !t || t === "not stated" || t === "not_stated" || t === "unknown" || t === "n/a";
}

function formatUtcStamp(value) {
  const ts = parseTs(value);
  if (isNaN(ts)) return "";
  const iso = new Date(ts).toISOString();
  return iso.slice(0, 10) + " " + iso.slice(11, 16) + " UTC";
}

function compactRuleKey(job) {
  if (job.compact_conflict) return "conflict";
  const rule = String(job.compact_rule || "unclear");
  return COMPACT_RULE_LABELS[rule] ? rule : "unclear";
}

// "Compact mentioned" evidence: wording in the posting's own license evidence
// or specified-license fields that names compact / multistate licensure
// without resolving the base rule. Mirrors mentionsCompactWording() in
// site/static/jobs/remote-rn.js and _rn_mentions_compact() in site/build.py.
function mentionsCompactWording(job) {
  if (!job || typeof job !== "object") return false;
  const parts = [job.license_evidence_short, job.compact_evidence_short, job.specified_licenses];
  for (const p of parts) {
    if (typeof p === "string" && /\b(?:compact|multi-?state)\b/i.test(p)) return true;
  }
  return false;
}

function compactRuleLabel(job) {
  const key = compactRuleKey(job);
  if (key !== "unclear") return COMPACT_RULE_LABELS[key];
  if (job && job.compact_preferred) return COMPACT_UNCLEAR_PREFERRED_LABEL;
  if (mentionsCompactWording(job)) return COMPACT_UNCLEAR_MENTIONED_LABEL;
  return COMPACT_RULE_LABELS.unclear;
}

// ---- Residence summary (ported 1:1 from site/static/jobs/remote-rn.js so the
// edge-rendered card and the hydrated client card show identical text).
function residenceKey(job) {
  const rule = safeText(job && job.residence_rule) || "not_stated";
  return RESIDENCE_LABELS[rule] ? rule : "not_stated";
}

function residenceStructured(job) {
  const scope = safeText(job && job.residence_scope);
  const status = safeText(job && job.residence_parse_status);
  const allowedSrc = job && Array.isArray(job.residence_allowed_codes)
    ? job.residence_allowed_codes
    : (job && Array.isArray(job.allowed_residence_state_codes) ? job.allowed_residence_state_codes : null);
  const excludedSrc = job && Array.isArray(job.residence_excluded_codes)
    ? job.residence_excluded_codes
    : (job && Array.isArray(job.excluded_residence_state_codes) ? job.excluded_residence_state_codes : null);
  const allowed = Array.isArray(allowedSrc) ? allowedSrc.slice() : [];
  const excluded = Array.isArray(excludedSrc) ? excludedSrc.slice() : [];
  const restrictions = safeText(job && job.residence_restrictions_text);
  const evidence = safeText(job && job.residence_evidence) || safeText(job && job.allowed_residence_states);
  if (!status && !scope) {
    return { scope: "unknown", status: "ambiguous", allowed: [], excluded: [], restrictions: "", evidence: evidence };
  }
  return {
    scope: scope || "unknown",
    status: status || "ambiguous",
    allowed: allowed,
    excluded: excluded,
    restrictions: restrictions,
    evidence: evidence,
  };
}

export function residenceSummary(job) {
  const r = residenceStructured(job);
  const rule = residenceKey(job);
  if (rule === "restricted_time_zones") {
    const hasParsedStates = r.status === "parsed" && r.scope !== "unknown" && r.scope !== "not_stated";
    if (!hasParsedStates) return "Restricted by time zone \u2014 confirm with employer";
  }
  if (r.status === "not_stated" || r.scope === "not_stated") return "Not stated";
  if (r.status !== "parsed" || r.scope === "unknown") {
    return rule === "not_stated" ? "Not stated" : "Wording unclear \u2014 confirm with employer";
  }
  const codes = r.allowed.join(", ");
  const exc = r.excluded.join(", ");
  const note = r.restrictions ? " (" + r.restrictions + ")" : "";
  if (r.scope === "all_us_except") return "All states except " + (exc || "none listed") + note;
  if (r.scope === "nlc_states") return "Must live in an active NLC state" + note;
  if (r.scope === "nlc_states_except") return "Restricted to: NLC member states except " + (exc || "none listed") + note;
  const prefix = {
    required_in_state: "Must live in: ",
    restricted_states: "Restricted to: ",
    restricted_to_posting_locations: "Near posted locations: ",
  }[rule] || "Listed states: ";
  if (r.restrictions) return prefix + codes + " \u2014 " + r.restrictions + " (not all of " + codes + ")";
  return prefix + codes;
}

// ---- Time-zone parser (ported 1:1 from site/static/jobs/remote-rn.js so the
// edge-rendered card and the hydrated client card show identical text).
// Two-letter abbreviations (ET/CT/MT/PT) are only read in an explicit
// time-zone context so "Connecticut (CT)" is never treated as Central Time.
const ZONE_LOOKUP = {
  ET: "eastern", EST: "eastern", EDT: "eastern", EASTERN: "eastern",
  CT: "central", CST: "central", CDT: "central", CENTRAL: "central",
  MT: "mountain", MST: "mountain", MDT: "mountain", MOUNTAIN: "mountain",
  PT: "pacific", PST: "pacific", PDT: "pacific", PACIFIC: "pacific",
};
const TIMEZONE_KEYS = ["eastern", "central", "mountain", "pacific"];
const ZONE_TOKEN_ALT = "(?:ET|CT|MT|PT|EST|EDT|CST|CDT|MST|MDT|PST|PDT)";
const ZONE_TOKEN_LIST_ALT = ZONE_TOKEN_ALT + "(?:\\s*[/,&]\\s*" + ZONE_TOKEN_ALT + ")*";

function zoneKey(token) {
  const t = String(token || "").toUpperCase().replace(/\./g, "").trim();
  return ZONE_LOOKUP[t] || "";
}

function zoneDisplay(raw) {
  const t = String(raw || "").replace(/\s+/g, " ").trim();
  if (/^[A-Za-z]{2,3}$/.test(t) && ZONE_LOOKUP[t.toUpperCase()]) return t.toUpperCase();
  return t;
}

function joinZoneTokens(tokens) {
  return (tokens || []).map(function (t) { return zoneDisplay(t.raw); }).join("/");
}

function mergeZoneTokens(base, extra) {
  const out = (base || []).slice();
  (extra || []).forEach(function (t) {
    const dup = out.some(function (x) { return x.key === t.key && zoneDisplay(x.raw).toLowerCase() === zoneDisplay(t.raw).toLowerCase(); });
    if (!dup) out.push(t);
  });
  return out;
}

function splitZoneList(str, baseIndex) {
  const out = [];
  const re = /\b(EST|EDT|CST|CDT|MST|MDT|PST|PDT|ET|CT|MT|PT)\b/gi;
  let m;
  while ((m = re.exec(str)) !== null) {
    const key = zoneKey(m[1]);
    if (key) out.push({ index: baseIndex + m.index, raw: m[1], key: key });
  }
  return out;
}

function timezoneTokens(seg, allowBareCodes) {
  const s = String(seg || "");
  let found = [];
  let m;
  const re3 = /\b(eastern|est|edt|central|cst|cdt|mountain|mst|mdt|pacific|pst|pdt)\b/gi;
  while ((m = re3.exec(s)) !== null) {
    const k3 = zoneKey(m[1]);
    if (k3) found.push({ index: m.index, raw: m[1], key: k3 });
  }
  const reList = new RegExp("\\b(" + ZONE_TOKEN_LIST_ALT + ")\\s+time\\s*zones?\\b", "gi");
  while ((m = reList.exec(s)) !== null) {
    found = found.concat(splitZoneList(m[1], m.index));
  }
  const reAfterClock = /\b(?:\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?)|\d{1,2}:\d{2})(?:\s*(?:[-\u2013\u2014]|to)\s*\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?)?)?\s+((?:ET|CT|MT|PT|EST|EDT|CST|CDT|MST|MDT|PST|PDT)(?:\s*[/&]\s*(?:ET|CT|MT|PT|EST|EDT|CST|CDT|MST|MDT|PST|PDT))*)/g;
  while ((m = reAfterClock.exec(s)) !== null) {
    found = found.concat(splitZoneList(m[1], m.index + m[0].length - m[1].length));
  }
  const reAfterRange = /\b\d{1,2}\s*(?:[-\u2013\u2014]|to)\s*\d{1,2}\s+((?:ET|CT|MT|PT|EST|EDT|CST|CDT|MST|MDT|PST|PDT)(?:\s*[/&]\s*(?:ET|CT|MT|PT|EST|EDT|CST|CDT|MST|MDT|PST|PDT))*)/g;
  while ((m = reAfterRange.exec(s)) !== null) {
    found = found.concat(splitZoneList(m[1], m.index + m[0].length - m[1].length));
  }
  const rePair = /\b((?:ET|PT)\s*[/&]\s*(?:ET|CT|MT|PT)|(?:ET|CT|MT|PT)\s*[/&]\s*(?:ET|PT))\b/g;
  while ((m = rePair.exec(s)) !== null) {
    found = found.concat(splitZoneList(m[1], m.index));
  }
  if (allowBareCodes) {
    const reBare = /\b(ET|CT|MT|PT)\b/g;
    while ((m = reBare.exec(s)) !== null) {
      const kb = zoneKey(m[1]);
      if (kb) found.push({ index: m.index, raw: m[1], key: kb });
    }
  }
  found.sort(function (a, b) { return a.index - b.index; });
  const out = [];
  const seen = {};
  found.forEach(function (t) {
    const k = t.key + "|" + zoneDisplay(t.raw).toLowerCase();
    if (seen[k]) return;
    seen[k] = true;
    out.push(t);
  });
  return out;
}

function hasShiftIndicator(seg) {
  const s = String(seg || "");
  return /(\d{1,2}(?::\d{2})?\s*(?:[aApP]\.?[mM]\.?))|(\d{1,2}:\d{2})|\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|wed|thu|fri|sat|sun)\b|\b(hours?|shift|schedule|full-time|part-time)\b/i.test(s);
}

function hasResidenceKeyword(seg) {
  return /\b(located in|reside|resides|residing|residents?|must live|live in|lives in|residency|based in|must be based|commuting|commutable)\b/i.test(seg);
}

function timezoneFieldText(v) {
  // Mirrors the client text() helper: structured fields may be arrays
  // (e.g. residence_zones: ["Eastern"]), which String() joins with commas.
  return v === null || v === undefined ? "" : String(v).trim();
}

function timezoneInfo(input) {
  const isJob = !!(input && typeof input === "object");
  const raw = isJob ? timezoneFieldText(input.work_timezone) : timezoneFieldText(input);
  let structuredRes = [], structuredShift = [], structuredWindow = "", source = "none";
  if (isJob) {
    const rz = input.residence_zones;
    const rzSafe = timezoneFieldText(rz);
    if (rz !== undefined && rz !== null && rzSafe !== "" && !isUnknownValue(rzSafe)) {
      const rzText = Array.isArray(rz) ? rz.join("/") : rzSafe;
      structuredRes = timezoneTokens(rzText, true);
      if (structuredRes.length) source = "structured";
    }
    const stz = input.shift_timezone;
    const stzSafe = timezoneFieldText(stz);
    if (stz !== undefined && stz !== null && stzSafe !== "" && !isUnknownValue(stzSafe)) {
      const stzText = Array.isArray(stz) ? stz.join("/") : stzSafe;
      structuredShift = timezoneTokens(stzText, true);
      if (structuredShift.length) source = "structured";
    }
    const sw = input.shift_window;
    const swSafe = timezoneFieldText(sw);
    if (sw !== undefined && sw !== null && swSafe !== "" && !isUnknownValue(swSafe)) {
      structuredWindow = swSafe;
      if (source === "none") source = "structured";
    }
  }
  const shiftFallback = (isJob && isUnknownValue(raw) && !structuredShift.length && !structuredRes.length)
    ? timezoneFieldText(input.shift_text)
    : "";
  if (isUnknownValue(raw) && !structuredShift.length && !structuredRes.length && isUnknownValue(shiftFallback)) {
    return { bucket: "not_stated", buckets: [], residenceZones: structuredRes, shiftZones: structuredShift, residenceText: joinZoneTokens(structuredRes), shiftText: joinZoneTokens(structuredShift), shiftWindow: structuredWindow, evidence: raw, source: source };
  }
  let rawRes = [], rawShift = [], rawShiftSegs = [];
  if (!isUnknownValue(raw)) {
    const allowBare = /^\s*(ET|PT)(\s+(hours?|shift|schedule))?\s*$/i.test(raw);
    raw.split(/[;\n]+/).forEach(function (seg) {
      const s = safeText(seg);
      if (!s) return;
      const toks = timezoneTokens(s, allowBare);
      const residenceSeg = hasResidenceKeyword(s) || (!hasShiftIndicator(s) && /\btime\s*zones\b/i.test(s));
      if (toks.length) {
        if (residenceSeg) rawRes = mergeZoneTokens(rawRes, toks);
        else { rawShift = mergeZoneTokens(rawShift, toks); rawShiftSegs.push(s); }
      } else if (hasShiftIndicator(s)) {
        rawShiftSegs.push(s);
      }
    });
    if (source === "none") source = "parsed";
  } else if (!isUnknownValue(shiftFallback)) {
    shiftFallback.split(/[;\n]+/).forEach(function (seg) {
      const s = safeText(seg);
      if (!s) return;
      const toks = timezoneTokens(s, false);
      const residenceSeg = hasResidenceKeyword(s) || (!hasShiftIndicator(s) && /\btime\s*zones\b/i.test(s));
      if (toks.length && !residenceSeg) {
        rawShift = mergeZoneTokens(rawShift, toks);
        rawShiftSegs.push(s);
      }
    });
    if (rawShift.length && source === "none") source = "shift_fallback";
  }
  const resTokens = structuredRes.length ? structuredRes : rawRes;
  const shiftTokens = structuredShift.length ? structuredShift : rawShift;
  const shiftWindow = structuredWindow || rawShiftSegs.join("; ");
  const keys = [];
  shiftTokens.forEach(function (t) {
    if (TIMEZONE_KEYS.indexOf(t.key) !== -1 && keys.indexOf(t.key) === -1) keys.push(t.key);
  });
  keys.sort(function (a, b) { return TIMEZONE_KEYS.indexOf(a) - TIMEZONE_KEYS.indexOf(b); });
  let bucket;
  if (keys.length === 0) bucket = (resTokens.length || isUnknownValue(raw)) ? "not_stated" : "other";
  else if (keys.length === 1) bucket = keys[0];
  else bucket = "multiple";
  return {
    bucket: bucket, buckets: keys,
    residenceZones: resTokens, shiftZones: shiftTokens,
    residenceText: joinZoneTokens(resTokens), shiftText: joinZoneTokens(shiftTokens),
    shiftWindow: shiftWindow, evidence: raw, source: source,
  };
}

function timezoneShiftLabel(info) {
  if (info.bucket === "multiple") return "Multiple time zones" + (info.shiftText ? " (" + info.shiftText + ")" : "");
  if (info.bucket === "other") return "Other time-zone wording";
  if (info.bucket === "not_stated") return "Time zone not stated";
  const base = TIMEZONE_LABELS[info.bucket] || "Time zone stated";
  if (info.shiftText && /^[A-Z]{2,3}(\/[A-Z]{2,3})*$/.test(info.shiftText)) return base + " (" + info.shiftText + ")";
  return base;
}

function scheduleSummary(job) {
  const tz = timezoneShiftLabel(timezoneInfo(job || {}));
  const weekend = WEEKEND_RULE_LABELS[String((job && job.weekend_rule) || "unclear")] || WEEKEND_RULE_LABELS.unclear;
  return { tz: tz, weekend: weekend };
}

function experienceSummary(job) {
  const req = safeText(job.required_experience);
  return isUnknownValue(req) ? "Not stated" : req;
}

// ---- Experience card label (ported 1:1 from site/static/jobs/remote-rn.js
// analyzeExperienceDetail / experienceBucket / experienceCardLabel). English
// number words one..twenty, "(2)" normalization, month conversion, complex OR
// / "plus" multi-condition requirements -> See employer requirements, and the
// same bucket the filter uses. The group bucket label ("2–4 years") is NEVER
// presented as the employer's wording; a faithful exact label is shown only
// when the posting text yields one.
const EXP_NUMBER_WORDS = {
  zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8,
  nine: 9, ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15,
  sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19, twenty: 20, thirty: 30,
  forty: 40, fifty: 50, sixty: 60,
};
const EXP_NUM_WORD_ALT = "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty";
const EXP_NUM = "(\\d+(?:\\.\\d+)?|" + EXP_NUM_WORD_ALT + ")";
const EXP_DUR_WORD = "(?:\\d+(?:\\.\\d+)?|" + EXP_NUM_WORD_ALT + ")";
const EXP_DUR = "\\b" + EXP_DUR_WORD + "\\s*(?:years?|yrs?|months?|mos?)\\b";

function expNumberToken(tok) {
  const t = String(tok || "").toLowerCase().trim();
  if (!t) return NaN;
  if (/^\d+(?:\.\d+)?$/.test(t)) return parseFloat(t);
  if (Object.prototype.hasOwnProperty.call(EXP_NUMBER_WORDS, t)) return EXP_NUMBER_WORDS[t];
  return NaN;
}

function normalizeExperienceText(value) {
  let s = safeText(value);
  if (!s) return "";
  s = s.replace(/[\u2013\u2014]/g, "-");
  s = s.replace(/\b(one|two|three|four|five|six|seven|eight|nine|ten)\s*\(\s*\d+\s*\)/gi, "$1");
  return s.replace(/\s+/g, " ").trim();
}

function expFmtNum(n) {
  return String(Math.round(n * 100) / 100);
}

function isPreferredOnlyExpClause(p) {
  const pref = /\b(preferred|preferably|desirable|a plus|nice to have|bonus)\b/i.test(p);
  const req = /\b(required|require|requires|minimum|min\.?|at least|must)\b/i.test(p);
  return pref && !req;
}

function stripPreferredExp(s) {
  const t = s.replace(/\bor\s+(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)\s*(?:years?|yrs?|months?|mos?)[^,.;]*\b(preferred|preferably|desirable|a plus)\b/gi, "");
  const clauses = [];
  for (const clause of t.split(/;\s*/)) {
    const c = clause.trim();
    if (!c) continue;
    const rawParts = c.split(/,\s*/);
    if (rawParts.length === 1) {
      if (!isPreferredOnlyExpClause(c)) clauses.push(c);
      continue;
    }
    const kept = [];
    for (let i = 0; i < rawParts.length; i++) {
      const part = rawParts[i].trim();
      if (!part) continue;
      if (isPreferredOnlyExpClause(part)) {
        if (i > 0) break;
        continue;
      }
      kept.push(part);
    }
    if (kept.length) clauses.push(kept.join(", "));
  }
  return clauses.join("; ");
}

function hasComplexExperienceOr(s) {
  const raw = String(s || "");
  // A requirement ending with a colon points at a list that is not part of the
  // captured text; one short label cannot represent it losslessly.
  if (/:\s*$/.test(raw.trim())) return true;
  const t = raw.replace(/\([^)]*\)/g, " ").replace(/,\s*or\s+(?:an?\s+)?equivalent combination of education and experience/gi, "");
  if (new RegExp(EXP_DUR + "[^.;]*\\bor\\b[^.;]*?" + EXP_DUR, "i").test(t)) return true;
  // "2 years ... plus 2 years ..." = two separate duration requirements.
  if (new RegExp(EXP_DUR + "[^.;]*\\bplus\\b[^.;]*?" + EXP_DUR, "i").test(t)) return true;
  if (/\b\d+\s+or\s+\d+\s*(?:years?|yrs?|months?|mos?)\b/i.test(t)) return true;
  const reClause = /,\s*or\s+([^,.;]+)/gi;
  let m;
  while ((m = reClause.exec(t)) !== null) {
    const rhs = m[1].trim();
    if (/\b(degree|bachelor|master|bsn|msn|associate|diploma|graduate|education|equivalent)\b/i.test(rhs)) continue;
    if (/\b(experience|years?|yrs?|months?)\b/i.test(rhs)) return true;
  }
  const durs = t.match(new RegExp(EXP_DUR, "gi")) || [];
  if (durs.length >= 2 && /\b(including|of which|thereof|within which)\b/i.test(t)) return true;
  return false;
}

function analyzeExperienceDetail(value) {
  const normalized = normalizeExperienceText(value);
  if (!normalized) return { years: null, complex: false, display: "" };
  const cleaned = stripPreferredExp(normalized);
  if (!cleaned) return { years: null, complex: false, display: "" };
  if (hasComplexExperienceOr(cleaned)) return { years: null, complex: true, display: "" };
  const re = new RegExp("\\b" + EXP_NUM + "\\s*(?:(?:-|\\bto\\b)\\s*" + EXP_NUM + ")?\\s*(\\+)?\\s*(years?|yrs?|months?|mos?)\\b", "gi");
  let best = null;
  let m;
  while ((m = re.exec(cleaned)) !== null) {
    const low = expNumberToken(m[1]);
    if (!isFinite(low)) continue;
    const unit = String(m[4] || "").toLowerCase();
    const month = /^month|^mo/.test(unit);
    const years = month ? low / 12 : low;
    if (best === null || years > best.years) {
      const high = m[2] ? expNumberToken(m[2]) : null;
      best = { low: low, high: isFinite(high) ? high : null, plus: !!m[3], month: month, years: years };
    }
  }
  if (!best) return { years: null, complex: false, display: "" };
  const plural = best.month ? "months" : "years";
  const unit = best.month ? "month" : "year";
  let display;
  if (best.high !== null) display = expFmtNum(best.low) + "\u2013" + expFmtNum(best.high) + " " + plural;
  else if (best.plus) display = expFmtNum(best.low) + "+ " + plural;
  else display = expFmtNum(best.low) + " " + (best.low === 1 ? unit : plural);
  return { years: best.years, complex: false, display: display };
}

function structuredExperienceYears(job) {
  if (!job || typeof job !== "object") return null;
  const sm = job.experience_min_years;
  if (sm === null || sm === undefined) return null;
  if (typeof sm === "string" && !sm.trim()) return null;
  const n = Number(sm);
  return isFinite(n) && n >= 0 ? n : null;
}

function bucketFromYears(y) {
  if (y === null || y === undefined || !isFinite(y)) return "not_stated";
  if (y <= 1) return "le1";
  if (y <= 4) return "y2_4";
  return "y5plus";
}

function experienceBucket(job) {
  if (!job || typeof job !== "object") return "not_stated";
  const st = safeText(job.experience_parse_status).toLowerCase();
  if (st === "see_requirements" || st === "complex" || st === "ambiguous" || st === "conflict" || st === "needs_review" || st === "unclear") return "see_requirements";
  const sy = structuredExperienceYears(job);
  if (sy !== null) return bucketFromYears(sy);
  if (st === "not_stated" || st === "none") return "not_stated";
  const raw = safeText(job.required_experience);
  if (isUnknownValue(raw)) return "not_stated";
  const detail = analyzeExperienceDetail(raw);
  if (detail.complex) return "see_requirements";
  return bucketFromYears(detail.years);
}

function experienceCardSummary(job) {
  if (!job || typeof job !== "object") return "Not stated";
  const bucket = experienceBucket(job);
  if (bucket === "see_requirements") return "See employer requirements";
  if (bucket === "not_stated") return "Not stated";
  const sy = structuredExperienceYears(job);
  const raw = safeText(job.required_experience);
  if (raw && !isUnknownValue(raw)) {
    const detail = analyzeExperienceDetail(raw);
    if (!detail.complex && detail.display && bucketFromYears(detail.years) === bucket && (sy === null || detail.years === sy)) {
      return detail.display;
    }
  }
  if (sy !== null) return expFmtNum(sy) + "+ years";
  return "See employer requirements";
}

function latestVerified(jobs) {
  let latest = 0;
  for (const j of jobs) {
    const t = parseTs(j.last_verified_at);
    if (!isNaN(t) && t > latest) latest = t;
  }
  return latest ? formatUtcStamp(new Date(latest).toISOString()) : "";
}

function residenceCardHtml(job) {
  const text = residenceSummary(job);
  const rule = residenceKey(job);
  const scope = residenceStructured(job).scope;
  const resZones = rule === "restricted_time_zones" ? timezoneInfo(job).residenceText : "";
  const tzSub = resZones
    ? '<span class="rn-key-sub">Time zones named: ' + escapeHtml(resZones) + "</span>"
    : "";
  if (rule === "required_in_state" || rule === "restricted_states" || scope === "nlc_states") {
    return '<strong class="rn-res-strong">' + escapeHtml(text) + "</strong>" + tzSub;
  }
  return escapeHtml(text) + tzSub;
}

export function jobCardHtml(job) {
  const ruleKey = compactRuleKey(job);
  const ruleLabel = compactRuleLabel(job);
  const rawSpecified = safeText(job.specified_licenses);
  const specified = isUnknownValue(rawSpecified) ? "" : rawSpecified;
  const preferred = job.compact_preferred
    ? ' <span class="rn-key-sub rn-preferred-note">Compact preferred (not required)</span>'
    : "";
  const verified = formatUtcStamp(job.last_verified_at);
  const sched = scheduleSummary(job);
  const title = escapeHtml(job.title);
  const employer = escapeHtml(job.employer_name);
  const jobId = escapeHtml(job.source_job_id);
  const canonical = escapeHtml(job.canonical_url);
  const apply = escapeHtml(job.apply_url);
  const detailPath = jobDetailPath(job);
  const titleHtml = detailPath
    ? '<a href="' + escapeHtml(detailPath) + '">' + title + "</a>"
    : title;
  return [
    '<article class="rn-job" data-ssr="1" data-job-id="' + escapeHtml(job.source_job_id) +
      '" data-role-family="' + escapeHtml(job.role_family || "") +
      '" data-compact-rule="' + escapeHtml(ruleKey) +
      '" data-compact-preferred="' + (job.compact_preferred ? "true" : "false") + '">',
    '  <div class="rn-job-head">',
    '    <div class="rn-job-heading">',
    '      <h3 class="rn-job-title">' + titleHtml + "</h3>",
    '      <p class="rn-job-employer">' + employer +
      ' <span class="rn-job-id">Job ID ' + jobId + "</span></p>",
    "    </div>",
    '    <p class="rn-job-tags"><span class="job-tag">Verified ' + escapeHtml(verified) + "</span>" +
      (job.compact_preferred ? '<span class="job-flag">Compact preferred</span>' : "") + "</p>",
    "  </div>",
    '  <dl class="rn-job-key">',
    '    <div class="rn-key"><dt>License</dt><dd><strong>' + escapeHtml(ruleLabel) + "</strong>" +
      preferred +
      (specified ? '<span class="rn-key-sub">' + escapeHtml(specified) + "</span>" : "") + "</dd></div>",
    '    <div class="rn-key"><dt>Residency</dt><dd>' + residenceCardHtml(job) + "</dd></div>",
    '    <div class="rn-key"><dt>Schedule</dt><dd>' + escapeHtml(sched.tz) + " &middot; " +
      escapeHtml(sched.weekend) + "</dd></div>",
    '    <div class="rn-key"><dt>Experience</dt><dd>' + escapeHtml(experienceCardSummary(job)) + "</dd></div>",
    "  </dl>",
    '  <div class="rn-job-foot">',
    '    <p class="rn-job-posted">Verified against the employer&rsquo;s official posting ' +
      escapeHtml(verified) + ".</p>",
    '    <div class="rn-job-foot-actions">',
    (detailPath
      ? '      <a class="rn-job-link rn-job-detail-link" href="' + escapeHtml(detailPath) + '">View job details</a>'
      : ""),
    '      <a class="rn-job-link" href="' + canonical + '" target="_blank" rel="noopener noreferrer nofollow">Official posting</a>',
    '      <a class="rn-job-link rn-job-apply" href="' + apply + '" target="_blank" rel="noopener noreferrer nofollow">Apply on employer site</a>',
    "    </div>",
    "  </div>",
    "</article>",
  ].filter(function (line) { return line !== ""; }).join("\n");
}

export function buildSsrSummary(jobs) {
  const n = jobs.length;
  const employers = new Set();
  for (const j of jobs) employers.add(String(j.employer_id || j.employer_name || ""));
  const m = employers.size;
  const latest = latestVerified(jobs);
  return n + " verified opening" + (n === 1 ? "" : "s") + " from " + m + " employer" + (m === 1 ? "" : "s") +
    (latest ? " \u00b7 Most recently verified " + latest : "");
}

export function buildSsrCount(shown, total) {
  return "Showing " + shown + " of " + total + " verified opening" + (total === 1 ? "" : "s");
}

function safeJson(obj) {
  return JSON.stringify(obj)
    .replace(/</g, "\\u003c")
    .replace(/>/g, "\\u003e")
    .replace(/&/g, "\\u0026")
    .replace(/\u2028/g, "\\u2028")
    .replace(/\u2029/g, "\\u2029");
}

// ---------------------------------------------------------------------------
// Lightweight ItemList JSON-LD for hydrated list pages (no JobPosting here:
// JobPosting is emitted ONLY on the single-job detail page, fail-closed).
// ---------------------------------------------------------------------------
export function buildItemListJsonLd(jobs) {
  const list = Array.isArray(jobs) ? jobs : [];
  const items = [];
  for (const job of list) {
    const slug = jobSlug(job);
    if (!slug) continue;
    items.push({
      "@type": "ListItem",
      "position": items.length + 1,
      "url": SITE_ORIGIN + JOB_DETAIL_PREFIX + slug + "/",
      "name": safeText(job.title),
    });
  }
  if (!items.length) return "";
  const doc = {
    "@context": "https://schema.org",
    "@type": "ItemList",
    "numberOfItems": items.length,
    "itemListElement": items,
  };
  return '<script type="application/ld+json" data-ssr-itemlist>' + safeJson(doc) + "</script>";
}

// ---------------------------------------------------------------------------
// Fail-closed JobPosting JSON-LD (single-job detail page only)
// ---------------------------------------------------------------------------
function validDateOnly(value) {
  if (typeof value !== "string") return "";
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim());
  if (!m) return "";
  const y = Number(m[1]), mo = Number(m[2]), d = Number(m[3]);
  const dt = new Date(Date.UTC(y, mo - 1, d));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== d) return "";
  return m[1] + "-" + m[2] + "-" + m[3];
}

export function postedDate(job) {
  if (!job || typeof job !== "object") return "";
  const raw = job.posted_at;
  if (typeof raw !== "string") return "";
  const trimmed = raw.trim();
  if (!trimmed) return "";
  // Bare YYYY-MM-DD must be a real calendar date: "2026-02-30" must never
  // roll into March in V8, and missing/invalid/unknown dates stay "".
  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return validDateOnly(trimmed);
  // ISO-8601 timestamp with time component -> UTC calendar date. Validate the
  // calendar date part before Date.parse can roll an invalid day forward.
  const datePart = trimmed.slice(0, 10);
  if (/^\d{4}-\d{2}-\d{2}/.test(trimmed) && !validDateOnly(datePart)) return "";
  const postedTs = parseTs(trimmed);
  if (isNaN(postedTs)) return "";
  return validDateOnly(new Date(postedTs).toISOString().slice(0, 10));
}

/* JobPosting.validThrough is the employer's own deadline only. The internal
 * 48h verification TTL (valid_until) is NOT an employer deadline and must
 * never leak into structured data. When expires_at is missing/invalid the
 * caller omits the validThrough property (keeps the JobPosting intact). */
function validThroughUtc(job) {
  if (!job || typeof job !== "object") return "";
  const ts = parseDeadlineDate(job.expires_at);
  if (isNaN(ts)) return "";
  return isoSeconds(ts);
}

function jobDescription(job) {
  const role = ROLE_FAMILY_LABELS[job.role_family] || safeText(job.role_family) || "Remote RN";
  const parts = [];
  parts.push("Fully remote " + role + " RN position with " + safeText(job.employer_name) +
    " (Job ID " + safeText(job.source_job_id) + ").");
  parts.push("License: " + compactRuleLabel(job) +
    (safeText(job.specified_licenses) ? " (" + safeText(job.specified_licenses) + ")" : "") + ".");
  parts.push("Residence: " + residenceSummary(job) + ".");
  const sched = scheduleSummary(job);
  parts.push("Schedule and time zone: " + sched.tz + "; " + sched.weekend + ".");
  parts.push("Experience: " + experienceSummary(job) + ".");
  const verified = formatUtcStamp(job.last_verified_at);
  if (verified) parts.push("Verified against the employer's official posting on " + verified + ".");
  return parts.join(" ");
}

/* Fail-closed applicantLocationRequirements:
 *   - not_stated / ambiguous / unknown / restricted_time_zones / any
 *     residence scope that cannot be proven -> null (page stays 200 but
 *     emits ZERO JobPosting)
 *   - parsed + explicit allowed_residence_state_codes (minus excluded)
 *     -> list of State
 *   - ONLY parsed + explicit nationwide scope ("us_nationwide"/"all_us")
 *     with zero excluded states -> { "@type": "Country", "name": "USA" }
 *   - never guess "USA" from missing or unclear residence wording
 */
export function applicantLocationRequirement(job) {
  if (!job || typeof job !== "object") return null;
  const status = safeText(job.residence_parse_status);
  const scope = safeText(job.residence_scope) || "not_stated";
  const rule = safeText(job.residence_rule) || "not_stated";
  if (status !== "parsed") return null;
  if (rule === "restricted_time_zones") return null;
  if (scope === "not_stated" || scope === "unknown") return null;
  const excluded = new Set();
  if (job.excluded_residence_state_codes !== undefined && job.excluded_residence_state_codes !== null) {
    if (!Array.isArray(job.excluded_residence_state_codes)) return null;
    for (const e of job.excluded_residence_state_codes) {
      if (typeof e !== "string" || !STATE_NAMES[e]) return null;
      excluded.add(e);
    }
  }
  let allowed = [];
  if (job.allowed_residence_state_codes !== undefined && job.allowed_residence_state_codes !== null) {
    if (!Array.isArray(job.allowed_residence_state_codes)) return null;
    allowed = job.allowed_residence_state_codes;
  }
  const codes = [];
  for (const c of allowed) {
    // Fail closed when any entry cannot be mapped to a known state.
    if (typeof c !== "string" || !STATE_NAMES[c]) return null;
    if (!excluded.has(c) && codes.indexOf(c) === -1) codes.push(c);
  }
  if (codes.length) {
    return codes.map(function (c) { return { "@type": "State", "name": STATE_NAMES[c] }; });
  }
  if ((scope === "us_nationwide" || scope === "all_us") && excluded.size === 0) {
    return { "@type": "Country", "name": "USA" };
  }
  return null;
}

export function buildJobPostingJsonLd(job, pageUrl) {
  if (!job || typeof job !== "object") return "";
  if (!isNonEmptyString(job.title) || !isNonEmptyString(job.employer_name) ||
      !isNonEmptyString(job.source_job_id)) return "";
  if (!isHttpsUrl(pageUrl)) return "";
  const requirements = applicantLocationRequirement(job);
  if (requirements === null) return "";
  const datePosted = postedDate(job);
  const validThrough = validThroughUtc(job);
  if (!datePosted) return "";
  const node = {
    "@context": "https://schema.org",
    "@type": "JobPosting",
    "title": job.title,
    "description": jobDescription(job),
    "datePosted": datePosted,
  };
  // validThrough is emitted ONLY when the employer's deadline is known.
  // Never fall back to the internal verification TTL.
  if (validThrough) node["validThrough"] = validThrough;
  node["hiringOrganization"] = { "@type": "Organization", "name": job.employer_name };
  node["jobLocationType"] = "TELECOMMUTE";
  node["applicantLocationRequirements"] = requirements;
  node["identifier"] = { "@type": "PropertyValue", "name": job.employer_name, "value": job.source_job_id };
  node["directApply"] = false;
  node["url"] = pageUrl;
  return '<script type="application/ld+json" data-ssr-jobposting>' + safeJson(node) + "</script>";
}

// ---------------------------------------------------------------------------
// Edge SSR helpers (fail-closed)
// ---------------------------------------------------------------------------
function replaceSlot(html, startMarker, endMarker, replacement) {
  const start = html.indexOf(startMarker);
  if (start === -1) return html;
  const end = html.indexOf(endMarker, start + startMarker.length);
  if (end === -1) return html;
  return html.slice(0, start + startMarker.length) + replacement + html.slice(end);
}

function dropSlot(html, startMarker, endMarker) {
  const start = html.indexOf(startMarker);
  if (start === -1) return html;
  const end = html.indexOf(endMarker, start + startMarker.length);
  if (end === -1) return html;
  return html.slice(0, start) + html.slice(end + endMarker.length);
}

function replaceMarker(html, marker, replacement) {
  return html.indexOf(marker) === -1 ? html : html.split(marker).join(replacement);
}

function stripLiveLoadingClass(html) {
  return html.replace(/class="([^"]*)"/g, function (m, cls) {
    const kept = cls.split(/\s+/).filter(function (c) { return c && c !== "is-live-loading"; }).join(" ");
    return 'class="' + kept + '"';
  });
}

const SSR_SECURITY_HEADERS = {
  "Content-Type": "text/html; charset=utf-8",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "X-Frame-Options": "SAMEORIGIN",
  "Strict-Transport-Security": STRICT_TRANSPORT_SECURITY,
  "Permissions-Policy": PERMISSIONS_POLICY,
  "Content-Security-Policy": CONTENT_SECURITY_POLICY,
};

function cleanRoutePath(requested, fallback) {
  const raw = typeof requested === "string" ? requested : "";
  if (raw === HUB_ROUTE || Object.values(ROLE_FAMILY_ROUTES).indexOf(raw) !== -1) return raw;
  return fallback;
}

function minimalShell() {
  return "<!DOCTYPE html><html lang=\"en-US\"><head><title>Remote RN Jobs</title></head><body>" +
    "<main id=\"main-content\"><header class=\"jobs-intro\"><h1>Remote RN Job Requirements</h1></header>" +
    "<section class=\"jobs-browser is-live-loading\" data-jobs-browser data-jobs-mode=\"live\" data-jobs-api=\"/api/jobs/remote-rn\">" +
    "<p class=\"jobs-summary\" data-jobs-summary><!-- SSR_SUMMARY_START --><!-- SSR_SUMMARY_END --></p>" +
    "<p class=\"jobs-count\" data-jobs-count><!-- SSR_COUNT_START --><!-- SSR_COUNT_END --></p>" +
    "<div class=\"jobs-list rn-job-list\" data-jobs-list><!-- SSR_LIST_START --><!-- SSR_LIST_END --></div>" +
    "</section><!-- SSR_JSONLD_SLOT --></main></body></html>";
}

function minimalJobShell() {
  return "<!DOCTYPE html><html lang=\"en-US\"><head><title>Remote RN job</title>" +
    "<meta name=\"description\" content=\"Remote RN job requirements.\">" +
    "<link rel=\"canonical\" href=\"" + SITE_ORIGIN + HUB_ROUTE + "\">" +
    "<meta name=\"robots\" content=\"noindex, follow\">" +
    "<script type=\"application/ld+json\">{\"@context\":\"https://schema.org\",\"@graph\":[]}</script>" +
    "</head><body class=\"page-jobs\"><main id=\"main-content\">" +
    "<!-- SSR_JOB_BODY_START --><!-- SSR_JOB_BODY_END --><!-- SSR_JSONLD_SLOT -->" +
    "</main></body></html>";
}

/* Fetch the prebuilt static shell from ASSETS. Only 2xx responses count as a
 * real shell; anything else falls back to the minimal shell and marks ok=false
 * so callers force Cache-Control: no-store. */
async function fetchShell(context, shellPath, fallbackHtml) {
  const fallback = typeof fallbackHtml === "function" ? fallbackHtml() : (fallbackHtml || minimalShell());
  const env = context && context.env ? context.env : {};
  const assets = env.ASSETS;
  let origin = SITE_ORIGIN;
  try {
    if (context && context.request && context.request.url) {
      const u = new URL(context.request.url);
      if (u.protocol === "https:" || u.protocol === "http:") origin = u.origin;
    }
  } catch (e) { /* default origin */ }
  const staticUrl = origin + shellPath;
  if (!assets || typeof assets.fetch !== "function") return { html: fallback, ok: false };
  try {
    let res;
    try {
      res = await assets.fetch(new Request(staticUrl, { method: "GET" }));
    } catch (e) {
      res = await assets.fetch(staticUrl);
    }
    if (!res || typeof res.status !== "number" || res.status < 200 || res.status >= 300) {
      return { html: fallback, ok: false };
    }
    const text = await res.text();
    if (typeof text !== "string" || !text) return { html: fallback, ok: false };
    return { html: text, ok: true };
  } catch (e) {
    return { html: fallback, ok: false };
  }
}

function htmlResponse(body, headers, method, status) {
  return new Response(method === "HEAD" ? null : body, { status: status || 200, headers: headers });
}

function methodNotAllowedResponse() {
  return new Response(JSON.stringify({ status: "method_not_allowed" }), {
    status: 405,
    headers: Object.assign({
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
    }, {
      Allow: "GET, HEAD",
      "X-Content-Type-Options": "nosniff",
      "Strict-Transport-Security": STRICT_TRANSPORT_SECURITY,
      "Permissions-Policy": PERMISSIONS_POLICY,
      "Content-Security-Policy": CONTENT_SECURITY_POLICY,
      "Referrer-Policy": "strict-origin-when-cross-origin",
      "X-Frame-Options": "SAMEORIGIN",
    }),
  });
}

/* Shared KV snapshot loader used by SSR pages / job detail / sitemap. */
async function loadSnapshotResult(context) {
  try {
    const env = context && context.env ? context.env : {};
    const kv = env.JOBS_SNAPSHOT;
    if (!kv || typeof kv.get !== "function") return { kvFailure: true, result: null };
    const raw = await kv.get(SNAPSHOT_KEY);
    if (raw === null || raw === undefined || raw === "") return { kvFailure: true, result: null };
    let snapshot;
    try {
      snapshot = JSON.parse(typeof raw === "string" ? raw : String(raw));
    } catch (e) {
      return { kvFailure: true, result: null };
    }
    return { kvFailure: false, result: evaluateSnapshot(snapshot, Date.now()) };
  } catch (e) {
    return { kvFailure: true, result: null };
  }
}

/* opts: { roleFamily: null | role_family, routePath?: string } */
export async function handleSsrPageRequest(context, opts) {
  const options = opts && typeof opts === "object" ? opts : {};
  const roleFamily = options.roleFamily === undefined ? null : options.roleFamily;
  const fallbackRoute = routeForRole(roleFamily);
  const routePath = cleanRoutePath(options.routePath, fallbackRoute);
  const request = context && context.request ? context.request : null;
  const method = String((options.method || (request && request.method) || "GET")).toUpperCase();
  if (method !== "GET" && method !== "HEAD") return methodNotAllowedResponse();

  const shell = await fetchShell(context, routePath, minimalShell);
  const loaded = await loadSnapshotResult(context);
  let jobs = [];
  if (!loaded.kvFailure && loaded.result && loaded.result.httpStatus === 200 &&
      loaded.result.payload && Array.isArray(loaded.result.payload.jobs) &&
      loaded.result.payload.jobs.length) {
    jobs = filterJobsByRole(loaded.result.payload.jobs, roleFamily);
  }

  if (jobs.length) {
    const cards = jobs.map(jobCardHtml).join("\n");
    const summary = escapeHtml(buildSsrSummary(jobs));
    const count = escapeHtml(buildSsrCount(jobs.length, jobs.length));
    const itemList = buildItemListJsonLd(jobs);
    let html = shell.html;
    html = replaceSlot(html, "<!-- SSR_SUMMARY_START -->", "<!-- SSR_SUMMARY_END -->", summary);
    html = replaceSlot(html, "<!-- SSR_COUNT_START -->", "<!-- SSR_COUNT_END -->", count);
    html = replaceSlot(html, "<!-- SSR_LIST_START -->", "<!-- SSR_LIST_END -->", cards);
    html = replaceMarker(html, "<!-- SSR_JSONLD_SLOT -->", itemList);
    // Real SSR cards are present: drop the no-JavaScript notice block.
    html = dropSlot(html, "<!-- SSR_NOSCRIPT_START -->", "<!-- SSR_NOSCRIPT_END -->");
    html = stripLiveLoadingClass(html);
    const headers = Object.assign({
      "Cache-Control": shell.ok ? loaded.result.cacheControl : "no-store",
      "X-CompactIndex-SSR": "live",
    }, SSR_SECURITY_HEADERS);
    return htmlResponse(html, headers, method);
  }

  // Fail-closed: clean static shell, zero cards, zero JobPosting, no-store.
  let html = shell.html;
  html = replaceSlot(html, "<!-- SSR_SUMMARY_START -->", "<!-- SSR_SUMMARY_END -->", "");
  html = replaceSlot(html, "<!-- SSR_COUNT_START -->", "<!-- SSR_COUNT_END -->", "");
  html = replaceSlot(html, "<!-- SSR_LIST_START -->", "<!-- SSR_LIST_END -->", "");
  html = replaceMarker(html, "<!-- SSR_JSONLD_SLOT -->", "");
  const headers = Object.assign({
    "Cache-Control": "no-store",
    "X-CompactIndex-SSR": "fail-closed",
  }, SSR_SECURITY_HEADERS);
  return htmlResponse(html, headers, method);
}

// ---------------------------------------------------------------------------
// Single-job detail page SSR (Plan B)
// ---------------------------------------------------------------------------
function jobRoleLabel(job) {
  return ROLE_FAMILY_LABELS[job.role_family] || "Remote RN";
}

function jobRolePath(job) {
  return isKnownRoleFamily(job.role_family) ? ROLE_FAMILY_ROUTES[job.role_family] : HUB_ROUTE;
}

function breadcrumbNavHtml(crumbs) {
  let html = '<nav class="breadcrumbs" aria-label="Breadcrumb">';
  crumbs.forEach(function (c, idx) {
    if (idx) html += '<span class="sep" aria-hidden="true">/</span>';
    if (c.href) html += '<a href="' + escapeHtml(c.href) + '">' + escapeHtml(c.label) + "</a>";
    else html += '<span aria-current="page">' + escapeHtml(c.label) + "</span>";
  });
  return html + "</nav>";
}

function jobDetailBodyHtml(job, pageUrl) {
  const roleLabel = jobRoleLabel(job);
  const rolePath = jobRolePath(job);
  const verified = formatUtcStamp(job.last_verified_at);
  const crumb = breadcrumbNavHtml([
    { label: "Home", href: "/" },
    { label: "Remote RN Jobs", href: HUB_ROUTE },
    { label: roleLabel, href: rolePath },
    { label: safeText(job.title), href: null },
  ]);
  const ruleLabel = compactRuleLabel(job);
  const specified = safeText(job.specified_licenses);
  const licenseNote = compactRuleKey(job) === "unclear" || compactRuleKey(job) === "conflict"
    ? '<p class="rn-detail-note">The posting does not clearly state whether an active multistate license is required. Confirm the license requirement with the employer before applying.</p>'
    : "";
  const preferred = job.compact_preferred
    ? '<p class="rn-detail-note">A compact license is listed as preferred, not required.</p>'
    : "";
  const evidence = safeText(job.license_evidence_short);
  const sched = scheduleSummary(job);
  const requiredExp = experienceSummary(job);
  const preferredExp = safeText(job.preferred_experience);
  const salary = isUnknownValue(job.salary_text) ? "Not publicly stated by the employer." : safeText(job.salary_text);
  const postedDay = postedDate(job);
  const posted = postedDay || "Not stated";
  const travel = isUnknownValue(job.travel) ? "Not stated" : safeText(job.travel);
  const locationLabel = isUnknownValue(job.location_label) ? "Not stated" : safeText(job.location_label);
  const canonical = escapeHtml(job.canonical_url);
  const apply = escapeHtml(job.apply_url);
  const resumeSummary = buildSsrSummary([job]);
  return [
    '<div class="wrap jobs-wrap">',
    "  " + crumb,
    '  <header class="jobs-intro">',
    '    <h1>' + escapeHtml(job.title) + "</h1>",
    '    <p class="jobs-lede">' + escapeHtml(job.employer_name) + " &middot; Job ID " + escapeHtml(job.source_job_id) + "</p>",
    '    <p class="jobs-summary">' + escapeHtml(resumeSummary) + "</p>",
    "  </header>",
    '  <article class="job-detail" data-job-detail data-job-id="' + escapeHtml(job.source_job_id) + '">',
    '    <section class="rn-detail-block"><h2>License requirement</h2>',
    "      <p><strong>" + escapeHtml(ruleLabel) + "</strong>" +
      (specified ? " &middot; " + escapeHtml(specified) : "") + "</p>",
    "      " + preferred,
    "      " + licenseNote,
    (evidence ? '      <blockquote class="job-quote">' + escapeHtml(evidence) + "</blockquote>" : ""),
    "    </section>",
    '    <section class="rn-detail-block"><h2>Residency</h2>',
    "      <p>" + residenceCardHtml(job) + "</p>",
    "      <p class=\"rn-detail-note\">Remote does not mean the employer accepts applicants from every state. Confirm the restriction with the employer.</p>",
    "    </section>",
    '    <section class="rn-detail-block"><h2>Schedule and time zone</h2>',
    "      <p>" + escapeHtml(sched.tz) + " &middot; " + escapeHtml(sched.weekend) + "</p>",
    (safeText(job.shift_text) && !isUnknownValue(job.shift_text)
      ? "      <p>Shift or hours: " + escapeHtml(safeText(job.shift_text)) + "</p>" : ""),
    "      <p>Travel: " + escapeHtml(travel) + "</p>",
    "    </section>",
    '    <section class="rn-detail-block"><h2>Experience</h2>',
    "      <p>Required: " + escapeHtml(requiredExp) + "</p>",
    (preferredExp && !isUnknownValue(preferredExp)
      ? "      <p>Preferred: " + escapeHtml(preferredExp) + "</p>" : ""),
    (safeText(job.specialty) && !isUnknownValue(job.specialty)
      ? "      <p>Specialty: " + escapeHtml(safeText(job.specialty)) + "</p>" : ""),
    "    </section>",
    '    <section class="rn-detail-block"><h2>Pay</h2>',
    "      <p>" + escapeHtml(salary) + "</p>",
    "    </section>",
    '    <section class="rn-detail-block"><h2>Source and verification</h2>',
    "      <p>Employer: " + escapeHtml(job.employer_name) + " &middot; Job ID " + escapeHtml(job.source_job_id) + "</p>",
    "      <p>Location wording: " + escapeHtml(locationLabel) + "</p>",
    "      <p>Posted: " + escapeHtml(posted) + " &middot; Verified " + escapeHtml(verified) + "</p>",
    '      <p class="rn-actions">',
    '        <a class="btn btn-teal" href="' + canonical + '" target="_blank" rel="noopener noreferrer nofollow">Official posting</a>',
    '        <a class="btn btn-outline" href="' + apply + '" target="_blank" rel="noopener noreferrer nofollow">Apply on employer site</a>',
    "      </p>",
    '      <p class="rn-detail-note">Compact Index does not apply on your behalf, collect r&eacute;sum&eacute;s or license numbers, or require an account. Confirm requirements with the employer and the relevant state board.</p>',
    "    </section>",
    '    <nav class="job-detail-links" aria-label="Related pages">',
    '      <a href="' + HUB_ROUTE + '">All remote RN jobs</a> &middot; ',
    '      <a href="/tools/checker/?compact=nlc">Open the license checker</a> &middot; ',
    '      <a href="/method/#jobs-data">How listings are checked</a>',
    "    </nav>",
    "  </article>",
    "</div>",
  ].filter(function (l) { return l !== ""; }).join("\n");
}

function jobErrorBodyHtml(opts) {
  const heading = opts.heading || "This job posting is no longer available";
  const message = opts.message || "The role may have been filled, closed or withdrawn. Browse current remote RN openings or check compact licensing rules instead.";
  const crumb = breadcrumbNavHtml([
    { label: "Home", href: "/" },
    { label: "Remote RN Jobs", href: HUB_ROUTE },
    { label: heading, href: null },
  ]);
  return [
    '<div class="wrap jobs-wrap">',
    "  " + crumb,
    '  <header class="jobs-intro">',
    "    <h1>" + escapeHtml(heading) + "</h1>",
    '    <p class="jobs-lede">' + escapeHtml(message) + "</p>",
    "  </header>",
    '  <p class="jobs-state-actions">',
    '    <a class="btn btn-teal" href="/jobs/remote-rn/">Browse remote RN jobs</a>',
    '    <a class="btn btn-outline" href="/tools/checker/?compact=nlc">Open the license checker</a>',
    "  </p>",
    "</div>",
  ].join("\n");
}

function buildJobHeadGraph(title, description, pageUrl, crumbs) {
  const graph = [
    {
      "@type": "WebPage",
      "@id": pageUrl + "#webpage",
      "url": pageUrl,
      "name": title,
      "description": description,
      "isPartOf": { "@id": SITE_ORIGIN + "/#website" },
    },
  ];
  if (Array.isArray(crumbs) && crumbs.length) {
    graph.push({
      "@type": "BreadcrumbList",
      "@id": pageUrl + "#breadcrumb",
      "itemListElement": crumbs.map(function (c, i) {
        return {
          "@type": "ListItem",
          "position": i + 1,
          "name": c.name,
          "item": c.url,
        };
      }),
    });
  }
  return { "@context": "https://schema.org", "@graph": graph };
}

function renderJobShellHtml(shellHtml, opts) {
  let html = shellHtml;
  html = html.replace(/<title>[\s\S]*?<\/title>/, function () {
    return "<title>" + escapeHtml(opts.title) + "</title>";
  });
  html = html.replace(/<meta name="description" content="[^"]*">/, function () {
    return '<meta name="description" content="' + escapeHtml(opts.description) + '">';
  });
  html = html.replace(/<link rel="canonical" href="[^"]*">/, function () {
    return '<link rel="canonical" href="' + escapeHtml(opts.canonical) + '">';
  });
  html = html.replace(/<meta property="og:title" content="[^"]*">/, function () {
    return '<meta property="og:title" content="' + escapeHtml(opts.title) + '">';
  });
  html = html.replace(/<meta property="og:description" content="[^"]*">/, function () {
    return '<meta property="og:description" content="' + escapeHtml(opts.description) + '">';
  });
  html = html.replace(/<meta property="og:url" content="[^"]*">/, function () {
    return '<meta property="og:url" content="' + escapeHtml(opts.canonical) + '">';
  });
  html = html.replace(/<meta name="twitter:title" content="[^"]*">/, function () {
    return '<meta name="twitter:title" content="' + escapeHtml(opts.title) + '">';
  });
  html = html.replace(/<meta name="twitter:description" content="[^"]*">/, function () {
    return '<meta name="twitter:description" content="' + escapeHtml(opts.description) + '">';
  });
  const robotsMeta = '<meta name="robots" content="noindex, follow">';
  html = html.replace(/\s*<meta name="robots" content="[^"]*">/, "");
  if (opts.indexable) {
    // indexable detail pages carry no meta robots noindex
  } else {
    html = html.replace(/<link rel="canonical" href="[^"]*">/, function (m) {
      return m + "\n  " + robotsMeta;
    });
  }
  html = html.replace(/<script type="application\/ld\+json">[\s\S]*?<\/script>/, function () {
    return '<script type="application/ld+json">' + safeJson(opts.headGraph || {}) + "</script>";
  });
  html = replaceSlot(html, "<!-- SSR_JOB_BODY_START -->", "<!-- SSR_JOB_BODY_END -->", opts.bodyHtml || "");
  html = replaceMarker(html, "<!-- SSR_JSONLD_SLOT -->", opts.jsonLdScript || "");
  return html;
}

function jobErrorResponse(shell, opts, method) {
  const canonical = SITE_ORIGIN + HUB_ROUTE;
  const status = opts.status || 410;
  const unavailable = status === 503;
  const html = renderJobShellHtml(shell.html, {
    title: opts.title + " | Compact Index",
    description: opts.description || "This remote RN job posting is no longer available.",
    canonical: canonical,
    // 503 is a temporary outage: it must stay indexable (no noindex meta or
    // header) so crawlers retry after Retry-After. Only 410/404 are noindex.
    indexable: unavailable,
    headGraph: buildJobHeadGraph(opts.title, opts.description || "This remote RN job posting is no longer available.", canonical, []),
    bodyHtml: jobErrorBodyHtml(opts),
    jsonLdScript: "",
  });
  const headers = Object.assign({
    "Cache-Control": "no-store",
    "X-CompactIndex-SSR": opts.ssrTag || "gone",
  }, SSR_SECURITY_HEADERS);
  if (unavailable) headers["Retry-After"] = "300";
  else headers["X-Robots-Tag"] = "noindex, follow";
  return htmlResponse(html, headers, method, status);
}

function filteredEntryMatchesSlug(entry, slug) {
  if (!entry || !slug) return false;
  if (typeof entry.job_slug === "string" && entry.job_slug) return entry.job_slug === slug;
  const key = typeof entry.job_key === "string" ? entry.job_key : "";
  const idx = key.indexOf(":");
  if (idx === -1) return false;
  return jobSlug({ employer_id: key.slice(0, idx), source_job_id: key.slice(idx + 1) }) === slug;
}

/* Single-job detail handler used by functions/jobs/remote-rn/job/[[slug]].js */
export async function handleJobPageRequest(context, opts) {
  const options = opts && typeof opts === "object" ? opts : {};
  const request = context && context.request ? context.request : null;
  const method = String((options.method || (request && request.method) || "GET")).toUpperCase();
  if (method !== "GET" && method !== "HEAD") return methodNotAllowedResponse();
  let url;
  try {
    url = new URL(request && request.url ? request.url : SITE_ORIGIN + JOB_DETAIL_PREFIX);
  } catch (e) {
    return new Response("Not found", {
      status: 404,
      headers: Object.assign({ "Cache-Control": "no-store" }, {
        "Content-Type": "text/plain; charset=utf-8",
        "X-Content-Type-Options": "nosniff",
        "Strict-Transport-Security": STRICT_TRANSPORT_SECURITY,
        "Permissions-Policy": PERMISSIONS_POLICY,
        "Content-Security-Policy": CONTENT_SECURITY_POLICY,
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "X-Frame-Options": "SAMEORIGIN",
      }),
    });
  }
  const pathname = url.pathname || "";
  if (!pathname.startsWith(JOB_DETAIL_PREFIX)) {
    const shell = await fetchShell(context, JOB_SHELL_PATH, minimalJobShell);
    return jobErrorResponse(shell, {
      status: 404,
      ssrTag: "not-found",
      heading: "Job not found",
      message: "That job address is not valid. Browse current remote RN openings instead.",
      title: "Job not found",
    }, method);
  }
  const rest = pathname.slice(JOB_DETAIL_PREFIX.length);
  const hadTrailingSlash = rest.endsWith("/");
  const slug = hadTrailingSlash ? rest.slice(0, -1) : rest;
  if (!slug || slug.indexOf("/") !== -1 || !isValidJobSlug(slug)) {
    const shell = await fetchShell(context, JOB_SHELL_PATH, minimalJobShell);
    return jobErrorResponse(shell, {
      status: 404,
      ssrTag: "not-found",
      heading: "Job not found",
      message: "That job address is not valid. Browse current remote RN openings instead.",
      title: "Job not found",
    }, method);
  }
  if (!hadTrailingSlash) {
    const location = JOB_DETAIL_PREFIX + slug + "/" + (url.search || "");
    return new Response(null, {
      status: 308,
      headers: {
        "Location": location,
        "Cache-Control": "no-store",
        "X-Robots-Tag": "noindex, follow",
        "X-Content-Type-Options": "nosniff",
        "Strict-Transport-Security": STRICT_TRANSPORT_SECURITY,
        "Permissions-Policy": PERMISSIONS_POLICY,
        "Content-Security-Policy": CONTENT_SECURITY_POLICY,
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "X-Frame-Options": "SAMEORIGIN",
      },
    });
  }

  const loaded = await loadSnapshotResult(context);
  const shell = await fetchShell(context, JOB_SHELL_PATH, minimalJobShell);
  if (loaded.kvFailure || !loaded.result || loaded.result.httpStatus !== 200 ||
      !loaded.result.payload || !Array.isArray(loaded.result.payload.jobs)) {
    return jobErrorResponse(shell, {
      status: 503,
      ssrTag: "unavailable",
      heading: "Job listings are temporarily unavailable",
      message: "We could not confirm this posting right now. Nothing is shown as verified until the listings feed can be confirmed.",
      title: "Job listings temporarily unavailable",
    }, method);
  }
  let job = null;
  for (const j of loaded.result.payload.jobs) {
    if (jobSlug(j) === slug) { job = j; break; }
  }
  if (!job) {
    const degradedFeed = loaded.result.payload.status === "degraded";
    const filteredList = Array.isArray(loaded.result.filtered) ? loaded.result.filtered : [];
    const expiredByTtlOnly = filteredList.some(function (f) {
      return f && f.reason === "expired_ttl" && filteredEntryMatchesSlug(f, slug);
    });
    // A degraded feed or a posting that only aged out of the 48h TTL (sync
    // lag, employer deadline not reached, not revoked) is a temporary
    // condition: 503 + Retry-After, never 410 Gone.
    if (degradedFeed || expiredByTtlOnly) {
      return jobErrorResponse(shell, {
        status: 503,
        ssrTag: "unavailable",
        heading: "Job listings are temporarily unavailable",
        message: "We could not confirm this posting right now. Nothing is shown as verified until the listings feed can be confirmed.",
        title: "Job listings temporarily unavailable",
      }, method);
    }
    return jobErrorResponse(shell, {
      status: 410,
      ssrTag: "gone",
      heading: "This job posting is no longer available",
      message: "The role may have been filled, closed or withdrawn. Browse current remote RN openings or check compact licensing rules instead.",
      title: "Job posting no longer available",
    }, method);
  }

  const pageUrl = SITE_ORIGIN + JOB_DETAIL_PREFIX + slug + "/";
  const roleLabel = jobRoleLabel(job);
  const rolePath = jobRolePath(job);
  const title = safeText(job.title) + " \u2014 " + safeText(job.employer_name) + " | Compact Index";
  const description = ("Remote RN role: " + safeText(job.title) + " at " + safeText(job.employer_name) +
    ". " + compactRuleLabel(job) + ". Residency: " + residenceSummary(job) + ".").slice(0, 300);
  const headGraph = buildJobHeadGraph(title, description, pageUrl, [
    { name: "Home", url: SITE_ORIGIN + "/" },
    { name: "Remote RN Jobs", url: SITE_ORIGIN + HUB_ROUTE },
    { name: roleLabel, url: SITE_ORIGIN + rolePath },
    { name: safeText(job.title), url: pageUrl },
  ]);
  const jsonLd = buildJobPostingJsonLd(job, pageUrl);
  const html = renderJobShellHtml(shell.html, {
    title: title,
    description: description,
    canonical: pageUrl,
    indexable: true,
    headGraph: headGraph,
    bodyHtml: jobDetailBodyHtml(job, pageUrl),
    jsonLdScript: jsonLd,
  });
  let remaining = Infinity;
  const lv = parseTs(job.last_verified_at);
  const vu = parseTs(job.valid_until);
  if (!isNaN(lv) && !isNaN(vu)) {
    const now = Date.now();
    remaining = Math.min(vu - now, lv + TTL_MS - now);
  }
  const headers = Object.assign({
    "Cache-Control": shell.ok ? cacheControlFor(remaining) : "no-store",
    "X-CompactIndex-SSR": "job",
  }, SSR_SECURITY_HEADERS);
  return htmlResponse(html, headers, method);
}

// ---------------------------------------------------------------------------
// Dynamic jobs sitemap.xml handler
// ---------------------------------------------------------------------------
export function buildJobsSitemapXml(jobs) {
  const lines = ['<?xml version="1.0" encoding="UTF-8"?>'];
  if (!jobs.length) {
    lines.push('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>');
    return lines.join("\n") + "\n";
  }
  lines.push('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">');
  const entries = [];
  const seenLoc = new Set();
  for (const job of jobs) {
    const slug = jobSlug(job);
    if (!slug) continue;
    const loc = SITE_ORIGIN + JOB_DETAIL_PREFIX + slug + "/";
    if (seenLoc.has(loc)) continue;
    seenLoc.add(loc);
    const lv = parseTs(job.last_verified_at);
    const lastmod = isNaN(lv) ? "" : new Date(lv).toISOString().slice(0, 10);
    entries.push({
      loc: loc,
      lastmod: lastmod,
    });
  }
  entries.sort(function (a, b) { return a.loc < b.loc ? -1 : (a.loc > b.loc ? 1 : 0); });
  for (const e of entries) {
    lines.push("  <url>");
    lines.push("    <loc>" + escapeXml(e.loc) + "</loc>");
    if (e.lastmod) lines.push("    <lastmod>" + escapeXml(e.lastmod) + "</lastmod>");
    lines.push("  </url>");
  }
  lines.push("</urlset>");
  return lines.join("\n") + "\n";
}

export async function handleJobSitemapRequest(context, method) {
  const request = context && context.request ? context.request : null;
  const m = String(method || (request && request.method) || "GET").toUpperCase();
  if (m !== "GET" && m !== "HEAD") return methodNotAllowedResponse();
  let jobs = [];
  let cacheControl = "no-store";
  const loaded = await loadSnapshotResult(context);
  if (!loaded.kvFailure && loaded.result && loaded.result.httpStatus === 200 &&
      loaded.result.payload && Array.isArray(loaded.result.payload.jobs) &&
      loaded.result.payload.jobs.length) {
    jobs = loaded.result.payload.jobs;
    cacheControl = loaded.result.cacheControl;
  }
  const xml = buildJobsSitemapXml(jobs);
  const headers = {
    "Content-Type": "application/xml; charset=utf-8",
    "Cache-Control": jobs.length ? cacheControl : "no-store",
    "X-Content-Type-Options": "nosniff",
    "Strict-Transport-Security": STRICT_TRANSPORT_SECURITY,
    "Permissions-Policy": PERMISSIONS_POLICY,
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Frame-Options": "SAMEORIGIN",
  };
  return new Response(m === "HEAD" ? null : xml, { status: 200, headers: headers });
}
