/* CompactIndex Sprint 2B shared Cloudflare Pages Functions edge module.
 *
 * Pure ESM, zero Node-only dependencies so it can be bundled by Wrangler
 * (Workers/esbuild) and imported by Node 22+ in local tests.
 *
 * Lives outside functions/ on purpose: Wrangler exposes every .js file under
 * functions/ as a public route. Only the five explicit entry files under
 * functions/ import from here.
 *
 * Contents:
 *   - same-origin jobs API snapshot validation / projection (M5.2 contract)
 *   - role-family filtering + safe edge SSR HTML rendering
 *   - fail-closed JobPosting JSON-LD generator
 *   - handleApiRequest / handleSsrPageRequest handlers
 */

export const SNAPSHOT_KEY = "remote-rn.active";
export const SNAPSHOT_SCHEMA = "compactindex.jobs.public_sync.v1";
export const TTL_MS = 48 * 3600 * 1000;
export const MAX_CLOCK_SKEW_MS = 5 * 60 * 1000;
export const API_CACHE_MAX_AGE_SECONDS = 30;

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
  unclear: "Compact wording unclear",
  conflict: "License wording conflicts \u2014 verify with employer",
};

const WEEKEND_RULE_LABELS = {
  required: "Weekend availability required",
  explicitly_free: "No weekends required",
  unclear: "Weekends not stated",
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
// Snapshot validation / projection (identical contract to M5.2 API)
// ---------------------------------------------------------------------------
function parseTs(value) {
  if (typeof value !== "string" || !value.trim()) return NaN;
  const t = Date.parse(value);
  return isNaN(t) ? NaN : t;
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

function publicHeaders(cacheControl) {
  return {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": cacheControl,
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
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
  const revoked = new Set();
  for (const k of snapshot.revoked_job_keys || []) {
    if (typeof k === "string" && k) revoked.add(k);
  }
  const seen = new Set();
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
    if (!isNonEmptyString(job.title) || !isNonEmptyString(job.employer_name) ||
        !isNonEmptyString(job.canonical_url) || !isNonEmptyString(job.apply_url) ||
        !isNonEmptyString(job.last_verified_at) || !isNonEmptyString(job.valid_until)) {
      filtered.push({ job_key: key, reason: "missing_public_field" });
      continue;
    }
    if (!isHttpsUrl(job.canonical_url) || !isHttpsUrl(job.apply_url)) {
      filtered.push({ job_key: key, reason: "non_https_url" });
      continue;
    }
    if (job.remote_type !== "fully_remote") {
      filtered.push({ job_key: key, reason: "not_fully_remote" });
      continue;
    }
    const lv = parseTs(job.last_verified_at);
    const vu = parseTs(job.valid_until);
    if (isNaN(lv) || isNaN(vu)) {
      filtered.push({ job_key: key, reason: "invalid_timestamp" });
      continue;
    }
    if (lv > now + MAX_CLOCK_SKEW_MS) {
      filtered.push({ job_key: key, reason: "future_verification_time" });
      continue;
    }
    if (vu <= lv) {
      filtered.push({ job_key: key, reason: "valid_until_before_verified" });
      continue;
    }
    const ttlEnd = lv + TTL_MS;
    if (now >= ttlEnd) {
      filtered.push({ job_key: key, reason: "expired_ttl" });
      continue;
    }
    if (now >= vu) {
      filtered.push({ job_key: key, reason: "expired_valid_until" });
      continue;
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
    if (vu > ttlEnd) projected.valid_until = isoSeconds(ttlEnd);
    out.push(projected);
  }
  out.sort(function (a, b) {
    const pa = a.posted_at || "";
    const pb = b.posted_at || "";
    if (pa !== pb) return pa < pb ? 1 : -1;
    const ea = a.employer_name || "";
    const eb = b.employer_name || "";
    if (ea !== eb) return ea < eb ? -1 : 1;
    const sa = a.source_job_id || "";
    const sb = b.source_job_id || "";
    if (sa !== sb) return sa < sb ? 1 : -1;
    return 0;
  });
  const employers = new Set();
  let nearestRemaining = Infinity;
  for (const j of out) {
    employers.add(j.employer_id);
    const lv = parseTs(j.last_verified_at);
    const vu = parseTs(j.valid_until);
    if (!isNaN(lv) && !isNaN(vu)) {
      nearestRemaining = Math.min(nearestRemaining, Math.min(vu - now, lv + TTL_MS - now));
    }
  }
  let status;
  if (out.length) status = snapshot.status === "degraded" ? "degraded" : "ok";
  else status = snapshot.status === "degraded" ? "degraded" : "empty";
  let validUntil = "";
  for (const j of out) {
    if (!validUntil || j.valid_until < validUntil) validUntil = j.valid_until;
  }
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

function safeText(value) {
  return typeof value === "string" ? value.trim() : "";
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

function compactRuleLabel(job) {
  return COMPACT_RULE_LABELS[compactRuleKey(job)];
}

function residenceSummary(job) {
  const allowed = Array.isArray(job.allowed_residence_state_codes)
    ? job.allowed_residence_state_codes.filter(function (c) { return typeof c === "string" && STATE_NAMES[c]; })
    : [];
  const excluded = Array.isArray(job.excluded_residence_state_codes)
    ? job.excluded_residence_state_codes.filter(function (c) { return typeof c === "string" && STATE_NAMES[c]; })
    : [];
  const parts = [];
  if (allowed.length) {
    parts.push("Allowed states: " + allowed.map(function (c) { return STATE_NAMES[c]; }).join(", "));
  }
  if (excluded.length) {
    parts.push("Excluded states: " + excluded.map(function (c) { return STATE_NAMES[c]; }).join(", "));
  }
  const restrictions = safeText(job.residence_restrictions_text);
  if (restrictions) parts.push(restrictions);
  if (parts.length) return parts.join("; ");
  const rule = String(job.residence_rule || "not_stated");
  if (rule === "required_in_state") return "Must live in a listed state";
  if (rule === "restricted_states") return "Restricted to listed states";
  if (rule === "restricted_to_posting_locations") return "Restricted to posting locations";
  if (rule === "not_stated" || !rule) return "Not stated";
  const allowedText = safeText(job.allowed_residence_states);
  if (allowedText && allowedText !== "unknown") return "Residence wording: " + allowedText;
  return "Not stated";
}

function scheduleSummary(job) {
  const tz = safeText(job.work_timezone) || "Time zone not stated";
  const weekend = WEEKEND_RULE_LABELS[String(job.weekend_rule || "unclear")] || WEEKEND_RULE_LABELS.unclear;
  return { tz: tz, weekend: weekend };
}

function experienceSummary(job) {
  return safeText(job.required_experience) || "Not stated";
}

function latestVerified(jobs) {
  let latest = 0;
  for (const j of jobs) {
    const t = parseTs(j.last_verified_at);
    if (!isNaN(t) && t > latest) latest = t;
  }
  return latest ? formatUtcStamp(new Date(latest).toISOString()) : "";
}

export function jobCardHtml(job) {
  const ruleKey = compactRuleKey(job);
  const ruleLabel = compactRuleLabel(job);
  const specified = safeText(job.specified_licenses);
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
  return [
    '<article class="rn-job" data-ssr="1" data-job-id="' + escapeHtml(job.source_job_id) +
      '" data-role-family="' + escapeHtml(job.role_family || "") +
      '" data-compact-rule="' + escapeHtml(ruleKey) +
      '" data-compact-preferred="' + (job.compact_preferred ? "true" : "false") + '">',
    '  <div class="rn-job-head">',
    '    <div class="rn-job-heading">',
    '      <h3 class="rn-job-title">' + title + "</h3>",
    '      <p class="rn-job-employer">' + employer +
      ' <span class="rn-job-id">Job ID ' + jobId + "</span></p>",
    '    </div>',
    '    <p class="rn-job-tags"><span class="job-tag">Verified ' + escapeHtml(verified) + "</span>" +
      (job.compact_preferred ? '<span class="job-flag">Compact preferred</span>' : "") + "</p>",
    '  </div>',
    '  <dl class="rn-job-key">',
    '    <div class="rn-key"><dt>License</dt><dd><strong>' + escapeHtml(ruleLabel) + "</strong>" +
      preferred +
      (specified ? '<span class="rn-key-sub">' + escapeHtml(specified) + "</span>" : "") + "</dd></div>",
    '    <div class="rn-key"><dt>Residency</dt><dd>' + escapeHtml(residenceSummary(job)) + "</dd></div>",
    '    <div class="rn-key"><dt>Schedule</dt><dd>' + escapeHtml(sched.tz) + " &middot; " +
      escapeHtml(sched.weekend) + "</dd></div>",
    '    <div class="rn-key"><dt>Experience</dt><dd>' + escapeHtml(experienceSummary(job)) + "</dd></div>",
    '  </dl>',
    '  <div class="rn-job-foot">',
    '    <p class="rn-job-posted">Verified against the employer&rsquo;s official posting ' +
      escapeHtml(verified) + ".</p>",
    '    <div class="rn-job-foot-actions">',
    '      <a class="rn-job-link" href="' + canonical + '" target="_blank" rel="noopener noreferrer">Official posting</a>',
    '      <a class="rn-job-link rn-job-apply" href="' + apply + '" target="_blank" rel="noopener noreferrer">Apply on employer site</a>',
    '    </div>',
    '  </div>',
    "</article>",
  ].join("\n");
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

// ---------------------------------------------------------------------------
// Fail-closed JobPosting JSON-LD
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

function postedDate(job) {
  const direct = validDateOnly(job.posted_at);
  if (direct) return direct;
  const lv = parseTs(job.last_verified_at);
  if (!isNaN(lv)) return new Date(lv).toISOString().slice(0, 10);
  const slice = typeof job.last_verified_at === "string" ? validDateOnly(job.last_verified_at.slice(0, 10)) : "";
  return slice;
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

function applicantLocationRequirements(job) {
  const codes = Array.isArray(job.allowed_residence_state_codes)
    ? job.allowed_residence_state_codes.filter(function (c) { return typeof c === "string" && STATE_NAMES[c]; })
    : [];
  if (codes.length) {
    return codes.map(function (c) { return { "@type": "State", "name": STATE_NAMES[c] }; });
  }
  return { "@type": "Country", "name": "USA" };
}

export function buildJobPostingJsonLd(result, pageUrl, roleFamily) {
  if (!result || result.httpStatus !== 200) return "";
  const payload = result.payload;
  if (!payload || payload.status !== "ok" || !Array.isArray(payload.jobs)) return "";
  const jobs = filterJobsByRole(payload.jobs, roleFamily);
  if (!jobs.length) return "";
  const nodes = [];
  for (const job of jobs) {
    const datePosted = postedDate(job);
    if (!datePosted) return ""; // fail closed rather than emit invalid JobPosting
    if (!safeText(job.valid_until) || !isHttpsUrl(job.canonical_url)) return "";
    nodes.push({
      "@type": "JobPosting",
      "title": job.title,
      "description": jobDescription(job),
      "datePosted": datePosted,
      "validThrough": job.valid_until,
      "hiringOrganization": { "@type": "Organization", "name": job.employer_name },
      "jobLocationType": "TELECOMMUTE",
      "applicantLocationRequirements": applicantLocationRequirements(job),
      "identifier": { "@type": "PropertyValue", "name": job.employer_name, "value": job.source_job_id },
      "directApply": false,
      "url": job.canonical_url,
    });
  }
  const doc = { "@context": "https://schema.org", "@graph": nodes };
  const raw = JSON.stringify(doc)
    .replace(/</g, "\\u003c")
    .replace(/>/g, "\\u003e")
    .replace(/&/g, "\\u0026")
    .replace(/\u2028/g, "\\u2028")
    .replace(/\u2029/g, "\\u2029");
  return '<script type="application/ld+json" data-ssr-jobposting>' + raw + "</script>";
}

// ---------------------------------------------------------------------------
// Edge SSR page handler (fail-closed)
// ---------------------------------------------------------------------------
function replaceSlot(html, startMarker, endMarker, replacement) {
  const start = html.indexOf(startMarker);
  if (start === -1) return html;
  const end = html.indexOf(endMarker, start + startMarker.length);
  if (end === -1) return html;
  return html.slice(0, start + startMarker.length) + replacement + html.slice(end);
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

async function fetchShell(context, routePath) {
  const env = context && context.env ? context.env : {};
  const assets = env.ASSETS;
  let origin = "https://compactindex.com";
  try {
    if (context && context.request && context.request.url) {
      const u = new URL(context.request.url);
      if (u.protocol === "https:" || u.protocol === "http:") origin = u.origin;
    }
  } catch (e) { /* default origin */ }
  const staticUrl = origin + routePath;
  if (!assets || typeof assets.fetch !== "function") return minimalShell();
  try {
    let res;
    try {
      res = await assets.fetch(new Request(staticUrl, { method: "GET" }));
    } catch (e) {
      res = await assets.fetch(staticUrl);
    }
    if (!res || (typeof res.status === "number" && res.status >= 400)) return minimalShell();
    const text = await res.text();
    return typeof text === "string" && text ? text : minimalShell();
  } catch (e) {
    return minimalShell();
  }
}

function htmlResponse(body, headers, method) {
  return new Response(method === "HEAD" ? null : body, { status: 200, headers: headers });
}

/* opts: { roleFamily: null | role_family, routePath?: string } */
export async function handleSsrPageRequest(context, opts) {
  const options = opts && typeof opts === "object" ? opts : {};
  const roleFamily = options.roleFamily === undefined ? null : options.roleFamily;
  const fallbackRoute = routeForRole(roleFamily);
  const routePath = cleanRoutePath(options.routePath, fallbackRoute);
  const request = context && context.request ? context.request : null;
  const method = String((options.method || (request && request.method) || "GET")).toUpperCase();
  if (method !== "GET" && method !== "HEAD") {
    return new Response(JSON.stringify({ status: "method_not_allowed" }), {
      status: 405,
      headers: Object.assign({ "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" }, { Allow: "GET, HEAD" }),
    });
  }
  const shell = await fetchShell(context, routePath);
  const pageUrl = "https://compactindex.com" + routePath;

  let result = null;
  let kvFailure = false;
  try {
    const env = context && context.env ? context.env : {};
    const kv = env.JOBS_SNAPSHOT;
    if (!kv || typeof kv.get !== "function") {
      kvFailure = true;
    } else {
      const raw = await kv.get(SNAPSHOT_KEY);
      if (raw === null || raw === undefined || raw === "") {
        kvFailure = true;
      } else {
        let snapshot;
        try {
          snapshot = JSON.parse(typeof raw === "string" ? raw : String(raw));
        } catch (e) {
          kvFailure = true;
        }
        if (!kvFailure) result = evaluateSnapshot(snapshot, Date.now());
      }
    }
  } catch (e) {
    kvFailure = true;
    result = null;
  }

  let jobs = [];
  if (!kvFailure && result && result.httpStatus === 200 && result.payload &&
      result.payload.status === "ok") {
    jobs = filterJobsByRole(result.payload.jobs, roleFamily);
  }

  if (jobs.length) {
    const cards = jobs.map(jobCardHtml).join("\n");
    const summary = escapeHtml(buildSsrSummary(jobs));
    const count = escapeHtml(buildSsrCount(jobs.length, jobs.length));
    const jsonld = buildJobPostingJsonLd(result, pageUrl, roleFamily);
    let html = shell;
    html = replaceSlot(html, "<!-- SSR_SUMMARY_START -->", "<!-- SSR_SUMMARY_END -->", summary);
    html = replaceSlot(html, "<!-- SSR_COUNT_START -->", "<!-- SSR_COUNT_END -->", count);
    html = replaceSlot(html, "<!-- SSR_LIST_START -->", "<!-- SSR_LIST_END -->", cards);
    html = replaceMarker(html, "<!-- SSR_JSONLD_SLOT -->", jsonld);
    html = stripLiveLoadingClass(html);
    const headers = Object.assign({
      "Cache-Control": result.cacheControl,
      "X-CompactIndex-SSR": "live",
    }, SSR_SECURITY_HEADERS);
    return htmlResponse(html, headers, method);
  }

  // Fail-closed: clean static shell, zero cards, zero JobPosting, no-store.
  let html = shell;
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
