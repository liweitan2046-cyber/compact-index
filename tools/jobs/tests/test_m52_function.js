/* M5.2 + Sprint 2B Pages Function unit tests (no external deps).
 *
 * Loads the real ES modules with native ESM import():
 *   - tools/jobs/edge_render.js (shared snapshot logic + edge SSR)
 *   - functions/api/jobs/remote-rn.js (API entry)
 *   - the 4 functions/jobs/remote-rn entries (hub + 3 role subpages)
 *
 * F01-F17 keep the original API contract assertions; F18-F26 cover the
 * Sprint 2B 5-route edge SSR, role-family filtering, compliant JobPosting
 * JSON-LD and strict fail-closed behaviour.
 */
"use strict";
const path = require("path");
const { pathToFileURL } = require("url");

const ROOT = path.resolve(__dirname, "..", "..", "..");
const EDGE_PATH = path.join(ROOT, "tools", "jobs", "edge_render.js");
const API_PATH = path.join(ROOT, "functions", "api", "jobs", "remote-rn.js");
const SSR_PATHS = {
  hub: path.join(ROOT, "functions", "jobs", "remote-rn", "index.js"),
  utilization_review: path.join(ROOT, "functions", "jobs", "remote-rn", "utilization-review", "index.js"),
  case_management: path.join(ROOT, "functions", "jobs", "remote-rn", "case-management", "index.js"),
  telephone_triage: path.join(ROOT, "functions", "jobs", "remote-rn", "triage", "index.js"),
};

const results = [];
function add(id, name, pass, detail) {
  results.push({ id, name, pass: !!pass, detail: detail === undefined ? "" : String(detail) });
}
function check(id, name, cond, detail) {
  add(id, name, cond, detail);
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
<script type="application/json" data-jobs-config>{"nlcActiveStates":[],"states":[]}</script>
<!-- SSR_JSONLD_SLOT -->
</main></body></html>`;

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
      post.headers.get("Cache-Control") === "no-store", post.status);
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
      hubHtml.includes('rel="noopener noreferrer"') &&
      hubHtml.includes('class="jobs-browser"') &&
      !/class="[^"]*is-live-loading/.test(hubHtml) &&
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

  // F20: Compliant fail-closed JobPosting JSON-LD for hub and role pages
  {
    const utilRes = await ssr.utilization_review.onRequest(ssrContext("utilization_review", okKv));
    const uHtml = await utilRes.text();
    const docs = [extractJsonLd(hubHtml), extractJsonLd(uHtml)];
    const hubDoc = docs[0];
    const utilDoc = docs[1];
    const nodes = hubDoc && hubDoc["@graph"] ? hubDoc["@graph"] : [];
    const utilNodes = utilDoc && utilDoc["@graph"] ? utilDoc["@graph"] : [];
    const first = nodes.find((n) => n.identifier && n.identifier.value === "1676761") || {};
    const second = nodes.find((n) => n.identifier && n.identifier.value === "3831") || {};
    const expectedValidUntil = iso(okNow + 48 * H);
    const fallbackPosted = new Date(okNow).toISOString().slice(0, 10);
    const rawHubLd = (hubHtml.match(/<script type="application\/ld\+json" data-ssr-jobposting>([\s\S]*?)<\/script>/) || [])[1] || "";
    const ok = !!hubDoc && hubDoc["@context"] === "https://schema.org" &&
      nodes.length === 4 && nodes.every((n) => n["@type"] === "JobPosting") &&
      !!utilDoc && utilNodes.length === 2 &&
      first.title === bright.title &&
      /Fully remote/.test(first.description) &&
      /Verified against the employer's official posting/.test(first.description) &&
      !/30\/hr|salary/i.test(first.description) &&
      first.datePosted === "2026-12-08" &&
      first.validThrough === expectedValidUntil &&
      first.hiringOrganization && first.hiringOrganization["@type"] === "Organization" &&
      first.hiringOrganization.name === "Centene" &&
      first.jobLocationType === "TELECOMMUTE" &&
      Array.isArray(first.applicantLocationRequirements) &&
      first.applicantLocationRequirements.length === 2 &&
      first.applicantLocationRequirements[0]["@type"] === "State" &&
      first.applicantLocationRequirements[0].name === "Texas" &&
      first.applicantLocationRequirements[1].name === "California" &&
      first.identifier && first.identifier["@type"] === "PropertyValue" &&
      first.identifier.name === "Centene" && first.identifier.value === "1676761" &&
      first.directApply === false &&
      first.url === jUtil1.canonical_url &&
      second.datePosted === fallbackPosted &&
      second.validThrough === iso(okNow + 48 * H) &&
      second.applicantLocationRequirements && second.applicantLocationRequirements["@type"] === "Country" &&
      second.applicantLocationRequirements.name === "USA" &&
      rawHubLd.includes("\\u003c/script\\u003e\\u003cimg") &&
      !rawHubLd.includes("</script><img");
    const fails = [];
    if (!(!!hubDoc && hubDoc["@context"] === "https://schema.org")) fails.push("hubDoc");
    if (!(nodes.length === 4 && nodes.every((n) => n["@type"] === "JobPosting"))) fails.push("nodes");
    if (!(!!utilDoc && utilNodes.length === 2)) fails.push("utilDoc");
    if (first.title !== bright.title) fails.push("title");
    if (!/Fully remote/.test(first.description)) fails.push("descRemote");
    if (!/Verified against the employer's official posting/.test(first.description)) fails.push("descVerified");
    if (/30\/hr|salary/i.test(first.description)) fails.push("descSalary");
    if (first.datePosted !== "2026-12-08") fails.push("datePosted");
    if (first.validThrough !== expectedValidUntil) fails.push("validThrough");
    if (!(first.hiringOrganization && first.hiringOrganization["@type"] === "Organization" && first.hiringOrganization.name === "Centene")) fails.push("org");
    if (first.jobLocationType !== "TELECOMMUTE") fails.push("telecommute");
    if (!(Array.isArray(first.applicantLocationRequirements) && first.applicantLocationRequirements.length === 2 &&
          first.applicantLocationRequirements[0]["@type"] === "State" &&
          first.applicantLocationRequirements[0].name === "Texas" &&
          first.applicantLocationRequirements[1].name === "California")) fails.push("loc");
    if (!(first.identifier && first.identifier["@type"] === "PropertyValue" && first.identifier.name === "Centene" && first.identifier.value === "1676761")) fails.push("identifier");
    if (first.directApply !== false) fails.push("directApply");
    if (first.url !== jUtil1.canonical_url) fails.push("url");
    if (second.datePosted !== fallbackPosted) fails.push("secondPosted");
    if (second.validThrough !== iso(okNow + 48 * H)) fails.push("secondValid");
    if (!(second.applicantLocationRequirements && second.applicantLocationRequirements["@type"] === "Country" && second.applicantLocationRequirements.name === "USA")) fails.push("secondLoc");
    if (!rawHubLd.includes("\\u003c/script\\u003e\\u003cimg")) fails.push("jsonXss");
    if (rawHubLd.includes("</script><img")) fails.push("jsonRawXss");
    check("F20", "jobposting_jsonld_compliant_and_xss_escaped", ok,
      JSON.stringify({ fails,
        hubNodes: nodes.length, utilNodes: utilNodes.length,
        firstValid: first.validThrough, expValid: expectedValidUntil,
        secondValid: second.validThrough, secondPosted: second.datePosted, fallbackPosted,
        loc: first.applicantLocationRequirements, rawXss: rawHubLd.includes("\\u003c/script\\u003e\\u003cimg"),
        rawBad: rawHubLd.includes("</script><img"), desc: (first.description || "").slice(0, 160) }));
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

  // F23: Fail-closed on degraded / empty / expired snapshots
  {
    const degradedSnap = snapshot(okJobs, { status: "degraded", generated_at: iso(okNow) });
    const emptySnap = snapshot([], { status: "empty", generated_at: iso(okNow) });
    const oldNow = Date.now() - 49 * H;
    const expiredJob = baseJob({
      last_verified_at: iso(oldNow), valid_until: iso(oldNow + 96 * H),
    });
    const expiredSnap = snapshot([expiredJob], { generated_at: iso(oldNow) });
    const cases = [
      [degradedSnap, "degraded"],
      [emptySnap, "empty"],
      [expiredSnap, "expired"],
    ];
    let allOk = true;
    const details = [];
    for (const [snapObj, label] of cases) {
      const res = await ssr.hub.onRequest(ssrContext("hub", kvFor(JSON.stringify(snapObj))));
      const html = await res.text();
      const good = res.status === 200 && res.headers.get("Cache-Control") === "no-store" &&
        res.headers.get("X-CompactIndex-SSR") === "fail-closed" &&
        countCards(html) === 0 && !html.includes("JobPosting") && !html.includes("data-ssr-jobposting");
      if (!good) allOk = false;
      details.push({ label, status: res.status, cards: countCards(html), cc: res.headers.get("Cache-Control") });
    }
    check("F23", "ssr_fail_closed_degraded_empty_expired", allOk, JSON.stringify(details));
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
          res.headers.get("Cache-Control") === "no-store";
        if (!good) allOk = false;
        details.push({ key, method, status: res.status, allow });
      }
    }
    check("F26", "ssr_non_get_head_405_allow_and_no_store", allOk, JSON.stringify(details.slice(0, 4)));
  }

  const passed = results.filter((r) => r.pass).length;
  console.log(JSON.stringify({
    suite: "M5.2 + Sprint 2B Pages Function unit tests",
    total: results.length, passed, failed: results.length - passed,
    all_passed: passed === results.length, cases: results,
  }, null, 1));
  process.exit(passed === results.length ? 0 : 1);
}

main().catch((e) => { console.error(e); process.exit(2); });
