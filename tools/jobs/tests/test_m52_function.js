/* M5.2 Pages Function unit tests (no external deps).
 * Loads the real functions/api/jobs/remote-rn.js source (ESM exports rewritten
 * only for the test harness) and exercises read-time filtering, cache headers,
 * whitelist projection, revocation and fail-safe behaviour. */
"use strict";
const fs = require("fs");
const os = require("os");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..", "..");
const FN_PATH = path.join(ROOT, "functions", "api", "jobs", "remote-rn.js");

function loadFunction() {
  let src = fs.readFileSync(FN_PATH, "utf8");
  src = src.replace(/^export async function /gm, "async function ");
  src += "\nmodule.exports = { onRequest, onRequestGet, onRequestHead, evaluateSnapshot, PUBLIC_FIELDS, SNAPSHOT_KEY };\n";
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "m52-fn-"));
  const file = path.join(dir, "fn.cjs");
  fs.writeFileSync(file, src, "utf8");
  const mod = require(file);
  try { fs.rmSync(dir, { recursive: true, force: true }); } catch (e) { /* ignore */ }
  return mod;
}

const fn = loadFunction();
const PUBLIC = fn.PUBLIC_FIELDS;
const T0 = Date.parse("2026-12-19T00:00:00Z");
const H = 3600 * 1000;

function iso(ms) {
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
}

function job(over) {
  const lv = T0;
  const base = {
    employer_id: "centene",
    employer_name: "Centene",
    source_job_id: "1676761",
    title: "Clinical Review Nurse",
    role_family: "utilization_review",
    canonical_url: "https://jobs.centene.com/us/en/jobs/1676761/x/",
    apply_url: "https://centene.wd5.myworkdayjobs.com/Centene_External/job/x_1676761/apply",
    remote_type: "fully_remote",
    compact_rule: "accepted",
    compact_preferred: false,
    license_evidence_short: "Requires an RN Compact License or Texas RN license.",
    specified_licenses: "RN Compact License OR Texas RN license",
    residence_rule: "not_stated",
    allowed_residence_states: "unknown",
    work_timezone: "Central Time",
    shift_text: "not stated",
    weekend_rule: "unclear",
    required_experience: "2+ years",
    preferred_experience: "not stated",
    specialty: "NICU",
    travel: "not stated",
    salary_text: "USD 30/hr",
    posted_at: "2026-12-08",
    last_verified_at: iso(lv),
    valid_until: iso(lv + 48 * H),
    location_label: "Remote",
    remote_evidence_short: "Fully remote",
    rn_evidence_short: "Active RN license required",
    patient_states: "unknown",
    compact_conflict: false,
    residence_scope: "not_stated",
    allowed_residence_state_codes: [],
    excluded_residence_state_codes: [],
    residence_restrictions_text: "",
    residence_evidence: "",
    residence_parse_status: "not_stated",
  };
  return Object.assign(base, over || {});
}

function snapshot(jobs, extra) {
  return Object.assign({
    schema: "compactindex.jobs.public_sync.v1",
    version: "test-v1",
    generated_at: iso(T0),
    published_at: iso(T0),
    synced_at: iso(T0),
    status: jobs && jobs.length ? "ok" : "empty",
    revocations_version: 1,
    revoked_job_keys: [],
    jobs: jobs || [],
  }, extra || {});
}

const results = [];
function add(id, name, pass, detail) {
  results.push({ id, name, pass: !!pass, detail: detail === undefined ? "" : String(detail) });
}

function check(id, name, cond, detail) {
  add(id, name, cond, detail);
}

async function main() {
  // F01 47:59:59 visible
  {
    const r = fn.evaluateSnapshot(snapshot([job()]), T0 + 48 * H - 1000);
    check("F01", "47h59m59s_still_visible",
      r.httpStatus === 200 && r.payload.total === 1 && r.payload.jobs[0].source_job_id === "1676761",
      JSON.stringify({ status: r.httpStatus, total: r.payload.total }));
  }
  // F02 48:00:00 removed
  {
    const r = fn.evaluateSnapshot(snapshot([job()]), T0 + 48 * H);
    check("F02", "48h_exact_removed",
      r.httpStatus === 200 && r.payload.total === 0 && r.payload.status === "empty" &&
      JSON.parse(r.cacheControl.match(/max-age=(\d+)/)[1]) === 0,
      JSON.stringify({ total: r.payload.total, status: r.payload.status, cache: r.cacheControl }));
  }
  // F03 early official deadline wins
  {
    const deadline = iso(T0 + 24 * H);
    const j = job({ valid_until: deadline });
    const before = fn.evaluateSnapshot(snapshot([j]), T0 + 24 * H - 1000);
    const at = fn.evaluateSnapshot(snapshot([j]), T0 + 24 * H);
    check("F03", "early_deadline_wins",
      before.payload.total === 1 && at.payload.total === 0,
      JSON.stringify({ before: before.payload.total, at: at.payload.total }));
  }
  // F04 revoked key removed
  {
    const r = fn.evaluateSnapshot(snapshot([job()], { revoked_job_keys: ["centene:1676761"] }), T0 + 1000);
    check("F04", "revoked_key_filtered", r.payload.total === 0 && r.filtered.some((x) => x.reason === "revoked"),
      JSON.stringify(r.filtered));
  }
  // F05 future verification / invalid timestamp / non-https / duplicate
  {
    const future = job({ last_verified_at: iso(T0 + 10 * 60 * 1000), valid_until: iso(T0 + 48 * H + 10 * 60 * 1000) });
    const r1 = fn.evaluateSnapshot(snapshot([future]), T0);
    const badUrl = job({ apply_url: "http://example.com/apply" });
    const r2 = fn.evaluateSnapshot(snapshot([badUrl]), T0);
    const r3 = fn.evaluateSnapshot(snapshot([job(), job()]), T0);
    const r4 = fn.evaluateSnapshot(snapshot([job({ remote_type: "hybrid" })]), T0);
    check("F05", "future_unsafe_duplicate_filtered",
      r1.payload.total === 0 && r2.payload.total === 0 && r3.httpStatus === 503 &&
      r3.payload.status === "unavailable" && r3.cacheControl === "no-store" && r4.payload.total === 0,
      JSON.stringify({ future: r1.payload.total, url: r2.payload.total, dup: r3.httpStatus, hybrid: r4.payload.total }));
  }
  // F06 whitelist projection never leaks internal fields
  {
    const dirty = job({ review_reason: "SECRET_NOTE", notes: "SECRET_NOTE", evidence_path: "research/x", allowed_hosts: { official: ["x"] } });
    const r = fn.evaluateSnapshot(snapshot([dirty]), T0 + 1000);
    const keys = Object.keys(r.payload.jobs[0] || {});
    const extra = keys.filter((k) => PUBLIC.indexOf(k) === -1);
    const raw = JSON.stringify(r.payload);
    check("F06", "whitelist_projection_no_internal_leak",
      r.payload.total === 1 && extra.length === 0 && !raw.includes("SECRET_NOTE") &&
      !raw.includes("review_reason") && !raw.includes("evidence_path"),
      JSON.stringify({ extra }));
  }
  // F07 cache-control boundaries
  {
    const c = (ms) => fn.evaluateSnapshot(snapshot([job({ last_verified_at: iso(T0 + 48 * H - ms), valid_until: iso(T0 + 96 * H) })]), T0).cacheControl;
    // Since valid_until far, clamp to lv+48h == T0+96h-ms? Use remaining exactly ms from lv+48h
    const cFor = (ms) => {
      const lv = T0;
      const j = job({ last_verified_at: iso(lv), valid_until: iso(lv + 48 * H) });
      const now = lv + 48 * H - ms;
      return fn.evaluateSnapshot(snapshot([j]), now).cacheControl;
    };
    const r1 = cFor(1000), r10 = cFor(10000), r29 = cFor(29000), r40 = cFor(40000);
    check("F07", "cache_control_bounded_by_validity",
      /max-age=0/.test(r1) && /max-age=9/.test(r10) && /max-age=28/.test(r29) && /max-age=30/.test(r40),
      JSON.stringify({ r1, r10, r29, r40 }));
    const emptyCache = fn.evaluateSnapshot(snapshot([]), T0).cacheControl;
    check("F07b", "empty_cache_max_age_0", /max-age=0, must-revalidate/.test(emptyCache), emptyCache);
  }
  // F08 offset timestamp / UTC normalization
  {
    // 2026-12-19T08:00:00+08:00 == 2026-12-19T00:00:00Z
    const j = job({ last_verified_at: "2026-12-19T08:00:00+08:00", valid_until: "2026-12-21T08:00:00+08:00" });
    const before = fn.evaluateSnapshot(snapshot([j]), T0 + 48 * H - 1000);
    const at = fn.evaluateSnapshot(snapshot([j]), T0 + 48 * H);
    check("F08", "utc_offset_timestamp_boundaries",
      before.payload.total === 1 && at.payload.total === 0,
      JSON.stringify({ before: before.payload.total, at: at.payload.total }));
  }
  // F09 returned valid_until clamped to last_verified + 48h
  {
    const j = job({ valid_until: iso(T0 + 100 * H) });
    const r = fn.evaluateSnapshot(snapshot([j]), T0 + 1000);
    check("F09", "valid_until_clamped_to_ttl",
      r.payload.jobs[0].valid_until === iso(T0 + 48 * H),
      r.payload.jobs[0].valid_until);
  }
  // F10 handler: missing KV / corrupt / method / valid + headers
  {
    const freshLv = Date.now() - 60 * 1000;
    const fresh = job({
      last_verified_at: iso(freshLv),
      valid_until: iso(freshLv + 48 * H),
    });
    const freshSnap = snapshot([fresh], { generated_at: iso(freshLv) });
    const kv = { get: async (k) => k === fn.SNAPSHOT_KEY ? JSON.stringify(freshSnap) : null };
    const res = await fn.onRequest({ request: new Request("https://preview.example/api/jobs/remote-rn"), env: { JOBS_SNAPSHOT: kv } });
    const body = await res.json();
    const ct = res.headers.get("Content-Type") || "";
    const robots = res.headers.get("X-Robots-Tag") || "";
    const cc = res.headers.get("Cache-Control") || "";
    check("F10", "handler_200_contract_headers",
      res.status === 200 && body.status === "ok" && body.total === 1 && body.employer_count === 1 &&
      /application\/json/.test(ct) && /noindex, nofollow/.test(robots) &&
      /^public, max-age=\d+, must-revalidate$/.test(cc),
      JSON.stringify({ status: res.status, ct, robots, cc }));
    const miss = await fn.onRequest({ request: new Request("https://preview.example/api/jobs/remote-rn"), env: { JOBS_SNAPSHOT: { get: async () => null } } });
    const missBody = await miss.json();
    check("F11", "handler_missing_snapshot_503_no_store",
      miss.status === 503 && missBody.status === "unavailable" && missBody.total === 0 &&
      missBody.jobs.length === 0 && miss.headers.get("Cache-Control") === "no-store" &&
      /noindex, nofollow/.test(miss.headers.get("X-Robots-Tag") || ""),
      JSON.stringify({ status: miss.status, cache: miss.headers.get("Cache-Control"), body: missBody.status }));
    const corrupt = await fn.onRequest({ request: new Request("https://preview.example/api/jobs/remote-rn"), env: { JOBS_SNAPSHOT: { get: async () => "{bad json" } } });
    const corruptBody = await corrupt.json();
    check("F12", "handler_corrupt_snapshot_503", corrupt.status === 503 && corruptBody.status === "unavailable" &&
      corrupt.headers.get("Cache-Control") === "no-store", corrupt.status);
    const noBinding = await fn.onRequest({ request: new Request("https://preview.example/api/jobs/remote-rn"), env: {} });
    check("F13", "handler_missing_binding_503", noBinding.status === 503 && noBinding.headers.get("Cache-Control") === "no-store", noBinding.status);
    const post = await fn.onRequest({ request: new Request("https://preview.example/api/jobs/remote-rn", { method: "POST" }), env: {} });
    check("F14", "handler_non_get_405", post.status === 405 && (post.headers.get("Allow") || "").includes("GET") &&
      post.headers.get("Cache-Control") === "no-store", post.status);
    const degraded = fn.evaluateSnapshot(snapshot([job()], { status: "degraded" }), T0 + 1000);
    check("F15", "degraded_status_preserved", degraded.payload.status === "degraded" && degraded.payload.total === 1, degraded.payload.status);
    const filtered = fn.evaluateSnapshot(snapshot([], { status: "ok" }), T0 + 1000);
    check("F16", "empty_status_when_no_valid_jobs", filtered.payload.status === "empty" && filtered.payload.total === 0, filtered.payload.status);
    const statusFail = fn.evaluateSnapshot({ schema: "wrong", jobs: [] }, T0);
    check("F17", "invalid_schema_fail_closed", statusFail.httpStatus === 503 && statusFail.cacheControl === "no-store" && statusFail.payload.status === "unavailable", statusFail.httpStatus);
  }

  const passed = results.filter((r) => r.pass).length;
  console.log(JSON.stringify({
    suite: "M5.2 Pages Function unit tests",
    total: results.length, passed, failed: results.length - passed,
    all_passed: passed === results.length, cases: results,
  }, null, 1));
  process.exit(passed === results.length ? 0 : 1);
}

main().catch((e) => { console.error(e); process.exit(2); });
