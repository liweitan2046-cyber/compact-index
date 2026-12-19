/* CompactIndex M5.2 same-origin public jobs API (Cloudflare Pages Function).
 *
 * Exact route only: /api/jobs/remote-rn (this file path deliberately matches
 * that single route; no _middleware and no catch-all handler are used).
 *
 * Data source: the sanitized public snapshot in the KV binding JOBS_SNAPSHOT,
 * key "remote-rn.active". The local review/publish pipeline writes that value
 * through tools/jobs/cloudflare_sync.py; the Worker runtime never reads local
 * files, the internal store, evidence files, review logs or credentials.
 *
 * Defense in depth on every request (current UTC clock, never a stored flag):
 *   - only whitelisted public fields can be returned (internal notes dropped)
 *   - revoked_job_keys are removed
 *   - now < min(valid_until, last_verified_at + 48h), no future timestamps
 *   - missing/corrupt/unavailable snapshot -> 503 unavailable, no-store, no jobs
 *   - Cache-Control bounded by the nearest remaining validity (max 30s, no-store on 503)
 *   - X-Robots-Tag: noindex, nofollow on every response
 */

const SNAPSHOT_KEY = "remote-rn.active";
const SNAPSHOT_SCHEMA = "compactindex.jobs.public_sync.v1";
const TTL_MS = 48 * 3600 * 1000;
const MAX_CLOCK_SKEW_MS = 5 * 60 * 1000;
const API_CACHE_MAX_AGE_SECONDS = 30;

// Mirrors data/jobs/config.json -> public_fields (whitelist-only projection).
const PUBLIC_FIELDS = [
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

/* Validate the raw KV snapshot shape before serving anything. */
function validateSnapshot(snapshot) {
  if (!snapshot || typeof snapshot !== "object" || Array.isArray(snapshot)) return "snapshot_not_object";
  if (snapshot.schema !== SNAPSHOT_SCHEMA) return "snapshot_schema_invalid";
  if (!ALLOWED_STATUSES[snapshot.status]) return "snapshot_status_invalid";
  if (!Array.isArray(snapshot.jobs)) return "snapshot_jobs_not_array";
  if (!Array.isArray(snapshot.revoked_job_keys || [])) return "snapshot_revoked_invalid";
  if (isNaN(parseTs(snapshot.generated_at))) return "snapshot_generated_at_invalid";
  return "";
}

/* Evaluate a sanitized snapshot at an explicit clock value.
 * Returns { httpStatus, cacheControl, payload, filtered }. */
function evaluateSnapshot(snapshot, nowMs) {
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
      // A duplicate key in one snapshot makes the whole publication ambiguous:
      // fail closed rather than show a possibly stale duplicate.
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
    // Whitelist-only projection. Internal fields (if any ever reached KV)
    // are never echoed to the client.
    const projected = {};
    for (const f of PUBLIC_FIELDS) {
      if (Object.prototype.hasOwnProperty.call(job, f)) projected[f] = job[f];
    }
    // Recompute effective expiry: min(employer deadline from valid_until, last_verified+48h).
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

async function handle(context, method) {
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
    const body = method === "HEAD" ? null : JSON.stringify(result.payload);
    return new Response(body, { status: 200, headers: headers });
  } catch (e) {
    return unavailableResponse("");
  }
}

export async function onRequestGet(context) {
  return handle(context, "GET");
}

export async function onRequestHead(context) {
  return handle(context, "HEAD");
}

export async function onRequest(context) {
  const method = (context && context.request && context.request.method
    ? context.request.method : "GET").toUpperCase();
  if (method === "GET") return handle(context, "GET");
  if (method === "HEAD") return handle(context, "HEAD");
  return new Response(JSON.stringify({
    generated_at: "", valid_until: "", status: "method_not_allowed",
    total: 0, employer_count: 0, jobs: [],
  }), {
    status: 405,
    headers: Object.assign(publicHeaders("no-store"), { Allow: "GET, HEAD" }),
  });
}
