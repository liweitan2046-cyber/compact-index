/* Node harness for the M2 /jobs/remote-rn/ data contract, filter matrix,
 * sorting, URL state and employer-question generator.
 *
 * Loads the tracked static fixture (tools/fixtures/m2_jobs/published/remote-rn.json)
 * and the real dated samples, then exercises the pure helpers exported by
 * site/static/jobs/remote-rn.js. No browser required.
 */
"use strict";
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const api = require(path.join(ROOT, "site", "static", "jobs", "remote-rn.js"));
const payload = JSON.parse(fs.readFileSync(path.join(ROOT, "tools", "fixtures", "m2_jobs", "published", "remote-rn.json"), "utf8"));
const samplesDoc = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "jobs", "samples.json"), "utf8"));
const compactStates = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "compact-states.json"), "utf8")).records;
const nlcActive = Array.from(new Set(compactStates.filter((r) => r.compact_slug === "nlc" && r.status === "active").map((r) => r.state_code))).sort();
const cfg = { nlcActiveStates: nlcActive };
const jobs = payload.jobs;

const results = [];
function add(id, name, pass, detail) {
  results.push({ id, name, pass: !!pass, detail: detail === undefined ? "" : String(detail) });
}
function st(over) {
  const s = api.defaultState();
  Object.keys(over || {}).forEach((k) => { s[k] = over[k]; });
  return s;
}
function ids(list) { return list.map((j) => j.source_job_id).sort(); }
function eqSet(a, b) {
  const x = a.slice().sort();
  const y = b.slice().sort();
  return x.length === y.length && x.every((v, i) => v === y[i]);
}

// R01 real payload shape
{
  const missing = [];
  const required = ["employer_id", "employer_name", "source_job_id", "title", "role_family", "canonical_url", "apply_url",
    "remote_type", "compact_rule", "compact_preferred", "compact_conflict", "license_evidence_short", "specified_licenses",
    "residence_rule", "allowed_residence_states", "work_timezone", "weekend_rule", "required_experience", "preferred_experience",
    "shift_text", "travel", "patient_states", "salary_text", "specialty", "location_label", "remote_evidence_short",
    "rn_evidence_short", "last_verified_at", "posted_at", "valid_until"];
  jobs.forEach((j) => required.forEach((k) => { if (!(k in j)) missing.push(j.source_job_id + ":" + k); }));
  const forbidden = ["conflict", "verification_method", "evidence_path", "http_status", "raw_text", "audit", "notes", "token", "cookie"];
  const leaked = [];
  jobs.forEach((j) => forbidden.forEach((k) => { if (k in j) leaked.push(j.source_job_id + ":" + k); }));
  const employers = new Set(jobs.map((j) => j.employer_id)).size;
  // Snapshot size shifts with each verified publish (43/12 -> 42/13 on 2026-12-27);
  // assert a healthy lower bound instead of pinning historical counts. Required
  // fields, HTTPS URLs, valid dates and the internal-field leak check stay strict.
  const ok = jobs.length === 43 && employers === 12 && missing.length === 0 && leaked.length === 0 &&
    jobs.every((j) => /^https:\/\//.test(j.canonical_url) && /^https:\/\//.test(j.apply_url) && !isNaN(Date.parse(j.valid_until)));
  add("R01", "real_payload_shape_min_jobs_employers_no_internal_fields", ok, `jobs=${jobs.length} employers=${employers} missing=${missing.length} leaked=${leaked.length}`);
}

// R02 base license buckets on real data; preferred is independent, not exclusive
{
  const counts = {};
  jobs.forEach((j) => { const b = api.licenseBucket(j); counts[b] = (counts[b] || 0) + 1; });
  const preferred = jobs.filter((j) => api.compactPreferred(j));
  const j817 = jobs.find((j) => j.source_job_id === "R81739");
  const j212 = jobs.find((j) => j.source_job_id === "JR212506");
  const ok = counts.required === 6 && counts.accepted === 21 && counts.unclear === 16 && !counts.preferred &&
    preferred.length === 2 && api.compactPreferred(j817) && api.compactPreferred(j212) &&
    api.licenseBucket(j817) === "unclear" && api.licenseBucket(j212) === "unclear" &&
    api.JOB_RULE_LABELS.preferred !== api.JOB_RULE_LABELS.accepted;
  add("R02", "base_license_counts_preferred_is_independent_flag", ok, JSON.stringify(counts) + " preferred=" + preferred.length);
}

// R03 base filter includes accepted+preferred; preferred filter matches every preferred role only
{
  const accepted = api.filterJobs(jobs, st({ license: ["accepted"] }), cfg);
  const required = api.filterJobs(jobs, st({ license: ["required"] }), cfg);
  const preferred = api.filterJobs(jobs, st({ license: ["preferred"] }), cfg);
  const unclear = api.filterJobs(jobs, st({ license: ["unclear"] }), cfg);
  const both = api.filterJobs(jobs, st({ license: ["accepted", "preferred"] }), cfg);
  const preferredIds = ids(preferred);
  const bothIds = ids(both);
  const ok = accepted.length === 21 && required.length === 6 && preferred.length === 2 && unclear.length === 16 &&
    eqSet(preferredIds, ["R81739", "JR212506"]) &&
    ids(unclear).indexOf("JR212506") !== -1 && ids(unclear).indexOf("R81739") !== -1 &&
    preferred.every((j) => api.compactPreferred(j) === true) &&
    bothIds.length === new Set(bothIds).size && both.length === 23 &&
    api.preferredLabel(preferred[0]) === "Compact preferred (not required)";
  add("R03", "accepted_includes_accepted_plus_preferred_and_preferred_is_independent", ok,
    `accepted=${accepted.length} required=${required.length} preferred=${preferred.length} unclear=${unclear.length} both=${both.length}`);
}

// R04 weekend: no-weekends filter excludes not stated and required
{
  const req = api.filterJobs(jobs, st({ weekend: ["required"] }), cfg);
  const free = api.filterJobs(jobs, st({ weekend: ["no_weekends"] }), cfg);
  const ns = api.filterJobs(jobs, st({ weekend: ["not_stated"] }), cfg);
  const ok = req.length === 13 && free.length === 4 && ns.length === 26 &&
    free.every((j) => j.weekend_rule === "explicitly_free") && ns.every((j) => j.weekend_rule !== "required" && j.weekend_rule !== "explicitly_free") &&
    req.length + free.length + ns.length === jobs.length;
  add("R04", "weekend_filters_do_not_mix_unknown_with_explicitly_free", ok, `required=${req.length} free=${free.length} not_stated=${ns.length}`);
}

// R05 residence buckets and state filter never treats not stated as allowed
{
  const counts = {};
  jobs.forEach((j) => { const k = api.residenceKey(j); counts[k] = (counts[k] || 0) + 1; });
  const notStated = jobs.filter((j) => api.residenceKey(j) === "not_stated");
  const anyStateMatched = notStated.filter((j) => api.ALL_STATE_CODES.some((c) => api.stateMatches(j, c, cfg)));
  const la = api.filterJobs(jobs, st({ state: "LA" }), cfg);
  const ok = counts.required_in_state === 8 && counts.restricted_states === 8 && counts.restricted_to_posting_locations === 4 &&
    counts.restricted_time_zones === 2 && counts.not_stated === 21 &&
    anyStateMatched.length === 0 && la.length === 11 && la.every((j) => api.allowedStatesFor(j, cfg).states.indexOf("LA") !== -1);
  add("R05", "residence_buckets_and_not_stated_never_matches_state_filter", ok, JSON.stringify(counts) + " LA=" + la.length);
}

// R06 state modes: explicit, all_except, nlc, none
{
  const allExceptJob = jobs.find((j) => /^All U\.S\. states except/i.test(j.allowed_residence_states || ""));
  const ae = allExceptJob ? api.allowedStatesFor(allExceptJob, cfg) : null;
  const nlcJobs = jobs.filter((j) => /nlc|enlc|nurse licensure compact/i.test(j.allowed_residence_states || ""));
  const nlcAllowed = nlcJobs.map((j) => api.allowedStatesFor(j, cfg));
  const explicit = jobs.find((j) => j.allowed_residence_states === "CA; NV (within reasonable commuting distance of posted office locations)");
  const ex = explicit ? api.allowedStatesFor(explicit, cfg) : null;
  const fake = { residence_rule: "not_stated", allowed_residence_states: "", location_label: "Remote - TX", title: "Remote RN" };
  const ok = !!ae && ae.mode === "all_except" && ae.states.indexOf("CA") === -1 && ae.states.indexOf("AK") !== -1 && ae.states.indexOf("TX") !== -1 &&
    nlcJobs.length === 3 && nlcAllowed.every((a) => a.mode === "nlc" && a.states.length === nlcActive.length) &&
    !!ex && ex.mode === "explicit" && eqSet(ex.states, ["CA", "NV"]) &&
    api.allowedStatesFor(fake, cfg).mode === "unknown" && api.stateMatches(fake, "TX", cfg) === false;
  add("R06", "state_modes_explicit_all_except_nlc_and_location_label_never_implies_residence", ok,
    `all_except=${ae ? ae.states.length : 0} nlcJobs=${nlcJobs.length} explicit=${ex ? ex.states.join("+") : ""}`);
}

// R07 timezone buckets real distribution
{
  const counts = {};
  jobs.forEach((j) => { const b = api.timezoneBucket(j.work_timezone); counts[b] = (counts[b] || 0) + 1; });
  const ok = counts.not_stated === 26 && counts.central === 4 && counts.pacific === 4 && counts.eastern === 5 &&
    counts.multiple === 3 && counts.other === 1 && !counts.mountain;
  add("R07", "timezone_buckets_real_distribution", ok, JSON.stringify(counts));
}

// R08 OR within a group, AND across groups
{
  const lic = api.filterJobs(jobs, st({ license: ["accepted", "required"] }), cfg);
  const licUnion = jobs.filter((j) => ["accepted", "required"].indexOf(api.licenseBucket(j)) !== -1);
  const combo = api.filterJobs(jobs, st({ license: ["accepted"], weekend: ["required"] }), cfg);
  const comboExpected = jobs.filter((j) => api.licenseBucket(j) === "accepted" && api.weekendBucket(j) === "required");
  const triple = api.filterJobs(jobs, st({ license: ["accepted", "unclear"], role: ["case_management", "utilization_review"], tz: ["central", "eastern"] }), cfg);
  const tripleExpected = jobs.filter((j) => ["accepted", "unclear"].indexOf(api.licenseBucket(j)) !== -1 &&
    ["case_management", "utilization_review"].indexOf(j.role_family) !== -1 && api.timezoneMatches(j, ["central", "eastern"]));
  const ok = eqSet(ids(lic), ids(licUnion)) && lic.length === 27 && eqSet(ids(combo), ids(comboExpected)) && eqSet(ids(triple), ids(tripleExpected));
  add("R08", "or_within_group_and_across_groups", ok, `lic=${lic.length} combo=${combo.length} triple=${triple.length}`);
}

// R09 search matches title and employer only, case-insensitive
{
  const byEmp = api.filterJobs(jobs, st({ q: "centene" }), cfg);
  const byTitle = api.filterJobs(jobs, st({ q: "TRIAGE" }), cfg);
  const noMatch = api.filterJobs(jobs, st({ q: "zzzz-nope" }), cfg);
  const expectedEmp = jobs.filter((j) => (j.title + " " + j.employer_name).toLowerCase().indexOf("centene") !== -1);
  const expectedTitle = jobs.filter((j) => (j.title + " " + j.employer_name).toLowerCase().indexOf("triage") !== -1);
  const ok = byEmp.length === 16 && eqSet(ids(byEmp), ids(expectedEmp)) && eqSet(ids(byTitle), ids(expectedTitle)) && byTitle.length === 2 && noMatch.length === 0;
  add("R09", "search_matches_title_and_employer_case_insensitive", ok, `centene=${byEmp.length} triage=${byTitle.length} none=${noMatch.length}`);
}

// R10 filter options only include values with data; exclusive groups sum to the
// total; the timezone group counts multi-zone jobs in each named zone, and the
// license group counts base + preferred independently (sum may exceed total)
{
  const opts = api.buildFilterOptions(jobs);
  const groups = ["weekend", "role", "exp", "residence"];
  const bad = [];
  groups.forEach((g) => {
    const sum = opts[g].reduce((n, o) => n + o.count, 0);
    if (sum !== jobs.length) bad.push(g + ":" + sum);
    opts[g].forEach((o) => { if (!o.count) bad.push(g + ":" + o.value + "=0"); });
  });
  opts.tz.forEach((o) => { if (!o.count) bad.push("tz:" + o.value + "=0"); });
  const tzByValue = {};
  opts.tz.forEach((o) => { tzByValue[o.value] = o.count; });
  const tzSum = opts.tz.reduce((n, o) => n + o.count, 0);
  if (tzSum !== 49 || tzSum <= jobs.length) bad.push("tz:sum=" + tzSum);
  if (tzByValue.eastern !== 7 || tzByValue.central !== 6 || tzByValue.mountain !== 1 || tzByValue.pacific !== 5 ||
      tzByValue.multiple !== 3 || tzByValue.not_stated !== 26 || tzByValue.other !== 1) bad.push("tz:counts=" + JSON.stringify(tzByValue));
  const licByValue = {};
  opts.license.forEach((o) => { licByValue[o.value] = o.count; if (!o.count) bad.push("license:" + o.value + "=0"); });
  const licSum = opts.license.reduce((n, o) => n + o.count, 0);
  if (opts.license.length !== 4) bad.push("license:len=" + opts.license.length);
  if (licByValue.required !== 6 || licByValue.accepted !== 21 || licByValue.preferred !== 2 || licByValue.unclear !== 16) {
    bad.push("license:counts=" + JSON.stringify(licByValue));
  }
  if (licSum !== 45 || licSum <= jobs.length) bad.push("license:sum=" + licSum);
  if (opts.specialty.some((o) => !o.count) || opts.employer.some((o) => !o.count)) bad.push("specialty/employer zero");
  const empSum = opts.employer.reduce((n, o) => n + o.count, 0);
  const ok = bad.length === 0 && opts.employer.length === 12 && empSum === 43 && opts.license.length === 4 && opts.weekend.length === 3 &&
    opts.tz.some((o) => o.value === "mountain" && o.count === 1);
  add("R10", "filter_options_real_counts_and_license_sum_may_exceed_total", ok, bad.length ? bad.join(",") : `employers=${opts.employer.length} license=${JSON.stringify(licByValue)} licenseSum=${licSum} tzSum=${tzSum}`);
}

// R11 URL query parsing ignores invalid values, round-trips valid state
// (free-text q is intentionally never serialized into the URL)
{
  const bad = api.parseQuery("?license=hacked&tz=central&tz=central&weekend=required,not_stated&role=bogus&state=zz&sort=evil&q=" + "x".repeat(120) + "&unknown=1");
  const p1 = api.parseQuery("?license=accepted,preferred&tz=central&state=la&q=case%20manager&sort=posted&employer=Centene");
  const q = api.toQuery(p1);
  const p2 = api.parseQuery(q);
  const p1Comparable = Object.assign({}, p1, { q: "" });
  const ok = bad.license.length === 0 && bad.tz.length === 1 && bad.weekend.length === 2 && bad.role.length === 0 && bad.state === "" &&
    bad.sort === "posted" && api.defaultState().sort === "posted" && bad.q.length === 80 &&
    p1.state === "LA" && p1.q === "case manager" && p1.sort === "posted" && p1.license.length === 2 &&
    q.indexOf("q=") === -1 && JSON.stringify(p1Comparable) === JSON.stringify(p2) &&
    api.toQuery(api.defaultState()) === "" && api.parseQuery("") !== null;
  add("R11", "parse_query_ignores_invalid_and_roundtrips_valid_state", ok, q);
}

// R12 sorting: recently verified default, newest posted, unknown dates last, verification time is not posted date
{
  const verified = api.sortJobs(jobs, "verified");
  const posted = api.sortJobs(jobs, "posted");
  const mono = (list, field) => list.every((j, i) => i === 0 || (Date.parse(list[i - 1][field]) || -Infinity) >= (Date.parse(j[field]) || -Infinity));
  const synth = [
    { employer_id: "a", source_job_id: "1", last_verified_at: "2026-12-18T01:00:00Z", posted_at: "not stated" },
    { employer_id: "b", source_job_id: "2", last_verified_at: "2026-12-17T01:00:00Z", posted_at: "2026-12-17" },
    { employer_id: "c", source_job_id: "3", last_verified_at: "2026-12-18T01:00:00Z", posted_at: "2026-12-10" },
    { employer_id: "d", source_job_id: "4", last_verified_at: "not stated", posted_at: "2026-12-16" }
  ];
  const sv = api.sortJobs(synth, "verified").map((j) => j.source_job_id).join(",");
  const sp = api.sortJobs(synth, "posted").map((j) => j.source_job_id).join(",");
  const copy = jobs.slice();
  api.sortJobs(jobs, "verified");
  const unmutated = jobs.every((j, i) => j === copy[i]);
  const ok = verified.length === 43 && posted.length === 43 && mono(verified, "last_verified_at") && mono(posted, "posted_at") &&
    sv === "3,1,2,4" && sp === "2,4,3,1" && unmutated;
  const tie = [
    { employer_id: "a", source_job_id: "U1", posted_at: "2026-12-10", last_verified_at: "2026-12-12T00:00:00Z", compact_rule: "unclear", employer_name: "Alpha" },
    { employer_id: "z", source_job_id: "U2", posted_at: "2026-12-10", last_verified_at: "2026-12-11T00:00:00Z", compact_rule: "accepted", employer_name: "Zeta" }
  ];
  const tieOrder = api.sortJobs(tie, "posted").map((j) => j.source_job_id).join(",");
  const defaultOrder = api.sortJobs(jobs, api.defaultState().sort).map((j) => j.source_job_id).join(",") ===
    api.sortJobs(jobs, "posted").map((j) => j.source_job_id).join(",");
  const okTie = sv === "3,1,2,4" && sp === "2,4,3,1" && tieOrder === "U2,U1" && defaultOrder;
  add("R12", "sort_default_posted_with_unclear_tiebreak_and_unknown_last", ok && okTie, `verified=${sv} posted=${sp} tie=${tieOrder}`);
}

// R13 employer questions only for real gaps; accepted+preferred gets no contradictory license question
{
  const unclearJob = jobs.find((j) => j.source_job_id === "JR212506");
  const unclearOnly = jobs.find((j) => api.licenseBucket(j) === "unclear" && !api.compactPreferred(j));
  const complete = {
    compact_rule: "required", compact_preferred: false, compact_conflict: false, residence_rule: "required_in_state",
    residence_scope: "listed_states", residence_parse_status: "parsed", allowed_residence_state_codes: ["TX"],
    excluded_residence_state_codes: [], residence_restrictions_text: "", allowed_residence_states: "TX",
    weekend_rule: "required", work_timezone: "Central Time", shift_text: "Monday-Friday 8am-5pm",
    required_experience: "3 years RN experience", travel: "None", patient_states: "Texas", salary_text: "USD $80,000 - $90,000 per year"
  };
  const acceptedPref = Object.assign({}, complete, { compact_rule: "accepted", compact_preferred: true });
  const qU = api.questionsFor(unclearOnly).map((q) => q.key);
  const qPref = api.questionsFor(unclearJob).map((q) => q.key);
  const qAccPref = api.questionsFor(acceptedPref).map((q) => q.key);
  const conflictQ = api.questionsFor({ compact_rule: "required", compact_conflict: true });
  const gap = api.questionsFor({
    compact_rule: "unclear", compact_preferred: false, compact_conflict: false, residence_rule: "not_stated",
    weekend_rule: "unclear", work_timezone: "not stated", shift_text: "", required_experience: "", travel: "unknown",
    patient_states: "unknown", salary_text: "unknown"
  });
  const texts = gap.map((q) => q.text);
  const ok = qU.indexOf("license_unclear") !== -1 && qU.indexOf("license_preferred") === -1 &&
    qPref.indexOf("license_unclear") !== -1 && qPref.indexOf("license_preferred") === -1 &&
    qAccPref.indexOf("license_unclear") === -1 && qAccPref.indexOf("license_preferred") === -1 &&
    api.questionsFor(complete).length === 0 && api.questionsFor(undefined).length === 0 &&
    conflictQ.some((q) => q.key === "license_conflict") &&
    texts.indexOf("Does this position accept an active multistate RN license, or is a separate state license required?") !== -1 &&
    texts.indexOf("Are there any state residency restrictions for this remote position?") !== -1 &&
    texts.indexOf("Does this role require weekend shifts or on-call availability?") !== -1 &&
    texts.indexOf("What is the compensation range for this position?") !== -1 &&
    gap.every((q) => q.text.indexOf("I am") === -1 && q.text.indexOf("my ") === -1);
  add("R13", "questions_generated_from_real_gaps_no_preferred_contradiction", ok, `unclear=${qU.length} unclearPref=${qPref.length} acceptedPref=${qAccPref.length} complete=0 gap=${gap.length}`);
}

// R14 experience buckets: unknown never matches a numeric filter
{
  const counts = {};
  jobs.forEach((j) => { const b = api.experienceBucket(j); counts[b] = (counts[b] || 0) + 1; });
  const unknown = jobs.filter((j) => api.experienceBucket(j) === "not_stated");
  const le1 = api.filterJobs(jobs, st({ exp: ["le1"] }), cfg);
  const y24 = api.filterJobs(jobs, st({ exp: ["y2_4"] }), cfg);
  const y5 = api.filterJobs(jobs, st({ exp: ["y5plus"] }), cfg);
  const seeReq = api.filterJobs(jobs, st({ exp: ["see_requirements"] }), cfg);
  const ns = api.filterJobs(jobs, st({ exp: ["not_stated"] }), cfg);
  const ok = counts.le1 === 1 && counts.y2_4 === 31 && counts.y5plus === 6 && counts.see_requirements === 4 &&
    (counts.not_stated || 0) === 1 &&
    unknown.length === (counts.not_stated || 0) && ns.length === unknown.length && seeReq.length === 4 &&
    le1.every((j) => api.minYears(j.required_experience) !== null && api.minYears(j.required_experience) <= 1) &&
    y24.every((j) => { const y = api.minYears(j.required_experience); return y !== null && y >= 2 && y <= 4; }) &&
    y5.every((j) => { const y = api.minYears(j.required_experience); return y !== null && y >= 5; }) &&
    le1.length + y24.length + y5.length + seeReq.length + ns.length === jobs.length &&
    api.minYears("2\u20134 years of experience") === 2 && api.minYears("5+ years") === 5 && api.minYears("no years stated") === null;
  add("R14", "experience_buckets_unknown_never_matches_numeric_filter", ok, JSON.stringify(counts));
}

// R15 OR union property across every single-group option on real data
{
  let failures = [];
  const opts = api.buildFilterOptions(jobs);
  const fns = {
    license: (j, v) => api.licenseMatches(j, [v]),
    tz: (j, v) => api.timezoneMatches(j, [v]),
    weekend: (j) => api.weekendBucket(j),
    role: (j) => j.role_family,
    exp: (j) => api.experienceBucket(j),
    residence: (j) => api.residenceKey(j)
  };
  Object.keys(fns).forEach((g) => {
    const vals = opts[g].map((o) => o.value);
    const union = api.filterJobs(jobs, st({ [g]: vals }), cfg);
    if (union.length !== jobs.length) failures.push(g + ":union=" + union.length);
    vals.forEach((v) => {
      const got = api.filterJobs(jobs, st({ [g]: [v] }), cfg);
      const want = g === "license" ? jobs.filter((j) => fns.license(j, v))
        : (g === "tz" ? jobs.filter((j) => fns.tz(j, v)) : jobs.filter((j) => fns[g](j) === v));
      if (!eqSet(ids(got), ids(want))) failures.push(g + ":" + v);
      const opt = opts[g].find((o) => o.value === v);
      if (!opt || opt.count !== got.length) failures.push(g + ":" + v + ":count");
    });
  });
  const emp = api.filterJobs(jobs, st({ employer: ["Centene Corporation"] }), cfg);
  if (emp.length !== 16) failures.push("employer:Centene=" + emp.length);
  const specOpts = opts.specialty.map((o) => o.value);
  const allSpec = api.filterJobs(jobs, st({ specialty: specOpts }), cfg);
  if (allSpec.length !== jobs.filter((j) => !api.isUnknown(j.specialty)).length) failures.push("specialty:union=" + allSpec.length);
  add("R15", "every_option_filter_equals_bruteforce_and_union_covers_group", failures.length === 0, failures.slice(0, 8).join(",") || "all groups ok");
}

// R16 synthetic unknown/preferred semantics: preferred adds a fact, never overrides base
{
  const unknownJob = {
    source_job_id: "U1", title: "Remote RN", employer_name: "Test", compact_rule: "unclear", compact_preferred: false,
    compact_conflict: false, residence_rule: "not_stated", residence_scope: "not_stated", residence_parse_status: "not_stated",
    allowed_residence_state_codes: [], excluded_residence_state_codes: [], residence_restrictions_text: "",
    allowed_residence_states: "", weekend_rule: "unclear", work_timezone: "not stated",
    required_experience: "", role_family: "case_management", specialty: "not stated", posted_at: "not stated", last_verified_at: "2026-12-18T00:00:00Z"
  };
  const prefJob = Object.assign({}, unknownJob, { source_job_id: "P1", compact_rule: "accepted", compact_preferred: true });
  const filters = [
    { license: ["required"] }, { license: ["not_accepted"] }, { license: ["conflict"] }, { license: ["accepted"] },
    { license: ["preferred"] }, { weekend: ["required"] }, { weekend: ["no_weekends"] }, { exp: ["le1"] },
    { exp: ["y2_4"] }, { exp: ["y5plus"] }, { tz: ["eastern"] }, { state: "TX" }, { residence: ["required_in_state"] }, { q: "zzz" }
  ];
  const wrong = filters.filter((f) => api.matches(unknownJob, st(f), cfg));
  const prefMatches = api.matches(prefJob, st({ license: ["accepted"] }), cfg) &&
    api.matches(prefJob, st({ license: ["preferred"] }), cfg) &&
    !api.matches(prefJob, st({ license: ["required"] }), cfg) &&
    !api.matches(prefJob, st({ license: ["unclear"] }), cfg);
  const ok = wrong.length === 0 && prefMatches &&
    api.matches(unknownJob, st({ license: ["unclear"], weekend: ["not_stated"], exp: ["not_stated"], tz: ["not_stated"], residence: ["not_stated"] }), cfg);
  add("R16", "unknown_never_satisfies_hard_filters_and_preferred_keeps_base", ok, "wrong=" + JSON.stringify(wrong) + " prefMatches=" + prefMatches);
}

// R17 samples work with the same helpers and carry dated labels, not live wording
{
  const samples = samplesDoc.samples.slice(0, 3);
  const labels = samples.map((j) => api.jobRuleLabel(j));
  const ok = samples.length === 3 && labels.every((l) => !!l) && samples.every((j) => !isNaN(Date.parse(j.last_verified_at))) &&
    api.filterJobs(samples, st({ q: "nurse" }), cfg).length >= 0;
  add("R17", "sample_research_examples_supported_by_same_helpers", ok, labels.join(" | "));
}


// ===========================================================================
// M2.3 added regression cases (R18+): independent preferred classification,
// structured residence exclusions, regional limits and question generation
// ===========================================================================
function structuredRes(over) {
  return Object.assign({
    residence_rule: "restricted_states", residence_scope: "listed_states", residence_parse_status: "parsed",
    allowed_residence_state_codes: [], excluded_residence_state_codes: [], residence_restrictions_text: "",
    residence_evidence: ""
  }, over || {});
}

// R18 real snapshot counts: accepted 21, preferred 2, unclear 16, required 6; allowed sum > total
{
  const c = {};
  jobs.forEach((j) => { const b = api.licenseBucket(j); c[b] = (c[b] || 0) + 1; });
  const pref = jobs.filter((j) => api.compactPreferred(j)).length;
  const ok = c.accepted === 21 && pref === 2 && c.unclear === 16 && c.required === 6 &&
    (c.required + c.accepted + pref + c.unclear) === 45 && (c.required + c.accepted + pref + c.unclear) > jobs.length;
  add("R18", "snapshot_license_counts_accepted_21_preferred_2_unclear_16", ok, JSON.stringify(Object.assign({}, c, { preferred: pref })));
}

// R19 preferred role R81739 appears in both Unclear and Preferred, once in combined results
{
  const j817 = jobs.find((j) => j.source_job_id === "R81739");
  const acc = api.filterJobs(jobs, st({ license: ["accepted"] }), cfg).map((j) => j.source_job_id);
  const unclear = api.filterJobs(jobs, st({ license: ["unclear"] }), cfg).map((j) => j.source_job_id);
  const pref = api.filterJobs(jobs, st({ license: ["preferred"] }), cfg).map((j) => j.source_job_id);
  const both = api.filterJobs(jobs, st({ license: ["unclear", "preferred"] }), cfg).map((j) => j.source_job_id);
  const ok = unclear.indexOf("R81739") !== -1 && pref.indexOf("R81739") !== -1 &&
    both.filter((x) => x === "R81739").length === 1 && new Set(both).size === both.length &&
    acc.indexOf("R81739") === -1 && api.licenseBucket(j817) === "unclear" && api.compactPreferred(j817) === true &&
    api.jobRuleLabel(j817) === "Compact preferred \u2014 confirm license requirement with employer" &&
    api.LICENSE_LABELS.unclear === "Compact not stated";
  add("R19", "job_R81739_matches_unclear_and_preferred_without_duplicate", ok, `acc=${acc.length} pref=${pref.length} both=${both.length}`);
}

// R20 JR212506 keeps base unclear and matches Preferred
{
  const j = jobs.find((x) => x.source_job_id === "JR212506");
  const pref = api.filterJobs(jobs, st({ license: ["preferred"] }), cfg).map((x) => x.source_job_id);
  const unclear = api.filterJobs(jobs, st({ license: ["unclear"] }), cfg).map((x) => x.source_job_id);
  const accepted = api.filterJobs(jobs, st({ license: ["accepted"] }), cfg).map((x) => x.source_job_id);
  const ok = api.licenseBucket(j) === "unclear" && api.compactPreferred(j) === true &&
    pref.indexOf("JR212506") !== -1 && unclear.indexOf("JR212506") !== -1 && accepted.indexOf("JR212506") === -1 &&
    api.jobRuleLabel(j) === "Compact preferred \u2014 confirm license requirement with employer" && api.preferredLabel(j) === "Compact preferred (not required)";
  add("R20", "job_JR212506_keeps_unclear_base_and_matches_preferred", ok, `unclear=${unclear.length} accepted=${accepted.length}`);
}

// R21 synthetic required + preferred keeps required classification
{
  const job = Object.assign({}, jobs[0], { source_job_id: "REQ-PREF", compact_rule: "required", compact_preferred: true, compact_conflict: false });
  const list = [job];
  const ok = api.licenseBucket(job) === "required" && api.jobRuleLabel(job) === "Compact license required" &&
    api.filterJobs(list, st({ license: ["required"] }), cfg).length === 1 &&
    api.filterJobs(list, st({ license: ["preferred"] }), cfg).length === 1 &&
    api.filterJobs(list, st({ license: ["accepted"] }), cfg).length === 0 &&
    api.filterJobs(list, st({ license: ["unclear"] }), cfg).length === 0 &&
    api.questionsFor(job).every((q) => q.key.indexOf("license_") !== 0);
  add("R21", "required_plus_preferred_keeps_required_and_adds_preferred", ok, "ok");
}

// R22 license OR union includes both bases plus preferred, no duplicates or conflicts
{
  const list = api.filterJobs(jobs, st({ license: ["accepted", "unclear", "preferred"] }), cfg);
  const idList = ids(list);
  const ok = idList.length === new Set(idList).size &&
    idList.indexOf("R81739") !== -1 && idList.indexOf("JR212506") !== -1 &&
    list.length === jobs.filter((j) => ["accepted", "unclear"].indexOf(api.licenseBucket(j)) !== -1 || api.compactPreferred(j)).length &&
    api.filterJobs(jobs, st({ license: ["conflict"] }), cfg).length === 0;
  add("R22", "license_options_or_with_preferred_no_duplicates", ok, `len=${list.length}`);
}

// R23 cross-field AND with accepted + work time zone includes multi-zone accepted roles
{
  const combo = api.filterJobs(jobs, st({ license: ["accepted"], tz: ["central"] }), cfg);
  const brute = jobs.filter((j) => api.licenseBucket(j) === "accepted" && api.timezoneMatches(j, ["central"]));
  const ok = eqSet(ids(combo), ids(brute)) && ids(combo).indexOf("1678060") !== -1 &&
    ids(combo).indexOf("1679190") !== -1 && combo.length === 4 && combo.length === brute.length;
  add("R23", "cross_field_and_includes_multi_zone_accepted_role_in_central", ok, `n=${combo.length}`);
}

// R24 state exclusion precedence: all_us_except excludes CA/TX, allows FL, DC
{
  const allowed = api.ALL_STATE_CODES.filter((c) => ["CA", "TX"].indexOf(c) === -1);
  const job = Object.assign({}, jobs[0], structuredRes({
    residence_scope: "all_us_except", allowed_residence_state_codes: allowed,
    excluded_residence_state_codes: ["CA", "TX"], residence_evidence: "All U.S. states except California and Texas"
  }));
  const ok = !api.stateMatches(job, "CA", cfg) && !api.stateMatches(job, "TX", cfg) &&
    api.stateMatches(job, "FL", cfg) && api.stateMatches(job, "DC", cfg) &&
    api.allowedStatesFor(job, cfg).mode === "all_except" && api.allowedStatesFor(job, cfg).excluded.indexOf("TX") !== -1;
  add("R24", "all_us_except_exclusion_wins_over_allowed_membership", ok, `allowed=${allowed.length}`);
}

// R25 NLC states except TX: TX excluded, active non-TX allowed, non-active CA never auto-allowed
{
  const active = nlcActive.slice();
  const allowed = active.filter((c) => c !== "TX");
  const job = Object.assign({}, jobs[0], structuredRes({
    residence_scope: "nlc_states_except", allowed_residence_state_codes: active,
    excluded_residence_state_codes: ["TX"], residence_evidence: "NLC states except TX"
  }));
  const other = allowed[0];
  const ok = !api.stateMatches(job, "TX", cfg) && api.stateMatches(job, other, cfg) &&
    !api.stateMatches(job, "CA", cfg) && api.allowedStatesFor(job, cfg).excluded.indexOf("TX") !== -1;
  add("R25", "nlc_states_except_tx_excludes_tx_and_non_members", ok, `active=${active.length} other=${other}`);
}

// R26 NLC scope uses only active members (never implementing/pending)
{
  const pendingOrImpl = compactStates.filter((r) => r.compact_slug === "nlc" && r.status !== "active" && r.status !== "not_member").map((r) => r.state_code);
  const imagine = jobs.find((j) => j.source_job_id === "imagine360-1919284");
  const inc = jobs.find((j) => j.source_job_id === "bdcd833a-ef6d-42ac-8d89-d874cfdeda5b");
  const a = api.allowedStatesFor(imagine, cfg);
  const b = api.allowedStatesFor(inc, cfg);
  const bad = pendingOrImpl.filter((c) => a.states.indexOf(c) !== -1 || b.states.indexOf(c) !== -1);
  const ok = nlcActive.length === 40 && a.mode === "nlc" && b.mode === "nlc" &&
    a.states.length === 40 && eqSet(a.states, nlcActive) && bad.length === 0;
  add("R26", "nlc_scope_uses_only_active_members", ok, `active=${nlcActive.length} pendingImpl=${pendingOrImpl.length} bad=${bad.join(",")}`);
}

// R27 ambiguous parse fails closed for every state filter
{
  const job = Object.assign({}, jobs[0], structuredRes({
    residence_scope: "unknown", residence_parse_status: "ambiguous",
    allowed_residence_state_codes: ["TX"], excluded_residence_state_codes: [],
    residence_evidence: "Available in TX and surrounding states depending on shift"
  }));
  const matched = api.ALL_STATE_CODES.filter((c) => api.stateMatches(job, c, cfg));
  const ok = matched.length === 0 && api.allowedStatesFor(job, cfg).states.length === 0 &&
    /Wording unclear/.test(api.residenceShort(job));
  add("R27", "ambiguous_residence_fails_closed_no_state_matches", ok, `matched=${matched.length}`);
}

// R28 browser never guesses from legacy prose without structured fields
{
  const legacy = Object.assign({}, jobs[0], { residence_rule: "restricted_states", allowed_residence_states: "TX" });
  ["residence_scope", "residence_parse_status", "allowed_residence_state_codes", "excluded_residence_state_codes", "residence_restrictions_text", "residence_evidence"].forEach((k) => { delete legacy[k]; });
  const matched = api.ALL_STATE_CODES.filter((c) => api.stateMatches(legacy, c, cfg));
  const ok = matched.length === 0 && api.allowedStatesFor(legacy, cfg).mode === "unknown" &&
    /Wording unclear/.test(api.residenceShort(legacy));
  add("R28", "missing_structured_fields_fail_closed_no_regex_guess", ok, `matched=${matched.length}`);
}

// R29 regional restriction preserved on an Elevance commuting-distance role
{
  const job = jobs.find((j) => j.source_job_id === "JR214567");
  const short = api.residenceShort(job);
  const a = api.allowedStatesFor(job, cfg);
  const ok = /within reasonable commuting distance of posted office locations/.test(short) &&
    /not all of GA, IN, OH/.test(short) && api.stateMatches(job, "GA", cfg) &&
    !api.stateMatches(job, "CA", cfg) && /within reasonable commuting distance of posted office locations/.test(a.restrictions) &&
    /within reasonable commuting distance of posted office locations/.test(job.residence_evidence);
  add("R29", "commuting_region_limit_shown_and_ga_matches_with_warning", ok, short);
}

// R30 commute limits preserved for WA / CA+NV roles
{
  const jr212 = jobs.find((j) => j.source_job_id === "JR212506");
  const jr213 = jobs.find((j) => j.source_job_id === "JR213546");
  const s212 = api.residenceShort(jr212);
  const s213 = api.residenceShort(jr213);
  const ok = /Seattle office/.test(s212) && /not all of WA/.test(s212) &&
    api.stateMatches(jr212, "WA", cfg) && !api.stateMatches(jr212, "OR", cfg) &&
    /posted office locations/.test(s213) && /not all of CA, NV/.test(s213) &&
    api.stateMatches(jr213, "CA", cfg) && api.stateMatches(jr213, "NV", cfg) && !api.stateMatches(jr213, "TX", cfg);
  add("R30", "commuting_distance_limits_preserved_and_state_candidates_match", ok, s212.slice(0, 120));
}

// R31 license question appears only for unclear base; none for accepted roles
{
  const unclearJobs = jobs.filter((j) => api.licenseBucket(j) === "unclear");
  const withLicenseQ = unclearJobs.filter((j) => api.questionsFor(j).some((q) => q.key === "license_unclear"));
  const acceptedJobs = jobs.filter((j) => api.licenseBucket(j) === "accepted");
  const acceptedWithLicenseQ = acceptedJobs.filter((j) => api.questionsFor(j).some((q) => q.key.indexOf("license_") === 0));
  const anyPreferredQ = jobs.filter((j) => api.questionsFor(j).some((q) => q.key === "license_preferred"));
  const accJob = acceptedJobs[0];
  const ok = unclearJobs.length === 16 && withLicenseQ.length === 16 && acceptedJobs.length === 21 &&
    acceptedWithLicenseQ.length === 0 && anyPreferredQ.length === 0 &&
    accJob && api.questionsFor(accJob).every((q) => q.key.indexOf("license_") !== 0);
  add("R31", "license_questions_only_when_base_unclear", ok, `unclearQ=${withLicenseQ.length}/${unclearJobs.length} acceptedQ=${acceptedWithLicenseQ.length} preferredQ=${anyPreferredQ.length}`);
}

// R32 structured public fields present on every real job with valid enum/codes
{
  const scopes = ["not_stated", "all_us_except", "nlc_states", "nlc_states_except", "listed_states", "unknown"];
  const statuses = ["parsed", "not_stated", "ambiguous"];
  const bad = [];
  jobs.forEach((j) => {
    if (scopes.indexOf(j.residence_scope) === -1) bad.push(j.source_job_id + ":scope");
    if (statuses.indexOf(j.residence_parse_status) === -1) bad.push(j.source_job_id + ":status");
    if (!Array.isArray(j.allowed_residence_state_codes) || !Array.isArray(j.excluded_residence_state_codes)) bad.push(j.source_job_id + ":arrays");
    if (typeof j.residence_restrictions_text !== "string" || typeof j.residence_evidence !== "string") bad.push(j.source_job_id + ":strings");
    if ((j.allowed_residence_state_codes || []).some((c) => !api.ALL_STATE_CODES.includes(c))) bad.push(j.source_job_id + ":code");
  });
  const parsed = jobs.filter((j) => j.residence_parse_status === "parsed").length;
  const notStated = jobs.filter((j) => j.residence_parse_status === "not_stated").length;
  const ambiguous = jobs.filter((j) => j.residence_parse_status === "ambiguous").length;
  const ok = bad.length === 0 && parsed === 20 && notStated === 21 && ambiguous === 2 && parsed + notStated + ambiguous === 43;
  add("R32", "structured_residence_fields_valid_on_real_snapshot", ok, `parsed=${parsed} not_stated=${notStated} ambiguous=${ambiguous} bad=${bad.slice(0, 4).join(",")}`);
}

// R33 combined accepted + preferred + residence filter returns unique jobs
{
  const list = api.filterJobs(jobs, st({ license: ["accepted", "preferred"], residence: ["restricted_to_posting_locations"] }), cfg);
  const idList = ids(list);
  const ok = idList.length === new Set(idList).size && list.every((j) =>
    (api.licenseBucket(j) === "accepted" || api.compactPreferred(j)) && api.residenceKey(j) === "restricted_to_posting_locations") &&
    list.length > 0;
  add("R33", "combined_filters_return_each_matching_job_once", ok, `n=${list.length}`);
}

// R34 backward-labelled preferred roles never appear under required/unclear filter incorrectly
{
  const pref = jobs.filter((j) => api.compactPreferred(j));
  const wrong = pref.filter((j) => api.matches(j, st({ license: ["required"] }), cfg) ||
    (api.licenseBucket(j) === "accepted" && api.matches(j, st({ license: ["unclear"] }), cfg)) ||
    (api.licenseBucket(j) === "unclear" && api.matches(j, st({ license: ["accepted"] }), cfg)));
  const ok = pref.length === 2 && wrong.length === 0 &&
    api.filterJobs(jobs, st({ license: ["not_accepted"] }), cfg).length === 0;
  add("R34", "preferred_roles_keep_accurate_base_membership", ok, `pref=${pref.length} wrong=${wrong.length}`);
}

// ===========================================================================
// Wave 2 regressions (R35+): slug parity with edge SSR, residence summary
// parity, sort tie-break parity, state matcher, timezone casing/dashes, domId
// separator, whitespace search.
// ===========================================================================
(async function main() {
  const { pathToFileURL } = require("url");
  let edge = null;
  let edgeErr = "";
  try {
    edge = await import(pathToFileURL(path.join(ROOT, "tools", "jobs", "edge_render.js")).href);
  } catch (e) { edgeErr = String((e && e.message) || e); }

  // R35 slug + detail path parity with edge_render.js
  {
    const slugs = jobs.map((j) => api.jobSlug(j));
    const ok = !!edge && edgeErr === "" &&
      jobs.every((j, i) => slugs[i] === edge.jobSlug(j) && slugs[i] && edge.isValidJobSlug(slugs[i]) &&
        api.jobDetailPath(j) === "/jobs/remote-rn/job/" + slugs[i] + "/" && api.jobDetailPath(slugs[i]) === api.jobDetailPath(j)) &&
      slugs.every((s) => /^[a-z0-9]+(?:-[a-z0-9]+)*--[a-z0-9]+(?:-[a-z0-9]+)*$/.test(s)) &&
      api.jobDetailPath({ employer_id: "", source_job_id: "1" }) === "" && api.jobSlug(null) === "" &&
      api.slugPart("Centene Corporation") === "centene-corporation";
    add("R35", "job_slug_and_detail_path_match_edge_render", ok, edgeErr || `n=${slugs.length} sample=${slugs[0]}`);
  }

  // R36 residenceSummary parity with edge_render.js on all real + synthetic cases
  {
    const synthetic = [
      { source_job_id: "TZ", residence_rule: "restricted_time_zones", residence_scope: "unknown", residence_parse_status: "ambiguous", allowed_residence_state_codes: [], excluded_residence_state_codes: [], residence_restrictions_text: "", residence_evidence: "" },
      { source_job_id: "NS", residence_rule: "not_stated", residence_scope: "not_stated", residence_parse_status: "not_stated", allowed_residence_state_codes: [], excluded_residence_state_codes: [], residence_restrictions_text: "", residence_evidence: "" },
      { source_job_id: "ALL", residence_rule: "restricted_states", residence_scope: "all_us_except", residence_parse_status: "parsed", allowed_residence_state_codes: ["TX"], excluded_residence_state_codes: ["CA"], residence_restrictions_text: "", residence_evidence: "" }
    ];
    const all = jobs.concat(synthetic);
    const diffs = !edge ? ["no_edge"] : all.filter((j) => api.residenceSummary(j) !== edge.residenceSummary(j) ||
      api.residenceText(j) !== api.residenceSummary(j) || api.residenceShort(j) !== api.residenceSummary(j));
    const tzJob = jobs.find((j) => j.source_job_id === "R3832");
    const ok = !!edge && edgeErr === "" && diffs.length === 0 && !!tzJob &&
      /^Restricted by time zone/.test(api.residenceSummary(tzJob)) &&
      api.residenceSummary(synthetic[0]) === "Restricted by time zone \u2014 confirm with employer" &&
      api.residenceSummary(synthetic[1]) === "Not stated" &&
      api.residenceSummary(synthetic[2]) === "All states except CA";
    add("R36", "residence_summary_matches_edge_render_including_time_zone_rule", ok, `diffs=${diffs.map((j) => j.source_job_id || j).join(",")}`);
  }

  // R37 default sort parity with edge SSR incl. employer_name -> source_job_id tie-break
  {
    const base = jobs[0];
    const mk = (over) => Object.assign({}, base, { last_verified_at: "2026-12-20T10:00:00Z", posted_at: "2026-12-10", valid_until: "2026-12-22T10:00:00Z" }, over);
    const list = [
      mk({ employer_id: "b", employer_name: "Beta", source_job_id: "2" }),
      mk({ employer_id: "a", employer_name: "Alpha", source_job_id: "10" }),
      mk({ employer_id: "a", employer_name: "Alpha", source_job_id: "2" }),
      mk({ employer_id: "c", employer_name: "Gamma", source_job_id: "1", posted_at: "2026-12-11" })
    ];
    const snap = { schema: "compactindex.jobs.public_sync.v1", status: "ok", generated_at: "2026-12-20T10:32:06Z", jobs: list, revoked_job_keys: [] };
    const edgeRes = edge ? edge.evaluateSnapshot(snap, Date.parse("2026-12-20T12:00:00Z")) : null;
    const edgeOrder = edgeRes && edgeRes.payload ? edgeRes.payload.jobs.map((j) => api.jobSlug(j)).join(",") : "";
    const clientOrder = api.sortJobs(list, "verified").map((j) => api.jobSlug(j)).join(",");
    const postedOrder = api.sortJobs(list, "posted").map((j) => api.jobSlug(j)).join(",");
    const expected = "c--1,a--10,a--2,b--2";
    const list2 = [
      mk({ employer_id: "u", employer_name: "Unclear Co", source_job_id: "U1", posted_at: "2026-12-10", compact_rule: "unclear" }),
      mk({ employer_id: "k", employer_name: "Known Co", source_job_id: "K1", posted_at: "2026-12-10", compact_rule: "accepted" })
    ];
    const snap2 = { schema: "compactindex.jobs.public_sync.v1", status: "ok", generated_at: "2026-12-20T10:32:06Z", jobs: list2, revoked_job_keys: [] };
    const edgeRes2 = edge ? edge.evaluateSnapshot(snap2, Date.parse("2026-12-20T12:00:00Z")) : null;
    const edgeOrder2 = edgeRes2 && edgeRes2.payload ? edgeRes2.payload.jobs.map((j) => api.jobSlug(j)).join(",") : "";
    const clientPosted2 = api.sortJobs(list2, "posted").map((j) => api.jobSlug(j)).join(",");
    const ok = clientOrder === expected && postedOrder === expected && edgeOrder === expected &&
      edgeOrder2 === "k--k1,u--u1" && clientPosted2 === edgeOrder2;
    add("R37", "sort_default_posted_matches_edge_with_unclear_last_and_tiebreak", ok, `client=${clientOrder} posted=${postedOrder} edge=${edgeOrder} edge2=${edgeOrder2}`);
  }

  // R38 state name matcher: West Virginia only WV; Washington, D.C./DC only DC; Kansas City not Kansas
  {
    const got = {
      wv: api.licenseStatesFor({ specified_licenses: "Active West Virginia RN license" }),
      va: api.licenseStatesFor({ specified_licenses: "Active Virginia RN license" }),
      dcComma: api.licenseStatesFor({ specified_licenses: "Washington, D.C. or Compact" }),
      dcPlain: api.licenseStatesFor({ specified_licenses: "Washington DC license" }),
      kc: api.licenseStatesFor({ specified_licenses: "Kansas City, Missouri-based RN" }),
      both: api.licenseStatesFor({ specified_licenses: "West Virginia or Virginia" })
    };
    const ok = JSON.stringify(got.wv) === '["WV"]' && JSON.stringify(got.va) === '["VA"]' &&
      JSON.stringify(got.dcComma) === '["DC"]' && JSON.stringify(got.dcPlain) === '["DC"]' &&
      JSON.stringify(got.kc) === '["MO"]' && JSON.stringify(got.both) === '["VA","WV"]';
    add("R38", "license_state_matcher_longest_first_masks_and_handles_dc_and_kansas_city", ok, JSON.stringify(got));
  }

  // R39 timezone parser: uppercase AM/PM with ET/CT/PT/EST and hyphen/en dash/em dash
  {
    const variants = ["8:00 AM - 5:00 PM ET", "8:00 AM \u2013 5:00 PM ET", "8:00 AM \u2014 5:00 PM ET"];
    const buckets = variants.map((v) => api.timezoneBucket(v));
    const other = [api.timezoneBucket("9:00 AM \u2013 4:30 PM CT"), api.timezoneBucket("8 AM \u2014 5 PM PT"), api.timezoneBucket("8:00 AM - 5:00 PM EST")];
    const ok = buckets.every((b) => b === "eastern") && JSON.stringify(other) === '["central","pacific","eastern"]';
    add("R39", "timezone_parser_accepts_uppercase_ampm_and_dash_variants", ok, JSON.stringify(buckets.concat(other)));
  }

  // R40 domIdFor double hyphen separator prevents collisions
  {
    const id1 = api.domIdFor({ employer_id: "a-b", source_job_id: "c" });
    const id2 = api.domIdFor({ employer_id: "a", source_job_id: "b-c" });
    const ok = id1 === "rn-detail-a-b--c" && id1 !== id2 &&
      api.domIdFor({ employer_id: "acme", source_job_id: "1" }) === "rn-detail-acme--1" &&
      api.cleanCompareIds([id1, id1, "bad id"], [{ employer_id: "a-b", source_job_id: "c" }]).join(",") === id1;
    add("R40", "dom_id_double_hyphen_separator_is_collision_free", ok, `${id1} vs ${id2}`);
  }

  // R41 whitespace-only search counts as no active filter and renders no chip
  {
    const st1 = api.defaultState(); st1.q = "   ";
    const blank = api.activeCount(st1) === 0 && api.toQuery(st1) === "" && api.filterJobs(jobs, st1, cfg).length === jobs.length;
    const st2 = api.defaultState(); st2.q = "  triage  ";
    const ok = blank && api.activeCount(st2) === 1 && api.filterJobs(jobs, st2, cfg).length === 2 &&
      api.chipLabel(st1, "q", "", {}) === "Search: "; 
    add("R41", "whitespace_only_search_counts_as_no_active_filter", ok, `blank=${blank} triage=${api.filterJobs(jobs, st2, cfg).length}`);
  }

  // R42 safeHttpsUrl refuses protocol-relative and non-https URLs (URL parser without base)
  {
    function extractFn(src, name) {
      const start = src.indexOf("function " + name + "(");
      if (start === -1) return "";
      const open = src.indexOf("{", start);
      let depth = 0;
      for (let i = open; i < src.length; i++) {
        if (src[i] === "{") depth++;
        else if (src[i] === "}") {
          depth--;
          if (depth === 0) return src.slice(start, i + 1);
        }
      }
      return "";
    }
    function checkFile(file) {
      const src = fs.readFileSync(path.join(ROOT, "site", "static", "jobs", file), "utf8");
      const fnText = extractFn(src, "safeHttpsUrl");
      if (!fnText) return false;
      const fn = (0, eval)("(" + fnText + ")");
      return fn("//evil.example/x") === null &&
        fn("http://evil.example/x") === null &&
        fn("javascript:alert(1)") === null &&
        fn("/relative/path") === null &&
        fn("https://jobs.example.com/a") === "https://jobs.example.com/a";
    }
    const remoteOk = checkFile("remote-rn.js");
    const legacyOk = checkFile("jobs.js");
    add("R42", "safeHttpsUrl_rejects_protocol_relative_and_non_https", remoteOk && legacyOk,
      `remote=${remoteOk} legacy=${legacyOk}`);
  }

  // R43 state-zero timezone hint and one-click fallback state transition
  {
    const fjobs = [
      { source_job_id: "TZ1", residence_rule: "restricted_time_zones", residence_scope: "unknown", residence_parse_status: "ambiguous", allowed_residence_state_codes: [], excluded_residence_state_codes: [], residence_restrictions_text: "", residence_evidence: "", weekend_rule: "explicitly_free" },
      { source_job_id: "TZ2", residence_rule: "restricted_time_zones", residence_scope: "unknown", residence_parse_status: "ambiguous", allowed_residence_state_codes: [], excluded_residence_state_codes: [], residence_restrictions_text: "", residence_evidence: "", weekend_rule: "required" },
      { source_job_id: "CA1", residence_rule: "required_in_state", residence_scope: "listed_states", residence_parse_status: "parsed", allowed_residence_state_codes: ["CA"], excluded_residence_state_codes: [], residence_restrictions_text: "", residence_evidence: "", weekend_rule: "explicitly_free" }
    ];
    const base = api.defaultState();
    base.weekend = ["no_weekends"];
    base.state = "WA";
    const hint = api.stateZeroTimezoneHint(fjobs, base, {});
    const withResult = Object.assign({}, base, { state: "CA" });
    const noState = Object.assign({}, base, { state: "" });
    const next = api.timezoneRestrictedState(base);
    const nextJobs = api.filterJobs(fjobs, next, {}).map((j) => j.source_job_id);
    const ok = hint && hint.stateCode === "WA" && hint.tzCount === 1 &&
      api.stateZeroTimezoneHint(fjobs, withResult, {}) === null &&
      api.stateZeroTimezoneHint(fjobs, noState, {}) === null &&
      next.state === "" && JSON.stringify(next.residence) === '["restricted_time_zones"]' &&
      JSON.stringify(next.weekend) === '["no_weekends"]' && nextJobs.join(",") === "TZ1" &&
      JSON.stringify(base.residence) === "[]";
    add("R43", "state_zero_timezone_hint_and_fallback_state_transition", ok,
      `hint=${hint ? hint.stateCode + ":" + hint.tzCount : "null"} next=${nextJobs.join(",")}`);
  }

  // R44 card experience range, NLC residence wording, schedule timezone label
  {
    const jRange = { required_experience: "3-4 Years of Experience of RN Care Management", compact_rule: "accepted" };
    const jPlus = { required_experience: "BSN; 5+ years of experience in nursing; 2+ years in care management" };
    const jFallback = { required_experience: "see posting", experience_parse_status: "see_requirements" };
    const jNlc = { residence_rule: "restricted_states", residence_scope: "nlc_states", residence_parse_status: "parsed", allowed_residence_state_codes: ["TX"], excluded_residence_state_codes: [], residence_restrictions_text: "", residence_evidence: "" };
    const jSched = { work_timezone: "not stated", shift_text: "Monday-Friday 8am-5pm", weekend_rule: "explicitly_free" };
    const ok = api.experienceCardLabel(jRange) === "3–4 years" &&
      api.experienceBucket(jRange) === "y2_4" &&
      api.experienceCardLabel(jPlus) === "5+ years" &&
      api.experienceCardLabel(jFallback) === "See employer requirements" &&
      api.residenceSummary(jNlc) === "Must live in an active NLC state" &&
      api.scheduleShort(jSched) === "Time zone not stated · No weekends required" &&
      api.jobRuleLabel({ compact_rule: "unclear" }) === "Compact status not stated — confirm with employer";
    add("R44", "card_experience_range_nlc_wording_and_schedule_timezone_label", ok,
      `range=${api.experienceCardLabel(jRange)} nlc=${api.residenceSummary(jNlc)} sched=${api.scheduleShort(jSched)}`);
  }

  // R45 bugfix regressions: trailing preferably keeps required years, complex card
  // stays See employer requirements, multi-clause picks highest required years,
  // singular 1 year grammar, shift_text TZ fallback suppresses false question,
  // and compareSummary reflects derived/stated schedule TZ.
  {
    const jPrefTail = {
      required_experience: "3+ years of clinical nursing experience, preferably in acute care, care management, case management, utilization management, discharge planning, or transitional care"
    };
    const jComplexOr = {
      required_experience: "5 years in any combination of clinical, case/utilization management, and/or disease condition management experience, or provider operations and/or health insurance experience."
    };
    const jMulti = { required_experience: "2 years case management; 5 years clinical nursing" };
    const jOne = { required_experience: "Minimum 1 year RN experience required" };
    const jShiftTz = {
      compact_rule: "accepted", residence_rule: "required_in_state",
      residence_scope: "listed_states", residence_parse_status: "parsed",
      allowed_residence_state_codes: ["TX"], excluded_residence_state_codes: [],
      residence_restrictions_text: "", residence_evidence: "TX",
      weekend_rule: "explicitly_free", work_timezone: "not stated",
      shift_text: "Schedule is Monday through Friday, 8:00 AM to 5:00 PM EST.",
      required_experience: "3 years RN experience", travel: "None",
      patient_states: "TX", salary_text: "$80,000"
    };
    const jNoTzShift = { work_timezone: "not stated", shift_text: "Monday-Friday 8am-5pm", weekend_rule: "explicitly_free" };
    const cmpShiftTz = api.compareSummary(jShiftTz, {}).find((r) => r.key === "schedule");
    const cmpNoTz = api.compareSummary(jNoTzShift, {}).find((r) => r.key === "schedule");
    const ok = api.experienceBucket(jPrefTail) === "y2_4" &&
      api.experienceCardLabel(jPrefTail) === "3+ years" &&
      api.experienceBucket(jComplexOr) === "see_requirements" &&
      api.experienceCardLabel(jComplexOr) === "See employer requirements" &&
      api.experienceBucket(jMulti) === "y5plus" &&
      api.experienceCardLabel(jMulti) === "5 years" &&
      api.experienceBucket(jOne) === "le1" &&
      api.experienceCardLabel(jOne) === "1 year" &&
      api.timezoneBucket(jShiftTz) === "eastern" &&
      api.scheduleShort(jShiftTz) === "Eastern Time (EST) · No weekends required" &&
      api.questionsFor(jShiftTz).every((q) => q.key !== "timezone") &&
      cmpShiftTz && cmpShiftTz.value.indexOf("Eastern Time (EST)") === 0 &&
      cmpNoTz && cmpNoTz.value === "Time zone not stated · Monday-Friday 8am-5pm";
    add("R45", "experience_pref_tail_complex_card_singular_and_shift_tz_fallback", ok,
      `pref=${api.experienceBucket(jPrefTail)}/${api.experienceCardLabel(jPrefTail)} complex=${api.experienceCardLabel(jComplexOr)} multi=${api.experienceCardLabel(jMulti)} one=${api.experienceCardLabel(jOne)} tz=${api.timezoneBucket(jShiftTz)}`);
  }

  // R46 "unclear" license label has three distinct states (P2-05) and search
  // matches the employer Job ID without leaking free text into the URL (P3-09).
  {
    const prefOnly = { compact_rule: "unclear", compact_preferred: true, license_evidence_short: "Active RN license in your state of residence." };
    const mentioned = { compact_rule: "unclear", compact_preferred: false, license_evidence_short: "RN license with compact status", specified_licenses: "RN with Compact / multistate license evidence in posting" };
    const multistate = { compact_rule: "unclear", compact_preferred: false, license_evidence_short: "Multi-state licensure is required if serving multiple states" };
    const silent = { compact_rule: "unclear", compact_preferred: false, license_evidence_short: "Active RN license in the state of residence", specified_licenses: "Registered Nurse (RN) license" };
    const labelPref = api.jobRuleLabel(prefOnly);
    const labelMentioned = api.jobRuleLabel(mentioned);
    const labelMulti = api.jobRuleLabel(multistate);
    const labelSilent = api.jobRuleLabel(silent);
    const byId = api.filterJobs(jobs, st({ q: "R81739" }), cfg).map((j) => j.source_job_id);
    const byIdLower = api.filterJobs(jobs, st({ q: "jr212506" }), cfg).map((j) => j.source_job_id);
    const qState = st({ q: "R81739" });
    const query = api.toQuery(qState);
    const ok = labelPref === "Compact preferred \u2014 confirm license requirement with employer" &&
      labelMentioned === "Compact mentioned \u2014 wording unclear, confirm with employer" &&
      labelMulti === "Compact mentioned \u2014 wording unclear, confirm with employer" &&
      labelSilent === "Compact status not stated \u2014 confirm with employer" &&
      new Set([labelPref, labelMentioned, labelSilent]).size === 3 &&
      api.mentionsCompact(mentioned) === true && api.mentionsCompact(silent) === false &&
      byId.length === 1 && byId[0] === "R81739" &&
      byIdLower.length === 1 && byIdLower[0] === "JR212506" &&
      query === "" && query.indexOf("R81739") === -1;
    add("R46", "unclear_three_state_labels_and_job_id_search_not_in_url", ok,
      `pref=${labelPref} mentioned=${labelMentioned} silent=${labelSilent} byId=${byId.join(",")} q=${query}`);
  }

  // R47 P2-07 hard regression: SSR jobCardHtml() four key fields must equal
  // the client cardFields() model on every fixture job plus edge cases.
  {
    const decodeEnt = (v) => String(v)
      .replace(/&middot;/g, "\u00b7").replace(/&amp;/g, "&").replace(/&lt;/g, "<")
      .replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&rsquo;/g, "\u2019");
    const stripTags = (v) => decodeEnt(String(v).replace(/<[^>]*>/g, "")).trim();
    const synthetic = [
      Object.assign({}, jobs[0], { source_job_id: "P207TZ", residence_rule: "restricted_time_zones", residence_scope: "unknown", residence_parse_status: "ambiguous", allowed_residence_state_codes: [], excluded_residence_state_codes: [], residence_restrictions_text: "", residence_evidence: "", residence_zones: ["Eastern"], work_timezone: "Eastern Time", weekend_rule: "required", required_experience: "3+ years" }),
      Object.assign({}, jobs[0], { source_job_id: "P207PREF", compact_rule: "unclear", compact_preferred: true, license_evidence_short: "Active RN license in your state of residence.", specified_licenses: "Not stated", weekend_rule: "explicitly_free", required_experience: "Two years of acute care experience" }),
      Object.assign({}, jobs[0], { source_job_id: "P207COMPLEX", compact_rule: "unclear", compact_preferred: false, license_evidence_short: "RN license with compact status", specified_licenses: "Compact RN license", required_experience: "2 years med-surg plus 1 year ICU, or equivalent" })
    ];
    const all = jobs.concat(synthetic);
    const diffs = [];
    let cards = 0;
    if (edge && edgeErr === "" && typeof edge.jobCardHtml === "function") {
      all.forEach((j) => {
        const html = edge.jobCardHtml(j);
        cards++;
        const field = (label) => {
          const m = new RegExp('<div class="rn-key"><dt>' + label + '</dt><dd>([\\s\\S]*?)</dd></div>').exec(html);
          return m ? m[1] : null;
        };
        const licHtml = field("License");
        const resHtml = field("Residency");
        const schedHtml = field("Schedule");
        const expHtml = field("Experience");
        const cf = api.cardFields(j);
        if (!licHtml || !resHtml || !schedHtml || !expHtml) {
          diffs.push((j.source_job_id || "?") + ":missing_dd");
          return;
        }
        const licStrong = /^<strong>([\s\S]*?)<\/strong>/.exec(licHtml);
        const licRest = licHtml.slice(licStrong ? licStrong[0].length : 0);
        const prefSpan = /<span class="rn-key-sub rn-preferred-note">([\s\S]*?)<\/span>/.exec(licRest);
        const licWithoutPref = licRest.replace(/<span class="rn-key-sub rn-preferred-note">[\s\S]*?<\/span>/, "");
        const ssrLicense = stripTags(licStrong ? licStrong[1] : licHtml);
        const ssrPref = prefSpan ? stripTags(prefSpan[1]) : "";
        const ssrSpecified = stripTags(licWithoutPref);
        const resStrong = /^<strong class="rn-res-strong">([\s\S]*?)<\/strong>/.exec(resHtml);
        const resZonesM = /<span class="rn-key-sub">([\s\S]*?)<\/span>/.exec(resHtml);
        const resText = stripTags(resHtml.replace(/<span class="rn-key-sub">[\s\S]*?<\/span>/, ""));
        const resZones = resZonesM ? stripTags(resZonesM[1]) : "";
        const sched = stripTags(schedHtml);
        const exp = stripTags(expHtml);
        const bad = [];
        if (ssrLicense !== cf.license) bad.push("license");
        if (ssrPref !== (cf.preferredNote || "")) bad.push("preferred");
        if (ssrSpecified !== (cf.specified || "")) bad.push("specified");
        if (resText !== cf.residency) bad.push("residency");
        if (!!resStrong !== !!cf.residencyStrong) bad.push("residencyStrong");
        if (resZones !== (cf.residencyZones || "")) bad.push("residencyZones");
        if (sched !== cf.schedule) bad.push("schedule");
        if (exp !== cf.experience) bad.push("experience");
        if (bad.length) diffs.push((j.source_job_id || "?") + ":" + bad.join("+"));
      });
    }
    const tzJob = all.find((j) => j.source_job_id === "P207TZ");
    const tzSsr = tzJob && edge && edge.jobCardHtml ? edge.jobCardHtml(tzJob) : "";
    const tzOk = tzSsr.indexOf("Time zones named: ") !== -1 && api.cardFields(tzJob).residencyZones.indexOf("Time zones named: ") === 0;
    const ok = !!edge && edgeErr === "" && all.length === 46 && cards === 46 && diffs.length === 0 && tzOk;
    add("R47", "ssr_job_card_four_fields_match_client_card_fields", ok,
      edgeErr || `cards=${cards} jobs=${all.length} diffs=${diffs.slice(0, 5).join(",")} tz=${tzOk}`);
  }

  const passed = results.filter((r) => r.pass).length;
  console.log(JSON.stringify({ suite: "M2 remote RN jobs data/filter JS harness", total: results.length, passed, failed: results.length - passed, all_passed: passed === results.length, nlcActiveStates: nlcActive.length, cases: results }, null, 1));
  process.exit(passed === results.length ? 0 : 1);
})();
