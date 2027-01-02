/* M5.2 + Sprint 2B + Wave 2 Pages Function unit tests (no external deps).
 *
 * Loads the real ES modules with native ESM import():
 *   - tools/jobs/edge_render.js (shared snapshot logic + edge SSR)
 *   - functions/api/jobs/remote-rn.js (API entry)
 *   - the 4 functions/jobs/remote-rn list entries (hub + 3 role subpages)
 *   - functions/jobs/remote-rn/job/[[slug]].js (Plan B single-job detail)
 *   - functions/jobs/remote-rn/sitemap.xml.js (dynamic jobs sitemap)
 *
 * F01-F17 keep the original API contract assertions; F18-F26 cover the
 * Sprint 2B 5-route edge SSR, role-family filtering and strict fail-closed
 * behaviour; Wave 2 upgrades list pages to "zero JobPosting + lightweight
 * ItemList" and adds F27-F36 for the single-job detail page, its fail-closed
 * JobPosting, 410/404/308/405 responses, the jobs sitemap, snapshot expiry and
 * shell-fetch fallback.
 */
"use strict";
const path = require("path");
const fs = require("fs");
const { pathToFileURL } = require("url");

const ROOT = path.resolve(__dirname, "..", "..", "..");
const rnClient = require(path.join(ROOT, "site", "static", "jobs", "remote-rn.js"));
const EDGE_PATH = path.join(ROOT, "tools", "jobs", "edge_render.js");
const API_PATH = path.join(ROOT, "functions", "api", "jobs", "remote-rn.js");
const SSR_PATHS = {
  hub: path.join(ROOT, "functions", "jobs", "remote-rn", "index.js"),
  utilization_review: path.join(ROOT, "functions", "jobs", "remote-rn", "utilization-review", "index.js"),
  case_management: path.join(ROOT, "functions", "jobs", "remote-rn", "case-management", "index.js"),
  telephone_triage: path.join(ROOT, "functions", "jobs", "remote-rn", "triage", "index.js"),
};
const DETAIL_PATH = path.join(ROOT, "functions", "jobs", "remote-rn", "job", "[[slug]].js");
const SITEMAP_PATH = path.join(ROOT, "functions", "jobs", "remote-rn", "sitemap.xml.js");

const results = [];
function add(id, name, pass, detail) {
  results.push({ id, name, pass: !!pass, detail: detail === undefined ? "" : String(detail) });
}
function check(id, name, cond, detail) {
  add(id, name, cond, detail);
}

function hasSecurityHeaders(res) {
  const h = res.headers;
  const csp = h.get("Content-Security-Policy") || "";
  return h.get("X-Content-Type-Options") === "nosniff" &&
    h.get("Referrer-Policy") === "strict-origin-when-cross-origin" &&
    h.get("X-Frame-Options") === "SAMEORIGIN" &&
    h.get("Strict-Transport-Security") === "max-age=31536000; includeSubDomains" &&
    (h.get("Permissions-Policy") || "") === "camera=(), microphone=(), geolocation=(), payment=()" &&
    csp.includes("default-src 'self'") &&
    csp.includes("script-src 'self' https://static.cloudflareinsights.com") &&
    csp.includes("style-src 'self' 'unsafe-inline'") &&
    csp.includes("connect-src 'self' https://cloudflareinsights.com") &&
    csp.includes("frame-src https://www.youtube-nocookie.com") &&
    csp.includes("object-src 'none'") && csp.includes("base-uri 'self'") && csp.includes("frame-ancestors 'self'") &&
    !csp.includes("script-src 'self' 'unsafe-inline'") && !csp.includes("unsafe-eval");
}

const H = 3600 * 1000;
function iso(ms) {
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
}

function baseJob(over) {
  const lv = Date.now() - 60 * 1000;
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
    expires_at: "",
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
    generated_at: iso(Date.now()),
    published_at: iso(Date.now()),
    synced_at: iso(Date.now()),
    status: jobs && jobs.length ? "ok" : "empty",
    revocations_version: 1,
    revoked_job_keys: [],
    jobs: jobs || [],
  }, extra || {});
}

const SHELL = `<!DOCTYPE html>
<html lang="en-US"><head><title>Remote RN</title><link rel="stylesheet" href="/assets/site.css"></head>
<body class="page-jobs"><main id="main-content">
<header class="jobs-intro"><h1>Remote RN Job Requirements</h1>
<nav class="jobs-role-nav" data-jobs-role-nav><a href="/jobs/remote-rn/">All remote RN roles</a></nav></header>
<section class="jobs-browser is-live-loading" data-jobs-browser data-jobs-mode="live" data-jobs-api="/api/jobs/remote-rn">
<p class="jobs-summary" data-jobs-summary role="status"><!-- SSR_SUMMARY_START -->Verified openings load in your browser.<!-- SSR_SUMMARY_END --></p>
<p class="jobs-count" data-jobs-count role="status"><!-- SSR_COUNT_START -->Verified openings load in your browser.<!-- SSR_COUNT_END --></p>
<div class="jobs-list rn-job-list" data-jobs-list><!-- SSR_LIST_START --><!-- SSR_LIST_END --></div>
</section>
<!-- SSR_NOSCRIPT_START --><noscript><p>Enable JavaScript to filter verified openings.</p></noscript><!-- SSR_NOSCRIPT_END -->
<script type="application/json" data-jobs-config>{"nlcActiveStates":[],"states":[]}</script>
<!-- SSR_JSONLD_SLOT -->
</main></body></html>`;

const DETAIL_SHELL = `<!DOCTYPE html>
<html lang="en-US"><head>
<title>Remote RN job</title>
<meta name="description" content="Remote RN job requirements.">
<link rel="canonical" href="https://compactindex.com/jobs/remote-rn/">
<meta name="robots" content="noindex, nofollow">
<meta property="og:title" content="Remote RN job">
<meta property="og:description" content="Remote RN job requirements.">
<meta property="og:url" content="https://compactindex.com/jobs/remote-rn/">
<meta name="twitter:title" content="Remote RN job">
<meta name="twitter:description" content="Remote RN job requirements.">
<link rel="stylesheet" href="/assets/site.css">
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[]}</script>
</head>
<body class="page-jobs"><main id="main-content">
<!-- SSR_JOB_BODY_START --><!-- SSR_JOB_BODY_END --><!-- SSR_JSONLD_SLOT -->
</main></body></html>`;

function isoSeconds(ms) {
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
}

function makeAssets(shell) {
  const html = shell === undefined ? SHELL : shell;
  const calls = [];
  return {
    calls: calls,
    fetch: async function (req) {
      const url = typeof req === "string" ? req : req.url;
      calls.push(url);
      return new Response(html, { status: 200, headers: { "Content-Type": "text/html; charset=utf-8" } });
    },
  };
}

function makeAssetsWith(handler) {
  const calls = [];
  return {
    calls: calls,
    fetch: async function (req) {
      const url = typeof req === "string" ? req : req.url;
      calls.push(url);
      return handler(url);
    },
  };
}

function detailCtx(pathAndQuery, kv, assets, method) {
  const env = { ASSETS: assets || makeAssets(DETAIL_SHELL) };
  if (kv) env.JOBS_SNAPSHOT = kv;
  return {
    request: new Request("https://compactindex.com" + pathAndQuery, method ? { method } : undefined),
    env: env,
  };
}

function countItemList(html) {
  return (html.match(/data-ssr-itemlist/g) || []).length;
}

function extractItemList(html) {
  const m = html.match(/<script type="application\/ld\+json" data-ssr-itemlist>([\s\S]*?)<\/script>/);
  if (!m) return null;
  return JSON.parse(m[1]);
}

function extractJobPosting(html) {
  const m = html.match(/<script type="application\/ld\+json" data-ssr-jobposting>([\s\S]*?)<\/script>/);
  if (!m) return null;
  return { raw: m[1], doc: JSON.parse(m[1]) };
}

function kvFor(raw) {
  return { get: async (key) => (key === "remote-rn.active" ? raw : null) };
}

function ssrContext(role, kv, assets) {
  const paths = {
    hub: "/jobs/remote-rn/",
    utilization_review: "/jobs/remote-rn/utilization-review/",
    case_management: "/jobs/remote-rn/case-management/",
    telephone_triage: "/jobs/remote-rn/triage/",
  };
  const env = { ASSETS: assets || makeAssets() };
  if (kv) env.JOBS_SNAPSHOT = kv;
  return {
    request: new Request("https://compactindex.com" + paths[role]),
    env: env,
  };
}

function extractJsonLd(html) {
  const m = html.match(/<script type="application\/ld\+json" data-ssr-jobposting>([\s\S]*?)<\/script>/);
  if (!m) return null;
  return JSON.parse(m[1]);
}

function countCards(html) {
  return (html.match(/<article class="rn-job" data-ssr="1"/g) || []).length;
}

async function main() {
  const fn = await import(pathToFileURL(EDGE_PATH).href);
  const api = await import(pathToFileURL(API_PATH).href);
  const ssr = {};
  for (const k of Object.keys(SSR_PATHS)) {
    ssr[k] = await import(pathToFileURL(SSR_PATHS[k]).href);
  }
  const jobDetail = await import(pathToFileURL(DETAIL_PATH).href);
  const jobSitemap = await import(pathToFileURL(SITEMAP_PATH).href);
  const PUBLIC = fn.PUBLIC_FIELDS;
  const T0 = Date.parse("2026-12-19T00:00:00Z");

  function job(over) {
    const lv = T0;
    return baseJob(Object.assign({
      last_verified_at: iso(lv),
      valid_until: iso(lv + 48 * H),
    }, over || {}));
  }
  function snap(jobs, extra) {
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

  // ---------------------------------------------------------------------
  // F01-F17: original M5.2 API contract (unchanged behavior)
  // ---------------------------------------------------------------------
  {
    const r = fn.evaluateSnapshot(snap([job()]), T0 + 48 * H - 1000);
    check("F01", "47h59m59s_still_visible",
      r.httpStatus === 200 && r.payload.total === 1 && r.payload.jobs[0].source_job_id === "1676761",
      JSON.stringify({ status: r.httpStatus, total: r.payload.total }));
  }
  {
    const r = fn.evaluateSnapshot(snap([job()]), T0 + 48 * H);
    check("F02", "48h_exact_removed",
      r.httpStatus === 200 && r.payload.total === 0 && r.payload.status === "empty" &&
      JSON.parse(r.cacheControl.match(/max-age=(\d+)/)[1]) === 0,
      JSON.stringify({ total: r.payload.total, status: r.payload.status, cache: r.cacheControl }));
  }
  {
    const deadline = iso(T0 + 24 * H);
    const j = job({ valid_until: deadline });
    const before = fn.evaluateSnapshot(snap([j]), T0 + 24 * H - 1000);
    const at = fn.evaluateSnapshot(snap([j]), T0 + 24 * H);
    check("F03", "early_deadline_wins",
      before.payload.total === 1 && at.payload.total === 0,
      JSON.stringify({ before: before.payload.total, at: at.payload.total }));
  }
  {
    const r = fn.evaluateSnapshot(snap([job()], { revoked_job_keys: ["centene:1676761"] }), T0 + 1000);
    check("F04", "revoked_key_filtered", r.payload.total === 0 && r.filtered.some((x) => x.reason === "revoked"),
      JSON.stringify(r.filtered));
  }
  {
    const future = job({ last_verified_at: iso(T0 + 10 * 60 * 1000), valid_until: iso(T0 + 48 * H + 10 * 60 * 1000) });
    const r1 = fn.evaluateSnapshot(snap([future]), T0);
    const badUrl = job({ apply_url: "http://example.com/apply" });
    const r2 = fn.evaluateSnapshot(snap([badUrl]), T0);
    const r3 = fn.evaluateSnapshot(snap([job(), job()]), T0);
    const r4 = fn.evaluateSnapshot(snap([job({ remote_type: "hybrid" })]), T0);
    check("F05", "future_unsafe_duplicate_filtered",
      r1.payload.total === 0 && r2.payload.total === 0 && r3.httpStatus === 503 &&
      r3.payload.status === "unavailable" && r3.cacheControl === "no-store" && r4.payload.total === 0,
      JSON.stringify({ future: r1.payload.total, url: r2.payload.total, dup: r3.httpStatus, hybrid: r4.payload.total }));
  }
  {
    const dirty = job({ review_reason: "SECRET_NOTE", notes: "SECRET_NOTE", evidence_path: "research/x", allowed_hosts: { official: ["x"] } });
    const r = fn.evaluateSnapshot(snap([dirty]), T0 + 1000);
    const keys = Object.keys(r.payload.jobs[0] || {});
    const extra = keys.filter((k) => PUBLIC.indexOf(k) === -1);
    const raw = JSON.stringify(r.payload);
    check("F06", "whitelist_projection_no_internal_leak",
      r.payload.total === 1 && extra.length === 0 && !raw.includes("SECRET_NOTE") &&
      !raw.includes("review_reason") && !raw.includes("evidence_path"),
      JSON.stringify({ extra }));
  }
  {
    const cFor = (ms) => {
      const lv = T0;
      const j = job({ last_verified_at: iso(lv), valid_until: iso(lv + 48 * H) });
      const now = lv + 48 * H - ms;
      return fn.evaluateSnapshot(snap([j]), now).cacheControl;
    };
    const r1 = cFor(1000), r10 = cFor(10000), r29 = cFor(29000), r40 = cFor(40000);
    check("F07", "cache_control_bounded_by_validity",
      /max-age=0/.test(r1) && /max-age=9/.test(r10) && /max-age=28/.test(r29) && /max-age=30/.test(r40),
      JSON.stringify({ r1, r10, r29, r40 }));
    const emptyCache = fn.evaluateSnapshot(snap([]), T0).cacheControl;
    check("F07b", "empty_cache_max_age_0", /max-age=0, must-revalidate/.test(emptyCache), emptyCache);
  }
  {
    const j = job({ last_verified_at: "2026-12-19T08:00:00+08:00", valid_until: "2026-12-21T08:00:00+08:00" });
    const before = fn.evaluateSnapshot(snap([j]), T0 + 48 * H - 1000);
    const at = fn.evaluateSnapshot(snap([j]), T0 + 48 * H);
    check("F08", "utc_offset_timestamp_boundaries",
      before.payload.total === 1 && at.payload.total === 0,
      JSON.stringify({ before: before.payload.total, at: at.payload.total }));
  }
  {
    const j = job({ valid_until: iso(T0 + 100 * H) });
    const r = fn.evaluateSnapshot(snap([j]), T0 + 1000);
    check("F09", "valid_until_clamped_to_ttl",
      r.payload.jobs[0].valid_until === iso(T0 + 48 * H),
      r.payload.jobs[0].valid_until);
  }
  {
    const freshLv = Date.now() - 60 * 1000;
    const fresh = baseJob({
      last_verified_at: iso(freshLv),
      valid_until: iso(freshLv + 48 * H),
    });
    const freshSnap = snapshot([fresh], { generated_at: iso(freshLv) });
    const kv = { get: async (k) => k === fn.SNAPSHOT_KEY ? JSON.stringify(freshSnap) : null };
    const res = await api.onRequest({ request: new Request("https://preview.example/api/jobs/remote-rn"), env: { JOBS_SNAPSHOT: kv } });
    const body = await res.json();
    const ct = res.headers.get("Content-Type") || "";
    const robots = res.headers.get("X-Robots-Tag") || "";
    const cc = res.headers.get("Cache-Control") || "";
    check("F10", "handler_200_contract_headers",
      res.status === 200 && body.status === "ok" && body.total === 1 && body.employer_count === 1 &&
      /application\/json/.test(ct) && /noindex, nofollow/.test(robots) &&
      /^public, max-age=\d+, must-revalidate$/.test(cc),
      JSON.stringify({ status: res.status, ct, robots, cc }));
    const miss = await api.onRequest({ request: new Request("https://preview.example/api/jobs/remote-rn"), env: { JOBS_SNAPSHOT: { get: async () => null } } });
    const missBody = await miss.json();
    check("F11", "handler_missing_snapshot_503_no_store",
      miss.status === 503 && missBody.status === "unavailable" && missBody.total === 0 &&
      missBody.jobs.length === 0 && miss.headers.get("Cache-Control") === "no-store" &&
      /noindex, nofollow/.test(miss.headers.get("X-Robots-Tag") || ""),
      JSON.stringify({ status: miss.status, cache: miss.headers.get("Cache-Control"), body: missBody.status }));
    const corrupt = await api.onRequest({ request: new Request("https://preview.example/api/jobs/remote-rn"), env: { JOBS_SNAPSHOT: { get: async () => "{bad json" } } });
    const corruptBody = await corrupt.json();
    check("F12", "handler_corrupt_snapshot_503", corrupt.status === 503 && corruptBody.status === "unavailable" &&
      corrupt.headers.get("Cache-Control") === "no-store", corrupt.status);
    const noBinding = await api.onRequest({ request: new Request("https://preview.example/api/jobs/remote-rn"), env: {} });
    check("F13", "handler_missing_binding_503", noBinding.status === 503 && noBinding.headers.get("Cache-Control") === "no-store", noBinding.status);
    const post = await api.onRequest({ request: new Request("https://preview.example/api/jobs/remote-rn", { method: "POST" }), env: {} });
    check("F14", "handler_non_get_405", post.status === 405 && (post.headers.get("Allow") || "").includes("GET") &&
      post.headers.get("Cache-Control") === "no-store" && hasSecurityHeaders(post), post.status);
    const degraded = fn.evaluateSnapshot(snap([job()], { status: "degraded" }), T0 + 1000);
    check("F15", "degraded_status_preserved", degraded.payload.status === "degraded" && degraded.payload.total === 1, degraded.payload.status);
    const filtered = fn.evaluateSnapshot(snap([], { status: "ok" }), T0 + 1000);
    check("F16", "empty_status_when_no_valid_jobs", filtered.payload.status === "empty" && filtered.payload.total === 0, filtered.payload.status);
    const statusFail = fn.evaluateSnapshot({ schema: "wrong", jobs: [] }, T0);
    check("F17", "invalid_schema_fail_closed", statusFail.httpStatus === 503 && statusFail.cacheControl === "no-store" && statusFail.payload.status === "unavailable", statusFail.httpStatus);
  }

  // ---------------------------------------------------------------------
  // F18-F26: Sprint 2B edge SSR routes
  // ---------------------------------------------------------------------
  const okNow = Date.now() - 60 * 1000;
  const bright = {
    title: 'Utilization "Review" Nurse & <b>Nights</b> </script><img src=x>',
    employer_name: "Centene",
    source_job_id: "1676761",
    role_family: "utilization_review",
    compact_rule: "accepted",
    compact_preferred: true,
    specified_licenses: "RN Compact </script><img src=x>",
    allowed_residence_state_codes: ["TX", "CA"],
    excluded_residence_state_codes: ["NY"],
    residence_rule: "required_in_state",
    residence_scope: "listed_states",
    residence_parse_status: "parsed",
    residence_restrictions_text: "Must reside in Texas or California",
    work_timezone: "Central Time",
    weekend_rule: "required",
    required_experience: "2+ years",
    posted_at: "2026-12-08",
  };
  const jUtil1 = baseJob(Object.assign({}, bright, {
    last_verified_at: iso(okNow), valid_until: iso(okNow + 48 * H),
  }));
  const jUtil2 = baseJob({
    employer_id: "devoted", employer_name: "Devoted Health", source_job_id: "3831",
    canonical_url: "https://jobs.devoted.example/3831/x/",
    apply_url: "https://jobs.devoted.example/3831/apply",
    title: "Transitions of Care RN", role_family: "utilization_review",
    compact_rule: "required", specified_licenses: "Compact RN license",
    allowed_residence_state_codes: [], excluded_residence_state_codes: [],
    residence_parse_status: "not_stated", residence_scope: "not_stated",
    work_timezone: "Mountain Time", weekend_rule: "explicitly_free",
    required_experience: "3 years", posted_at: "",
    last_verified_at: iso(okNow), valid_until: iso(okNow + 96 * H),
  });
  const jCase = baseJob({
    employer_id: "humana", employer_name: "Humana", source_job_id: "998877",
    canonical_url: "https://jobs.humana.example/998877/x/",
    apply_url: "https://jobs.humana.example/998877/apply",
    title: "Remote Case Manager RN", role_family: "case_management",
    compact_rule: "not_accepted", specified_licenses: "Single-state FL RN license",
    allowed_residence_state_codes: ["FL"], excluded_residence_state_codes: [],
    residence_rule: "required_in_state", residence_scope: "listed_states",
    residence_parse_status: "parsed", residence_restrictions_text: "Florida residents only",
    work_timezone: "Eastern Time", weekend_rule: "unclear",
    required_experience: "5+ years", posted_at: "2026-12-01",
    last_verified_at: iso(okNow), valid_until: iso(okNow + 48 * H),
  });
  const jTriage = baseJob({
    employer_id: "optum", employer_name: "Optum", source_job_id: "554433",
    canonical_url: "https://jobs.optum.example/554433/x/",
    apply_url: "https://jobs.optum.example/554433/apply",
    title: "Telephone Triage RN", role_family: "telephone_triage",
    compact_rule: "unclear", specified_licenses: "Active RN license",
    allowed_residence_state_codes: ["OH"], excluded_residence_state_codes: [],
    residence_rule: "required_in_state", residence_scope: "listed_states",
    residence_parse_status: "parsed", residence_restrictions_text: "Ohio residents",
    work_timezone: "Eastern Time", weekend_rule: "required",
    required_experience: "1 year", posted_at: "2026-12-03",
    last_verified_at: iso(okNow), valid_until: iso(okNow + 48 * H),
  });
  const okJobs = [jUtil1, jUtil2, jCase, jTriage];
  const okSnap = snapshot(okJobs, { generated_at: iso(okNow) });
  const okKv = kvFor(JSON.stringify(okSnap));

  // F18: Hub SSR renders all valid jobs, escapes XSS, emits summary/count/UTC
  let hubHtml = "";
  {
    const assets = makeAssets();
    const res = await ssr.hub.onRequest(ssrContext("hub", okKv, assets));
    hubHtml = await res.text();
    const cards = countCards(hubHtml);
    const escapedTitle = "Utilization &quot;Review&quot; Nurse &amp; &lt;b&gt;Nights&lt;/b&gt; &lt;/script&gt;&lt;img src=x&gt;";
    const ok = res.status === 200 &&
      cards === 4 &&
      hubHtml.includes(escapedTitle) &&
      !hubHtml.includes('<img src=x>') &&
      hubHtml.includes("Showing 4 of 4 verified openings") &&
      /4 verified openings from 4 employers/.test(hubHtml) &&
      /\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC/.test(hubHtml) &&
      hubHtml.includes("Job ID 1676761") &&
      hubHtml.includes("Centene") &&
      hubHtml.includes("RN Compact &lt;/script&gt;&lt;img src=x&gt;") &&
      hubHtml.includes("Must reside in Texas or California") &&
      hubHtml.includes("Central Time") &&
      hubHtml.includes("Weekend availability required") &&
      hubHtml.includes("2+ years") &&
      hubHtml.includes('rel="noopener noreferrer nofollow"') &&
      !/rel="noopener noreferrer"/.test(hubHtml) &&
      hubHtml.includes('href="' + fn.jobDetailPath(jUtil1) + '"') &&
      hubHtml.includes('href="' + fn.jobDetailPath(jUtil2) + '"') &&
      hubHtml.includes('href="' + fn.jobDetailPath(jCase) + '"') &&
      hubHtml.includes('href="' + fn.jobDetailPath(jTriage) + '"') &&
      hubHtml.includes("View job details") &&
      hubHtml.includes('class="jobs-browser"') &&
      !/class="[^"]*is-live-loading/.test(hubHtml) &&
      !hubHtml.includes("SSR_NOSCRIPT_START") &&
      !hubHtml.includes("Enable JavaScript to filter verified openings") &&
      !hubHtml.includes("JobPosting") &&
      !hubHtml.includes("data-ssr-jobposting") &&
      assets.calls.length === 1 &&
      assets.calls[0] === "https://compactindex.com/jobs/remote-rn/";
    check("F18", "hub_ssr_200_cards_summary_utc_xss_safe", ok,
      JSON.stringify({ status: res.status, cards, assets: assets.calls }));
  }

  // F19: Role subpages filter by role_family and keep accurate counts
  {
    const utilRes = await ssr.utilization_review.onRequest(ssrContext("utilization_review", okKv));
    const caseRes = await ssr.case_management.onRequest(ssrContext("case_management", okKv));
    const triRes = await ssr.telephone_triage.onRequest(ssrContext("telephone_triage", okKv));
    const uHtml = await utilRes.text();
    const cHtml = await caseRes.text();
    const tHtml = await triRes.text();
    const ok = utilRes.status === 200 && caseRes.status === 200 && triRes.status === 200 &&
      countCards(uHtml) === 2 && uHtml.includes("Showing 2 of 2 verified openings") &&
      uHtml.includes("Devoted Health") && !uHtml.includes("Humana") && !uHtml.includes("Optum") &&
      countCards(cHtml) === 1 && cHtml.includes("Showing 1 of 1 verified opening") &&
      cHtml.includes("Humana") && !cHtml.includes("Centene") &&
      countCards(tHtml) === 1 && tHtml.includes("Showing 1 of 1 verified opening") &&
      tHtml.includes("Optum") && !tHtml.includes("Humana");
    const cIdx = cHtml.indexOf("Centene");
    check("F19", "role_subpages_filter_and_count", ok,
      JSON.stringify({ util: countCards(uHtml), case: countCards(cHtml), triage: countCards(tHtml),
        uSum: uHtml.includes("Showing 2 of 2 verified openings"), uDev: uHtml.includes("Devoted Health"),
        uNoHum: !uHtml.includes("Humana"), uNoOpt: !uHtml.includes("Optum"),
        cSum: cHtml.includes("Showing 1 of 1 verified opening"), cHum: cHtml.includes("Humana"),
        cNoCen: !cHtml.includes("Centene"), cCtx: cIdx >= 0 ? cHtml.slice(Math.max(0, cIdx - 80), cIdx + 80) : "",
        tSum: tHtml.includes("Showing 1 of 1 verified opening"),
        tOpt: tHtml.includes("Optum"), tNoHum: !tHtml.includes("Humana") }));
  }

  // F20 (Wave 2): list pages carry ZERO JobPosting; they keep a lightweight
  // ItemList whose itemListElement[].url points at the detail page.
  {
    const utilRes = await ssr.utilization_review.onRequest(ssrContext("utilization_review", okKv));
    const uHtml = await utilRes.text();
    const hubList = extractItemList(hubHtml);
    const utilList = extractItemList(uHtml);
    const validItems = (list) => list && Array.isArray(list.itemListElement) &&
      list.itemListElement.every((item, i) => item && item["@type"] === "ListItem" &&
        item.position === i + 1 &&
        /^https:\/\/compactindex\.com\/jobs\/remote-rn\/job\/[a-z0-9-]+--[a-z0-9-]+\/$/.test(item.url || "") &&
        typeof item.name === "string" && item.name.length > 0);
    const hubUrls = hubList ? hubList.itemListElement.map((x) => x.url) : [];
    const utilUrls = utilList ? utilList.itemListElement.map((x) => x.url) : [];
    const detailUrl = (j) => "https://compactindex.com" + fn.jobDetailPath(j);
    const ok = !!hubList && hubList["@context"] === "https://schema.org" &&
      hubList["@type"] === "ItemList" && hubList.numberOfItems === 4 &&
      validItems(hubList) &&
      hubUrls.includes(detailUrl(jUtil1)) && hubUrls.includes(detailUrl(jUtil2)) &&
      hubUrls.includes(detailUrl(jCase)) && hubUrls.includes(detailUrl(jTriage)) &&
      !!utilList && utilList["@type"] === "ItemList" && utilList.numberOfItems === 2 &&
      validItems(utilList) &&
      utilUrls.includes(detailUrl(jUtil1)) && utilUrls.includes(detailUrl(jUtil2)) &&
      !utilUrls.includes(detailUrl(jCase)) && !utilUrls.includes(detailUrl(jTriage)) &&
      [hubHtml, uHtml].every((html) => !html.includes("JobPosting") &&
        !html.includes("data-ssr-jobposting") && countItemList(html) === 1);
    check("F20", "list_pages_zero_jobposting_and_lightweight_itemlist", ok,
      JSON.stringify({ hubItems: hubUrls.length, utilItems: utilUrls.length,
        hubType: hubList && hubList["@type"], hubHasJp: hubHtml.includes("JobPosting"),
        utilHasJp: uHtml.includes("JobPosting"), utilUrls }));
  }

  // F21: HTTP headers on SSR success: HTML, TTL-bounded cache <=30, no noindex
  {
    const res = await ssr.hub.onRequest(ssrContext("hub", okKv));
    await res.text();
    const cc = res.headers.get("Cache-Control") || "";
    const m = cc.match(/^public, max-age=(\d+), must-revalidate$/);
    const maxAge = m ? Number(m[1]) : -1;
    const ok = res.status === 200 &&
      /text\/html; charset=utf-8/i.test(res.headers.get("Content-Type") || "") &&
      srcOK(cc) && maxAge >= 0 && maxAge <= 30 &&
      res.headers.get("X-CompactIndex-SSR") === "live" &&
      res.headers.get("X-Robots-Tag") === null &&
      res.headers.get("X-Content-Type-Options") === "nosniff" &&
      res.headers.get("Referrer-Policy") === "strict-origin-when-cross-origin" &&
      res.headers.get("X-Frame-Options") === "SAMEORIGIN";
    function srcOK(v) { return /^public, max-age=\d+, must-revalidate$/.test(v); }
    check("F21", "ssr_success_headers_cache_and_no_noindex", ok,
      JSON.stringify({ status: res.status, cc, ssr: res.headers.get("X-CompactIndex-SSR"), robots: res.headers.get("X-Robots-Tag") }));
  }

  // F22: Fail-closed matrix (missing binding / missing snapshot / corrupt JSON)
  {
    const assets = makeAssets();
    const resNoBinding = await ssr.hub.onRequest(ssrContext("hub", null, assets));
    const resMissing = await ssr.hub.onRequest(ssrContext("hub", kvFor(null), assets));
    const resCorrupt = await ssr.hub.onRequest(ssrContext("hub", kvFor("{bad json"), assets));
    const bodies = [await resNoBinding.text(), await resMissing.text(), await resCorrupt.text()];
    const responses = [resNoBinding, resMissing, resCorrupt];
    const ok = responses.every((r) => r.status === 200) &&
      responses.every((r) => r.headers.get("Cache-Control") === "no-store") &&
      responses.every((r) => r.headers.get("X-CompactIndex-SSR") === "fail-closed") &&
      bodies.every((h) => countCards(h) === 0 && !h.includes("JobPosting") && !h.includes("data-ssr-jobposting"));
    check("F22", "ssr_fail_closed_missing_binding_snapshot_corrupt", ok,
      JSON.stringify(responses.map((r) => ({ s: r.status, cc: r.headers.get("Cache-Control"), x: r.headers.get("X-CompactIndex-SSR") }))));
  }

  // F23 (Wave 2): a degraded snapshot that still contains valid jobs renders
  // normally (SSR live cards + ItemList, never JobPosting); empty / expired
  // snapshots stay fail-closed.
  {
    const degradedSnap = snapshot(okJobs, { status: "degraded", generated_at: iso(okNow) });
    const emptySnap = snapshot([], { status: "empty", generated_at: iso(okNow) });
    const oldNow = Date.now() - 49 * H;
    const expiredJob = baseJob({
      last_verified_at: iso(oldNow), valid_until: iso(oldNow + 96 * H),
    });
    const expiredSnap = snapshot([expiredJob], { generated_at: iso(oldNow) });
    const degRes = await ssr.hub.onRequest(ssrContext("hub", kvFor(JSON.stringify(degradedSnap))));
    const degHtml = await degRes.text();
    const degCc = degRes.headers.get("Cache-Control") || "";
    const degOk = degRes.status === 200 && degRes.headers.get("X-CompactIndex-SSR") === "live" &&
      /^public, max-age=\d+, must-revalidate$/.test(degCc) &&
      countCards(degHtml) === 4 && degHtml.includes("Showing 4 of 4 verified openings") &&
      degHtml.includes("data-ssr-itemlist") && !degHtml.includes("JobPosting") &&
      !degHtml.includes("data-ssr-jobposting") && degRes.headers.get("X-Robots-Tag") === null;
    let fcOk = true;
    const details = [{ label: "degraded_valid", status: degRes.status, cards: countCards(degHtml), cc: degCc, ssr: degRes.headers.get("X-CompactIndex-SSR") }];
    for (const [snapObj, label] of [[emptySnap, "empty"], [expiredSnap, "expired"]]) {
      const res = await ssr.hub.onRequest(ssrContext("hub", kvFor(JSON.stringify(snapObj))));
      const html = await res.text();
      const good = res.status === 200 && res.headers.get("Cache-Control") === "no-store" &&
        res.headers.get("X-CompactIndex-SSR") === "fail-closed" &&
        countCards(html) === 0 && !html.includes("JobPosting") && !html.includes("data-ssr-jobposting") &&
        !html.includes("data-ssr-itemlist");
      if (!good) fcOk = false;
      details.push({ label, status: res.status, cards: countCards(html), cc: res.headers.get("Cache-Control") });
    }
    check("F23", "ssr_degraded_valid_renders_empty_expired_fail_closed", degOk && fcOk, JSON.stringify(details));
  }

  // F24: Fail-closed when role filter yields 0 matching jobs
  {
    const res = await ssr.telephone_triage.onRequest(ssrContext("telephone_triage", kvFor(JSON.stringify(snapshot([jUtil1], { generated_at: iso(okNow) })))));
    const html = await res.text();
    const ok = res.status === 200 && countCards(html) === 0 &&
      !html.includes("JobPosting") && !html.includes("data-ssr-jobposting") &&
      res.headers.get("Cache-Control") === "no-store" &&
      res.headers.get("X-CompactIndex-SSR") === "fail-closed";
    check("F24", "ssr_fail_closed_role_zero_matches", ok,
      JSON.stringify({ status: res.status, cards: countCards(html), cc: res.headers.get("Cache-Control") }));
  }

  // F25: All 4 SSR entries support HEAD (200 empty body) on success + fail-closed
  {
    let allOk = true;
    const details = [];
    for (const key of Object.keys(ssr)) {
      const res = await ssr[key].onRequestHead(ssrContext(key, okKv));
      const body = await res.text();
      const failRes = await ssr[key].onRequestHead(ssrContext(key, kvFor(null)));
      const failBody = await failRes.text();
      const good = res.status === 200 && body === "" &&
        res.headers.get("X-CompactIndex-SSR") === "live" &&
        res.headers.get("X-Robots-Tag") === null &&
        failRes.status === 200 && failBody === "" &&
        failRes.headers.get("Cache-Control") === "no-store" &&
        failRes.headers.get("X-CompactIndex-SSR") === "fail-closed";
      if (!good) allOk = false;
      details.push({ key, status: res.status, len: body.length, fail: failRes.status });
    }
    check("F25", "ssr_head_all_routes_empty_body", allOk, JSON.stringify(details));
  }

  // F26: All 4 SSR entries reject non-GET/HEAD with 405 Allow GET, HEAD no-store
  {
    const methods = ["POST", "PUT", "DELETE"];
    let allOk = true;
    const details = [];
    for (const key of Object.keys(ssr)) {
      for (const method of methods) {
        const ctx = ssrContext(key, okKv);
        ctx.request = new Request("https://compactindex.com/jobs/remote-rn/", { method });
        const res = await ssr[key].onRequest(ctx);
        const allow = res.headers.get("Allow") || "";
        const good = res.status === 405 && allow.includes("GET") && allow.includes("HEAD") &&
          res.headers.get("Cache-Control") === "no-store" && hasSecurityHeaders(res);
        if (!good) allOk = false;
        details.push({ key, method, status: res.status, allow });
      }
    }
    check("F26", "ssr_non_get_head_405_allow_and_no_store", allOk, JSON.stringify(details.slice(0, 4)));
  }

  // ---------------------------------------------------------------------
  // Wave 2: Plan B single-job detail page + dynamic sitemap + hardening
  // ---------------------------------------------------------------------
  const detailUrl1 = "https://compactindex.com" + fn.jobDetailPath(jUtil1);
  // F27: valid detail page 200 + single fail-closed JobPosting
  {
    const res = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(jUtil1), okKv, makeAssets(DETAIL_SHELL)));
    const html = await res.text();
    const jp = extractJobPosting(html);
    const doc = jp && jp.doc ? jp.doc : {};
    const loc = doc.applicantLocationRequirements || [];
    const cc = res.headers.get("Cache-Control") || "";
    const ok = res.status === 200 &&
      /text\/html; charset=utf-8/i.test(res.headers.get("Content-Type") || "") &&
      /^public, max-age=\d+, must-revalidate$/.test(cc) &&
      res.headers.get("X-CompactIndex-SSR") === "job" &&
      res.headers.get("X-Robots-Tag") === null &&
      res.headers.get("X-Content-Type-Options") === "nosniff" &&
      res.headers.get("Referrer-Policy") === "strict-origin-when-cross-origin" &&
      res.headers.get("X-Frame-Options") === "SAMEORIGIN" &&
      html.includes('<link rel="canonical" href="' + detailUrl1 + '">') &&
      !html.includes('<meta name="robots"') &&
      html.includes('<meta property="og:url" content="' + detailUrl1 + '">') &&
      html.includes('<nav class="breadcrumbs" aria-label="Breadcrumb">') &&
      html.includes('>Home</a>') && html.includes('>Remote RN Jobs</a>') &&
      html.includes('>Utilization review</a>') &&
      html.includes('<article class="job-detail" data-job-detail data-job-id="1676761">') &&
      html.includes("License requirement") && html.includes("Residency") &&
      html.includes("Schedule and time zone") && html.includes("Experience") &&
      html.includes("Pay") && html.includes("Source and verification") &&
      html.includes("USD 30/hr") &&
      html.includes('rel="noopener noreferrer nofollow"') &&
      html.includes('href="/jobs/remote-rn/"') &&
      html.includes('href="/tools/checker/?compact=nlc"') &&
      html.includes('href="/method/#jobs-data"') &&
      !html.includes("Residence parse status") &&
      !html.includes("residence_parse_status") &&
      !html.includes("(parsed)") &&
      !html.includes("residence_scope") &&
      !html.includes("allowed_residence_state_codes") &&
      (html.match(/data-job-detail/g) || []).length === 1 &&
      (html.match(/data-ssr-jobposting/g) || []).length === 1 &&
      (html.match(/data-ssr-itemlist/g) || []).length === 0 &&
      !!jp && doc["@context"] === "https://schema.org" && doc["@type"] === "JobPosting" &&
      doc.title === bright.title &&
      doc.url === detailUrl1 &&
      doc.directApply === false &&
      doc.datePosted === "2026-12-08" &&
      // P1-01: jUtil1 has no expires_at, so validThrough must be omitted (never
      // the 48h valid_until TTL) while the JobPosting itself is still emitted.
      doc.validThrough === undefined && !("validThrough" in doc) &&
      doc.hiringOrganization && doc.hiringOrganization["@type"] === "Organization" &&
      doc.hiringOrganization.name === "Centene" &&
      doc.jobLocationType === "TELECOMMUTE" &&
      Array.isArray(loc) && loc.length === 2 &&
      loc[0]["@type"] === "State" && loc[0].name === "Texas" &&
      loc[1]["@type"] === "State" && loc[1].name === "California" &&
      doc.identifier && doc.identifier["@type"] === "PropertyValue" &&
      doc.identifier.name === "Centene" && doc.identifier.value === "1676761" &&
      /Fully remote Utilization review RN position/.test(doc.description) &&
      /Verified against the employer's official posting/.test(doc.description) &&
      !/30\/hr|salary/i.test(doc.description) &&
      jp.raw.includes("\\u003c/script\\u003e\\u003cimg") &&
      !jp.raw.includes("</script><img") &&
      !html.includes("</script><img");
    check("F27", "job_detail_200_single_fail_closed_jobposting_with_breadcrumbs", ok,
      JSON.stringify({ status: res.status, cc, ssr: res.headers.get("X-CompactIndex-SSR"),
        robots: res.headers.get("X-Robots-Tag"), url: doc.url, datePosted: doc.datePosted,
        validThrough: doc.validThrough, hasValidThrough: "validThrough" in doc, loc,
        jpCount: (html.match(/data-ssr-jobposting/g) || []).length }));
  }

  // F28: posted_at accepts ISO-8601 (UTC calendar date); validThrough follows
  // the employer deadline (expires_at) in UTC "Z" form and is never clamped to
  // the 48h verification TTL. valid_until in the API projection stays clamped.
  {
    const expDay = new Date(okNow + 72 * H).toISOString().slice(0, 10);
    const isoJob = baseJob({
      employer_id: "isoemp", source_job_id: "9001", title: "ISO Date RN",
      employer_name: "Iso Health", role_family: "case_management",
      canonical_url: "https://jobs.isoemp.example/9001/x/",
      apply_url: "https://jobs.isoemp.example/9001/apply",
      posted_at: "2026-12-08T23:30:00-05:00",
      last_verified_at: iso(okNow), valid_until: iso(okNow + 96 * H),
      expires_at: expDay,
      residence_parse_status: "parsed", residence_scope: "listed_states",
      residence_rule: "restricted_states", allowed_residence_state_codes: ["TX"],
      excluded_residence_state_codes: [],
    });
    const offExp = new Date(okNow + 60 * H + 8 * H).toISOString().replace(/Z$/, "+08:00");
    const offJob = baseJob({
      employer_id: "tzemp", source_job_id: "9002", title: "Offset Time RN",
      employer_name: "Offset Health", role_family: "telephone_triage",
      canonical_url: "https://jobs.tzemp.example/9002/x/",
      apply_url: "https://jobs.tzemp.example/9002/apply",
      posted_at: "2026-12-07",
      last_verified_at: iso(okNow),
      valid_until: new Date(okNow + 24 * H + 8 * H).toISOString().replace(/Z$/, "+08:00"),
      expires_at: offExp,
      residence_parse_status: "parsed", residence_scope: "listed_states",
      residence_rule: "restricted_states", allowed_residence_state_codes: ["OH"],
      excluded_residence_state_codes: [],
    });
    const snapIso = snapshot([isoJob], { generated_at: iso(okNow) });
    const res = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(isoJob), kvFor(JSON.stringify(snapIso)), makeAssets(DETAIL_SHELL)));
    const html = await res.text();
    const jp = extractJobPosting(html);
    const evalIso = fn.evaluateSnapshot(snapIso, okNow + 1000);
    const snapOff = snapshot([offJob], { generated_at: iso(okNow) });
    const resOff = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(offJob), kvFor(JSON.stringify(snapOff)), makeAssets(DETAIL_SHELL)));
    const htmlOff = await resOff.text();
    const jpOff = extractJobPosting(htmlOff);
    const expectedClamp = isoSeconds(okNow + 48 * H);
    const expectedDeadline = expDay + "T00:00:00Z";
    const expectedOffDeadline = isoSeconds(okNow + 60 * H);
    const ok = res.status === 200 && !!jp && jp.doc.datePosted === "2026-12-09" &&
      jp.doc.validThrough === expectedDeadline && /Z$/.test(jp.doc.validThrough) &&
      !/\+00:00$/.test(jp.doc.validThrough) &&
      jp.doc.validThrough !== expectedClamp &&
      evalIso.payload.jobs[0].valid_until === expectedClamp &&
      evalIso.payload.jobs[0].valid_until.endsWith("Z") &&
      resOff.status === 200 && !!jpOff &&
      jpOff.doc.validThrough === expectedOffDeadline && jpOff.doc.validThrough.endsWith("Z") &&
      offJob.valid_until.endsWith("+08:00");
    check("F28", "detail_posted_at_iso_and_valid_through_from_employer_deadline_utc_z", ok,
      JSON.stringify({ isoPosted: jp && jp.doc.datePosted, isoValid: jp && jp.doc.validThrough,
        expectedDeadline, expectedClamp, projected: evalIso.payload.jobs[0] && evalIso.payload.jobs[0].valid_until,
        offValid: jpOff && jpOff.doc.validThrough, expectedOffDeadline, offInput: offJob.valid_until }));
  }

  // F29: fail-closed zero JobPosting for ambiguous / unknown /
  // restricted_time_zones / incomplete not_stated residence data.
  {
    const cases = [
      ["ambiguous", { residence_parse_status: "ambiguous", residence_scope: "listed_states", residence_rule: "restricted_states", allowed_residence_state_codes: ["TX"] }],
      ["unknown", { residence_parse_status: "parsed", residence_scope: "unknown", residence_rule: "restricted_states", allowed_residence_state_codes: ["TX"] }],
      ["restricted_time_zones", { residence_parse_status: "parsed", residence_scope: "listed_states", residence_rule: "restricted_time_zones", allowed_residence_state_codes: ["TX"] }],
      ["not_stated_rule_mismatch", { residence_parse_status: "not_stated", residence_scope: "not_stated", residence_rule: "required_in_state", allowed_residence_state_codes: [] }],
    ];
    let allOk = true;
    const details = [];
    let seq = 0;
    for (const [label, over] of cases) {
      seq++;
      const j = baseJob(Object.assign({
        employer_id: "zeroemp", source_job_id: "90" + seq, title: "Zero JP RN " + label,
        employer_name: "Zero Health", role_family: "utilization_review",
        canonical_url: "https://jobs.zeroemp.example/90" + seq + "/x/",
        apply_url: "https://jobs.zeroemp.example/90" + seq + "/apply",
        last_verified_at: iso(okNow), valid_until: iso(okNow + 48 * H),
      }, over));
      const snapObj = snapshot([j], { generated_at: iso(okNow) });
      const res = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(j), kvFor(JSON.stringify(snapObj)), makeAssets(DETAIL_SHELL)));
      const html = await res.text();
      const good = res.status === 200 &&
        html.includes('<article class="job-detail" data-job-detail') &&
        !html.includes("data-ssr-jobposting") && !html.includes("JobPosting") &&
        /^public, max-age=\d+, must-revalidate$/.test(res.headers.get("Cache-Control") || "");
      if (!good) allOk = false;
      details.push({ label, status: res.status, jp: /data-ssr-jobposting/.test(html), hasJpText: html.includes("JobPosting") });
    }
    const unknownStatusFn = fn.applicantLocationRequirement({ residence_parse_status: "unknown", residence_scope: "listed_states", residence_rule: "restricted_states", allowed_residence_state_codes: ["TX"] }) === null;
    const ambiguousFn = fn.applicantLocationRequirement({ residence_parse_status: "ambiguous", residence_scope: "listed_states", residence_rule: "restricted_states", allowed_residence_state_codes: ["TX"] }) === null;
    const tzFn = fn.applicantLocationRequirement({ residence_parse_status: "parsed", residence_scope: "listed_states", residence_rule: "restricted_time_zones", allowed_residence_state_codes: ["TX"] }) === null;
    check("F29", "detail_zero_jobposting_for_ambiguous_unknown_timezone", allOk && unknownStatusFn && ambiguousFn && tzFn, JSON.stringify({ details, unknownStatusFn, ambiguousFn, tzFn }));
  }

  // F30: 410 Gone for valid slug that is absent, revoked, or expired; 503 when
  // the snapshot feed is unavailable.
  {
    const details = [];
    let allOk = true;
    // absent slug
    {
      const res = await jobDetail.onRequest(detailCtx("/jobs/remote-rn/job/acme--999/", okKv, makeAssets(DETAIL_SHELL)));
      const html = await res.text();
      const good = res.status === 410 && res.headers.get("Cache-Control") === "no-store" &&
        res.headers.get("X-Robots-Tag") === "noindex, follow" &&
        res.headers.get("X-CompactIndex-SSR") === "gone" &&
        html.includes('<meta name="robots" content="noindex, follow">') &&
        html.includes("This job posting is no longer available") &&
        html.includes('href="/jobs/remote-rn/"') &&
        html.includes('href="/tools/checker/?compact=nlc"') &&
        !html.includes("JobPosting") && !html.includes("data-ssr-jobposting") &&
        html.includes('<link rel="canonical" href="https://compactindex.com/jobs/remote-rn/">');
      if (!good) allOk = false;
      details.push({ label: "absent", status: res.status, cc: res.headers.get("Cache-Control"), x: res.headers.get("X-CompactIndex-SSR") });
    }
    // revoked
    {
      const revokedSnap = snapshot(okJobs, { generated_at: iso(okNow), revoked_job_keys: ["centene:1676761"] });
      const res = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(jUtil1), kvFor(JSON.stringify(revokedSnap)), makeAssets(DETAIL_SHELL)));
      const html = await res.text();
      const good = res.status === 410 && res.headers.get("Cache-Control") === "no-store" &&
        res.headers.get("X-Robots-Tag") === "noindex, follow" &&
        !html.includes("data-ssr-jobposting") && !html.includes("JobPosting");
      if (!good) allOk = false;
      details.push({ label: "revoked", status: res.status });
    }
    // expired valid_until inside a fresh snapshot
    {
      const expiredJob = baseJob({
        last_verified_at: iso(okNow - 2 * H), valid_until: iso(okNow - 1 * H),
        employer_id: "expemp", source_job_id: "777",
        canonical_url: "https://jobs.expemp.example/777/x/",
        apply_url: "https://jobs.expemp.example/777/apply",
      });
      const expSnap = snapshot([expiredJob], { generated_at: iso(okNow) });
      const res = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(expiredJob), kvFor(JSON.stringify(expSnap)), makeAssets(DETAIL_SHELL)));
      const html = await res.text();
      const good = res.status === 410 && !html.includes("data-ssr-jobposting");
      if (!good) allOk = false;
      details.push({ label: "expired_job", status: res.status });
    }
    // missing snapshot -> 503 unavailable (temporary: no noindex, retry-after)
    {
      const res = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(jUtil1), kvFor(null), makeAssets(DETAIL_SHELL)));
      const html = await res.text();
      const good = res.status === 503 && res.headers.get("Cache-Control") === "no-store" &&
        res.headers.get("X-Robots-Tag") === null &&
        res.headers.get("Retry-After") === "300" &&
        !/<meta name="robots"/.test(html) &&
        res.headers.get("X-CompactIndex-SSR") === "unavailable" &&
        html.includes("Job listings are temporarily unavailable") &&
        html.includes('href="/jobs/remote-rn/"') &&
        html.includes('href="/tools/checker/?compact=nlc"') &&
        !html.includes("JobPosting") && !html.includes("data-ssr-jobposting");
      if (!good) allOk = false;
      details.push({ label: "unavailable_503", status: res.status, x: res.headers.get("X-CompactIndex-SSR"),
        robots: res.headers.get("X-Robots-Tag"), retry: res.headers.get("Retry-After") });
    }
    check("F30", "detail_410_absent_revoked_expired_and_503_unavailable", allOk, JSON.stringify(details));
  }

  // F31: malformed / missing slug -> 404 no-store + noindex, follow, zero JP
  {
    const badPaths = [
      "/jobs/remote-rn/job/",
      "/jobs/remote-rn/job/not-a-slug/",
      "/jobs/remote-rn/job/acme--/",
      "/jobs/remote-rn/job/Centene--1676761/",
      "/jobs/remote-rn/job/acme--1/extra/",
    ];
    let allOk = true;
    const details = [];
    for (const p of badPaths) {
      const res = await jobDetail.onRequest(detailCtx(p, okKv, makeAssets(DETAIL_SHELL)));
      const html = await res.text();
      const good = res.status === 404 && res.headers.get("Cache-Control") === "no-store" &&
        res.headers.get("X-Robots-Tag") === "noindex, follow" &&
        res.headers.get("X-CompactIndex-SSR") === "not-found" &&
        html.includes('<meta name="robots" content="noindex, follow">') &&
        html.includes("Job not found") &&
        html.includes('href="/jobs/remote-rn/"') &&
        html.includes('href="/tools/checker/?compact=nlc"') &&
        !html.includes("JobPosting") && !html.includes("data-ssr-jobposting");
      if (!good) allOk = false;
      details.push({ p, status: res.status, x: res.headers.get("X-CompactIndex-SSR") });
    }
    check("F31", "detail_invalid_slug_404_no_store_noindex", allOk, JSON.stringify(details));
  }

  // F32: missing trailing slash -> 308 to canonical URL, preserving query
  {
    const slug = fn.jobSlug(jUtil1);
    const r1 = await jobDetail.onRequest(detailCtx("/jobs/remote-rn/job/" + slug, okKv, makeAssets(DETAIL_SHELL)));
    const r2 = await jobDetail.onRequest(detailCtx("/jobs/remote-rn/job/" + slug + "?utm=1", okKv, makeAssets(DETAIL_SHELL)));
    const ok = r1.status === 308 &&
      r1.headers.get("Location") === "/jobs/remote-rn/job/" + slug + "/" &&
      r1.headers.get("Cache-Control") === "no-store" &&
      r1.headers.get("X-Robots-Tag") === "noindex, follow" &&
      r2.status === 308 &&
      r2.headers.get("Location") === "/jobs/remote-rn/job/" + slug + "/?utm=1" &&
      r2.headers.get("Cache-Control") === "no-store";
    check("F32", "detail_missing_trailing_slash_308_preserves_query", ok,
      JSON.stringify({ s1: r1.status, l1: r1.headers.get("Location"), s2: r2.status, l2: r2.headers.get("Location") }));
  }

  // F33: detail non-GET/HEAD 405 and HEAD 200/410 empty body
  {
    const pathOk = fn.jobDetailPath(jUtil1);
    const m1 = await jobDetail.onRequest(detailCtx(pathOk, okKv, makeAssets(DETAIL_SHELL), "POST"));
    const m2 = await jobDetail.onRequest(detailCtx(pathOk, okKv, makeAssets(DETAIL_SHELL), "DELETE"));
    const headOk = await jobDetail.onRequest(detailCtx(pathOk, okKv, makeAssets(DETAIL_SHELL), "HEAD"));
    const headText = await headOk.text();
    const headGone = await jobDetail.onRequest(detailCtx("/jobs/remote-rn/job/acme--999/", okKv, makeAssets(DETAIL_SHELL), "HEAD"));
    const headGoneText = await headGone.text();
    const ok = [m1, m2].every((r) => r.status === 405 &&
        (r.headers.get("Allow") || "").includes("GET") && (r.headers.get("Allow") || "").includes("HEAD") &&
        r.headers.get("Cache-Control") === "no-store" && hasSecurityHeaders(r)) &&
      headOk.status === 200 && headText === "" &&
      hasSecurityHeaders(headOk) &&
      headOk.headers.get("X-CompactIndex-SSR") === "job" &&
      /text\/html; charset=utf-8/i.test(headOk.headers.get("Content-Type") || "") &&
      headGone.status === 410 && headGoneText === "" &&
      headGone.headers.get("Cache-Control") === "no-store";
    check("F33", "detail_405_methods_and_head_empty_bodies", ok,
      JSON.stringify({ post: m1.status, del: m2.status, head: headOk.status, headLen: headText.length, gone: headGone.status }));
  }

  // F34: dynamic jobs sitemap lists only valid jobs; empty/failing -> empty urlset no-store
  {
    const smCtx = (kv, method) => ({
      request: new Request("https://compactindex.com/jobs/remote-rn/sitemap.xml", method ? { method } : undefined),
      env: kv ? { JOBS_SNAPSHOT: kv } : {},
    });
    const res = await jobSitemap.onRequest(smCtx(okKv, "GET"));
    const xml = await res.text();
    const locs = [...xml.matchAll(/<loc>([^<]+)<\/loc>/g)].map((m) => m[1]);
    const expectLocs = okJobs.map((j) => "https://compactindex.com" + fn.jobDetailPath(j)).sort();
    const lastmodExpected = new Date(okNow).toISOString().slice(0, 10);
    const cc = res.headers.get("Cache-Control") || "";
    const okValid = res.status === 200 &&
      /application\/xml; charset=utf-8/i.test(res.headers.get("Content-Type") || "") &&
      /^public, max-age=\d+, must-revalidate$/.test(cc) &&
      res.headers.get("X-Content-Type-Options") === "nosniff" &&
      xml.startsWith('<?xml version="1.0" encoding="UTF-8"?>') &&
      xml.includes('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">') &&
      JSON.stringify(locs) === JSON.stringify(expectLocs) &&
      (xml.match(/<url>/g) || []).length === 4 &&
      (xml.match(new RegExp("<lastmod>" + lastmodExpected + "</lastmod>", "g")) || []).length === 4 &&
      !xml.includes("JobPosting");
    const revokedSnap = snapshot(okJobs, { generated_at: iso(okNow), revoked_job_keys: ["centene:1676761"] });
    const resRev = await jobSitemap.onRequest(smCtx(kvFor(JSON.stringify(revokedSnap)), "GET"));
    const xmlRev = await resRev.text();
    const revGood = resRev.status === 200 &&
      xmlRev.includes("centene--1676761") === false &&
      (xmlRev.match(/<loc>/g) || []).length === 3;
    let emptyOk = true;
    const emptyDetails = [];
    for (const [label, kv] of [
      ["missing", kvFor(null)],
      ["empty", kvFor(JSON.stringify(snapshot([], { generated_at: iso(okNow) })))],
      ["stale", kvFor(JSON.stringify(snapshot(okJobs, { generated_at: iso(okNow - 49 * H) })))],
    ]) {
      const r = await jobSitemap.onRequest(smCtx(kv, "GET"));
      const x = await r.text();
      const good = r.status === 200 && r.headers.get("Cache-Control") === "no-store" &&
        x.includes('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>') &&
        !x.includes("<loc>");
      if (!good) emptyOk = false;
      emptyDetails.push({ label, status: r.status, cc: r.headers.get("Cache-Control") });
    }
    const headRes = await jobSitemap.onRequest(smCtx(okKv, "HEAD"));
    const headBody = await headRes.text();
    const postRes = await jobSitemap.onRequest(smCtx(okKv, "POST"));
    const okAll = okValid && revGood && emptyOk &&
      headRes.status === 200 && headBody === "" &&
      postRes.status === 405 && (postRes.headers.get("Allow") || "").includes("GET") &&
      postRes.headers.get("Cache-Control") === "no-store";
    check("F34", "jobs_sitemap_valid_empty_revoked_head_and_methods", okAll,
      JSON.stringify({ valid: okValid, locs, lastmodExpected, revGood, emptyOk, emptyDetails,
        head: headRes.status, post: postRes.status }));
  }

  // F35: evaluateSnapshot TTL expiry (503), millisecond valid_until comparison,
  // and fetchShell non-2xx fallback forcing no-store.
  {
    const stale = fn.evaluateSnapshot(snapshot([job()], { generated_at: iso(T0 - 49 * H) }), T0);
    const staleStillValid = fn.evaluateSnapshot(snapshot([job()], { generated_at: iso(T0 - 48 * H) }), T0);
    const msJob = job({ last_verified_at: iso(T0), valid_until: new Date(T0 + 500).toISOString() });
    const at499 = fn.evaluateSnapshot(snap([msJob]), T0 + 499);
    const at500 = fn.evaluateSnapshot(snap([msJob]), T0 + 500);
    const ttlEdge = fn.evaluateSnapshot(snap([job({ last_verified_at: iso(T0), valid_until: new Date(T0 + 48 * H - 500).toISOString() })]), T0 + 1000);
    const evalOk = stale.httpStatus === 503 && stale.cacheControl === "no-store" &&
      stale.payload.status === "unavailable" && stale.payload.jobs.length === 0 &&
      stale.filtered.some((x) => x.reason === "snapshot_generated_at_expired") &&
      staleStillValid.httpStatus === 200 &&
      at499.httpStatus === 200 && at499.payload.total === 1 &&
      at500.httpStatus === 200 && at500.payload.total === 0 &&
      ttlEdge.httpStatus === 200 && ttlEdge.payload.total === 1 &&
      ttlEdge.payload.jobs[0].valid_until === isoSeconds(T0 + 48 * H - 500);
    // fetchShell only accepts 2xx: 404 / 500 / throw fall back to minimal shells with no-store
    const notFoundAssets = makeAssetsWith(() => new Response("missing", { status: 404 }));
    const hubRes404 = await ssr.hub.onRequest(ssrContext("hub", okKv, notFoundAssets));
    const hubHtml404 = await hubRes404.text();
    const detailRes500 = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(jUtil1), okKv,
      makeAssetsWith(() => new Response("boom", { status: 500 })), "GET"));
    const detailHtml500 = await detailRes500.text();
    const detailResThrow = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(jUtil1), okKv,
      makeAssetsWith(() => { throw new Error("assets down"); }), "GET"));
    const detailHtmlThrow = await detailResThrow.text();
    const shellOk = hubRes404.status === 200 && hubRes404.headers.get("X-CompactIndex-SSR") === "live" &&
      hubRes404.headers.get("Cache-Control") === "no-store" &&
      countCards(hubHtml404) === 4 && hubHtml404.includes("data-ssr-itemlist") &&
      !hubHtml404.includes("JobPosting") &&
      detailRes500.status === 200 && detailRes500.headers.get("Cache-Control") === "no-store" &&
      detailRes500.headers.get("X-CompactIndex-SSR") === "job" &&
      detailHtml500.includes('class="job-detail"') && detailHtml500.includes("data-ssr-jobposting") &&
      detailResThrow.status === 200 && detailResThrow.headers.get("Cache-Control") === "no-store" &&
      detailHtmlThrow.includes("data-ssr-jobposting");
    check("F35", "snapshot_ttl_503_ms_validity_and_fetchshell_non2xx_no_store", evalOk && shellOk,
      JSON.stringify({ stale: stale.httpStatus, staleReason: stale.filtered, staleAtBoundary: staleStillValid.httpStatus,
        at499: at499.payload.total, at500: at500.payload.total, ttlEdge: ttlEdge.payload.jobs[0] && ttlEdge.payload.jobs[0].valid_until,
        hub404: { s: hubRes404.status, cc: hubRes404.headers.get("Cache-Control"), cards: countCards(hubHtml404) },
        d500: { s: detailRes500.status, cc: detailRes500.headers.get("Cache-Control") },
        dThrow: { s: detailResThrow.status, cc: detailResThrow.headers.get("Cache-Control") } }));
  }

  // F36: shared jobSlug / residenceSummary parity between edge and client
  {
    const slugCases = [
      { employer_id: "Centene Health", source_job_id: "JR 123" },
      { employer_id: "  Acme__Corp ", source_job_id: "A--B" },
      { employer_id: "Optum", source_job_id: "554433" },
    ];
    let slugOk = true;
    const slugDetails = [];
    for (const c of slugCases) {
      const e = fn.jobSlug(c), cl = rnClient.jobSlug(c);
      const ep = fn.jobDetailPath(c), cp = rnClient.jobDetailPath(c);
      if (e !== cl || ep !== cp || fn.jobDetailUrl(c) !== "https://compactindex.com" + ep) slugOk = false;
      slugDetails.push({ e, cl, ep });
    }
    const rsCases = [
      ["restricted_time_zones", { residence_rule: "restricted_time_zones", residence_parse_status: "not_stated", residence_scope: "not_stated" }, "Restricted by time zone \u2014 confirm with employer"],
      ["required_in_state", { residence_rule: "required_in_state", residence_scope: "listed_states", residence_parse_status: "parsed", allowed_residence_state_codes: ["TX", "CA"], residence_restrictions_text: "Must reside in Texas or California" }, "Must live in: TX, CA \u2014 Must reside in Texas or California (not all of TX, CA)"],
      ["restricted_states", { residence_rule: "restricted_states", residence_scope: "listed_states", residence_parse_status: "parsed", allowed_residence_state_codes: ["CA", "NV"] }, "Restricted to: CA, NV"],
      ["restricted_to_posting_locations", { residence_rule: "restricted_to_posting_locations", residence_scope: "listed_states", residence_parse_status: "parsed", allowed_residence_state_codes: ["GA", "IN"], residence_restrictions_text: "within commuting distance" }, "Near posted locations: GA, IN \u2014 within commuting distance (not all of GA, IN)"],
      ["all_us_except", { residence_rule: "restricted_states", residence_scope: "all_us_except", residence_parse_status: "parsed", excluded_residence_state_codes: ["NY"] }, "All states except NY"],
      ["nlc_states", { residence_rule: "restricted_states", residence_scope: "nlc_states", residence_parse_status: "parsed" }, "Must live in an active NLC state"],
      ["not_stated", { residence_rule: "not_stated", residence_scope: "not_stated", residence_parse_status: "not_stated" }, "Not stated"],
      ["ambiguous", { residence_rule: "required_in_state", residence_scope: "listed_states", residence_parse_status: "ambiguous" }, "Wording unclear \u2014 confirm with employer"],
    ];
    let rsOk = true;
    const rsDetails = [];
    for (const [label, js, expect] of rsCases) {
      const e = fn.residenceSummary(js), cl = rnClient.residenceSummary(js);
      if (e !== expect || cl !== expect) rsOk = false;
      rsDetails.push({ label, e, cl });
    }
    check("F36", "job_slug_and_residence_summary_edge_client_parity", slugOk && rsOk,
      JSON.stringify({ slugDetails, rsDetails: rsDetails.filter((x) => !x.e) }));
  }

  // ---------------------------------------------------------------------
  // Wave 2 rework: detail 503 semantics + edge boundary regressions (F37-F45)
  // ---------------------------------------------------------------------
  // F37: degraded snapshot + missing slug -> 503 (never 410), no noindex, Retry-After
  {
    const degSnap = snapshot([jUtil1], { status: "degraded", generated_at: iso(okNow) });
    const res = await jobDetail.onRequest(detailCtx("/jobs/remote-rn/job/acme--999/",
      kvFor(JSON.stringify(degSnap)), makeAssets(DETAIL_SHELL)));
    const html = await res.text();
    const okDeg = res.status === 503 &&
      res.headers.get("Cache-Control") === "no-store" &&
      res.headers.get("Retry-After") === "300" &&
      res.headers.get("X-Robots-Tag") === null &&
      res.headers.get("X-CompactIndex-SSR") === "unavailable" &&
      !/<meta name="robots"/.test(html) &&
      !html.includes("JobPosting") && !html.includes("data-ssr-jobposting");
    // A job that is still valid inside a degraded snapshot keeps rendering 200.
    const okJob = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(jUtil1),
      kvFor(JSON.stringify(degSnap)), makeAssets(DETAIL_SHELL)));
    const okJobHtml = await okJob.text();
    const okValid = okJob.status === 200 && okJobHtml.includes("data-ssr-jobposting");
    check("F37", "degraded_snapshot_missing_slug_503_no_noindex_retry_after", okDeg && okValid,
      JSON.stringify({ status: res.status, robots: res.headers.get("X-Robots-Tag"),
        retry: res.headers.get("Retry-After"), ssr: res.headers.get("X-CompactIndex-SSR"),
        htmlRobots: /<meta name="robots"/.test(html), validInDegraded: okJob.status }));
  }

  // F38 (Wave 1 #11): TTL-only expiry (expires_at empty, sync lag, employer
  // deadline not reached) -> 503; an employer deadline (expires_at) or an
  // earlier valid_until -> 410 even if the 48h TTL also passed.
  {
    const ttlOnly = baseJob({
      employer_id: "ttlemp", source_job_id: "7001", title: "TTL Sync Lag RN",
      employer_name: "Ttl Health", role_family: "utilization_review",
      canonical_url: "https://jobs.ttlemp.example/7001/x/",
      apply_url: "https://jobs.ttlemp.example/7001/apply",
      last_verified_at: iso(okNow - 48 * H - 1000),
      valid_until: iso(okNow + 24 * H),
      expires_at: "",
    });
    const ttlSnap = snapshot([ttlOnly], { generated_at: iso(okNow - 1000) });
    const evalTtl = fn.evaluateSnapshot(ttlSnap, okNow);
    const res = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(ttlOnly),
      kvFor(JSON.stringify(ttlSnap)), makeAssets(DETAIL_SHELL)));
    const html = await res.text();
    const okTtl = res.status === 503 &&
      res.headers.get("Cache-Control") === "no-store" &&
      res.headers.get("Retry-After") === "300" &&
      res.headers.get("X-Robots-Tag") === null &&
      res.headers.get("X-CompactIndex-SSR") === "unavailable" &&
      !/<meta name="robots"/.test(html) &&
      evalTtl.filtered.some((f) => f.reason === "expired_ttl");

    const pastDeadline = baseJob({
      employer_id: "goneemp", source_job_id: "7002", title: "Past Deadline RN",
      employer_name: "Gone Health", role_family: "utilization_review",
      canonical_url: "https://jobs.goneemp.example/7002/x/",
      apply_url: "https://jobs.goneemp.example/7002/apply",
      last_verified_at: iso(okNow - 49 * H),
      valid_until: iso(okNow - 1 * H),
      expires_at: iso(okNow - 1 * H),
    });
    const bothSnap = snapshot([pastDeadline], { generated_at: iso(okNow - 1000) });
    const evalBoth = fn.evaluateSnapshot(bothSnap, okNow);
    const resGone = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(pastDeadline),
      kvFor(JSON.stringify(bothSnap)), makeAssets(DETAIL_SHELL)));
    const okGone = resGone.status === 410 &&
      resGone.headers.get("X-Robots-Tag") === "noindex, follow" &&
      evalBoth.filtered.some((f) => f.reason === "expired_valid_until");
    check("F38", "expired_ttl_only_503_but_past_deadline_410", okTtl && okGone,
      JSON.stringify({ ttlStatus: res.status, ttlReason: evalTtl.filtered, goneStatus: resGone.status,
        goneReason: evalBoth.filtered }));
  }

  // F39: jobSlug length alignment (<= 200) and slug collision fail-closed
  {
    const longEmployer = "e".repeat(150);
    const longSource = "s".repeat(60);
    const tooLong = { employer_id: longEmployer, source_job_id: longSource };
    const lenOk = fn.jobSlug(tooLong) === "" &&
      fn.jobDetailPath(tooLong) === "" &&
      fn.jobDetailUrl(tooLong) === "" &&
      fn.isValidJobSlug("a".repeat(100) + "--" + "b".repeat(98)) === true &&
      fn.isValidJobSlug("a".repeat(100) + "--" + "b".repeat(99)) === false &&
      fn.jobDetailPath("../x") === "" &&
      fn.isValidJobSlug("../x") === false;
    const a = baseJob({ employer_id: "collide", source_job_id: "JR_123" });
    const b = baseJob({
      employer_id: "collide", source_job_id: "JR-123",
      canonical_url: "https://jobs.centene.com/us/en/jobs/JR-123/x/",
      apply_url: "https://centene.wd5.myworkdayjobs.com/Centene_External/job/x_JR-123/apply",
    });
    const slam = fn.evaluateSnapshot(snap([a, b], { generated_at: iso(okNow) }), okNow);
    const dupOk = slam.httpStatus === 503 &&
      slam.payload.status === "unavailable" &&
      slam.filtered.some((f) => f.reason === "duplicate_job_slug");
    const realCollide = fn.jobSlug(a) === fn.jobSlug(b) && fn.jobSlug(a) !== "";
    check("F39", "job_slug_length_aligned_and_collision_fail_closed", lenOk && dupOk && realCollide,
      JSON.stringify({ len: fn.jobSlug({ employer_id: "a", source_job_id: "b".repeat(210) }),
        lenOk, slam: slam.filtered, realCollide }));
  }

  // F40: buildJobsSitemapXml dedupes by loc and skips invalid slugs
  {
    const dupA = baseJob({ employer_id: "samemp", source_job_id: "AB_1" });
    const dupB = baseJob({ employer_id: "samemp", source_job_id: "AB-1" });
    const tooLongJob = baseJob({ employer_id: "x".repeat(190), source_job_id: "y".repeat(20) });
    const xml = fn.buildJobsSitemapXml([dupA, dupB, tooLongJob]);
    const locs = [...xml.matchAll(/<loc>([^<]+)<\/loc>/g)].map((m) => m[1]);
    const ok = locs.length === 1 &&
      locs[0] === "https://compactindex.com/jobs/remote-rn/job/samemp--ab-1/" &&
      (xml.match(/<url>/g) || []).length === 1;
    check("F40", "jobs_sitemap_dedupes_loc_and_skips_invalid_slugs", ok, JSON.stringify({ locs }));
  }

  // F41: applicantLocationRequirement removes excluded states and fails closed
  // on any unrecognized state code.
  {
    const base = {
      residence_parse_status: "parsed", residence_scope: "listed_states",
      residence_rule: "restricted_states",
    };
    const excluded = fn.applicantLocationRequirement(Object.assign({}, base, {
      allowed_residence_state_codes: ["TX", "CA", "NY"],
      excluded_residence_state_codes: ["CA", "NY"],
    }));
    const unknownAllowed = fn.applicantLocationRequirement(Object.assign({}, base, {
      allowed_residence_state_codes: ["TX", "ZZ"],
      excluded_residence_state_codes: [],
    }));
    const allExcluded = fn.applicantLocationRequirement(Object.assign({}, base, {
      allowed_residence_state_codes: ["TX"],
      excluded_residence_state_codes: ["TX"],
    }));
    const unknownExcluded = fn.applicantLocationRequirement(Object.assign({}, base, {
      allowed_residence_state_codes: ["TX"],
      excluded_residence_state_codes: ["??"],
    }));
    const ok = Array.isArray(excluded) && excluded.length === 1 &&
      excluded[0].name === "Texas" &&
      unknownAllowed === null && allExcluded === null && unknownExcluded === null;
    check("F41", "applicant_location_excludes_states_and_unknown_code_fail_closed", ok,
      JSON.stringify({ excluded, unknownAllowed, allExcluded, unknownExcluded }));
  }

  // F42 (Wave 1 #02): postedDate never falls back to last_verified_at.
  // Missing/unknown/invalid calendar dates return ""; the detail page still
  // returns 200 with "Posted: Not stated" and emits ZERO JobPosting JSON-LD.
  {
    const badDateJob = baseJob({
      employer_id: "dateemp", source_job_id: "8001", title: "Bad Date RN",
      employer_name: "Date Health", posted_at: "2026-02-30",
      last_verified_at: iso(okNow), valid_until: iso(okNow + 48 * H), expires_at: "",
      residence_parse_status: "not_stated", residence_scope: "not_stated", residence_rule: "not_stated",
    });
    const emptyDateJob = baseJob({
      employer_id: "dateemp2", source_job_id: "8002", title: "Empty Date RN",
      employer_name: "Date Health Two", posted_at: "",
      last_verified_at: iso(okNow), valid_until: iso(okNow + 48 * H), expires_at: "",
      residence_parse_status: "not_stated", residence_scope: "not_stated", residence_rule: "not_stated",
    });
    const direct = fn.postedDate(badDateJob);
    const directEmpty = fn.postedDate(emptyDateJob);
    const directUnknown = fn.postedDate({ posted_at: "unknown", last_verified_at: iso(okNow) });
    const directMissing = fn.postedDate({ last_verified_at: iso(okNow) });
    const directUtil2 = fn.postedDate(jUtil2);
    const isoOk = fn.postedDate({ posted_at: "2026-12-08T23:30:00-05:00", last_verified_at: iso(okNow) }) === "2026-12-09";
    const badIsoOk = fn.postedDate({ posted_at: "2026-02-30T10:00:00Z", last_verified_at: iso(okNow) }) === "";
    const snapObj = snapshot([badDateJob], { generated_at: iso(okNow) });
    const res = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(badDateJob),
      kvFor(JSON.stringify(snapObj)), makeAssets(DETAIL_SHELL)));
    const html = await res.text();
    const jp = extractJobPosting(html);
    const snapEmpty = snapshot([emptyDateJob], { generated_at: iso(okNow) });
    const resEmpty = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(emptyDateJob),
      kvFor(JSON.stringify(snapEmpty)), makeAssets(DETAIL_SHELL)));
    const htmlEmpty = await resEmpty.text();
    const jpEmpty = extractJobPosting(htmlEmpty);
    const ok = direct === "" && directEmpty === "" && directUnknown === "" && directMissing === "" &&
      directUtil2 === "" && isoOk && badIsoOk &&
      res.status === 200 && !jp && /Posted: Not stated/.test(html) &&
      resEmpty.status === 200 && !jpEmpty && /Posted: Not stated/.test(htmlEmpty);
    check("F42", "posted_date_no_fallback_invalid_missing_blank_no_jobposting", ok,
      JSON.stringify({ direct, directEmpty, directUnknown, directMissing, directUtil2, isoOk, badIsoOk,
        status: res.status, statusEmpty: resEmpty.status,
        hasJp: !!jp, hasJpEmpty: !!jpEmpty }));
  }

  // F46 (Wave 1 #11): production-shape valid_until === last_verified_at + 48h
  // decouples the employer deadline (expires_at -> 410) from the 48h
  // verification TTL (expired_ttl -> 503 + Retry-After: 300, no noindex).
  {
    const baseLv = Date.parse("2026-12-27T00:00:00Z");
    const ttlClock = baseLv + 48 * H + 1000; // just past lv + 48h (2026-12-29T00:00:01Z)
    const expClock = Date.parse("2026-12-30T00:00:00Z") + 1000; // just past expires_at
    function prodJob(id, expires) {
      return baseJob({
        employer_id: "wave1" + id,
        source_job_id: id,
        title: "Production Shape RN " + id,
        employer_name: "Wave One Health " + id,
        role_family: "case_management",
        canonical_url: "https://jobs.wave1.example/" + id + "/x/",
        apply_url: "https://jobs.wave1.example/" + id + "/apply",
        posted_at: "2026-12-10",
        travel: "About 5% travel",
        last_verified_at: iso(baseLv),
        valid_until: iso(baseLv + 48 * H),
        expires_at: expires,
        residence_parse_status: "parsed", residence_scope: "listed_states",
        residence_rule: "restricted_states", allowed_residence_state_codes: ["TX"],
        excluded_residence_state_codes: [],
      });
    }
    async function detailAt(clockMs, jobObj, snapObj) {
      const realNow = Date.now;
      Date.now = () => clockMs;
      try {
        const res = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(jobObj),
          kvFor(JSON.stringify(snapObj)), makeAssets(DETAIL_SHELL)));
        const html = await res.text();
        return {
          status: res.status,
          retry: res.headers.get("Retry-After"),
          robots: res.headers.get("X-Robots-Tag"),
          ssr: res.headers.get("X-CompactIndex-SSR"),
          html: html,
        };
      } finally {
        Date.now = realNow;
      }
    }
    const jobNoExp = prodJob("4601", "");
    const jobWithExp = prodJob("4602", "2026-12-30");
    const freshSnapA = snapshot([jobNoExp], { generated_at: iso(baseLv + 24 * H) });
    const freshSnapB = snapshot([jobWithExp], { generated_at: iso(baseLv + 24 * H) });
    const evalTtlA = fn.evaluateSnapshot(freshSnapA, ttlClock);
    const evalTtlB = fn.evaluateSnapshot(freshSnapB, ttlClock);
    const ttlOkA = evalTtlA.payload.total === 0 && evalTtlA.filtered.some((f) => f.reason === "expired_ttl");
    const ttlOkB = evalTtlB.payload.total === 0 && evalTtlB.filtered.some((f) => f.reason === "expired_ttl");
    const dA = await detailAt(ttlClock, jobNoExp, freshSnapA);
    const dB = await detailAt(ttlClock, jobWithExp, freshSnapB);
    const ttl503A = dA.status === 503 && dA.retry === "300" && dA.robots === null &&
      dA.ssr === "unavailable" && !/<meta name="robots"/.test(dA.html);
    const ttl503B = dB.status === 503 && dB.retry === "300" && dB.robots === null &&
      dB.ssr === "unavailable" && !/<meta name="robots"/.test(dB.html);
    // Dial the clock past expires_at: now the date-only employer deadline wins
    // -> expired_valid_until, detail 410 + noindex, follow.
    const lateSnapB = snapshot([jobWithExp], { generated_at: iso(Date.parse("2026-12-29T12:00:00Z")) });
    const evalExpB = fn.evaluateSnapshot(lateSnapB, expClock);
    const expOk = evalExpB.payload.total === 0 &&
      evalExpB.filtered.some((f) => f.reason === "expired_valid_until");
    const dExpB = await detailAt(expClock, jobWithExp, lateSnapB);
    const gone410 = dExpB.status === 410 && dExpB.robots === "noindex, follow" &&
      /<meta name="robots" content="noindex, follow">/.test(dExpB.html) &&
      !dExpB.html.includes("data-ssr-jobposting");
    // Date-only expires_at is 00:00:00Z: one ms before is still alive at the
    // deadline level (TTL already passed here, so it is 503, never 410).
    const preExpSnap = snapshot([jobWithExp], { generated_at: iso(Date.parse("2026-12-29T00:00:00Z")) });
    const preExp = fn.evaluateSnapshot(preExpSnap, Date.parse("2026-12-30T00:00:00Z") - 1);
    const preExpOk = preExp.payload.total === 0 && preExp.filtered.some((f) => f.reason === "expired_ttl") &&
      !preExp.filtered.some((f) => f.reason === "expired_valid_until");
    // Alive detail page discloses Travel and Posted like the list expansion.
    const aliveSnap = snapshot([jobWithExp], { generated_at: iso(baseLv + 23 * H) });
    const dAlive = await detailAt(baseLv + 24 * H, jobWithExp, aliveSnap);
    const aliveJp = extractJobPosting(dAlive.html);
    const aliveOk = dAlive.status === 200 && dAlive.html.includes("Travel: About 5% travel") &&
      dAlive.html.includes("Posted: 2026-12-10") && dAlive.html.includes("data-ssr-jobposting") &&
      !!aliveJp && aliveJp.doc.validThrough === "2026-12-30T00:00:00Z";
    const ok = ttlOkA && ttlOkB && ttl503A && ttl503B && expOk && gone410 && preExpOk && aliveOk;
    check("F46", "expires_at_410_decoupled_from_48h_ttl_503_retry_after_no_noindex", ok,
      JSON.stringify({ ttlOkA, ttlOkB, ttl503A, ttl503B, expOk, gone410, preExpOk, aliveOk,
        evalTtlA: evalTtlA.filtered, evalTtlB: evalTtlB.filtered,
        evalExpB: evalExpB.filtered, preExp: preExp.filtered,
        dA: { s: dA.status, retry: dA.retry, robots: dA.robots },
        dB: { s: dB.status, retry: dB.retry, robots: dB.robots },
        dExpB: { s: dExpB.status, robots: dExpB.robots },
        dAlive: { s: dAlive.status, travel: /Travel: [^<]*/.exec(dAlive.html) } }));
  }

  // F43: fetchShell rejects 3xx (redirects are not a real shell) and forces no-store
  {
    const assets3xx = makeAssetsWith(() => new Response("moved", {
      status: 302, headers: { Location: "/elsewhere" },
    }));
    const hubRes = await ssr.hub.onRequest(ssrContext("hub", okKv, assets3xx));
    const hubHtml3 = await hubRes.text();
    const detailRes = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(jUtil1), okKv, assets3xx));
    const detailHtml3 = await detailRes.text();
    const ok = hubRes.status === 200 &&
      hubRes.headers.get("Cache-Control") === "no-store" &&
      hubRes.headers.get("X-CompactIndex-SSR") === "live" &&
      countCards(hubHtml3) === 4 &&
      !hubHtml3.includes('data-jobs-role-nav') &&
      detailRes.status === 200 &&
      detailRes.headers.get("Cache-Control") === "no-store" &&
      detailRes.headers.get("X-CompactIndex-SSR") === "job" &&
      detailHtml3.includes("data-ssr-jobposting") &&
      !detailHtml3.includes('href="/assets/site.css"');
    check("F43", "fetchshell_3xx_falls_back_to_minimal_shell_no_store", ok,
      JSON.stringify({ hub: { s: hubRes.status, cc: hubRes.headers.get("Cache-Control"), cards: countCards(hubHtml3) },
        detail: { s: detailRes.status, cc: detailRes.headers.get("Cache-Control") } }));
  }

  // F44: rendered detail/error pages carry exactly one .wrap.jobs-wrap and the
  // real built _job-shell.html (when present) has none of its own.
  {
    const res = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(jUtil1), okKv, makeAssets(DETAIL_SHELL)));
    const html = await res.text();
    const errRes = await jobDetail.onRequest(detailCtx("/jobs/remote-rn/job/acme--999/", okKv, makeAssets(DETAIL_SHELL)));
    const errHtml = await errRes.text();
    const countWraps = (h) => (h.match(/class="wrap jobs-wrap"/g) || []).length;
    let realShellOk = true;
    let realInfo = "missing";
    const realShellPath = path.join(ROOT, "site", "dist", "jobs", "remote-rn", "_job-shell.html");
    if (fs.existsSync(realShellPath)) {
      const realShell = fs.readFileSync(realShellPath, "utf8");
      const shellWraps = countWraps(realShell);
      const realRes = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(jUtil1), okKv, makeAssets(realShell)));
      const realHtml = await realRes.text();
      realShellOk = shellWraps === 0 && realRes.status === 200 && countWraps(realHtml) === 1;
      realInfo = JSON.stringify({ shellWraps, renderedWraps: countWraps(realHtml), status: realRes.status });
    }
    const ok = countWraps(html) === 1 && countWraps(errHtml) === 1 && realShellOk;
    check("F44", "single_wrap_jobs_wrap_rendered_and_real_shell_has_no_extra_wrapper", ok,
      JSON.stringify({ detailWraps: countWraps(html), errWraps: countWraps(errHtml), realInfo }));
  }

  // F45: full-corpus post-evaluation consistency (real snapshot when available):
  // no valid job has an invalid/colliding slug and every detail URL is <= 200.
  {
    const corpusPath = path.join(ROOT, "data", "jobs", "published", "remote-rn.json");
    let corpusOk = true;
    let info = {};
    if (fs.existsSync(corpusPath)) {
      const rawSnap = JSON.parse(fs.readFileSync(corpusPath, "utf8"));
      const fresh = Date.now();
      rawSnap.generated_at = iso(fresh);
      rawSnap.published_at = iso(fresh);
      rawSnap.synced_at = iso(fresh);
      rawSnap.schema = "compactindex.jobs.public_sync.v1";
      rawSnap.revoked_job_keys = Array.isArray(rawSnap.revoked_job_keys) ? rawSnap.revoked_job_keys : [];
      rawSnap.revocations_version = Number(rawSnap.revocations_version) || 1;
      for (const jb of rawSnap.jobs) {
        jb.last_verified_at = iso(fresh - 3600 * 1000);
        jb.valid_until = iso(fresh + 24 * H);
      }
      const corpus = fn.evaluateSnapshot(rawSnap, fresh);
      const slugs = new Set();
      let bad = 0;
      for (const jb of corpus.payload.jobs) {
        const s = fn.jobSlug(jb);
        if (!s || !fn.isValidJobSlug(s) || s.length > 200 || slugs.has(s)) bad++;
        slugs.add(s);
      }
      corpusOk = corpus.httpStatus === 200 && corpus.payload.total === rawSnap.jobs.length && bad === 0 &&
        corpus.filtered.length === 0;
      info = { total: corpus.payload.total, expected: rawSnap.jobs.length, bad, filtered: corpus.filtered.slice(0, 3) };
    }
    check("F45", "real_corpus_slugs_valid_unique_and_all_jobs_evaluated", corpusOk, JSON.stringify(info));
  }

  // F47: SSR card/detail parity for experience card summary, shift_text TZ
  // fallback, singular 1 year, and restrictive residency emphasis.
  {
    const jComplex = baseJob({
      employer_id: "hm", source_job_id: "9001", title: "Senior CM RN",
      employer_name: "Highmark Health", posted_at: "2026-12-20",
      work_timezone: "not stated",
      shift_text: "Schedule is Monday through Friday, 8:00 AM to 5:00 PM EST.",
      required_experience: "5 years in any combination of clinical, case/utilization management, and/or disease condition management experience, or provider operations and/or health insurance experience.",
      residence_rule: "required_in_state", residence_scope: "listed_states",
      residence_parse_status: "parsed", allowed_residence_state_codes: ["PA"],
      excluded_residence_state_codes: [],
    });
    const jPref = baseJob({
      employer_id: "uhg", source_job_id: "9002", title: "Care RN",
      employer_name: "UnitedHealth Group", posted_at: "2026-12-20",
      required_experience: "3+ years of clinical nursing experience, preferably in acute care, care management",
    });
    const jOne = baseJob({
      employer_id: "one", source_job_id: "9003", title: "Triage RN",
      employer_name: "One Health", posted_at: "2026-12-20",
      required_experience: "Minimum 1 year RN experience required",
    });
    const cComplex = fn.jobCardHtml(jComplex);
    const cPref = fn.jobCardHtml(jPref);
    const cOne = fn.jobCardHtml(jOne);
    const snap = snapshot([jComplex], { generated_at: iso(okNow) });
    const dRes = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(jComplex),
      kvFor(JSON.stringify(snap)), makeAssets(DETAIL_SHELL)));
    const dHtml = await dRes.text();
    const ok = cComplex.indexOf("See employer requirements") !== -1 &&
      cComplex.indexOf("Eastern Time (EST)") !== -1 &&
      cPref.indexOf("3+ years") !== -1 &&
      cOne.indexOf("1 year</dd>") !== -1 &&
      cOne.indexOf("1 years") === -1 &&
      dRes.status === 200 &&
      dHtml.indexOf("Eastern Time (EST)") !== -1 &&
      dHtml.indexOf('class="rn-res-strong"') !== -1;
    check("F47", "ssr_experience_shift_tz_and_detail_residency_parity", ok,
      JSON.stringify({ complexOk: cComplex.indexOf("See employer requirements") !== -1, tzOk: cComplex.indexOf("Eastern Time (EST)") !== -1, prefOk: cPref.indexOf("3+ years") !== -1, oneOk: cOne.indexOf("1 year</dd>") !== -1, detailStrong: dHtml.indexOf('class="rn-res-strong"') !== -1 }));
  }

  // F48 (P1-01): validThrough comes ONLY from expires_at (employer deadline):
  // date-only -> 00:00:00Z, offset timestamp -> UTC Z, missing/invalid ->
  // property omitted while the JobPosting itself is still emitted.
  {
    const mk = (sid, expires) => baseJob({
      employer_id: "vt" + sid, source_job_id: sid, title: "Deadline RN " + sid,
      employer_name: "Deadline Health", role_family: "case_management",
      canonical_url: "https://jobs.deadline.example/" + sid + "/x/",
      apply_url: "https://jobs.deadline.example/" + sid + "/apply",
      posted_at: "2026-12-08",
      last_verified_at: iso(okNow), valid_until: iso(okNow + 48 * H),
      expires_at: expires,
      residence_parse_status: "parsed", residence_scope: "us_nationwide",
      residence_rule: "restricted_states", allowed_residence_state_codes: [],
      excluded_residence_state_codes: [],
    });
    const cases = [
      ["4801", "2027-01-08", "2027-01-08T00:00:00Z"],
      ["4802", "2027-01-09T15:30:00+08:00", "2027-01-09T07:30:00Z"],
      ["4803", "", null],
      ["4804", "2027-02-30", null],
    ];
    const details = [];
    let allOk = true;
    for (const [sid, exp, want] of cases) {
      const j = mk(sid, exp);
      const s = snapshot([j], { generated_at: iso(okNow) });
      const res = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(j), kvFor(JSON.stringify(s)), makeAssets(DETAIL_SHELL)));
      const html = await res.text();
      const jp = extractJobPosting(html);
      const doc = jp && jp.doc ? jp.doc : null;
      const hasKey = !!(doc && Object.prototype.hasOwnProperty.call(doc, "validThrough"));
      const got = hasKey ? doc.validThrough : undefined;
      const good = res.status === 200 && !!doc && doc["@type"] === "JobPosting" &&
        typeof doc.url === "string" && doc.url.endsWith(fn.jobDetailPath(j)) &&
        (want === null ? (!hasKey && got === undefined) : (hasKey && got === want));
      if (!good) allOk = false;
      details.push({ sid, exp, got: got === undefined ? null : got, want });
    }
    const us = fn.applicantLocationRequirement(mk("4801", ""));
    const nationOk = !!us && us["@type"] === "Country" && us.name === "USA";
    check("F48", "valid_through_only_from_expires_at_and_omitted_when_unknown",
      allOk && nationOk, JSON.stringify({ details, nationOk }));
  }

  // F49 (P1-02): applicantLocationRequirement fail-closed matrix.
  // unknown / not_stated / restricted_time_zones -> null; parsed states ->
  // State list minus excluded; only parsed us_nationwide with no exclusions
  // may claim Country USA.
  {
    const cases = [
      ["allowed_states", {
        residence_parse_status: "parsed", residence_scope: "listed_states", residence_rule: "restricted_states",
        allowed_residence_state_codes: ["TX", "CA"], excluded_residence_state_codes: ["NY"],
      }, [{ "@type": "State", "name": "Texas" }, { "@type": "State", "name": "California" }]],
      ["allowed_minus_excluded", {
        residence_parse_status: "parsed", residence_scope: "listed_states", residence_rule: "required_in_state",
        allowed_residence_state_codes: ["TX", "CA", "NY"], excluded_residence_state_codes: ["CA", "NY"],
      }, [{ "@type": "State", "name": "Texas" }]],
      ["restricted_time_zones", {
        residence_parse_status: "parsed", residence_scope: "listed_states", residence_rule: "restricted_time_zones",
        allowed_residence_state_codes: ["TX"], excluded_residence_state_codes: [],
      }, null],
      ["not_stated", {
        residence_parse_status: "not_stated", residence_scope: "not_stated", residence_rule: "not_stated",
        allowed_residence_state_codes: [], excluded_residence_state_codes: [],
      }, null],
      ["ambiguous", {
        residence_parse_status: "ambiguous", residence_scope: "unknown", residence_rule: "restricted_states",
        allowed_residence_state_codes: ["TX"], excluded_residence_state_codes: [],
      }, null],
      ["nationwide_clean", {
        residence_parse_status: "parsed", residence_scope: "us_nationwide", residence_rule: "restricted_states",
        allowed_residence_state_codes: [], excluded_residence_state_codes: [],
      }, { "@type": "Country", "name": "USA" }],
      ["nationwide_with_exclusion", {
        residence_parse_status: "parsed", residence_scope: "us_nationwide", residence_rule: "restricted_states",
        allowed_residence_state_codes: [], excluded_residence_state_codes: ["NY"],
      }, null],
    ];
    const bad = [];
    for (const [label, job, want] of cases) {
      const got = fn.applicantLocationRequirement(job);
      if (JSON.stringify(got) !== JSON.stringify(want)) bad.push({ label, got, want });
    }
    // Detail page for not_stated residence stays 200 with readable content and
    // links but emits zero JobPosting JSON-LD.
    const nsJob = baseJob({
      employer_id: "nsemp", source_job_id: "4901", title: "Not Stated Residence RN",
      employer_name: "Ns Health", role_family: "utilization_review",
      canonical_url: "https://jobs.nsemp.example/4901/x/",
      apply_url: "https://jobs.nsemp.example/4901/apply",
      posted_at: "2026-12-08", last_verified_at: iso(okNow), valid_until: iso(okNow + 48 * H),
      expires_at: "", residence_parse_status: "not_stated", residence_scope: "not_stated",
      residence_rule: "not_stated", allowed_residence_state_codes: [], excluded_residence_state_codes: [],
    });
    const nsSnap = snapshot([nsJob], { generated_at: iso(okNow) });
    const nsRes = await jobDetail.onRequest(detailCtx(fn.jobDetailPath(nsJob), kvFor(JSON.stringify(nsSnap)), makeAssets(DETAIL_SHELL)));
    const nsHtml = await nsRes.text();
    const detailOk = nsRes.status === 200 && nsHtml.includes('<article class="job-detail"') &&
      nsHtml.includes("Not Stated Residence RN") &&
      nsHtml.includes('href="https://jobs.nsemp.example/4901/apply"') &&
      !nsHtml.includes("data-ssr-jobposting") && !nsHtml.includes("JobPosting");
    check("F49", "applicant_location_fail_closed_matrix_and_not_stated_detail_200_no_jobposting",
      bad.length === 0 && detailOk, JSON.stringify({ bad, detailOk, status: nsRes.status }));
  }

  const passed = results.filter((r) => r.pass).length;
  console.log(JSON.stringify({
    suite: "M5.2 + Sprint 2B + Wave 2 Pages Function unit tests",
    total: results.length, passed, failed: results.length - passed,
    all_passed: passed === results.length, cases: results,
  }, null, 1));
  process.exit(passed === results.length ? 0 : 1);
}

main().catch((e) => { console.error(e); process.exit(2); });
